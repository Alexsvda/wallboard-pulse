"""Punto de entrada de Wallboard Pulse."""
from __future__ import annotations

import logging
import os
import sys
import threading
from logging.handlers import RotatingFileHandler

from core import native
from core.config import ConfigStore, app_dir

log = logging.getLogger("wallboard")


def setup_logging() -> None:
    log.setLevel(logging.INFO)
    try:
        handler: logging.Handler = RotatingFileHandler(
            app_dir() / "app.log", maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    except OSError:
        # Carpeta de solo lectura: la app funciona igual, sin archivo de log.
        handler = logging.NullHandler()
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s [%(threadName)s] %(message)s"))
    log.addHandler(handler)

    def on_error(exc_type, exc, traceback) -> None:
        log.critical("Error no controlado", exc_info=(exc_type, exc, traceback))

    sys.excepthook = on_error
    threading.excepthook = lambda args: on_error(
        args.exc_type, args.exc_value, args.exc_traceback)


def main() -> int:
    if not native.single_instance():
        return 0  # ya está abierta: se muestra esa ventana y no se duplica

    setup_logging()
    if not native.prepare_process():
        log.warning("No se pudo preparar el proceso (DPI en Windows, App Nap en macOS)")

    # Se importa después de fijar el DPI: customtkinter consulta el escalado.
    from core.idle_tracker import IdleTracker
    from core.scheduler import Scheduler
    from gui.app import App

    store = ConfigStore()
    config = store.load()
    tracker = IdleTracker(config.synthetic_tolerance_ms, config.human_detection)
    scheduler = Scheduler(tracker, config)

    def emergency_stop() -> None:
        # Corre fuera del hilo de la GUI: funciona aunque la GUI esté ocupada.
        log.warning("PARADA DE EMERGENCIA")
        scheduler.stop()
        tracker.stop()

    hotkey = native.EmergencyHotkey(emergency_stop)
    try:
        tracker.start()
        app = App(store, config, tracker, scheduler, hotkey)
        hotkey.start()

        def force_exit() -> None:
            timer = threading.Timer(8, os._exit, args=(0,))
            timer.daemon = True  # no retrasa un cierre normal
            timer.start()

        app.on_exit = force_exit
        app.mainloop()
    except Exception:
        log.exception("Error fatal")
        return 1
    finally:
        scheduler.stop()
        hotkey.stop()
        tracker.stop()
        log.info("Aplicación cerrada")
        logging.shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
