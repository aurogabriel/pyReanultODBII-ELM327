"""Make pyserial 3.5's Win32 backend read the error of the call it just made.

Copied from WaterMeter packages/optical-port/optical_port/pyserial_win32_fix.py (2026-12-08). The
studio does not lower the GIL switch interval, so the race is rarer here; the fix is cheap and the
failure (heap corruption on a false "ReadFile failed") is the worst kind, so it is installed anyway.

serial/win32.py binds kernel32 with a plain ``WinDLL("kernel32")`` and serialwin32.py checks
``ReadFile(...)`` / ``WriteFile(...)`` with a *separate* ``win32.GetLastError()`` call. Between
the two, ctypes re-takes the GIL, and on CPython 3.14 a GIL wait that times out (parking lot,
SleepConditionVariableSRW) leaves ERROR_TIMEOUT (1460) or 0 in the thread's last error.

Measured 2026-12-02 (12 busy threads, SetLastError(997) then GetLastError()): with the default
5 ms switch interval 0 of 671 calls changed; at 0.5 ms (fw_update_service while stations run)
6.3 % read back 0 and 0.086 % read back 1460.

A 1460 read back after a ReadFile that really returned ERROR_IO_PENDING makes pyserial raise
"ReadFile failed" with the read still queued in the driver; ``buf`` is then freed and the
driver later writes the meter's reply into freed memory. That heap corruption crashed or froze
production-studio 3.5.0/3.5.1 (access violation in PyObject_Malloc, then the faulting thread
parked in Windows Error Reporting holding the GIL: "Working..." forever).

The fix: every kernel32 function pyserial uses is rebound through
``WinDLL("kernel32", use_last_error=True)``, so ctypes captures the error right after the call,
before the GIL is re-taken, and ``win32.GetLastError`` returns that copy. ``ctypes.WinError()``
in serialwin32's messages is redirected the same way. Idempotent; a no-op off Windows.
"""
from __future__ import annotations

import ctypes
import sys
import types

_MARK = "_car_studio_last_error_fix"


def install() -> bool:
    """Patch serial.win32 / serial.serialwin32 in this process. True when the fix is active."""
    if sys.platform != "win32":
        return False
    import serial.win32 as w32
    if getattr(w32, _MARK, False):
        return True
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    plain = w32._stdcall_libraries["kernel32"]
    for name, obj in list(vars(w32).items()):
        if name == "GetLastError" or not isinstance(obj, ctypes._CFuncPtr):
            continue
        try:
            if getattr(plain, name) is not obj:      # only kernel32 bindings (all of them, today)
                continue
            new = getattr(k32, name)
        except AttributeError:
            continue
        new.argtypes, new.restype = obj.argtypes, obj.restype
        setattr(w32, name, new)
    w32.GetLastError = ctypes.get_last_error

    import serial.serialwin32 as sw
    shim = types.ModuleType("ctypes_last_error_shim")
    shim.__dict__.update(vars(ctypes))

    def _win_error(code=None, descr=None):
        return ctypes.WinError(ctypes.get_last_error() if code is None else code, descr)

    shim.WinError = _win_error
    sw.ctypes = shim
    setattr(w32, _MARK, True)
    return True
