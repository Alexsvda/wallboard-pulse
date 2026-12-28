"""Configuración validada y persistida en config.json."""
from __future__ import annotations

import json
import logging
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from datetime import time as dtime
from pathlib import Path
from typing import Any

from core import native

log = logging.getLogger("wallboard.config")

MODE_MOUSE = "mouse"
MODE_KEYBOARD = "keyboard"
MODE_BOTH = "both"
MODES = (MODE_MOUSE, MODE_KEYBOARD, MODE_BOTH)

PATTERN_PULSE = "pulse"
PATTERN_ROUTE = "route"
PATTERN_DRIFT = "drift"
PATTERNS = (PATTERN_PULSE, PATTERN_ROUTE, PATTERN_DRIFT)

# Solo teclas de función sin uso habitual; la lista depende del sistema.
SAFE_KEYS: tuple[str, ...] = tuple(native.KEY_CODES)

DETECT_ALL = "all"
DETECT_CURSOR = "cursor"
DETECTIONS = (DETECT_ALL, DETECT_CURSOR)


class ConfigError(ValueError):
    """Valor de configuración inválido, con un mensaje apto para el usuario."""


def app_dir() -> Path:
    """Carpeta para config.json y app.log.

    Junto al .exe en Windows y en la raíz del proyecto en desarrollo. Una .app de
    macOS no debe escribir dentro de sí misma: usa Application Support.
    """
    if getattr(sys, "frozen", False):
        if native.IS_MAC:
            folder = Path.home() / "Library" / "Application Support" / "WallboardPulse"
            folder.mkdir(parents=True, exist_ok=True)
            return folder
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def parse_hhmm(text: str) -> dtime:
    try:
        hours, minutes = text.strip().split(":")
        return dtime(int(hours), int(minutes))
    except (ValueError, AttributeError):
        raise ConfigError(f"Hora inválida: «{text}». Usa el formato HH:MM.") from None


@dataclass
class AppConfig:
    monitor_device: str = ""  # vacío = Todos / Posición actual
    mode: str = MODE_MOUSE

    mouse_pattern: str = PATTERN_PULSE
    delta_px: int = 1
    pulse_return_ms: int = 50
    points: list[list[int]] = field(default_factory=list)
    segment_ms: int = 400
    return_to_origin: bool = True

    key_name: str = native.DEFAULT_KEY

    interval_min_s: float = 45.0
    interval_max_s: float = 75.0
    idle_threshold_s: float = 30.0
    schedule_enabled: bool = False
    schedule_start: str = "08:00"
    schedule_end: str = "20:00"

    human_detection: str = DETECT_ALL
    synthetic_tolerance_ms: int = 300

    def validate(self) -> "AppConfig":
        """Comprueba tipos y rangos; devuelve self o lanza ConfigError."""

        def number(value: Any, low: float, high: float, name: str) -> None:
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not low <= value <= high):
                raise ConfigError(f"{name} debe estar entre {low} y {high}.")

        def integer(value: Any, low: int, high: int, name: str) -> None:
            number(value, low, high, name)
            if not isinstance(value, int):
                raise ConfigError(f"{name} debe ser un número entero.")

        def choice(value: Any, options, name: str) -> None:
            if not isinstance(value, str) or value not in options:
                raise ConfigError(f"{name}: valor no permitido ({value!r}).")

        def boolean(value: Any, name: str) -> None:
            if not isinstance(value, bool):
                raise ConfigError(f"{name} debe ser verdadero o falso.")

        if not isinstance(self.monitor_device, str):
            raise ConfigError("El monitor destino no es válido.")
        choice(self.mode, MODES, "El modo de simulación")
        choice(self.mouse_pattern, PATTERNS, "El patrón de mouse")
        choice(self.key_name, SAFE_KEYS, "La tecla")
        choice(self.human_detection, DETECTIONS, "La detección de actividad")
        integer(self.delta_px, 1, 50, "La magnitud en píxeles")
        integer(self.pulse_return_ms, 10, 1000, "El retorno del pulso (ms)")
        integer(self.segment_ms, 50, 10000, "La duración por tramo (ms)")
        integer(self.synthetic_tolerance_ms, 100, 2000, "La tolerancia sintética (ms)")
        number(self.interval_min_s, 1, 86400, "El intervalo mínimo (s)")
        number(self.interval_max_s, 1, 86400, "El intervalo máximo (s)")
        number(self.idle_threshold_s, 1, 86400, "El umbral de inactividad (s)")
        boolean(self.return_to_origin, "Volver al origen")
        boolean(self.schedule_enabled, "La ventana horaria")
        if self.interval_max_s < self.interval_min_s:
            raise ConfigError("El intervalo máximo no puede ser menor que el mínimo.")
        parse_hhmm(self.schedule_start)
        parse_hhmm(self.schedule_end)
        if not isinstance(self.points, list):
            raise ConfigError("La lista de puntos no es válida.")
        for point in self.points:
            if not isinstance(point, list) or len(point) != 2:
                raise ConfigError("Cada punto debe tener la forma [x, y].")
            integer(point[0], -100000, 100000, "La coordenada X")
            integer(point[1], -100000, 100000, "La coordenada Y")
        return self

    def in_schedule(self, now: dtime) -> bool:
        """Admite ventanas que cruzan medianoche; inicio == fin es todo el día."""
        if not self.schedule_enabled:
            return True
        start, end = parse_hhmm(self.schedule_start), parse_hhmm(self.schedule_end)
        if start == end:
            return True
        if start < end:
            return start <= now < end
        return now >= start or now < end


class ConfigStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or app_dir() / "config.json"

    def load(self) -> AppConfig:
        """Carga la configuración; si está dañada, la respalda y usa valores base."""
        if not self.path.exists():
            return AppConfig()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ConfigError("el contenido no es un objeto JSON")
            if data.get("key_name") not in SAFE_KEYS and "key_name" in data:
                # config.json traído de otro sistema: se conserva todo lo demás.
                log.warning("La tecla %s no existe aquí; se usa %s",
                            data["key_name"], native.DEFAULT_KEY)
                data["key_name"] = native.DEFAULT_KEY
            known = {f.name for f in fields(AppConfig)}
            return AppConfig(**{k: v for k, v in data.items() if k in known}).validate()
        except (OSError, ValueError) as exc:  # incluye JSONDecodeError y ConfigError
            backup = self.path.with_suffix(".json.bak")
            log.error("config.json no es válido (%s). Se usan valores por defecto; "
                      "copia en %s", exc, backup.name)
            try:
                os.replace(self.path, backup)
            except OSError:
                log.exception("No se pudo respaldar config.json")
            return AppConfig()

    def save(self, config: AppConfig) -> None:
        """Escritura atómica: un corte a mitad no deja el archivo truncado."""
        config.validate()
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(asdict(config), indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, self.path)
