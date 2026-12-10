"""Set up engine: wizard with one page per step (Python, engine, native kernel, summary), log below."""
from __future__ import annotations

import os
import shlex

import pya

from alda_placer import engine, engine_setup
from alda_placer.run_panel import guarded
from alda_placer.runner import Process

_POLL_MS = 100


class SetupDialog(pya.QDialog):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.windowTitle = "ALDA Placer: set up engine"
        self.resize(720, 520)
        self._status = engine.load_status()
        self._python = engine.find_python()
        self._commands = []
        self._proc = None
        self._on_done = None
        self._temp_rust = False
        self._prebuilt = None           # wheel file name from engine.lock when one fits
        self._timer = pya.QTimer(self)
        self._timer.interval = _POLL_MS
        self._timer.timeout += self._poll

        layout = pya.QVBoxLayout(self)
        self._pages = pya.QStackedWidget(self)
        self._pages.addWidget(self._python_page())
        self._pages.addWidget(self._engine_page())
        self._pages.addWidget(self._native_page())
        self._pages.addWidget(self._summary_page())
        layout.addWidget(self._pages)
        self._log = pya.QPlainTextEdit(self)
        self._log.readOnly = True
        layout.addWidget(self._log, 1)
        buttons = pya.QHBoxLayout()
        self._skip = pya.QPushButton("Skip", self)
        self._skip.clicked += self._skip_page
        self._next = pya.QPushButton(self)
        self._next.clicked += self._run_page
        self._cancel = pya.QPushButton("Cancel", self)
        self._cancel.clicked += lambda: self.reject()   # clicked(checked): reject() takes none
        buttons.addStretch(1)
        for b in (self._skip, self._next, self._cancel):
            buttons.addWidget(b)
        layout.addLayout(buttons)
        self.rejected += self._kill
        self._show(0)

    # --- pages ----------------------------------------------------------------------------

    def _page(self, title: str):
        page = pya.QWidget(self)
        layout = pya.QVBoxLayout(page)
        head = pya.QLabel("<b>%s</b>" % title, page)
        layout.addWidget(head)
        return page, layout

    def _text(self, parent, text: str = "") -> pya.QLabel:
        label = pya.QLabel(text, parent)
        label.wordWrap = True
        return label

    def _python_page(self):
        page, layout = self._page("1 / 4  Python")
        self._python_text = self._text(page, "")
        layout.addWidget(self._python_text)
        row = pya.QHBoxLayout()
        choose = pya.QPushButton("Choose another Python…", page)
        choose.clicked += self._choose_python
        row.addWidget(choose)
        row.addStretch(1)
        layout.addLayout(row)
        layout.addStretch(1)
        self._show_python()
        return page

    def _show_python(self) -> None:
        if self._python is None:
            text = ("No Python %d.%d–%d.%d found on PATH or in the usual folders. Install one "
                    "(python.org, Homebrew, or your distribution's python3.1x package) and restart "
                    "KLayout, or choose its executable." % (engine.MIN_VERSION + engine.MAX_VERSION))
        else:
            path, (major, minor) = self._python
            text = ("Python %d.%d: %s\nThe engine gets its own environment in %s "
                    "(an existing one is replaced)." % (major, minor, path, engine.VENV))
        self._python_text.text = text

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
        self._show_python()
        self._show(0)

    def _engine_page(self):
        page, layout = self._page("2 / 4  Engine")
        lock = engine.load_lock()
        self._download = pya.QRadioButton(
            "Download the pinned engine %s from github.com/%s (~2 MB, sha256 checked) into %s"
            % (lock["tag"], lock["repo"], os.path.join(engine.ENGINES, lock["tag"])), page)
        local = pya.QRadioButton("Use a local engine folder (development: an ALDA checkout "
                                 "with WorkDir/scripts/main.py and requirements.txt)", page)
        self._download.checked = self._status.get("engine_tag", "") is not None
        local.checked = not self._download.checked
        layout.addWidget(self._download)
        layout.addWidget(local)
        layout.addWidget(self._text(page, "The engine's packages are then installed into the "
                                          "environment."))
        row = pya.QHBoxLayout()
        local_dir = self._status.get("engine_dir", "") if self._status.get("engine_tag") is None \
            else ""
        self._engine_dir = pya.QLineEdit(local_dir, page)
        browse = pya.QPushButton("Browse…", page)
        browse.clicked += self._browse
        row.addWidget(self._engine_dir, 1)
        row.addWidget(browse)
        layout.addLayout(row)
        layout.addStretch(1)
        return page

    def _native_page(self):
        page, layout = self._page("3 / 4  Native kernel (optional)")
        self._native_text = self._text(page)
        layout.addWidget(self._native_text)
        self._build = pya.QCheckBox(page)
        self._keep = pya.QCheckBox("Keep the compiler for future updates", page)
        layout.addWidget(self._build)
        layout.addWidget(self._keep)
        layout.addStretch(1)
        return page

    def _summary_page(self):
        page, layout = self._page("4 / 4  Summary")
        self._summary = self._text(page)
        layout.addWidget(self._summary)
        layout.addStretch(1)
        return page

    def _show(self, index: int) -> None:
        self._pages.setCurrentIndex(index)
        done_before = (os.path.isfile(engine.venv_python()) and "python" in self._status,
                       engine.engine_current(self._status), False, False)
        self._skip.visible = done_before[index]
        self._next.text = ("Create environment", "Install", "Continue", "Close")[index]
        self._next.enabled = not (index == 0 and self._python is None)
        self._cancel.visible = index < 3
        if index == 2:
            self._prepare_native()
        if index == 3:
            self._finish()

    def _prepare_native(self) -> None:
        engine_dir = self._status["engine_dir"]
        self._prebuilt = engine_setup.prebuilt_wheel(engine.load_lock(), self._status)
        self._build.text = ("%s the native kernel (faster; same results as Python)"
                            % ("Install" if self._prebuilt else "Build"))
        linker = None if self._prebuilt else engine_setup.linker_error()
        if self._prebuilt:
            self._temp_rust = False
            text = ("Engine %s comes with a prebuilt native kernel for %s (download < 1 MB, "
                    "sha256 checked). No compiler is needed."
                    % (self._status["engine_tag"], engine_setup.wheel_label(self._prebuilt)))
        elif not os.path.isdir(os.path.join(engine_dir, "native")):
            self._temp_rust = False
            linker = "this engine has no native/ source"
            text = "No native kernel in this engine: it runs with Python kernels."
        elif linker:
            self._temp_rust = False
            text = "Cannot build: %s\nThe engine runs with Python kernels." % linker
        elif engine_setup.path_rust_works(engine_dir):
            self._temp_rust = False
            text = "Rust found on PATH; it is used, nothing is installed."
        elif not engine_setup.temporary_rust_possible():
            self._temp_rust = False
            linker = "Rust not on PATH"
            text = ("Rust %s is not installed: install it from rustup.rs to build the native "
                    "kernels. The engine runs with Python kernels." % engine_setup.pinned_toolchain(engine_dir))
        elif os.path.isdir(engine.RUST):
            self._temp_rust = True
            text = "Rust kept from an earlier setup: %s" % engine.RUST
        else:
            self._temp_rust = True
            text = ("Rust is not installed. The build installs it into %s (~300 MB download, "
                    "~1 min); your PATH and shell files stay untouched." % engine.RUST)
        self._native_text.text = text
        self._build.enabled = not linker
        self._build.checked = not linker
        self._keep.visible = self._temp_rust
        self._keep.checked = os.path.isdir(engine.RUST)

    # --- actions --------------------------------------------------------------------------

    @guarded
    def _browse(self) -> None:
        path = pya.QFileDialog.getExistingDirectory(self, "ALDA engine folder",
                                                    self._engine_dir.text)
        if path:
            self._engine_dir.text = path

    @guarded
    def _skip_page(self) -> None:
        self._show(self._pages.currentIndex + 1)

    @guarded
    def _run_page(self) -> None:
        index = self._pages.currentIndex
        if index == 0:
            self._start(engine_setup.venv_commands(self._python[0]), self._venv_done)
        elif index == 1:
            if self._download.checked:
                tag = engine.load_lock()["tag"]
                engine_dir = os.path.join(engine.ENGINES, tag)
                commands = engine_setup.fetch_commands()
            else:
                tag = None
                engine_dir = os.path.abspath(os.path.expanduser(self._engine_dir.text.strip()))
                error = engine_setup.engine_error(engine_dir)
                if error:
                    self._append("ERROR: " + error)
                    return
                commands = []
            self._status["engine_dir"] = engine_dir
            self._status["engine_tag"] = tag
            self._status["engine_installed"] = False
            self._start(commands + engine_setup.requirements_commands(engine_dir),
                        self._engine_done)
        elif index == 2:
            if not self._build.checked:
                self._status["native"] = False
                self._show(3)
                return
            engine_dir = self._status["engine_dir"]
            if self._prebuilt:
                commands = engine_setup.prebuilt_commands(self._prebuilt)
            else:
                commands = engine_setup.native_commands(engine_dir, self._temp_rust)
            if self._temp_rust and not os.path.isdir(engine.RUST):
                commands = engine_setup.rustup_commands(engine_dir) + commands
            self._start(commands, self._native_done)
        else:
            self.accept()

    def _venv_done(self, ok: bool) -> None:
        if not ok:
            self._append("Creating the environment failed. On Debian/Ubuntu install the "
                         "python3.x-venv package of this Python, then retry.")
            return
        self._status["python"] = self._python[0]
        self._status["python_version"] = "%d.%d" % self._python[1]
        self._status["engine_installed"] = False    # new venv: the packages are gone
        engine.save_status(self._status)
        self._show(1)

    def _engine_done(self, ok: bool) -> None:
        if not ok:
            self._append("Installing the engine's packages failed (see the log above).")
            return
        self._status["engine_installed"] = True
        engine.save_status(self._status)
        self._show(2)

    def _native_done(self, ok: bool) -> None:
        self._status["native"] = ok
        if not ok:
            self._append("Native kernel %s failed: the engine runs with Python kernels."
                         % ("install" if self._prebuilt else "build"))
        if self._temp_rust and not self._keep.checked:
            engine_setup.remove_rust()
        self._show(3)

    def _finish(self) -> None:
        if self._prebuilt and self._status.get("native"):
            rust = "prebuilt, no compiler used"
        elif not self._temp_rust:
            rust = "Rust from PATH" if self._status.get("native") else "no compiler used"
        elif os.path.isdir(engine.RUST):
            rust = "compiler kept in %s" % engine.RUST
        else:
            rust = "compiler removed"
        self._status["rust_kept"] = os.path.isdir(engine.RUST)
        engine.save_status(self._status)
        self._summary.text = (
            "Python %s: %s\nEngine: %s\nKernels: %s (%s)\nStatus file: %s" % (
                self._status.get("python_version", "?"), engine.VENV,
                self._status.get("engine_dir", "?"),
                "native" if self._status.get("native") else "Python", rust,
                os.path.join(engine.HOME, "engine.json")))

    # --- command queue --------------------------------------------------------------------

    def _start(self, commands, on_done) -> None:
        self._commands = list(commands)
        self._on_done = on_done
        self._next.enabled = False
        self._skip.enabled = False
        self._start_next()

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
        self._next.enabled = True
        self._skip.enabled = True
        self._on_done(ok)

    @guarded
    def _kill(self) -> None:
        self._timer.stop()
        if self._proc is not None:
            self._proc.cancel()
            self._proc = None

    def _append(self, text: str) -> None:
        self._log.appendPlainText(text)
