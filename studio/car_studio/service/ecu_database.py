"""Install the ECU database into the app's own folder (upload-style), so the studio does not
depend on where the user downloaded it.

Both pieces are third-party (the DDT database zip and ddt4all's source) and are never put in
git: they go to APP_DATA (~/.car-studio), outside the repo. Copies are written to a temporary
name and renamed at the end, so an interrupted copy never looks like a valid database.
"""
from __future__ import annotations

import os
import pathlib
import shutil
import zipfile
from typing import Callable

from car_studio import paths
from car_studio.service.ddt_decoder import DEFINITION

DB_DIR = paths.APP_DATA / "ddt"
DDT4ALL_DIR = paths.APP_DATA / "ddt4all"
CHUNK = 8 * 2**20
_MARKER = pathlib.Path("ddt4all") / "core" / "ecu" / "ecu_file.py"


def check_db_zip(path: pathlib.Path) -> str | None:
    """None when the zip holds this car's definition, else why not."""
    if not path.is_file():
        return "File not found"
    try:
        with zipfile.ZipFile(path) as zf:
            if not any(pathlib.PurePosixPath(n).name == DEFINITION for n in zf.namelist()):
                return f"This zip has no {DEFINITION}: not the DDT database for this car"
    except zipfile.BadZipFile:
        return "Not a zip file"
    return None


def find_ddt4all_src(folder: pathlib.Path, max_depth: int = 3) -> pathlib.Path | None:
    """The ddt4all 'src' folder inside what the user picked (the repo root, src itself...)."""
    folder = pathlib.Path(folder)
    level = [folder]
    for _ in range(max_depth + 1):
        nxt = []
        for d in level:
            if (d / _MARKER).is_file():
                return d
            try:
                nxt += [c for c in d.iterdir() if c.is_dir() and not c.name.startswith((".", "__"))]
            except OSError:
                continue
        level = nxt
    return None


def install_db(src: pathlib.Path, progress: Callable[[float], None] = lambda f: None) -> pathlib.Path:
    """Copy the database zip into DB_DIR; returns the installed path. Raises ValueError if invalid."""
    src = pathlib.Path(src)
    why = check_db_zip(src)
    if why:
        raise ValueError(why)
    DB_DIR.mkdir(parents=True, exist_ok=True)
    dest = DB_DIR / src.name
    if src.resolve() == dest.resolve():
        return dest
    if dest.is_file() and dest.stat().st_size == src.stat().st_size:
        progress(1.0)
        return dest
    tmp = dest.with_name(dest.name + ".part")
    total, done = src.stat().st_size or 1, 0
    with src.open("rb") as fi, tmp.open("wb") as fo:
        while chunk := fi.read(CHUNK):
            fo.write(chunk)
            done += len(chunk)
            progress(done / total)
    os.replace(tmp, dest)
    return dest


def install_ddt4all(picked: pathlib.Path) -> pathlib.Path:
    """Copy ddt4all's src folder into DDT4ALL_DIR/src; returns it. Raises ValueError if not found."""
    src = find_ddt4all_src(pathlib.Path(picked))
    if src is None:
        raise ValueError("No ddt4all source in this folder (looked for ddt4all/core/ecu/ecu_file.py)")
    dest = DDT4ALL_DIR / "src"
    if src.resolve() == dest.resolve():
        return dest
    tmp = DDT4ALL_DIR / "src.part"
    if tmp.exists():
        shutil.rmtree(tmp)
    shutil.copytree(src, tmp, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git"))
    if dest.exists():
        shutil.rmtree(dest)
    os.replace(tmp, dest)
    return dest
