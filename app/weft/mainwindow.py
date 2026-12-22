"""Main window: canvases, docks, menus, actions."""
from __future__ import annotations

import json
import os
import re
import shutil

from PySide6.QtCore import QByteArray, QPointF, QProcess, QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QGuiApplication, QKeySequence
from PySide6.QtWidgets import (QApplication, QDockWidget, QFileDialog, QInputDialog, QLabel, QMainWindow, QMenu,
                               QMessageBox, QTabBar, QTabWidget, QToolBar)

from . import __version__, actions, codegen, library
from .assistant import Assistant
from .canvas import Canvas, auto_layout
from .dialogs import ContainerLookupDialog, NewProjectDialog, SettingsDialog
from .document import Document
from .graph import FACTORIES, OPERATORS, input_ports, output_ports
from .inspector import Inspector
from .model import Param, Project
from .nfparse import load_nfcore_module, parse_processes
from .panels import CodePanel, LibraryPanel, PipelinePanel, ProblemsPanel
from .runner import RunManager, RunPanel, find_nextflow
from .theme import icon
from .validate import Problem, validate

FILTER = "Weft project (*.weft);;All files (*)"


class MainWindow(QMainWindow):
    def __init__(self, path: str | None = None):
        super().__init__()
        self.settings = QSettings("weft", "weft")
        self.doc = Document()
        self.setWindowTitle("Weft")
        self.resize(1600, 980)
        self.problems = []
        self.files = {}
        self._clip_internal = ""
        self.canvases = {}  # wf_id -> Canvas
        self.assistant = Assistant(self.doc, self.settings, self)
        self.runs = RunManager(self.settings, self)
        self._build_ui()
        self._build_actions()
        self._restore_state()
        self.doc.changed.connect(self._on_changed)
        self.doc.pathChanged.connect(lambda _p: self._update_title())
        self.doc.undo.cleanChanged.connect(lambda _c: self._update_title())
        self.runs.statsChanged.connect(self._on_stats)
        self.runs.stateChanged.connect(self._on_run_state)
        self._refresh_timer = QTimer(self, singleShot=True, interval=120)
        self._refresh_timer.timeout.connect(self._refresh_views)
        self._gen_timer = QTimer(self, singleShot=True, interval=450)
        self._gen_timer.timeout.connect(self._regenerate)
        self._autosave = QTimer(self)
        self._autosave.timeout.connect(self._autosave_now)
        self._apply_settings()
        self.stats = {}
        if path and os.path.exists(path):
            QTimer.singleShot(0, lambda: self.open_path(path))
        else:
            from .examples import EXAMPLES
            QTimer.singleShot(0, lambda: self._load_project(EXAMPLES["Starter: reads → FastQC"](), ""))
        QTimer.singleShot(400, self._probe_nextflow)

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        self.tabs.tabCloseRequested.connect(self._close_tab)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.setCentralWidget(self.tabs)
        self.setDockOptions(QMainWindow.AnimatedDocks | QMainWindow.AllowTabbedDocks | QMainWindow.AllowNestedDocks)

        self.library = LibraryPanel(self.doc, self.settings)
        self.library.addRequested.connect(self._add_from_library)
        self.library.editModule.connect(self._edit_module)
        self.library.deleteModule.connect(self._delete_module)
        self.library.duplicateModule.connect(self._duplicate_module)
        self.library.downloadNfcore.connect(self._download_nfcore)
        self.library.newSubworkflow.connect(self._new_subworkflow)
        self.library.openWorkflow.connect(self.open_workflow)
        self.library.deleteWorkflow.connect(self._delete_workflow)
        self.library.importNf.connect(self._import_processes)
        self.d_library = self._dock("Library", self.library, Qt.LeftDockWidgetArea, "library")

        self.inspector = Inspector(self.doc)
        self.inspector.openWorkflow.connect(self.open_workflow)
        self.inspector.requestContainerLookup.connect(self._container_lookup)
        self.inspector.requestAssistant.connect(self.assistant.module_action)
        self.inspector.requestNewParam.connect(self._declare_param)
        self.inspector.statusMessage.connect(lambda m: self.statusBar().showMessage(m, 6000))
        self.d_inspector = self._dock("Inspector", self.inspector, Qt.RightDockWidgetArea, "inspector")

        self.pipeline = PipelinePanel(self.doc)
        self.d_pipeline = self._dock("Pipeline", self.pipeline, Qt.RightDockWidgetArea, "pipeline")
        self.tabifyDockWidget(self.d_inspector, self.d_pipeline)
        self.d_inspector.raise_()

        self.run_panel = RunPanel(self.doc, self.runs, self.assistant)
        self.run_panel.runRequested.connect(self.run_pipeline)
        self.run_panel.stopRequested.connect(self.runs.stop)
        self.run_panel.lintRequested.connect(self.lint)
        self.run_panel.cleanRequested.connect(self._clean_work)
        self.d_run = self._dock("Run", self.run_panel, Qt.BottomDockWidgetArea, "run")

        self.problems_panel = ProblemsPanel()
        self.problems_panel.activated.connect(self._goto_problem)
        self.d_problems = self._dock("Problems", self.problems_panel, Qt.BottomDockWidgetArea, "problems")

        self.code_panel = CodePanel()
        self.code_panel.exportRequested.connect(self.export_pipeline)
        self.d_code = self._dock("Code", self.code_panel, Qt.BottomDockWidgetArea, "code")
        self.tabifyDockWidget(self.d_run, self.d_problems)
        self.tabifyDockWidget(self.d_problems, self.d_code)
        self.d_code.raise_()
        self.resizeDocks([self.d_library], [270], Qt.Horizontal)
        self.resizeDocks([self.d_inspector], [440], Qt.Horizontal)
        self.resizeDocks([self.d_code], [300], Qt.Vertical)

        sb = self.statusBar()
        self.sb_problems = QLabel("")
        self.sb_nf = QLabel("")
        self.sb_run = QLabel("")
        sb.addPermanentWidget(self.sb_run)
        sb.addPermanentWidget(self.sb_problems)
        sb.addPermanentWidget(self.sb_nf)

    def _dock(self, title, widget, area, name):
        d = QDockWidget(title, self)
        d.setObjectName(name)
        d.setWidget(widget)
        d.setFeatures(QDockWidget.DockWidgetMovable | QDockWidget.DockWidgetFloatable |
                      QDockWidget.DockWidgetClosable)
        self.addDockWidget(area, d)
        return d

    def _act(self, text, slot, shortcut=None, ic=None, tip=None, menu=None, toolbar=None):
        a = QAction(icon(ic) if ic else icon(""), text, self)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        if tip:
            a.setToolTip(tip)
            a.setStatusTip(tip)
        a.triggered.connect(slot)
        if menu is not None:
            menu.addAction(a)
        if toolbar is not None:
            toolbar.addAction(a)
        self.addAction(a)
        return a

    def _build_actions(self):
        mb = self.menuBar()
        tb = QToolBar("Main")
        tb.setObjectName("toolbar")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.addToolBar(tb)
        m = mb.addMenu("&File")
        self._act("&New pipeline…", self.new_project, "Ctrl+N", "document-new", menu=m, toolbar=tb)
        self._act("&Open…", self.open_dialog, "Ctrl+O", "document-open", menu=m, toolbar=tb)
        self.recent_menu = m.addMenu(icon("document-open-recent"), "Open &recent")
        self._fill_recent()
        self._act("&Save", self.save, "Ctrl+S", "document-save", menu=m, toolbar=tb)
        self._act("Save &as…", self.save_as, "Ctrl+Shift+S", "document-save-as", menu=m)
        m.addSeparator()
        self._act("&Import Nextflow pipeline (main.nf)…", self.import_pipeline, None, "document-import", menu=m,
                  tip="Convert an existing DSL2 pipeline into a visual project")
        self._act("Import &processes from .nf file…", self._import_processes, None, "document-import", menu=m)
        self._act("&Export pipeline…", self.export_pipeline, "Ctrl+E", "document-export", menu=m, toolbar=tb,
                  tip="Write the Nextflow pipeline files")
        self._act("Open export &folder", self._open_export_folder, None, "document-open-folder", menu=m)
        m.addSeparator()
        self._act("Settings…", self.settings_dialog, "Ctrl+,", "configure", menu=m)
        m.addSeparator()
        self._act("&Quit", self.close, "Ctrl+Q", "application-exit", menu=m)

        tb.addSeparator()
        m = mb.addMenu("&Edit")
        ua = self.doc.undo.createUndoAction(self, "&Undo")
        ua.setShortcut(QKeySequence.Undo)
        ua.setIcon(icon("edit-undo"))
        ra = self.doc.undo.createRedoAction(self, "&Redo")
        ra.setShortcut(QKeySequence.Redo)
        ra.setIcon(icon("edit-redo"))
        m.addAction(ua)
        m.addAction(ra)
        tb.addAction(ua)
        tb.addAction(ra)
        m.addSeparator()
        self._act("Cu&t", self.cut, "Ctrl+X", "edit-cut", menu=m)
        self._act("&Copy", self.copy, "Ctrl+C", "edit-copy", menu=m)
        self._act("&Paste", self.paste, "Ctrl+V", "edit-paste", menu=m)
        self._act("&Duplicate", self.duplicate, "Ctrl+D", "edit-duplicate", menu=m)
        self._act("Select &all", self.select_all, "Ctrl+A", "edit-select-all", menu=m)
        m.addSeparator()
        self._act("Extract selection to &subworkflow…", self.extract_selection, "Ctrl+G", "object-group", menu=m)

        tb.addSeparator()
        m = mb.addMenu("&View")
        self._act("&Fit to window", lambda: self.canvas() and self.canvas().fit(), "Ctrl+0", "zoom-fit-best",
                  menu=m, toolbar=tb)
        self._act("Zoom &in", lambda: self.canvas() and self.canvas().zoom(1.2), "Ctrl++", "zoom-in", menu=m)
        self._act("Zoom &out", lambda: self.canvas() and self.canvas().zoom(1 / 1.2), "Ctrl+-", "zoom-out", menu=m)
        self._act("&Auto layout", self.auto_layout, "Ctrl+L", "distribute-graph-directed", menu=m, toolbar=tb,
                  tip="Arrange nodes left to right by data flow")
        m.addSeparator()
        for d in (self.d_library, self.d_inspector, self.d_pipeline, self.d_run, self.d_problems, self.d_code):
            m.addAction(d.toggleViewAction())
        self._act("Reset layout", self._reset_layout, None, "view-restore", menu=m)

        tb.addSeparator()
        m = mb.addMenu("&Pipeline")
        self._act("New &subworkflow", self._new_subworkflow, None, "list-add", menu=m)
        self._act("&Validate", self._validate_now, "Ctrl+Shift+V", "dialog-ok-apply", menu=m)
        self._act("nextflow &lint", self.lint, "Ctrl+Shift+L", "tools-check-spelling", menu=m, toolbar=tb,
                  tip="Export and check the generated code with nextflow lint")
        self._act("Pipeline &settings", lambda: (self.d_pipeline.show(), self.d_pipeline.raise_()), None,
                  "configure", menu=m)
        self._act("Download / update nf-core modules", self._download_nfcore, None, "download", menu=m)

        tb.addSeparator()
        m = mb.addMenu("&Run")
        self.a_stub = self._act("Stub &test (-profile test -stub)", self.stub_test, "Ctrl+F5", "run-build",
                                menu=m, toolbar=tb, tip="Fast wiring test with bundled test data, no containers")
        self.a_run = self._act("&Run", lambda: self.run_pipeline(self.run_panel.options()), "F5",
                               "media-playback-start", menu=m, toolbar=tb)
        self.a_stop = self._act("&Stop", self.runs.stop, "Shift+F5", "media-playback-stop", menu=m, toolbar=tb)
        self.a_stop.setEnabled(False)
        self._act("&Clean work directory…", self._clean_work, None, "edit-clear", menu=m)

        m = mb.addMenu("&Help")
        self._act("User &manual", lambda: self.open_doc("manual"), "F1", "help-contents", menu=m)
        self._act("&Tutorial: build a bacterial genome pipeline", lambda: self.open_doc("tutorial"), None,
                  "help-contents", menu=m)
        self._act("Quick guide", self._help, None, "help-hint", menu=m)
        m.addSeparator()
        self._act("Nextflow documentation", lambda: QDesktopServices.openUrl(QUrl("https://www.nextflow.io/docs/latest/")),
                  None, "help-browser", menu=m)
        self._act("nf-core modules", lambda: QDesktopServices.openUrl(QUrl("https://nf-co.re/modules")), None,
                  "help-browser", menu=m)
        self._act("About Weft", self._about, None, "help-about", menu=m)

    # ------------------------------------------------------------- canvases
    def canvas(self) -> Canvas | None:
        w = self.tabs.currentWidget()
        return w if isinstance(w, Canvas) else None

    def current_wf(self):
        c = self.canvas()
        if c is None:
            return self.doc.project.entry_wf
        return self.doc.project.workflows.get(c.wf_id) or self.doc.project.entry_wf

    def _make_canvas(self, wf_id):
        c = Canvas()
        c.wf_id = wf_id
        c.snap = self.settings.value("snap", "true") in ("true", True)
        c.selectionChangedNodes.connect(lambda ids, c=c: self._selection(c, ids))
        c.reconnectRequested.connect(lambda old, s, sp, d, dp, c=c: self._connect(c.wf_id, old, s, sp, d, dp))
        c.disconnectRequested.connect(lambda ids, c=c: self._mutate_wf(c.wf_id, "Disconnect",
                                                                       lambda p, wf: actions.delete(p, wf, [], ids)))
        c.deleteRequested.connect(lambda n, e, c=c: self._mutate_wf(c.wf_id, "Delete",
                                                                    lambda p, wf: actions.delete(p, wf, n, e)))
        c.nodesMoved.connect(lambda moved, c=c: self._moved(c, moved))
        c.nodeActivated.connect(lambda nid, c=c: self._activate_node(c.wf_id, nid))
        c.dropRequested.connect(lambda payload, pos, c=c: self._add_node(c.wf_id, payload, pos))
        c.contextRequested.connect(lambda nid, eid, gp, sp, c=c: self._context(c, nid, eid, gp, sp))
        c.quickAddRequested.connect(lambda nid, port, out, gp, sp, c=c: self._quick_add(c, nid, port, out, gp, sp))
        self.canvases[wf_id] = c
        return c

    def open_workflow(self, wf_id):
        wf = self.doc.project.workflows.get(wf_id)
        if not wf:
            return
        c = self.canvases.get(wf_id)
        if c is None or self.tabs.indexOf(c) < 0:
            c = self._make_canvas(wf_id)
            c.rebuild(self.doc.project, wf)
            idx = self.tabs.addTab(c, icon("code-function" if not wf.entry else "go-home"),
                                   "main" if wf.entry else wf.name)
            if wf.entry:
                self.tabs.tabBar().setTabButton(idx, self.tabs.tabBar().ButtonPosition.RightSide, None)
            QTimer.singleShot(0, c.fit)
        self.tabs.setCurrentWidget(c)
        self._apply_overlays()

    def _close_tab(self, idx):
        w = self.tabs.widget(idx)
        if isinstance(w, Canvas):
            wf = self.doc.project.workflows.get(w.wf_id)
            if wf and wf.entry:
                return
            self.canvases.pop(w.wf_id, None)
        self.tabs.removeTab(idx)

    def _tab_changed(self, _idx):
        c = self.canvas()
        if c:
            wf = self.doc.project.workflows.get(c.wf_id)
            if wf:
                c.rebuild(self.doc.project, wf)
                self._apply_overlays()
            self.inspector.show_selection(c.wf_id, c.selected_node_ids())

    def _selection(self, canvas, ids):
        if canvas is self.canvas():
            self.inspector.show_selection(canvas.wf_id, ids)
            if ids:
                self.d_inspector.raise_()

    # ------------------------------------------------------------- project lifecycle
    def _load_project(self, project: Project, path: str):
        for i in reversed(range(self.tabs.count())):
            self.tabs.removeTab(i)
        self.canvases.clear()
        self.doc.replace_project(project, path)
        self.open_workflow(project.entry)
        self.inspector.show_selection(project.entry, [])
        self._regenerate()
        self._update_title()
        if path:
            self._add_recent(path)

    def new_project(self):
        if not self._maybe_save():
            return
        dlg = NewProjectDialog(self)
        if dlg.exec():
            self._load_project(dlg.build(), "")

    def open_dialog(self):
        if not self._maybe_save():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open project", self._last_dir(), FILTER)
        if path:
            self.open_path(path)

    def open_path(self, path):
        try:
            if path.endswith(".nf"):
                self._import_main(path)
                return
            proj = Project.load(path)
        except Exception as ex:  # noqa: BLE001 - show any load error
            QMessageBox.critical(self, "Open", f"Could not open {path}:\n{ex}")
            return
        self._load_project(proj, path)
        self.statusBar().showMessage(f"Opened {path}", 4000)

    def save(self):
        if not self.doc.path:
            return self.save_as()
        try:
            self.doc.save()
        except OSError as ex:
            QMessageBox.critical(self, "Save", str(ex))
            return False
        self._add_recent(self.doc.path)
        self.statusBar().showMessage(f"Saved {self.doc.path}", 3000)
        return True

    def save_as(self):
        start = os.path.join(self._last_dir(), self.doc.project.name.replace("/", "-") + ".weft")
        path, _ = QFileDialog.getSaveFileName(self, "Save project", start, FILTER)
        if not path:
            return False
        try:
            self.doc.save(path)
        except OSError as ex:
            QMessageBox.critical(self, "Save", str(ex))
            return False
        self._add_recent(self.doc.path)
        return True

    def _maybe_save(self):
        if not self.doc.dirty:
            return True
        r = QMessageBox.question(self, "Unsaved changes", "Save changes to the current pipeline?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if r == QMessageBox.Save:
            return bool(self.save())
        return r == QMessageBox.Discard

    def closeEvent(self, e):
        if self.runs.running():
            r = QMessageBox.question(self, "Pipeline running", "A pipeline is running. Stop it and quit?")
            if r != QMessageBox.Yes:
                e.ignore()
                return
            self.runs.stop()
        if not self._maybe_save():
            e.ignore()
            return
        self.settings.setValue("geometry", self.saveGeometry())
        self.settings.setValue("state", self.saveState(1))
        self.runs.server.stop()
        e.accept()

    def _update_title(self):
        try:
            self.doc.dirty
        except RuntimeError:
            return
        name = os.path.basename(self.doc.path) if self.doc.path else "untitled"
        self.setWindowTitle(f"{self.doc.project.name} — {name}{' *' if self.doc.dirty else ''} — Weft")

    def _last_dir(self):
        return self.settings.value("last_dir", os.path.expanduser("~"))

    def _add_recent(self, path):
        path = os.path.abspath(path)
        rec = [p for p in (self.settings.value("recent", []) or []) if p != path]
        rec.insert(0, path)
        self.settings.setValue("recent", rec[:12])
        self.settings.setValue("last_dir", os.path.dirname(path))
        self._fill_recent()

    def _fill_recent(self):
        self.recent_menu.clear()
        rec = self.settings.value("recent", []) or []
        if isinstance(rec, str):
            rec = [rec]
        for p in rec:
            if os.path.exists(p):
                self.recent_menu.addAction(p, lambda p=p: self._maybe_save() and self.open_path(p))
        if not self.recent_menu.actions():
            a = self.recent_menu.addAction("(none)")
            a.setEnabled(False)

    def _restore_state(self):
        g = self.settings.value("geometry")
        if isinstance(g, QByteArray):
            self.restoreGeometry(g)
        s = self.settings.value("state")
        if isinstance(s, QByteArray):
            self.restoreState(s, 1)
        self._default_state = None
        QTimer.singleShot(0, self._hide_stale_tabbars)

    def _reset_layout(self):
        for d, area in ((self.d_library, Qt.LeftDockWidgetArea), (self.d_inspector, Qt.RightDockWidgetArea),
                        (self.d_pipeline, Qt.RightDockWidgetArea), (self.d_run, Qt.BottomDockWidgetArea),
                        (self.d_problems, Qt.BottomDockWidgetArea), (self.d_code, Qt.BottomDockWidgetArea)):
            d.setFloating(False)
            self.addDockWidget(area, d)
            d.show()
        self.tabifyDockWidget(self.d_inspector, self.d_pipeline)
        self.tabifyDockWidget(self.d_run, self.d_problems)
        self.tabifyDockWidget(self.d_problems, self.d_code)
        self.d_inspector.raise_()
        self.d_code.raise_()
        QTimer.singleShot(0, self._hide_stale_tabbars)

    def _hide_stale_tabbars(self):
        """Qt can leave tab bars from earlier dock groupings visible (ghost tabs). A live bar sits
        directly under the visible dock of its group; hide any other main-window tab bar."""
        docks = [d for d in self.findChildren(QDockWidget) if d.isVisible() and not d.isFloating()]
        for tb in self.findChildren(QTabBar):
            if tb.parent() is not self or not tb.isVisible():
                continue
            g = tb.geometry()
            live = any(abs(d.geometry().bottom() - g.top()) <= 4 and d.geometry().left() <= g.center().x()
                       <= d.geometry().right() for d in docks)
            if not live:
                tb.hide()

    def _apply_settings(self):
        mins = int(self.settings.value("autosave_min", 2) or 0)
        if mins > 0:
            self._autosave.start(mins * 60_000)
        else:
            self._autosave.stop()
        for c in self.canvases.values():
            c.snap = self.settings.value("snap", "true") in ("true", True)

    def _autosave_now(self):
        if self.doc.dirty and self.doc.path:
            try:
                self.doc.project.save(self.doc.path + ".autosave")
            except OSError:
                pass

    def settings_dialog(self):
        if SettingsDialog(self.settings, self).exec():
            self._apply_settings()
            self.library.reload_nfcore()
            self._probe_nextflow()

    # ------------------------------------------------------------- change propagation
    def _on_changed(self, origin):
        self._origin = origin
        self._refresh_timer.start()
        self._gen_timer.start()
        self._update_title()

    def _refresh_views(self):
        p = self.doc.project
        origin = getattr(self, "_origin", None)
        # drop canvases of deleted workflows
        for wid in list(self.canvases):
            if wid not in p.workflows:
                c = self.canvases.pop(wid)
                idx = self.tabs.indexOf(c)
                if idx >= 0:
                    self.tabs.removeTab(idx)
        for wid, c in self.canvases.items():
            idx = self.tabs.indexOf(c)
            wf = p.workflows[wid]
            if idx >= 0:
                self.tabs.setTabText(idx, "main" if wf.entry else wf.name)
            if c is origin:
                continue
            if c is self.canvas():
                c.rebuild(p, wf)
        self.problems = validate(p)
        self.problems_panel.set_problems(self.problems)
        self._apply_overlays()
        ne = sum(1 for x in self.problems if x.severity == "error")
        nw = sum(1 for x in self.problems if x.severity == "warning")
        self.sb_problems.setText(f"<span style='color:#e5484d'>●</span> {ne}  "
                                 f"<span style='color:#e6a23c'>●</span> {nw}")
        self.sb_problems.setToolTip(f"{ne} errors, {nw} warnings — see the Problems panel")

    def _apply_overlays(self):
        c = self.canvas()
        if not c:
            return
        by_node = {}
        for pr in self.problems:
            if pr.wf_id == c.wf_id and pr.node_id:
                by_node.setdefault(pr.node_id, []).append((pr.severity, pr.message))
            elif pr.module_id and pr.severity != "info":
                for wf, n in self.doc.project.module_usage(pr.module_id):
                    if wf.id == c.wf_id:
                        by_node.setdefault(n.id, []).append((pr.severity, pr.message))
        c.set_problems(by_node)
        warn_edges = set()
        for pr in self.problems:
            if pr.wf_id == c.wf_id and pr.message.startswith("Shape mismatch") and pr.node_id:
                wf = self.doc.project.workflows.get(c.wf_id)
                if wf:
                    for e in wf.edges_into(pr.node_id):
                        port = pr.message.split("→")[-1].split(":")[0].strip()
                        if e.dst_port == port:
                            warn_edges.add(e.id)
        c.set_edge_warnings(warn_edges)
        if self.stats:
            wf = self.doc.project.workflows.get(c.wf_id)
            if wf:
                c.set_status(self._status_map(wf))

    def _regenerate(self):
        try:
            self.files = codegen.generate(self.doc.project, include_project_copy=False)
        except Exception as ex:  # noqa: BLE001 - keep the UI alive and show the problem
            self.files = {"ERROR.txt": f"Code generation failed: {ex!r}"}
        self.code_panel.set_files(self.files)

    # ------------------------------------------------------------- editing
    def _mutate_wf(self, wf_id, text, fn, origin=None):
        def wrap(p):
            wf = p.workflows.get(wf_id)
            if wf is not None:
                fn(p, wf)
        return self.doc.mutate(text, wrap, origin=origin)

    def _connect(self, wf_id, old, s, sp, d, dp):
        res = {}

        def fn(p, wf):
            res["r"] = actions.connect(p, wf, old, s, sp, d, dp)
        self._mutate_wf(wf_id, "Connect", fn)
        if res.get("r") == "cycle":
            self.statusBar().showMessage("That connection would create a cycle", 5000)

    def _moved(self, canvas, moved):
        def fn(p, wf):
            for nid, (x, y) in moved.items():
                if nid in wf.nodes:
                    wf.nodes[nid].x, wf.nodes[nid].y = x, y
        self._mutate_wf(canvas.wf_id, "Move", fn, origin=canvas)

    def _nfcore_loader(self, rel):
        return load_nfcore_module(self.library.nfcore_root(), rel)

    def _add_node(self, wf_id, payload, pos: QPointF, connect_from=None):
        t = payload.get("type")
        if t == "new_subworkflow":
            return self._new_subworkflow()
        if t == "nfcore_download":
            return self._download_nfcore()
        if t == "import_nf":
            return self._import_processes()
        if t == "subworkflow" and payload.get("id") == wf_id:
            self.statusBar().showMessage("A subworkflow cannot call itself", 4000)
            return None
        created = {}

        def fn(p, wf):
            try:
                n = actions.make_node(p, wf, payload, pos.x() - 118, pos.y() - 30, self._nfcore_loader)
            except ValueError as ex:
                created["err"] = str(ex)
                return
            created["id"] = n.id
            if connect_from:
                src_id, port, from_output = connect_from
                if from_output:
                    ins = input_ports(p, wf, n)
                    if ins:
                        actions.connect(p, wf, "", src_id, port, n.id, ins[0].key)
                else:
                    outs = output_ports(p, wf, n)
                    if outs:
                        actions.connect(p, wf, "", n.id, outs[0].key, src_id, port)
        self._mutate_wf(wf_id, "Add node", fn)
        if created.get("err"):
            QMessageBox.warning(self, "Add", created["err"])
            return None
        nid = created.get("id")
        c = self.canvases.get(wf_id)
        if c and nid:
            wf = self.doc.project.workflows[wf_id]
            c.rebuild(self.doc.project, wf)
            c.select_nodes([nid])
        return nid

    def _add_from_library(self, payload):
        c = self.canvas()
        if not c:
            return
        pos = c.visible_center()
        self._add_node(c.wf_id, payload, pos)

    def _activate_node(self, wf_id, nid):
        wf = self.doc.project.workflows.get(wf_id)
        n = wf.nodes.get(nid) if wf else None
        if n and n.kind == "subworkflow" and n.props.get("workflow") in self.doc.project.workflows:
            self.open_workflow(n.props["workflow"])
        else:
            self.d_inspector.show()
            self.d_inspector.raise_()

    def selected(self):
        c = self.canvas()
        return (c, c.selected_node_ids()) if c else (None, [])

    def copy(self):
        w = QApplication.focusWidget()
        if not isinstance(w, Canvas):
            if hasattr(w, "copy"):
                w.copy()
            return
        c, ids = self.selected()
        if not ids:
            return
        data = actions.copy_nodes(self.doc.project, self.current_wf(), ids)
        QGuiApplication.clipboard().setText(data)
        self.statusBar().showMessage(f"Copied {len(ids)} node(s)", 2000)

    def cut(self):
        w = QApplication.focusWidget()
        if not isinstance(w, Canvas):
            if hasattr(w, "cut"):
                w.cut()
            return
        c, ids = self.selected()
        if ids:
            self.copy()
            self._mutate_wf(c.wf_id, "Cut", lambda p, wf: actions.delete(p, wf, ids, []))

    def paste(self, pos=None):
        w = QApplication.focusWidget()
        if not isinstance(w, Canvas) and pos is None:
            if hasattr(w, "paste"):
                w.paste()
            return
        c = self.canvas()
        if not c:
            return
        data = QGuiApplication.clipboard().text()
        res = {}

        def fn(p, wf):
            if pos is not None:
                res["ids"] = actions.paste_nodes(p, wf, data, pos.x(), pos.y())
            else:
                res["ids"] = actions.paste_nodes(p, wf, data)
        self._mutate_wf(c.wf_id, "Paste", fn)
        if res.get("ids"):
            c.rebuild(self.doc.project, self.current_wf())
            c.select_nodes(res["ids"])

    def duplicate(self):
        c, ids = self.selected()
        if not ids:
            return
        data = actions.copy_nodes(self.doc.project, self.current_wf(), ids)
        res = {}

        def fn(p, wf):
            res["ids"] = actions.paste_nodes(p, wf, data, offset=40)
        self._mutate_wf(c.wf_id, "Duplicate", fn)
        c.rebuild(self.doc.project, self.current_wf())
        c.select_nodes(res.get("ids", []))

    def select_all(self):
        w = QApplication.focusWidget()
        c = self.canvas()
        if isinstance(w, Canvas) and c:
            c.select_nodes(list(c.nodes))
        elif hasattr(w, "selectAll"):
            w.selectAll()

    def auto_layout(self):
        c = self.canvas()
        if not c:
            return
        wf = self.current_wf()
        heights = {nid: it.h for nid, it in c.nodes.items()}

        def fn(p, w):
            pos = auto_layout(p, w, heights)
            for nid, (x, y) in pos.items():
                w.nodes[nid].x, w.nodes[nid].y = x, y
        self._mutate_wf(wf.id, "Auto layout", fn)
        c.rebuild(self.doc.project, self.current_wf())
        QTimer.singleShot(0, c.fit)

    def extract_selection(self):
        c, ids = self.selected()
        if len(ids) < 1:
            self.statusBar().showMessage("Select the nodes to extract first", 4000)
            return
        name, ok = QInputDialog.getText(self, "Extract subworkflow", "Name of the new subworkflow:",
                                        text="MY_SUBWORKFLOW")
        if not ok or not name.strip():
            return
        res = {}

        def fn(p, wf):
            res["sub"] = actions.extract_subworkflow(p, wf, ids, name)
            if res["sub"]:
                pos = auto_layout(p, res["sub"])
                for nid, (x, y) in pos.items():
                    res["sub"].nodes[nid].x, res["sub"].nodes[nid].y = x, y
        self._mutate_wf(c.wf_id, "Extract subworkflow", fn)
        if res.get("sub"):
            self.statusBar().showMessage(f"Created subworkflow {res['sub'].name}", 5000)

    def _new_subworkflow(self):
        name, ok = QInputDialog.getText(self, "New subworkflow", "Name:", text="NEW_SUBWORKFLOW")
        if not ok or not name.strip():
            return
        res = {}
        self.doc.mutate("New subworkflow", lambda p: res.__setitem__("w", actions.new_subworkflow(p, name)))
        if res.get("w"):
            self.open_workflow(res["w"].id)

    def _delete_workflow(self, wid):
        p = self.doc.project
        wf = p.workflows.get(wid)
        if not wf or wf.entry:
            return
        uses = [(w, n) for w in p.workflows.values() for n in w.nodes.values()
                if n.kind == "subworkflow" and n.props.get("workflow") == wid]
        msg = f"Delete subworkflow {wf.name}?"
        if uses:
            msg += f"\nIt is called {len(uses)} time(s); those calls will be removed."
        if QMessageBox.question(self, "Delete subworkflow", msg) != QMessageBox.Yes:
            return

        def fn(pr):
            pr.workflows.pop(wid, None)
            for w in pr.workflows.values():
                for n in [n for n in w.nodes.values() if n.kind == "subworkflow" and n.props.get("workflow") == wid]:
                    w.remove_node(n.id)
        self.doc.mutate("Delete subworkflow", fn)

    def _edit_module(self, mid):
        self.inspector.show_module(mid)
        self.d_inspector.show()
        self.d_inspector.raise_()

    def _delete_module(self, mid):
        p = self.doc.project
        m = p.modules.get(mid)
        if not m:
            return
        uses = p.module_usage(mid)
        msg = f"Delete module {m.name}?"
        if uses:
            msg += f"\nIt is used by {len(uses)} call(s); they will be removed too."
        if QMessageBox.question(self, "Delete module", msg) != QMessageBox.Yes:
            return

        def fn(pr):
            for wf, n in pr.module_usage(mid):
                wf.remove_node(n.id)
            pr.modules.pop(mid, None)
        self.doc.mutate("Delete module", fn)

    def _duplicate_module(self, mid):
        import copy as _copy
        from .model import new_id

        def fn(pr):
            m = _copy.deepcopy(pr.modules[mid])
            m.id = new_id("m")
            base = m.name + "_COPY"
            name = base
            k = 2
            while pr.module_by_name(name):
                name = f"{base}{k}"
                k += 1
            m.name = name
            m.source = "local"
            m.files = {}
            pr.modules[m.id] = m
        self.doc.mutate("Duplicate module", fn)

    def _declare_param(self, name):
        self.doc.mutate(f"Declare params.{name}",
                        lambda p: p.params.append(Param(name, "file-path" if any(
                            x in name for x in ("fasta", "file", "db", "bed", "gtf", "gff", "path")) else "string",
                                                        "", "", group="Pipeline options")) if not p.param(name) else None)
        self.statusBar().showMessage(f"Declared params.{name} (edit it in Pipeline › Parameters)", 5000)

    def _container_lookup(self, mid):
        m = self.doc.project.modules.get(mid)
        if not m:
            return
        guess = (m.tools[0]["name"] if m.tools else m.name.split("_")[0]).lower()
        dlg = ContainerLookupDialog(guess, self)
        if dlg.exec() and dlg.result:
            r = dlg.result

            def fn(p):
                mm = p.modules[mid]
                for k, v in r.items():
                    setattr(mm, k, v)
            self.doc.mutate("Set container", fn)

    # ------------------------------------------------------------- context menus
    def _add_menu(self, menu, on_pick, filter_shape=None):
        mc = menu.addMenu(icon("list-add"), "Channel")
        for k, v in FACTORIES.items():
            mc.addAction(v["label"], lambda k=k: on_pick({"type": "source", "factory": k}))
        mo = menu.addMenu("Operator")
        common = ["map", "filter", "collect", "mix", "join", "groupTuple", "combine", "branch", "flatten", "view"]
        for op in common:
            mo.addAction(op, lambda op=op: on_pick({"type": "operator", "op": op}))
        mo.addSeparator()
        cats = {}
        for o in OPERATORS.values():
            cats.setdefault(o.category, []).append(o.name)
        for cat in sorted(cats):
            sm = mo.addMenu(cat)
            for name in sorted(cats[cat]):
                sm.addAction(name, lambda n=name: on_pick({"type": "operator", "op": n}))
        mp = menu.addMenu("Process")
        p = self.doc.project
        if p.modules:
            for m in sorted(p.modules.values(), key=lambda m: m.name):
                mp.addAction(m.name, lambda mid=m.id: on_pick({"type": "module", "id": mid}))
            mp.addSeparator()
        for cat, names in sorted(library.categories().items()):
            sm = mp.addMenu(cat)
            for n in sorted(names):
                sm.addAction(n, lambda n=n: on_pick({"type": "template", "name": n}))
        subs = [w for w in p.subworkflows()]
        if subs:
            ms = menu.addMenu("Subworkflow")
            for w in subs:
                ms.addAction(w.name, lambda wid=w.id: on_pick({"type": "subworkflow", "id": wid}))
        mi = menu.addMenu("Workflow I/O")
        for kind, text in (("take", "Take"), ("emit", "Emit"), ("publish", "Publish"), ("code", "Groovy code")):
            mi.addAction(text, lambda k=kind: on_pick({"type": k}))

    def _context(self, canvas, nid, eid, gpos, spos):
        m = QMenu(self)
        wf_id = canvas.wf_id
        if eid:
            m.addAction(icon("edit-delete"), "Delete connection",
                        lambda: self._mutate_wf(wf_id, "Delete connection",
                                                lambda p, wf: actions.delete(p, wf, [], [eid])))
            ins = m.addMenu(icon("list-add"), "Insert operator")
            for op in ("map", "filter", "view", "collect", "flatten", "groupTuple", "unique", "first",
                       "ifEmpty", "dump"):
                ins.addAction(op, lambda op=op: self._insert_operator(wf_id, eid, op, spos))
        elif nid:
            ids = canvas.selected_node_ids() or [nid]
            wf = self.doc.project.workflows[wf_id]
            n = wf.nodes.get(nid)
            if n and n.kind == "subworkflow":
                m.addAction(icon("document-open"), "Open subworkflow", lambda: self.open_workflow(n.props["workflow"]))
            if n and n.kind == "process":
                m.addAction(icon("document-edit"), "Edit module", lambda: self._edit_module(n.props["module"]))
                m.addAction(icon("edit-find"), "Find container…", lambda: self._container_lookup(n.props["module"]))
                m.addAction(icon("text-x-script"), "Show generated module",
                            lambda: self._show_module_code(n.props["module"]))
            m.addSeparator()
            m.addAction(icon("edit-copy"), "Copy", self.copy)
            m.addAction(icon("edit-duplicate"), "Duplicate", self.duplicate)
            m.addAction(icon("object-group"), "Extract to subworkflow…", self.extract_selection)
            m.addAction(icon("network-disconnect", "edit-clear"), "Disconnect all",
                        lambda: self._mutate_wf(wf_id, "Disconnect", lambda p, w: setattr(
                            w, "edges", [e for e in w.edges if e.src not in ids and e.dst not in ids])))
            if len(ids) > 1:
                al = m.addMenu("Align")
                al.addAction("Left", lambda: self._align(wf_id, ids, "left"))
                al.addAction("Top", lambda: self._align(wf_id, ids, "top"))
                al.addAction("Distribute vertically", lambda: self._align(wf_id, ids, "vdist"))
            m.addSeparator()
            m.addAction(icon("edit-delete"), "Delete",
                        lambda: self._mutate_wf(wf_id, "Delete", lambda p, w: actions.delete(p, w, ids, [])))
        else:
            self._add_menu(m, lambda payload: self._add_node(wf_id, payload, spos))
            m.addSeparator()
            a = m.addAction(icon("edit-paste"), "Paste here", lambda: self.paste(spos))
            a.setEnabled(QGuiApplication.clipboard().text().startswith('{"weft_clipboard"'))
            m.addAction(icon("distribute-graph-directed"), "Auto layout", self.auto_layout)
            m.addAction(icon("zoom-fit-best"), "Fit to window", canvas.fit)
        m.exec(gpos)

    def _quick_add(self, canvas, nid, port, from_output, gpos, spos):
        m = QMenu(self)
        m.addSection("Add connected node")
        self._add_menu(m, lambda payload: self._add_node(canvas.wf_id, payload, spos,
                                                         connect_from=(nid, port, from_output)))
        m.exec(gpos)

    def _insert_operator(self, wf_id, eid, op, spos):
        def fn(p, wf):
            e = next((x for x in wf.edges if x.id == eid), None)
            if not e:
                return
            n = actions.make_node(p, wf, {"type": "operator", "op": op}, spos.x() - 118, spos.y() - 30)
            wf.edges.remove(e)
            actions.connect(p, wf, "", e.src, e.src_port, n.id, "in")
            actions.connect(p, wf, "", n.id, "out", e.dst, e.dst_port)
        self._mutate_wf(wf_id, f"Insert {op}", fn)

    def _align(self, wf_id, ids, how):
        def fn(p, wf):
            nodes = [wf.nodes[i] for i in ids if i in wf.nodes]
            if how == "left":
                x = min(n.x for n in nodes)
                for n in nodes:
                    n.x = x
            elif how == "top":
                y = min(n.y for n in nodes)
                for n in nodes:
                    n.y = y
            else:
                nodes.sort(key=lambda n: n.y)
                y = nodes[0].y
                c = self.canvases.get(wf_id)
                for n in nodes:
                    n.y = y
                    h = c.nodes[n.id].h if c and n.id in c.nodes else 100
                    y += h + 40
        self._mutate_wf(wf_id, "Align", fn)

    def _show_module_code(self, mid):
        m = self.doc.project.modules.get(mid)
        if m:
            self.d_code.show()
            self.d_code.raise_()
            self.code_panel.show_file(f"{m.module_dir()}/main.nf")

    # ------------------------------------------------------------- problems
    def _goto_problem(self, pr):
        if pr is None:
            return
        if pr.wf_id and pr.wf_id in self.doc.project.workflows:
            self.open_workflow(pr.wf_id)
            c = self.canvases.get(pr.wf_id)
            if c and pr.node_id:
                c.select_nodes([pr.node_id], center=True)
        elif pr.module_id:
            self._edit_module(pr.module_id)
        elif pr.where == "parameters":
            self.d_pipeline.show()
            self.d_pipeline.raise_()
            self.pipeline.tabs.setCurrentIndex(1)
        m = re.match(r"^(.+?):(\d+)", pr.where or "")
        if m and m.group(1) in self.files:
            self.d_code.show()
            self.d_code.raise_()
            self.code_panel.show_file(m.group(1), int(m.group(2)))

    def _validate_now(self):
        self._refresh_views()
        self.d_problems.show()
        self.d_problems.raise_()
        ne = sum(1 for x in self.problems if x.severity == "error")
        self.statusBar().showMessage("No errors" if not ne else f"{ne} error(s)", 4000)

    # ------------------------------------------------------------- export / lint / run
    def _do_export(self, outdir=None, quiet=False):
        outdir = outdir or self.doc.default_export_dir()
        try:
            written = codegen.export(self.doc.project, outdir)
        except Exception as ex:  # noqa: BLE001
            QMessageBox.critical(self, "Export", f"Export failed:\n{ex}")
            return None
        if not quiet:
            self.statusBar().showMessage(f"Exported {len(written)} files to {outdir}", 6000)
        return outdir

    def export_pipeline(self):
        start = self.doc.default_export_dir()
        d = QFileDialog.getExistingDirectory(self, "Export pipeline to folder", os.path.dirname(start) or start)
        if not d:
            return
        if os.path.basename(d) != self.doc.project.name.split("/")[-1] and os.listdir(d) and \
                not os.path.isfile(os.path.join(d, ".weft", "manifest.json")):
            d = os.path.join(d, self.doc.project.name.split("/")[-1])
        out = self._do_export(d)
        if out:
            self.doc.mutate("Set export folder", lambda p: setattr(p, "export_dir", out))
            r = QMessageBox.information(self, "Exported", f"Pipeline written to\n{out}",
                                        QMessageBox.Open | QMessageBox.Ok)
            if r == QMessageBox.Open:
                QDesktopServices.openUrl(QUrl.fromLocalFile(out))

    def _open_export_folder(self):
        d = self.doc.default_export_dir()
        if not os.path.isdir(d):
            d = self._do_export()
        if d:
            QDesktopServices.openUrl(QUrl.fromLocalFile(d))

    def lint(self):
        out = self._do_export(quiet=True)
        if not out:
            return
        nf = find_nextflow(self.settings)
        self._lint_proc = QProcess(self)
        self._lint_proc.setWorkingDirectory(out)
        self.statusBar().showMessage("Running nextflow lint…")
        self._lint_proc.finished.connect(lambda code, _s: self._lint_done(out))
        self._lint_proc.start(nf, ["lint", "-o", "json", "."])

    def _lint_done(self, out):
        raw = bytes(self._lint_proc.readAllStandardOutput()).decode("utf-8", "replace")
        err = bytes(self._lint_proc.readAllStandardError()).decode("utf-8", "replace")
        i = raw.find("{")
        try:
            data = json.loads(raw[i:]) if i >= 0 else {}
        except ValueError:
            data = {}
        lint = []
        for sev, key in (("error", "errors"), ("warning", "warnings")):
            for e in data.get(key, []):
                fn = e.get("filename", "")
                lint.append(Problem(sev, f"nextflow lint: {e.get('message', '')}",
                                    where=f"{fn}:{e.get('startLine', 0)}"))
        self.problems_panel.set_lint(lint)
        s = data.get("summary", {})
        if data:
            msg = f"nextflow lint: {s.get('errors', 0)} errors, {s.get('warnings', 0)} warnings"
        else:
            msg = "nextflow lint failed: " + (err or raw)[:200]
        self.statusBar().showMessage(msg, 8000)
        self.run_panel.append(msg + "\n", "ok" if data and not s.get("errors") else "error")
        self.d_problems.show()
        self.d_problems.raise_()

    def stub_test(self):
        opts = self.run_panel.options()
        opts.update(profile="test", stub=True, preview=False)
        opts["outdir"] = self.doc.project.run_params.get("outdir") or "results-test"
        self.run_pipeline(opts)

    def run_pipeline(self, opts):
        if self.runs.running():
            return
        errs = [x for x in validate(self.doc.project) if x.severity == "error"]
        if errs:
            r = QMessageBox.question(self, "Problems found", f"The pipeline has {len(errs)} error(s):\n\n" +
                                     "\n".join("• " + x.message for x in errs[:8]) + "\n\nRun anyway?")
            if r != QMessageBox.Yes:
                self.d_problems.show()
                self.d_problems.raise_()
                return
        out = self._do_export(quiet=True)
        if not out:
            return
        params = {}
        for p in self.doc.project.params:
            v = self.doc.project.run_params.get(p.name, "")
            if v in ("", None):
                continue
            if p.type == "integer":
                try:
                    v = int(v)
                except ValueError:
                    pass
            elif p.type == "number":
                try:
                    v = float(v)
                except ValueError:
                    pass
            elif p.type == "boolean":
                v = str(v).lower() == "true"
            params[p.name] = v
        if "test" in (opts.get("profile") or "").split(","):
            params.pop("input", None)  # the test profile supplies bundled data
        pf = ""
        if params:
            pf = os.path.join(out, ".weft", "run-params.json")
            with open(pf, "w") as fh:
                json.dump(params, fh, indent=2)
        opts = dict(opts)
        opts["params_file"] = pf
        if not opts.get("outdir"):
            opts["outdir"] = self.doc.project.run_params.get("outdir") or (
                "results-test" if "test" in (opts.get("profile") or "").split(",") else "results")
        self.stats = {}
        self.run_panel.clear()
        self.d_run.show()
        self.d_run.raise_()
        self.runs.start(out, opts)

    def _on_run_state(self, st):
        running = st in ("running", "stopping")
        self.a_run.setEnabled(not running)
        self.a_stub.setEnabled(not running)
        self.a_stop.setEnabled(running)
        self.sb_run.setText({"running": "▶ running", "stopping": "■ stopping", "success": "✓ last run succeeded",
                             "failed": "✗ last run failed"}.get(st, ""))

    def _on_stats(self, stats):
        self.stats = stats
        c = self.canvas()
        if c:
            wf = self.doc.project.workflows.get(c.wf_id)
            if wf:
                c.set_status(self._status_map(wf))

    def _status_map(self, wf):
        p = self.doc.project
        callers = {n.props.get("alias") or wf.name for w in p.workflows.values() for n in w.nodes.values()
                   if n.kind == "subworkflow" and n.props.get("workflow") == wf.id}
        res = {}

        def add(nid, s):
            agg = res.setdefault(nid, {"submitted": 0, "running": 0, "completed": 0, "failed": 0, "cached": 0})
            for k, v in s.items():
                agg[k] = agg.get(k, 0) + v

        for n in wf.nodes.values():
            if n.kind == "process":
                mod = p.modules.get(n.props.get("module"))
                alias = n.props.get("alias") or (mod.name if mod else "")
                for fq, s in self.stats.items():
                    parts = fq.split(":")
                    if parts[-1] != alias:
                        continue
                    if wf.entry and len(parts) != 1:
                        continue
                    if not wf.entry and (len(parts) < 2 or parts[-2] not in callers):
                        continue
                    add(n.id, s)
            elif n.kind == "subworkflow":
                alias = n.props.get("alias") or ""
                for fq, s in self.stats.items():
                    parts = fq.split(":")
                    if len(parts) < 2:
                        continue
                    if (wf.entry and parts[0] == alias) or (not wf.entry and alias in parts[:-1]):
                        add(n.id, s)
        return res

    def _clean_work(self):
        out = self.doc.default_export_dir()
        if not os.path.isdir(os.path.join(out, "work")):
            QMessageBox.information(self, "Clean", "No work directory to clean.")
            return
        if QMessageBox.question(self, "Clean work directory",
                                f"Run 'nextflow clean -f' in\n{out}?\nThis deletes cached task results "
                                "(-resume will start over).") != QMessageBox.Yes:
            return
        proc = QProcess(self)
        proc.setWorkingDirectory(out)
        proc.setProcessChannelMode(QProcess.MergedChannels)
        proc.readyReadStandardOutput.connect(lambda: self.run_panel.append(
            bytes(proc.readAllStandardOutput()).decode("utf-8", "replace")))
        proc.finished.connect(lambda c, _s: self.statusBar().showMessage(f"nextflow clean finished ({c})", 5000))
        proc.start(find_nextflow(self.settings), ["clean", "-f"])
        self._clean_proc = proc

    # ------------------------------------------------------------- import
    def import_pipeline(self):
        if not self._maybe_save():
            return
        path, _ = QFileDialog.getOpenFileName(self, "Import Nextflow pipeline", self._last_dir(),
                                              "Nextflow (*.nf);;All files (*)")
        if path:
            self._import_main(path)

    def _import_main(self, path):
        from .importer import import_pipeline
        try:
            proj, warnings = import_pipeline(path)
        except Exception as ex:  # noqa: BLE001
            QMessageBox.critical(self, "Import", f"Import failed:\n{ex!r}")
            return
        self._load_project(proj, "")
        n_nodes = sum(len(w.nodes) for w in proj.workflows.values())
        msg = (f"Imported {len(proj.modules)} modules, {len(proj.workflows) - 1} subworkflows and "
               f"{n_nodes} nodes from {path}.\nStatements that could not be mapped to nodes are kept as Groovy "
               f"code nodes.")
        if warnings:
            msg += "\n\nWarnings:\n" + "\n".join("• " + w for w in warnings[:15])
        QMessageBox.information(self, "Import", msg)

    def _import_processes(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import processes", self._last_dir(),
                                              "Nextflow (*.nf);;All files (*)")
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as fh:
                procs = parse_processes(fh.read())
        except (OSError, UnicodeDecodeError) as ex:
            QMessageBox.warning(self, "Import", str(ex))
            return
        if not procs:
            QMessageBox.information(self, "Import", "No process definitions found.")
            return

        def fn(p):
            for m in procs:
                m.category = "Imported"
                p.add_module(m)
        self.doc.mutate("Import processes", fn)
        self.statusBar().showMessage(f"Imported {len(procs)} process(es): " + ", ".join(m.name for m in procs), 6000)

    def _download_nfcore(self):
        root = self.library.nfcore_root()
        git = shutil.which("git")
        if not git:
            QMessageBox.warning(self, "nf-core", "git is not installed.")
            return
        if os.path.isdir(os.path.join(root, ".git")):
            args = ["-C", root, "pull", "--ff-only", "--depth", "1"]
            what = "Updating"
        else:
            os.makedirs(os.path.dirname(root), exist_ok=True)
            if QMessageBox.question(self, "nf-core modules",
                                    f"Download the nf-core/modules repository (~100 MB, shallow clone) to\n{root}?"
                                    ) != QMessageBox.Yes:
                return
            args = ["clone", "--depth", "1", "https://github.com/nf-core/modules.git", root]
            what = "Downloading"
        self.statusBar().showMessage(f"{what} nf-core modules…")
        proc = QProcess(self)
        proc.setProcessChannelMode(QProcess.MergedChannels)

        def done(code, _s):
            self.statusBar().showMessage("nf-core modules ready" if code == 0 else
                                         f"git failed: {bytes(proc.readAll()).decode()[-300:]}", 8000)
            self.library.reload_nfcore()
        proc.finished.connect(done)
        proc.start(git, args)
        self._git_proc = proc

    # ------------------------------------------------------------- misc
    def _probe_nextflow(self):
        nf = find_nextflow(self.settings)
        if not nf or not os.path.exists(nf):
            self.sb_nf.setText("<span style='color:#e5484d'>nextflow not found</span>")
            return
        proc = QProcess(self)

        def done(_c, _s):
            out = bytes(proc.readAllStandardOutput()).decode("utf-8", "replace")
            m = re.search(r"version\s+([\d.]+)", out)
            self.sb_nf.setText(f"Nextflow {m.group(1)}" if m else "Nextflow ?")
        proc.finished.connect(done)
        proc.start(nf, ["-version"])
        self._probe = proc

    def open_doc(self, key: str, heading: str | None = None):
        from .docs import DocViewer
        if getattr(self, "_doc_viewer", None) is None:
            self._doc_viewer = DocViewer(self)
            self._doc_viewer.setWindowFlag(Qt.WindowType.Window)
        self._doc_viewer.show_doc(key, heading)

    def _help(self):
        QMessageBox.information(self, "Weft quick guide", """<h3>Building</h3>
<ul><li>Drag channels, operators and processes from the <b>Library</b>; double-click empty canvas for the add menu.</li>
<li>Connect an <b>output</b> (right) to an <b>input</b> (left). Drag an input's wire away to disconnect; drop a wire
on empty canvas to add a connected node.</li>
<li>Select a node to edit it in the <b>Inspector</b>: call options (ext.args, publishing, resources), module
interface (inputs/outputs), directives, containers, script and stub.</li>
<li>Group nodes into a reusable <b>subworkflow</b> with Ctrl+G; double-click a subworkflow to open it.</li></ul>
<h3>Checking</h3>
<ul><li>The <b>Problems</b> panel updates as you edit; badges mark nodes with issues.</li>
<li><b>nextflow lint</b> checks the generated code with the official linter.</li>
<li><b>Stub test</b> (Ctrl+F5) runs the pipeline with bundled test data and stub blocks: no containers needed.</li></ul>
<h3>Running</h3>
<ul><li>Pick profiles and parameters in the <b>Run</b> panel and press F5. Nodes light up live; double-click a task to
see its script, logs and work folder.</li></ul>
<h3>Code</h3>
<ul><li>The <b>Code</b> panel shows every generated file; <b>Export</b> writes an nf-core-style pipeline you can
version in git and run anywhere.</li></ul>""")

    def _about(self):
        QMessageBox.about(self, "About Weft", f"<h3>Weft {__version__}</h3><p>A visual studio for Nextflow DSL2 "
                                              "pipelines: design, generate, lint, run and monitor.</p>"
                                              "<p>Generated pipelines follow nf-core conventions and run with "
                                              "plain Nextflow.</p><p>AI assistance uses only a local "
                                              "model endpoint.</p>")
