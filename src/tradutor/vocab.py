"""Tabela de vocabulário: cada palavra em inglês do texto com a tradução no sentido usado ali."""

import json
import re

from .translate import Translator

# Palavras muito comuns em inglês, usadas só para detectar se o texto está em inglês.
_EN_COMMON = set(
    "the a an and or but to of in on at for with from by is are was were be been am do does did "
    "have has had will would can could should not no yes you i he she it we they me my your his her "
    "our their this that these those there here what who how why when where if so just all".split()
)
_WORD = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*")

SYSTEM_PROMPT = (
    "Você é um dicionário de inglês para português do Brasil, feito para estudantes. "
    "Para cada palavra pedida, escreva só a tradução curta (1 a 3 palavras) no sentido em que ela aparece na frase. "
    "Não escreva a classe gramatical. Use parênteses apenas para palavras gramaticais sem tradução direta, "
    "como 'did' (auxiliar do passado). Contrações viram a forma completa traduzida (won't → não vai)."
)

# Exemplos que ensinam o estilo (o formato em si é garantido pelo schema JSON).
_EXAMPLES = [
    ("Did you find the key? We need to leave now.", {
        "did": "(auxiliar do passado)", "you": "você", "find": "encontrar", "the": "o, a",
        "key": "chave", "we": "nós", "need": "precisar", "to": "(partícula do infinitivo)",
        "leave": "sair, ir embora", "now": "agora",
    }),
    ("She stood close to the door because it wasn't safe outside.", {
        "she": "ela", "stood": "ficou (de pé)", "close": "perto", "to": "de, a", "the": "o, a",
        "door": "porta", "because": "porque", "it": "(sujeito neutro)", "wasn't": "não era, não estava",
        "safe": "seguro", "outside": "lá fora",
    }),
]


def is_english(text: str) -> bool:
    words = [w.lower() for w in _WORD.findall(text)]
    letters = sum(c.isalpha() for c in text)
    if len(words) < 1 or letters == 0:
        return False
    ascii_letters = sum(c.isascii() and c.isalpha() for c in text)
    if ascii_letters / letters < 0.95:  # alemão (ä, ß…), japonês, coreano etc.
        return False
    if len(words) <= 3:
        return True
    return sum(w in _EN_COMMON for w in words) / len(words) >= 0.12


def extract_words(text: str, limit: int) -> list[str]:
    """Palavras únicas, em minúsculas, na ordem em que aparecem."""
    seen: dict[str, None] = {}
    for w in _WORD.findall(text):
        w = w.replace("’", "'")
        key = w if (w.isupper() and len(w) > 1 and not text.isupper()) else w.lower()  # mantém siglas (USA, NASA)
        if len(key) >= 1 and key not in seen:
            seen[key] = None
        if len(seen) >= limit:
            break
    return list(seen)


def _user_msg(text: str, words: list[str]) -> str:
    return f"Frase: {text}\n\nPalavras: {', '.join(words)}"


def glossary(translator: Translator, text: str, words: list[str]) -> list[tuple[str, str]]:
    if not words:
        return []
    schema = {
        "type": "object",
        "properties": {w: {"type": "string"} for w in words},
        "required": words,
        "additionalProperties": False,
    }
    payload = {
        "model": translator.model,
        "stream": False,
        "think": False,
        "keep_alive": -1,
        "format": schema,
        "options": {"temperature": 0, "num_predict": 40 + 16 * len(words), "num_ctx": 4096},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            *[m for ex_text, ex in _EXAMPLES for m in (
                {"role": "user", "content": _user_msg(ex_text, list(ex))},
                {"role": "assistant", "content": json.dumps(ex, ensure_ascii=False)},
            )],
            {"role": "user", "content": _user_msg(text[:1500], words)},
        ],
    }
    r = translator.post_chat(payload)
    data = json.loads(r.json()["message"]["content"])
    return [(w, str(data.get(w, "")).strip()) for w in words]
