"""Elige el módulo del sistema operativo. El resto de la app solo usa este.

`winapi` y `macapi` ofrecen las mismas funciones y constantes; ninguno de los
dos expone clics, rueda ni manejo de foco o de ventanas.
"""
from __future__ import annotations

import sys

IS_WINDOWS = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"

if IS_MAC:
    SystemTray = None  # macOS no tiene bandeja; la ventana se minimiza al Dock

    def single_instance() -> bool:
        return True  # macOS ya evita abrir dos veces la misma .app

    from core.macapi import (
        DEFAULT_KEY, HOTKEY_LABEL, KEY_CODES, MONO_FONT, PERMISSION_HELP, EmergencyHotkey,
        any_modifier_down, any_mouse_button_down, cursor_pos, enum_monitors, has_permission,
        last_input_tick, move_absolute, move_relative, prepare_process, request_permission,
        tap_key, tick_count)
elif IS_WINDOWS:
    from core.hotkey_win import HOTKEY_LABEL, EmergencyHotkey
    from core.tray_win import SystemTray, single_instance
    from core.winapi import (
        DEFAULT_KEY, KEY_CODES, MONO_FONT, PERMISSION_HELP, any_modifier_down,
        any_mouse_button_down, cursor_pos, enum_monitors, has_permission, last_input_tick,
        move_absolute, move_relative, prepare_process, request_permission, tap_key, tick_count)
else:
    raise ImportError("Wallboard Pulse requiere Windows 10/11 o macOS 11 o superior.")
