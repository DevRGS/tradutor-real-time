"""Tradutor: fica na bandeja; atalhos globais traduzem uma área da tela (arrastando) ou o texto selecionado.

Uso:
  tradutor              inicia o app (ou não faz nada se já estiver aberto)
  tradutor --selecionar pede ao app aberto para traduzir uma área da tela
  tradutor --texto      pede ao app aberto para traduzir o texto selecionado
  tradutor --traduzir "texto"   traduz o texto dado (útil para testar)
  tradutor --sair       fecha o app aberto
"""

import argparse
import logging
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QAction, QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import capture, config
from .desktop import APP_ID, Desktop
from .ocr import OCR
from .popup import Popup
from .selector import RegionSelector
from .translate import TranslationError, Translator
from .vocab import extract_words, glossary, is_english

log = logging.getLogger("tradutor")
SOCKET_NAME = f"tradutor-{os.getuid()}"
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "tradutor"
ICON = "preferences-desktop-locale"


def _trigger_label(trigger: str) -> str:
    """'LOGO+SHIFT+d' -> 'Meta+Shift+D'."""
    names = {"LOGO": "Meta", "SHIFT": "Shift", "CTRL": "Ctrl", "ALT": "Alt"}
    return "+".join(names.get(p.upper(), p.upper()) for p in trigger.split("+"))


OWN_PYTHON = Path(sys.prefix) / "bin" / "tradutor-python"


def ensure_own_interpreter() -> None:
    """Roda o app com um executável só dele (cópia do Python dentro do .venv).

    O KWin só libera a captura de janela para o executável declarado num .desktop com
    X-KDE-DBUS-Restricted-Interfaces. Com uma cópia própria, a permissão vale só para o
    Tradutor, e não para qualquer programa Python do sistema.
    """
    if Path(sys.executable) == OWN_PYTHON or os.environ.get("TRADUTOR_SEM_REEXEC"):
        return
    source = Path(os.path.realpath(sys.executable))
    st = source.stat()
    if not OWN_PYTHON.exists() or OWN_PYTHON.stat().st_size != st.st_size or OWN_PYTHON.stat().st_mtime != st.st_mtime:
        shutil.copy2(source, OWN_PYTHON)  # copy2 preserva a data: detecta quando o uv atualizar o Python
    os.execv(OWN_PYTHON, [str(OWN_PYTHON), "-m", "tradutor.app", *sys.argv[1:]])


def install_desktop_file() -> None:
    """O .desktop identifica o app para o portal de atalhos e autoriza a captura de janela no KWin."""
    apps = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "applications"
    content = (
        "[Desktop Entry]\nType=Application\nName=Tradutor\n"
        "Comment=Traduz para português do Brasil o texto selecionado ou uma janela\n"
        f"Exec={OWN_PYTHON} -m tradutor.app\nIcon={ICON}\nTerminal=false\nCategories=Utility;\n"
        "X-KDE-DBUS-Restricted-Interfaces=org.kde.KWin.ScreenShot2\n"
    )
    f = apps / f"{APP_ID}.desktop"
    if not f.exists() or f.read_text() != content:
        apps.mkdir(parents=True, exist_ok=True)
        f.write_text(content)
        # o KWin consulta o cache de .desktop (ksycoca): atualiza já
        subprocess.run(["kbuildsycoca6"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


class Bridge(QObject):
    """Sinais para trazer eventos de outros threads para o thread da interface."""
    shortcut = Signal(str)
    status = Signal(str, bool)
    job_start = Signal(int, str, str)  # geração, status, original
    job_piece = Signal(int, str)
    job_done = Signal(int, str)
    job_message = Signal(int, str, str)
    job_update = Signal(int, str, str)  # geração, status, original (janela já aberta)
    vocab_loading = Signal(int)
    vocab_done = Signal(int, list)  # geração, [(palavra, tradução)]
    show_selector = Signal(int, object)  # geração, imagem da tela (BGR)


class App:
    def __init__(self, qapp: QApplication, cfg: config.Config):
        self.qapp = qapp
        self.cfg = cfg
        self.bridge = Bridge()
        self.ocr = OCR()
        self.translator = Translator(cfg.ollama_url, cfg.modelo)
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="job")
        self._gen = 0
        self._gen_lock = threading.Lock()

        self.popup = Popup(cfg.largura, cfg.tamanho_fonte, cfg.mostrar_original)
        self.popup.copy_requested.connect(self._copy)

        b = self.bridge
        b.shortcut.connect(self.on_shortcut)
        b.status.connect(self._on_status)
        b.job_start.connect(lambda g, s, o: self._current(g) and self.popup.start(s, o))
        b.job_piece.connect(lambda g, p: self._current(g) and self.popup.append(p))
        b.job_done.connect(lambda g, s: self._current(g) and self.popup.finish(s))
        b.job_message.connect(lambda g, s, t: self._current(g) and self.popup.message(s, t))
        b.job_update.connect(lambda g, s, o: self._current(g) and (self.popup.set_status(s), self.popup.set_original(o)))
        b.vocab_loading.connect(lambda g: self._current(g) and self.popup.vocab_loading())
        b.vocab_done.connect(lambda g, pairs: self._current(g) and self.popup.set_vocab(pairs))
        b.show_selector.connect(self._show_selector)
        self._selector: RegionSelector | None = None

        labels = {"janela": _trigger_label(cfg.atalho_janela), "texto": _trigger_label(cfg.atalho_texto)}
        self.tray = QSystemTrayIcon(QIcon.fromTheme(ICON, QIcon.fromTheme("edit-paste")))
        self.tray.setToolTip("Tradutor (iniciando…)")
        menu = QMenu()
        for key, text in (("janela", "Selecionar área para traduzir"), ("texto", "Traduzir texto selecionado")):
            act = QAction(f"{text}  ({labels[key]})" if key in labels else text, menu)
            act.triggered.connect(lambda _=False, k=key: self.on_shortcut(k))
            menu.addAction(act)
        menu.addSeparator()
        quit_act = QAction("Sair", menu)
        quit_act.triggered.connect(self.quit)
        menu.addAction(quit_act)
        self._menu = menu
        self.tray.setContextMenu(menu)
        self.tray.show()

        self.desktop = Desktop(
            {
                "janela": ("Selecionar área da tela para traduzir", cfg.atalho_janela),
                "texto": ("Traduzir texto selecionado", cfg.atalho_texto),
            },
            on_activated=b.shortcut.emit,
            on_status=b.status.emit,
        )
        self.desktop.start()
        threading.Thread(target=self._warm_up, name="warmup", daemon=True).start()
        if not capture.has_wl_clipboard():
            log.warning("wl-clipboard ausente: atalho de texto usará só o Ctrl+C (via Klipper)")

    # ---------- infraestrutura ----------
    def _warm_up(self) -> None:
        try:
            self.translator.warm_up()
            self.ocr.load()
            log.info("modelos carregados")
        except TranslationError as e:
            self.bridge.status.emit(str(e), True)
        except Exception as e:  # noqa: BLE001
            log.exception("falha ao carregar modelos")
            self.bridge.status.emit(f"Falha ao carregar modelos: {e}", True)

    def _on_status(self, msg: str, is_error: bool) -> None:
        log.log(logging.ERROR if is_error else logging.INFO, msg)
        if is_error:
            self.tray.showMessage("Tradutor", msg, QSystemTrayIcon.Warning, 8000)
        else:
            self.tray.setToolTip(f"Tradutor\n{msg}")

    def _new_gen(self) -> int:
        with self._gen_lock:
            self._gen += 1
            return self._gen

    def _current(self, gen: int) -> bool:
        return gen == self._gen

    def _copy(self, text: str) -> None:
        if text.strip():
            ok = capture.copy_to_clipboard(text)
            self.popup.set_status("Copiado ✓" if ok else "Não consegui copiar")

    def quit(self) -> None:
        self._new_gen()  # cancela tradução em andamento
        self.popup.hide()
        self.tray.hide()
        self.desktop.stop()
        self.translator.unload()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.qapp.quit()

    # ---------- ações ----------
    def on_shortcut(self, shortcut_id: str) -> None:
        log.info("atalho: %s", shortcut_id)
        gen = self._new_gen()
        if shortcut_id == "janela":
            if self._selector is not None:  # atalho de novo com a seleção aberta: ignora
                return
            popup_was_visible = self.popup.isVisible()
            self.popup.hide()  # não aparecer na tela congelada
            self.pool.submit(self._job_select, gen, popup_was_visible)
        elif shortcut_id == "texto":
            self.pool.submit(self._job_text, gen)

    def translate_text(self, text: str) -> None:
        gen = self._new_gen()
        self.pool.submit(self._translate, gen, text)

    def _job_select(self, gen: int, popup_was_visible: bool) -> None:
        if popup_was_visible:
            time.sleep(0.15)  # dá tempo do compositor tirar a janelinha da tela
        try:
            img = self.desktop.capture_screen()
        except Exception as e:  # noqa: BLE001
            log.exception("captura da tela falhou")
            self.bridge.job_start.emit(gen, "Erro", "")
            self.bridge.job_message.emit(gen, "Erro na captura", str(e))
            return
        if self._current(gen):
            self.bridge.show_selector.emit(gen, img)

    def _show_selector(self, gen: int, img) -> None:
        if not self._current(gen):
            return
        sel = RegionSelector(img)
        self._selector = sel

        def done(crop):
            self._selector = None
            if crop is not None and self._current(gen):
                self.pool.submit(self._ocr_and_translate, gen, crop, "Não encontrei texto nessa área.")

        sel.finished.connect(done)
        sel.start()

    def _ocr_and_translate(self, gen: int, image, empty_msg: str) -> None:
        self.bridge.job_start.emit(gen, "Lendo o texto…", "")
        try:
            text = self.ocr.read(image)
            log.debug("OCR: %r", text)
        except Exception as e:  # noqa: BLE001
            log.exception("OCR falhou")
            self.bridge.job_message.emit(gen, "Erro no OCR", str(e))
            return
        if not text.strip():
            self.bridge.job_message.emit(gen, "Nada encontrado", empty_msg)
            return
        self._translate(gen, text, already_open=True)

    def _job_text(self, gen: int) -> None:
        text, origem = capture.selected_text()
        if not text.strip():
            dica = "Selecione um texto e aperte o atalho de novo."
            if not capture.has_wl_clipboard():
                dica = "Copie o texto (Ctrl+C) e aperte o atalho de novo.\n(Instale o wl-clipboard para usar só a seleção.)"
            self.bridge.job_start.emit(gen, "Nada selecionado", "")
            self.bridge.job_message.emit(gen, "Nada selecionado", dica)
            return
        self._translate(gen, text)

    def _translate(self, gen: int, text: str, already_open: bool = False) -> None:
        if already_open:  # janela já aberta no cursor (print): só mostra o texto lido
            self.bridge.job_update.emit(gen, "Traduzindo…", text)
        else:
            self.bridge.job_start.emit(gen, "Traduzindo…", text)
        out = []
        try:
            for piece in self.translator.translate_stream(text, cancelled=lambda: not self._current(gen)):
                out.append(piece)
                self.bridge.job_piece.emit(gen, piece)
        except TranslationError as e:
            self.bridge.job_message.emit(gen, "Erro", str(e))
            return
        except Exception as e:  # noqa: BLE001
            log.exception("tradução falhou")
            self.bridge.job_message.emit(gen, "Erro na tradução", str(e))
            return
        if not self._current(gen):
            return
        result = "".join(out).strip()
        copied = capture.copy_to_clipboard(result) if result else False
        self.bridge.job_done.emit(gen, "Copiado para o clipboard ✓" if copied else "Pronto")
        if self.cfg.vocab_ativo and is_english(text):
            self._vocab(gen, text)

    def _vocab(self, gen: int, text: str) -> None:
        words = extract_words(text, self.cfg.vocab_max)
        if not words:
            return
        self.bridge.vocab_loading.emit(gen)
        try:
            pairs = glossary(self.translator, text, words)
        except Exception:  # noqa: BLE001 - a tradução já está na tela; o vocabulário é extra
            log.exception("vocabulário falhou")
            pairs = []
        if self._current(gen):
            self.bridge.vocab_done.emit(gen, pairs)


def _send_to_running(cmd: str) -> bool:
    sock = QLocalSocket()
    sock.connectToServer(SOCKET_NAME)
    if not sock.waitForConnected(300):
        return False
    sock.write(cmd.encode())
    sock.waitForBytesWritten(1000)
    sock.disconnectFromServer()
    return True


def main() -> None:
    ensure_own_interpreter()
    parser = argparse.ArgumentParser(prog="tradutor", description="Tradutor para PT-BR com atalho global.")
    g = parser.add_mutually_exclusive_group()
    g.add_argument("--selecionar", action="store_true", help="traduz uma área da tela (arrastando)")
    g.add_argument("--texto", action="store_true", help="traduz o texto selecionado")
    g.add_argument("--traduzir", metavar="TEXTO", help="traduz o texto dado")
    g.add_argument("--sair", action="store_true", help="fecha o app aberto")
    parser.add_argument("-v", "--verbose", action="store_true")
    args = parser.parse_args()

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.StreamHandler(), logging.FileHandler(STATE_DIR / "tradutor.log")],
    )
    for noisy in ("httpx", "httpcore", "RapidOCR"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    cmd = "janela" if args.selecionar else "texto" if args.texto else "sair" if args.sair else (
        "traduzir:" + args.traduzir if args.traduzir else "")

    qapp = QApplication(sys.argv)
    qapp.setApplicationName("Tradutor")
    qapp.setDesktopFileName(APP_ID)  # vira o app_id do Wayland, usado pelo script do KWin
    qapp.setQuitOnLastWindowClosed(False)

    if _send_to_running(cmd or "ping"):
        if not cmd:
            print("O Tradutor já está aberto.")
        return
    if args.sair:
        print("O Tradutor não está aberto.")
        return

    install_desktop_file()
    app = App(qapp, config.load())

    server = QLocalServer()
    QLocalServer.removeServer(SOCKET_NAME)
    server.listen(SOCKET_NAME)

    def dispatch(msg: str) -> None:
        if msg in ("janela", "texto"):
            app.on_shortcut(msg)
        elif msg == "sair":
            app.quit()
        elif msg == "cancelar" and app._selector is not None:  # fecha a seleção aberta (testes)
            app._selector._finish(None)
        elif msg.startswith("traduzir:"):
            app.translate_text(msg.removeprefix("traduzir:"))

    def on_connection():
        conn = server.nextPendingConnection()

        conn.readyRead.connect(lambda: dispatch(bytes(conn.readAll()).decode()))

    server.newConnection.connect(on_connection)
    if cmd:  # comando dado já na primeira execução: roda depois que a interface subir
        QTimer.singleShot(1500, lambda: dispatch(cmd))

    signal.signal(signal.SIGINT, lambda *_: app.quit())
    signal.signal(signal.SIGTERM, lambda *_: app.quit())
    timer = QTimer()  # deixa o Python tratar sinais enquanto o Qt roda
    timer.start(300)
    timer.timeout.connect(lambda: None)

    sys.exit(qapp.exec())


if __name__ == "__main__":
    main()
