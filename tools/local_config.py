"""Per-PC settings: paths to the DDT database and ddt4all, and the adapter's COM port.

They live in <repo>/local_config.json, which is git-ignored because every PC has its
own paths and port. setup_pc.py writes it. Every tool uses these values as defaults
when the matching command-line option is not given.
"""
from __future__ import annotations

import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
CONFIG = ROOT / "local_config.json"
KEYS = ("db", "ddt4all", "port")


def load() -> dict:
    if not CONFIG.exists():
        return {}
    try:
        data = json.loads(CONFIG.read_text(encoding="utf-8"))
    except ValueError:
        return {}
    return {k: v for k, v in data.items() if k in KEYS and v}


def get(key: str):
    return load().get(key)


def save(values: dict) -> dict:
    data = load()
    data.update({k: v for k, v in values.items() if k in KEYS and v})
    CONFIG.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return data


HINT = "run 'python tools/setup_pc.py' once on this PC, or pass the option explicitly"
