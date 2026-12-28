"""Windows: atajo global de parada de emergencia (Ctrl+F11 o una reserva) en un hilo propio."""
from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from core import winapi

log = logging.getLogger("wallboard.hotkey")

_HOTKEY_ID = 1
_VK_F11, _VK_F12 = 0x7A, 0x7B
_CTRL_ALT = winapi.MOD_CONTROL | winapi.MOD_ALT | winapi.MOD_NOREPEAT
# Se usa la primera combinación libre.
CANDIDATES = (
    ("Ctrl + F11", winapi.MOD_CONTROL | winapi.MOD_NOREPEAT, _VK_F11),
    ("Ctrl + Alt + F11", _CTRL_ALT, _VK_F11),
    ("Ctrl + Alt + Shift + F12", _CTRL_ALT | winapi.MOD_SHIFT, _VK_F12))
HOTKEY_LABEL = CANDIDATES[0][0]


class EmergencyHotkey:
    """RegisterHotKey y UnregisterHotKey deben ocurrir en el mismo hilo."""

    def __init__(self, on_trigger: Callable[[], None]) -> None:
        self._on_trigger = on_trigger
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._registered = False
        self.label = HOTKEY_LABEL

    @property
    def active(self) -> bool:
        return self._registered

    def start(self) -> bool:
        """Registra el atajo; False si otra aplicación ya lo está usando."""
        if self._registered:
            return True
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name="hotkey", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=2)
        return self._registered

    def stop(self) -> None:
        thread = self._thread
        if thread and thread.is_alive() and thread is not threading.current_thread():
            winapi.post_quit(self._thread_id)
            thread.join(timeout=2)

    def _run(self) -> None:
        self._thread_id = winapi.current_thread_id()
        winapi.ensure_message_queue()
        for label, modifiers, key in CANDIDATES:
            try:
                winapi.register_hotkey(_HOTKEY_ID, modifiers, key)
            except OSError as exc:
                log.warning("%s está ocupado: %s", label, exc)
                continue
            self.label = label
            break
        else:
            log.error("No hay ninguna combinación libre para la parada de emergencia")
            self._ready.set()
            return

        self._registered = True
        log.info("Parada de emergencia: %s", self.label)
        self._ready.set()
        triggered = False
        try:
            while (message := winapi.wait_message()) is not None:
                if message == (winapi.WM_HOTKEY, _HOTKEY_ID):
                    triggered = True
                    break
        except OSError:
            log.exception("Falló el bucle de mensajes del atajo")
        finally:
            winapi.unregister_hotkey(_HOTKEY_ID)
            self._registered = False
        if triggered:
            self._on_trigger()
