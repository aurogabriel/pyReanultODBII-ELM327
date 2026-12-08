"""matplotlib without a window, serialized.

Copied from WaterMeter apps/production-studio/production_studio/mpl_setup.py, where it was
measured: Agg makes matplotlib safe OFF the main thread but not reentrant. pyplot keeps the
current figure in a global, text metrics sit in a shared lru_cache, and the mathtext parser
is a class-level singleton, so two threads drawing at once crash with "ParseException ... at
char 0". The lock must span figure creation through close(), so every function that creates
a figure carries @serialized (tests/test_car_studio.py checks this statically).
"""
from __future__ import annotations

import functools
import logging
import threading
from typing import Callable, TypeVar

import matplotlib

matplotlib.use("Agg")

_draw_lock = threading.RLock()     # RLock: a render may call another decorated one
_configured = False
_F = TypeVar("_F", bound=Callable)


def serialized(fn: _F) -> _F:
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with _draw_lock:
            return fn(*args, **kwargs)
    return wrapper  # type: ignore[return-value]


def pyplot():
    global _configured
    from matplotlib import pyplot as plt
    if not _configured:
        logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
        _configured = True
    return plt
