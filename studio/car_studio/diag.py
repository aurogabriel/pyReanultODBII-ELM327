"""Evidence for crashes and freezes, ported from the WaterMeter studios.

* startup.log: chronological trail of this run; the previous run is kept as startup.log.previous
  (a restart between a failure and someone reading the file used to erase the evidence).
* crash.log: every unhandled exception, appended, rotated by size (keeps the FIRST occurrence of
  a crash loop too).
* faults.log: faulthandler output. Native crashes (access violation) dump every thread's stack
  here, and the UI heartbeat (beat()) re-arms dump_traceback_later: if the UI loop stops for
  FREEZE_DUMP_S, the stacks of all threads are written while the process is still frozen
  (production-studio session_guard / nb-client guard).
* install_flet_error_hook(): an exception in an event handler never reaches run.py; Flet only
  logs it on the "flet" logger and shows its red error screen. The hook sends it to crash.log.
"""
from __future__ import annotations

import faulthandler
import logging
import threading
import time
import traceback
from datetime import datetime

from car_studio import paths

FREEZE_DUMP_S = 15.0
CRASH_LOG_MAX_BYTES = 2 * 2**20

_t0 = time.perf_counter()
_lock = threading.Lock()
_file = None
_faults = None


def _dir():
    paths.APP_DATA.mkdir(parents=True, exist_ok=True)
    return paths.APP_DATA


def startup_log_path():
    return _dir() / "startup.log"


def crash_log_path():
    return _dir() / "crash.log"


def log(msg: str) -> None:
    global _file
    with _lock:
        try:
            if _file is None:
                p = startup_log_path()
                if p.exists():
                    p.replace(p.with_name(p.name + ".previous"))
                _file = open(p, "w", encoding="utf-8", buffering=1)
                _file.write(f"# Car Studio startup log {datetime.now().isoformat(timespec='seconds')}\n")
            _file.write(f"{time.perf_counter() - _t0:9.3f}s [{threading.current_thread().name:>16}] {msg}\n")
        except Exception:  # noqa: BLE001 - logging must never raise
            pass


def log_exception(context: str, exc: BaseException) -> None:
    try:
        tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    except Exception:  # noqa: BLE001
        tb = repr(exc)
    log(f"UNHANDLED ({context}): {exc!r} - traceback in crash.log")
    try:
        with _lock:
            p = crash_log_path()
            if p.exists() and p.stat().st_size > CRASH_LOG_MAX_BYTES:
                p.replace(p.with_name(p.name + ".1"))
            with open(p, "a", encoding="utf-8") as f:
                f.write(f"\n{'=' * 70}\n{datetime.now().isoformat(timespec='seconds')}  {context}\n{tb}")
    except Exception:  # noqa: BLE001
        pass


def install_faulthandler() -> None:
    global _faults
    try:
        _faults = open(_dir() / "faults.log", "a", encoding="utf-8")
        _faults.write(f"\n=== session {datetime.now().isoformat(timespec='seconds')}\n")
        _faults.flush()
        faulthandler.enable(_faults, all_threads=True)
    except Exception as exc:  # noqa: BLE001
        log(f"faulthandler not enabled: {exc!r}")


def beat() -> None:
    """Called by the UI loop every second: postpones the freeze dump by FREEZE_DUMP_S."""
    if _faults is not None:
        try:
            faulthandler.dump_traceback_later(FREEZE_DUMP_S, repeat=False, file=_faults)
        except Exception:  # noqa: BLE001
            pass


def disarm() -> None:
    try:
        faulthandler.cancel_dump_traceback_later()
    except Exception:  # noqa: BLE001
        pass


class _FletErrors(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        exc = record.exc_info[1] if record.exc_info else None
        if exc is None:
            log(f"{record.name} {record.levelname}: {record.getMessage()}")
        else:
            log_exception(f"{record.name}: {record.getMessage()}", exc)


def install_flet_error_hook() -> None:
    logging.getLogger("flet").addHandler(_FletErrors(level=logging.ERROR))


def close() -> None:
    global _file
    with _lock:
        if _file is not None:
            try:
                _file.close()
            except Exception:  # noqa: BLE001
                pass
            _file = None
