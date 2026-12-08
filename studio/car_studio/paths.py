"""Where things live. The studio reuses the verified car tools in <repo>/tools as a library."""
from __future__ import annotations

import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools"
LOGS = ROOT / "logs"
CAR_DATA = ROOT / "car_data"
# startup.log, crash.log, faults.log: outside the repo so a crash loop never dirties git
APP_DATA = pathlib.Path.home() / ".car-studio"


def use_tools() -> None:
    """Make tools/ importable (elm_probe, live_logger, ddt_fit...). Idempotent.

    The studio talks to the car through the same code the command-line tools use, so a fix
    or a safety rule lands in one place (classify() above all)."""
    p = str(TOOLS)
    if p not in sys.path:
        sys.path.insert(0, p)
