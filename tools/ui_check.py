"""Click-through test of the placer window and the engine window, inside KLayout:

    cp tools/ui_check.lyc "${TMPDIR:-/tmp}/ui_check.lyc" && klayout -c "${TMPDIR:-/tmp}/ui_check.lyc" -rx -r tools/ui_check.py

A copy of tools/ui_check.lyc, not -nc: KLayout's start-up tip about editor mode waits for a click
before the script runs, and only a config can hide it. KLayout rewrites that config on exit, hence
the copy.

Presses the real buttons, answers the pop-ups and checks what each one did (docs/ui_flow.gv maps
the same flows). Engine processes are replaced by scripted fakes that print engine events, so it
needs no engine run, no PDK and no network, and it never writes the user's settings, engine
status or setup log: everything goes to a temporary folder (with a fake engine folder holding the
PDK folders the PDK list and the layer colours look at). Exit code 0 = all passed.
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

from alda_placer import engine, engine_setup, options, runner  # noqa: E402
from alda_placer import dialog as dialog_mod  # noqa: E402
from alda_placer import run_panel, runs, runs_page, setup_dialog  # noqa: E402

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
    """The fake engine: what the next read / place prints."""

    def __init__(self):
        self.calls = []                 # ("engine", job)
        self.read = "ok"                # ok | missing | nopdk | error
        self.place = "ok"               # ok | hang
        self.subckts = ["ota"]          # what a read finds; the last one is the top

    def engine(self, engine_dir, job):
        self.calls.append(("engine", job))
        pdk = job.get("pdk") or "sky130A"
        if job.get("stop_after") == "generate":
            if self.read == "missing":
                return FakeRun([_ev(event="error", msg="models missing from %s: nfet, pfet" % pdk)], 1)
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
            return FakeRun([_ev(event="stage", name="generate", status="done", elapsed_s=0.1, pdk=pdk,
                                top=self.subckts[-1], subckts=list(self.subckts), blocks=2,
                                models=["nfet", "pfet"]),
                            _ev(event="result", path=path, elapsed_s=0.2)])
        if self.place == "hang":
            return FakeRun([_ev(event="stage", name="place", status="start")], hang=True)
        path = os.path.join(TMP, "s42_py101.json")
        with open(path, "w") as f:
            json.dump({"technology": pdk, "placement": {
                "run_id": "ILP", "area_um2": 10.0, "hpwl_um": 5.0, "aspect_ratio": 1.0, "final_cost": 3.0}}, f)
        result = _ev(event="result", path=path, elapsed_s=1.5)
        if "gds" in job:                # "" = next to the result
            result["gds"] = _write_gds(os.path.join(TMP, "s42_py101.gds"))
        if job.get("top_runs"):         # one entry per run; the same run twice is placed once
            entries, seen = [], set()
            for i, run in enumerate(job["top_runs"], 1):
                if json.dumps(run, sort_keys=True) in seen:
                    continue
                seen.add(json.dumps(run, sort_keys=True))
                label = runs_page.runs_label(runs.from_job(run)[0])
                gds = _write_gds(os.path.join(TMP, "s42_py101_r%02d.gds" % i)) if "gds" in job else None
                entries.append({"label": label, "setup": run, "path": path, "gds": gds, "cost": float(i)})
            result.update(runs=entries, gds=entries[0]["gds"])
        elif job.get("run_mode") == "exhaustive" and "gds" in job:
            extra = _write_gds(os.path.join(TMP, "s42_py101_BStar-SA.gds"))
            result["runs"] = [{"label": "nominal", "setup": {}, "path": path, "gds": result["gds"], "cost": 3.0,
                               "placed": [{"run_id": "ILP", "gds": result["gds"], "cost": 3.0, "is_best": True},
                                          {"run_id": "BStar-SA", "gds": extra, "cost": 4.0, "is_best": False}]}]
        return FakeRun([_ev(event="stage", name="generate", status="done", elapsed_s=0.1, pdk=pdk, top="ota"),
                        _ev(event="stage", name="place", status="start"),
                        _ev(event="progress", phase="ilp", done=1, total=2, elapsed_s=0.1),
                        result])


def _write_gds(path):
    layout = pya.Layout()
    top = layout.create_cell("TOP")
    top.shapes(layout.layer(66, 20)).insert(pya.Box(0, 0, 1000, 1000))
    layout.write(path)
    return path


SCRIPT = Script()
STATE = {"status": {}, "saved_settings": None, "saved_status": [], "rust_removed": 0}
# A fake engine folder: sky130A with its .lyp, gf180mcuD without, ciel no PDK (no devices_ciel.json).
ENGINE = os.path.join(TMP, "engine")
for name in ("sky130A", "gf180mcuD", "ciel"):
    os.makedirs(os.path.join(ENGINE, "WorkDir", "pdk", name, "libs.tech", "klayout", "tech"))
    if name != "ciel":
        open(os.path.join(ENGINE, "WorkDir", "pdk", name, "devices_%s.json" % name), "w").write("{}")
LYP = '<?xml version="1.0" encoding="utf-8"?>\n<layer-properties><properties><source>%s</source>' \
      '<name>%s</name></properties></layer-properties>\n'
ENGINE_LYP = os.path.join(ENGINE, "WorkDir", "pdk", "sky130A", "libs.tech", "klayout", "tech", "sky130A.lyp")
open(ENGINE_LYP, "w").write(LYP % ("66/20@1", "poly"))
USER_LYP = os.path.join(TMP, "mine.lyp")
open(USER_LYP, "w").write(LYP % ("66/20@1", "my poly"))
os.makedirs(os.path.join(ENGINE, "WorkDir", "scripts"))
open(engine.main_script(ENGINE), "w").write("# fake main.py: its mtime keys the option-list cache\n")
NETLIST = os.path.join(TMP, "ota.spice")
open(NETLIST, "w").write(".subckt ota a b\nM1 a b 0 0 nfet\n.ends\n")

CURRENT = {"python": "x", "python_version": "3.13", "engine_installed": True, "native": True,
           "engine_dir": ENGINE, "engine_tag": engine.load_lock()["tag"]}
runner.EngineRun = SCRIPT.engine
engine.load_status = lambda: dict(STATE["status"])
engine.save_status = lambda s: STATE["saved_status"].append(dict(s))
engine.load_settings = lambda: {"netlist": "", "placement": {"preset": "balanced"}}
engine.save_settings = lambda s: STATE.update(saved_settings=dict(s))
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


def _opt(key, kind, default, help_text, **kw):
    return dict(key=key, flag="--" + key.replace("_", "-"), kind=kind, default=default, help=help_text, **kw)


OPTION_LIST = {"schema": 1, "program": "main.py", "engine_version": "unknown", "engine_commit": "unknown",
               "options": [_opt("seed", "int", 42, "Random seed"),
                           _opt("num_blocks", "int", 15, "Devices of the random netlist"),
                           _opt("route", "bool", False, "Routing stage: only a warning"),
                           _opt("drop_unknown", "bool", False, "Drop devices without a valid block"),
                           _opt("warmup_n_runs", "int", -1, "Number of parallel warmup runs"),
                           _opt("placer_map", "path", "", "JSON file per subckt"),
                           _opt("solver", "choice", "auto", "ILP solver", choices=["auto", "highs", "gurobi"]),
                           _opt("native", "choice", "auto", "Native kernels", choices=["auto", "off"])],
               "run_options": [
                   dict(key="topology", kind="choice", default=None, label="Topology", unit="", help="placer topology",
                        choices=["BStarTopology", "SequencePairTopology", "ILPTopology", "PSOTopology"]),
                   dict(key="seed", kind="int", default=None, low=0, low_open=False, label="Seed", unit="",
                        help="random seed of the run"),
                   dict(key="wl", kind="float", default=1, low=0, low_open=False, label="Wire length weight",
                        unit="", help="weight of the wire length"),
                   dict(key="ar", kind="float", default=1, low=0, low_open=False, label="Aspect ratio weight",
                        unit="", help="weight of the aspect ratio"),
                   dict(key="target_ar", kind="float", default=1, low=0, low_open=True, label="Target W / H",
                        unit="", help="wanted width / height")]}


class FakeDescribe(FakeProcess):
    """The placer window's Process: main.py --describe-options (describe = ok | fail)."""
    describe = "ok"
    runs = 0

    def __init__(self, argv, cwd=None, env=None):
        FakeDescribe.runs += 1
        self._fail = FakeDescribe.describe != "ok"
        self._lines = ["a warning on stderr"] + ([] if self._fail else [json.dumps(OPTION_LIST)])


runner.Process = FakeDescribe
options.CACHE = os.path.join(TMP, "options.json")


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
    d = new_dialog(CURRENT, {"netlist": NETLIST})
    pump(limit=0.5)
    answer.stop()
    check("startup, engine current: no engine window", not answer.seen)
    wait_idle(d)
    check("startup, engine current: the saved netlist is read", d._netlist.summary.text.startswith("✓"),
          text(d._netlist.summary))
    d.reject()

    old = dict(CURRENT, engine_tag="v0.0.1")
    answer = ModalAnswer(lambda w: w._later.click())
    d = new_dialog(old, {"netlist": NETLIST})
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
    d = new_dialog(CURRENT, {"netlist": "", "pdk": ""})
    pump(limit=0.2)
    n, p = d._netlist, d._pdk
    check("empty netlist: demo text, Place on", "demo" in n.summary.text and d._place.enabled, text(n.summary))
    check("detect, nothing read: status says when, Layer colours… off",
          "Detected when the netlist is read" in p.status.text and not p.lyp_button.enabled, text(p.status))

    n._options.visible = False
    n.options_button.click()
    check("Options ▸ shows top subckt and parameter files", n._options.visible)
    n.options_button.click()
    check("Options ▾ hides them again", not n._options.visible)

    SCRIPT.calls.clear()
    n.netlist.text = NETLIST
    n._edited()                                         # what editingFinished calls
    wait_idle(d)
    job = SCRIPT.calls[-1][1] if SCRIPT.calls else {}
    check("read: job has the netlist, no PDK, no PDK root", job.get("netlist") == NETLIST
          and not job.get("pdk") and "pdk_root" not in job, job)
    check("read: step 1 ✓, PDK detected", n.summary.text.startswith("✓") and d.detected_pdk == "sky130A",
          (text(n.summary), d.detected_pdk))
    check("PDK status: detected, the engine's layer colours", "Detected from the netlist: sky130A" in p.status.text
          and "the engine's" in p.status.text and p.status.toolTip == ENGINE_LYP, (text(p.status), p.status.toolTip))
    check("Layer colours… on once a PDK is detected", p.lyp_button.enabled)
    check("Devices… on after a good read", n.devices_button.enabled)
    n.devices_button.click()
    pump(lambda: d._devices.visible, 1)
    check("Devices… opens the devices window with the blocks", d._devices.visible and d._devices.table.rowCount == 2)
    d._devices.close()

    SCRIPT.calls.clear()
    SCRIPT.read = "missing"
    p.name.currentIndex = p.name.findData("gf180mcuD")
    wait_idle(d)
    job = SCRIPT.calls[-1][1] if SCRIPT.calls else {}
    check("choosing a PDK reads the netlist again with it", len(SCRIPT.calls) == 1 and job.get("pdk") == "gf180mcuD",
          SCRIPT.calls)
    check("wrong PDK: step 1 shows the engine's message, Place stays on",
          "models missing from gf180mcuD" in n.summary.text and d._place.enabled, text(n.summary))
    check("wrong PDK: no detected PDK stays", d.detected_pdk is None)
    check("PDK status: chosen, no .lyp anywhere: KLayout's defaults",
          "gf180mcuD, shipped with the engine" in p.status.text and "KLayout's defaults" in p.status.text,
          text(p.status))
    SCRIPT.read = "ok"
    p.name.currentIndex = 0
    wait_idle(d)
    check("back to detect: read again, sky130A", d.detected_pdk == "sky130A", d.detected_pdk)

    n.netlist.text = ""
    n._edited()
    pump(limit=0.2)
    check("clearing the netlist: demo text, Place on", "demo" in n.summary.text and d._place.enabled, text(n.summary))
    n.netlist.text = os.path.join(TMP, "missing.spice")
    n._edited()
    check("missing file: says so, Place on (it fails with the engine's own message)",
          "No such file" in n.summary.text, text(n.summary))
    SCRIPT.read = "error"
    n.netlist.text = NETLIST
    n._edited()
    wait_idle(d)
    check("other read error: step 1 shows it, Place stays on", "syntax error in line 3" in n.summary.text
          and d._place.enabled, text(n.summary))
    SCRIPT.read = "ok"
    d.reject()


def test_place_log_cancel_close():
    d = new_dialog(CURRENT, {"netlist": "", "pdk": "sky130A", "lyp": {"sky130A": USER_LYP},
                             "placement": {"preset": "fast", "options": {"solver": "bogus"}}})
    pump(limit=0.2)
    pl = d._placement
    check("saved solver 'bogus': the window still opens, the solver row starts at auto",
          pl._dialog.option_values().get("solver") == "auto", pl._dialog.option_values())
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

    pl.gds.checked = True
    mw = pya.MainWindow.instance()
    views = mw.views()
    d._place.click()
    check("Place: off while running", not d._place.enabled)
    wait_idle(d)
    job = SCRIPT.calls[-1][1]
    check("Place: job has quality, extra keys, the PDK, a GDS, no PDK root",
          job.get("solver_preset") == "precise" and job.get("num_blocks") == 12 and job.get("pdk") == "sky130A"
          and job.get("gds") == "" and "pdk_root" not in job, job)
    check("Place: result above the status line", "Placed" in d._result.text and "area 10.0" in d._result.text,
          d._result.text)
    view = mw.current_view()
    names = [lp.name for lp in view.each_layer()] if view else []
    check("GDS opened in a new view with your layer colours", mw.views() == views + 1 and names == ["my poly"]
          and "your file" in d._result.text, (mw.views(), names, d._result.text))

    pl.gds.checked = False
    d._place.click()
    wait_idle(d)
    check("GDS unticked: no GDS in the job, none opened", "gds" not in SCRIPT.calls[-1][1]
          and mw.views() == views + 1 and "GDS" not in d._result.text, d._result.text)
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
    check("while running: Read again, Engine… off", not d._netlist.read_button.enabled
          and not d._engine_button.enabled)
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
    check("Close: settings saved with every key, none of 0.5.0's", all(k in s for k in (
        "netlist", "top", "params", "pdk", "lyp", "placement", "extra_job"))
        and not any(k in s for k in ("pdk_root", "extract")) and s["placement"]["preset"] == "precise"
        and s["lyp"] == {"sky130A": USER_LYP}, sorted(s))
    check("Close: log window closed too", not log.visible)


def key(widget, k, text=""):
    pya.QCoreApplication.sendEvent(widget, pya.QKeyEvent(pya.QEvent.KeyPress, int(k), pya.Qt.NoModifier, text))
    pump(limit=0.05)


def visible_options(w):
    return [w.catalogue.item(i).text for i in range(w.catalogue.count) if not w.catalogue.item(i).hidden]


def test_advanced_window():
    if os.path.exists(options.CACHE):
        os.remove(options.CACHE)
    FakeDescribe.runs = 0
    d = new_dialog(CURRENT, {"netlist": "", "pdk": "", "placement": {"preset": "balanced"}})
    pump(lambda: d._placement._dialog._list is not None, 2)
    pl, w = d._placement, d._placement._dialog
    check("opening: the engine lists its options once, in the background; cached",
          FakeDescribe.runs == 1 and os.path.isfile(options.CACHE), FakeDescribe.runs)
    check("catalogue: the engine's options without the plugin's own keys (seed)",
          visible_options(w) == ["num_blocks", "route", "drop_unknown", "warmup_n_runs", "placer_map", "solver",
                                 "native"], visible_options(w))
    d.reject()
    d = new_dialog(CURRENT, {"netlist": "", "pdk": "", "placement": {"preset": "balanced"}})
    pump(limit=0.3)
    check("next opening: the cached list, no engine call", FakeDescribe.runs == 1
          and d._placement._dialog._list is not None, FakeDescribe.runs)
    pl, w = d._placement, d._placement._dialog
    before = pl.estimate.toolTip
    seen = {}

    def inside(win):
        win.filter.text = "warm"
        seen["filtered"] = visible_options(win)
        seen["help"] = win.help.text
        key(win.filter, pya.Qt.Key_Return)
        seen["line"] = "warmup_n_runs" in win.option_values()
        focus = pya.QApplication.focusWidget()
        seen["focus"] = isinstance(focus, pya.QSpinBox) or (focus is not None and "SpinBox" in type(focus).__name__)
        seen["gone"] = "warmup_n_runs" not in visible_options(win) and win.filter.text == ""
        win._lines["warmup_n_runs"][1].value = 2
        seen["preview"] = json.loads(win.preview.toPlainText())
        key(focus, pya.Qt.Key_Escape)
        seen["esc_value"] = win.visible and win.filter.hasFocus()
        win.filter.text = "o"
        first = win.catalogue.currentRow
        key(win.filter, pya.Qt.Key_Down)
        seen["down"] = win.catalogue.currentRow != first
        win.filter.text = "solver"
        key(win.filter, pya.Qt.Key_Return)
        win._lines["solver"][1].currentIndex = 1
        win._lines["solver"][2].click()
        pump(limit=0.05)
        seen["removed"] = "solver" not in win.option_values() and "solver" in visible_options(win)
        win.extra.setPlainText("[1]")
        seen["bad_extra"] = win.preview.toPlainText()
        win.extra.setPlainText("{}")
        win.filter.setFocus()
        key(win.filter, pya.Qt.Key_Escape)
        seen["esc_filter"] = not win.visible

    answer = ModalAnswer(inside)
    pl.advanced_button.click()
    answer.stop()
    check("filter: only matching options, the help of the picked one",
          seen.get("filtered") == ["warmup_n_runs"] and "parallel warmup runs" in seen.get("help", ""), seen)
    check("Enter: a line at the default, focus on its value, gone from the list",
          seen.get("line") and seen.get("focus") and seen.get("gone"), seen)
    job = seen.get("preview", {})
    check("preview: the whole job (option lines, quality, no PDK root)", job.get("warmup_n_runs") == 2
          and job.get("solver_preset") == "balanced" and "pdk_root" not in job, job)
    check("Esc in a value: back to the filter, window stays", seen.get("esc_value"), seen)
    check("Down in the filter picks the next option", seen.get("down"), seen)
    check("× removes the line, the option is back in the list", seen.get("removed"), seen)
    check("preview with bad Other keys says so", "not a JSON object" in seen.get("bad_extra", ""), seen)
    check("Esc in the filter closes the window", seen.get("esc_filter"), seen)

    def close_from_seed(win):
        win.seed.setFocus()
        win.close()
        seen["x_closes"] = not win.visible
    answer = ModalAnswer(close_from_seed)
    pl.advanced_button.click()
    answer.stop()
    check("the window's own close button closes it, focus anywhere", seen.get("x_closes"), seen)
    check("warmup runs line changes the estimate", pl.estimate.toolTip != before and "2 warmups" in pl.estimate.toolTip,
          pl.estimate.toolTip)
    SCRIPT.calls.clear()
    d._place.click()
    wait_idle(d)
    job = SCRIPT.calls[-1][1] if SCRIPT.calls else {}
    check("Place: option lines reach the job", job.get("warmup_n_runs") == 2 and "solver" not in job, job)
    d.reject()

    old = {"netlist": "", "pdk": "", "extra_job": '{"num_blocks": 20, "foo": 1}',
           "placement": {"preset": "fast", "advanced": True, "solver": "highs", "warmup_strategy": "",
                         "warmup_n_runs": 3, "sym_mode": "balanced", "native": "auto", "drop_unknown": False}}
    d = new_dialog(CURRENT, old)
    pump(limit=0.3)
    v = d._placement._dialog.option_values()
    check("0.5.0 settings, Engine options checked: its keys become lines", v == {
        "solver": "highs", "warmup_n_runs": 3, "sym_mode": "balanced", "native": "auto", "drop_unknown": False,
        "num_blocks": 20}, v)
    check("old extra keys: known ones become lines, the rest stays in Other keys",
          json.loads(d._placement.extra.toPlainText()) == {"foo": 1}, d._placement.extra.toPlainText())
    d.reject()
    d = new_dialog(CURRENT, dict(old, extra_job="", placement=dict(old["placement"], advanced=False)))
    pump(limit=0.3)
    check("0.5.0 settings, Engine options unchecked: no lines", d._placement._dialog.option_values() == {},
          d._placement._dialog.option_values())
    d.reject()

    os.remove(options.CACHE)
    FakeDescribe.describe = "fail"
    d = new_dialog(CURRENT, {"netlist": "", "pdk": "", "placement": {"options": {"route": True}}})
    pump(limit=0.3)
    w = d._placement._dialog
    check("list fails: filter off, the reason in its tooltip, no cache",
          not w.filter.enabled and "describe-options" in w.filter.toolTip and not os.path.exists(options.CACHE),
          (w.filter.enabled, w.filter.toolTip))
    SCRIPT.calls.clear()
    d._place.click()
    wait_idle(d)
    job = SCRIPT.calls[-1][1] if SCRIPT.calls else {}
    check("list fails: saved options still reach the job", job.get("route") is True, job)
    FakeDescribe.describe = "ok"
    d.reject()


def views():
    mw = pya.Application.instance().main_window()
    return [mw.view(i).title for i in range(mw.views())]


def cell(table, row, col):
    item = table.item(row, col)
    return (item.text, item.toolTip) if item else ("", "")


def test_runs_window():
    SCRIPT.subckts = ["comp_core", "ota"]
    d = new_dialog(CURRENT, {"netlist": NETLIST, "pdk": "", "placement": {"preset": "balanced", "gds": True}})
    pump(lambda: d._placement._dialog._list is not None, 2)
    d._netlist.read()
    wait_idle(d)
    pl, w = d._placement, d._placement._dialog
    seen = {}

    def inside(win):
        win.levels.currentRow = 1
        seen["catalogue"] = visible_options(win)
        win.filter.text = "wl"
        key(win.filter, pya.Qt.Key_Return)
        seen["picked"] = win.runs.param.itemData(win.runs.param.currentIndex) == "wl" and win.runs.sweep.hasFocus()
        win.runs.sweep.text = "1, 10"
        key(win.runs.sweep, pya.Qt.Key_Return)
        seen["two"] = (len(win.runs.rows), win.runs.footer.text)
        win.runs.scope.currentIndex = win.runs.scope.findText("comp_core")
        win.runs.param.currentIndex = win.runs.param.findData("ar")
        win.runs.sweep.text = "0.2:0.3:0.5"
        win.runs.add_button.click()
        seen["product"] = [r["run"] for r in win.runs.rows]
        win.runs.sweep.text = "-1"
        win.runs.add_button.click()
        seen["bad"] = win.runs.message.text
        win.runs.new_button.click()
        t = win.runs.table
        seen["inherited"] = cell(t, 5, 2)                   # the new run's TOP.wl
        t.item(5, 2).text = "5"
        seen["edited"] = json.loads(json.dumps(win.runs.rows[4]["run"]))
        t.item(5, 2).text = "x"
        seen["bad_cell"] = win.runs.message.text
        t.setCurrentCell(5, 2)
        key(t, pya.Qt.Key_Delete)
        seen["cleared"] = win.runs.rows[4]["run"]
        t.selectRow(5)
        key(t, pya.Qt.Key_Delete)
        seen["removed"] = len(win.runs.rows)
        seen["preview"] = json.loads(win.preview.toPlainText())
        win.levels.currentRow = 2
        seen["sub_catalogue"] = visible_options(win)
        st = win.subckts.table
        seen["sub_rows"] = [st.verticalHeaderItem(i).text for i in range(st.rowCount)]
        st.item(0, 0).text = "BStarTopology"
        st.item(0, 1).text = "2"                            # wl
        seen["sub_preview"] = json.loads(win.preview.toPlainText()).get("placer_map")
        win.close()

    answer = ModalAnswer(inside)
    pl.advanced_button.click()
    answer.stop()
    check("Runs level: the catalogue lists the engine's run keys",
          seen.get("catalogue") == ["topology", "seed", "wl", "ar", "target_ar"], seen.get("catalogue"))
    check("Runs: Enter in the catalogue picks the key, the cursor in Values", seen.get("picked"), seen)
    check("Runs: Enter in Values adds a run per value; footer counts Nominal too",
          seen.get("two") == (2, "3 runs → 3 views"), seen.get("two"))
    check("Runs: All combinations with a range (start:step:stop, end included)", seen.get("product") == [
        {"TOP": {"wl": 1.0}, "comp_core": {"ar": 0.2}}, {"TOP": {"wl": 1.0}, "comp_core": {"ar": 0.5}},
        {"TOP": {"wl": 10.0}, "comp_core": {"ar": 0.2}}, {"TOP": {"wl": 10.0}, "comp_core": {"ar": 0.5}}],
        seen.get("product"))
    check("Runs: a value out of range says why, adds nothing", "⚠ ar" in seen.get("bad", ""), seen.get("bad"))
    check("Runs: an empty cell shows the inherited value and where from",
          seen.get("inherited", ("x",))[0] == "" and "1 (engine default)" in seen.get("inherited", ("", ""))[1],
          seen.get("inherited"))
    check("Runs: a typed cell sets the run's value; a bad one says why",
          seen.get("edited") == {"TOP": {"wl": 5.0}} and "⚠ wl" in seen.get("bad_cell", ""), seen)
    check("Runs: Delete in a cell clears it, on a whole row removes the run",
          seen.get("cleared") == {} and seen.get("removed") == 4, (seen.get("cleared"), seen.get("removed")))
    job = seen.get("preview", {})
    check("preview: top_runs, Nominal first as {}", job.get("top_runs", [None])[0] == {}
          and job["top_runs"][1] == {"wl": 1.0, "comp_core": {"ar": 0.2}}, job.get("top_runs"))
    check("Subckts level: the subckts below the top, the keys placer_map takes",
          seen.get("sub_rows") == ["comp_core"] and seen.get("sub_catalogue") == ["topology", "wl", "ar", "target_ar"],
          (seen.get("sub_rows"), seen.get("sub_catalogue")))
    check("Subckts: values go into the job as an inline placer_map", seen.get("sub_preview") == {
        "comp_core": {"topology": "BStarTopology", "weights": {"wl": 2.0}}}, seen.get("sub_preview"))
    check("estimate: times the runs", pl.estimate.toolTip.startswith("5 runs ×"), pl.estimate.toolTip)

    before = len(views())
    SCRIPT.calls.clear()
    d._place.click()
    wait_idle(d)
    job = SCRIPT.calls[-1][1] if SCRIPT.calls else {}
    check("Place: top_runs and placer_map reach the job", len(job.get("top_runs", [])) == 5
          and "comp_core" in job.get("placer_map", {}), job)
    new = views()[before:]
    check("results: one view per run, named by the run", new[:2] == ["nominal", "TOP.wl=1, comp_core.ar=0.2"]
          and len(new) == 5, new)
    check("results: a cost per run", "TOP.wl=10, comp_core.ar=0.5: cost 5.00" in text(d._result), text(d._result))
    saved = (STATE["saved_settings"] or {}).get("placement", {})
    check("settings keep the runs and the subckt values", len(saved.get("runs", {}).get("list", [])) == 4
          and saved.get("subckt_values", {}).get("comp_core", {}).get("topology") == "BStarTopology", saved)

    w.runs.set_runs([{"TOP": {"wl": 2.0}}, {"TOP": {"wl": 2.0}}], True)
    d._place.click()
    wait_idle(d)
    check("results: runs that are the same are placed once, the result says so",
          "1 run was the same as another" in text(d._result), text(d._result))
    w.runs.set_runs([{"TOP": {"wl": 2.0}}, {"TOP": {"wl": 2.0}}], False)
    d._place.click()
    wait_idle(d)
    check("results: all runs the same, placed once: the result still says so",
          "1 run was the same as another" in text(d._result), text(d._result))

    w.runs.set_runs([{"TOP": {"seed": i}} for i in range(runs_page.CONFIRM_VIEWS + 1)], False)
    SCRIPT.calls.clear()
    answer = ModalAnswer(lambda box: box.reject())
    d._place.click()
    answer.stop()
    check("Place with more than %d views asks first; No = no run" % runs_page.CONFIRM_VIEWS,
          answer.seen and not SCRIPT.calls, answer.texts)

    SCRIPT.subckts = ["ota"]
    d._netlist.read()
    wait_idle(d)
    w.runs.set_runs([{"comp_core": {"ar": 0.2}}], True)
    d.changed()
    check("a subckt gone after a new read: Place off, the hint names it",
          not d._place.enabled and "comp_core" in d._hint.text, (d._place.enabled, d._hint.text))
    w.runs.refresh()
    marked = w.runs.message.text
    w.runs.set_runs([], True)
    w.subckts.set_values({})
    d.changed()
    check("the gone subckt's values removed: the warning goes, Place on again",
          "comp_core" in marked and w.runs.message.text == "" and d._place.enabled, (marked, w.runs.message.text))

    notes = w.import_job({"netlist": "x.spice", "run_mode": "user", "topology": "BStarTopology",
                          "optimizer": "SimulatedAnnealingOptimizer", "seed": 7, "solver_preset": "fast",
                          "weights": {"wl": 3}, "solver": "highs", "foo": 1, "gds": "",
                          "top_runs": [{}, {"wl": [1, 2]}],
                          "placer_map": {"ota_x": {"optimizer": "PSOOptimizer", "params": {"X": 1}}}})
    job = d.job()
    check("Import: placement keys, option lines, runs, placer_map; the rest in Other keys", (
        w.algorithm.currentIndex, w.seed.value, job.get("solver_preset"), job.get("weights"), job.get("solver"),
        job.get("foo"), job.get("top_runs"), job.get("placer_map")) == (
        1, 7, "fast", {"wl": 3.0}, "highs", 1, [{}, {"wl": 1}, {"wl": 2}], {"ota_x": {"optimizer": "PSOOptimizer"}}),
        job)
    check("Import: the netlist and placer_map params are left out, with a note",
          any("netlist" in n for n in notes) and any("params" in n for n in notes), notes)
    try:
        w.import_job({"top_runs": "{wl=[1,2]}"})
        refused = False
    except ValueError:
        refused = True
    check("Import: top_runs as text is refused", refused)
    before = (w.seed.value, len(w.runs.rows))
    try:
        w.import_job({"seed": None, "top_runs": [{"wl": 9}]})
        refused = False
    except ValueError:
        refused = True
    check("Import: a value of the wrong type is refused before anything changes",
          refused and (w.seed.value, len(w.runs.rows)) == before, (w.seed.value, len(w.runs.rows)))

    w.import_job({"run_mode": "exhaustive", "gds": ""})
    check("Import of a job without runs or placer_map clears both",
          w.runs.rows == [] and w.runs.nominal and w.subckts.values() == {}, (w.runs.rows, w.subckts.values()))
    d.changed()                         # as when the window closes
    before = len(views())
    d._place.click()
    wait_idle(d)
    check("exhaustive: the best opens, a button offers the other placed runs",
          len(views()) == before + 1 and d._open_all.visible and d._open_all.text == "Open all placed runs (1)",
          (len(views()) - before, d._open_all.text))
    d._open_all.click()
    check("Open all placed runs: each in a new view, named by its run", views()[-1] == "BStar-SA"
          and not d._open_all.visible, views()[-2:])
    SCRIPT.subckts = ["ota"]
    d.reject()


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


def _anchors(path):
    """GitHub's anchors of a Markdown file's headings."""
    out = set()
    for line in open(path, encoding="utf-8"):
        if line.startswith("#"):
            title = line.lstrip("#").strip().lower()
            out.add("".join(c for c in title if c.isalnum() or c in " -_").replace(" ", "-"))
    return out


def test_help():
    opened = []
    run_panel._open_url = opened.append
    d = new_dialog(CURRENT)
    s = setup_dialog.SetupDialog(None)
    buttons = [d._netlist.help_button, d._pdk.help_button, d._placement.help_button,
               d._placement._dialog.help_button, s.help_button]
    for b in buttons:
        b.click()
    s.close()
    d.close()
    guide = os.path.join(HERE, "..", "docs", "guide")
    check("? per step and window opens its guide page on this version's tag",
          len(opened) == len(buttons) and all(u.startswith(run_panel.GUIDE_URL % (run_panel.__version__, ""))
                                              for u in opened), opened)
    missing = []
    for u in opened:
        page, _, anchor = u.rsplit("/", 1)[1].partition("#")
        path = os.path.join(guide, page)
        if not os.path.isfile(path) or (anchor and anchor not in _anchors(path)):
            missing.append(u)
    check("every ? page and heading exists in docs/guide", not missing, missing)


def test_pdk_list():
    d = new_dialog(CURRENT, {"netlist": "", "pdk": "gpdk090", "pdk_root": "/x", "extract": {}})
    pump(limit=0.2)
    n, p = d._netlist, d._pdk
    keys = [p.name.itemData(i) for i in range(p.name.count)]
    check("PDK list: detect, then the engine folder's PDKs; a folder without devices_<pdk>.json is none",
          keys == ["", "gf180mcuD", "sky130A"], keys)
    check("a 0.5.0 PDK the engine lacks (gpdk090): back to detect", p.values()["pdk"] == "", p.values())

    p.name.currentIndex = p.name.findData("sky130A")
    wait_idle(d)
    check("sky130A chosen: the engine's layer colours", "the engine's" in p.status.text
          and p.lyp_button.enabled, text(p.status))
    real_open = pya.QFileDialog.getOpenFileName
    pya.QFileDialog.getOpenFileName = staticmethod(lambda *args: USER_LYP)     # the file chooser
    try:
        p.lyp_button.click()
    finally:
        pya.QFileDialog.getOpenFileName = real_open
    check("Layer colours…: your file wins", p.user_lyp("sky130A") == USER_LYP and "your file" in p.status.text
          and p.status.toolTip == USER_LYP, (text(p.status), p.status.toolTip))
    answer = ModalAnswer(lambda w: w.button(pya.QMessageBox.Reset).click())
    p.lyp_button.click()
    answer.stop()
    check("Layer colours… with a file set: asks, Reset goes back to the engine's", len(answer.seen) == 1
          and USER_LYP in answer.texts[0] and not p.user_lyp("sky130A") and "the engine's" in p.status.text,
          (answer.texts, text(p.status)))
    p._lyp["sky130A"] = os.path.join(TMP, "deleted.lyp")
    p.refresh()
    check("your file deleted: the next one applies", "the engine's" in p.status.text, text(p.status))
    del p._lyp["sky130A"]
    p.name.currentIndex = 0
    wait_idle(d)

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
    n.netlist.text = netlist
    n._edited()
    wait_idle(d)
    job = SCRIPT.calls[0][1] if SCRIPT.calls else {}
    got = [json.load(open(j)) for j in job.get("params", [])]
    check("parameter file found by name below the netlist, as JSON", got == [{"pl": 8e-07, "pw": 3e-06}], got)
    check("the log says where the parameters came from", "sizes.cir" in d.panel.log._text.toPlainText())
    check("no PDK knows the models: step 1 shows the engine's message",
          "no single PDK knows all models" in n.summary.text, text(n.summary))
    check("no PDK knows the models: no PDK of an earlier netlist stays", d.detected_pdk is None
          and "Detected when the netlist is read" in p.status.text, text(p.status))
    SCRIPT.read = "ok"
    d.reject()


def main():
    for test in (test_startup, test_netlist_and_pdk, test_pdk_list, test_place_log_cancel_close,
                 test_advanced_window, test_runs_window, test_setup, test_help):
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
