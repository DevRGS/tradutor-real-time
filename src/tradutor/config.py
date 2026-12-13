"""Configuração do usuário em ~/.config/tradutor/config.toml (criada na primeira execução)."""

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "tradutor"
CONFIG_FILE = CONFIG_DIR / "config.toml"

DEFAULT_TOML = """\
# Configuração do Tradutor. Apague este arquivo para restaurar os padrões.

[atalhos]
# Formato do portal XDG: LOGO = tecla Meta/Windows, depois SHIFT, CTRL, ALT e a tecla.
# Estes valores são só a SUGESTÃO enviada ao KDE na primeira vez. Depois disso, quem manda é
# Configurações do Sistema > Teclado > Atalhos > Tradutor (é lá que se troca o atalho).
janela = "LOGO+s"
texto = "LOGO+SHIFT+t"

[tradutor]
modelo = "gemma3:1b-it-q8_0"
ollama_url = "http://localhost:11434"

[janela]
largura = 520
tamanho_fonte = 12
mostrar_original = true

[vocabulario]
# Tabela "palavra → tradução" abaixo da tradução, só quando o texto está em inglês.
ativo = true
max_palavras = 40
"""

# Padrão da versão anterior: se o arquivo do usuário for idêntico a ele, é atualizado sozinho.
_PREVIOUS_DEFAULTS = [
    '# Configuração do Tradutor. Apague este arquivo para restaurar os padrões.\n\n[atalhos]\n# Formato do portal XDG: LOGO = tecla Meta/Windows, depois SHIFT, CTRL, ALT e a tecla.\n# Estes valores são só a SUGESTÃO enviada ao KDE na primeira vez. Depois disso, quem manda é\n# Configurações do Sistema > Teclado > Atalhos > Tradutor (é lá que se troca o atalho).\nregiao = "LOGO+SHIFT+d"\ntexto = "LOGO+SHIFT+t"\n\n[tradutor]\nmodelo = "gemma3:1b-it-q8_0"\nollama_url = "http://localhost:11434"\n\n[janela]\nlargura = 520\ntamanho_fonte = 12\nmostrar_original = true\n',
]


@dataclass
class Config:
    atalho_janela: str
    atalho_texto: str
    modelo: str
    ollama_url: str
    largura: int
    tamanho_fonte: int
    mostrar_original: bool
    vocab_ativo: bool
    vocab_max: int


def load() -> Config:
    if not CONFIG_FILE.exists() or CONFIG_FILE.read_text() in _PREVIOUS_DEFAULTS:
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(DEFAULT_TOML)
    defaults = tomllib.loads(DEFAULT_TOML)
    user = tomllib.loads(CONFIG_FILE.read_text())

    def get(section: str, key: str):
        return user.get(section, {}).get(key, defaults[section][key])

    return Config(
        atalho_janela=get("atalhos", "janela"),
        atalho_texto=get("atalhos", "texto"),
        modelo=get("tradutor", "modelo"),
        ollama_url=get("tradutor", "ollama_url").rstrip("/"),
        largura=int(get("janela", "largura")),
        tamanho_fonte=int(get("janela", "tamanho_fonte")),
        mostrar_original=bool(get("janela", "mostrar_original")),
        vocab_ativo=bool(get("vocabulario", "ativo")),
        vocab_max=int(get("vocabulario", "max_palavras")),
    )
