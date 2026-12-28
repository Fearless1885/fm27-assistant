"""Finds the newest FM27 save and runs save_export.py on a private copy of it."""
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from ctypes import wintypes
from datetime import date
from pathlib import Path

HOME = Path.home() / ".fm-assistant"
READER = HOME / "savenv" / "Scripts" / "python.exe"
SCRIPT = Path(__file__).with_name("save_export.py")


class SaveError(Exception):
    pass


def games_folder():
    buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
    ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf)  # Documents, wherever OneDrive has put it
    return Path(buf.value) / "Sports Interactive" / "Football Manager 27" / "games"


def newest(folder=None):
    """(path, (modified, size)) of the latest save, or None."""
    found = []
    try:
        for e in os.scandir(folder or games_folder()):
            if e.name.lower().endswith(".fm") and "backup" not in e.name.lower():
                st = e.stat()
                found.append((st.st_mtime, st.st_size, e.path))
    except OSError:
        return None
    if not found:
        return None
    m, size, path = max(found)
    return Path(path), (m, size)


def career(path):
    return re.sub(r"\s*\(v\d+\)$", "", Path(path).stem)


def retrain_if_due(gap_days=14):
    """Retrain once enough new football has been played. -> True if it trained"""
    from train import latest_snapshots
    model = HOME / "data" / "models" / "rating.json"
    day = lambda name: date.fromisoformat(name[:10])
    newest_days = {p.parent.name: day(p.name) for p in latest_snapshots()}
    try:
        used = json.loads(model.read_text(encoding="utf-8")).get("careers", {})
    except (OSError, ValueError):
        used = {}
    if not any(c not in used or (d - date.fromisoformat(used[c])).days >= gap_days for c, d in newest_days.items()):
        return False
    r = subprocess.run([sys.executable.replace("pythonw", "python"), str(Path(__file__).with_name("train.py"))], capture_output=True,
                       timeout=600, creationflags=subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    return r.returncode == 0


def reader_version():
    found = list((READER.parent.parent / "Lib" / "site-packages").glob("fmsave-*.dist-info"))
    return found[0].name[len("fmsave-"):-len(".dist-info")] if found else None


def _pip(*args):
    try:
        r = subprocess.run([str(READER), "-m", "pip", "install", "--disable-pip-version-check", "--quiet", *args], capture_output=True, timeout=300,
                           creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise SaveError("Updating the save reader took too long, so I stopped.")
    if r.returncode:
        lines = r.stderr.decode("utf-8", "replace").strip().splitlines()
        raise SaveError(f"Couldn't update the save reader. {lines[-1][:200] if lines else 'Check your internet connection.'}")


UNREADABLE = 999


def _trial(save):
    """How many parts of the save the installed reader can't read."""
    with tempfile.TemporaryDirectory(prefix="fm27-check-", ignore_cleanup_errors=True) as tmp:
        try:
            return len(read(save, tmp)["problems"])
        except SaveError:
            return UNREADABLE


def update_reader(save):
    """Get the newest save reader, but keep it only if it reads the user's save at least as well. -> what happened"""
    old = reader_version()
    if not old:
        raise SaveError("The save reader isn't installed. See README.md.")
    before = _trial(save) if save else 0
    _pip("--upgrade", "fmsave")
    new = reader_version()
    if new == old:
        return f"You already have the newest save reader ({old})."
    if save:
        after = _trial(save)
        if after == UNREADABLE or after > before:
            _pip(f"fmsave=={old}")
            raise SaveError(f"Save reader {new} doesn't read your save properly, so I went back to {old}."
                            + (" Neither can read it yet, so try again in a day or two." if before == UNREADABLE else ""))
    return f"Updated the save reader from {old} to {new}."


def read(path, snapshots=None, limits=None):
    if not READER.exists():
        raise SaveError("Save import isn't set up on this PC. See README.md.")
    name = re.sub(r"[^\w\- ]", "_", career(path))
    with tempfile.TemporaryDirectory(prefix="fm27-", ignore_cleanup_errors=True) as tmp:
        copy = Path(tmp) / "save.fm"
        try:
            shutil.copyfile(path, copy)  # FM27 can carry on using the original
            r = subprocess.run([str(READER), str(SCRIPT), str(copy), str(snapshots or HOME / "data" / "snapshots" / name),
                                json.dumps(limits or {})],
                               capture_output=True, timeout=180, creationflags=subprocess.CREATE_NO_WINDOW,
                               env=os.environ | {"PYTHONIOENCODING": "utf-8"})
        except subprocess.TimeoutExpired:
            raise SaveError("Reading the save took too long, so I stopped.")
        except OSError as e:
            raise SaveError(f"Couldn't open the save: {e.strerror or e}")
    if r.returncode:
        lines = r.stderr.decode("utf-8", "replace").strip().splitlines()
        raise SaveError(f"Couldn't read the save. If FM27 has just updated, open Settings and check for a save reader update. "
                        f"{lines[-1][:200] if lines else ''}")
    data = json.loads(r.stdout)
    if len(data["players"]) < 11 or any(not 1 <= v <= 20 for p in data["players"] for v in p["attrs"].values()):
        raise SaveError("The save opened but its data looks wrong, probably because of an FM27 update. Nothing was imported. Open Settings and check for a "
                        "save reader update.")
    return data
