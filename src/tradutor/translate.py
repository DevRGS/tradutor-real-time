"""Tradução para PT-BR via Ollama, com o prompt few-shot validado em bench/run.py."""

import json
import re
from collections.abc import Callable, Iterator

import httpx

SYSTEM_PROMPT = (
    "Você é um tradutor profissional. Traduza o texto do usuário para português do Brasil, "
    "de forma natural e fiel ao tom original. Responda somente com a tradução, sem comentários, "
    "sem aspas e sem explicações."
)

# Inclui uma pergunta para o modelo aprender a traduzir em vez de "responder".
FEW_SHOT = [
    ("Did you find the key? We need to leave now.", "Você encontrou a chave? Precisamos sair agora."),
    ("このボタンを押すと設定が保存されます。", "Ao pressionar este botão, as configurações serão salvas."),
    ("Kannst du mir helfen? Ich verstehe das nicht.", "Você pode me ajudar? Eu não entendo isso."),
]

# Modelos de 1B perdem qualidade com entradas longas: traduzimos em pedaços.
MAX_CHUNK_CHARS = 400
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|(?<=[。！？])")


def _wrap(text: str) -> str:
    return f"Traduza para português do Brasil:\n\n{text}"


def _messages(text: str) -> list[dict]:
    msgs = [{"role": "system", "content": SYSTEM_PROMPT}]
    for src, dst in FEW_SHOT:
        msgs += [{"role": "user", "content": _wrap(src)}, {"role": "assistant", "content": dst}]
    return msgs + [{"role": "user", "content": _wrap(text)}]


def split_chunks(text: str) -> list[str]:
    """Divide em parágrafos e, se preciso, agrupa frases em pedaços de até MAX_CHUNK_CHARS.

    Linhas em branco entre pedaços são preservadas como separador "\\n\\n" pelo chamador.
    """
    chunks: list[str] = []
    for para in re.split(r"\n\s*\n", text.strip()):
        para = para.strip()
        if not para:
            continue
        if len(para) <= MAX_CHUNK_CHARS:
            chunks.append(para)
            continue
        cur = ""
        for sent in _SENTENCE_END.split(para):
            if cur and len(cur) + len(sent) > MAX_CHUNK_CHARS:
                chunks.append(cur.strip())
                cur = ""
            cur += sent if not cur or cur.endswith(("。", "！", "？")) else " " + sent
        if cur.strip():
            chunks.append(cur.strip())
    return chunks


class TranslationError(Exception):
    pass


class Translator:
    def __init__(self, base_url: str, model: str):
        self.base_url = base_url
        self.model = model
        self.client = httpx.Client(timeout=httpx.Timeout(120, connect=3))

    def _post(self, payload: dict) -> httpx.Response:
        try:
            return self.client.post(f"{self.base_url}/api/chat", json=payload)
        except httpx.ConnectError as e:
            raise TranslationError("Não consegui falar com o Ollama. Ele está rodando? (systemctl status ollama)") from e

    def post_chat(self, payload: dict) -> httpx.Response:
        """Chamada simples (sem streaming) ao /api/chat, com os mesmos erros amigáveis."""
        r = self._post(payload)
        if r.status_code == 404:
            raise TranslationError(f"Modelo '{self.model}' não encontrado. Rode: ollama pull {self.model}")
        r.raise_for_status()
        return r

    def warm_up(self) -> None:
        """Carrega o modelo na GPU e mantém carregado enquanto o app estiver aberto."""
        r = self._post({"model": self.model, "messages": [], "keep_alive": -1})
        if r.status_code == 404:
            raise TranslationError(f"Modelo '{self.model}' não encontrado. Rode: ollama pull {self.model}")
        r.raise_for_status()

    def unload(self) -> None:
        try:
            self.client.post(f"{self.base_url}/api/chat", json={"model": self.model, "messages": [], "keep_alive": 0}, timeout=3)
        except httpx.HTTPError:
            pass

    def _stream_chunk(self, text: str) -> Iterator[str]:
        payload = {
            "model": self.model,
            "stream": True,
            "think": False,
            "keep_alive": -1,
            "options": {"temperature": 0, "num_predict": max(256, len(text) * 3)},
            "messages": _messages(text),
        }
        try:
            with self.client.stream("POST", f"{self.base_url}/api/chat", json=payload) as r:
                if r.status_code == 404:
                    raise TranslationError(f"Modelo '{self.model}' não encontrado. Rode: ollama pull {self.model}")
                r.raise_for_status()
                for line in r.iter_lines():
                    if not line:
                        continue
                    data = json.loads(line)
                    if "error" in data:
                        raise TranslationError(data["error"])
                    piece = data.get("message", {}).get("content", "")
                    if piece:
                        yield piece
                    if data.get("done"):
                        break
        except httpx.ConnectError as e:
            raise TranslationError("Não consegui falar com o Ollama. Ele está rodando? (systemctl status ollama)") from e

    def translate_stream(self, text: str, cancelled: Callable[[], bool] = lambda: False) -> Iterator[str]:
        """Gera a tradução aos poucos (para mostrar na janela enquanto chega)."""
        for i, chunk in enumerate(split_chunks(text)):
            if cancelled():
                return
            if i:
                yield "\n\n"
            started = False
            produced = ""
            for piece in self._stream_chunk(chunk):
                if cancelled():
                    return
                if not started:  # o modelo às vezes começa com espaço/quebra de linha
                    piece = piece.lstrip()
                    started = bool(piece)
                produced += piece
                yield piece
                if _looping(produced, len(chunk)):
                    yield " […]"
                    break


def _looping(out: str, src_len: int) -> bool:
    """Detecta o modelo preso repetindo a mesma frase (acontece com texto de OCR ruim)."""
    if len(out) > max(300, 4 * src_len):
        return True
    tail = out[-20:]
    return len(out) >= 80 and len(tail.strip()) >= 12 and out.count(tail) >= 3
