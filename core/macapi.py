"""Enlaces ctypes a las APIs nativas de macOS usadas por la aplicación.

Equivale a winapi.py: solo mueve el cursor y envía teclas de función. Las
coordenadas son puntos del escritorio global, con origen arriba a la izquierda
de la pantalla principal; las pantallas a su izquierda o encima son negativas.
"""
from __future__ import annotations

import ctypes
import logging
import math
import threading
import time
from collections.abc import Callable
from ctypes import (POINTER, byref, c_bool, c_char_p, c_double, c_int32, c_int64, c_long,
                    c_uint16, c_uint32, c_uint64, c_void_p)

log = logging.getLogger("wallboard.mac")

MONO_FONT = "Menlo"
HOTKEY_LABEL = "Ctrl + Option + Shift + F12"
PERMISSION_HELP = (
    "Falta el permiso de Accesibilidad. Actívalo en Ajustes del Sistema > Privacidad y "
    "seguridad > Accesibilidad para la app que ejecuta esto (Terminal o WallboardPulse) y "
    "vuelve a abrirla.")

# macOS no tiene F21-F24. F14 y F15 cambian el brillo, así que no se ofrecen.
KEY_CODES: dict[str, int] = {
    "F13": 0x69, "F16": 0x6A, "F17": 0x40, "F18": 0x4F, "F19": 0x50, "F20": 0x5A}
DEFAULT_KEY = "F18"

_SESSION_STATE = 0             # kCGEventSourceStateCombinedSessionState
_HID_TAP = 0                   # kCGHIDEventTap
_MOUSE_MOVED = 5               # kCGEventMouseMoved
_ANY_INPUT = 0xFFFFFFFF        # kCGAnyInputEventType
_FLAG_FN = 0x800000            # las teclas de función siempre llevan esta marca
_MODIFIER_FLAGS = 0x020000 | 0x040000 | 0x080000 | 0x100000  # Shift, Ctrl, Option, Cmd
_MOUSE_BUTTONS = range(5)
_MAX_DISPLAYS = 32
_UTF8 = 0x08000100

_VK_F12 = 0x6F
_CARBON_MODIFIERS = 0x0200 | 0x0800 | 0x1000  # shiftKey, optionKey, controlKey
_EVENT_CLASS_KEYBOARD = 0x6B657962            # 'keyb'
_EVENT_HOTKEY_PRESSED = 5
_HOTKEY_SIGNATURE = 0x57504C53                # 'WPLS'

_TICK_MASK = 0xFFFFFFFF
_TICK_JITTER_MS = 20
# NSActivityUserInitiatedAllowingIdleSystemSleep: evita App Nap, no el reposo.
_ACTIVITY_OPTIONS = 0x00FFFFFF & ~(1 << 20)


class CGPoint(ctypes.Structure):
    _fields_ = [("x", c_double), ("y", c_double)]


class CGRect(ctypes.Structure):
    _fields_ = [("x", c_double), ("y", c_double), ("width", c_double), ("height", c_double)]


class EventTypeSpec(ctypes.Structure):
    _fields_ = [("eventClass", c_uint32), ("eventKind", c_uint32)]


class EventHotKeyID(ctypes.Structure):
    _fields_ = [("signature", c_uint32), ("id", c_uint32)]


_HANDLER = ctypes.CFUNCTYPE(c_int32, c_void_p, c_void_p, c_void_p)


def _framework(name: str) -> ctypes.CDLL:
    # Ruta fija: desde macOS 11 los binarios viven en la caché de dyld y no en disco.
    return ctypes.CDLL(f"/System/Library/Frameworks/{name}.framework/{name}")


def _declare(library: ctypes.CDLL, name: str, result, *arguments) -> None:
    function = getattr(library, name)
    function.restype = result
    function.argtypes = list(arguments)


_app = _framework("ApplicationServices")
_cf = _framework("CoreFoundation")
_iokit = _framework("IOKit")
_carbon = _framework("Carbon")
_framework("Foundation")  # registra NSProcessInfo en el runtime
_objc = ctypes.CDLL("/usr/lib/libobjc.A.dylib")

_declare(_app, "CGGetActiveDisplayList", c_int32, c_uint32, POINTER(c_uint32), POINTER(c_uint32))
_declare(_app, "CGDisplayBounds", CGRect, c_uint32)
_declare(_app, "CGMainDisplayID", c_uint32)
_declare(_app, "CGEventCreate", c_void_p, c_void_p)
_declare(_app, "CGEventGetLocation", CGPoint, c_void_p)
_declare(_app, "CGEventCreateMouseEvent", c_void_p, c_void_p, c_uint32, CGPoint, c_uint32)
_declare(_app, "CGEventCreateKeyboardEvent", c_void_p, c_void_p, c_uint16, c_bool)
_declare(_app, "CGEventSetFlags", None, c_void_p, c_uint64)
_declare(_app, "CGEventPost", None, c_uint32, c_void_p)
_declare(_app, "CGEventSourceCreate", c_void_p, c_int32)
_declare(_app, "CGEventSourceSetLocalEventsSuppressionInterval", None, c_void_p, c_double)
_declare(_app, "CGEventSourceSecondsSinceLastEventType", c_double, c_int32, c_uint32)
_declare(_app, "CGEventSourceButtonState", c_bool, c_int32, c_uint32)
_declare(_app, "CGEventSourceFlagsState", c_uint64, c_int32)
_declare(_app, "AXIsProcessTrustedWithOptions", c_bool, c_void_p)

_declare(_cf, "CFRelease", None, c_void_p)
_declare(_cf, "CFStringCreateWithCString", c_void_p, c_void_p, c_char_p, c_uint32)
_declare(_cf, "CFDictionaryCreate", c_void_p, c_void_p, POINTER(c_void_p), POINTER(c_void_p),
         c_long, c_void_p, c_void_p)

_declare(_iokit, "IOPMAssertionDeclareUserActivity", c_int32, c_void_p, c_uint32,
         POINTER(c_uint32))

_declare(_carbon, "GetApplicationEventTarget", c_void_p)
_declare(_carbon, "InstallEventHandler", c_int32, c_void_p, _HANDLER, c_long,
         POINTER(EventTypeSpec), c_void_p, POINTER(c_void_p))
_declare(_carbon, "RemoveEventHandler", c_int32, c_void_p)
_declare(_carbon, "RegisterEventHotKey", c_int32, c_uint32, c_uint32, EventHotKeyID, c_void_p,
         c_uint32, POINTER(c_void_p))
_declare(_carbon, "UnregisterEventHotKey", c_int32, c_void_p)

_declare(_objc, "objc_getClass", c_void_p, c_char_p)
_declare(_objc, "sel_registerName", c_void_p, c_char_p)


def _cf_string(text: str) -> int:
    return _cf.CFStringCreateWithCString(None, text.encode("utf-8"), _UTF8)


# --- Proceso y permisos -----------------------------------------------------
_activity: int | None = None


def _disable_app_nap() -> None:
    """Sin esto macOS frena los temporizadores cuando la ventana queda oculta."""
    global _activity
    address = ctypes.cast(_objc.objc_msgSend, c_void_p).value
    call = ctypes.CFUNCTYPE(c_void_p, c_void_p, c_void_p)(address)
    begin = ctypes.CFUNCTYPE(c_void_p, c_void_p, c_void_p, c_uint64, c_void_p)(address)
    info = call(_objc.objc_getClass(b"NSProcessInfo"), _objc.sel_registerName(b"processInfo"))
    reason = _cf_string("Pulsos programados")
    token = begin(info, _objc.sel_registerName(b"beginActivityWithOptions:reason:"),
                  _ACTIVITY_OPTIONS, reason)
    _cf.CFRelease(reason)
    # El token debe seguir vivo mientras corra la app.
    _activity = call(token, _objc.sel_registerName(b"retain"))


def prepare_process() -> bool:
    try:
        _disable_app_nap()
    except (AttributeError, OSError):
        return False
    return _activity is not None


def has_permission() -> bool:
    return _app.AXIsProcessTrustedWithOptions(None)


def request_permission() -> bool:
    """Como has_permission, pero macOS muestra su aviso si falta el permiso."""
    key = c_void_p.in_dll(_app, "kAXTrustedCheckOptionPrompt")
    value = c_void_p.in_dll(_cf, "kCFBooleanTrue")
    options = _cf.CFDictionaryCreate(
        None, byref(key), byref(value), 1,
        ctypes.addressof(ctypes.c_char.in_dll(_cf, "kCFTypeDictionaryKeyCallBacks")),
        ctypes.addressof(ctypes.c_char.in_dll(_cf, "kCFTypeDictionaryValueCallBacks")))
    try:
        return _app.AXIsProcessTrustedWithOptions(options)
    finally:
        _cf.CFRelease(options)


# --- Lectura ----------------------------------------------------------------
def enum_monitors() -> list[tuple[str, int, int, int, int, bool]]:
    """Lista de (dispositivo, izquierda, arriba, derecha, abajo, es_principal)."""
    displays = (c_uint32 * _MAX_DISPLAYS)()
    count = c_uint32()
    error = _app.CGGetActiveDisplayList(_MAX_DISPLAYS, displays, byref(count))
    if error:
        raise OSError(error, "CGGetActiveDisplayList falló")
    main = _app.CGMainDisplayID()
    found = []
    for display in displays[:count.value]:
        rect = _app.CGDisplayBounds(display)
        left, top = round(rect.x), round(rect.y)
        found.append((f"display-{display}", left, top, left + round(rect.width),
                      top + round(rect.height), display == main))
    return found


def cursor_pos() -> tuple[int, int]:
    event = _app.CGEventCreate(None)
    if not event:
        raise OSError("No se pudo leer la posición del cursor")
    try:
        point = _app.CGEventGetLocation(event)
    finally:
        _cf.CFRelease(event)
    return math.floor(point.x), math.floor(point.y)


def tick_count() -> int:
    """Milisegundos en 32 bits, con la misma forma que GetTickCount."""
    return int(time.monotonic() * 1000) & _TICK_MASK


_last_tick = 0
_tick_lock = threading.Lock()


def last_input_tick() -> int:
    """Momento de la última entrada, propia o de una persona.

    macOS informa la antigüedad y no el instante. Al restarla el resultado varía
    unos ms entre lecturas; se conserva el anterior para que no parezca entrada nueva.
    """
    global _last_tick
    age = _app.CGEventSourceSecondsSinceLastEventType(_SESSION_STATE, _ANY_INPUT)
    tick = (tick_count() - int(max(0.0, age) * 1000)) & _TICK_MASK
    with _tick_lock:
        distance = (tick - _last_tick) & _TICK_MASK
        if min(distance, _TICK_MASK + 1 - distance) > _TICK_JITTER_MS:
            _last_tick = tick
        return _last_tick


def any_mouse_button_down() -> bool:
    return any(_app.CGEventSourceButtonState(_SESSION_STATE, b) for b in _MOUSE_BUTTONS)


def any_modifier_down() -> bool:
    return bool(_app.CGEventSourceFlagsState(_SESSION_STATE) & _MODIFIER_FLAGS)


# --- Emisión ----------------------------------------------------------------
_ACTIVITY_EVERY_S = 1.0  # una ruta emite decenas de movimientos por segundo
_assertion = c_uint32(0)
_last_activity = float("-inf")


def _post(create: Callable[[int | None], list[int | None]]) -> None:
    # Sin permiso macOS descarta los eventos en silencio: hay que comprobarlo antes.
    if not has_permission():
        raise PermissionError(PERMISSION_HELP)
    source = _app.CGEventSourceCreate(_SESSION_STATE)
    if source:
        # Por defecto un evento sintético puede frenar 0,25 s la entrada real.
        _app.CGEventSourceSetLocalEventsSuppressionInterval(source, 0.0)
    events = create(source)
    try:
        if not all(events):
            raise OSError("macOS no pudo crear el evento de entrada")
        for event in events:
            _app.CGEventPost(_HID_TAP, event)
    finally:
        for reference in (*events, source):
            if reference:
                _cf.CFRelease(reference)
    _declare_activity()


def _declare_activity() -> None:
    """Reinicia el reloj de la pantalla, como hace SendInput en Windows.

    Un evento sintético por sí solo no siempre lo hace en macOS.
    """
    global _last_activity
    if time.monotonic() - _last_activity < _ACTIVITY_EVERY_S:
        return
    _last_activity = time.monotonic()
    name = _cf_string("Wallboard Pulse")
    error = _iokit.IOPMAssertionDeclareUserActivity(name, 0, byref(_assertion))
    _cf.CFRelease(name)
    if error:
        log.warning("IOPMAssertionDeclareUserActivity falló: 0x%08X", error & 0xFFFFFFFF)


def move_absolute(x: int, y: int) -> None:
    _post(lambda source: [
        _app.CGEventCreateMouseEvent(source, _MOUSE_MOVED, CGPoint(x, y), 0)])


def move_relative(dx: int) -> None:
    x, y = cursor_pos()
    move_absolute(x + dx, y)


def tap_key(name: str) -> None:
    code = KEY_CODES[name]

    def create(source: int | None) -> list[int | None]:
        events = [_app.CGEventCreateKeyboardEvent(source, code, down) for down in (True, False)]
        for event in filter(None, events):
            _app.CGEventSetFlags(event, _FLAG_FN)
        return events

    _post(create)


# --- Parada de emergencia ---------------------------------------------------
class EmergencyHotkey:
    """RegisterEventHotKey: no necesita permisos ni observa el resto del teclado.

    Carbon entrega el aviso en el hilo principal, a través del bucle de Tk, así
    que start() y stop() deben llamarse desde ese hilo.
    """

    label = HOTKEY_LABEL

    def __init__(self, on_trigger: Callable[[], None]) -> None:
        self._on_trigger = on_trigger
        self._callback = _HANDLER(self._handle)  # referencia viva para Carbon
        self._handler = c_void_p()
        self._hotkey = c_void_p()

    @property
    def active(self) -> bool:
        return bool(self._hotkey)

    def start(self) -> bool:
        if self.active:
            return True
        if not self._handler:
            spec = EventTypeSpec(_EVENT_CLASS_KEYBOARD, _EVENT_HOTKEY_PRESSED)
            error = _carbon.InstallEventHandler(
                _carbon.GetApplicationEventTarget(), self._callback, 1, byref(spec), None,
                byref(self._handler))
            if error:
                log.error("No se pudo preparar %s: error %d", HOTKEY_LABEL, error)
                return False
        error = _carbon.RegisterEventHotKey(
            _VK_F12, _CARBON_MODIFIERS, EventHotKeyID(_HOTKEY_SIGNATURE, 1),
            _carbon.GetApplicationEventTarget(), 0, byref(self._hotkey))
        if error:
            self._hotkey = c_void_p()
            log.error("No se pudo registrar %s: error %d", HOTKEY_LABEL, error)
        return self.active

    def stop(self) -> None:
        self._unregister()
        if self._handler:
            _carbon.RemoveEventHandler(self._handler)
            self._handler = c_void_p()

    def _unregister(self) -> None:
        if self._hotkey:
            _carbon.UnregisterEventHotKey(self._hotkey)
            self._hotkey = c_void_p()

    def _handle(self, _call, _event, _data) -> int:
        self._unregister()
        # En otro hilo: detener espera a los demás y no debe congelar la ventana.
        threading.Thread(target=self._on_trigger, name="hotkey", daemon=True).start()
        return 0
