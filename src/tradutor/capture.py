"""Texto selecionado (entrada) e clipboard (saída) no KDE/Wayland."""

import shutil
import subprocess


def _run(cmd: list[str]) -> str | None:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=3)
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None
    return r.stdout if r.returncode == 0 else None


def _klipper_get() -> str | None:
    out = _run(["qdbus6", "org.kde.klipper", "/klipper", "org.kde.klipper.klipper.getClipboardContents"])
    return out.rstrip("\n") if out is not None else None


def selected_text() -> tuple[str, str]:
    """Texto selecionado (seleção primária do Wayland); se vazio, o conteúdo do Ctrl+C.

    Retorna (texto, origem). Num app sem foco o Qt não consegue ler a seleção no Wayland,
    por isso usamos o wl-paste (protocolo data-control) ou, sem ele, o Klipper (só o Ctrl+C).
    """
    if shutil.which("wl-paste"):
        for args, origem in ((["--primary"], "seleção"), ([], "clipboard")):
            out = _run(["wl-paste", "--no-newline", "--type", "text", *args])
            if out and out.strip():
                return out, origem
        return "", "seleção"
    out = _klipper_get()
    return (out or ""), "clipboard"


def copy_to_clipboard(text: str) -> bool:
    if shutil.which("wl-copy"):
        # wl-copy fica em segundo plano servindo o conteúdo; não esperamos ele terminar.
        p = subprocess.Popen(["wl-copy", "--type", "text/plain;charset=utf-8"], stdin=subprocess.PIPE,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        p.communicate(text.encode(), timeout=3)
        return p.returncode == 0
    return _run(["qdbus6", "org.kde.klipper", "/klipper", "org.kde.klipper.klipper.setClipboardContents", text]) is not None


def has_wl_clipboard() -> bool:
    return bool(shutil.which("wl-paste") and shutil.which("wl-copy"))
