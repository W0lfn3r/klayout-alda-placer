"""CI smoke test of the plugin's OS-specific code, without KLayout (the modules below do not
import pya): engine Python discovery, setup commands (venv, pinned engine download, packages, prebuilt native wheel),
an engine run with its events, and Cancel killing the whole process tree (warmup workers).
Runs in a throwaway home: HOME / USERPROFILE point at a temp folder before the import."""
import os
import sys
import tempfile
import time

HOME = tempfile.mkdtemp(prefix="alda_home_")
os.environ["HOME"] = os.environ["USERPROFILE"] = HOME
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "python"))

import psutil  # noqa: E402  (CI only)

from alda_placer import engine, engine_setup, pdks, runner  # noqa: E402


def step(title):
    print("\n== %s" % title, flush=True)


def run_command(argv, env=None, cwd=None, limit=1800):
    proc = runner.Process(argv, cwd=cwd, env=env)
    t0, lines = time.time(), []
    while proc.returncode() is None:
        lines += proc.lines()
        if time.time() - t0 > limit:
            proc.cancel()
            sys.exit("timeout: %s" % argv)
        time.sleep(0.2)
    lines += proc.lines()
    print("$ %s -> %d (%.0f s)%s" % (" ".join(argv[:4]), proc.returncode(), time.time() - t0,
                                    "" if proc.returncode() == 0 else "\n" + "\n".join(lines[-40:])), flush=True)
    if proc.returncode() != 0:
        sys.exit(1)


def wait_events(run, until=None, limit=600):
    events, t0 = [], time.time()
    while run.returncode() is None:
        for line in run.lines():
            ev = runner.parse(line)
            if ev:
                events.append(ev)
                if until and until(ev):
                    return events
        if time.time() - t0 > limit:
            run.cancel()
            sys.exit("engine run timed out")
        time.sleep(0.2)
    events += [e for e in (runner.parse(l) for l in run.lines()) if e]
    return events


step("plugin Python %s on %s, home %s" % (sys.version.split()[0], sys.platform, HOME))
found = engine.find_python()
print("engine Python:", found)
assert found, "no Python %s-%s found" % (engine.MIN_VERSION, engine.MAX_VERSION)

step("setup: venv, pinned engine, packages")
for argv, env, cwd in engine_setup.venv_commands(found[0]) + engine_setup.fetch_commands():
    run_command(argv, env, cwd)
engine_dir = os.path.join(engine.ENGINES, engine.load_lock()["tag"])
assert engine_setup.engine_error(engine_dir) is None, engine_setup.engine_error(engine_dir)
for argv, env, cwd in engine_setup.requirements_commands(engine_dir):
    run_command(argv, env, cwd)
print("PDKs:", pdks.names(engine_dir))
assert {"sky130A", "gf180mcuD"} <= set(pdks.names(engine_dir))
print("native: linker", engine_setup.linker_error(), "| PATH rust", engine_setup.path_rust_works(engine_dir),
      "| temporary rust possible", engine_setup.temporary_rust_possible())

step("engine run: ILP with warmups")
run = runner.EngineRun(engine_dir, {"num_blocks": 10, "run_mode": "user", "topology": "ILPTopology",
                                    "optimizer": "ILPOptimizer", "solver": "highs", "solver_preset": "fast"})
events = wait_events(run)
result = [e for e in events if e["event"] == "result"]
errors = [e["msg"] for e in events if e["event"] == "error"]
print("exit", run.returncode(), "events", len(events), "result", result[-1] if result else None, errors)
assert run.returncode() == 0 and result and os.path.isfile(result[-1]["path"])
failed = sum(e.get("runs_failed", 0) for e in events if e["event"] == "stage" and e["name"] == "warmup"
             and e["status"] == "done")
assert failed == 0, "%d warmup runs failed" % failed

step("cancel during warmups kills the process tree")
run = runner.EngineRun(engine_dir, {"num_blocks": 40, "run_mode": "user", "topology": "ILPTopology",
                                    "optimizer": "ILPOptimizer", "solver": "highs", "solver_preset": "precise"})
wait_events(run, until=lambda e: e["event"] == "stage" and e["name"] == "warmup" and e["status"] == "start",
            limit=300)
time.sleep(3)                                   # workers start
tree = psutil.Process(run._proc.pid).children(recursive=True) + [psutil.Process(run._proc.pid)]
print("processes before cancel:", len(tree))
assert len(tree) > 1, "no warmup worker processes seen"
run.cancel()
t0 = time.time()
while run.returncode() is None and time.time() - t0 < 30:
    run.lines()
    time.sleep(0.2)
time.sleep(2)
alive = [p for p in tree if p.is_running() and p.status() != psutil.STATUS_ZOMBIE]
print("exit", run.returncode(), "still alive:", [(p.pid, p.name()) for p in alive])
assert run.returncode() is not None and not alive

# last: with the native kernel the warmups end too fast for the Cancel test above
lock = engine.load_lock()
wheel = engine_setup.prebuilt_wheel(lock, {"engine_tag": lock["tag"]})
print("prebuilt wheel:", wheel)
if lock.get("native"):
    step("prebuilt native kernel: download, sha256, install, SA run uses it")
    assert wheel, "engine.lock has native wheels, none fits this computer"
    for argv, env, cwd in engine_setup.prebuilt_commands(wheel):
        run_command(argv, env, cwd)
    run = runner.EngineRun(engine_dir, {"num_blocks": 10, "run_mode": "user", "topology": "BStarTopology",
                                        "optimizer": "SimulatedAnnealingOptimizer", "native": "auto"})
    events = wait_events(run)
    start = next((e for e in events if e["event"] == "run_start"), {})
    print("exit", run.returncode(), "native", start.get("placer", {}).get("native"))
    assert run.returncode() == 0 and start.get("placer", {}).get("native"), "native kernels not used"

print("\nOK")
