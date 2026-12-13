"""OCR de screenshots com RapidOCR (modelos ONNX pequenos, CPU).

- PP-OCRv6 multilíngue: inglês, alemão e outras línguas latinas, japonês, chinês.
- PP-OCRv5 coreano: usado quando o multilíngue lê com confiança baixa (ele não conhece Hangul).
"""

import threading

import numpy as np
from rapidocr import RapidOCR
from rapidocr.utils.typings import LangRec, ModelType, OCRVersion

# Screenshots já têm resolução boa: limitar o lado maior evita ampliar a imagem (que deixava ~10x mais lento).
_BASE = {
    "Global.log_level": "error",
    "Global.use_cls": False,  # texto de tela raramente está de cabeça para baixo
    "Det.limit_type": "max",
    "Det.limit_side_len": 1600,
}
_KOREAN = {
    "Rec.ocr_version": OCRVersion.PPOCRV5,
    "Rec.lang_type": LangRec.KOREAN,
    "Rec.model_type": ModelType.MOBILE,
}
MIN_CONFIDENCE = 0.85


def _is_cjk(ch: str) -> bool:
    o = ord(ch)
    return (
        0x3040 <= o <= 0x30FF  # hiragana/katakana
        or 0x3400 <= o <= 0x9FFF  # kanji/hanzi
        or 0xFF00 <= o <= 0xFFEF  # pontuação de largura total
        or 0x3000 <= o <= 0x303F  # pontuação CJK
    )


def _join(a: str, b: str) -> str:
    """Japonês/chinês não usa espaço entre linhas; o resto (inclusive coreano) usa."""
    if a and b and (_is_cjk(a[-1]) or _is_cjk(b[0])):
        return a + b
    if a.endswith("-") and b[:1].islower():  # palavra hifenizada na quebra de linha
        return a[:-1] + b
    return f"{a} {b}" if a else b


def group_lines(boxes: np.ndarray, texts: list[str]) -> str:
    """Junta as linhas do OCR em parágrafos, usando o espaço vertical entre elas."""
    if not texts:
        return ""
    lines = sorted(
        ((float(b[:, 1].min()), float(b[:, 1].max()), float(b[:, 0].min()), t) for b, t in zip(boxes, texts)),
        key=lambda x: (round(x[0] / 8), x[2]),  # de cima para baixo, depois esquerda para direita
    )
    heights = [y1 - y0 for y0, y1, _, _ in lines]
    line_h = float(np.median(heights)) or 1.0
    paragraphs: list[str] = []
    cur, prev_bottom = "", None
    for y0, y1, _, text in lines:
        if prev_bottom is not None and y0 - prev_bottom > 0.9 * line_h:
            paragraphs.append(cur)
            cur = ""
        cur = _join(cur, text.strip())
        prev_bottom = y1 if prev_bottom is None else max(prev_bottom, y1)
    paragraphs.append(cur)
    return "\n\n".join(p for p in paragraphs if p)


class OCR:
    def __init__(self):
        self._lock = threading.Lock()
        self._multi: RapidOCR | None = None
        self._korean: RapidOCR | None = None

    def load(self) -> None:
        with self._lock:
            if self._multi is None:
                self._multi = RapidOCR(params=_BASE)
                self._korean = RapidOCR(params={**_BASE, **_KOREAN})
                # A primeira inferência do onnxruntime é lenta: faz agora, não no primeiro atalho.
                blank = np.full((64, 256, 3), 255, dtype=np.uint8)
                self._multi(blank)
                self._korean(blank)

    @staticmethod
    def _score(result) -> float:
        return float(np.mean(result.scores)) if result.txts else 0.0

    def read(self, image: str | np.ndarray) -> str:
        self.load()
        with self._lock:
            best = self._multi(image)
            if self._score(best) < MIN_CONFIDENCE:
                korean = self._korean(image)
                if self._score(korean) > self._score(best):
                    best = korean
        if not best.txts:
            return ""
        return group_lines(best.boxes, list(best.txts))
