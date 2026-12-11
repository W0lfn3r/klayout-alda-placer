"""Click-through test of the placer window and the engine window, inside KLayout:

    klayout -nc -rx -r tools/ui_check.py

Presses the real buttons, answers the pop-ups and checks what each one did (docs/ui_flow.gv maps
the same flows). Engine processes are replaced by scripted fakes that print engine events, so it
needs no engine run, no PDK and no network, and it never writes the user's settings, engine
status, PDK folders or setup log: everything goes to a temporary folder. Exit code 0 = all passed.
"""
import json
import os
import sys
import tempfile
import time
import traceback

import pya

HERE = os.path.dirname(os.path.abspath(globals().get("__file__") or os.path.join(os.getcwd(), "tools", "x")))
sys.path.insert(0, os.path.join(HERE, "..", "python"))

from alda_placer import engine, engine_setup, pdks, placement, runner  # noqa: E402
from alda_placer import dialog as dialog_mod  # noqa: E402
from alda_placer import setup_dialog  # noqa: E402

TMP = tempfile.mkdtemp(prefix="alda_ui_")
RESULTS = []


def check(name, ok, detail=""):
    RESULTS.append((name, bool(ok)))
    line = "%s  %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else "  -- %s" % (detail,))
    print(line.encode("ascii", "replace").decode(), flush=True)


def pump(until=None, limit=5.0):
    """Run Qt events until until() is true (or limit seconds); True if it became true."""
    t0 = time.time()
    while True:
        pya.QCoreApplication.processEvents()
        if until is not None and until():
            return True
        if time.time() - t0 > limit:
            return until is None
        time.sleep(0.01)


class ModalAnswer:
    """Answers the next modal window with action(widget) from a timer (exec_ blocks the test)."""

    def __init__(self, action):
        self.seen = []
        self.texts = []                 # message box texts, read before the box goes away
        self._action = action
        self._timer = pya.QTimer()
        self._timer.interval = 20
        self._timer.timeout += self._tick
        self._timer.start()

    def _tick(self):
        w = pya.QApplication.activeModalWidget()
        if w is None:
            return
        self._timer.stop()
        self.seen.append(w)
        try:
            self.texts.append(str(w.text))      # a message box (pya gives it as QMessageBox_Native)
        except (AttributeError, TypeError):
            self.texts.append("")
        try:
            self._action(w)
        except Exception:
            traceback.print_exc()
            w.close()

    def stop(self):
        self._timer.stop()


# --- fakes ---------------------------------------------------------------------------------------

def _ev(**kw):
    return kw


class FakeRun:
    """What RunPanel polls: dir, lines(), returncode(), cancel(). hang=True runs until cancel()."""

    def __init__(self, events, code=0, hang=False):
        self.dir = tempfile.mkdtemp(prefix="run_", dir=TMP)
        self._lines = [json.dumps(e) for e in events] + ["a non-JSON line, e.g. a solver banner"]
        self._code, self._hang, self._cancelled = code, hang, False

    def lines(self):
        out, self._lines = self._lines, []
        return out

    def returncode(self):
        if self._cancelled:
            return -9
        return None if self._hang else self._code

    def cancel(self):
        self._cancelled = True


class Script:
    """The fake engine: what the next read / place / PDK script call prints."""

    def __init__(self):
        self.calls = []                 # ("engine", job) / ("script", name, args)
        self.read = "ok"                # ok | rules | error
        self.place = "ok"               # ok | hang
        self.estimate_s = 120.0
        self.convert_ok = True

    def engine(self, engine_dir, job, env=None):
        self.calls.append(("engine", job))
        if job.get("stop_after") == "generate":
            if self.read == "rules":
                return FakeRun([_ev(event="error", msg="sky130A: models missing in pdk.json: nfet")], 1)
            if self.read == "nopdk":
                return FakeRun([_ev(event="error", msg="no single PDK knows all models (fits: none) — "
                                    "model (instances): PDKs that know it\n  pfet_03v3 (M1 in opc): no PDK")], 1)
            if self.read == "error":
                return FakeRun([_ev(event="error", msg="syntax error in line 3")], 1)
            path = os.path.join(TMP, "s42_py013.json")
            with open(path, "w") as f:
                json.dump({"technology": "sky130A", "blocks": [
                    {"block_id": 0, "inst": "M1", "device_type": "nfet", "device_class": "nmos",
                     "parameters": {"width": 1.0, "length": 0.15, "multiplier": 2}},
                    {"block_id": 1, "inst": "M2", "device_type": "pfet", "device_class": "pmos",
                     "parameters": {"width": 2.0, "length": 0.15, "multiplier": 1}}]}, f)
            return FakeRun([_ev(event="stage", name="generate", status="done", elapsed_s=0.1, pdk="sky130A",
                                top="ota", subckts=["ota"], blocks=2, models=["nfet", "pfet"]),
                            _ev(event="result", path=path, elapsed_s=0.2)])
        if self.place == "hang":
            return FakeRun([_ev(event="stage", name="place", status="start")], hang=True)
        path = os.path.join(TMP, "s42_py101.json")
        with open(path, "w") as f:
            json.dump({"technology": "gpdk090", "placement": {
                "run_id": "ILP", "area_um2": 10.0, "hpwl_um": 5.0, "aspect_ratio": 1.0, "final_cost": 3.0}}, f)
        return FakeRun([_ev(event="stage", name="place", status="start"),
                        _ev(event="progress", phase="ilp", done=1, total=2, elapsed_s=0.1),
                        _ev(event="result", path=path, elapsed_s=1.5)])

    def script(self, engine_dir, script, args, env=None):
        name = os.path.basename(script)
        self.calls.append(("script", name, list(args)))
        if name == "pdk_convert.py":
            if self.convert_ok:
                spec = os.path.join(os.path.dirname(args[0]), "characterize.json")
                with open(spec, "w") as f:
                    json.dump({"pdk": "sky130A", "devices": {"nfet": {}, "pfet": {}, "res": {}}}, f)
            return FakeRun([_ev(event="result", path=args[0])], 0 if self.convert_ok else 1)
        if "--dry-run" in args:
            return FakeRun([_ev(event="result", models=["nfet", "pfet"], rings=[], pairs=4,
                                estimate_s=self.estimate_s)])
        rules = os.path.join(os.path.dirname(args[0]), "pdk.json")
        models = ["nfet", "pfet", "res"] if args[args.index("--models") + 1] == "all" else ["nfet", "pfet"]
        with open(rules, "w") as f:
            json.dump({"pdk": "sky130A", "devices": {m: {} for m in models}}, f)
        return FakeRun([_ev(event="result", path=rules)])


SCRIPT = Script()
STATE = {"status": {}, "saved_settings": None, "saved_status": [], "rust_removed": 0}
PDK_ENGINE = os.path.join(TMP, "engine_pdk")
PDK_USER = os.path.join(TMP, "user_pdk")
os.makedirs(os.path.join(PDK_ENGINE, "sky130A"))
open(os.path.join(PDK_ENGINE, "sky130A", "convert.json"), "w").write("{}")
PDK_ROOT = os.path.join(TMP, "pdk_root")
os.makedirs(os.path.join(PDK_ROOT, "sky130A", "libs.tech", "klayout"))     # an installed PDK
os.makedirs(os.path.join(PDK_ROOT, "gf180mcuD", "libs.tech", "klayout"))   # one without dictionary
os.makedirs(os.path.join(PDK_ROOT, "ciel"))                                # no PDK
NETLIST = os.path.join(TMP, "ota.spice")
open(NETLIST, "w").write(".subckt ota a b\nM1 a b 0 0 nfet\n.ends\n")


def _find(name, engine_dir, filename):
    for root in (PDK_USER, PDK_ENGINE):
        path = os.path.join(root, name, filename)
        if os.path.isfile(path):
            return path
    return None


real_status = engine.load_status()
CURRENT = {"python": "x", "python_version": "3.13", "engine_installed": True, "native": True,
           "engine_dir": real_status.get("engine_dir") or TMP, "engine_tag": engine.load_lock()["tag"]}
runner.EngineRun = SCRIPT.engine
runner.ScriptRun = SCRIPT.script
engine.load_status = lambda: dict(STATE["status"])
engine.save_status = lambda s: STATE["saved_status"].append(dict(s))
engine.load_settings = lambda: {"netlist": "", "pdk_root": PDK_ROOT, "placement": {"preset": "balanced"}}
engine.save_settings = lambda s: STATE.update(saved_settings=dict(s))
pdks.names = lambda engine_dir: ["sky130A", pdks.GPDK090]
pdks.find = _find
pdks.user_dir = lambda name: os.path.join(PDK_USER, name)
dialog_mod._engine_ready = lambda status: engine.engine_current(status) and bool(status)
setup_dialog._LOG = os.path.join(TMP, "setup.log")
engine_setup.remove_rust = lambda: STATE.update(rust_removed=STATE["rust_removed"] + 1)


class FakeProcess:
    """setup_dialog's Process: every command ends at once; fail_on = a word of the failing argv."""
    fail_on = None
    started = []

    def __init__(self, argv, cwd=None, env=None):
        FakeProcess.started.append(argv)
        self._fail = bool(FakeProcess.fail_on and any(FakeProcess.fail_on in a for a in argv))
        self._lines = ["$ fake output"]

    def lines(self):
        out, self._lines = self._lines, []
        return out

    def returncode(self):
        return 1 if self._fail else 0

    def cancel(self):
        pass


setup_dialog.Process = FakeProcess


# --- scenarios -----------------------------------------------------------------------------------

def new_dialog(status, settings=None):
    STATE["status"] = dict(status)
    if settings is not None:
        engine.load_settings = lambda: dict(settings)
    d = dialog_mod.PlacerDialog(pya.Application.instance().main_window())
    d.show()
    return d


def text(widget):
    return widget.text.replace("\n", " ")


def wait_idle(d, limit=5.0):
    return pump(lambda: d.idle(), limit)


def test_startup():
    answer = ModalAnswer(lambda w: w.reject())
    d = new_dialog(CURRENT, {"netlist": NETLIST, "pdk_root": PDK_ROOT})
    pump(limit=0.5)
    answer.stop()
    check("startup, engine current: no engine window", not answer.seen)
    wait_idle(d)
    check("startup, engine current: the saved netlist is read", d._netlist.summary.text.startswith("✓"),
          text(d._netlist.summary))
    d.reject()

    old = dict(CURRENT, engine_tag="v0.0.1")
    answer = ModalAnswer(lambda w: w._later.click())
    d = new_dialog(old, {"netlist": NETLIST, "pdk_root": PDK_ROOT})
    pump(limit=0.5)
    answer.stop()
    check("startup, new engine release: engine window pops up once", len(answer.seen) == 1
          and isinstance(answer.seen[0], setup_dialog.SetupDialog), answer.seen)
    if answer.seen:
        check("engine window headline names the new release",
              "new engine release" in answer.seen[0]._headline().lower(), answer.seen[0]._headline())
    check("Later: Place stays off with a hint", not d._place.enabled and "engine" in d._hint.text.lower(),
          d._hint.text)
    STATE["status"] = dict(CURRENT)
    answer = ModalAnswer(lambda w: w._later.click())
    d._engine_button.click()
    answer.stop()
    wait_idle(d)
    check("Engine… reopens the engine window", len(answer.seen) == 1)
    check("after the engine is current: Place on, hint gone", d._place.enabled and not d._hint.text, d._hint.text)
    d.reject()


def test_netlist_and_pdk():
    d = new_dialog(CURRENT, {"netlist": "", "pdk": "sky130A", "pdk_root": PDK_ROOT})
    pump(limit=0.2)
    n, p = d._netlist, d._pdk
    check("empty netlist: demo text, Place on", "demo" in n.summary.text and d._place.enabled, text(n.summary))

    n._options.visible = False
    n.options_button.click()
    check("Options ▸ shows top subckt and parameter files", n._options.visible)
    n.options_button.click()
    check("Options ▾ hides them again", not n._options.visible)

    SCRIPT.read = "rules"
    n.netlist.text = NETLIST
    n._edited()                                         # what editingFinished calls
    wait_idle(d)
    check("read without rules: warning in step 1", "rules" in n.summary.text.lower(), text(n.summary))
    check("read without rules: Place off, hint names step 2", not d._place.enabled and "step 2" in d._hint.text,
          d._hint.text)
    check("read without rules: Devices… off", not n.devices_button.enabled)
    check("PDK status points to Prepare rules", "Prepare rules" in p.status.text, text(p.status))
    check("Prepare rules is enabled", p.prepare_button.enabled)

    SCRIPT.calls.clear()
    answer = ModalAnswer(lambda w: w.button(pya.QMessageBox.No).click())
    p.prepare_button.click()
    pump(lambda: answer.seen and d.idle(), 5)
    answer.stop()
    scripts = [c[1] for c in SCRIPT.calls if c[0] == "script"]
    check("Prepare (no spec): convert, then dry run", scripts == ["pdk_convert.py", "characterize_pdk.py"], scripts)
    check("Prepare: asks before measuring", len(answer.seen) == 1 and "about 2 min" in answer.texts[0],
          answer.texts)
    check("answer No: nothing measured, says skipped", "skipped" in d.panel._phase.text, d.panel._phase.text)

    SCRIPT.calls.clear()
    SCRIPT.read = "ok"
    answer = ModalAnswer(lambda w: w.button(pya.QMessageBox.Yes).click())
    p.prepare_button.click()
    pump(lambda: answer.seen and d.idle() and n.summary.text.startswith("✓"), 5)
    answer.stop()
    kinds = [c[1] if c[0] == "script" else ("read" if c[1].get("stop_after") else "place") for c in SCRIPT.calls]
    check("Prepare (spec exists): no convert; dry run, extract, read again",
          kinds == ["characterize_pdk.py", "characterize_pdk.py", "read"], kinds)
    check("the spec is not overwritten", not any(c[1] == "pdk_convert.py" for c in SCRIPT.calls if c[0] == "script"))
    check("netlist scope: --netlist passed", any("--netlist" in c[2] for c in SCRIPT.calls if c[0] == "script"))
    check("after rules: step 1 ✓, Place on, PDK rules ready", n.summary.text.startswith("✓") and d._place.enabled
          and "rules for 2 of 3 models" in p.status.text, (text(n.summary), text(p.status)))
    check("PDK list row: partly prepared, 2 of 3", "partly prepared (rules for 2 of 3 models)" in p.name.currentText,
          p.name.currentText)
    check("Devices… on after a good read", n.devices_button.enabled)
    n.devices_button.click()
    pump(lambda: d._devices.visible, 1)
    check("Devices… opens the devices window with the blocks", d._devices.visible and d._devices.table.rowCount == 2)
    d._devices.close()

    SCRIPT.calls.clear()
    SCRIPT.estimate_s = 0
    answer = ModalAnswer(lambda w: w.close())
    p.all_models.checked = True
    p.prepare_button.click()
    pump(lambda: d.idle() and len(SCRIPT.calls) >= 2, 5)
    answer.stop()
    check("rules complete: no question, netlist read again", not answer.seen and
          [c[0] for c in SCRIPT.calls] == ["script", "engine"], SCRIPT.calls)
    check("all models checked: --models all", "all" in SCRIPT.calls[0][2])
    SCRIPT.estimate_s = 120.0

    SCRIPT.read = "rules"
    n.read_button.click()
    wait_idle(d)
    n.netlist.text = ""
    n._edited()
    pump(limit=0.2)
    check("clearing the netlist after a rules error: Place on again", d._place.enabled and not d.rules_needed,
          d._hint.text)
    n.netlist.text = os.path.join(TMP, "missing.spice")
    n._edited()
    check("missing file: says so, Place on (it fails with the engine's own message)",
          "No such file" in n.summary.text, text(n.summary))
    SCRIPT.read = "error"
    n.netlist.text = NETLIST
    n._edited()
    wait_idle(d)
    check("other read error: step 1 says so, Place stays on", "could not read" in n.summary.text.lower()
          and d._place.enabled, text(n.summary))
    SCRIPT.read = "ok"
    d.reject()


def test_place_log_cancel_close():
    d = new_dialog(CURRENT, {"netlist": "", "pdk": "gpdk090", "placement": {"preset": "fast", "solver": "bogus"}})
    pump(limit=0.2)
    check("unknown saved solver: the window still opens (auto)", d._placement.solver.currentText == "auto")
    pl = d._placement
    before = pl.estimate.text
    pl._quality[2].click()
    check("Quality Precise changes the estimate", pl.estimate.text != before, pl.estimate.text)

    answer = ModalAnswer(lambda w: pl.ok_button.click())
    pl.advanced_button.click()
    answer.stop()
    check("Advanced… opens its window, OK closes it", len(answer.seen) == 1 and not pl._dialog.visible)

    pl.extra.setPlainText("[1, 2]")
    SCRIPT.calls.clear()
    answer = ModalAnswer(lambda w: w.close())
    d._place.click()
    answer.stop()
    check("bad extra JSON: a warning, no run", len(answer.seen) == 1 and not SCRIPT.calls)
    pl.extra.setPlainText('{"num_blocks": 12}')

    d._place.click()
    check("Place: off while running", not d._place.enabled)
    wait_idle(d)
    job = SCRIPT.calls[-1][1]
    check("Place: job has quality, extra keys, no GDS for gpdk090",
          job.get("solver_preset") == "precise" and job.get("num_blocks") == 12 and "gds" not in job, job)
    check("Place: result above the status line", "Placed" in d._result.text and "area 10.0" in d._result.text,
          d._result.text)
    check("status line: ✓ Done", d.panel._phase.text == "✓ Done", d.panel._phase.text)
    check("progress bar and Cancel hidden when idle", not d.panel._bar.visible and not d.panel._cancel.visible)

    log = d.panel.log
    d._log_button.click()
    pump(lambda: log.visible, 1)
    check("Log… opens the log window", log.visible)
    check("log window shows the run and the file path", "Done" in log._text.toPlainText()
          and log._path.endswith("log.txt") and log._path in log._where.text)
    check("log.txt is written in the run folder", os.path.isfile(log._path)
          and "solver banner" in open(log._path, encoding="utf-8").read())
    check("Open log file / Open folder / Copy path enabled", all(b.enabled for b in log._buttons))
    log._copy.click()
    check("Copy path puts the path on the clipboard", pya.QApplication.clipboard().text() == log._path,
          pya.QApplication.clipboard().text())
    log._close.click()
    check("log Close hides the window", not log.visible)

    SCRIPT.place = "hang"
    d._place.click()
    pump(lambda: d.panel._cancel.visible, 1)
    check("while running: Cancel and progress bar shown", d.panel._cancel.visible and d.panel._bar.visible)
    check("while running: Prepare rules, Read again, Engine… off", not d._pdk.prepare_button.enabled
          and not d._netlist.read_button.enabled and not d._engine_button.enabled)
    d.panel._cancel.click()
    wait_idle(d)
    check("Cancel: status Cancelled, Place on again", d.panel._phase.text == "Cancelled" and d._place.enabled,
          d.panel._phase.text)
    SCRIPT.place = "ok"

    SCRIPT.place = "hang"
    d._place.click()
    pump(lambda: d.panel._cancel.visible, 1)
    running = d.panel._run
    d._log_button.click()
    d._close_button.click()
    pump(limit=0.2)
    SCRIPT.place = "ok"
    check("Close while running: the process is killed", running is not None and running.returncode() == -9)
    s = STATE["saved_settings"] or {}
    check("Close: settings saved with every key", all(k in s for k in (
        "netlist", "top", "params", "pdk", "pdk_root", "extract", "placement", "extra_job"))
        and s["placement"]["preset"] == "precise", sorted(s))
    check("Close: log window closed too", not log.visible)


def test_setup():
    STATE["saved_status"].clear()
    FakeProcess.started, FakeProcess.fail_on = [], None
    STATE["status"] = {}
    s = setup_dialog.SetupDialog(None)
    s.show()
    pump(limit=0.2)
    check("first install: Install / Later", s._install.text == "Install" and s._later.text == "Later")
    s._fold.click()
    check("Options ▸ shows Python, source, native", s._options.visible)
    s._install.click()
    pump(lambda: not s.visible, 3)
    saved = STATE["saved_status"][-1] if STATE["saved_status"] else {}
    check("Install: all steps run, the window closes", not s.visible and len(FakeProcess.started) >= 4,
          len(FakeProcess.started))
    check("Install: engine.json says installed, release tag", saved.get("engine_installed") is True
          and saved.get("engine_tag") == engine.load_lock()["tag"], saved)
    check("setup.log written", os.path.isfile(setup_dialog._LOG))

    STATE["status"] = dict(CURRENT, python=engine.find_python()[0] if engine.find_python() else "x")
    FakeProcess.started, FakeProcess.fail_on = [], "requirements"
    s = setup_dialog.SetupDialog(None)
    s.show()
    check("installed: Reinstall / Close", s._install.text == "Reinstall" and s._later.text == "Close")
    s._install.click()
    pump(lambda: s._install.text == "Retry", 3)
    check("venv kept when it is the same Python", not any("--clear" in a for a in FakeProcess.started)
          or not os.path.isfile(engine.venv_python()), FakeProcess.started[:1])
    check("failed step: message, Retry, still open", s._install.text == "Retry" and s.visible
          and "⚠" in s._phase.text, s._phase.text)
    check("failure is in setup.log", "ERROR" in open(setup_dialog._LOG, encoding="utf-8").read())
    s._log_button.click()
    check("Log… opens the setup log window", s._log.visible)
    s._fold.click()
    s._local.checked = True
    s._engine_dir.text = TMP                            # no engine in there
    FakeProcess.started = []
    s._install.click()
    check("local folder without an engine: error, nothing run", s._install.text == "Retry"
          and "has no" in s._phase.text and not FakeProcess.started, s._phase.text)
    s._later.click()
    pump(limit=0.2)
    check("Close: window and its log closed", not s.visible and not s._log.visible)


def test_pdk_list():
    d = new_dialog(CURRENT, {"netlist": "", "pdk": "", "pdk_root": PDK_ROOT})
    pump(limit=0.2)
    n, p = d._netlist, d._pdk
    rows = [p.name.itemText(i) for i in range(p.name.count)]
    keys = [p.name.itemData(i) for i in range(p.name.count)]
    check("PDK list: the root's PDKs with their state", "gf180mcuD — not supported yet (no dictionary)" in rows
          and any(r.startswith("sky130A — ") for r in rows) and rows[-1].startswith("gpdk090"), rows)
    check("PDK list: a root folder without libs.tech/klayout is no PDK", "ciel" not in keys, keys)

    p.name.currentIndex = p.name.findData("gf180mcuD")
    pump(limit=0.1)
    check("no dictionary: How to add… shown, Prepare rules hidden",
          p.help_button.visible and not p.prepare_button.visible, (p.help_button.visible, p.prepare_button.visible))
    check("no dictionary: status line says not supported", "not supported yet" in p.status.text, text(p.status))
    check("no dictionary: the log says so too", "gf180mcuD has no dictionary" in d.panel.log._text.toPlainText())
    answer = ModalAnswer(lambda w: w.close())
    p.help_button.click()
    answer.stop()
    check("How to add… names the dictionary's folder", answer.texts and pdks.user_dir("gf180mcuD") in answer.texts[0],
          answer.texts)

    p.name.currentIndex = p.name.findData("sky130A")
    check("$PDK of engine processes = the chosen PDK's root folder", d.env().get("PDK") == "sky130A",
          d.env().get("PDK"))
    p.name.currentIndex = p.name.findData("gf180mcuD")
    empty = os.path.join(TMP, "empty_root")
    os.makedirs(empty, exist_ok=True)
    p.pdk_root.text = empty
    p._root_changed()
    check("another root: the choice stays, marked not in this root", p.values()["pdk"] == "gf180mcuD"
          and p.name.findData("gf180mcuD") >= 0, p.name.currentText)
    p.pdk_root.text = PDK_ROOT
    p._root_changed()
    p.name.currentIndex = 0

    folder = os.path.join(TMP, "gf")
    os.makedirs(os.path.join(folder, "params"), exist_ok=True)
    with open(os.path.join(folder, "params", "sizes.cir"), "w") as f:
        f.write(".params\n+ pl = 0.8u   ; length\n+ pw = 3u\n")
    netlist = os.path.join(folder, "opc.spice")
    with open(netlist, "w") as f:
        f.write(".include /home/someone/elsewhere/sizes.cir\n.subckt opc a b\n"
                "XM1 a b 0 0 pfet_03v3 L={pl} W={pw} ad='0.18u*W'\n.ends\n")
    SCRIPT.calls.clear()
    SCRIPT.read = "nopdk"
    d._pdk.reload_names()
    n.netlist.text = netlist
    n._edited()
    wait_idle(d)
    job = SCRIPT.calls[0][1] if SCRIPT.calls else {}
    got = [json.load(open(j)) for j in job.get("params", [])]
    check("parameter file found by name below the netlist, as JSON", got == [{"pl": 8e-07, "pw": 3e-06}], got)
    check("the log says where the parameters came from", "sizes.cir" in d.panel.log._text.toPlainText())
    check("no PDK knows the models: status names the root's unsupported PDKs",
          "gf180mcuD" in d.panel._phase.text and "How to add" in d.panel._phase.text, d.panel._phase.text)
    check("no PDK knows the models: no PDK of an earlier netlist stays", d.detected_pdk is None)
    SCRIPT.read = "ok"
    d.reject()


def main():
    for test in (test_startup, test_netlist_and_pdk, test_pdk_list, test_place_log_cancel_close, test_setup):
        print("== %s" % test.__name__, flush=True)
        try:
            test()
        except Exception:
            check(test.__name__ + " ran to the end", False, traceback.format_exc())
    failed = [n for n, ok in RESULTS if not ok]
    print("\n%d checks, %d failed" % (len(RESULTS), len(failed)), flush=True)
    return 1 if failed else 0


code = main()
pya.Application.instance().exit(code)
