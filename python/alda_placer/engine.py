"""Engine Python discovery, the plugin's user folder and the saved setup status."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from typing import Optional, Tuple

# gdsfactory (engine requirement since v2.0.0) supports Python 3.11–3.13 only.
MIN_VERSION = (3, 11)
MAX_VERSION = (3, 13)
_CANDIDATES = ("python3.13", "python3.12", "python3.11", "python3")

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
    """(path, (major, minor)) of the newest suitable python on PATH, None if there is none."""
    for name in _CANDIDATES:
        path = shutil.which(name)
        if not path:
            continue
        out = subprocess.run([path, "-c", "import sys; print(*sys.version_info[:2])"],
                             capture_output=True, text=True, timeout=10)
        if out.returncode == 0:
            ver = tuple(int(v) for v in out.stdout.split())
            if MIN_VERSION <= ver <= MAX_VERSION:
                return path, ver
    return None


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


def engine_env(pdk_root: str, klayout_bin: str) -> dict:
    """Environment of engine processes: $PDK_ROOT (the installed PDKs) and $KLAYOUT (DRC decks)
    when given, else as inherited."""
    env = dict(os.environ)
    if pdk_root:
        env["PDK_ROOT"] = pdk_root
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
