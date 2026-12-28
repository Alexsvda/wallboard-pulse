# Wallboard Pulse

<p align="center"><img src="docs/icono.png" alt="Icono de Wallboard Pulse según el estado" width="640"></p>

Mantiene despierta una pantalla (un wallboard, un kiosco, un panel de monitoreo) cuando nadie está usando el equipo. Cada cierto tiempo mueve el cursor 1 píxel y lo devuelve, o envía una tecla de función sin uso. Si detecta que una persona está usando el equipo, se detiene y espera.

- Sin clics, sin rueda y sin cambiar el foco de las ventanas, para convivir con otras automatizaciones.
- Varios monitores, con micro-pulso, ruta de puntos o deriva suave.
- Intervalo fijo o aleatorio, umbral de inactividad y horario opcional.
- Bandeja del sistema en Windows, con icono de color según el estado.
- Parada de emergencia global.

![Ventana principal](docs/captura.png)

## Úsalo con responsabilidad

Wallboard Pulse **impide el bloqueo y el reposo de la pantalla por inactividad**, que suelen ser controles de seguridad. En un equipo de empresa, **pide autorización a TI** antes de usarlo y respeta las políticas de tu organización. No dejes desatendido y desbloqueado un equipo con información sensible. No está pensado para aparentar actividad ante sistemas de control laboral.

## Requisitos

| | Windows | macOS |
|---|---|---|
| Sistema | Windows 10 u 11 de 64 bits | macOS 11 o superior |
| Python | 3.11 o superior de [python.org](https://www.python.org/downloads/), con "tcl/tk" | 3.11 o superior de python.org (el del sistema trae un Tk antiguo) |
| Permisos | Ninguno especial | Accesibilidad |
| Red | Solo para instalar (pypi.org) | Solo para instalar (pypi.org) |

Librerías: `customtkinter` y `pillow` (ver `requirements.txt`). `pyinstaller` solo si vas a compilar.

## Instalación

Descarga el proyecto (botón **Code > Download ZIP**, o `git clone`) en una carpeta donde puedas ejecutar programas y abre una terminal en ella.

```powershell
python instalar.py        # Windows
```

```bash
python3 instalar.py       # macOS
```

Crea un entorno propio en `.venv`, instala las librerías y deja un acceso en el Escritorio. No muevas la carpeta después; si la mueves, vuelve a ejecutar el instalador.

**Windows con restricciones de empresa:** si aparece `WinError 1260`, la política de grupo no deja ejecutar programas en esa carpeta. Pide a TI una carpeta autorizada y copia el proyecto allí. No intentes saltarte la política.

**macOS:** la primera vez que pulses `Iniciar` o `Probar 1 pulso`, activa la app desde la que se ejecuta (Terminal, por ejemplo) en `Ajustes del Sistema > Privacidad y seguridad > Accesibilidad` y vuelve a abrirla.

### Instalación manual

```bash
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt   # Windows
.venv\Scripts\python.exe main.py
./.venv/bin/python -m pip install -r requirements.txt          # macOS
./.venv/bin/python main.py
```

## Uso

1. Deja los valores iniciales (`Solo Mouse`, `Micro-pulso`, 1 px) y pulsa **Probar 1 pulso**.
2. En la pestaña **Tiempo**, ajusta el intervalo y el umbral de inactividad.
3. Pulsa **Iniciar**.
4. **Ocultar en la bandeja** (o la X) lo deja trabajando junto al reloj. Para cerrarlo del todo, usa **Salir**. En macOS el botón minimiza al Dock.

Para comprobar que funciona: con cada pulso, "Inactividad según el sistema" vuelve a 0 mientras "Inactividad humana" sigue subiendo.

### Parada de emergencia

| Windows | macOS |
|---|---|
| `Ctrl + F11` | `Ctrl + Option + Shift + F12` |

En portátiles puede requerir `fn`. En Windows, si la combinación está ocupada, se usa otra y la ventana la muestra arriba. Mientras la app está abierta, esa combinación no llega a otros programas.

## Compilar un ejecutable

```bash
python instalar.py --compilar     # python3 en macOS
```

Genera `dist\WallboardPulse.exe` o `dist/WallboardPulse.app`. PyInstaller no compila de un sistema para otro. Los binarios no van firmados: Windows SmartScreen o Gatekeeper pueden pedir confirmación.

## Cosas que conviene saber

- Si otro programa envía teclas, activa **Detectar personas solo por movimiento del mouse**, o la app puede quedar siempre en pausa.
- Con el mouse presionado no se emite ningún pulso. Si alguien lo mueve durante una ruta, se cancela.
- No se puede enviar entrada con la sesión bloqueada, en avisos UAC ni sobre ventanas de administrador.
- En macOS las teclas disponibles son `F13` y `F16` a `F20`; en Windows, `F13` a `F24`.
- No impide el reposo al cerrar la tapa del portátil.
- La configuración (`config.json`) y el registro (`app.log`) se guardan junto a la app. La `.app` de macOS usa `~/Library/Application Support/WallboardPulse`.

## Desinstalar

Pulsa **Salir**, borra el acceso del Escritorio y la carpeta del proyecto.

## Estado de las pruebas

- **Windows:** usada en un equipo real.
- **macOS:** en un Mac real se comprobaron la ventana, la lectura de pantalla e inactividad y la compilación. El envío de pulsos solo se probó con funciones simuladas.
- **Varios monitores:** solo probado de forma simulada.

Se agradecen reportes y contribuciones.

## Estructura

```
├── instalar.py             Instalador para Windows y macOS
├── main.py                 Entrada, errores y cierre limpio
├── core/
│   ├── native.py           Elige el módulo del sistema operativo
│   ├── winapi.py           ctypes de Windows
│   ├── macapi.py           ctypes y parada de emergencia de macOS
│   ├── hotkey_win.py       Parada de emergencia en Windows
│   ├── tray_win.py         Bandeja del sistema
│   ├── icon.py             Icono dibujado por código
│   ├── monitors.py         Pantallas y coordenadas
│   ├── input_adapters.py   Mouse y teclado
│   ├── idle_tracker.py     Inactividad humana
│   ├── scheduler.py        Motor
│   └── config.py           Configuración
└── gui/app.py              Interfaz
```

## Licencia

[MIT](LICENSE).
