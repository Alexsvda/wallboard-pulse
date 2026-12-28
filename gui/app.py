"""Ventana principal (customtkinter, tema oscuro).

Los hilos de trabajo nunca tocan widgets: la ventana consulta su estado cada
200 ms y recibe el log a través de una cola.
"""
from __future__ import annotations

import logging
import queue
import tkinter as tk
from tkinter import ttk

import customtkinter as ctk

from core import native
from core.config import (DETECT_ALL, DETECT_CURSOR, MODE_BOTH, MODE_KEYBOARD, MODE_MOUSE,
                         PATTERN_DRIFT, PATTERN_PULSE, PATTERN_ROUTE, SAFE_KEYS, AppConfig,
                         ConfigError, ConfigStore)
from core.idle_tracker import IdleTracker
from core.monitors import Monitor, find_monitor, list_monitors, monitor_at
from core.native import EmergencyHotkey
from core.scheduler import EngineState, Scheduler

log = logging.getLogger("wallboard.gui")

REFRESH_MS = 200
CAPTURE_SECONDS = 3
MAX_LOG_LINES = 300
ALL_MONITORS = "Todos / Posición actual"

MODE_LABELS = {"Solo Mouse": MODE_MOUSE, "Solo Teclado": MODE_KEYBOARD, "Ambos": MODE_BOTH}
PATTERN_LABELS = {"Micro-pulso": PATTERN_PULSE, "Ruta de puntos": PATTERN_ROUTE,
                  "Deriva suave": PATTERN_DRIFT}
STATE_COLORS = {EngineState.STOPPED: "#9aa0a6", EngineState.WAITING: "#5aa9ff",
                EngineState.RUNNING: "#4cd07d", EngineState.PAUSED: "#f5b041"}
DANGER, DANGER_HOVER = "#b3372f", "#8f2b25"
MUTED = "#9aa0a6"


def _label_for(options: dict[str, str], value: str) -> str:
    return next(label for label, option in options.items() if option == value)


class _QueueLogHandler(logging.Handler):
    def __init__(self, target: queue.SimpleQueue) -> None:
        super().__init__()
        self._target = target
        self.setFormatter(logging.Formatter("%(asctime)s  %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        # Sin traza: el detalle completo queda en app.log.
        clean = logging.makeLogRecord({**record.__dict__, "exc_info": None, "exc_text": None})
        self._target.put(self.format(clean))


class App(ctk.CTk):
    def __init__(self, store: ConfigStore, config: AppConfig, tracker: IdleTracker,
                 scheduler: Scheduler, hotkey: EmergencyHotkey) -> None:
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        super().__init__()
        self._store = store
        self._config = config
        self._tracker = tracker
        self._scheduler = scheduler
        self._hotkey = hotkey
        self._monitor_options: dict[str, str] = {}
        self._capture_left = 0
        self._capture_job: str | None = None
        self._refresh_job: str | None = None
        self._shown: dict[ctk.CTkBaseClass, dict] = {}

        self._log_queue: queue.SimpleQueue = queue.SimpleQueue()
        self._log_handler = _QueueLogHandler(self._log_queue)
        logging.getLogger("wallboard").addHandler(self._log_handler)

        self._icons = self._prepare_icons()

        # La bandeja corre en otro hilo; sus acciones se ejecutan aquí por la cola.
        self._tray_queue: queue.SimpleQueue = queue.SimpleQueue()
        self._tray = None
        self._tray_hint_shown = False
        self.on_exit = lambda: None
        self._tray_state = None
        self._closing = False
        if native.SystemTray is not None:
            self._tray = native.SystemTray(
                title="Wallboard Pulse",
                on_show=lambda: self._tray_queue.put("show"),
                on_toggle=lambda: self._tray_queue.put("toggle"),
                on_quit=lambda: self._tray_queue.put("quit"),
                toggle_label=lambda: "Detener" if self._scheduler.running else "Iniciar",
                icon_path=self._icons.get("brand") if self._icons else None)

        self.title("Wallboard Pulse")
        self.geometry("940x650")
        self.minsize(900, 620)
        self.grid_columnconfigure(0, weight=1, uniform="col")
        self.grid_columnconfigure(1, weight=1, uniform="col")
        self.grid_rowconfigure(1, weight=1)

        self._build_banner()
        self._build_left()
        self._build_right()
        self._load_into_widgets(config)

        self._apply_window_icon()
        self.protocol("WM_DELETE_WINDOW", self._on_close_request)
        if native.IS_MAC:
            # Cmd+Q cierra el proceso sin pasar por WM_DELETE_WINDOW.
            self.createcommand("::tk::mac::Quit", self._on_close)
        if self._tray is not None and not self._tray.start():
            self._tray = None
        self._refresh()

    # --- Iconos -----------------------------------------------------------
    def _prepare_icons(self) -> dict[str, str] | None:
        """Genera un .ico de marca y uno por estado en una carpeta temporal.

        Devuelve rutas por estado, o None si Pillow no está (la app sigue sin icono).
        """
        try:
            import tempfile
            from pathlib import Path
            from core import icon
            folder = Path(tempfile.gettempdir()) / "wallboard_pulse_icons"
            folder.mkdir(parents=True, exist_ok=True)
            icons = {}
            brand = folder / "wallboard.ico"
            icon.write_ico(str(brand))
            icons["brand"] = str(brand)
            png = folder / "wallboard.png"
            icon.save_png(str(png), 128)  # para la ventana vía Tk (lee PNG sin Pillow/ImageTk)
            icons["png"] = str(png)
            for state in EngineState:
                path = folder / f"wallboard_{state.name.lower()}.ico"
                icon.write_ico(str(path), icon.accent_for(state.value))
                icons[state.value] = str(path)
            return icons
        except Exception:
            log.warning("No se pudieron generar los iconos; se usa el genérico", exc_info=True)
            return None

    def _apply_window_icon(self) -> None:
        if not self._icons:
            return
        try:
            if native.IS_WINDOWS:
                self.iconbitmap(default=self._icons["brand"])
            else:
                # Tk 8.6 lee PNG directamente; se conserva la referencia a la imagen.
                self._window_photo = tk.PhotoImage(file=self._icons["png"], master=self)
                self.iconphoto(True, self._window_photo)
        except Exception:
            log.warning("No se pudo aplicar el icono a la ventana", exc_info=True)

    # --- Construcción -----------------------------------------------------
    def _build_banner(self) -> None:
        self._banner = ctk.CTkLabel(self, text="", corner_radius=6, height=30,
                                    fg_color="#4a2320", text_color="#ffd9d5")
        self._banner.grid(row=0, column=0, columnspan=2, sticky="ew", padx=10, pady=(10, 4))

    def _build_left(self) -> None:
        left = ctk.CTkFrame(self, fg_color="transparent")
        left.grid(row=1, column=0, sticky="nsew", padx=(10, 5), pady=(4, 10))
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(2, weight=1)

        panel = ctk.CTkFrame(left)
        panel.grid(row=0, column=0, sticky="ew")
        panel.grid_columnconfigure(1, weight=1)
        self._values: dict[str, ctk.CTkLabel] = {}
        rows = (("state", "Estado"), ("detail", "Detalle"), ("position", "Cursor (x, y)"),
                ("monitor", "Monitor"), ("human", "Inactividad humana"),
                ("system", "Inactividad según el sistema"))
        for row, (key, title) in enumerate(rows):
            top = 8 if row == 0 else 1
            bottom = 8 if row == len(rows) - 1 else 1
            ctk.CTkLabel(panel, text=title, text_color=MUTED).grid(
                row=row, column=0, sticky="w", padx=(12, 8), pady=(top, bottom))
            value = ctk.CTkLabel(panel, text="-", font=ctk.CTkFont(weight="bold"))
            value.grid(row=row, column=1, sticky="e", padx=(0, 12), pady=(top, bottom))
            self._values[key] = value

        buttons = ctk.CTkFrame(left, fg_color="transparent")
        buttons.grid(row=1, column=0, sticky="ew", pady=8)
        buttons.grid_columnconfigure((0, 1), weight=1, uniform="buttons")
        self._start_button = ctk.CTkButton(buttons, text="Iniciar", command=self._on_start_stop)
        self._pause_button = ctk.CTkButton(buttons, text="Pausar", command=self._on_pause)
        self._test_button = ctk.CTkButton(
            buttons, text="Probar 1 pulso", command=self._on_test, fg_color="gray30",
            hover_color="gray25")
        save_button = ctk.CTkButton(
            buttons, text="Guardar config", command=self._on_save, fg_color="gray30",
            hover_color="gray25")
        self._start_button.grid(row=0, column=0, sticky="ew", padx=(0, 4), pady=(0, 6))
        self._pause_button.grid(row=0, column=1, sticky="ew", padx=(4, 0), pady=(0, 6))
        self._test_button.grid(row=1, column=0, sticky="ew", padx=(0, 4))
        save_button.grid(row=1, column=1, sticky="ew", padx=(4, 0))
        self._start_colors = (self._start_button.cget("fg_color"),
                              self._start_button.cget("hover_color"))

        hide_text = ("Ocultar en la bandeja" if self._tray is not None
                     else "Minimizar" if native.IS_MAC else "Minimizar")
        self._hide_button = ctk.CTkButton(
            buttons, text=hide_text, command=self._on_hide, fg_color="gray30",
            hover_color="gray25")
        self._hide_button.grid(row=2, column=0, sticky="ew", padx=(0, 4), pady=(6, 0))
        ctk.CTkButton(
            buttons, text="Salir", command=self._on_close, fg_color=DANGER,
            hover_color=DANGER_HOVER).grid(
            row=2, column=1, sticky="ew", padx=(4, 0), pady=(6, 0))

        self._log_box = ctk.CTkTextbox(left, state="disabled", wrap="word",
                                       font=ctk.CTkFont(family=native.MONO_FONT, size=12))
        self._log_box.grid(row=2, column=0, sticky="nsew")

    def _build_right(self) -> None:
        right = ctk.CTkFrame(self, fg_color="transparent")
        right.grid(row=1, column=1, sticky="nsew", padx=(5, 10), pady=(4, 10))
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(1, weight=1)

        general = ctk.CTkFrame(right)
        general.grid(row=0, column=0, sticky="ew")
        general.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(general, text="Monitor destino", text_color=MUTED).grid(
            row=0, column=0, sticky="w", padx=12, pady=(6, 0))
        self._monitor_menu = ctk.CTkOptionMenu(general, values=[ALL_MONITORS],
                                               dynamic_resizing=False)
        self._monitor_menu.grid(row=1, column=0, sticky="ew", padx=(12, 6))
        ctk.CTkButton(general, text="Actualizar", width=84, fg_color="gray30",
                      hover_color="gray25", command=self._on_refresh_monitors).grid(
            row=1, column=1, padx=(0, 12))
        ctk.CTkLabel(general, text="Modo de simulación", text_color=MUTED).grid(
            row=2, column=0, sticky="w", padx=12, pady=(6, 0))
        self._mode = ctk.CTkSegmentedButton(general, values=list(MODE_LABELS))
        self._mode.grid(row=3, column=0, columnspan=2, sticky="ew", padx=12, pady=(0, 12))

        tabs = ctk.CTkTabview(right)
        tabs.grid(row=1, column=0, sticky="nsew", pady=(4, 0))
        self._build_mouse_tab(tabs.add("Mouse"))
        self._build_keyboard_tab(tabs.add("Teclado"))
        self._build_time_tab(tabs.add("Tiempo"))

    def _build_mouse_tab(self, tab: ctk.CTkFrame) -> None:
        tab.grid_columnconfigure(0, weight=1)
        tab.grid_rowconfigure(3, weight=1)
        self._pattern = ctk.CTkSegmentedButton(tab, values=list(PATTERN_LABELS))
        self._pattern.grid(row=0, column=0, sticky="ew")

        numbers = ctk.CTkFrame(tab, fg_color="transparent")
        numbers.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        self._delta = self._entry(numbers, "Magnitud (px)", 0)
        self._segment = self._entry(numbers, "ms por tramo", 1)

        self._return_origin = ctk.CTkCheckBox(
            tab, text="Volver a la posición original al terminar la ruta")
        self._return_origin.grid(row=2, column=0, sticky="w", pady=8)

        style = ttk.Style(self)
        style.theme_use("clam")
        scale = ctk.ScalingTracker.get_window_scaling(self)
        style.configure("Points.Treeview", background="#242424", fieldbackground="#242424",
                        foreground="#e6e6e6", borderwidth=0, bordercolor="#242424",
                        lightcolor="#242424", darkcolor="#242424",
                        rowheight=round(22 * scale))
        style.configure("Points.Treeview.Heading", background="#333333",
                        foreground="#e6e6e6", relief="flat")
        style.map("Points.Treeview", background=[("selected", "#1f538d")])
        style.map("Points.Treeview.Heading", background=[("active", "#3d3d3d")])
        holder = ctk.CTkFrame(tab)
        holder.grid(row=3, column=0, sticky="nsew")
        holder.grid_columnconfigure(0, weight=1)
        holder.grid_rowconfigure(0, weight=1)
        self._table = ttk.Treeview(holder, columns=("x", "y", "monitor"), show="headings",
                                   height=4, style="Points.Treeview", selectmode="browse")
        for column, title, width in (("x", "X", 60), ("y", "Y", 60), ("monitor", "Monitor", 130)):
            self._table.heading(column, text=title)
            self._table.column(column, width=round(width * scale), anchor="center")
        self._table.grid(row=0, column=0, sticky="nsew", padx=(4, 0), pady=4)
        scroll = ctk.CTkScrollbar(holder, command=self._table.yview)
        scroll.grid(row=0, column=1, sticky="ns", pady=4)
        self._table.configure(yscrollcommand=scroll.set)
        self._table.bind("<<TreeviewSelect>>", self._on_point_selected)

        self._capture_button = ctk.CTkButton(tab, text="Capturar posición (3 s)",
                                             command=self._on_capture)
        self._capture_button.grid(row=4, column=0, sticky="ew", pady=(8, 6))

        editor = ctk.CTkFrame(tab, fg_color="transparent")
        editor.grid(row=5, column=0, sticky="ew")
        editor.grid_columnconfigure((0, 1, 2, 3), weight=1, uniform="editor")
        self._point_x = ctk.CTkEntry(editor, placeholder_text="X", width=60)
        self._point_y = ctk.CTkEntry(editor, placeholder_text="Y", width=60)
        self._point_x.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self._point_y.grid(row=0, column=1, sticky="ew", padx=(0, 4))
        actions = (("Agregar", self._on_point_add, 0, 2), ("Cambiar", self._on_point_update, 0, 3),
                   ("Subir", lambda: self._on_point_move(-1), 1, 0),
                   ("Bajar", lambda: self._on_point_move(1), 1, 1),
                   ("Eliminar", self._on_point_delete, 1, 2),
                   ("Vaciar", self._on_point_clear, 1, 3))
        for text, command, row, column in actions:
            ctk.CTkButton(editor, text=text, command=command, width=60, fg_color="gray30",
                          hover_color="gray25").grid(
                row=row, column=column, sticky="ew",
                padx=(0, 0 if column == 3 else 4), pady=(0 if row == 0 else 6, 0))

    def _build_keyboard_tab(self, tab: ctk.CTkFrame) -> None:
        ctk.CTkLabel(tab, text="Tecla segura", text_color=MUTED).pack(anchor="w")
        self._key = ctk.CTkOptionMenu(tab, values=list(SAFE_KEYS))
        self._key.pack(anchor="w")
        ctk.CTkLabel(
            tab, justify="left", wraplength=380, text_color=MUTED,
            text="Se envía pulsación y liberación, sin repetición. Solo se usa si el modo es "
                 "«Solo Teclado» o «Ambos».\n\nAlt, Tab, Win/Cmd, Enter, Esc, Espacio y Shift "
                 "están bloqueadas por diseño.").pack(anchor="w", pady=(12, 0))

    def _build_time_tab(self, tab: ctk.CTkFrame) -> None:
        interval = ctk.CTkFrame(tab, fg_color="transparent")
        interval.pack(fill="x")
        self._interval_min = self._entry(interval, "Intervalo mín. (s)", 0)
        self._interval_max = self._entry(interval, "Intervalo máx. (s)", 1)
        ctk.CTkLabel(tab, text="Con mín. = máx. el intervalo es fijo.",
                     text_color=MUTED).pack(anchor="w")

        idle = ctk.CTkFrame(tab, fg_color="transparent")
        idle.pack(fill="x", pady=(8, 0))
        self._idle_threshold = self._entry(idle, "Umbral de inactividad (s)", 0)

        self._cursor_only = ctk.CTkCheckBox(
            tab, text="Detectar personas solo por movimiento del mouse")
        self._cursor_only.pack(anchor="w", pady=(12, 0))
        ctk.CTkLabel(
            tab, justify="left", wraplength=380, text_color=MUTED,
            text="Actívalo si el otro script envía teclas (Alt+Tab, por ejemplo): si no, "
                 "esas teclas se toman como actividad humana.").pack(anchor="w")

        self._schedule = ctk.CTkCheckBox(tab, text="Limitar a una ventana horaria")
        self._schedule.pack(anchor="w", pady=(14, 4))
        hours = ctk.CTkFrame(tab, fg_color="transparent")
        hours.pack(fill="x")
        self._schedule_start = self._entry(hours, "Inicio (HH:MM)", 0)
        self._schedule_end = self._entry(hours, "Fin (HH:MM)", 1)

    @staticmethod
    def _entry(parent: ctk.CTkFrame, title: str, column: int) -> ctk.CTkEntry:
        parent.grid_columnconfigure((0, 1), weight=1, uniform="entry")
        pad = (0, 4) if column == 0 else (4, 0)
        ctk.CTkLabel(parent, text=title, text_color=MUTED).grid(
            row=0, column=column, sticky="w", padx=pad)
        entry = ctk.CTkEntry(parent)
        entry.grid(row=1, column=column, sticky="ew", padx=pad)
        return entry

    # --- Configuración <-> widgets ----------------------------------------
    @staticmethod
    def _set_entry(entry: ctk.CTkEntry, value: object) -> None:
        entry.delete(0, "end")
        entry.insert(0, f"{value:g}" if isinstance(value, float) else str(value))

    @staticmethod
    def _set_check(box: ctk.CTkCheckBox, value: bool) -> None:
        box.select() if value else box.deselect()

    def _load_into_widgets(self, config: AppConfig) -> None:
        self._load_monitors(config.monitor_device)
        self._mode.set(_label_for(MODE_LABELS, config.mode))
        self._pattern.set(_label_for(PATTERN_LABELS, config.mouse_pattern))
        self._set_entry(self._delta, config.delta_px)
        self._set_entry(self._segment, config.segment_ms)
        self._set_check(self._return_origin, config.return_to_origin)
        for x, y in config.points:
            self._insert_point(x, y)
        self._key.set(config.key_name)
        self._set_entry(self._interval_min, config.interval_min_s)
        self._set_entry(self._interval_max, config.interval_max_s)
        self._set_entry(self._idle_threshold, config.idle_threshold_s)
        self._set_check(self._cursor_only, config.human_detection == DETECT_CURSOR)
        self._set_check(self._schedule, config.schedule_enabled)
        self._set_entry(self._schedule_start, config.schedule_start)
        self._set_entry(self._schedule_end, config.schedule_end)

    @staticmethod
    def _number(entry: ctk.CTkEntry, name: str, kind: type) -> int | float:
        text = entry.get().strip().replace(",", ".")
        try:
            return kind(text)
        except ValueError:
            wanted = "un número entero" if kind is int else "un número"
            raise ConfigError(f"{name}: «{text}» no es {wanted}.") from None

    def _collect(self) -> AppConfig:
        return AppConfig(
            monitor_device=self._monitor_options[self._monitor_menu.get()],
            mode=MODE_LABELS[self._mode.get()],
            mouse_pattern=PATTERN_LABELS[self._pattern.get()],
            delta_px=self._number(self._delta, "Magnitud", int),
            pulse_return_ms=self._config.pulse_return_ms,
            points=self._points(),
            segment_ms=self._number(self._segment, "ms por tramo", int),
            return_to_origin=bool(self._return_origin.get()),
            key_name=self._key.get(),
            interval_min_s=self._number(self._interval_min, "Intervalo mínimo", float),
            interval_max_s=self._number(self._interval_max, "Intervalo máximo", float),
            idle_threshold_s=self._number(self._idle_threshold, "Umbral", float),
            schedule_enabled=bool(self._schedule.get()),
            schedule_start=self._schedule_start.get().strip(),
            schedule_end=self._schedule_end.get().strip(),
            human_detection=DETECT_CURSOR if self._cursor_only.get() else DETECT_ALL,
            synthetic_tolerance_ms=self._config.synthetic_tolerance_ms,
        ).validate()

    def _apply(self) -> bool:
        """Valida, aplica al motor y guarda. False si algún valor es inválido."""
        try:
            config = self._collect()
        except ConfigError as exc:
            log.warning("Configuración no aplicada. %s", exc)
            return False
        self._config = config
        self._scheduler.apply_config(config)
        try:
            self._store.save(config)
        except OSError as exc:
            log.error("Aplicada, pero no se pudo guardar config.json: %s", exc)
        return True

    # --- Monitores --------------------------------------------------------
    def _monitors(self) -> list[Monitor]:
        try:
            return list_monitors()
        except OSError as exc:
            log.warning("No se pudieron leer los monitores: %s", exc)
            return []

    def _load_monitors(self, selected: str) -> int:
        monitors = self._monitors()
        self._monitor_options = {ALL_MONITORS: ""}
        self._monitor_options.update({m.label: m.device for m in monitors})
        if selected and find_monitor(selected, monitors) is None:
            self._monitor_options[f"{selected} (no conectado)"] = selected
        self._monitor_menu.configure(values=list(self._monitor_options))
        self._monitor_menu.set(_label_for(self._monitor_options, selected))
        return len(monitors)

    def _on_refresh_monitors(self) -> None:
        count = self._load_monitors(self._monitor_options[self._monitor_menu.get()])
        log.info("%d monitor(es) detectado(s)", count)

    # --- Puntos -----------------------------------------------------------
    def _points(self) -> list[list[int]]:
        return [[int(v) for v in self._table.item(row, "values")[:2]]
                for row in self._table.get_children()]

    def _point_values(self, x: int, y: int) -> tuple[int, int, str]:
        screen = monitor_at(x, y, self._monitors())
        return x, y, screen.name if screen else "fuera de pantalla"

    def _insert_point(self, x: int, y: int) -> None:
        row = self._table.insert("", "end", values=self._point_values(x, y))
        self._table.see(row)

    def _selected_row(self) -> str | None:
        selection = self._table.selection()
        if not selection:
            log.warning("Selecciona primero un punto de la tabla")
            return None
        return selection[0]

    def _point_accepted(self, x: int, y: int) -> bool:
        monitors = self._monitors()
        device = self._monitor_options[self._monitor_menu.get()]
        target = find_monitor(device, monitors) if device else None
        if device and (target is None or not target.contains(x, y)):
            log.warning("Punto (%d, %d) rechazado: está fuera del monitor destino", x, y)
            return False
        if not monitor_at(x, y, monitors):
            log.warning("Punto (%d, %d) rechazado: está fuera de pantalla", x, y)
            return False
        return True

    def _typed_point(self) -> tuple[int, int] | None:
        try:
            x = self._number(self._point_x, "X", int)
            y = self._number(self._point_y, "Y", int)
        except ConfigError as exc:
            log.warning("%s", exc)
            return None
        return (x, y) if self._point_accepted(x, y) else None

    def _on_point_selected(self, _event: tk.Event) -> None:
        selection = self._table.selection()
        if selection:
            x, y = self._table.item(selection[0], "values")[:2]
            self._set_entry(self._point_x, x)
            self._set_entry(self._point_y, y)

    def _on_point_add(self) -> None:
        if point := self._typed_point():
            self._insert_point(*point)
            self._apply()

    def _on_point_update(self) -> None:
        row = self._selected_row()
        if row and (point := self._typed_point()):
            self._table.item(row, values=self._point_values(*point))
            self._apply()

    def _on_point_move(self, offset: int) -> None:
        if row := self._selected_row():
            self._table.move(row, "", max(0, self._table.index(row) + offset))
            self._apply()

    def _on_point_delete(self) -> None:
        if row := self._selected_row():
            self._table.delete(row)
            self._apply()

    def _on_point_clear(self) -> None:
        self._table.delete(*self._table.get_children())
        self._apply()

    def _on_capture(self) -> None:
        self._capture_left = CAPTURE_SECONDS
        self._capture_button.configure(state="disabled")
        self._capture_tick()

    def _capture_tick(self) -> None:
        if self._capture_left > 0:
            self._capture_button.configure(
                text=f"Lleva el cursor al punto... {self._capture_left}")
            self._capture_left -= 1
            self._capture_job = self.after(1000, self._capture_tick)
            return
        self._capture_job = None
        self._capture_button.configure(text="Capturar posición (3 s)", state="normal")
        try:
            x, y = native.cursor_pos()
        except OSError as exc:
            log.warning("No se pudo capturar la posición: %s", exc)
            return
        if self._point_accepted(x, y):
            self._insert_point(x, y)
            log.info("Punto capturado: (%d, %d)", x, y)
            self._apply()

    # --- Motor ------------------------------------------------------------
    def _rearm(self) -> None:
        """Vuelve a levantar lo que la parada de emergencia cerró."""
        if not native.request_permission():
            log.warning("%s", native.PERMISSION_HELP)
        self._tracker.start()
        self._hotkey.start()

    def _on_start_stop(self) -> None:
        if self._scheduler.running:
            self._scheduler.stop()
        elif self._apply():
            self._rearm()
            self._scheduler.start()

    def _on_pause(self) -> None:
        if self._scheduler.running:
            self._scheduler.toggle_pause()

    # --- Bandeja y minimizar ---------------------------------------------
    def _on_hide(self) -> None:
        """Esconde la ventana sin detener el motor."""
        if self._tray is not None:
            self.withdraw()  # también quita el botón de la barra de tareas
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                log.info("Wallboard Pulse sigue trabajando en la bandeja, junto al reloj. "
                         "Doble clic en el icono para volver a abrirlo.")
        else:
            self.iconify()

    def _show_window(self) -> None:
        self.deiconify()
        self.lift()
        self.focus_force()

    def _drain_tray(self) -> None:
        while not self._tray_queue.empty():
            action = self._tray_queue.get_nowait()
            if action == "show":
                self._show_window()
            elif action == "toggle":
                self._on_start_stop()
            elif action == "quit":
                self._on_close()

    def _on_test(self) -> None:
        if self._apply():
            self._rearm()
            self._scheduler.test_pulse()

    def _on_save(self) -> None:
        if self._apply():
            log.info("Configuración guardada y aplicada")

    # --- Refresco ---------------------------------------------------------
    def _update(self, widget: ctk.CTkBaseClass, **options) -> None:
        """Repinta solo si algo cambió: evita parpadeo y eventos bajo el cursor."""
        if self._shown.get(widget) != options:
            self._shown[widget] = options
            widget.configure(**options)

    def _refresh(self) -> None:
        self._drain_log()
        self._drain_tray()
        if self._closing:
            return  # Salir desde la bandeja pudo destruir ya los widgets.
        state, detail = self._scheduler.status
        self._update(self._values["state"], text=state.value, text_color=STATE_COLORS[state])
        self._update(self._values["detail"], text=detail or "-")
        if self._tray is not None and state is not self._tray_state:
            self._tray_state = state
            self._tray.set_tip(f"Wallboard Pulse - {state.value}")
            if self._icons and state.value in self._icons:
                self._tray.set_icon_file(self._icons[state.value])

        data = self._tracker.telemetry
        if data:
            screen = data.monitor
            self._update(self._values["position"], text=f"({data.x}, {data.y})")
            self._update(
                self._values["monitor"],
                text=f"{screen.name} · {screen.width}×{screen.height}" if screen else "-")
            self._update(self._values["human"], text=f"{data.human_idle_s:.1f} s")
            self._update(self._values["system"], text=f"{data.system_idle_s:.1f} s")
        else:
            for key in ("position", "monitor", "human", "system"):
                self._update(self._values[key], text="-")

        running = self._scheduler.running
        color, hover = (DANGER, DANGER_HOVER) if running else self._start_colors
        self._update(self._start_button, text="Detener" if running else "Iniciar",
                     fg_color=color, hover_color=hover)
        self._update(self._pause_button,
                     text="Reanudar" if self._scheduler.paused else "Pausar",
                     state="normal" if running else "disabled")
        self._update(self._test_button, state="disabled" if self._scheduler.testing else "normal")
        self._update(
            self._banner,
            text=f"Parada de emergencia global: {self._hotkey.label}" if self._hotkey.active
            else f"{self._hotkey.label} NO está activo. Se registra al pulsar Iniciar.")
        self._refresh_job = self.after(REFRESH_MS, self._refresh)

    def _drain_log(self) -> None:
        lines = []
        while not self._log_queue.empty():
            lines.append(self._log_queue.get_nowait())
        if not lines:
            return
        self._log_box.configure(state="normal")
        self._log_box.insert("end", "\n".join(lines) + "\n")
        excess = int(self._log_box.index("end-1c").split(".")[0]) - MAX_LOG_LINES
        if excess > 0:
            self._log_box.delete("1.0", f"{excess + 1}.0")
        self._log_box.configure(state="disabled")
        self._log_box.see("end")

    def report_callback_exception(self, exc_type, exc, traceback) -> None:
        log.error("Error en la interfaz: %s", exc, exc_info=(exc_type, exc, traceback))

    def _on_close_request(self) -> None:
        """La X de la ventana esconde en la bandeja; el motor sigue. Salir, en la bandeja."""
        if self._tray is not None and not self._closing:
            self._on_hide()
        else:
            self._on_close()

    def _on_close(self) -> None:
        if self._closing:
            return
        self._closing = True
        self.on_exit()  # arma el cierre forzado por si algo se queda colgado
        steps = [self._scheduler.stop, self._hotkey.stop, self._tracker.stop, self._apply]
        if self._tray is not None:
            steps.append(self._tray.stop)
        try:
            for step in steps:
                try:
                    step()
                except Exception:
                    log.exception("Fallo un paso del cierre")
            for job in (self._refresh_job, self._capture_job):
                if job:
                    self.after_cancel(job)
        finally:
            logging.getLogger("wallboard").removeHandler(self._log_handler)
            self.quit()
            self.destroy()
