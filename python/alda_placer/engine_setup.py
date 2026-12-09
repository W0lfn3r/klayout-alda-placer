"""Setup steps of the engine: venv, engine requirements, optional native kernel (Rust).

Each step is a list of commands for runner.Process (the wizard runs them one after another);
checks that decide what a step does are plain functions. No pya here.
"""
from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
from typing import List, Optional, Tuple

from alda_placer import engine

Command = Tuple[List[str], Optional[dict], Optional[str]]     # argv, env, cwd

RUSTUP_URL = "https://sh.rustup.rs"


# --- Python -------------------------------------------------------------------------------

def venv_commands(python: str) -> List[Command]:
    """New venv (replacing an old one), pip upgraded. Ubuntu without python3-venv: ensurepip."""
    return [([python, "-m", "venv", "--clear", "--without-pip", engine.VENV], None, None),
            ([engine.venv_python(), "-m", "ensurepip", "--upgrade"], None, None),
            ([engine.venv_python(), "-m", "pip", "install", "--upgrade", "pip"], None, None)]


# --- Engine -------------------------------------------------------------------------------

def engine_error(engine_dir: str) -> Optional[str]:
    """Why a folder is no engine, None if it is one."""
    for rel in (os.path.join("WorkDir", "scripts", "main.py"), "requirements.txt"):
        if not os.path.isfile(os.path.join(engine_dir, rel)):
            return "%s has no %s" % (engine_dir, rel)
    return None


def fetch_commands() -> List[Command]:
    """Download + extract of the pinned tag into engine.ENGINES/<tag> (venv Python, stdlib only)."""
    script = os.path.join(os.path.dirname(__file__), "engine_fetch.py")
    return [([engine.venv_python(), script, engine.LOCK, engine.ENGINES], None, None)]


def requirements_commands(engine_dir: str) -> List[Command]:
    req = os.path.join(engine_dir, "requirements.txt")
    return [([engine.venv_python(), "-m", "pip", "install", "-r", req], None, None)]


# --- Native kernel ------------------------------------------------------------------------

_WHEEL_OS = {"darwin": "macosx", "win32": "win", "linux": "manylinux"}
_WHEEL_ARCH = {"x86_64": ("x86_64", "amd64"), "amd64": ("x86_64", "amd64"),
               "aarch64": ("aarch64", "arm64"), "arm64": ("aarch64", "arm64")}


def prebuilt_wheel(lock: dict, status: dict) -> Optional[str]:
    """The lock's alda_native wheel for this computer, None if there is none or the engine is not
    the downloaded pinned tag (a local checkout may differ from the release's native code)."""
    if status.get("engine_tag") != lock.get("tag"):
        return None
    system = _WHEEL_OS.get(sys.platform)
    arch = _WHEEL_ARCH.get(platform.machine().lower(), ())
    for name in sorted(lock.get("native", {})):
        tag = name[:-len(".whl")].split("-")[-1]        # platform tag, e.g. win_amd64
        if system and tag.startswith(system) and any(a in tag for a in arch):
            return name
    return None


def wheel_label(name: str) -> str:
    """Platform of a wheel in words, e.g. 'macOS (Intel and Apple silicon)'."""
    tag = name[:-len(".whl")].split("-")[-1]
    if tag.startswith("macosx"):
        return "macOS (Intel and Apple silicon)" if "universal2" in tag else "macOS"
    if tag.startswith("win"):
        return "Windows x64" if "amd64" in tag else "Windows"
    arch = "ARM (aarch64)" if "aarch64" in tag else "x86_64" if "x86_64" in tag else ""
    return ("Linux " + arch).strip()


def prebuilt_commands(name: str) -> List[Command]:
    """Download (sha256 checked) and install of the prebuilt wheel; no compiler needed."""
    script = os.path.join(os.path.dirname(__file__), "engine_fetch.py")
    folder = os.path.join(engine.ENGINES, "wheels")
    return [([engine.venv_python(), script, "--wheel", engine.LOCK, name, folder], None, None),
            ([engine.venv_python(), "-m", "pip", "install", "--force-reinstall", "--no-deps",
              os.path.join(folder, name)], None, None),
            ([engine.venv_python(), "-c", "import alda_native"], None, None)]

def linker_error() -> Optional[str]:
    """What is missing to link Rust code, None if a linker is there."""
    if sys.platform == "darwin":
        ok = subprocess.run(["xcode-select", "-p"], capture_output=True).returncode == 0
        return None if ok else "Xcode Command Line Tools missing: run  xcode-select --install"
    if os.name == "nt":
        return None if _msvc_installed() else (
            "MSVC Build Tools missing: install 'Desktop development with C++' (Visual Studio "
            "Build Tools)")
    return None if shutil.which("cc") else (
        "no C compiler/linker 'cc': install build-essential (Debian/Ubuntu) or gcc (RHEL)")


def _msvc_installed() -> bool:
    """Visual Studio / Build Tools with the C++ x64 tools (what Rust's MSVC target links with);
    link.exe is on PATH only in a developer prompt, so ask vswhere."""
    vswhere = os.path.join(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                           "Microsoft Visual Studio", "Installer", "vswhere.exe")
    if not os.path.isfile(vswhere):
        return bool(shutil.which("link"))
    out = subprocess.run([vswhere, "-latest", "-products", "*", "-requires",
                          "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property",
                          "installationPath"], capture_output=True, text=True, **engine.NO_WINDOW)
    return out.returncode == 0 and bool(out.stdout.strip())


def temporary_rust_possible() -> bool:
    """The temporary rustup install runs sh.rustup.rs through sh: not on Windows."""
    return os.name != "nt"


def rust_env(temporary: bool) -> dict:
    """Environment of the Rust build: the plugin's own rustup folder first when temporary."""
    env = dict(os.environ)
    if temporary:
        env["RUSTUP_HOME"] = os.path.join(engine.RUST, "rustup")
        env["CARGO_HOME"] = os.path.join(engine.RUST, "cargo")
        env["PATH"] = os.path.join(env["CARGO_HOME"], "bin") + os.pathsep + env["PATH"]
    return env


def pinned_toolchain(engine_dir: str) -> str:
    """channel of native/rust-toolchain.toml (no tomllib in Python 3.9)."""
    with open(os.path.join(engine_dir, "native", "rust-toolchain.toml"), encoding="utf-8") as f:
        return re.search(r'^channel\s*=\s*"([^"]+)"', f.read(), re.M).group(1)


def _version(text: str) -> Tuple[int, ...]:
    return tuple(int(v) for v in re.search(r"(\d+)\.(\d+)\.(\d+)", text).groups())


def path_rust_works(engine_dir: str) -> bool:
    """Rust on PATH can build native/ as it is, without installing anything.

    rustup's cargo is a proxy that downloads a missing pinned toolchain by itself, so rustup is
    asked what is installed instead of running cargo.
    """
    if not shutil.which("cargo"):
        return False
    channel = pinned_toolchain(engine_dir)
    if shutil.which("rustup"):
        out = subprocess.run(["rustup", "toolchain", "list"], capture_output=True, text=True,
                             timeout=60, **engine.NO_WINDOW)
        names = [line.split()[0] for line in out.stdout.splitlines() if line.strip()]
        return out.returncode == 0 and any(n == channel or n.startswith(channel + "-")
                                           for n in names)
    # cargo without rustup (distribution package) ignores rust-toolchain.toml: not older than it.
    out = subprocess.run(["cargo", "--version"], capture_output=True, text=True, timeout=60,
                         **engine.NO_WINDOW)
    if out.returncode != 0:
        return False
    if not re.fullmatch(r"\d+\.\d+\.\d+", channel):
        return True
    return _version(out.stdout) >= _version(channel)


def rustup_commands(engine_dir: str) -> List[Command]:
    """rustup into engine.RUST (user's PATH and shell files untouched) + the pinned toolchain."""
    env = rust_env(True)
    install = "curl --proto '=https' --tlsv1.2 -sSf %s | sh -s -- -y --no-modify-path " \
              "--profile minimal --default-toolchain none" % RUSTUP_URL
    return [(["sh", "-c", install], env, None),
            (["rustup", "toolchain", "install"], env, os.path.join(engine_dir, "native"))]


def native_commands(engine_dir: str, temporary: bool) -> List[Command]:
    env = rust_env(temporary)
    return [([engine.venv_python(), "-m", "pip", "install", os.path.join(engine_dir, "native")],
             env, None),
            ([engine.venv_python(), "-c", "import alda_native"], None, None)]


def remove_rust() -> None:
    shutil.rmtree(engine.RUST, ignore_errors=True)
