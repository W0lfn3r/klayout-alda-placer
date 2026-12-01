"""Finds a Python >= 3.10 for the engine process (KLayout's own Python may be older)."""
from __future__ import annotations

import shutil
import subprocess
from typing import Optional, Tuple

MIN_VERSION = (3, 10)
_CANDIDATES = ("python3.13", "python3.12", "python3.11", "python3.10", "python3")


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
            if ver >= MIN_VERSION:
                return path, ver
    return None
