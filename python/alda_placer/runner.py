"""Child processes without blocking the GUI, and the engine run that reads its JSON-line events.

No pya here: the caller polls (a QTimer in the dialog). Event kinds: the engine contract
(docs/protocol.md).
"""
from __future__ import annotations

import datetime
import json
import os
import queue
import signal
import subprocess
import threading
from typing import List, Optional

from alda_placer import engine


class Process:
    """A command in its own process group; its stdout+stderr lines go through a queue."""

    def __init__(self, cmd: List[str], cwd: Optional[str] = None, env: Optional[dict] = None):
        self._lines = queue.Queue()
        # KLayout's PYTHONPATH/PYTHONHOME (its pymod, site-packages) must not leak into the venv.
        env = {k: v for k, v in (env or os.environ).items()
               if k not in ("PYTHONPATH", "PYTHONHOME")}
        self._proc = subprocess.Popen(
            cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
            start_new_session=(os.name != "nt"), **engine.NO_WINDOW)
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def _read(self) -> None:
        for line in self._proc.stdout:
            self._lines.put(line.rstrip("\n"))
        self._proc.stdout.close()

    def lines(self) -> List[str]:
        """Lines read since the last call."""
        out = []
        while True:
            try:
                out.append(self._lines.get_nowait())
            except queue.Empty:
                return out

    def returncode(self) -> Optional[int]:
        """Exit code once the process has ended and all its output was read, else None."""
        if self._reader.is_alive():
            return None
        return self._proc.wait()

    def cancel(self) -> None:
        """Kill the process and everything it started (engine warmups are child processes)."""
        if self._proc.poll() is not None:
            return
        if os.name == "nt":     # no process groups: kill the tree (warmup workers) by parent pid
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(self._proc.pid)],
                           capture_output=True, **engine.NO_WINDOW)
            if self._proc.poll() is None:
                self._proc.kill()
        else:
            try:
                os.killpg(self._proc.pid, signal.SIGKILL)
            except ProcessLookupError:      # it ended between poll() and here
                pass


def _run_dir() -> str:
    path = os.path.join(engine.RUNS, datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f"))
    os.makedirs(path)
    return path


class EngineRun(Process):
    """main.py of an engine folder on one job, in its own run folder under engine.RUNS."""

    def __init__(self, engine_dir: str, job: dict, env: Optional[dict] = None):
        self.dir = _run_dir()
        job_path = os.path.join(self.dir, "job.json")
        # The engine's default output_dir is inside the engine folder; keep outputs per run.
        job = dict(job, output_dir=job.get("output_dir", self.dir))
        with open(job_path, "w", encoding="utf-8") as f:
            json.dump(job, f, indent=1)
        self.log_path = os.path.join(self.dir, "run.jsonl")
        # cwd = run folder: relative paths of the job (output_dir, …) land there.
        super().__init__([engine.venv_python(), engine.main_script(engine_dir),
                          "--job", job_path, "--log", self.log_path], cwd=self.dir, env=env)


class ScriptRun(Process):
    """An engine program with command-line arguments (characterize_pdk.py, pdk_convert.py),
    `--log` into its own run folder."""

    def __init__(self, engine_dir: str, script: str, args: List[str], env: Optional[dict] = None):
        self.dir = _run_dir()
        self.log_path = os.path.join(self.dir, "run.jsonl")
        super().__init__([engine.venv_python(), os.path.join(engine_dir, *script.split("/"))]
                         + list(args) + ["--log", self.log_path], cwd=self.dir, env=env)


def parse(line: str) -> Optional[dict]:
    """The event of an engine output line, None for a non-JSON line (solver banners, warnings)."""
    if not line.startswith("{"):
        return None
    try:
        event = json.loads(line)
    except ValueError:
        return None
    return event if isinstance(event, dict) and "event" in event else None


def eta_s(progress: dict) -> Optional[float]:
    """Seconds left in a `progress` event's phase at its rate so far; None before the first step."""
    done, total = progress["done"], progress["total"]
    if done <= 0:
        return None
    return progress["elapsed_s"] * (total - done) / done
