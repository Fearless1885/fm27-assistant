"""Updates the assistant from its GitHub releases. Nothing about you or your save is sent."""
import io
import json
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import certifi

VERSION = "1.19.0"
REPO = "Fearless1885/fm27-assistant"  # on GitHub. Must be public
APP = Path(__file__).resolve().parent
OLD = Path.home() / ".fm-assistant" / "previous"
FILES = re.compile(r"(?!test_)[\w-]+\.(py|bat|md|txt)")  # the only files an update may touch, all in the app's own folder
LIMIT = 10_000_000


class UpdateError(Exception):
    pass


def _get(url, limit=LIMIT):
    trusted = ssl.create_default_context(cafile=certifi.where())  # Windows can still hold expired certificates, which Python trips over
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "fm27-assistant"}), timeout=30, context=trusted) as r:
            data = r.read(limit + 1)
    except urllib.error.HTTPError as e:
        raise UpdateError("No release has been published yet." if e.code == 404 else f"GitHub returned an error ({e.code}). Try again later.")
    except OSError as e:
        if isinstance(getattr(e, "reason", e), ssl.SSLError):
            raise UpdateError("Couldn't make a secure connection to GitHub, so I didn't download anything.")
        raise UpdateError("Couldn't reach GitHub. Check your internet connection.")
    if len(data) > limit:
        raise UpdateError("The update is larger than expected, so I didn't install it.")
    return data


def number(tag):
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", tag)
    return tuple(map(int, m.groups())) if m else (0, 0, 0)


def latest():
    """The newer release's version, or None if this is the newest."""
    if not REPO:
        raise UpdateError("Updates aren't set up yet: the assistant needs a GitHub repository first.")
    tag = json.loads(_get(f"https://api.github.com/repos/{REPO}/releases/latest"))["tag_name"]
    return tag if number(tag) > number(VERSION) else None


def unpack(data, folder):
    """Copy only the app's own files out of a GitHub zip."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for i in z.infolist():
                parts = i.filename.split("/")  # GitHub puts everything in one top folder
                if len(parts) == 2 and FILES.fullmatch(parts[1]) and i.file_size < LIMIT:
                    (folder / parts[1]).write_bytes(z.read(i))
    except (zipfile.BadZipFile, RuntimeError):
        raise UpdateError("The download was damaged. Try again.")


def check(folder):
    """Refuse an update that is incomplete or can't start."""
    if not all((folder / f).exists() for f in ("overlay.py", "update.py", "start.bat", "requirements.txt")):
        raise UpdateError("The update is missing files, so I didn't install it.")
    for f in folder.glob("*.py"):
        try:
            compile(f.read_bytes(), f.name, "exec")
        except (SyntaxError, ValueError):
            raise UpdateError("The update has a fault, so I didn't install it.")
    if (folder / "requirements.txt").read_bytes() == (APP / "requirements.txt").read_bytes():  # otherwise start.bat installs the new ones first
        r = subprocess.run([sys.executable.replace("pythonw", "python"), "-c", "import overlay"], cwd=folder, capture_output=True, timeout=90,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        if r.returncode:
            raise UpdateError("The update doesn't start on this PC, so I didn't install it.")


def install(tag):
    """Download, check and swap in a release, keeping the old files. -> the version installed"""
    if number(tag) <= number(VERSION):
        raise UpdateError("That isn't a newer version.")
    if (APP / ".git").exists():
        raise UpdateError("This copy is a Git working folder, so update it with Git instead.")
    data = _get(f"https://api.github.com/repos/{REPO}/zipball/{tag}")
    with tempfile.TemporaryDirectory(prefix="fm27-update-", ignore_cleanup_errors=True) as tmp:
        new = Path(tmp)
        unpack(data, new)
        check(new)
        swap(new)
    return tag


def swap(new):
    names = [f.name for f in new.iterdir() if f.is_file()]
    OLD.mkdir(parents=True, exist_ok=True)
    had = [n for n in names if (APP / n).exists()]
    for n in had:
        shutil.copy2(APP / n, OLD / n)
    try:
        for n in names:
            shutil.copy2(new / n, APP / n)
    except OSError as e:
        for n in names:
            if n in had:
                shutil.copy2(OLD / n, APP / n)
            else:
                (APP / n).unlink(missing_ok=True)
        raise UpdateError(f"Couldn't replace the files ({e.strerror}), so I put the old version back.")


def restart():
    subprocess.Popen(["cmd", "/c", str(APP / "start.bat")], cwd=APP, creationflags=subprocess.CREATE_NO_WINDOW)
