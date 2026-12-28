"""Enumeración de monitores y conversión de coordenadas del escritorio virtual."""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from core import native


@dataclass(frozen=True)
class Monitor:
    index: int
    device: str
    left: int
    top: int
    right: int   # exclusivo
    bottom: int  # exclusivo
    primary: bool

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    @property
    def center(self) -> tuple[int, int]:
        return self.left + self.width // 2, self.top + self.height // 2

    @property
    def name(self) -> str:
        return f"Pantalla {self.index}"

    @property
    def label(self) -> str:
        suffix = " · principal" if self.primary else ""
        return f"{self.name} · {self.width}×{self.height} en ({self.left}, {self.top}){suffix}"

    def contains(self, x: int, y: int) -> bool:
        return self.left <= x < self.right and self.top <= y < self.bottom


def list_monitors() -> list[Monitor]:
    """Monitores activos, ordenados de izquierda a derecha y de arriba a abajo."""
    raw = sorted(native.enum_monitors(), key=lambda m: (m[1], m[2], m[0]))
    return [Monitor(i, *data) for i, data in enumerate(raw, start=1)]


def monitor_at(x: int, y: int, monitors: Iterable[Monitor]) -> Monitor | None:
    return next((m for m in monitors if m.contains(x, y)), None)


def find_monitor(device: str, monitors: Iterable[Monitor]) -> Monitor | None:
    return next((m for m in monitors if m.device == device), None)


def normalize(x: int, y: int, bounds: tuple[int, int, int, int]) -> tuple[int, int]:
    """Convierte píxeles a 0..65535 para MOUSEEVENTF_ABSOLUTE | VIRTUALDESK.

    `bounds` es (izquierda, arriba, ancho, alto) del escritorio virtual; la
    izquierda y el tope pueden ser negativos. Se apunta al centro del píxel para
    que el truncamiento de Windows no desplace el cursor 1 px.
    """
    left, top, width, height = bounds
    if width <= 0 or height <= 0:
        raise ValueError("El escritorio virtual no tiene dimensiones válidas")

    def axis(value: int, origin: int, size: int) -> int:
        offset = min(max(value - origin, 0), size - 1)
        return min((offset * 65536 + 32768) // size, 65535)

    return axis(x, left, width), axis(y, top, height)
