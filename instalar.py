"""Instala Wallboard Pulse en esta misma carpeta y deja un acceso en el Escritorio.

    Windows:  python instalar.py            (añade --compilar para crear el .exe)
    macOS:    python3 instalar.py           (añade --compilar para crear la .app)

Crea un entorno propio en .venv, descarga las librerías de pypi.org y no necesita
permisos de administrador salvo que la carpeta los exija.
"""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

TARGET = Path(__file__).resolve().parent
WINDOWS = sys.platform == "win32"


def check_system() -> None:
    if not WINDOWS and sys.platform != "darwin":
        sys.exit("Wallboard Pulse funciona en Windows 10/11 y macOS.")
    if sys.version_info < (3, 11):
        sys.exit("Hace falta Python 3.11 o superior. Descárgalo de python.org.")
    try:
        import tkinter
    except ImportError:
        sys.exit("Este Python no incluye Tk. Instala el de python.org.")
    if tkinter.TkVersion < 8.6:
        sys.exit("La versión de Tk es antigua. Instala el Python de python.org.")


def run(*command) -> None:
    subprocess.run([str(part) for part in command], cwd=TARGET, check=True)


def close_running():
    """Cierra una copia de Wallboard Pulse abierta, aunque este oculta en la bandeja."""
    if sys.platform != "win32":
        return
    import ctypes
    import time
    from ctypes import wintypes
    user32 = ctypes.WinDLL("user32")
    kernel32 = ctypes.WinDLL("kernel32")
    psapi = ctypes.WinDLL("psapi")
    user32.FindWindowW.restype = wintypes.HWND
    user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                                    wintypes.LPARAM]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

    window = user32.FindWindowW("WallboardPulseTray", None)
    if window:
        print("Cerrando Wallboard Pulse...")
        user32.PostMessageW(window, 0x0111, 3, 0)  # la misma orden que "Salir"
        time.sleep(3)

    # Versiones anteriores: su Python esta dentro de la carpeta del programa.
    folder = (str(TARGET / ".venv") + os.sep).lower()
    ids = (wintypes.DWORD * 4096)()
    used = wintypes.DWORD()
    psapi.EnumProcesses(ids, ctypes.sizeof(ids), ctypes.byref(used))
    closed = 0
    for pid in ids[: used.value // ctypes.sizeof(wintypes.DWORD)]:
        if pid == os.getpid():
            continue
        handle = kernel32.OpenProcess(0x1000 | 0x0001, False, pid)
        if not handle:
            continue
        name = ctypes.create_unicode_buffer(1024)
        size = wintypes.DWORD(1024)
        if (kernel32.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size))
                and name.value.lower().startswith(folder)):
            closed += bool(kernel32.TerminateProcess(handle, 0))
        kernel32.CloseHandle(handle)
    if closed:
        print("Se cerro una version anterior que seguia abierta.")
        time.sleep(2)


def write_launcher() -> Path:
    if not WINDOWS:
        launcher = TARGET / "Abrir Wallboard Pulse.command"
        launcher.write_text(
            "#!/bin/sh\ncd %s && exec ./.venv/bin/python main.py\n" % shlex.quote(str(TARGET)),
            encoding="utf-8")
        launcher.chmod(0o755)
        return launcher
    # Se usa el pythonw.exe de la instalación de Python: algunas políticas o antivirus
    # impiden crear o ejecutar el del entorno. arrancar.pyw le indica las librerías.
    (TARGET / "arrancar.pyw").write_text(
        "import os, runpy, site, sys\n"
        "base = os.path.dirname(os.path.abspath(__file__))\n"
        "os.chdir(base)\n"
        "sys.path.insert(0, base)\n"
        'site.addsitedir(os.path.join(base, ".venv", "Lib", "site-packages"))\n'
        'runpy.run_path(os.path.join(base, "main.py"), run_name="__main__")\n',
        encoding="ascii")
    launcher = TARGET / "Abrir Wallboard Pulse.cmd"
    launcher.write_text(
        '@echo off\ncd /d "%%~dp0"\nstart "" "%s" arrancar.pyw\n' % pythonw(),
        encoding="mbcs")
    return launcher


def pythonw() -> Path:
    path = Path(sys.base_prefix) / "pythonw.exe"
    if not path.exists():
        sys.exit("No se encontró %s. Reinstala Python desde python.org." % path)
    return path


def make_shortcut(python: Path, launcher: Path) -> None:
    try:
        name = "icns" if not WINDOWS else "ico"
        run(python, "-c", "from core import icon; icon.%s('wallboard.%s')"
            % ("write_ico" if WINDOWS else "save_icns", name))
    except subprocess.CalledProcessError:
        print("  No se pudo generar el icono; se continúa sin él.")

    if not WINDOWS:
        try:
            shutil.copy2(launcher, Path.home() / "Desktop" / launcher.name)
            print("  Acceso directo creado en el Escritorio.")
        except OSError as error:
            print("  No se pudo crear el acceso en el Escritorio: %s" % error)
        return

    def quoted(value) -> str:
        return "'%s'" % str(value).replace("'", "''")

    icon = TARGET / "wallboard.ico"
    script = (
        "$d=[Environment]::GetFolderPath('Desktop');"
        "$s=(New-Object -ComObject WScript.Shell)"
        ".CreateShortcut((Join-Path $d 'Wallboard Pulse.lnk'));"
        "$s.TargetPath=%s;$s.Arguments='arrancar.pyw';$s.WorkingDirectory=%s;"
        % (quoted(pythonw()), quoted(TARGET)))
    if icon.exists():
        script += "$s.IconLocation=%s;" % quoted(icon)
    try:
        run("powershell", "-NoProfile", "-Command", script + "$s.Save()")
        print("  Acceso directo creado en el Escritorio.")
    except (OSError, subprocess.CalledProcessError):
        print("  No se pudo crear el acceso directo; abre %s" % launcher)


def build(python: Path) -> None:
    run(python, "-m", "pip", "install", "--quiet", "pyinstaller>=6.6")
    icon = TARGET / ("wallboard.ico" if WINDOWS else "wallboard.icns")
    options = ["--onefile"] if WINDOWS else ["--osx-bundle-identifier=local.wallboardpulse"]
    if icon.exists():
        options += ["--icon", icon.name]
    run(python, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed", *options,
        "--name", "WallboardPulse", "--collect-all", "customtkinter", "main.py")
    print("Creado en %s" % (TARGET / "dist"))


def main() -> None:
    check_system()
    close_running()
    print("1/3 Preparando un entorno de Python propio")
    run(sys.executable, "-m", "venv", ".venv")
    python = TARGET / ".venv" / ("Scripts/python.exe" if WINDOWS else "bin/python")
    print("2/3 Descargando las librerías desde pypi.org")
    run(python, "-m", "pip", "install", "--quiet", "customtkinter>=5.2.2,<6", "pillow>=10,<12")
    print("3/3 Lanzador, icono y acceso directo")
    launcher = write_launcher()
    make_shortcut(python, launcher)
    if "--compilar" in sys.argv:
        build(python)
    print("Listo. Ábrelo desde el Escritorio o con %s" % launcher)


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as error:
        sys.exit("Un paso falló (código %s). Revisa el mensaje anterior." % error.returncode)
