"""Telemetría del cursor e inactividad humana real.

El reloj de inactividad del sistema también se reinicia con la entrada sintética. Para no confundir los eventos
propios con los de una persona se registran las ventanas de tiempo en que la app
emitió entrada, más una tolerancia posterior.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from core import native
from core.config import DETECT_ALL
from core.monitors import Monitor, list_monitors, monitor_at

log = logging.getLogger("wallboard.idle")

SAMPLE_S = 0.1
MONITOR_REFRESH_S = 2.0
TICK_MARGIN_MS = 32  # GetTickCount avanza en saltos de unos 16 ms
_TICK_MASK = 0xFFFFFFFF


def tick_diff(later: int, earlier: int) -> int:
    """later - earlier con signo, correcto aunque el contador dé la vuelta."""
    diff = (later - earlier) & _TICK_MASK
    return diff - (_TICK_MASK + 1) if diff > _TICK_MASK // 2 else diff


@dataclass(frozen=True)
class Telemetry:
    x: int
    y: int
    monitor: Monitor | None
    human_idle_s: float     # desde la última actividad de una persona
    system_idle_s: float    # lo que ve el sistema; vuelve a 0 con cada pulso


class IdleTracker:
    def __init__(self, tolerance_ms: int = 300, detection: str = DETECT_ALL) -> None:
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._tolerance_ms = tolerance_ms
        self._detection = detection
        self._windows: deque[tuple[int, int]] = deque(maxlen=32)
        self._active_since: int | None = None
        self._last_human = time.monotonic()
        self._last_tick: int | None = None
        self._last_pos: tuple[int, int] | None = None
        self._monitors: list[Monitor] = []
        self._telemetry: Telemetry | None = None
        self.last_synthetic_ts: float | None = None  # time.monotonic()

    # --- Ciclo de vida ----------------------------------------------------
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.running:
            return
        self._stop = threading.Event()
        with self._lock:
            self._last_tick = None
            self._last_pos = None
            self._last_human = time.monotonic()
        self._thread = threading.Thread(
            target=self._run, args=(self._stop,), name="idle-tracker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread = self._thread
        if thread and thread is not threading.current_thread():
            thread.join(timeout=2)
        with self._lock:
            self._telemetry = None

    def configure(self, tolerance_ms: int, detection: str) -> None:
        with self._lock:
            self._tolerance_ms = tolerance_ms
            self._detection = detection

    # --- Consultas --------------------------------------------------------
    @property
    def telemetry(self) -> Telemetry | None:
        """None si está detenido o si el escritorio no es accesible (sesión bloqueada)."""
        with self._lock:
            return self._telemetry

    def human_idle_s(self) -> float:
        with self._lock:
            return time.monotonic() - self._last_human

    # --- Entrada sintética ------------------------------------------------
    @contextmanager
    def synthetic(self) -> Iterator[None]:
        """Envuelve toda emisión de eventos propia."""
        self.sample()  # no perder actividad humana ocurrida justo antes
        with self._lock:
            self._active_since = native.tick_count()
        try:
            yield
        finally:
            with self._lock:
                self._windows.append((self._active_since, native.tick_count()))
                self._active_since = None
                self.last_synthetic_ts = time.monotonic()
                try:
                    self._last_pos = native.cursor_pos()
                except OSError:
                    self._last_pos = None

    def note_human(self) -> None:
        with self._lock:
            self._last_human = time.monotonic()

    def _is_synthetic(self, tick: int) -> bool:
        if (self._active_since is not None
                and tick_diff(tick, self._active_since) >= -TICK_MARGIN_MS):
            return True
        return any(
            tick_diff(tick, start) >= -TICK_MARGIN_MS
            and tick_diff(tick, end) <= self._tolerance_ms
            for start, end in self._windows)

    # --- Muestreo ---------------------------------------------------------
    def sample(self) -> None:
        with self._lock:
            now_tick = native.tick_count()
            input_tick = native.last_input_tick()
            position = native.cursor_pos()

            input_age_s = max(0, tick_diff(now_tick, input_tick)) / 1000
            if self._last_tick is None:
                # Primera muestra: se hereda la inactividad que ya informa el sistema.
                if self._detection == DETECT_ALL:
                    self._last_human = time.monotonic() - input_age_s
            else:
                if (self._detection == DETECT_ALL and input_tick != self._last_tick
                        and not self._is_synthetic(input_tick)):
                    self._last_human = time.monotonic() - input_age_s
                if (self._last_pos is not None and position != self._last_pos
                        and not self._is_synthetic(now_tick)):
                    self._last_human = time.monotonic()
            self._last_tick = input_tick
            self._last_pos = position
            self._telemetry = Telemetry(
                x=position[0], y=position[1],
                monitor=monitor_at(*position, self._monitors),
                human_idle_s=time.monotonic() - self._last_human,
                system_idle_s=input_age_s)

    def _run(self, stop: threading.Event) -> None:
        next_refresh = 0.0
        failing = False
        while not stop.is_set():
            try:
                if time.monotonic() >= next_refresh:
                    monitors = list_monitors()
                    with self._lock:
                        self._monitors = monitors
                    next_refresh = time.monotonic() + MONITOR_REFRESH_S
                self.sample()
                if failing:
                    log.info("Lectura del cursor restablecida")
                failing = False
            except OSError as exc:
                # Normal con la sesión bloqueada o un diálogo UAC de Windows en pantalla.
                if not failing:
                    log.warning("Lectura del cursor no disponible: %s", exc)
                failing = True
                with self._lock:
                    self._telemetry = None
            stop.wait(SAMPLE_S)
