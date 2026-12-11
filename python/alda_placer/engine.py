"""Engine Python discovery, the plugin's user folder and the saved setup status."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from typing import Optional, Tuple

# Engine packages: numpy 2.5 and gdsfactory 9.51 need >= 3.12; macOS wheels for 3.14 are incomplete.
MIN_VERSION = (3, 12)
MAX_VERSION = (3, 13)
# Windows installs (python.org, Store) give python.exe and the py launcher, not python3.13.
_CANDIDATES = ("python3.13", "python3.12", "python3", "python")
# Child processes of KLayout (a GUI program on Windows) would each open a console window.
NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
# Searched after PATH: KLayout started from the macOS Dock / Finder gets only /usr/bin:/bin:… (whose
# python3 is 3.9), so Homebrew, python.org, pyenv and pip --user interpreters would stay unseen.
_EXTRA_DIRS = ("/opt/homebrew/bin", "/usr/local/bin", "~/.pyenv/shims", "~/.local/bin",
               "/Library/Frameworks/Python.framework/Versions/3.13/bin",
               "/Library/Frameworks/Python.framework/Versions/3.12/bin",
               "%LOCALAPPDATA%/Programs/Python/Python313", "%LOCALAPPDATA%/Programs/Python/Python312",
               "%ProgramFiles%/Python313", "%ProgramFiles%/Python312")

HOME = os.path.join(os.path.expanduser("~"), ".klayout", "alda_placer")
VENV = os.path.join(HOME, "venv")
RUST = os.path.join(HOME, "rust")
RUNS = os.path.join(HOME, "runs")
ENGINES = os.path.join(HOME, "engine")      # one folder per downloaded tag
PDKS = os.path.join(HOME, "pdk")            # the user's PDK folders <pdk>/{convert,characterize,pdk}.json
_STATUS = os.path.join(HOME, "engine.json")
_SETTINGS = os.path.join(HOME, "settings.json")
LOCK = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "engine.lock"))


def find_python() -> Optional[Tuple[str, Tuple[int, int]]]:
    """(path, (major, minor)) of the newest suitable python on PATH, then in the usual install
    folders (_EXTRA_DIRS); None if there is none."""
    dirs = os.environ.get("PATH", "").split(os.pathsep) + [os.path.expandvars(os.path.expanduser(d))
                                                          for d in _EXTRA_DIRS]
    search = os.pathsep.join(d for d in dirs if d and "%" not in d)
    if os.name == "nt":
        for minor in range(MAX_VERSION[1], MIN_VERSION[1] - 1, -1):     # the py launcher knows them all
            path = _py_launcher("-3.%d" % minor)
            if path:
                return path, (3, minor)
    for name in _CANDIDATES:
        path = shutil.which(name, path=search)
        ver = python_version(path) if path else None
        if ver and MIN_VERSION <= ver <= MAX_VERSION:
            return path, ver
    return None


def _py_launcher(version: str) -> Optional[str]:
    """sys.executable of `py -3.x` (Windows), None without the launcher or that version."""
    if not shutil.which("py"):
        return None
    try:
        out = subprocess.run(["py", version, "-c", "import sys; print(sys.executable)"],
                             capture_output=True, text=True, timeout=20, **NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    path = out.stdout.strip()
    return path if out.returncode == 0 and os.path.isfile(path) else None


def python_version(path: str) -> Optional[Tuple[int, int]]:
    """(major, minor) of the Python at path, None if it does not run."""
    try:
        out = subprocess.run([path, "-c", "import sys; print(*sys.version_info[:2])"],
                             capture_output=True, text=True, timeout=10, **NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return tuple(int(v) for v in out.stdout.split()[:2])


def venv_python() -> str:
    if os.name == "nt":
        return os.path.join(VENV, "Scripts", "python.exe")
    return os.path.join(VENV, "bin", "python")


def load_status() -> dict:
    """Saved setup status ({} before the first setup)."""
    try:
        with open(_STATUS, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save_status(status: dict) -> None:
    _save_json(_STATUS, status)


def load_settings() -> dict:
    """The dialog's last inputs ({} before the first save)."""
    try:
        with open(_SETTINGS, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def save_settings(settings: dict) -> None:
    _save_json(_SETTINGS, settings)


def _save_json(path: str, data: dict) -> None:
    os.makedirs(HOME, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def engine_env(pdk_root: str, klayout_bin: str, pdk: str = "") -> dict:
    """Environment of engine processes: $PDK_ROOT (the installed PDKs), $PDK (the PDK's folder
    there) and $KLAYOUT (DRC decks) when given, else as inherited. $PDK is always set when known:
    the IIC-OSIC-TOOLS container exports PDK=sky130A, and the engine only fills in an unset $PDK,
    so every $PDK_ROOT/$PDK path of another PDK's dictionary would point into sky130A."""
    env = dict(os.environ)
    if pdk_root:
        env["PDK_ROOT"] = pdk_root
    if pdk:
        env["PDK"] = pdk
    if klayout_bin and not env.get("KLAYOUT"):
        env["KLAYOUT"] = klayout_bin
    return env


def main_script(engine_dir: str) -> str:
    return os.path.join(engine_dir, "WorkDir", "scripts", "main.py")


def load_lock() -> dict:
    """The pinned engine: repo, tag, sha256 of its tarball, paths to extract."""
    with open(LOCK, encoding="utf-8") as f:
        return json.load(f)


def engine_current(status: dict) -> bool:
    """Engine packages installed, and a downloaded engine is the tag engine.lock pins."""
    tag = status.get("engine_tag")
    return bool(status.get("engine_installed")) and (tag is None
                                                     or tag == load_lock()["tag"])
