"""Engine setup: one page, one Install button. Opens by itself from the placer window when the
engine is missing or this plugin pins another engine release (engine.lock), so a user sees it
once per engine release. Steps run one after another: Python environment (kept when it is still
the chosen Python), engine download and packages, native kernel (optional; a failure there only
means Python kernels). Choices (another Python, a local engine folder, a temporary Rust) are under
Options; the log is folded away."""
from __future__ import annotations

import os
import shlex

import pya

from alda_placer import engine, engine_setup
from alda_placer.run_panel import HelpButton, LogWindow, fold_button, guarded, wrapping_label
from alda_placer.runner import Process

_POLL_MS = 100
_LOG = os.path.join(engine.HOME, "setup.log")


class SetupDialog(pya.QDialog):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.windowTitle = "ALDA Placer: engine"
        self.resize(620, 300)
        self._status = engine.load_status()
        self._lock = engine.load_lock()
        self._python = engine.find_python()
        self._steps = []                # (title, commands, on_done) still to run
        self._commands = []
        self._proc = None
        self._on_done = None
        self._temp_rust = False
        self._rust_before = os.path.isdir(engine.RUST)
        self._timer = pya.QTimer(self)
        self._timer.interval = _POLL_MS
        self._timer.timeout += self._poll

        layout = pya.QVBoxLayout(self)
        head = wrapping_label(self._headline(), self)
        head.textFormat = pya.Qt.RichText
        layout.addWidget(head)
        self._plan = wrapping_label("", self)
        layout.addWidget(self._plan)

        self._options = pya.QWidget(self)
        opt = pya.QVBoxLayout(self._options)
        opt.setContentsMargins(12, 0, 0, 0)
        choose = pya.QPushButton("Use another Python…", self._options)
        choose.autoDefault = False
        choose.clicked += self._choose_python
        row = pya.QHBoxLayout()
        row.addWidget(choose)
        row.addStretch(1)
        opt.addLayout(row)
        self._download = pya.QRadioButton("Download the engine release %s (recommended)" % self._lock["tag"],
                                          self._options)
        self._local = pya.QRadioButton("Use a local engine folder (development checkout):", self._options)
        self._download.checked = self._status.get("engine_tag", "") is not None
        self._local.checked = not self._download.checked
        self._download.toggled += self._option_changed
        opt.addWidget(self._download)
        opt.addWidget(self._local)
        row = pya.QHBoxLayout()
        local_dir = self._status.get("engine_dir", "") if self._status.get("engine_tag", "") is None else ""
        self._engine_dir = pya.QLineEdit(local_dir, self._options)
        self._engine_dir.textChanged += self._option_changed
        self._browse_btn = pya.QPushButton("Browse…", self._options)
        self._browse_btn.autoDefault = False
        self._browse_btn.clicked += self._browse
        row.addWidget(self._engine_dir, 1)
        row.addWidget(self._browse_btn)
        opt.addLayout(row)
        self._native = pya.QCheckBox("Install the native kernel (faster, same results)", self._options)
        self._native.checked = True
        self._native.toggled += self._option_changed
        opt.addWidget(self._native)
        self._allow_rust = pya.QCheckBox("Without a prebuilt kernel: build it with a temporary Rust "
                                         "(~300 MB download, removed afterwards)", self._options)
        self._allow_rust.checked = self._rust_before
        self._allow_rust.toggled += self._option_changed
        opt.addWidget(self._allow_rust)
        self._fold = fold_button(self, "Options", self._options, self._fold_options)

        self._phase = wrapping_label("", self)
        self._bar = pya.QProgressBar(self)
        self._bar.setRange(0, 0)
        self._bar.visible = False
        self._log = LogWindow(self, "ALDA Placer: engine setup log")
        if os.path.isfile(_LOG):
            self._log.set_file(_LOG)        # the last setup's log, until Install starts a new one
        self._log_button = pya.QPushButton("Log…", self)
        self._log_button.autoDefault = False
        self._log_button.clicked += self._show_log

        row = pya.QHBoxLayout()
        row.addWidget(self._fold)
        row.addStretch(1)
        row.addWidget(self._log_button)
        self.help_button = HelpButton("setup", self)
        row.addWidget(self.help_button)
        layout.addLayout(row)
        layout.addWidget(self._options)
        layout.addWidget(self._phase)
        layout.addWidget(self._bar)

        buttons = pya.QHBoxLayout()
        buttons.addStretch(1)
        self._later = pya.QPushButton("Later" if not self._ready() else "Close", self)
        self._later.autoDefault = False
        self._later.clicked += lambda: self.reject()   # clicked(checked): reject() takes none
        self._install = pya.QPushButton(self)
        self._install.default = True
        self._install.clicked += self._install_clicked
        buttons.addWidget(self._later)
        buttons.addWidget(self._install)
        layout.addLayout(buttons)
        self.rejected += self._kill
        self.finished += self._closed
        self._install.text = "Reinstall" if self._ready() else "Install"
        self._show_plan()

    # --- texts ----------------------------------------------------------------------------

    def _ready(self) -> bool:
        return engine.engine_current(self._status) and os.path.isfile(engine.venv_python())

    def _headline(self) -> str:
        tag, installed = self._lock["tag"], self._status.get("engine_tag")
        if self._ready():
            what = "release %s" % installed if installed else "local folder %s" % self._status.get("engine_dir")
            return ("<b>The engine is installed and up to date</b> (%s, %s kernels).<br>"
                    "Reinstall only to repair it or to change the options." % (
                        what, "native" if self._status.get("native") else "Python"))
        if self._status.get("engine_installed") and installed:
            return ("<b>A new engine release: %s</b> (installed: %s).<br>This plugin version needs it; "
                    "install it to continue." % (tag, installed))
        return ("<b>ALDA Placer needs its placement engine.</b><br>Install it once; this window comes "
                "back only when a plugin update brings a new engine release.")

    @guarded
    def _option_changed(self, _on) -> None:
        self._show_plan()

    def _show_plan(self) -> None:
        lines = []
        if self._python is None:
            lines.append("⚠ No Python %d.%d–%d.%d found. Install one (python.org, Homebrew, or your "
                         "distribution's python3.1x package) and restart KLayout, or choose it under "
                         "Options." % (engine.MIN_VERSION + engine.MAX_VERSION))
        else:
            path, ver = self._python
            lines.append("• Python %d.%d (%s): its own environment in %s" % (ver + (path, engine.VENV)))
        if self._download.checked:
            lines.append("• Engine %s: download (~2 MB, checked) and its packages (~600 MB, a few minutes)"
                         % self._lock["tag"])
        else:
            lines.append("• Engine from %s and its packages" % (self._engine_dir.text.strip() or "(choose a folder)"))
        wheel = self._wheel()
        if not self._native.checked:
            lines.append("• Native kernel: skipped (Python kernels)")
        elif wheel:
            lines.append("• Native kernel: prebuilt for %s (< 1 MB, no compiler)" % engine_setup.wheel_label(wheel))
        else:
            lines.append("• Native kernel: built if Rust is available%s, else Python kernels"
                         % (" (temporary Rust allowed)" if self._allow_rust.checked else ""))
        self._plan.text = "\n".join(lines)
        self._install.enabled = self._python is not None and self._proc is None
        self._allow_rust.visible = self._native.checked and not wheel
        self._engine_dir.enabled = self._local.checked
        self._browse_btn.enabled = self._local.checked

    def _wheel(self):
        tag = self._lock["tag"] if self._download.checked else None
        return engine_setup.prebuilt_wheel(self._lock, {"engine_tag": tag})

    @guarded
    def _fold_options(self, _on) -> None:
        w = self.width
        self.adjustSize()
        if self.width < w:
            self.resize(w, self.height)

    @guarded
    def _show_log(self) -> None:
        self._log.popup()

    # --- choices --------------------------------------------------------------------------

    @guarded
    def _choose_python(self) -> None:
        path = pya.QFileDialog.getOpenFileName(self, "Python %d.%d–%d.%d executable"
                                               % (engine.MIN_VERSION + engine.MAX_VERSION), "/", "")
        if not path:
            return
        ver = engine.python_version(path)
        if ver is None or not engine.MIN_VERSION <= ver <= engine.MAX_VERSION:
            pya.QMessageBox.warning(self, "ALDA Placer", "%s is %s, not Python %d.%d–%d.%d." % (
                path, "Python %d.%d" % ver if ver else "no Python", *(engine.MIN_VERSION + engine.MAX_VERSION)))
            return
        self._python = (path, ver)
        self._show_plan()

    @guarded
    def _browse(self) -> None:
        path = pya.QFileDialog.getExistingDirectory(self, "ALDA engine folder", self._engine_dir.text)
        if path:
            self._engine_dir.text = path
            self._show_plan()

    # --- install --------------------------------------------------------------------------

    @guarded
    def _install_clicked(self) -> None:
        if self._download.checked:
            tag = self._lock["tag"]
            engine_dir = os.path.join(engine.ENGINES, tag)
            fetch = engine_setup.fetch_commands()
        else:
            tag = None
            engine_dir = os.path.abspath(os.path.expanduser(self._engine_dir.text.strip()))
            error = engine_setup.engine_error(engine_dir)
            if error:
                self._fail(error)
                return
            fetch = []
        python = self._python[0]
        steps = []
        if not (os.path.isfile(engine.venv_python()) and self._status.get("python") == python):
            steps.append(("Creating the Python environment", lambda: engine_setup.venv_commands(python),
                          self._venv_done))
        steps.append(("Installing the engine and its packages",
                      lambda: fetch + engine_setup.requirements_commands(engine_dir), self._engine_done))
        if self._native.checked:
            steps.append(("Installing the native kernel", self._native_commands, self._native_done))
        else:
            self._status["native"] = False
        self._status.update(engine_dir=engine_dir, engine_tag=tag, engine_installed=False)
        self._steps = steps
        self._total = len(steps)
        self._log.clear()
        self._log.set_file(_LOG, "w")
        self._install.enabled = False
        self._options.enabled = False
        self._bar.visible = True
        self._next_step()

    def _next_step(self) -> None:
        if not self._steps:
            self._finish()
            return
        title, commands, on_done = self._steps.pop(0)
        self._phase.text = "Step %d of %d: %s…" % (self._total - len(self._steps), self._total, title)
        commands = commands()
        if not commands:                    # native kernel: nothing to install here
            on_done(None)
            return
        self._commands, self._on_done = list(commands), on_done
        self._start_next()

    def _native_commands(self) -> list:
        """What the native step runs; [] (Python kernels) when no kernel can be had. The reason
        goes to the log."""
        engine_dir = self._status["engine_dir"]
        wheel = engine_setup.prebuilt_wheel(self._lock, self._status)
        self._temp_rust = False
        if wheel:
            return engine_setup.prebuilt_commands(wheel)
        if not os.path.isdir(os.path.join(engine_dir, "native")):
            self._append("No native kernel in this engine: Python kernels.")
            return []
        linker = engine_setup.linker_error()
        if linker:
            self._append("Native kernel not built: %s" % linker)
            return []
        if engine_setup.path_rust_works(engine_dir):
            return engine_setup.native_commands(engine_dir, False)
        if self._allow_rust.checked and engine_setup.temporary_rust_possible():
            self._temp_rust = True
            commands = engine_setup.native_commands(engine_dir, True)
            if not os.path.isdir(engine.RUST):
                commands = engine_setup.rustup_commands(engine_dir) + commands
            return commands
        self._append("Native kernel not built: no prebuilt one for this computer and no Rust "
                     "(allow a temporary Rust under Options). Python kernels are used.")
        return []

    def _venv_done(self, ok: bool) -> None:
        if not ok:
            self._fail("Creating the Python environment failed. On Debian/Ubuntu install the "
                       "python3.x-venv package of this Python, then retry.")
            return
        self._status["python"] = self._python[0]
        self._status["python_version"] = "%d.%d" % self._python[1]
        engine.save_status(self._status)
        self._next_step()

    def _engine_done(self, ok: bool) -> None:
        if not ok:
            self._fail("Installing the engine failed. Check the internet "
                       "connection, then retry.")
            return
        self._status["engine_installed"] = True
        self._status["native"] = False      # until the native step has installed this engine's kernel
        engine.save_status(self._status)
        self._next_step()

    def _native_done(self, ok) -> None:
        """ok None: nothing was installed (no kernel to be had); never fatal."""
        self._status["native"] = bool(ok)
        if ok is False:
            self._append("The native kernel failed: the engine runs with Python kernels.")
        if self._temp_rust and not self._rust_before:
            engine_setup.remove_rust()
        self._next_step()

    def _finish(self) -> None:
        self._status["rust_kept"] = os.path.isdir(engine.RUST)
        engine.save_status(self._status)
        self.accept()                       # back to the placer; Engine… there shows the details

    def _fail(self, text: str) -> None:
        self._bar.visible = False
        self._phase.text = "⚠ %s\nDetails: open Log… (file: %s)" % (text, os.path.basename(_LOG))
        self._phase.toolTip = _LOG
        self._phase.styleSheet = "color: #d9822b;"
        self._append("ERROR: " + text)
        self._install.enabled = self._python is not None
        self._install.text = "Retry"
        self._options.enabled = True

    # --- command queue --------------------------------------------------------------------

    def _start_next(self) -> None:
        argv, env, cwd = self._commands.pop(0)
        self._append("$ " + " ".join(shlex.quote(a) for a in argv))
        try:
            self._proc = Process(argv, cwd=cwd, env=env)
        except OSError as e:
            self._append("ERROR: %s" % e)
            self._end(False)
            return
        self._timer.start()

    @guarded
    def _poll(self) -> None:
        for line in self._proc.lines():
            self._append(line)
        code = self._proc.returncode()
        if code is None:
            return
        self._timer.stop()
        self._proc = None
        if code != 0:
            self._append("exit code %d" % code)
            self._end(False)
        elif self._commands:
            self._start_next()
        else:
            self._end(True)

    def _end(self, ok: bool) -> None:
        on_done, self._on_done = self._on_done, None
        on_done(ok)

    @guarded
    def _kill(self) -> None:
        self._timer.stop()
        if self._proc is not None:
            self._proc.cancel()
            self._proc = None
        if self._temp_rust and not self._rust_before:   # cancelled while building: no 300 MB left
            engine_setup.remove_rust()

    @guarded
    def _closed(self, _result) -> None:
        self._log.close_file()
        self._log.hide()

    def _append(self, text: str) -> None:
        self._log.append(text)
