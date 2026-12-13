"""Compara tradutores pequenos (<=1B) para PT-BR.

Uso: uv run bench/run.py
Saída: bench/results.json e bench/results.md
"""

import json
import statistics
import time
from pathlib import Path

import re

import ctranslate2
import httpx
import transformers

ROOT = Path(__file__).resolve().parent.parent
CORPUS = json.loads((ROOT / "bench/corpus.json").read_text())

OLLAMA_URL = "http://localhost:11434/api/chat"
SYSTEM_PROMPT = (
    "Você é um tradutor profissional. Traduza o texto do usuário para português do Brasil, "
    "de forma natural e fiel ao tom original. Responda somente com a tradução, sem comentários, "
    "sem aspas e sem explicações."
)

# Exemplos para ensinar o formato (inclui uma pergunta, para o modelo não "responder").
FEW_SHOT = [
    ("Did you find the key? We need to leave now.", "Você encontrou a chave? Precisamos sair agora."),
    ("このボタンを押すと設定が保存されます。", "Ao pressionar este botão, as configurações serão salvas."),
    ("Kannst du mir helfen? Ich verstehe das nicht.", "Você pode me ajudar? Eu não entendo isso."),
]


def wrap(text: str) -> str:
    return f"Traduza para português do Brasil:\n\n{text}"


SENT_SPLIT = re.compile(r"(?<=[.!?])\s+|(?<=[。！？])")

NLLB_CODES = {"en": "eng_Latn", "de": "deu_Latn", "ja": "jpn_Jpan", "ko": "kor_Hang"}


class OllamaTranslator:
    def __init__(self, model: str, few_shot: bool = False):
        self.name = model + (" + few-shot" if few_shot else "")
        self.model = model
        self.few_shot = few_shot
        self.client = httpx.Client(timeout=120)

    def messages(self, text: str) -> list[dict]:
        if not self.few_shot:
            return [{"role": "system", "content": SYSTEM_PROMPT}, {"role": "user", "content": text}]
        msgs = [{"role": "system", "content": SYSTEM_PROMPT}]
        for src, dst in FEW_SHOT:
            msgs += [{"role": "user", "content": wrap(src)}, {"role": "assistant", "content": dst}]
        return msgs + [{"role": "user", "content": wrap(text)}]

    def translate(self, text: str, lang: str) -> str:
        r = self.client.post(
            OLLAMA_URL,
            json={
                "model": self.model,
                "stream": False,
                "think": False,
                "keep_alive": "10m",
                "options": {"temperature": 0, "num_predict": 256},
                "messages": self.messages(text),
            },
        )
        r.raise_for_status()
        return r.json()["message"]["content"].strip()


class NLLBTranslator:
    def __init__(self, path: Path, split: bool = False):
        self.name = "nllb-600m" + (" + frases" if split else "")
        self.split = split
        self.model = ctranslate2.Translator(str(path), device="cpu", compute_type="int8", inter_threads=1, intra_threads=8)
        self.tok = transformers.AutoTokenizer.from_pretrained(str(path))

    def translate(self, text: str, lang: str) -> str:
        self.tok.src_lang = NLLB_CODES[lang]
        parts = [p for p in SENT_SPLIT.split(text) if p.strip()] if self.split else [text]
        srcs = [self.tok.convert_ids_to_tokens(self.tok.encode(p)) for p in parts]
        res = self.model.translate_batch(srcs, target_prefix=[["por_Latn"]] * len(srcs), beam_size=4, max_decoding_length=256)
        outs = [self.tok.decode(self.tok.convert_tokens_to_ids(r.hypotheses[0][1:]), skip_special_tokens=True) for r in res]
        return " ".join(outs)


def main():
    import sys
    if len(sys.argv) > 1:  # ex.: uv run bench/run.py gemma3:1b gemma3:1b-it-q8_0  (só few-shot)
        translators = [OllamaTranslator(m, few_shot=True) for m in sys.argv[1:]]
        return run(translators)
    translators = [
        NLLBTranslator(ROOT / "models/nllb-600m-int8"),
        NLLBTranslator(ROOT / "models/nllb-600m-int8", split=True),
        OllamaTranslator("gemma3:1b"),
        OllamaTranslator("gemma3:1b", few_shot=True),
    ]
    run(translators)


def run(translators):
    results = {c["id"]: {**c, "out": {}} for c in CORPUS}
    timing = {}
    for t in translators:
        t.translate("Hello, world.", "en")  # aquecimento: carrega o modelo
        times = []
        for c in CORPUS:
            t0 = time.perf_counter()
            out = t.translate(c["text"], c["lang"])
            times.append(time.perf_counter() - t0)
            results[c["id"]]["out"][t.name] = out
            print(f"[{t.name}] {c['id']}: {out}", flush=True)
        timing[t.name] = {"media_s": statistics.mean(times), "max_s": max(times)}

    (ROOT / "bench/results.json").write_text(json.dumps({"timing": timing, "results": list(results.values())}, ensure_ascii=False, indent=2))

    names = [t.name for t in translators]
    lines = ["# Resultado do benchmark\n", "| modelo | média (s) | pior (s) |", "|---|---|---|"]
    lines += [f"| {n} | {timing[n]['media_s']:.2f} | {timing[n]['max_s']:.2f} |" for n in names]
    for r in results.values():
        lines += ["", f"### {r['id']} ({r['tipo']})", f"> {r['text']}", ""]
        lines += [f"- **{n}**: {r['out'][n]}" for n in names]
    (ROOT / "bench/results.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
