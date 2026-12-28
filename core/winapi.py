"""Enlaces ctypes a las APIs nativas de Windows usadas por la aplicación.

Es el único módulo que habla con user32/shcore/kernel32. No declara ninguna
función de foco o de manejo de ventanas (SetForegroundWindow, ShowWindow...).
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

IS_WINDOWS = sys.platform == "win32"

MONO_FONT = "Consolas"
PERMISSION_HELP = ""  # Windows no pide permiso para SendInput
KEY_CODES: dict[str, int] = {f"F{n}": 0x7C + (n - 13) for n in range(13, 25)}
DEFAULT_KEY = "F15"

# --- Constantes -------------------------------------------------------------
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000
KEYEVENTF_KEYUP = 0x0002

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

MONITORINFOF_PRIMARY = 0x0001

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
WM_QUIT = 0x0012
WM_HOTKEY = 0x0312
PM_NOREMOVE = 0x0000

VK_MOUSE_BUTTONS = (0x01, 0x02, 0x04, 0x05, 0x06)
VK_MODIFIERS = (0x10, 0x11, 0x12, 0x5B, 0x5C)  # Shift, Ctrl, Alt, Win izq./der.

# --- Estructuras ------------------------------------------------------------
# Anchos explícitos: el tamaño no depende del compilador ni de la plataforma.
ULONG_PTR = ctypes.c_size_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_int32),
        ("dy", ctypes.c_int32),
        ("mouseData", ctypes.c_uint32),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_uint16),
        ("wScan", ctypes.c_uint16),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.c_uint32),
        ("wParamL", ctypes.c_uint16),
        ("wParamH", ctypes.c_uint16),
    ]


class INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", ctypes.c_uint32), ("u", INPUT_UNION)]


_EXPECTED_INPUT_SIZE = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
if ctypes.sizeof(INPUT) != _EXPECTED_INPUT_SIZE:
    raise RuntimeError(
        f"Tamaño de INPUT incorrecto: {ctypes.sizeof(INPUT)} "
        f"(esperado {_EXPECTED_INPUT_SIZE})"
    )


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint32), ("dwTime", ctypes.c_uint32)]


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
        ("szDevice", wintypes.WCHAR * 32),
    ]


# --- Prototipos -------------------------------------------------------------
if IS_WINDOWS:
    # Instancias propias: no alteran los prototipos de ctypes.windll que
    # comparten otras librerías (customtkinter, por ejemplo).
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    _MONITORENUMPROC = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(wintypes.RECT),
        wintypes.LPARAM,
    )

    _user32.EnumDisplayMonitors.argtypes = [
        wintypes.HDC, ctypes.POINTER(wintypes.RECT), _MONITORENUMPROC, wintypes.LPARAM]
    _user32.EnumDisplayMonitors.restype = wintypes.BOOL
    _user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFOEXW)]
    _user32.GetMonitorInfoW.restype = wintypes.BOOL
    _user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    _user32.GetSystemMetrics.restype = ctypes.c_int
    _user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    _user32.GetCursorPos.restype = wintypes.BOOL
    _user32.GetLastInputInfo.argtypes = [ctypes.POINTER(LASTINPUTINFO)]
    _user32.GetLastInputInfo.restype = wintypes.BOOL
    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = ctypes.c_short
    _user32.MapVirtualKeyW.argtypes = [wintypes.UINT, wintypes.UINT]
    _user32.MapVirtualKeyW.restype = wintypes.UINT
    _user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
    _user32.SendInput.restype = wintypes.UINT
    _user32.RegisterHotKey.argtypes = [
        wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    _user32.RegisterHotKey.restype = wintypes.BOOL
    _user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.UnregisterHotKey.restype = wintypes.BOOL
    _user32.GetMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    _user32.GetMessageW.restype = ctypes.c_int
    _user32.PeekMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT,
        wintypes.UINT]
    _user32.PeekMessageW.restype = wintypes.BOOL
    _user32.PostThreadMessageW.argtypes = [
        wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _user32.PostThreadMessageW.restype = wintypes.BOOL
    _kernel32.GetTickCount.argtypes = []
    _kernel32.GetTickCount.restype = wintypes.DWORD
    _kernel32.GetCurrentThreadId.argtypes = []
    _kernel32.GetCurrentThreadId.restype = wintypes.DWORD


def _win_error(function: str) -> OSError:
    code = ctypes.get_last_error()
    detail = ctypes.FormatError(code).strip() if code else "sin detalle del sistema"
    return OSError(code, f"{function} falló: {detail}")


# --- Funciones --------------------------------------------------------------
def enable_dpi_awareness() -> bool:
    """Activa Per-Monitor DPI. Debe llamarse antes de crear cualquier ventana."""
    try:
        shcore = ctypes.WinDLL("shcore")
        shcore.SetProcessDpiAwareness.argtypes = [ctypes.c_int]
        shcore.SetProcessDpiAwareness.restype = ctypes.c_long
        if shcore.SetProcessDpiAwareness(2) == 0:
            return True
    except (OSError, AttributeError):
        pass
    # Falla si un manifiesto ya fijó el modo; se intenta el método heredado.
    return bool(_user32.SetProcessDPIAware())


def enum_monitors() -> list[tuple[str, int, int, int, int, bool]]:
    """Lista de (dispositivo, izquierda, arriba, derecha, abajo, es_principal)."""
    found: list[tuple[str, int, int, int, int, bool]] = []

    def on_monitor(handle, _hdc, _rect, _data):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if _user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            rect = info.rcMonitor
            found.append((info.szDevice, rect.left, rect.top, rect.right, rect.bottom,
                          bool(info.dwFlags & MONITORINFOF_PRIMARY)))
        return True

    if not _user32.EnumDisplayMonitors(None, None, _MONITORENUMPROC(on_monitor), 0):
        raise _win_error("EnumDisplayMonitors")
    return found


def virtual_screen() -> tuple[int, int, int, int]:
    """Escritorio virtual como (izquierda, arriba, ancho, alto)."""
    metric = _user32.GetSystemMetrics
    return (metric(SM_XVIRTUALSCREEN), metric(SM_YVIRTUALSCREEN),
            metric(SM_CXVIRTUALSCREEN), metric(SM_CYVIRTUALSCREEN))


def cursor_pos() -> tuple[int, int]:
    point = wintypes.POINT()
    if not _user32.GetCursorPos(ctypes.byref(point)):
        raise _win_error("GetCursorPos")
    return point.x, point.y


def tick_count() -> int:
    """Milisegundos desde el arranque; 32 bits, vuelve a 0 cada 49,7 días."""
    return _kernel32.GetTickCount()


def last_input_tick() -> int:
    info = LASTINPUTINFO()
    info.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not _user32.GetLastInputInfo(ctypes.byref(info)):
        raise _win_error("GetLastInputInfo")
    return info.dwTime


def any_key_down(virtual_keys: tuple[int, ...]) -> bool:
    """Consulta de solo lectura; no captura ni bloquea nada."""
    return any(_user32.GetAsyncKeyState(vk) & 0x8000 for vk in virtual_keys)


def scan_code(vk: int) -> int:
    return _user32.MapVirtualKeyW(vk, 0)


def send_inputs(inputs: list[INPUT]) -> None:
    array = (INPUT * len(inputs))(*inputs)
    ctypes.set_last_error(0)
    sent = _user32.SendInput(len(inputs), array, ctypes.sizeof(INPUT))
    if sent != len(inputs):
        raise _win_error("SendInput")


def current_thread_id() -> int:
    return _kernel32.GetCurrentThreadId()


def ensure_message_queue() -> None:
    msg = wintypes.MSG()
    _user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_NOREMOVE)


def register_hotkey(hotkey_id: int, modifiers: int, vk: int) -> None:
    if not _user32.RegisterHotKey(None, hotkey_id, modifiers, vk):
        raise _win_error("RegisterHotKey")


def unregister_hotkey(hotkey_id: int) -> None:
    _user32.UnregisterHotKey(None, hotkey_id)


def wait_message() -> tuple[int, int] | None:
    """Bloquea hasta el siguiente mensaje del hilo. None equivale a WM_QUIT."""
    msg = wintypes.MSG()
    result = _user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
    if result == -1:
        raise _win_error("GetMessageW")
    return None if result == 0 else (msg.message, msg.wParam)


def post_quit(thread_id: int) -> bool:
    return bool(_user32.PostThreadMessageW(thread_id, WM_QUIT, 0, 0))


# --- Interfaz común con macapi ----------------------------------------------
def prepare_process() -> bool:
    try:
        shell32 = ctypes.WinDLL("shell32")
        shell32.SetCurrentProcessExplicitAppUserModelID.argtypes = [ctypes.c_wchar_p]
        shell32.SetCurrentProcessExplicitAppUserModelID("WallboardPulse.App")
    except (OSError, AttributeError):
        pass  # solo afecta al icono de la barra de tareas
    return enable_dpi_awareness()


def has_permission() -> bool:
    return True


def request_permission() -> bool:
    return True


def any_mouse_button_down() -> bool:
    return any_key_down(VK_MOUSE_BUTTONS)


def any_modifier_down() -> bool:
    return any_key_down(VK_MODIFIERS)


def _send_mouse(dx: int, dy: int, flags: int) -> None:
    event = INPUT(type=INPUT_MOUSE)
    event.mi = MOUSEINPUT(dx=dx, dy=dy, dwFlags=MOUSEEVENTF_MOVE | flags)
    send_inputs([event])


def move_relative(dx: int) -> None:
    _send_mouse(dx, 0, 0)


def move_absolute(x: int, y: int) -> None:
    from core.monitors import normalize  # monitors depende de este módulo
    _send_mouse(*normalize(x, y, virtual_screen()),
                MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK)


def tap_key(name: str) -> None:
    vk = KEY_CODES[name]
    scan = scan_code(vk)
    down = INPUT(type=INPUT_KEYBOARD)
    down.ki = KEYBDINPUT(wVk=vk, wScan=scan)
    up = INPUT(type=INPUT_KEYBOARD)
    up.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=KEYEVENTF_KEYUP)
    send_inputs([down, up])  # atómico: la tecla nunca queda apretada
