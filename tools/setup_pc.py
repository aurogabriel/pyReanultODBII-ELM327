"""One-time setup of the car tools on a new PC.

    python tools/setup_pc.py --db "<path>/ecu 6897 ECU.zip" --ddt4all "<path>/ddt4all-master" [--port COM6]

What it does, in order:
  1. checks Python >= 3.10;
  2. creates <repo>/.venv (unless already running inside it or --no-venv) and re-runs itself there;
  3. installs tools/requirements.txt;
  4. checks the DDT database zip: it must contain the V42_2A_56 definition (this car's ECU);
  5. finds ddt4all's 'src' folder anywhere under the path given (the folder that holds
     ddt4all/core/ecu/ecu_file.py);
  6. end-to-end check: decodes the committed V42 sweep with that definition; engine coolant
     (222001) must come out as 64.7 °C;
  7. COM port: the one given, or with --find-port the Bluetooth port that answers ATZ with
     "ELM327" (the adapter must be powered: ignition on), or none;
  8. writes <repo>/local_config.json (git-ignored), which every tool reads as defaults;
  9. runs the unit tests.

Running it again only changes what is passed; the rest of local_config.json is kept.
Nothing in the repo's code is modified.
"""
from __future__ import annotations

import argparse
import os
import pathlib
import subprocess
import sys
import zipfile

TOOLS = pathlib.Path(__file__).resolve().parent
ROOT = TOOLS.parent
VENV = ROOT / ".venv"
V42 = "V42_2A_56_V05_20121127T094220.json"
CHECK_SNAPSHOT = ROOT / "car_data" / "2026-12" / "snapshots" / "20261208_121813_idle63C_v42.json"
ENV_MARK = "LOGAN_SETUP_IN_VENV"


def step(msg: str) -> None:
    print(f"\n== {msg}", flush=True)


def fail(msg: str) -> int:
    print(f"FAILED: {msg}")
    return 1


def venv_python() -> pathlib.Path:
    return VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def ensure_venv(argv: list[str]) -> int | None:
    """Create .venv and re-run inside it. Returns an exit code, or None to continue here."""
    if os.environ.get(ENV_MARK) or pathlib.Path(sys.prefix).resolve() == VENV.resolve():
        return None
    step(f"virtual environment {VENV}")
    if not venv_python().exists():
        subprocess.check_call([sys.executable, "-m", "venv", str(VENV)])
    env = dict(os.environ, **{ENV_MARK: "1"})
    return subprocess.call([str(venv_python()), str(pathlib.Path(__file__).resolve()), *argv], env=env)


def find_ddt4all_src(path: pathlib.Path) -> pathlib.Path | None:
    if (path / "ddt4all" / "core" / "ecu" / "ecu_file.py").exists():
        return path
    for f in path.rglob("ecu_file.py"):
        if f.parent.name == "ecu" and f.parent.parent.name == "core" and f.parent.parent.parent.name == "ddt4all":
            return f.parent.parent.parent.parent
    return None


def check_db(db: pathlib.Path) -> str | None:
    if not db.is_file():
        return f"{db} is not a file"
    try:
        with zipfile.ZipFile(db) as zf:
            if not any(n.endswith(V42) for n in zf.namelist()):
                return f"{db.name} has no {V42}: not the DDT database this car needs"
    except zipfile.BadZipFile:
        return f"{db} is not a zip"
    return None


def check_decode(db: pathlib.Path, src: pathlib.Path) -> str | None:
    """Decode 222001 from the committed sweep with the V42 definition: must be 64.7 °C."""
    sys.path.insert(0, str(TOOLS))
    import json

    import ddt_fit
    EcuFile = ddt_fit.import_ddt4all(str(src))
    with zipfile.ZipFile(db) as zf:
        name = next(n for n in zf.namelist() if n.endswith(V42))
        ecu = ddt_fit.load_def(EcuFile, zf, name)
    snap = json.loads(CHECK_SNAPSHOT.read_text(encoding="utf-8"))
    rows = [r for r in ddt_fit.decode_all(ecu, snap) if r["req"] == "222001"]
    if not rows or abs(float(rows[0]["value"]) - 64.7) > 0.05:
        return f"222001 decoded as {rows[0]['value'] if rows else None}, expected 64.7"
    return None


def find_elm_port() -> str | None:
    """Try Bluetooth serial ports first (then the rest): the one answering ATZ with ELM327."""
    import serial
    from serial.tools import list_ports
    ports = sorted(list_ports.comports(), key=lambda p: "BTHENUM" not in (p.hwid or "").upper())
    for p in ports:
        print(f"   trying {p.device} ({p.description}) ...", flush=True)
        try:
            with serial.Serial(p.device, 38400, timeout=2, write_timeout=2) as s:
                s.reset_input_buffer()
                s.write(b"ATZ\r")
                reply = s.read(64).decode("ascii", "replace")
        except (serial.SerialException, OSError) as e:
            print(f"   {p.device}: {str(e)[:60]}")
            continue
        if "ELM327" in reply:
            print(f"   {p.device}: {reply.strip()!r}")
            return p.device
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--db", help="DDT database zip (e.g. 'ecu 6897 ECU.zip')")
    ap.add_argument("--ddt4all", help="ddt4all folder; its 'src' is found automatically")
    ap.add_argument("--port", help="adapter COM port, e.g. COM6")
    ap.add_argument("--find-port", action="store_true", help="probe COM ports for the ELM327 (adapter powered)")
    ap.add_argument("--no-venv", action="store_true", help="use the current Python instead of <repo>/.venv")
    ap.add_argument("--skip-install", action="store_true")
    ap.add_argument("--skip-tests", action="store_true")
    a = ap.parse_args()

    step("Python")
    print(f"   {sys.executable} {sys.version.split()[0]}")
    if sys.version_info < (3, 10):
        return fail("Python 3.10 or newer is needed")

    if not a.no_venv:
        rc = ensure_venv(sys.argv[1:])
        if rc is not None:
            return rc

    if not a.skip_install:
        step("installing tools/requirements.txt")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-q", "-r", str(TOOLS / "requirements.txt")])

    sys.path.insert(0, str(TOOLS))
    import local_config
    cfg = local_config.load()
    new: dict = {}

    db = pathlib.Path(a.db).expanduser().resolve() if a.db else (pathlib.Path(cfg["db"]) if cfg.get("db") else None)
    src_in = pathlib.Path(a.ddt4all).expanduser().resolve() if a.ddt4all else (
        pathlib.Path(cfg["ddt4all"]) if cfg.get("ddt4all") else None)

    step("DDT database")
    if db is None:
        print("   not given: ddt_fit.py will not work until --db is set (sweeps and logging do not need it)")
    elif (err := check_db(db)):
        return fail(err)
    else:
        print(f"   ok: {db}")
        new["db"] = str(db)

    step("ddt4all source")
    src = None
    if src_in is None:
        print("   not given: ddt_fit.py will not work until --ddt4all is set")
    else:
        src = find_ddt4all_src(src_in)
        if src is None:
            return fail(f"no ddt4all/core/ecu/ecu_file.py under {src_in}")
        print(f"   ok: {src}")
        new["ddt4all"] = str(src)

    if db is not None and src is not None:
        step("end-to-end decode check (V42, committed sweep)")
        if (err := check_decode(db, src)):
            return fail(err)
        print("   ok: 222001 engine coolant = 64.7 °C, as on the car")

    step("adapter COM port")
    if a.port:
        new["port"] = a.port.upper()
        print(f"   set: {new['port']}")
    elif a.find_port:
        port = find_elm_port()
        if port:
            new["port"] = port
        else:
            print("   no ELM327 answered. Is the adapter powered (ignition on) and paired? "
                  "Pair with: python tools/bt_pair.py scan / pair OBDII 1234")
    else:
        print(f"   unchanged: {cfg.get('port', 'not set')} (use --port COMx or --find-port)")

    saved = local_config.save(new)
    step(f"saved {local_config.CONFIG}")
    for k in local_config.KEYS:
        print(f"   {k:8} {saved.get(k, '-')}")

    if not a.skip_tests:
        step("unit tests")
        rc = subprocess.call([sys.executable, "-m", "pytest", "-q", str(ROOT / "tests")])
        if rc:
            return fail("unit tests failed")

    step("done. Use this Python from now on:")
    print(f"   {sys.executable}")
    print("   e.g.  cd tools  then  <python> elm_probe.py send ATZ 0100   (port comes from local_config.json)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
