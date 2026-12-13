"""Integração com o KDE via D-Bus: atalhos globais (portal XDG) e script de posicionamento do KWin.

Roda num thread próprio com loop asyncio (dbus-fast); avisa o app Qt por callbacks.
"""

import asyncio
import itertools
import logging
import os
import threading
from collections.abc import Callable
from importlib import resources
from pathlib import Path

from dbus_fast import BusType, Message, MessageType, Variant
from dbus_fast.aio import MessageBus
import numpy as np

log = logging.getLogger(__name__)

APP_ID = "tradutor"
PORTAL = "org.freedesktop.portal.Desktop"
PORTAL_PATH = "/org/freedesktop/portal/desktop"
KWIN_SCRIPT_NAME = "tradutor-posicionamento"


class DBusError(Exception):
    pass


def _read_all(fd: int) -> bytes:
    chunks = []
    with os.fdopen(fd, "rb") as f:
        while chunk := f.read(1 << 20):
            chunks.append(chunk)
    return b"".join(chunks)


class Desktop:
    """Atalhos globais + script do KWin, válidos só enquanto o app está aberto."""

    def __init__(self, shortcuts: dict[str, tuple[str, str]], on_activated: Callable[[str], None],
                 on_status: Callable[[str, bool], None]):
        """shortcuts: id -> (descrição, gatilho sugerido no formato XDG, ex. 'LOGO+SHIFT+d')."""
        self.shortcuts = shortcuts
        self.on_activated = on_activated
        self.on_status = on_status  # (mensagem, é_erro)
        self.loop = asyncio.new_event_loop()
        self.bus: MessageBus | None = None
        self.session: str | None = None
        self._pending: dict[str, asyncio.Future] = {}
        self._tokens = itertools.count(1)
        self._thread = threading.Thread(target=self._run, name="dbus", daemon=True)

    # ---------- ciclo de vida ----------
    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        if not self.loop.is_running():
            return
        fut = asyncio.run_coroutine_threadsafe(self._shutdown(), self.loop)
        try:
            fut.result(timeout=3)
        except Exception as e:  # noqa: BLE001 - encerrando de qualquer jeito
            log.warning("erro ao encerrar D-Bus: %s", e)
        self.loop.call_soon_threadsafe(self.loop.stop)
        self._thread.join(timeout=2)

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.create_task(self._setup())
        self.loop.run_forever()

    async def _setup(self) -> None:
        try:
            self.bus = await MessageBus(bus_type=BusType.SESSION, negotiate_unix_fd=True).connect()
            self.bus.add_message_handler(self._on_message)
            await self._add_match("type='signal',interface='org.freedesktop.portal.Request',member='Response'")
            await self._add_match("type='signal',interface='org.freedesktop.portal.GlobalShortcuts',member='Activated'")
        except Exception as e:  # noqa: BLE001
            self.on_status(f"Sem conexão com o D-Bus: {e}", True)
            return
        try:
            await self._load_kwin_script()
        except Exception as e:  # noqa: BLE001 - sem o script a janela só não fica perto do cursor
            log.warning("script do KWin não carregado: %s", e)
            self.on_status("Não consegui carregar o script do KWin; a janela pode abrir longe do cursor.", True)
        try:
            await self._bind_shortcuts()
        except Exception as e:  # noqa: BLE001
            log.exception("falha ao registrar atalhos")
            self.on_status(f"Não consegui registrar os atalhos globais: {e}", True)

    async def _shutdown(self) -> None:
        if not self.bus:
            return
        if self.session:  # fecha a sessão: o KDE deixa de mandar os atalhos para nós
            await self._call(PORTAL, self.session, "org.freedesktop.portal.Session", "Close", "", [], check=False)
        await self._call("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "unloadScript", "s",
                         [KWIN_SCRIPT_NAME], check=False)
        self.bus.disconnect()

    # ---------- utilitários D-Bus ----------
    async def _call(self, dest: str, path: str, iface: str, member: str, sig: str, body: list, check: bool = True):
        reply = await self.bus.call(Message(destination=dest, path=path, interface=iface, member=member,
                                            signature=sig, body=body))
        if reply.message_type == MessageType.ERROR:
            if check:
                raise DBusError(f"{member}: {reply.error_name}: {reply.body[0] if reply.body else ''}")
            return None
        return reply.body

    async def _add_match(self, rule: str) -> None:
        await self._call("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "AddMatch", "s", [rule])

    def _on_message(self, msg: Message) -> None:
        if msg.message_type != MessageType.SIGNAL:
            return
        if msg.interface == "org.freedesktop.portal.Request" and msg.member == "Response":
            fut = self._pending.pop(msg.path, None)
            if fut and not fut.done():
                fut.set_result((msg.body[0], msg.body[1]))
        elif msg.interface == "org.freedesktop.portal.GlobalShortcuts" and msg.member == "Activated":
            session, shortcut_id = msg.body[0], msg.body[1]
            if session == self.session:
                self.on_activated(shortcut_id)

    async def _portal_request(self, iface: str, member: str, sig: str, body_before_options: list,
                              options: dict, timeout: float | None = 30) -> dict:
        """Chama um método do portal que responde pelo sinal Request.Response."""
        token = f"tradutor{next(self._tokens)}"
        sender = self.bus.unique_name[1:].replace(".", "_")
        path = f"{PORTAL_PATH}/request/{sender}/{token}"
        fut = self.loop.create_future()
        self._pending[path] = fut
        await self._call(PORTAL, PORTAL_PATH, iface, member, sig,
                         [*body_before_options, {"handle_token": Variant("s", token), **options}])
        code, results = await asyncio.wait_for(fut, timeout)
        if code != 0:
            raise DBusError(f"{member} recusado (código {code})" if code == 1 else f"{member} falhou (código {code})")
        return results

    # ---------- atalhos globais (portal XDG) ----------
    async def _bind_shortcuts(self) -> None:
        # Apps fora de sandbox precisam se identificar para o portal antes de qualquer chamada.
        await self._call(PORTAL, PORTAL_PATH, "org.freedesktop.host.portal.Registry", "Register", "sa{sv}",
                         [APP_ID, {}], check=False)
        res = await self._portal_request("org.freedesktop.portal.GlobalShortcuts", "CreateSession", "a{sv}", [],
                                         {"session_handle_token": Variant("s", "tradutor_sessao")})
        self.session = res["session_handle"].value
        shortcuts = [[sid, {"description": Variant("s", desc), "preferred_trigger": Variant("s", trigger)}]
                     for sid, (desc, trigger) in self.shortcuts.items()]
        # Na primeira vez o KDE abre uma janela para confirmar os atalhos: sem timeout.
        res = await self._portal_request("org.freedesktop.portal.GlobalShortcuts", "BindShortcuts",
                                         "oa(sa{sv})sa{sv}", [self.session, shortcuts, ""], {}, timeout=None)
        bound = {sid: props.get("trigger_description", Variant("s", "")).value
                 for sid, props in res.get("shortcuts", Variant("a(sa{sv})", [])).value}
        desc = ", ".join(f"{self.shortcuts[s][0]}: {t or 'sem tecla'}" for s, t in bound.items() if s in self.shortcuts)
        self.on_status(f"Atalhos ativos. {desc}", False)

    # ---------- captura de janela (KWin ScreenShot2) ----------
    def capture_screen(self, timeout: float = 10) -> np.ndarray:
        """Imagem (BGR) da tela onde está o mouse, para congelar a tela durante a seleção.

        Bloqueia o thread que chamou. Exige X-KDE-DBUS-Restricted-Interfaces=org.kde.KWin.ScreenShot2
        no .desktop do executável.
        """
        if not self.bus:
            raise DBusError("D-Bus ainda não conectado")
        return asyncio.run_coroutine_threadsafe(self._capture_active_screen(), self.loop).result(timeout)

    async def _capture_active_screen(self) -> np.ndarray:
        r, w = os.pipe()
        reader = self.loop.run_in_executor(None, _read_all, r)
        try:
            options = {"include-cursor": Variant("b", False), "native-resolution": Variant("b", True)}
            reply = await self.bus.call(Message(
                destination="org.kde.KWin", path="/org/kde/KWin/ScreenShot2", interface="org.kde.KWin.ScreenShot2",
                member="CaptureActiveScreen", signature="a{sv}h", body=[options, 0], unix_fds=[w]))
        finally:
            os.close(w)
        data = await reader
        if reply.message_type == MessageType.ERROR:
            if reply.error_name.endswith("NoAuthorized"):
                raise DBusError("O KWin não autorizou a captura. Abra o Tradutor pelo menu do KDE ou por `uv run tradutor`.")
            raise DBusError(f"{reply.error_name}: {reply.body[0] if reply.body else ''}")
        meta = {k: v.value for k, v in reply.body[0].items()}
        width, height, stride = meta["width"], meta["height"], meta["stride"]
        # Formatos 4/5/6 do QImage (RGB32/ARGB32/ARGB32 pré-multiplicado): bytes em ordem BGRA.
        if meta.get("format") not in (4, 5, 6):
            raise DBusError(f"Formato de imagem inesperado do KWin: {meta.get('format')}")
        img = np.frombuffer(data, dtype=np.uint8, count=stride * height).reshape(height, stride)[:, : width * 4]
        return np.ascontiguousarray(img.reshape(height, width, 4)[:, :, :3])

    # ---------- script do KWin ----------
    async def _load_kwin_script(self) -> None:
        script = Path(str(resources.files("tradutor") / "kwin_placement.js"))
        await self._call("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "unloadScript", "s",
                         [KWIN_SCRIPT_NAME], check=False)
        (script_id,) = await self._call("org.kde.KWin", "/Scripting", "org.kde.kwin.Scripting", "loadScript", "ss",
                                        [str(script), KWIN_SCRIPT_NAME])
        if script_id < 0:
            raise DBusError("KWin recusou o script")
        await self._call("org.kde.KWin", f"/Scripting/Script{script_id}", "org.kde.kwin.Script", "run", "", [])
