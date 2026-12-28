"""Motor que decide cuándo emitir cada pulso, en un hilo secundario."""
from __future__ import annotations

import copy
import logging
import random
import threading
import time
from datetime import datetime
from enum import Enum

from core.config import MODE_BOTH, MODE_KEYBOARD, MODE_MOUSE, AppConfig
from core.idle_tracker import IdleTracker
from core.input_adapters import InputAdapter, KeyboardAdapter, MouseAdapter, PulseContext
from core.monitors import find_monitor, list_monitors

log = logging.getLogger("wallboard.motor")

POLL_S = 0.1


class EngineState(Enum):
    STOPPED = "Detenido"
    WAITING = "Esperando"
    RUNNING = "Ejecutando"
    PAUSED = "Pausado por usuario"


class Scheduler:
    def __init__(self, tracker: IdleTracker, config: AppConfig) -> None:
        self._tracker = tracker
        self._mouse: InputAdapter = MouseAdapter()
        self._keyboard: InputAdapter = KeyboardAdapter()
        self._lock = threading.Lock()
        self._pulse_lock = threading.Lock()  # un solo pulso a la vez
        self._config = config
        self._revision = 0
        self._stop = threading.Event()
        self._paused = threading.Event()
        self._thread: threading.Thread | None = None
        self._test_stop = threading.Event()
        self._test_thread: threading.Thread | None = None
        self._state = EngineState.STOPPED
        self._detail = ""
        self.apply_config(config)

    # --- Estado -----------------------------------------------------------
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    @property
    def paused(self) -> bool:
        return self._paused.is_set()

    @property
    def testing(self) -> bool:
        return self._test_thread is not None and self._test_thread.is_alive()

    @property
    def status(self) -> tuple[EngineState, str]:
        with self._lock:
            return self._state, self._detail

    def _set_status(self, state: EngineState, detail: str = "") -> None:
        with self._lock:
            self._state, self._detail = state, detail

    def _snapshot(self) -> tuple[AppConfig, int]:
        with self._lock:
            return self._config, self._revision

    def apply_config(self, config: AppConfig) -> None:
        """Aplica una copia; surte efecto de inmediato aunque el motor esté activo."""
        config = copy.deepcopy(config).validate()
        with self._lock:
            self._config = config
            self._revision += 1
        self._tracker.configure(config.synthetic_tolerance_ms, config.human_detection)

    # --- Control ----------------------------------------------------------
    def start(self) -> None:
        if self.running:
            return
        self._stop = threading.Event()
        self._paused.clear()
        self._set_status(EngineState.WAITING)
        self._thread = threading.Thread(
            target=self._run, args=(self._stop,), name="scheduler", daemon=True)
        self._thread.start()

    def toggle_pause(self) -> bool:
        if self._paused.is_set():
            self._paused.clear()
            log.info("Motor reanudado")
        else:
            self._paused.set()
            log.info("Motor en pausa manual")
        return self._paused.is_set()

    def stop(self) -> None:
        """Detiene el motor y cualquier prueba en curso. Admite cualquier hilo."""
        self._stop.set()
        self._test_stop.set()
        for thread in (self._thread, self._test_thread):
            if thread and thread is not threading.current_thread():
                thread.join(timeout=2)
        self._paused.clear()
        self._set_status(EngineState.STOPPED)

    def test_pulse(self) -> bool:
        """Emite un pulso ahora, sin esperar umbral ni horario."""
        if self.testing:
            return False
        self._test_stop = threading.Event()
        config, _ = self._snapshot()

        def run(stop: threading.Event) -> None:
            log.info("Prueba de 1 pulso")
            self._pulse(config, stop)

        self._test_thread = threading.Thread(
            target=run, args=(self._test_stop,), name="test-pulse", daemon=True)
        self._test_thread.start()
        return True

    # --- Bucle ------------------------------------------------------------
    def _run(self, stop: threading.Event) -> None:
        log.info("Motor iniciado")
        try:
            self._loop(stop)
        except Exception:
            log.exception("El motor se detuvo por un error inesperado")
        finally:
            self._set_status(EngineState.STOPPED)
            log.info("Motor detenido")

    def _loop(self, stop: threading.Event) -> None:
        last_pulse: float | None = None
        interval = 0.0
        revision = -1
        armed = False        # True mientras se supera el umbral
        interrupted = False  # True si una persona cortó un periodo ya habilitado

        while not stop.wait(POLL_S):
            config, current_revision = self._snapshot()
            if current_revision != revision:
                revision = current_revision
                interval = random.uniform(config.interval_min_s, config.interval_max_s)

            if self._paused.is_set():
                self._set_status(EngineState.PAUSED, "pausa manual")
                continue
            if not config.in_schedule(datetime.now().time()):
                self._set_status(
                    EngineState.WAITING,
                    f"fuera de horario {config.schedule_start}-{config.schedule_end}")
                continue

            remaining_idle = config.idle_threshold_s - self._tracker.human_idle_s()
            if remaining_idle > 0:
                if armed:
                    log.info("Actividad humana detectada: envío en pausa")
                    armed = False
                    interrupted = True
                state = EngineState.PAUSED if interrupted else EngineState.WAITING
                self._set_status(state, f"faltan {remaining_idle:.0f} s de inactividad")
                continue
            armed = True
            interrupted = False

            if last_pulse is not None:
                remaining = last_pulse + interval - time.monotonic()
                if remaining > 0:
                    self._set_status(EngineState.WAITING, f"próximo pulso en {remaining:.0f} s")
                    continue

            self._set_status(EngineState.RUNNING)
            self._pulse(config, stop)
            last_pulse = time.monotonic()
            interval = random.uniform(config.interval_min_s, config.interval_max_s)

    def _pulse(self, config: AppConfig, stop: threading.Event) -> None:
        adapters: list[InputAdapter] = []
        if config.mode in (MODE_MOUSE, MODE_BOTH):
            adapters.append(self._mouse)
        if config.mode in (MODE_KEYBOARD, MODE_BOTH):
            adapters.append(self._keyboard)

        with self._pulse_lock:
            try:
                monitors = list_monitors()
                target = None
                if config.monitor_device:
                    target = find_monitor(config.monitor_device, monitors)
                    if target is None:
                        log.warning("Pulso omitido: el monitor destino no está conectado")
                        return
                context = PulseContext(config, monitors, target, stop)
                for adapter in adapters:
                    if stop.is_set():
                        return
                    with self._tracker.synthetic():
                        result = adapter.send(context)
                    log.log(logging.INFO if result.ok else logging.WARNING, result.message)
                    if result.human_detected:
                        self._tracker.note_human()
                        return
            except PermissionError as exc:
                log.warning("Pulso no enviado. %s", exc)
            except OSError as exc:
                # Sesión bloqueada, UAC o ventana elevada: se reintenta luego.
                log.warning("El sistema rechazó el pulso: %s", exc)
            except Exception:
                log.exception("Error inesperado al emitir el pulso")
