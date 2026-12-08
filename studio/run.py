"""Car Studio entry point:  ..\\.venv\\Scripts\\python.exe run.py   (from studio/)

Process-level robustness, ported from WaterMeter production-studio/meter-studio run.py:
  * single instance (named mutex, read with use_last_error): two copies would fight over the
    adapter's COM port, and a frozen copy holding it explains "port busy";
  * a second launch says so in a message box instead of vanishing;
  * Flet 0.85 can hang in conn.close() after the window closes, keeping the process (and the
    COM port, and the mutex) alive with no window: close_flet_view is wrapped to force an exit
    EXIT_GRACE_S later, and __main__ always ends in os._exit;
  * before exiting, shutdown hooks stop the recorder so the CSV ends on a complete row;
  * errors before any window exists go to crash.log and a message box.
"""
from __future__ import annotations

import ctypes
import os
import pathlib
import sys
import threading

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from car_studio import diag  # noqa: E402

diag.log("run.py: start")
diag.install_faulthandler()

from car_studio import pyserial_win32_fix  # noqa: E402

diag.log(f"run.py: pyserial last-error fix active={pyserial_win32_fix.install()}")

import flet as ft  # noqa: E402

from car_studio.ui.app import main as app_main, shutdown_hooks  # noqa: E402

MUTEX_NAME = "Local\\CarStudio_SingleInstance"
EXIT_GRACE_S = 3.0
_exit_lock = threading.Lock()


def _single_instance() -> bool:
    if sys.platform != "win32":
        return True
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    handle = k32.CreateMutexW(None, False, MUTEX_NAME)
    if ctypes.get_last_error() == 183:          # ERROR_ALREADY_EXISTS
        k32.CloseHandle(ctypes.c_void_p(handle))
        return False
    return True


def _message_box(title: str, text: str) -> None:
    try:
        ctypes.windll.user32.MessageBoxW(None, text, title, 0x10 | 0x40000)
    except Exception:  # noqa: BLE001
        pass


def _exit_process(code: int = 0) -> None:
    _exit_lock.acquire()                         # first caller wins; the other waits for os._exit
    diag.log(f"run.py: exiting (code {code}) from {threading.current_thread().name}")
    diag.disarm()
    for hook in list(shutdown_hooks):
        try:
            hook()
        except Exception as exc:  # noqa: BLE001
            diag.log_exception("run.py shutdown hook", exc)
    for t in threading.enumerate():
        if t is not threading.current_thread() and t.is_alive() and not t.daemon:
            diag.log(f"run.py: thread alive at exit: {t.name}")
    diag.close()
    for s in (sys.stdout, sys.stderr):
        try:
            if s:
                s.flush()
        except Exception:  # noqa: BLE001
            pass
    os._exit(code)


def _install_view_closed_exit() -> None:
    try:
        import flet_desktop
    except Exception as exc:  # noqa: BLE001
        diag.log(f"run.py: no flet_desktop, no view-closed exit hook: {exc!r}")
        return
    original = getattr(flet_desktop, "close_flet_view", None)
    if original is None:
        diag.log("run.py: flet_desktop.close_flet_view missing, no view-closed exit hook")
        return

    def close_then_exit(pid_file):
        try:
            return original(pid_file)
        finally:
            diag.log(f"run.py: window closed; forced exit in {EXIT_GRACE_S:.0f} s")
            t = threading.Timer(EXIT_GRACE_S, _exit_process)
            t.daemon = True
            t.start()

    flet_desktop.close_flet_view = close_then_exit


def _main(page: ft.Page) -> None:
    diag.log("run.py: main(page)")
    try:
        app_main(page)
    except Exception as exc:  # noqa: BLE001 - show it in the window instead of a blank page
        diag.log_exception("ui.app.main", exc)
        page.controls.clear()
        page.add(ft.Text("Car Studio failed to open.", size=18, weight=ft.FontWeight.BOLD),
                 ft.Text(f"{exc!r}", selectable=True),
                 ft.Text(f"Details: {diag.crash_log_path()}", selectable=True))
        page.update()


if __name__ == "__main__":
    code = 0
    try:
        if not _single_instance():
            diag.log("run.py: another instance is running")
            _message_box("Car Studio", "Car Studio is already open on this computer.\n\n"
                         "If no window is visible, end python.exe (Car Studio) in Task Manager.")
            sys.exit(0)
        diag.install_flet_error_hook()
        _install_view_closed_exit()
        ft.run(_main, assets_dir=str(pathlib.Path(__file__).resolve().parent / "assets"))
        diag.log("run.py: ft.run returned")
    except SystemExit:
        pass
    except Exception as exc:  # noqa: BLE001
        code = 1
        diag.log_exception("run.py __main__", exc)
        _message_box("Car Studio - fatal error", f"{exc!r}\n\nDetails: {diag.crash_log_path()}")
    finally:
        _exit_process(code)
