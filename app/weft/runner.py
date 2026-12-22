"""Running pipelines: nextflow process management, live weblog events, task inspection."""
from __future__ import annotations

import datetime
import glob
import html
import json
import os
import re
import shutil
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QTextCursor
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame,
                               QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPlainTextEdit,
                               QPushButton, QScrollArea, QSplitter, QTabWidget, QToolButton, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from .editor import CodeEditor
from .panels import dot_icon
from .theme import STATUS_COLORS, Theme, icon

ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x1b\(B")
TASK_RE = re.compile(r"^\[(?:PROCESS\s+)?([0-9a-f]{2}/[0-9a-f]{6})\]\s+(?:(Submitted|Cached) process > )?"
                     r"([A-Za-z_][\w:]*)(?:\s+\((.*)\))?\s*$")
SUMMARY_RE = re.compile(r"^\[(SUCCESS|FAILED|ERROR)\]\s*(.*)$")


def find_nextflow(settings=None) -> str:
    cand = settings.value("nextflow_path", "") if settings is not None else ""
    if cand and os.path.isfile(cand):
        return cand
    return shutil.which("nextflow") or os.path.expanduser("~/.local/bin/nextflow")


def fmt_duration(ms) -> str:
    try:
        s = float(ms) / 1000.0
    except (TypeError, ValueError):
        return ""
    if s < 60:
        return f"{s:.1f}s"
    m, s = divmod(int(s), 60)
    if m < 60:
        return f"{m}m {s}s"
    h, m = divmod(m, 60)
    return f"{h}h {m}m"


def fmt_bytes(b) -> str:
    try:
        b = float(b)
    except (TypeError, ValueError):
        return ""
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if b < 1024:
            return f"{b:.0f} {unit}" if unit == "B" else f"{b:.1f} {unit}"
        b /= 1024
    return f"{b:.1f} PB"


# ----------------------------------------------------------------------------
# weblog receiver


class WeblogServer(QObject):
    event = Signal(dict)

    def __init__(self):
        super().__init__()
        self.httpd = None
        self.thread = None

    def start(self) -> str:
        if self.httpd:
            return self.url
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                n = int(self.headers.get("Content-Length", "0") or 0)
                body = self.rfile.read(n) if n else b""
                try:
                    data = json.loads(body.decode("utf-8", "replace") or "{}")
                    owner.event.emit(data)
                except ValueError:
                    pass
                self.send_response(200)
                self.end_headers()

            def log_message(self, *a):
                pass

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}/"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        return self.url

    def stop(self):
        if self.httpd:
            self.httpd.shutdown()
            self.httpd.server_close()
            self.httpd = None


# ----------------------------------------------------------------------------
# run manager


class RunManager(QObject):
    log = Signal(str, str)  # text, kind (out|err|info|error|ok)
    taskUpdated = Signal(dict)
    stateChanged = Signal(str)  # idle|running|stopping|success|failed
    statsChanged = Signal(dict)  # process fq name -> counts
    finished = Signal(dict)

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.proc = None
        self.server = WeblogServer()
        self.server.event.connect(self._on_event, Qt.QueuedConnection)
        self.tasks = {}
        self.launch_dir = ""
        self.state = "idle"
        self.started = 0.0
        self.run_name = ""
        self.cmd = []
        self.summary = {}
        self._buf = ""
        self._stats_timer = QTimer(self, singleShot=True, interval=150)
        self._stats_timer.timeout.connect(self._emit_stats)
        self._errors = []
        self.outdir = ""
        self._trace_timer = QTimer(self, interval=2000)
        self._trace_timer.timeout.connect(self._poll_trace)

    def running(self):
        return self.proc is not None and self.proc.state() != QProcess.NotRunning

    def build_command(self, launch_dir, opts) -> list:
        nf = find_nextflow(self.settings)
        cmd = [nf, "run", "main.nf", "-ansi-log", "false"]
        if opts.get("profile"):
            cmd += ["-profile", opts["profile"]]
        if opts.get("resume"):
            cmd.append("-resume")
        if opts.get("stub"):
            cmd.append("-stub")
        if opts.get("preview"):
            cmd.append("-preview")
        if opts.get("workdir"):
            cmd += ["-work-dir", opts["workdir"]]
        if opts.get("params_file"):
            cmd += ["-params-file", opts["params_file"]]
        if opts.get("weblog", True):
            cmd += ["-with-weblog", self.server.start()]
        extra = (opts.get("extra") or "").strip()
        if extra:
            import shlex
            cmd += shlex.split(extra)
        return cmd

    def start(self, launch_dir: str, opts: dict):
        if self.running():
            return
        self.launch_dir = launch_dir
        self.tasks = {}
        self.summary = {}
        self._errors = []
        self.run_name = ""
        self.cmd = self.build_command(launch_dir, opts)
        out = opts.get("outdir") or "results"
        self.outdir = out if os.path.isabs(out) else os.path.join(launch_dir, out)
        self.proc = QProcess(self)
        self.proc.setWorkingDirectory(launch_dir)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("NXF_ANSI_LOG", "false")
        env.insert("NXF_DISABLE_CHECK_LATEST", "true")
        jh = self.settings.value("java_home", "")
        if jh:
            env.insert("JAVA_HOME", jh)
            env.insert("NXF_JAVA_HOME", jh)
        self.proc.setProcessEnvironment(env)
        self.proc.setProcessChannelMode(QProcess.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(self._done)
        self.proc.errorOccurred.connect(self._error)
        self.started = time.time()
        self.log.emit("$ " + " ".join(self.cmd) + f"\n  (in {launch_dir})\n", "info")
        self._set_state("running")
        self.proc.start(self.cmd[0], self.cmd[1:])
        self._trace_timer.start()

    def stop(self):
        if self.running():
            self._set_state("stopping")
            self.log.emit("Stopping: sending SIGTERM to nextflow (it cancels running tasks)…\n", "info")
            self.proc.terminate()
            QTimer.singleShot(15000, lambda: self.proc.kill() if self.running() else None)

    def _set_state(self, st):
        self.state = st
        self.stateChanged.emit(st)

    def _error(self, err):
        if err == QProcess.FailedToStart:
            self.log.emit(f"Could not start {self.cmd[0]}. Set the Nextflow path in Settings.\n", "error")
            self._set_state("failed")

    def _read(self):
        data = bytes(self.proc.readAllStandardOutput()).decode("utf-8", "replace")
        self._buf += data
        *lines, self._buf = self._buf.split("\n")
        for ln in lines:
            self._line(ANSI_RE.sub("", ln.rstrip("\r")))

    def _line(self, ln):
        kind = "out"
        m = TASK_RE.match(ln)
        if m:
            h, how, proc, tag = m.groups()
            t = self.tasks.get(h) or {"hash": h, "process": proc, "tag": tag or "", "status": "SUBMITTED"}
            if how == "Cached":
                t["status"] = "CACHED"
            self.tasks[h] = t
            self.taskUpdated.emit(dict(t))
            self._stats_timer.start()
        sm = SUMMARY_RE.match(ln)
        if sm:
            kind = "ok" if sm.group(1) == "SUCCESS" else "error"
            for k, v in re.findall(r"(\w+)=(\d+)", sm.group(2)):
                self.summary[k] = int(v)
        if ln.startswith(("ERROR ~", "ERROR:")) or "Error executing process" in ln or ln.startswith("Caused by"):
            kind = "error"
            self._errors.append(ln)
        elif ln.startswith(("WARN", "[WARN]")):
            kind = "warn"
        if ln.startswith("[PIPELINE]"):
            kind = "info"
        self.log.emit(ln + "\n", kind)

    def _on_event(self, data):
        ev = data.get("event", "")
        if data.get("runName"):
            self.run_name = data["runName"]
        tr = data.get("trace") or {}
        if ev.startswith("process_") and tr:
            h = tr.get("hash") or ""
            t = self.tasks.get(h, {"hash": h})
            t.update({
                "process": tr.get("process", t.get("process", "")),
                "tag": tr.get("tag") or t.get("tag", ""),
                "name": tr.get("name", ""),
                "status": tr.get("status") or {"process_submitted": "SUBMITTED", "process_started": "RUNNING",
                                               "process_completed": "COMPLETED"}.get(ev, ""),
                "exit": tr.get("exit", t.get("exit", "")),
                "duration": tr.get("duration", t.get("duration")),
                "realtime": tr.get("realtime", t.get("realtime")),
                "cpu": tr.get("%cpu", t.get("cpu")),
                "rss": tr.get("peak_rss", t.get("rss")),
                "workdir": tr.get("workdir", t.get("workdir", "")),
                "task_id": tr.get("task_id", t.get("task_id")),
                "native_id": tr.get("native_id", t.get("native_id")),
            })
            if ev == "process_completed" and str(tr.get("exit", "0")) not in ("0", "", "None", "2147483647") \
                    and t["status"] not in ("COMPLETED", "CACHED"):
                t["status"] = "FAILED"
            if tr.get("status") == "FAILED":
                t["status"] = "FAILED"
            self.tasks[h] = t
            self.taskUpdated.emit(dict(t))
            self._stats_timer.start()
        elif ev == "error":
            msg = (data.get("metadata") or {}).get("workflow", {}).get("errorMessage", "")
            if msg:
                self._errors.append(msg)

    def _poll_trace(self):
        """Merge the execution trace (covers cached tasks and tasks the weblog missed)."""
        files = [f for f in glob.glob(os.path.join(self.outdir, "pipeline_info", "execution_trace_*.txt"))
                 if os.path.getmtime(f) >= self.started - 2]
        if not files:
            return
        path = max(files, key=os.path.getmtime)
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                lines = fh.read().splitlines()
        except OSError:
            return
        if not lines:
            return
        head = lines[0].split("\t")
        changed = False
        for ln in lines[1:]:
            row = dict(zip(head, ln.split("\t")))
            h = row.get("hash", "")
            if not h:
                continue
            proc = row.get("process") or row.get("name", "").split(" (")[0]
            t = self.tasks.get(h, {"hash": h})
            new = {"process": proc, "tag": row.get("tag", t.get("tag", "")) if row.get("tag", "-") != "-" else
                   t.get("tag", ""), "status": row.get("status", t.get("status")), "exit": row.get("exit", ""),
                   "duration_s": row.get("duration"), "realtime_s": row.get("realtime"),
                   "cpu": row.get("%cpu", t.get("cpu")), "rss_s": row.get("peak_rss"),
                   "workdir": row.get("workdir") or t.get("workdir", ""), "name": row.get("name", "")}
            if any(t.get(k) != v for k, v in new.items()):
                t.update(new)
                self.tasks[h] = t
                self.taskUpdated.emit(dict(t))
                changed = True
        if changed:
            self._stats_timer.start()

    def _emit_stats(self):
        stats = {}
        for t in self.tasks.values():
            s = stats.setdefault(t.get("process", "?"), {"submitted": 0, "running": 0, "completed": 0,
                                                         "failed": 0, "cached": 0})
            st = (t.get("status") or "").upper()
            key = {"SUBMITTED": "submitted", "NEW": "submitted", "RUNNING": "running", "COMPLETED": "completed",
                   "CACHED": "cached", "FAILED": "failed", "ABORTED": "failed"}.get(st, "submitted")
            s[key] += 1
        self.statsChanged.emit(stats)

    def _done(self, code, _status):
        self._trace_timer.stop()
        self._poll_trace()
        if self._buf:
            self._line(ANSI_RE.sub("", self._buf))
            self._buf = ""
        # finalize: running tasks at the end of a failed run are aborted
        for t in self.tasks.values():
            if t.get("status") in ("RUNNING", "SUBMITTED") and code != 0:
                t["status"] = "ABORTED"
                self.taskUpdated.emit(dict(t))
        self._emit_stats()
        dur = time.time() - self.started
        ok = code == 0
        self._set_state("success" if ok else "failed")
        self.log.emit(f"\nnextflow exited with code {code} after {fmt_duration(dur * 1000)}\n",
                      "ok" if ok else "error")
        self.finished.emit({"code": code, "ok": ok, "duration": dur, "summary": dict(self.summary),
                            "errors": list(self._errors), "run_name": self.run_name,
                            "command": " ".join(self.cmd), "launch_dir": self.launch_dir,
                            "date": datetime.datetime.now().isoformat(timespec="seconds"),
                            "tasks": len(self.tasks)})
        self.proc = None

    def resolve_workdir(self, task) -> str:
        wd = task.get("workdir") or ""
        if wd and os.path.isdir(wd):
            return wd
        h = task.get("hash", "")
        if "/" in h:
            a, b = h.split("/")
            base = os.path.join(self.launch_dir or ".", "work", a)
            hits = glob.glob(os.path.join(base, b + "*"))
            if hits:
                return hits[0]
        return ""


# ----------------------------------------------------------------------------
# UI


class TaskDialog(QDialog):
    def __init__(self, task, workdir, assistant=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Task {task.get('process', '')} {task.get('tag', '')}")
        self.resize(980, 680)
        lay = QVBoxLayout(self)
        info = QLabel(f"<b>{html.escape(task.get('process', ''))}</b> ({html.escape(str(task.get('tag', '')))}) — "
                      f"status <b>{task.get('status', '')}</b>, exit {task.get('exit', '')}, "
                      f"{fmt_duration(task.get('realtime') or task.get('duration'))}<br>"
                      f"<code>{html.escape(workdir or 'work directory not found')}</code>")
        info.setTextInteractionFlags(Qt.TextSelectableByMouse)
        info.setWordWrap(True)
        lay.addWidget(info)
        tabs = QTabWidget()
        lay.addWidget(tabs)
        self.texts = {}
        for fn, lang in ((".command.sh", "bash"), (".command.err", "text"), (".command.out", "text"),
                         (".command.log", "text"), (".command.trace", "text"), (".exitcode", "text"),
                         (".command.run", "bash")):
            path = os.path.join(workdir, fn) if workdir else ""
            text = ""
            if path and os.path.isfile(path):
                try:
                    with open(path, encoding="utf-8", errors="replace") as fh:
                        text = fh.read()[-400_000:]
                except OSError as ex:
                    text = str(ex)
            else:
                text = "(not present)"
            self.texts[fn] = text
            ed = CodeEditor(lang, readonly=True)
            ed.set_text(text)
            tabs.addTab(ed, fn)
        if workdir and os.path.isdir(workdir):
            files = sorted(os.listdir(workdir))
            ed = CodeEditor("text", readonly=True)
            ed.set_text("\n".join(f for f in files))
            tabs.addTab(ed, f"files ({len(files)})")
        if task.get("status") == "FAILED" and self.texts.get(".command.err", "").strip():
            tabs.setCurrentIndex(1)
        row = QHBoxLayout()
        b = QPushButton(icon("document-open-folder", "folder"), "Open work folder")
        b.setEnabled(bool(workdir))
        b.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(workdir)))
        row.addWidget(b)
        b = QPushButton(icon("utilities-terminal"), "Terminal here")
        b.setEnabled(bool(workdir))
        b.clicked.connect(lambda: QProcess.startDetached(shutil.which("konsole") or "x-terminal-emulator",
                                                         ["--workdir", workdir] if shutil.which("konsole") else [],
                                                         workdir))
        row.addWidget(b)
        if assistant is not None:
            b = QPushButton(icon("help-about"), "Explain failure with local AI")
            b.clicked.connect(lambda: assistant.explain_failure(task, self.texts, self))
            row.addWidget(b)
        row.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.Close)
        bb.rejected.connect(self.reject)
        row.addWidget(bb)
        lay.addLayout(row)


class RunPanel(QWidget):
    runRequested = Signal(dict)
    stopRequested = Signal()
    lintRequested = Signal()
    cleanRequested = Signal()

    def __init__(self, doc, manager: RunManager, assistant=None, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.mgr = manager
        self.assistant = assistant
        self.items = {}
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        sp = QSplitter()
        lay.addWidget(sp)
        # left: settings ------------------------------------------------------------
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(4, 0, 4, 0)
        f = QFormLayout()
        lv.addLayout(f)
        self.profile = QComboBox()
        self.profile.setEditable(True)
        for p in ("test", "test,docker", "docker", "singularity", "apptainer", "conda", "mamba", "podman",
                  "test,conda", "slurm,singularity"):
            self.profile.addItem(p)
        self.profile.setToolTip("Comma separated profiles, e.g. test,docker")
        f.addRow("Profile", self.profile)
        opts = QHBoxLayout()
        self.resume = QCheckBox("Resume")
        self.resume.setToolTip("-resume: reuse cached results of unchanged tasks")
        self.stub = QCheckBox("Stub")
        self.stub.setToolTip("-stub: run stub blocks only (fast wiring test)")
        self.preview = QCheckBox("Preview")
        self.preview.setToolTip("-preview: compile and build the DAG without running tasks")
        for c in (self.resume, self.stub, self.preview):
            opts.addWidget(c)
        opts.addStretch(1)
        f.addRow("", opts)
        wrow = QHBoxLayout()
        self.workdir = QLineEdit()
        self.workdir.setPlaceholderText("work/ inside the export folder")
        b = QToolButton()
        b.setIcon(icon("document-open-folder", "folder"))
        b.clicked.connect(self._browse_work)
        wrow.addWidget(self.workdir)
        wrow.addWidget(b)
        f.addRow("Work dir", wrow)
        self.extra = QLineEdit()
        self.extra.setPlaceholderText("e.g. -with-tower -dump-channels")
        f.addRow("Extra args", self.extra)
        btns = QHBoxLayout()
        self.run_btn = QPushButton(icon("media-playback-start"), "Run")
        self.run_btn.setObjectName("primary")
        self.run_btn.clicked.connect(self._run)
        self.stop_btn = QPushButton(icon("media-playback-stop"), "Stop")
        self.stop_btn.setObjectName("danger")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(self.stopRequested.emit)
        btns.addWidget(self.run_btn)
        btns.addWidget(self.stop_btn)
        lv.addLayout(btns)
        btns2 = QHBoxLayout()
        for text, ic, fn in (("Lint", "tools-check-spelling", self.lintRequested.emit),
                             ("Report", "text-html", self._open_report),
                             ("Results", "document-open-folder", self._open_results),
                             ("Clean", "edit-clear", self.cleanRequested.emit)):
            b = QPushButton(icon(ic), text)
            b.clicked.connect(fn)
            btns2.addWidget(b)
        lv.addLayout(btns2)
        lv.addWidget(QLabel("<b>Parameters</b>"))
        self.params_area = QScrollArea()
        self.params_area.setWidgetResizable(True)
        self.params_area.setFrameShape(QFrame.NoFrame)
        lv.addWidget(self.params_area, 1)
        sp.addWidget(left)
        # right: output -----------------------------------------------------------
        right = QWidget()
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        self.status = QLabel("Idle")
        self.status.setTextFormat(Qt.RichText)
        rv.addWidget(self.status)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        rv.addWidget(self.tabs)
        self.console = QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setFont(Theme.mono)
        self.console.setMaximumBlockCount(20000)
        self.tabs.addTab(self.console, "Console")
        self.tasks = QTreeWidget()
        self.tasks.setHeaderLabels(["Status", "Process", "Tag", "Hash", "Exit", "Duration", "CPU %",
                                    "Peak RSS", "Work dir"])
        self.tasks.setRootIsDecorated(False)
        self.tasks.setSortingEnabled(True)
        self.tasks.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.tasks.itemDoubleClicked.connect(self._open_task)
        self.tabs.addTab(self.tasks, "Tasks")
        self.history = QTreeWidget()
        self.history.setHeaderLabels(["Date", "Result", "Run", "Duration", "Tasks", "Command"])
        self.history.setRootIsDecorated(False)
        self.tabs.addTab(self.history, "History")
        sp.addWidget(right)
        sp.setStretchFactor(1, 3)
        sp.setSizes([380, 900])
        self.t0 = 0
        self.clock = QTimer(self, interval=1000)
        self.clock.timeout.connect(self._tick)
        manager.log.connect(self.append)
        manager.taskUpdated.connect(self._task)
        manager.stateChanged.connect(self._state)
        manager.finished.connect(self._finished)
        doc.changed.connect(lambda o: self.rebuild_params() if o is not self else None)
        self.rebuild_params()
        self._fill_history()

    # parameters form ------------------------------------------------------------------
    def rebuild_params(self):
        sig = json.dumps([p.to_dict() for p in self.doc.project.params]) + json.dumps(self.doc.project.run_params)
        if getattr(self, "_psig", None) == sig:
            return
        self._psig = sig
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(0, 0, 0, 0)
        rp = self.doc.project.run_params
        self.param_edits = {}
        for p in self.doc.project.params:
            if p.name in ("publish_dir_mode", "trace_report_suffix"):
                continue
            cur = rp.get(p.name, "")
            if p.type == "boolean":
                c = QComboBox()
                c.addItems(["(default)", "true", "false"])
                c.setCurrentText(str(cur) if cur in ("true", "false", True, False) else "(default)")
                c.currentTextChanged.connect(lambda t, n=p.name: self._set_run_param(n, "" if t == "(default)" else t))
                widget = c
            else:
                e = QLineEdit(str(cur))
                e.setPlaceholderText(str(p.default) if str(p.default) else ("required" if p.required else ""))
                e.setToolTip(p.description)
                e.editingFinished.connect(lambda e=e, n=p.name: self._set_run_param(n, e.text()))
                widget = e
                if p.type in ("file-path", "directory-path", "file-path-pattern"):
                    row = QWidget()
                    h = QHBoxLayout(row)
                    h.setContentsMargins(0, 0, 0, 0)
                    h.addWidget(e)
                    b = QToolButton()
                    b.setIcon(icon("document-open-folder" if p.type == "directory-path" else "document-open"))
                    b.clicked.connect(lambda _c=False, e=e, n=p.name, t=p.type: self._browse_param(e, n, t))
                    h.addWidget(b)
                    widget = row
            label = p.name + (" *" if p.required else "")
            f.addRow(label, widget)
            self.param_edits[p.name] = widget
        hint = QLabel("Leave empty to use the default. With -profile test, test data is used.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        f.addRow(hint)
        self.params_area.setWidget(w)

    def _set_run_param(self, name, value):
        self.doc.mutate("Set run parameter", lambda p: p.run_params.__setitem__(name, value) if value != "" else
                        p.run_params.pop(name, None), origin=self, merge_key=("run", name))

    def _browse_param(self, edit, name, kind):
        start = edit.text() or os.path.expanduser("~")
        if kind == "directory-path":
            path = QFileDialog.getExistingDirectory(self, name, start)
        else:
            path, _ = QFileDialog.getOpenFileName(self, name, start)
        if path:
            edit.setText(path)
            self._set_run_param(name, path)

    def _browse_work(self):
        d = QFileDialog.getExistingDirectory(self, "Work directory", self.workdir.text() or os.path.expanduser("~"))
        if d:
            self.workdir.setText(d)

    def options(self) -> dict:
        return {"outdir": self._outdir(), "profile": self.profile.currentText().strip(), "resume": self.resume.isChecked(),
                "stub": self.stub.isChecked(), "preview": self.preview.isChecked(),
                "workdir": self.workdir.text().strip(), "extra": self.extra.text().strip()}

    def _run(self):
        self.runRequested.emit(self.options())

    # output ------------------------------------------------------------------------
    def clear(self):
        self.console.clear()
        self.tasks.clear()
        self.items = {}

    def append(self, text, kind="out"):
        colors = {"error": "#e5484d", "warn": "#e6a23c", "ok": "#3fb36b", "info": Theme.accent.name()}
        cur = self.console.textCursor()
        cur.movePosition(QTextCursor.End)
        if kind in colors:
            esc = html.escape(text.rstrip("\n")).replace("\n", "<br>")
            cur.insertHtml(f"<span style='color:{colors[kind]}'>{esc}</span><br>")
        else:
            cur.insertText(text, self.console.currentCharFormat())
        fmtc = self.console.currentCharFormat()
        fmtc.clearForeground()
        self.console.setCurrentCharFormat(fmtc)
        self.console.setTextCursor(cur)
        self.console.ensureCursorVisible()

    def _task(self, t):
        h = t.get("hash", "")
        it = self.items.get(h)
        if it is None:
            it = QTreeWidgetItem()
            self.tasks.addTopLevelItem(it)
            self.items[h] = it
        st = (t.get("status") or "").upper()
        color = {"COMPLETED": STATUS_COLORS["completed"], "CACHED": STATUS_COLORS["cached"],
                 "FAILED": STATUS_COLORS["failed"], "ABORTED": STATUS_COLORS["failed"],
                 "RUNNING": STATUS_COLORS["running"]}.get(st, STATUS_COLORS["submitted"])
        it.setIcon(0, dot_icon(color))
        dur = fmt_duration(t.get("realtime") or t.get("duration")) if t.get("realtime") or t.get("duration") \
            else (t.get("realtime_s") or t.get("duration_s") or "")
        rss = fmt_bytes(t.get("rss")) if t.get("rss") else (t.get("rss_s") or "")
        vals = [st.lower(), t.get("process", ""), str(t.get("tag", "") or ""), h, str(t.get("exit", "") or ""),
                dur if dur != "-" else "", str(t.get("cpu", "") or ""), rss if rss != "-" else "",
                t.get("workdir", "")]
        for i, v in enumerate(vals):
            it.setText(i, v)
        it.setData(0, Qt.UserRole, t)

    def _open_task(self, item, _c):
        t = item.data(0, Qt.UserRole) or {}
        wd = self.mgr.resolve_workdir(t)
        TaskDialog(t, wd, self.assistant, self).exec()

    def _state(self, st):
        running = st in ("running", "stopping")
        self.run_btn.setEnabled(not running)
        self.stop_btn.setEnabled(running)
        if st == "running":
            self.t0 = time.time()
            self.clock.start()
        else:
            self.clock.stop()
        self._tick()

    def _tick(self):
        st = self.mgr.state
        counts = {}
        for t in self.mgr.tasks.values():
            k = (t.get("status") or "").lower()
            counts[k] = counts.get(k, 0) + 1
        el = fmt_duration((time.time() - self.t0) * 1000) if self.t0 else ""
        color = {"running": STATUS_COLORS["running"], "success": STATUS_COLORS["completed"],
                 "failed": STATUS_COLORS["failed"], "stopping": STATUS_COLORS["submitted"]}.get(st, "#888")
        parts = " · ".join(f"{v} {k}" for k, v in sorted(counts.items()) if k)
        self.status.setText(f"<span style='color:{color}'>●</span> <b>{st.capitalize()}</b> {el}"
                            f"{(' — ' + parts) if parts else ''}")

    def _finished(self, info):
        rec = {k: info[k] for k in ("date", "ok", "code", "duration", "run_name", "command", "tasks")}
        rec["summary"] = info.get("summary", {})
        self.doc.mutate("Record run", lambda p: p.runs.append(rec), origin=self)
        self._fill_history()
        if not info["ok"] and info.get("errors"):
            self.append("\n".join(info["errors"][-6:]) + "\n", "error")

    def _fill_history(self):
        self.history.clear()
        for r in reversed(self.doc.project.runs):
            it = QTreeWidgetItem([r.get("date", ""), "success" if r.get("ok") else f"failed ({r.get('code')})",
                                  r.get("run_name", ""), fmt_duration((r.get("duration") or 0) * 1000),
                                  str(r.get("tasks", "")), r.get("command", "")])
            it.setIcon(1, dot_icon(STATUS_COLORS["completed"] if r.get("ok") else STATUS_COLORS["failed"]))
            self.history.addTopLevelItem(it)

    def _export_dir(self):
        return self.mgr.launch_dir or self.doc.default_export_dir()

    def _outdir(self):
        out = self.doc.project.run_params.get("outdir") or ("results-test" if "test" in self.profile.currentText()
                                                             else "results")
        return out if os.path.isabs(out) else os.path.join(self._export_dir(), out)

    def _open_report(self):
        files = sorted(glob.glob(os.path.join(self._outdir(), "pipeline_info", "execution_report_*.html")))
        if not files:
            QMessageBox.information(self, "Report", "No execution report yet. Run the pipeline first.")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(files[-1]))

    def _open_results(self):
        d = self._outdir()
        if not os.path.isdir(d):
            QMessageBox.information(self, "Results", f"{d} does not exist yet.")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(d))
