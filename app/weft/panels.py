"""Dock panels: library, pipeline settings, generated code, problems."""
from __future__ import annotations

import json
import os

from PySide6.QtCore import QMimeData, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QIcon, QPixmap, QPainter, QBrush
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame,
                               QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget,
                               QMenu, QMessageBox, QPushButton, QScrollArea, QSplitter,
                               QTableWidget, QTableWidgetItem, QTabWidget, QToolButton, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from . import library
from .canvas import MIME
from .editor import CodeEditor, language_for
from .graph import FACTORIES, OPERATORS
from .model import PARAM_TYPES, Param
from .theme import KIND_COLORS, SEVERITY_COLORS, icon


def dot_icon(color: str, size=12) -> QIcon:
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QBrush(QColor(color)))
    p.setPen(Qt.NoPen)
    p.drawRoundedRect(1, 1, size - 2, size - 2, 3, 3)
    p.end()
    return QIcon(pm)


# ----------------------------------------------------------------------------
# library


class LibTree(QTreeWidget):
    def mimeData(self, items):
        md = QMimeData()
        for it in items:
            payload = it.data(0, Qt.UserRole)
            if payload:
                md.setData(MIME, json.dumps(payload).encode())
                md.setText(it.text(0))
                break
        return md

    def mimeTypes(self):
        return [MIME]


class LibraryPanel(QWidget):
    addRequested = Signal(dict)
    editModule = Signal(str)
    deleteModule = Signal(str)
    duplicateModule = Signal(str)
    downloadNfcore = Signal()
    newSubworkflow = Signal()
    openWorkflow = Signal(str)
    deleteWorkflow = Signal(str)
    importNf = Signal()

    def __init__(self, doc, settings, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.settings = settings
        self._nfcore = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search tools, operators, modules…")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        lay.addWidget(self.search)
        self.tree = LibTree()
        self.tree.setHeaderHidden(True)
        self.tree.setDragEnabled(True)
        self.tree.setDragDropMode(QAbstractItemView.DragOnly)
        self.tree.setIconSize(QSize(12, 12))
        self.tree.itemDoubleClicked.connect(self._activate)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._menu)
        self.tree.setMouseTracking(True)
        lay.addWidget(self.tree)
        hint = QLabel("Drag onto the canvas or double-click to add")
        hint.setObjectName("hint")
        lay.addWidget(hint)
        self._expanded = {"Channels", "Operators", "Process templates", "Project modules", "Workflow I/O",
                          "Subworkflows"}
        self.rebuild()
        self._timer = QTimer(self, singleShot=True, interval=300)
        self._timer.timeout.connect(self.rebuild)
        doc.changed.connect(lambda _o: self._timer.start())

    def nfcore_root(self):
        return self.settings.value("nfcore_modules_dir", os.path.expanduser("~/.cache/weft/nf-core-modules"))

    def _cat(self, title, color=None):
        it = QTreeWidgetItem([title])
        f = it.font(0)
        f.setBold(True)
        it.setFont(0, f)
        it.setFlags(Qt.ItemIsEnabled)
        self.tree.addTopLevelItem(it)
        it.setExpanded(title in self._expanded)
        return it

    def _leaf(self, parent, text, payload, color, tip=""):
        it = QTreeWidgetItem([text])
        it.setData(0, Qt.UserRole, payload)
        it.setIcon(0, dot_icon(color))
        it.setToolTip(0, tip)
        it.setFlags(Qt.ItemIsEnabled | Qt.ItemIsSelectable | Qt.ItemIsDragEnabled)
        parent.addChild(it)
        return it

    def rebuild(self):
        # remember expansion
        for i in range(self.tree.topLevelItemCount()):
            t = self.tree.topLevelItem(i)
            self._remember(t, "")
        self.tree.clear()
        p = self.doc.project
        c = self._cat("Channels")
        for k, v in FACTORIES.items():
            self._leaf(c, v["label"], {"type": "source", "factory": k}, KIND_COLORS["source"], v["doc"])
        c = self._cat("Operators")
        cats = {}
        for o in OPERATORS.values():
            cats.setdefault(o.category, []).append(o)
        for cat in sorted(cats):
            sub = QTreeWidgetItem([cat])
            sub.setFlags(Qt.ItemIsEnabled)
            c.addChild(sub)
            sub.setExpanded(f"Operators/{cat}" in self._expanded)
            for o in sorted(cats[cat], key=lambda x: x.name):
                self._leaf(sub, o.name, {"type": "operator", "op": o.name}, KIND_COLORS["operator"], o.doc)
        c = self._cat("Workflow I/O")
        for kind, text, tip in (("take", "Take (subworkflow input)", "Declares a take: input of a subworkflow"),
                                ("emit", "Emit (subworkflow output)", "Declares an emit: output of a subworkflow"),
                                ("publish", "Publish (workflow output)", "publish: target for workflow outputs"),
                                ("code", "Groovy code", "Free-form statements in the workflow body")):
            self._leaf(c, text, {"type": kind}, KIND_COLORS[kind], tip)
        c = self._cat("Subworkflows")
        for w in sorted(p.subworkflows(), key=lambda w: w.name):
            self._leaf(c, w.name, {"type": "subworkflow", "id": w.id}, KIND_COLORS["subworkflow"],
                       w.description or "Double-click to add a call; right-click to open")
        it = self._leaf(c, "New subworkflow…", {"type": "new_subworkflow"}, KIND_COLORS["subworkflow"])
        it.setIcon(0, icon("list-add"))
        c = self._cat("Project modules")
        for m in sorted(p.modules.values(), key=lambda m: m.name):
            uses = len(p.module_usage(m.id))
            self._leaf(c, f"{m.name}" + ("  · nf-core" if m.readonly else "") + ("" if uses else "  · unused"),
                       {"type": "module", "id": m.id}, KIND_COLORS["process"],
                       (m.description or "") + "\nRight-click to edit, duplicate or delete")
        it = self._leaf(c, "Import processes from .nf file…", {"type": "import_nf"}, KIND_COLORS["process"])
        it.setIcon(0, icon("document-import", "document-open"))
        c = self._cat("Process templates")
        for cat, names in sorted(library.categories().items()):
            sub = QTreeWidgetItem([cat])
            sub.setFlags(Qt.ItemIsEnabled)
            c.addChild(sub)
            sub.setExpanded(f"Process templates/{cat}" in self._expanded)
            for n in sorted(names):
                t = library.templates()[n]
                self._leaf(sub, n, {"type": "template", "name": n}, KIND_COLORS["process"],
                           f"{t.description}\n{t.container}")
        c = self._cat("nf-core modules")
        root = self.nfcore_root()
        if self._nfcore is None:
            from .nfparse import list_nfcore_modules
            self._nfcore = list_nfcore_modules(root) if os.path.isdir(root) else []
        it = self._leaf(c, "Download / update nf-core modules…" if not self._nfcore else
                        f"Update nf-core modules ({len(self._nfcore)})", {"type": "nfcore_download"}, "#888",
                        f"git clone --depth 1 https://github.com/nf-core/modules into {root}")
        it.setIcon(0, icon("download", "go-down"))
        groups = {}
        for rel in self._nfcore:
            groups.setdefault(rel.split("/")[0], []).append(rel)
        for tool in sorted(groups):
            rels = groups[tool]
            if len(rels) == 1:
                self._leaf(c, rels[0], {"type": "nfcore", "path": rels[0]}, "#24b064", "nf-core/modules")
            else:
                sub = QTreeWidgetItem([tool])
                sub.setFlags(Qt.ItemIsEnabled)
                c.addChild(sub)
                for rel in rels:
                    self._leaf(sub, rel, {"type": "nfcore", "path": rel}, "#24b064", "nf-core/modules")
        self._filter(self.search.text())

    def reload_nfcore(self):
        self._nfcore = None
        self.rebuild()

    def _remember(self, item, prefix):
        key = (prefix + "/" if prefix else "") + item.text(0)
        if item.childCount():
            if item.isExpanded():
                self._expanded.add(key)
            else:
                self._expanded.discard(key)
            for i in range(item.childCount()):
                self._remember(item.child(i), key if not prefix else prefix + "/" + item.text(0))

    def _filter(self, text):
        text = text.strip().lower()

        def visit(item):
            if item.childCount() == 0:
                tip = item.toolTip(0).lower()
                match = not text or text in item.text(0).lower() or text in tip
                item.setHidden(not match)
                return match
            any_vis = False
            for i in range(item.childCount()):
                any_vis = visit(item.child(i)) or any_vis
            item.setHidden(not any_vis)
            if text and any_vis:
                item.setExpanded(True)
            return any_vis

        for i in range(self.tree.topLevelItemCount()):
            visit(self.tree.topLevelItem(i))

    def _activate(self, item, _col):
        payload = item.data(0, Qt.UserRole)
        if not payload:
            return
        t = payload.get("type")
        if t == "nfcore_download":
            self.downloadNfcore.emit()
        elif t == "new_subworkflow":
            self.newSubworkflow.emit()
        elif t == "import_nf":
            self.importNf.emit()
        else:
            self.addRequested.emit(payload)

    def _menu(self, pos):
        item = self.tree.itemAt(pos)
        if not item or not item.data(0, Qt.UserRole):
            return
        payload = item.data(0, Qt.UserRole)
        m = QMenu(self)
        if payload.get("type") == "module":
            mid = payload["id"]
            m.addAction(icon("document-edit"), "Edit module", lambda: self.editModule.emit(mid))
            m.addAction(icon("edit-copy"), "Duplicate module", lambda: self.duplicateModule.emit(mid))
            m.addAction(icon("edit-delete"), "Delete module", lambda: self.deleteModule.emit(mid))
        elif payload.get("type") == "subworkflow":
            wid = payload["id"]
            m.addAction(icon("document-open"), "Open", lambda: self.openWorkflow.emit(wid))
            m.addAction(icon("list-add"), "Add call to canvas", lambda: self.addRequested.emit(payload))
            m.addAction(icon("edit-delete"), "Delete subworkflow", lambda: self.deleteWorkflow.emit(wid))
        else:
            m.addAction(icon("list-add"), "Add to canvas", lambda: self._activate(item, 0))
        m.exec(self.tree.viewport().mapToGlobal(pos))


# ----------------------------------------------------------------------------
# pipeline settings


class Table(QTableWidget):
    """Simple editable table bound to a list of dict rows."""

    def __init__(self, columns, parent=None):
        super().__init__(0, len(columns), parent)
        self.columns = columns  # [(key, title, kind, options)]
        self.setHorizontalHeaderLabels([c[1] for c in columns])
        self.verticalHeader().setVisible(False)
        self.horizontalHeader().setStretchLastSection(True)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setAlternatingRowColors(True)
        self._loading = False
        self.changed = None
        self.itemChanged.connect(self._emit)

    def set_rows(self, rows):
        self._loading = True
        self.setRowCount(0)
        for r in rows:
            self._append(r)
        self._loading = False
        self.resizeColumnsToContents()
        self.horizontalHeader().setStretchLastSection(True)

    def _append(self, row):
        r = self.rowCount()
        self.insertRow(r)
        for c, (key, _t, kind, opts) in enumerate(self.columns):
            v = row.get(key, "")
            if kind == "bool":
                w = QCheckBox()
                w.setChecked(bool(v))
                w.setStyleSheet("margin-left: 8px;")
                w.toggled.connect(self._emit)
                self.setCellWidget(r, c, w)
            elif kind == "choice":
                w = QComboBox()
                w.addItems(opts)
                w.setCurrentText(str(v) if v else opts[0])
                w.currentTextChanged.connect(self._emit)
                self.setCellWidget(r, c, w)
            else:
                it = QTableWidgetItem(str(v))
                if kind == "readonly":
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                self.setItem(r, c, it)

    def rows(self):
        out = []
        for r in range(self.rowCount()):
            row = {}
            for c, (key, _t, kind, _o) in enumerate(self.columns):
                if kind == "bool":
                    row[key] = self.cellWidget(r, c).isChecked()
                elif kind == "choice":
                    row[key] = self.cellWidget(r, c).currentText()
                else:
                    it = self.item(r, c)
                    row[key] = it.text() if it else ""
            out.append(row)
        return out

    def add_row(self, row):
        self._loading = True
        self._append(row)
        self._loading = False
        self._emit()

    def remove_selected(self):
        rows = sorted({i.row() for i in self.selectedIndexes()}, reverse=True)
        for r in rows:
            self.removeRow(r)
        self._emit()

    def move_selected(self, d):
        rows = sorted({i.row() for i in self.selectedIndexes()})
        if len(rows) != 1:
            return
        r = rows[0]
        data = self.rows()
        t = r + d
        if not 0 <= t < len(data):
            return
        data[r], data[t] = data[t], data[r]
        self.set_rows(data)
        self.selectRow(t)
        self._emit()

    def _emit(self, *_):
        if not self._loading and self.changed:
            self.changed(self.rows())


class PipelinePanel(QWidget):
    statusMessage = Signal(str)

    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.doc = doc
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        lay.addWidget(self.tabs)
        self._build()
        doc.changed.connect(self._on_changed)

    def _on_changed(self, origin):
        if origin is self:
            return
        idx = self.tabs.currentIndex()
        files_row = self.files_list.currentRow() if hasattr(self, "files_list") else -1
        self.tabs.clear()
        self._build()
        self.tabs.setCurrentIndex(idx)
        if files_row >= 0 and files_row < self.files_list.count():
            self.files_list.setCurrentRow(files_row)

    def mutate(self, text, fn, key=None):
        self.doc.mutate(text, fn, origin=self, merge_key=key)

    def _scroll_page(self, title):
        sa = QScrollArea()
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(10, 10, 10, 10)
        sa.setWidget(w)
        self.tabs.addTab(sa, title)
        return v

    def _line(self, f, label, value, commit, ph="", tip=""):
        e = QLineEdit(str(value or ""))
        e.setPlaceholderText(ph)
        e.setToolTip(tip)
        e.editingFinished.connect(lambda: (commit(e.text()), e.setModified(False)) if e.isModified() else None)
        f.addRow(label, e)
        return e

    def _set(self, attr, value):
        self.mutate(f"Edit {attr}", lambda p: setattr(p, attr, value), key=("project", attr))

    def _cfg(self, key, value):
        self.mutate(f"Edit {key}", lambda p: p.config.__setitem__(key, value), key=("config", key))

    def _cfg_sub(self, key, sub, value):
        def fn(p):
            p.config.setdefault(key, {})[sub] = value
        self.mutate(f"Edit {key}.{sub}", fn, key=("config", key, sub))

    def _build(self):
        p = self.doc.project
        cfg = p.config
        # General -------------------------------------------------------------
        v = self._scroll_page("General")
        f = QFormLayout()
        v.addLayout(f)
        self._line(f, "Name", p.name, lambda t: self._set("name", t.strip()), "org/pipeline")
        self._line(f, "Version", p.version, lambda t: self._set("version", t.strip()))
        self._line(f, "Description", p.description, lambda t: self._set("description", t))
        self._line(f, "Authors", p.author, lambda t: self._set("author", t), "Comma separated")
        self._line(f, "Home page", p.homepage, lambda t: self._set("homepage", t))
        self._line(f, "License", p.license, lambda t: self._set("license", t))
        self._line(f, "Nextflow version", p.nextflow_version, lambda t: self._set("nextflow_version", t),
                   "!>=25.04.0", "manifest.nextflowVersion; prefix with ! to enforce")
        row = QHBoxLayout()
        exp = QLineEdit(p.export_dir)
        exp.setPlaceholderText("next to the project file")
        exp.editingFinished.connect(lambda: self._set("export_dir", exp.text().strip()))
        b = QToolButton()
        b.setIcon(icon("document-open-folder", "folder"))

        def browse():
            d = QFileDialog.getExistingDirectory(self, "Export folder", exp.text() or os.path.expanduser("~"))
            if d:
                exp.setText(d)
                self._set("export_dir", d)
        b.clicked.connect(browse)
        row.addWidget(exp)
        row.addWidget(b)
        f.addRow("Export folder", row)
        pub = QComboBox()
        pub.addItem("publishDir per process (conf/modules.config)", "publishDir")
        pub.addItem("Workflow outputs: publish: + output {} (Nextflow ≥ 25.10)", "outputs")
        pub.setCurrentIndex(max(0, pub.findData(cfg.get("publishing", "publishDir"))))
        pub.activated.connect(lambda _i: self._cfg("publishing", pub.currentData()))
        f.addRow("Publishing", pub)
        for key, text, tip in (
                ("collect_versions", "Collect software versions (versions.yml → pipeline_info)",
                 "Mixes every 'versions' output into ch_versions automatically"),
                ("nf_schema", "Validate parameters with the nf-schema plugin",
                 "Adds plugins { id 'nf-schema@…' } and validateParameters(); downloads the plugin at run time"),
                ("trace_reports", "Write execution report, timeline, trace and DAG", ""),
                ("generate_tests", "Generate nf-test pipeline test (stub)", ""),
                ("generate_test_data", "Bundle tiny test data and a test profile",
                 "Creates assets/test/* and conf/test.config so -profile test -stub runs anywhere"),
                ("export_unused_modules", "Export modules that are not used in any workflow", "")):
            c = QCheckBox(text)
            c.setToolTip(tip)
            c.setChecked(bool(cfg.get(key, True if key == "export_unused_modules" else False)))
            c.toggled.connect(lambda b, k=key: self._cfg(k, b))
            f.addRow("", c)
        self._line(f, "nf-schema version", cfg.get("nf_schema_version", "2.5.1"),
                   lambda t: self._cfg("nf_schema_version", t.strip()))
        lab = QLabel("<b>Notes</b>")
        v.addWidget(lab)
        notes = CodeEditor("markdown")
        notes.set_text(p.notes)
        notes.setMinimumHeight(120)
        notes.edited.connect(lambda: self._set("notes", notes.text()))
        v.addWidget(notes)
        v.addStretch(1)

        # Parameters ----------------------------------------------------------------
        v = self._scroll_page("Parameters")
        hint = QLabel("Pipeline parameters (params.*): written to nextflow.config and nextflow_schema.json. "
                      "Built-in parameters are marked; required ones must be set at run time.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        v.addWidget(hint)
        cols = [("name", "Name", "text", None), ("type", "Type", "choice", PARAM_TYPES),
                ("default", "Default", "text", None), ("required", "Req.", "bool", None),
                ("group", "Group", "text", None), ("description", "Description", "text", None),
                ("enum", "Allowed values", "text", None), ("pattern", "Pattern", "text", None),
                ("hidden", "Hidden", "bool", None), ("help", "Help text", "text", None),
                ("mimetype", "Mimetype", "text", None), ("schema", "Schema", "text", None)]
        tbl = Table(cols)
        tbl.set_rows([x.to_dict() for x in p.params])
        tbl.setMinimumHeight(260)
        builtin = {x.name: x.builtin for x in p.params}

        def commit_params(rows):
            def fn(pr):
                pr.params = [Param.from_dict({**r, "builtin": builtin.get(r["name"], False)})
                             for r in rows if r.get("name", "").strip()]
            self.mutate("Edit parameters", fn, key=("params",))
        tbl.changed = commit_params
        v.addWidget(tbl)
        row = QHBoxLayout()
        for text, ic, fn in (("Add", "list-add", lambda: tbl.add_row({"name": f"param{tbl.rowCount() + 1}",
                                                                      "type": "string",
                                                                      "group": "Pipeline options"})),
                             ("Remove", "list-remove", tbl.remove_selected),
                             ("Up", "go-up", lambda: tbl.move_selected(-1)),
                             ("Down", "go-down", lambda: tbl.move_selected(1))):
            b = QPushButton(icon(ic), text)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)

        # Resources ---------------------------------------------------------------------
        v = self._scroll_page("Resources")
        f = QFormLayout()
        v.addLayout(f)
        rl = cfg.get("resource_limits", {})
        for k, ph in (("cpus", "16"), ("memory", "64.GB"), ("time", "48.h")):
            self._line(f, f"Max {k}", rl.get(k, ""), lambda t, kk=k: self._cfg_sub("resource_limits", kk, t.strip()),
                       ph, "process.resourceLimits: requests above this are capped")
        c = QCheckBox("Retry failed tasks with more resources (exit codes 104, 130–145, 175)")
        c.setChecked(bool(cfg.get("retry", True)))
        c.toggled.connect(lambda b: self._cfg("retry", b))
        f.addRow("", c)
        self._line(f, "Max retries", cfg.get("max_retries", "1"), lambda t: self._cfg("max_retries", t.strip()))
        lab = QLabel("<b>Process labels</b> — resources are multiplied by task.attempt on retry")
        v.addWidget(lab)
        lt = Table([("label", "Label", "text", None), ("cpus", "CPUs", "text", None),
                    ("memory", "Memory", "text", None), ("time", "Time", "text", None)])
        lt.set_rows(cfg.get("labels", []))
        lt.setMinimumHeight(220)
        lt.changed = lambda rows: self._cfg("labels", [r for r in rows if r.get("label", "").strip()])
        v.addWidget(lt)
        row = QHBoxLayout()
        b = QPushButton(icon("list-add"), "Add label")
        b.clicked.connect(lambda: lt.add_row({"label": "process_custom", "cpus": "4", "memory": "8.GB",
                                              "time": "4.h"}))
        row.addWidget(b)
        b = QPushButton(icon("list-remove"), "Remove")
        b.clicked.connect(lt.remove_selected)
        row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        v.addStretch(1)

        # Profiles ------------------------------------------------------------------------
        v = self._scroll_page("Profiles")
        f = QFormLayout()
        v.addLayout(f)
        prof = cfg.get("profiles", {})
        for k, text in (("docker", "docker"), ("singularity", "singularity"), ("apptainer", "apptainer"),
                        ("podman", "podman"), ("conda", "conda"), ("mamba", "mamba"), ("wave", "wave (Seqera)"),
                        ("debug", "debug"), ("slurm", "slurm (HPC)")):
            c = QCheckBox(text)
            c.setChecked(bool(prof.get(k)))
            c.toggled.connect(lambda b, kk=k: self._cfg_sub("profiles", kk, b))
            f.addRow("", c)
        self._line(f, "Container registry", cfg.get("docker_registry", "quay.io"),
                   lambda t: self._cfg("docker_registry", t.strip()), "quay.io",
                   "Prepended to images without a registry (e.g. biocontainers/…)")
        s = cfg.get("slurm", {})
        for k, label in (("queue", "SLURM queue"), ("account", "SLURM account"),
                         ("cluster_options", "Cluster options"), ("queue_size", "Queue size")):
            self._line(f, label, s.get(k, ""), lambda t, kk=k: self._cfg_sub("slurm", kk, t.strip()))
        lab = QLabel("<b>Test profile parameters</b> (in addition to generated test data)")
        v.addWidget(lab)
        tt = Table([("name", "Parameter", "text", None), ("value", "Value", "text", None)])
        tt.set_rows([{"name": a, "value": b} for a, b in cfg.get("test_params", [])])
        tt.setMinimumHeight(120)
        tt.changed = lambda rows: self._cfg("test_params", [[r["name"], r["value"]] for r in rows
                                                            if r["name"].strip()])
        v.addWidget(tt)
        row = QHBoxLayout()
        b = QPushButton(icon("list-add"), "Add")
        b.clicked.connect(lambda: tt.add_row({"name": "outdir", "value": "results-test"}))
        row.addWidget(b)
        b = QPushButton(icon("list-remove"), "Remove")
        b.clicked.connect(tt.remove_selected)
        row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        for key, label, h in (("custom_profiles", "Custom profiles (inside profiles { })", 90),
                              ("env", "Environment variables (inside env { })", 60),
                              ("extra_config", "Extra nextflow.config", 110)):
            v.addWidget(QLabel(f"<b>{label}</b>"))
            ed = CodeEditor("config")
            ed.set_text(cfg.get(key, ""))
            ed.setMinimumHeight(h)
            ed.edited.connect(lambda e=ed, k=key: self._cfg(k, e.text()))
            v.addWidget(ed)
        v.addStretch(1)

        # Files ---------------------------------------------------------------------------
        w = QWidget()
        hl = QHBoxLayout(w)
        hl.setContentsMargins(6, 6, 6, 6)
        left = QVBoxLayout()
        self.files_list = QListWidget()
        for path in sorted(p.extra_files):
            self.files_list.addItem(path)
        left.addWidget(QLabel("<b>Project files</b>"))
        hint = QLabel("Helper scripts in bin/ are on PATH in every task and made executable on export. "
                      "Use assets/ for static files.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        left.addWidget(hint)
        left.addWidget(self.files_list)
        row = QHBoxLayout()
        b_add = QPushButton(icon("document-new"), "New")
        b_imp = QPushButton(icon("document-import", "document-open"), "Import")
        b_rm = QPushButton(icon("edit-delete"), "Delete")
        for b in (b_add, b_imp, b_rm):
            row.addWidget(b)
        left.addLayout(row)
        hl.addLayout(left, 1)
        self.file_editor = CodeEditor("text")
        self.file_editor.setEnabled(False)
        hl.addWidget(self.file_editor, 3)

        def select(row_):
            it = self.files_list.item(row_)
            if not it:
                self.file_editor.setEnabled(False)
                return
            path = it.text()
            self.file_editor.highlighter.setDocument(None)
            from .editor import RuleHighlighter
            self.file_editor.highlighter = RuleHighlighter(self.file_editor.document(), language_for(path))
            self.file_editor.set_text(self.doc.project.extra_files.get(path, ""))
            self.file_editor.setEnabled(True)
            self.file_editor._path = path

        def save_file():
            path = getattr(self.file_editor, "_path", None)
            if path:
                text = self.file_editor.text()
                self.mutate("Edit file", lambda pr: pr.extra_files.__setitem__(path, text), key=("file", path))
        self.file_editor.edited.connect(save_file)
        self.files_list.currentRowChanged.connect(select)

        def new_file():
            name, ok = QInputDialog.getText(self, "New project file", "Path (e.g. bin/summarise.py):",
                                            text="bin/script.py")
            if ok and name.strip():
                name = name.strip().lstrip("/")
                body = "#!/usr/bin/env python3\n\n" if name.endswith(".py") else (
                    "#!/usr/bin/env Rscript\n\n" if name.lower().endswith(".r") else (
                        "#!/usr/bin/env bash\nset -euo pipefail\n\n" if name.startswith("bin/") else ""))
                self.doc.mutate("Add file", lambda pr: pr.extra_files.__setitem__(name, body))

        def import_file():
            fn, _ = QFileDialog.getOpenFileName(self, "Import file into project")
            if not fn:
                return
            try:
                with open(fn, encoding="utf-8") as fh:
                    text = fh.read()
            except (OSError, UnicodeDecodeError) as ex:
                QMessageBox.warning(self, "Import", f"Cannot read text file: {ex}")
                return
            base = os.path.basename(fn)
            dest = ("bin/" if os.access(fn, os.X_OK) or base.endswith((".py", ".R", ".r", ".sh", ".pl")) else
                    "assets/") + base
            dest, ok = QInputDialog.getText(self, "Import", "Store as:", text=dest)
            if ok and dest.strip():
                self.doc.mutate("Import file", lambda pr: pr.extra_files.__setitem__(dest.strip(), text))

        def rm_file():
            it = self.files_list.currentItem()
            if it:
                path = it.text()
                self.doc.mutate("Delete file", lambda pr: pr.extra_files.pop(path, None))
        b_add.clicked.connect(new_file)
        b_imp.clicked.connect(import_file)
        b_rm.clicked.connect(rm_file)
        self.tabs.addTab(w, "Files")


# ----------------------------------------------------------------------------
# generated code


class CodePanel(QWidget):
    exportRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.files = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        bar.setContentsMargins(6, 4, 6, 0)
        self.label = QLabel("")
        self.label.setObjectName("hint")
        bar.addWidget(self.label, 1)
        b = QToolButton()
        b.setIcon(icon("edit-copy"))
        b.setToolTip("Copy file")
        b.clicked.connect(self._copy)
        bar.addWidget(b)
        b = QToolButton()
        b.setIcon(icon("document-export", "document-save-as"))
        b.setToolTip("Export pipeline")
        b.clicked.connect(self.exportRequested.emit)
        bar.addWidget(b)
        lay.addLayout(bar)
        sp = QSplitter()
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.currentItemChanged.connect(self._show)
        sp.addWidget(self.tree)
        self.editor = CodeEditor("nextflow", readonly=True)
        sp.addWidget(self.editor)
        sp.setStretchFactor(1, 4)
        sp.setSizes([220, 800])
        lay.addWidget(sp)
        self.current = "main.nf"

    def set_files(self, files: dict):
        self.files = files
        self.tree.blockSignals(True)
        self.tree.clear()
        dirs = {}

        def dir_item(path):
            if not path:
                return None
            if path in dirs:
                return dirs[path]
            parent = dir_item(os.path.dirname(path))
            it = QTreeWidgetItem([os.path.basename(path)])
            it.setIcon(0, icon("folder"))
            if parent:
                parent.addChild(it)
            else:
                self.tree.addTopLevelItem(it)
            dirs[path] = it
            return it

        sel = None
        order = sorted(files, key=lambda f: (f.count("/") > 0, f))
        for f in order:
            if f.startswith(".weft/"):
                continue
            parent = dir_item(os.path.dirname(f))
            it = QTreeWidgetItem([os.path.basename(f)])
            it.setData(0, Qt.UserRole, f)
            it.setIcon(0, icon("text-x-script" if f.endswith(".nf") else "text-plain", "text-x-generic"))
            if parent:
                parent.addChild(it)
            else:
                self.tree.addTopLevelItem(it)
            if f == self.current:
                sel = it
        self.tree.expandAll()
        self.tree.blockSignals(False)
        if sel is None and self.tree.topLevelItemCount():
            sel = self.tree.topLevelItem(0)
        if sel:
            self.tree.setCurrentItem(sel)
            self._show(sel, None)
        n = len([f for f in files if not f.startswith(".weft/")])
        self.label.setText(f"{n} generated files")

    def _show(self, item, _prev):
        if not item:
            return
        path = item.data(0, Qt.UserRole)
        if not path:
            return
        self.current = path
        content = self.files.get(path, "")
        if isinstance(content, bytes):
            content = f"<{len(content)} bytes of binary test data>"
        lang = language_for(path)
        if lang != self.editor.highlighter.language:
            from .editor import RuleHighlighter
            self.editor.highlighter.setDocument(None)
            self.editor.highlighter = RuleHighlighter(self.editor.document(), lang)
        self.editor.set_text(content)

    def show_file(self, path, line=None):
        self.current = path
        self.set_files(self.files)
        if line:
            self.editor.goto_line(line)
            self.editor.mark_lines([line])

    def _copy(self):
        QGuiApplication.clipboard().setText(self.editor.toPlainText())


# ----------------------------------------------------------------------------
# problems


class ProblemsPanel(QWidget):
    activated = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        bar.setContentsMargins(6, 4, 6, 0)
        self.filters = {}
        for sev in ("error", "warning", "info"):
            c = QCheckBox(sev.capitalize() + "s")
            c.setChecked(sev != "info")
            c.toggled.connect(self._refill)
            self.filters[sev] = c
            bar.addWidget(c)
        bar.addStretch(1)
        self.summary = QLabel("")
        self.summary.setObjectName("hint")
        bar.addWidget(self.summary)
        lay.addLayout(bar)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["", "Message", "Where"])
        self.tree.setRootIsDecorated(False)
        self.tree.header().setSectionResizeMode(1, QHeaderView.Stretch)
        self.tree.setColumnWidth(0, 28)
        self.tree.itemActivated.connect(lambda it, _c: self.activated.emit(it.data(0, Qt.UserRole)))
        self.tree.itemClicked.connect(lambda it, _c: self.activated.emit(it.data(0, Qt.UserRole)))
        lay.addWidget(self.tree)
        self.problems = []
        self.lint = []

    def set_problems(self, problems):
        self.problems = problems
        self._refill()

    def set_lint(self, lint):
        self.lint = lint
        self._refill()

    def _refill(self):
        self.tree.clear()
        allp = self.problems + self.lint
        counts = {"error": 0, "warning": 0, "info": 0}
        for pr in allp:
            counts[pr.severity] = counts.get(pr.severity, 0) + 1
            if not self.filters[pr.severity].isChecked():
                continue
            it = QTreeWidgetItem(["", pr.message, pr.where])
            it.setIcon(0, dot_icon(SEVERITY_COLORS[pr.severity]))
            it.setData(0, Qt.UserRole, pr)
            it.setToolTip(1, pr.message)
            self.tree.addTopLevelItem(it)
        self.summary.setText(f"{counts['error']} errors · {counts['warning']} warnings · {counts['info']} notes")
