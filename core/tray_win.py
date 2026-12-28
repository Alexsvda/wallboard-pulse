"""Icono en la bandeja del sistema de Windows (Shell_NotifyIcon), por ctypes.

Crea una ventana oculta con su propio bucle de mensajes en un hilo aparte. No
toca el foco de otras ventanas salvo lo justo para que el menú contextual se
cierre bien, tal como exige la documentación de TrackPopupMenu.
"""
from __future__ import annotations

import ctypes
import logging
import threading
from collections.abc import Callable
from ctypes import wintypes

log = logging.getLogger("wallboard.tray")

LRESULT = ctypes.c_ssize_t
LPARAM = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
_WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, WPARAM, LPARAM)

WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_COMMAND = 0x0111
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_APP = 0x8000
WM_TRAY_CALLBACK = WM_APP + 1
WM_TRAY_REFRESH = WM_APP + 2
WM_TRAY_ICON = WM_APP + 3

NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 0x01, 0x02, 0x04
IDI_APPLICATION = 32512
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010
SM_CXSMICON = 49
TPM_RIGHTBUTTON, TPM_BOTTOMALIGN = 0x0002, 0x0020
MF_STRING = 0x0000

CMD_SHOW, CMD_TOGGLE, CMD_QUIT = 1, 2, 3

# Nombres fijos: así una segunda copia (o el instalador) encuentra a la que está abierta.
WINDOW_CLASS = "WallboardPulseTray"
MUTEX_NAME = "Local\\WallboardPulse"
ERROR_ALREADY_EXISTS = 183


class GUID(ctypes.Structure):
    _fields_ = [("a", ctypes.c_uint32), ("b", ctypes.c_uint16), ("c", ctypes.c_uint16),
                ("d", ctypes.c_ubyte * 8)]


class NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON), ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT),
        ("szInfoTitle", wintypes.WCHAR * 64), ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", GUID), ("hBalloonIcon", wintypes.HICON)]


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT), ("style", wintypes.UINT), ("lpfnWndProc", _WNDPROC),
        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON)]


_user32 = ctypes.WinDLL("user32", use_last_error=True)
_shell32 = ctypes.WinDLL("shell32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_user32.DefWindowProcW.restype = LRESULT
_user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
_user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
_user32.RegisterClassExW.restype = wintypes.ATOM
_user32.UnregisterClassW.argtypes = [wintypes.LPCWSTR, wintypes.HINSTANCE]
_user32.CreateWindowExW.restype = wintypes.HWND
_user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND, wintypes.HMENU,
    wintypes.HINSTANCE, wintypes.LPVOID]
_user32.DestroyWindow.argtypes = [wintypes.HWND]
_user32.LoadIconW.restype = wintypes.HICON
_user32.LoadIconW.argtypes = [wintypes.HINSTANCE, wintypes.LPCWSTR]
_user32.LoadImageW.restype = wintypes.HANDLE
_user32.LoadImageW.argtypes = [
    wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT, ctypes.c_int, ctypes.c_int,
    wintypes.UINT]
_user32.DestroyIcon.argtypes = [wintypes.HICON]
_user32.GetMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
_user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
_user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
_user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, WPARAM, LPARAM]
_user32.PostQuitMessage.argtypes = [ctypes.c_int]
_user32.SetForegroundWindow.argtypes = [wintypes.HWND]
_user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
_user32.CreatePopupMenu.restype = wintypes.HMENU
_user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, WPARAM, wintypes.LPCWSTR]
_user32.TrackPopupMenu.argtypes = [
    wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND,
    wintypes.LPVOID]
_user32.DestroyMenu.argtypes = [wintypes.HMENU]
_shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW)]
_kernel32.GetModuleHandleW.restype = wintypes.HMODULE
_kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]


_user32.FindWindowW.restype = wintypes.HWND
_user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
_kernel32.CreateMutexW.restype = wintypes.HANDLE
_kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
_instance_mutex = None


def single_instance() -> bool:
    """False si ya hay una copia abierta; en ese caso le pide que se muestre."""
    global _instance_mutex
    ctypes.set_last_error(0)
    _instance_mutex = _kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if ctypes.get_last_error() != ERROR_ALREADY_EXISTS:
        return True
    window = _user32.FindWindowW(WINDOW_CLASS, None)
    if window:
        _user32.PostMessageW(window, WM_COMMAND, CMD_SHOW, 0)
    return False


_user32.GetSystemMetrics.argtypes = [ctypes.c_int]


def _make_int_resource(value: int) -> wintypes.LPCWSTR:
    return ctypes.cast(ctypes.c_void_p(value & 0xFFFF), wintypes.LPCWSTR)


class SystemTray:
    """Icono de bandeja. Los callbacks se invocan desde el hilo de la bandeja."""

    def __init__(self, title: str, on_show: Callable[[], None],
                 on_toggle: Callable[[], None], on_quit: Callable[[], None],
                 toggle_label: Callable[[], str], icon_path: str | None = None) -> None:
        self._title = title
        self._on_show = on_show
        self._on_toggle = on_toggle
        self._on_quit = on_quit
        self._toggle_label = toggle_label
        self._wndproc = _WNDPROC(self._handle)  # referencia viva para Windows
        self._hwnd: int | None = None
        self._class = WINDOW_CLASS
        self._thread: threading.Thread | None = None
        self._ready = threading.Event()
        self._tip = title
        self._icon_path = icon_path
        self._hicon: int | None = None
        self._lock = threading.Lock()
        self._active = False

    @property
    def active(self) -> bool:
        return self._active

    def start(self) -> bool:
        if self._active:
            return True
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name="tray", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3)
        return self._active

    def stop(self) -> None:
        if self._hwnd:
            _user32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)
        thread = self._thread
        if thread and thread is not threading.current_thread():
            thread.join(timeout=3)

    def set_tip(self, text: str) -> None:
        """Puede llamarse desde cualquier hilo; el refresco ocurre en el de la bandeja."""
        with self._lock:
            self._tip = text[:127]
        if self._hwnd:
            _user32.PostMessageW(self._hwnd, WM_TRAY_REFRESH, 0, 0)

    def set_icon_file(self, path: str) -> None:
        """Cambia el icono de la bandeja (p. ej. según el estado del motor)."""
        with self._lock:
            if path == self._icon_path:
                return
            self._icon_path = path
        if self._hwnd:
            _user32.PostMessageW(self._hwnd, WM_TRAY_ICON, 0, 0)

    def _current_hicon(self) -> int:
        """Carga el HICON del archivo actual; reutiliza el genérico si falla."""
        with self._lock:
            path = self._icon_path
        if path:
            side = _user32.GetSystemMetrics(SM_CXSMICON) or 16  # tamaño real de la bandeja
            handle = _user32.LoadImageW(
                None, path, IMAGE_ICON, side, side, LR_LOADFROMFILE)
            if handle:
                if self._hicon:
                    _user32.DestroyIcon(self._hicon)
                self._hicon = handle
                return handle
        return self._hicon or _user32.LoadIconW(None, _make_int_resource(IDI_APPLICATION))

    # --- Hilo de la bandeja ----------------------------------------------
    def _run(self) -> None:
        instance = _kernel32.GetModuleHandleW(None)
        cls = WNDCLASSEXW()
        cls.cbSize = ctypes.sizeof(WNDCLASSEXW)
        cls.lpfnWndProc = self._wndproc
        cls.hInstance = instance
        cls.lpszClassName = self._class
        if not _user32.RegisterClassExW(ctypes.byref(cls)):
            log.error("No se pudo registrar la clase de la bandeja")
            self._ready.set()
            return
        self._hwnd = _user32.CreateWindowExW(
            0, self._class, self._title, 0, 0, 0, 0, 0, None, None, instance, None)
        if not self._hwnd:
            log.error("No se pudo crear la ventana de la bandeja")
            _user32.UnregisterClassW(self._class, instance)
            self._ready.set()
            return
        if not self._add_icon():
            log.error("Shell_NotifyIcon rechazó el icono de la bandeja")
        else:
            self._active = True
        self._ready.set()

        msg = wintypes.MSG()
        while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            _user32.TranslateMessage(ctypes.byref(msg))
            _user32.DispatchMessageW(ctypes.byref(msg))
        _user32.UnregisterClassW(self._class, instance)
        self._active = False

    def _icon_data(self, flags: int) -> NOTIFYICONDATAW:
        data = NOTIFYICONDATAW()
        data.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        data.hWnd = self._hwnd
        data.uID = 1
        data.uFlags = flags
        data.uCallbackMessage = WM_TRAY_CALLBACK
        data.hIcon = self._current_hicon()
        with self._lock:
            data.szTip = self._tip
        return data

    def _add_icon(self) -> bool:
        data = self._icon_data(NIF_MESSAGE | NIF_ICON | NIF_TIP)
        return bool(_shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(data)))

    def _modify_icon(self) -> None:
        _shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(self._icon_data(NIF_TIP)))

    def _delete_icon(self) -> None:
        data = NOTIFYICONDATAW()
        data.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        data.hWnd = self._hwnd
        data.uID = 1
        _shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(data))

    def _show_menu(self) -> None:
        menu = _user32.CreatePopupMenu()
        _user32.AppendMenuW(menu, MF_STRING, CMD_SHOW, "Mostrar ventana")
        _user32.AppendMenuW(menu, MF_STRING, CMD_TOGGLE, self._toggle_label())
        _user32.AppendMenuW(menu, MF_STRING, CMD_QUIT, "Salir")
        point = wintypes.POINT()
        _user32.GetCursorPos(ctypes.byref(point))
        # Necesario para que el menú se cierre al hacer clic fuera.
        _user32.SetForegroundWindow(self._hwnd)
        _user32.TrackPopupMenu(menu, TPM_RIGHTBUTTON | TPM_BOTTOMALIGN,
                               point.x, point.y, 0, self._hwnd, None)
        _user32.PostMessageW(self._hwnd, 0, 0, 0)
        _user32.DestroyMenu(menu)

    def _handle(self, hwnd, message, wparam, lparam) -> int:
        if message == WM_TRAY_CALLBACK:
            event = lparam & 0xFFFF
            if event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                self._safe(self._on_show)
            elif event == WM_RBUTTONUP:
                self._show_menu()
            return 0
        if message == WM_TRAY_REFRESH:
            self._modify_icon()
            return 0
        if message == WM_TRAY_ICON:
            _shell32.Shell_NotifyIconW(
                NIM_MODIFY, ctypes.byref(self._icon_data(NIF_ICON | NIF_TIP)))
            return 0
        if message == WM_COMMAND:
            command = wparam & 0xFFFF
            if command == CMD_SHOW:
                self._safe(self._on_show)
            elif command == CMD_TOGGLE:
                self._safe(self._on_toggle)
            elif command == CMD_QUIT:
                self._safe(self._on_quit)
            return 0
        if message == WM_DESTROY:
            self._delete_icon()
            if self._hicon:
                _user32.DestroyIcon(self._hicon)
                self._hicon = None
            _user32.PostQuitMessage(0)
            return 0
        return _user32.DefWindowProcW(hwnd, message, wparam, lparam)

    @staticmethod
    def _safe(callback: Callable[[], None]) -> None:
        try:
            callback()
        except Exception:
            log.exception("Error en una acción de la bandeja")
