"""Adaptadores de entrada sintética: mouse (solo movimiento) y teclado (F13-F24).

Por diseño no existe en este módulo ninguna ruta de código que envíe clics,
rueda, texto ni teclas fuera de la lista permitida.
"""
from __future__ import annotations

import random
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass

from core import native
from core.config import (PATTERN_DRIFT, PATTERN_PULSE, PATTERN_ROUTE, SAFE_KEYS, AppConfig)
from core.monitors import Monitor, monitor_at

STEP_S = 0.012          # separación entre pasos de una trayectoria
SETTLE_S = 0.015        # margen para que el sistema aplique el último movimiento
DWELL_S = 0.15          # permanencia en cada punto de la ruta
HUMAN_DEVIATION_PX = 6  # desvío a partir del cual se asume que alguien movió el mouse
DRIFT_WAYPOINTS = 3
DRIFT_ZONE = 0.5        # la deriva usa el 50 % central de la pantalla


@dataclass(frozen=True)
class PulseContext:
    config: AppConfig
    monitors: list[Monitor]
    target: Monitor | None      # None = Todos / Posición actual
    stop: threading.Event


@dataclass(frozen=True)
class PulseResult:
    ok: bool
    message: str
    human_detected: bool = False


class InputAdapter(ABC):
    @abstractmethod
    def send(self, ctx: PulseContext) -> PulseResult:
        """Emite un pulso completo. Lanza OSError si el sistema rechaza la entrada."""


class _Interrupted(Exception):
    def __init__(self, human: bool) -> None:
        super().__init__()
        self.human = human


class MouseAdapter(InputAdapter):
    def send(self, ctx: PulseContext) -> PulseResult:
        # Mover con un botón apretado sería un arrastre.
        if native.any_mouse_button_down():
            return PulseResult(False, "Mouse omitido: hay un botón presionado")
        try:
            if ctx.config.mouse_pattern == PATTERN_PULSE:
                return self._micro_pulse(ctx)
            if ctx.config.mouse_pattern == PATTERN_ROUTE:
                return self._route(ctx)
            if ctx.config.mouse_pattern == PATTERN_DRIFT:
                return self._drift(ctx)
        except _Interrupted as exc:
            if exc.human:
                return PulseResult(
                    False, "Recorrido cancelado: el usuario tomó el mouse", True)
            return PulseResult(False, "Recorrido cancelado: motor detenido")
        raise ValueError(f"Patrón desconocido: {ctx.config.mouse_pattern}")

    # --- Patrones ---------------------------------------------------------
    def _micro_pulse(self, ctx: PulseContext) -> PulseResult:
        origin = native.cursor_pos()
        base = origin
        if ctx.target and not ctx.target.contains(*origin):
            base = ctx.target.center
            native.move_absolute(*base)

        # En el borde derecho +delta no movería nada y el retorno sí: se invierte.
        delta = ctx.config.delta_px
        screen = monitor_at(*base, ctx.monitors)
        if screen and base[0] + delta >= screen.right:
            delta = -delta

        native.move_relative(delta)
        ctx.stop.wait(ctx.config.pulse_return_ms / 1000)
        native.move_relative(-delta)  # siempre se devuelve, incluso al detener
        threading.Event().wait(SETTLE_S)

        # La aceleración del puntero puede dejar un residuo. Se corrige solo si es
        # pequeño: uno grande significa que alguien movió el mouse.
        x, y = native.cursor_pos()
        residual = max(abs(x - base[0]), abs(y - base[1]))
        if residual > abs(delta) * 4 + HUMAN_DEVIATION_PX:
            return PulseResult(True, "Micro-pulso enviado; el usuario movió el mouse", True)
        if (x, y) != origin:
            native.move_absolute(*origin)
        place = f" en {ctx.target.name}" if ctx.target else ""
        return PulseResult(True, f"Micro-pulso de {abs(delta)} px{place}")

    def _route(self, ctx: PulseContext) -> PulseResult:
        points = [(p[0], p[1]) for p in ctx.config.points]
        if ctx.target:
            valid = [p for p in points if ctx.target.contains(*p)]
        else:
            valid = [p for p in points if monitor_at(*p, ctx.monitors)]
        if not valid:
            return PulseResult(False, "Ruta omitida: no hay puntos dentro del monitor elegido")
        self._travel(ctx, valid)
        skipped = len(points) - len(valid)
        extra = f" ({skipped} fuera de pantalla)" if skipped else ""
        return PulseResult(True, f"Ruta de {len(valid)} punto(s) completada{extra}")

    def _drift(self, ctx: PulseContext) -> PulseResult:
        screen = ctx.target or monitor_at(*native.cursor_pos(), ctx.monitors)
        if screen is None:
            return PulseResult(False, "Deriva omitida: el cursor no está en ningún monitor")
        center_x, center_y = screen.center
        half_w = int(screen.width * DRIFT_ZONE / 2)
        half_h = int(screen.height * DRIFT_ZONE / 2)
        points = [(center_x + random.randint(-half_w, half_w),
                   center_y + random.randint(-half_h, half_h))
                  for _ in range(DRIFT_WAYPOINTS)]
        self._travel(ctx, points)
        return PulseResult(True, f"Deriva suave en {screen.name}")

    # --- Movimiento -------------------------------------------------------
    def _travel(self, ctx: PulseContext, points: list[tuple[int, int]]) -> None:
        origin = native.cursor_pos()
        current = origin
        for point in points:
            self._glide(ctx, current, point)
            self._pause(ctx, point, DWELL_S)
            current = point
        if ctx.config.return_to_origin:
            self._glide(ctx, current, origin)

    def _glide(self, ctx: PulseContext, start: tuple[int, int], end: tuple[int, int]) -> None:
        screen = monitor_at(*start, ctx.monitors)
        if screen is None or not screen.contains(*end):
            # Entre monitores se salta directo: una línea recta podría cruzar
            # zonas sin pantalla, donde el sistema recorta la posición.
            native.move_absolute(*end)
            self._pause(ctx, end, STEP_S)
            return
        steps = max(1, round(ctx.config.segment_ms / 1000 / STEP_S))
        for step in range(1, steps + 1):
            t = step / steps
            eased = t * t * (3 - 2 * t)
            position = (round(start[0] + (end[0] - start[0]) * eased),
                        round(start[1] + (end[1] - start[1]) * eased))
            native.move_absolute(*position)
            self._pause(ctx, position, STEP_S)

    @staticmethod
    def _pause(ctx: PulseContext, expected: tuple[int, int], seconds: float) -> None:
        """Espera y cede el control si se pidió parar o si alguien usó el mouse."""
        if ctx.stop.wait(max(seconds, STEP_S)):
            raise _Interrupted(human=False)
        x, y = native.cursor_pos()
        moved = max(abs(x - expected[0]), abs(y - expected[1])) > HUMAN_DEVIATION_PX
        if moved or native.any_mouse_button_down():
            raise _Interrupted(human=True)


class KeyboardAdapter(InputAdapter):
    """Lista cerrada: Alt/Option, Tab, Win/Cmd, Enter, Esc, Espacio y Shift no existen aquí."""

    def send(self, ctx: PulseContext) -> PulseResult:
        name = ctx.config.key_name
        if name not in SAFE_KEYS:
            raise ValueError(f"Tecla no permitida: {name}")
        # Con un modificador apretado la tecla se volvería un atajo (Alt+F15...).
        if native.any_modifier_down():
            return PulseResult(False, "Teclado omitido: hay un modificador presionado")
        native.tap_key(name)
        return PulseResult(True, f"Tecla {name} enviada")
