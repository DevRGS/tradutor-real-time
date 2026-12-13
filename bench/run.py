"""Benchmark do tradutor: roda o corpus de teste com o mesmo código e prompt usados pelo app.

Uso:
  uv run bench/run.py                              # modelo padrão do app
  uv run bench/run.py gemma3:1b-it-q8_0 outro:1b   # compara modelos do Ollama

Saída: bench/results.json e bench/results.md (traduções lado a lado e tempos).
"""

import json
import statistics
import sys
import time
from pathlib import Path

from tradutor.translate import Translator

ROOT = Path(__file__).resolve().parent.parent
CORPUS = json.loads((ROOT / "bench/corpus.json").read_text())
OLLAMA_URL = "http://localhost:11434"
DEFAULT_MODELS = ["gemma3:1b-it-q8_0"]


def main() -> None:
    models = sys.argv[1:] or DEFAULT_MODELS
    results = {c["id"]: {**c, "out": {}} for c in CORPUS}
    timing = {}
    for model in models:
        tr = Translator(OLLAMA_URL, model)
        tr.warm_up()  # carrega o modelo antes de medir
        times = []
        for c in CORPUS:
            t0 = time.perf_counter()
            out = "".join(tr.translate_stream(c["text"])).strip()
            times.append(time.perf_counter() - t0)
            results[c["id"]]["out"][model] = out
            print(f"[{model}] {c['id']}: {out}", flush=True)
        timing[model] = {"media_s": statistics.mean(times), "max_s": max(times)}

    (ROOT / "bench/results.json").write_text(
        json.dumps({"timing": timing, "results": list(results.values())}, ensure_ascii=False, indent=2)
    )
    lines = ["# Resultado do benchmark\n", "| modelo | média (s) | pior (s) |", "|---|---|---|"]
    lines += [f"| {m} | {timing[m]['media_s']:.2f} | {timing[m]['max_s']:.2f} |" for m in models]
    for r in results.values():
        lines += ["", f"### {r['id']} ({r['tipo']})", f"> {r['text']}", ""]
        lines += [f"- **{m}**: {r['out'][m]}" for m in models]
    (ROOT / "bench/results.md").write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
