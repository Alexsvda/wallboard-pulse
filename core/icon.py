"""Icono de Wallboard Pulse, dibujado por código (Pillow, que ya trae customtkinter).

Un monitor con una onda de pulso tipo electrocardiograma. La onda toma el color
del estado del motor, para reconocerlo de un vistazo en la bandeja. No se guarda
ningún archivo de imagen en el proyecto: todo se genera al vuelo.
"""
from __future__ import annotations

import struct
from functools import lru_cache
from io import BytesIO

from PIL import Image, ImageDraw

# Colores por estado, iguales a los de la interfaz.
BRAND = "#5aa9ff"
STATE_ACCENT = {
    "Detenido": "#9aa0a6", "Esperando": "#5aa9ff",
    "Ejecutando": "#4cd07d", "Pausado por usuario": "#f5b041"}

_BG_TOP = (31, 42, 55)       # azul noche
_BG_BOTTOM = (17, 24, 32)
_SCREEN = (13, 19, 26)
_FRAME = (70, 86, 104)


def _hex(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    return tuple(int(color[i:i + 2], 16) for i in (0, 2, 4))


def _rounded_mask(size: int, radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius, fill=255)
    return mask


def build(size: int = 256, accent: str = BRAND) -> Image.Image:
    """Icono RGBA cuadrado. Se dibuja en grande y se reduce para bordes limpios."""
    scale = 4 if size <= 64 else 2
    big = size * scale
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Fondo redondeado con un degradado vertical suave.
    pad = round(big * 0.06)
    radius = round(big * 0.22)
    gradient = Image.new("RGB", (1, big))
    for y in range(big):
        t = y / (big - 1)
        gradient.putpixel((0, y), tuple(
            round(_BG_TOP[c] + (_BG_BOTTOM[c] - _BG_TOP[c]) * t) for c in range(3)))
    gradient = gradient.resize((big - 2 * pad, big - 2 * pad))
    img.paste(gradient, (pad, pad), _rounded_mask(big - 2 * pad, radius))

    if size <= 28:  # bandeja: fondo del color del estado y onda blanca, bien visible
        img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle((0, 0, big - 1, big - 1), round(big * 0.22), fill=_hex(accent))
        pts = [(x * big, y * big) for x, y in (
            (0.08, 0.52), (0.30, 0.52), (0.40, 0.40), (0.50, 0.82), (0.62, 0.18),
            (0.72, 0.52), (0.92, 0.52))]
        draw.line(pts, fill="white", width=round(big * 0.11), joint="curve")
        return img.resize((size, size), Image.LANCZOS)

    # Pantalla interior (el "wallboard").
    sx0, sy0 = round(big * 0.20), round(big * 0.26)
    sx1, sy1 = big - sx0, round(big * 0.70)
    draw.rounded_rectangle((sx0, sy0, sx1, sy1), round(big * 0.05),
                           fill=_SCREEN, outline=_FRAME, width=max(2, round(big * 0.012)))

    # Onda de pulso (electrocardiograma) centrada en la pantalla.
    acc = _hex(accent)
    mid = (sy0 + sy1) / 2
    w = sx1 - sx0
    def px(f): return sx0 + f * w
    def py(f): return mid - f * (sy1 - sy0) * 0.42
    points = [(px(0.08), py(0)), (px(0.30), py(0)), (px(0.38), py(0.25)),
              (px(0.46), py(-0.85)), (px(0.56), py(1.0)), (px(0.64), py(0)),
              (px(0.92), py(0))]
    draw.line(points, fill=acc, width=max(3, round(big * 0.035)), joint="curve")
    # Punto brillante en la cresta.
    peak = points[4]
    r = max(3, round(big * 0.03))
    draw.ellipse((peak[0] - r, peak[1] - r, peak[0] + r, peak[1] + r), fill=acc)

    # Base y pie del monitor.
    foot_y = round(big * 0.78)
    draw.rectangle((big // 2 - round(big * 0.03), sy1, big // 2 + round(big * 0.03), foot_y),
                   fill=_FRAME)
    draw.rounded_rectangle((round(big * 0.34), foot_y, round(big * 0.66), foot_y + round(big * 0.035)),
                           round(big * 0.02), fill=_FRAME)

    return img.resize((size, size), Image.LANCZOS)


@lru_cache(maxsize=16)
def _cached(size: int, accent: str) -> Image.Image:
    return build(size, accent)


def accent_for(state_value: str) -> str:
    return STATE_ACCENT.get(state_value, BRAND)


_ICO_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def write_ico(path: str, accent: str = BRAND, sizes: tuple[int, ...] = _ICO_SIZES) -> None:
    """Escribe un .ico con una imagen PNG por tamaño (cada una con su render)."""
    with open(path, "wb") as handle:
        handle.write(_ico_bytes(accent, sizes))


def _ico_bytes(accent: str, sizes: tuple[int, ...]) -> bytes:
    pngs = []
    for size in sizes:
        buffer = BytesIO()
        _cached(size, accent).save(buffer, format="PNG")
        pngs.append(buffer.getvalue())
    header = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries, blobs = b"", b""
    for size, data in zip(sizes, pngs):
        dim = 0 if size >= 256 else size
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
        blobs += data
    return header + entries + blobs


def save_icns(path: str) -> None:
    # ICNS pide una imagen cuadrada grande; Pillow genera los tamaños internos.
    build(1024, BRAND).save(path, format="ICNS")


def photo(widget, accent: str = BRAND, size: int = 64):
    """ImageTk.PhotoImage para iconphoto. El llamador debe guardar la referencia."""
    from PIL import ImageTk
    return ImageTk.PhotoImage(_cached(size, accent), master=widget)


def save_png(path: str, size: int = 256, accent: str = BRAND) -> None:
    _cached(size, accent).save(path, format="PNG")
