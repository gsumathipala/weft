"""Property inspector for the selected node / module / workflow."""
from __future__ import annotations

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QFormLayout, QFrame, QHBoxLayout, QHeaderView, QLabel,
                               QLineEdit, QPushButton, QScrollArea, QSpinBox, QTableWidget, QTableWidgetItem,
                               QTabWidget, QVBoxLayout, QWidget)

from .editor import CodeEditor
from .graph import FACTORIES, KIND_LABELS, OPERATORS, input_ports
from .model import PROC_NAME_RE
from .nfparse import decl_input_names, decl_output_names
from .theme import KIND_COLORS, icon


def _find_node(project, wf_id, node_id):
    wf = project.workflows.get(wf_id)
    return (wf, wf.nodes.get(node_id)) if wf else (None, None)


class Inspector(QWidget):
    openWorkflow = Signal(str)
    requestContainerLookup = Signal(str)  # module id
    requestAssistant = Signal(str, str)  # module id, action
    requestNewParam = Signal(str)  # param name
    statusMessage = Signal(str)

    def __init__(self, doc, parent=None):
        super().__init__(parent)
        self.doc = doc
        self.wf_id = None
        self.node_ids = []
        self.module_id = None
        self._tab_index = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        lay.addWidget(self.scroll)
        doc.changed.connect(self._on_doc_changed)
        self.show_selection(None, [])

    # ------------------------------------------------------------------
    def _on_doc_changed(self, origin):
        if origin is self:
            return
        self.refresh()

    def refresh(self):
        self.show_selection(self.wf_id, self.node_ids, self.module_id, keep_scroll=True)

    def show_module(self, module_id):
        self.show_selection(None, [], module_id)

    def show_selection(self, wf_id, node_ids, module_id=None, keep_scroll=False):
        sb = self.scroll.verticalScrollBar().value() if keep_scroll else 0
        cur = self.scroll.widget()
        if cur is not None and isinstance(getattr(cur, "_tabs", None), QTabWidget):
            self._tab_index[cur._key] = cur._tabs.currentIndex()
        self.wf_id = wf_id
        self.node_ids = list(node_ids or [])
        self.module_id = module_id
        p = self.doc.project
        if wf_id and wf_id not in p.workflows:
            self.wf_id = wf_id = p.entry
            self.node_ids = []
        page = QWidget()
        page._key = None
        self.page = page
        v = QVBoxLayout(page)
        v.setContentsMargins(10, 10, 10, 10)
        v.setSpacing(8)
        self.v = v
        if module_id and module_id in p.modules:
            self._module_page(p.modules[module_id], standalone=True)
        elif len(self.node_ids) == 1 and wf_id:
            wf, node = _find_node(p, wf_id, self.node_ids[0])
            if node is None:
                self._workflow_page(p.workflows.get(wf_id) or p.entry_wf)
            else:
                getattr(self, "_page_" + node.kind, self._page_unknown)(wf, node)
        elif len(self.node_ids) > 1:
            self._multi_page()
        else:
            self._workflow_page(p.workflows.get(wf_id) or p.entry_wf)
        v.addStretch(1)
        self.scroll.setWidget(page)
        if page._key and isinstance(getattr(page, "_tabs", None), QTabWidget):
            page._tabs.setCurrentIndex(self._tab_index.get(page._key, 0))
        self.scroll.verticalScrollBar().setValue(sb)

    # helpers -------------------------------------------------------------
    def header(self, title, kind, subtitle=""):
        box = QFrame()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 4)
        chip = QLabel(KIND_LABELS.get(kind, kind))
        col = KIND_COLORS.get(kind, "#666")
        chip.setStyleSheet(f"background:{col}; color:white; border-radius:8px; padding:2px 8px; font-weight:bold;")
        h.addWidget(chip)
        t = QLabel(title)
        t.setObjectName("title")
        t.setTextInteractionFlags(Qt.TextSelectableByMouse)
        h.addWidget(t, 1)
        self.v.addWidget(box)
        if subtitle:
            s = QLabel(subtitle)
            s.setObjectName("hint")
            s.setWordWrap(True)
            self.v.addWidget(s)

    def form(self, parent_layout=None):
        w = QWidget()
        f = QFormLayout(w)
        f.setContentsMargins(0, 0, 0, 0)
        f.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        f.setLabelAlignment(Qt.AlignRight)
        (parent_layout or self.v).addWidget(w)
        return f

    def hint(self, text, layout=None):
        lab = QLabel(text)
        lab.setObjectName("hint")
        lab.setWordWrap(True)
        lab.setTextFormat(Qt.RichText)
        lab.setOpenExternalLinks(True)
        (layout or self.v).addWidget(lab)
        return lab

    def mutate(self, text, fn, key=None):
        self.doc.mutate(text, fn, origin=self, merge_key=key)
        # refresh the canvas etc. (they listen to doc.changed); keep our own widgets

    def line(self, f, label, value, commit, placeholder="", tip="", readonly=False):
        e = QLineEdit(str(value or ""))
        e.setPlaceholderText(placeholder)
        e.setToolTip(tip)
        e.setReadOnly(readonly)
        e.editingFinished.connect(lambda: commit(e.text()) if e.isModified() and not readonly else None)
        e.editingFinished.connect(lambda: e.setModified(False))
        f.addRow(label, e)
        return e

    def combo(self, f, label, items, current, commit, editable=False, tip="", readonly=False):
        c = QComboBox()
        c.setEditable(editable)
        for it in items:
            if isinstance(it, tuple):
                c.addItem(it[1], it[0])
            else:
                c.addItem(it, it)
        idx = c.findData(current)
        if idx >= 0:
            c.setCurrentIndex(idx)
        elif editable:
            c.setEditText(str(current or ""))
        c.setToolTip(tip)
        c.setEnabled(not readonly)
        if editable:
            c.lineEdit().editingFinished.connect(lambda: commit(c.currentText()))
            c.activated.connect(lambda _i: commit(c.currentData() or c.currentText()))
        else:
            c.activated.connect(lambda _i: commit(c.currentData()))
        f.addRow(label, c)
        return c

    def check(self, f, label, value, commit, text="", tip=""):
        c = QCheckBox(text)
        c.setChecked(bool(value))
        c.setToolTip(tip)
        c.toggled.connect(commit)
        f.addRow(label, c)
        return c

    def code(self, layout, label, text, lang, commit, height=140, readonly=False, tip=""):
        if label:
            lab = QLabel(f"<b>{label}</b>")
            lab.setToolTip(tip)
            layout.addWidget(lab)
        ed = CodeEditor(lang, readonly=readonly)
        ed.set_text(text or "")
        ed.setMinimumHeight(height)
        ed.setMaximumHeight(max(height, 600))
        ed.setToolTip(tip)
        if not readonly:
            ed.edited.connect(lambda: commit(ed.text()))
        layout.addWidget(ed)
        return ed

    def tabs(self, key):
        t = QTabWidget()
        t.setDocumentMode(True)
        self.v.addWidget(t)
        self.page._tabs = t
        self.page._key = key
        return t

    def tab_page(self, tabs, title):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(4, 8, 4, 4)
        lay.setSpacing(6)
        tabs.addTab(w, title)
        return lay

    # node property setters ----------------------------------------------------
    def set_prop(self, wf_id, node_id, key, value, desc=None):
        def fn(p):
            wf = p.workflows.get(wf_id)
            if wf and node_id in wf.nodes:
                wf.nodes[node_id].props[key] = value
        self.mutate(desc or f"Edit {key}", fn, key=(node_id, key))

    def set_prop_path(self, wf_id, node_id, path, value):
        def fn(p):
            wf = p.workflows.get(wf_id)
            if not wf or node_id not in wf.nodes:
                return
            d = wf.nodes[node_id].props
            for k in path[:-1]:
                d = d.setdefault(k, {})
            d[path[-1]] = value
        self.mutate(f"Edit {'.'.join(path)}", fn, key=(node_id,) + tuple(path))

    def set_mod(self, mid, attr, value):
        def fn(p):
            m = p.modules.get(mid)
            if m:
                setattr(m, attr, value)
        self.mutate(f"Edit module {attr}", fn, key=(mid, attr))

    def _comment(self, f, wf, node):
        self.line(f, "Comment", node.props.get("comment", ""),
                  lambda t: self.set_prop(wf.id, node.id, "comment", t), "Shown as // comment in the code")

    # pages ---------------------------------------------------------------------
    def _page_unknown(self, wf, node):
        self.header(node.kind, node.kind)

    def _workflow_page(self, wf):
        p = self.doc.project
        if wf.entry:
            self.header(p.name, "process" if False else "subworkflow", "Entry workflow (main.nf)")
        else:
            self.header(wf.name, "subworkflow", f"subworkflows/local/{wf.name.lower()}/main.nf")
        f = self.form()
        if not wf.entry:
            def rename(t, wid=wf.id):
                t = t.strip()
                if not re.match(r"^[A-Za-z_]\w*$", t):
                    self.statusMessage.emit("Subworkflow names must be identifiers (e.g. ALIGN_READS)")
                    return

                def fn(pr):
                    w = pr.workflows[wid]
                    old = w.name
                    w.name = t
                    for ww in pr.workflows.values():
                        for n in ww.nodes.values():
                            if n.kind == "subworkflow" and n.props.get("workflow") == wid and \
                                    n.props.get("alias") in ("", old):
                                n.props["alias"] = t
                self.mutate("Rename subworkflow", fn)
            self.line(f, "Name", wf.name, rename, tip="Subworkflow name, UPPER_CASE by convention")

        def set_desc(t, wid=wf.id):
            self.mutate("Edit description", lambda pr: setattr(pr.workflows[wid], "description", t),
                        key=(wid, "desc"))
        self.line(f, "Description", wf.description, set_desc)
        kinds = {}
        for n in wf.nodes.values():
            kinds[n.kind] = kinds.get(n.kind, 0) + 1
        stats = ", ".join(f"{v} {KIND_LABELS.get(k, k).lower()}{'s' if v > 1 else ''}" for k, v in kinds.items())
        self.hint(f"{len(wf.nodes)} nodes, {len(wf.edges)} connections" + (f" — {stats}" if stats else ""))
        self.hint("<b>Tips</b><br>• Drag items from the Library onto the canvas, or double-click / right-click "
                  "empty canvas to add.<br>• Drag from an output port (right) to an input port (left) to connect; "
                  "drag an input's wire away to disconnect; release on empty canvas to add a connected node."
                  "<br>• Wheel zooms, middle-drag or Alt+drag pans, F fits, Delete removes."
                  "<br>• Port shapes: ● path, ◆ val, ■ tuple. A red ring marks a required input that is not "
                  "connected.")

    def _multi_page(self):
        self.header(f"{len(self.node_ids)} nodes selected", "code")
        self.hint("Use the context menu (right-click) to delete, duplicate, align or extract the selection into a "
                  "new subworkflow.")

    # process -----------------------------------------------------------------
    def _page_process(self, wf, node):
        p = self.doc.project
        mod = p.modules.get(node.props.get("module"))
        if not mod:
            self.header("Missing module", "process")
            return
        alias = node.props.get("alias") or mod.name
        self.header(alias, "process", f"{mod.module_dir()}/main.nf" + (" — nf-core (read-only)" if mod.readonly else ""))
        tabs = self.tabs("process")
        self._call_tab(tabs, wf, node, mod)
        self._module_tabs(tabs, mod)

    def _call_tab(self, tabs, wf, node, mod):
        lay = self.tab_page(tabs, "Call")
        f = self.form(lay)
        props = node.props

        def set_alias(t):
            t = t.strip().upper() or mod.name
            if not PROC_NAME_RE.match(t):
                self.statusMessage.emit("Aliases must be UPPER_CASE identifiers")
                return
            self.set_prop(wf.id, node.id, "alias", t, "Rename call")
        self.line(f, "Alias", props.get("alias") or mod.name, set_alias,
                  tip="Name of this call. Use a different alias to call the same process twice "
                      "(include { X as Y }).")
        self._comment(f, wf, node)
        self.hint("<b>Module options</b> (written to conf/modules.config for this call only)", lay)
        f2 = self.form(lay)
        for key, label, tip in (("ext_args", "ext.args", "Extra command-line arguments; available as $args "
                                 "via task.ext.args. A plain string is quoted; start with { for a closure, "
                                 "e.g. { \"--min ${params.x}\" }"),
                                ("ext_args2", "ext.args2", "Second set of arguments (for piped tools)"),
                                ("ext_args3", "ext.args3", "Third set of arguments"),
                                ("ext_prefix", "ext.prefix", "Output file prefix, e.g. { \"${meta.id}.trim\" }"),
                                ("ext_when", "ext.when", "Groovy condition to skip the process, e.g. "
                                 "{ !params.skip_qc }")):
            self.line(f2, label, props.get(key, ""), lambda t, k=key: self.set_prop(wf.id, node.id, k, t), tip=tip)
        if self.doc.project.config.get("publishing") != "outputs":
            self.hint("<b>Publishing</b>", lay)
            f3 = self.form(lay)
            pub = props.get("publish") or {}
            self.check(f3, "", pub.get("enabled", True),
                       lambda b: self.set_prop_path(wf.id, node.id, ["publish", "enabled"], b),
                       "Publish this call's outputs to --outdir")
            self.line(f3, "Folder", pub.get("path", ""),
                      lambda t: self.set_prop_path(wf.id, node.id, ["publish", "path"], t),
                      placeholder=f"{mod.name.split('_')[0].lower()} (default)",
                      tip="Subfolder under params.outdir")
            self.line(f3, "Pattern", pub.get("pattern", ""),
                      lambda t: self.set_prop_path(wf.id, node.id, ["publish", "pattern"], t),
                      placeholder="all files", tip="Glob of files to publish, e.g. *.html")
            self.combo(f3, "Mode", [("", "params.publish_dir_mode"), "copy", "symlink", "link", "move",
                                    "rellink", "copyNoFollow"], pub.get("mode", ""),
                       lambda d: self.set_prop_path(wf.id, node.id, ["publish", "mode"], d or ""))
        self.hint("<b>Resources for this call</b> (override the module label)", lay)
        f4 = self.form(lay)
        for key, ph in (("cpus", "e.g. 8"), ("memory", "e.g. 16.GB"), ("time", "e.g. 2.h")):
            self.line(f4, key, props.get(key, ""), lambda t, k=key: self.set_prop(wf.id, node.id, k, t), ph)
        ins = input_ports(self.doc.project, wf, node)
        if ins:
            self.hint("<b>Input defaults</b> — expression used when the input is not connected, e.g. "
                      "<code>file(params.fasta)</code> or <code>[]</code> for an optional input", lay)
            f5 = self.form(lay)
            for pi in ins:
                self.line(f5, pi.key, (props.get("defaults") or {}).get(pi.key, ""),
                          lambda t, k=pi.key: self.set_prop_path(wf.id, node.id, ["defaults", k], t),
                          tip=pi.detail)
        self.code(lay, "Extra config (inside withName)", props.get("config_extra", ""), "config",
                  lambda t: self.set_prop(wf.id, node.id, "config_extra", t), 70,
                  tip="Any process settings for this call, e.g. containerOptions = '--gpus all'")

    def _module_page(self, mod, standalone=False):
        self.header(mod.name, "process", f"{mod.module_dir()}/main.nf" + (" — nf-core (read-only)" if mod.readonly else ""))
        uses = self.doc.project.module_usage(mod.id)
        self.hint(f"Used by {len(uses)} call(s)" + (": " + ", ".join(f"{w.name}/{n.props.get('alias')}"
                                                                       for w, n in uses) if uses else ""))
        tabs = self.tabs("module")
        self._module_tabs(tabs, mod)

    def _module_tabs(self, tabs, mod):
        ro = mod.readonly
        mid = mod.id
        # Module (interface + directives)
        lay = self.tab_page(tabs, "Module")
        if ro:
            box = QHBoxLayout()
            self.hint("This is an nf-core module and is exported unchanged. Fork it to edit a local copy.", lay)
            b = QPushButton(icon("edit-copy"), "Fork to local module")
            b.clicked.connect(lambda: self._fork(mid))
            box.addWidget(b)
            box.addStretch(1)
            lay.addLayout(box)
        f = self.form(lay)

        def rename(t):
            t = t.strip().upper()
            if not PROC_NAME_RE.match(t):
                self.statusMessage.emit("Process names must be UPPER_CASE identifiers")
                return
            if self.doc.project.module_by_name(t) and self.doc.project.module_by_name(t).id != mid:
                self.statusMessage.emit(f"A module named {t} already exists")
                return

            def fn(p):
                m = p.modules[mid]
                old = m.name
                m.name = t
                for w, n in p.module_usage(mid):
                    if n.props.get("alias") in ("", old):
                        n.props["alias"] = t
            self.mutate("Rename module", fn)
        self.line(f, "Name", mod.name, rename, readonly=ro)
        self.line(f, "Description", mod.description, lambda t: self.set_mod(mid, "description", t), readonly=ro)
        labels = [lab.get("label") for lab in self.doc.project.config.get("labels", []) if lab.get("label")]
        self.combo(f, "Label", [("", "(none)")] + labels + ["error_ignore", "error_retry"], mod.label,
                   lambda d: self.set_mod(mid, "label", d or ""), editable=True, readonly=ro,
                   tip="Resource class defined in conf/base.config (Pipeline › Resources)")
        self.line(f, "tag", mod.tag, lambda t: self.set_mod(mid, "tag", t), '"$meta.id"',
                  "Label shown for each task in the log, e.g. \"$meta.id\"", readonly=ro)
        for attr, label, ph in (("cpus", "cpus", "from label"), ("memory", "memory", "from label"),
                                ("time", "time", "from label"), ("error_strategy", "errorStrategy", "from config"),
                                ("max_retries", "maxRetries", ""), ("cache", "cache", "true")):
            self.line(f, label, getattr(mod, attr), lambda t, a=attr: self.set_mod(mid, a, t), ph, readonly=ro)
        self.hint("<b>Software</b>", lay)
        f2 = self.form(lay)
        self.line(f2, "Container", mod.container, lambda t: self.set_mod(mid, "container", t),
                  "biocontainers/tool:1.0--h0000000_0", "Docker/OCI image (docker, podman, wave)", readonly=ro)
        self.line(f2, "Singularity", mod.container_singularity,
                  lambda t: self.set_mod(mid, "container_singularity", t),
                  "https://depot.galaxyproject.org/singularity/tool:1.0--h0000000_0",
                  "Image used by singularity/apptainer profiles", readonly=ro)
        self.line(f2, "Conda", mod.conda, lambda t: self.set_mod(mid, "conda", t), "bioconda::tool=1.0",
                  readonly=ro)
        if not ro:
            row = QHBoxLayout()
            b = QPushButton(icon("edit-find", "system-search"), "Find biocontainer…")
            b.setToolTip("Look up image tags on quay.io/biocontainers and fill container, singularity and conda")
            b.clicked.connect(lambda: self.requestContainerLookup.emit(mid))
            row.addWidget(b)
            row.addStretch(1)
            lay.addLayout(row)
        self.hint("<b>Inputs</b> — one declaration per line, e.g. <code>tuple val(meta), path(reads)</code>, "
                  "<code>path index</code>, <code>val(threshold)</code>, <code>each mode</code>", lay)
        self.code(lay, "", "\n".join(mod.inputs), "nextflow",
                  lambda t: self.set_mod(mid, "inputs", [x.strip() for x in t.split("\n") if x.strip()]), 80,
                  readonly=ro)
        self.hint("<b>Outputs</b> — e.g. <code>tuple val(meta), path(\"*.bam\"), emit: bam</code>, "
                  "<code>path \"versions.yml\", emit: versions</code>; options: <code>optional: true</code>, "
                  "<code>topic: name</code>", lay)
        self.code(lay, "", "\n".join(mod.outputs), "nextflow",
                  lambda t: self.set_mod(mid, "outputs", [x.strip() for x in t.split("\n") if x.strip()]), 90,
                  readonly=ro)
        names_in = ", ".join(decl_input_names(mod.inputs)) or "—"
        names_out = ", ".join(decl_output_names(mod.outputs)) or "—"
        self.hint(f"Ports: in <b>{names_in}</b> · out <b>{names_out}</b>", lay)
        self.code(lay, "Extra directives", mod.extra_directives, "nextflow",
                  lambda t: self.set_mod(mid, "extra_directives", t), 60, readonly=ro,
                  tip="Any other directives, one per line, e.g. accelerator 1, type: 'nvidia-tesla-t4'")
        f3 = self.form(lay)
        self.line(f3, "when", mod.when, lambda t: self.set_mod(mid, "when", t),
                  "task.ext.when == null || task.ext.when", readonly=ro)

        # Script
        lay = self.tab_page(tabs, "Script")
        f = self.form(lay)
        self.combo(f, "Kind", [("script", "script: (bash, default)"), ("shell", "shell: (legacy, !{var})"),
                               ("exec", "exec: (native Groovy)"), ("raw", "script: (raw Groovy block)")],
                   mod.kind, lambda d: self.set_mod(mid, "kind", d), readonly=ro)
        if mod.kind in ("script", "shell", "raw"):
            self.code(lay, "Groovy preamble" if mod.kind != "raw" else "Script block (raw)", mod.preamble,
                      "groovy", lambda t: self.set_mod(mid, "preamble", t), 80, readonly=ro,
                      tip="Groovy statements evaluated before the command, e.g. def args = task.ext.args ?: ''")
        if mod.kind != "raw":
            self.code(lay, "Command" if mod.kind != "exec" else "Groovy code", mod.script,
                      "bash" if mod.kind != "exec" else "groovy",
                      lambda t: self.set_mod(mid, "script", t), 220, readonly=ro,
                      tip="Bash with Nextflow interpolation: $var / ${expr} are Nextflow values; "
                          "escape shell variables as \\$VAR")
            if not ro:
                row = QHBoxLayout()
                for action, text, ic in (("draft", "Draft with local AI…", "tools-wizard"),
                                         ("explain", "Explain", "help-about"),
                                         ("stub", "Generate stub", "document-new")):
                    b = QPushButton(icon(ic), text)
                    b.clicked.connect(lambda _c=False, a=action: self.requestAssistant.emit(mid, a))
                    row.addWidget(b)
                row.addStretch(1)
                lay.addLayout(row)
        if mod.kind != "exec":
            self.code(lay, "Stub preamble", mod.stub_preamble, "groovy",
                      lambda t: self.set_mod(mid, "stub_preamble", t), 50, readonly=ro)
            self.code(lay, "Stub (used with -stub)", mod.stub, "bash", lambda t: self.set_mod(mid, "stub", t), 90,
                      readonly=ro, tip="Commands that create empty outputs quickly, for wiring tests")
        # Docs
        lay = self.tab_page(tabs, "Docs")
        f = self.form(lay)
        self.line(f, "Category", mod.category, lambda t: self.set_mod(mid, "category", t), readonly=ro)
        self.line(f, "Keywords", ", ".join(mod.keywords),
                  lambda t: self.set_mod(mid, "keywords", [x.strip() for x in t.split(",") if x.strip()]),
                  readonly=ro)
        for t in mod.tools:
            links = " · ".join(f"<a href='{t[k]}'>{k}</a>" for k in ("homepage", "doi") if t.get(k))
            self.hint(f"<b>{t.get('name', '')}</b> {links}<br>{t.get('description', '')}", lay)
        uses = self.doc.project.module_usage(mid)
        self.hint("Used by: " + (", ".join(f"{w.name} › {n.props.get('alias')}" for w, n in uses) or "nothing"), lay)

    def _fork(self, mid):
        def fn(p):
            m = p.modules[mid]
            m.source = "local"
            m.files = {}
            m.nfcore_path = ""
        self.doc.mutate("Fork nf-core module", fn)
        self.statusMessage.emit("Module forked: it now lives in modules/local and is fully editable")

    # source -----------------------------------------------------------------
    def _page_source(self, wf, node):
        p = node.props
        fac = p.get("factory", "custom")
        self.header(p.get("name", "ch"), "source", FACTORIES.get(fac, {}).get("doc", ""))
        f = self.form()
        self.line(f, "Variable", p.get("name", ""), lambda t: self.set_prop(wf.id, node.id, "name", t.strip()),
                  "ch_reads")
        self.combo(f, "Factory", [(k, v["label"]) for k, v in FACTORIES.items()], fac,
                   lambda d: self._set_factory(wf, node, d))
        if fac not in ("empty",):
            self.line(f, "Argument" if fac != "samplesheet" else "CSV path", p.get("arg", ""),
                            lambda t: self.set_prop(wf.id, node.id, "arg", t),
                            FACTORIES.get(fac, {}).get("arg", ""),
                            "Groovy expression, usually params.something")
            m = re.match(r"^params\.(\w+)$", (p.get("arg") or "").strip())
            if m and not self.doc.project.param(m.group(1)):
                b = QPushButton(icon("list-add"), f"Declare params.{m.group(1)}")
                b.clicked.connect(lambda: self.requestNewParam.emit(m.group(1)))
                f.addRow("", b)
        if fac in ("fromFilePairs", "fromPath", "file", "fromSRA"):
            self.line(f, "Options", p.get("options", ""), lambda t: self.set_prop(wf.id, node.id, "options", t),
                      "checkIfExists: true", "Named options, e.g. checkIfExists: true, size: 1, hidden: false")
        if fac in ("fromFilePairs", "fromSRA"):
            self.check(f, "", p.get("meta", True), lambda b: self.set_prop(wf.id, node.id, "meta", b),
                       "Wrap the sample id in a meta map [id:, single_end:]",
                       "nf-core modules expect [meta, reads] with meta.id")
        if fac in ("fromPath", "watchPath"):
            self.check(f, "", p.get("meta", False), lambda b: self.set_prop(wf.id, node.id, "meta", b),
                       "Emit [meta, file] with meta.id = file name")
        if fac == "samplesheet":
            self._samplesheet_editor(wf, node)
        self.code(self.v, "Extra operators (chained)", p.get("chain", ""), "groovy",
                  lambda t: self.set_prop(wf.id, node.id, "chain", t), 60,
                  tip="Appended to the factory, e.g. .filter { meta, reads -> meta.id != 'skip' }")
        f2 = self.form()
        self._comment(f2, wf, node)

    def _set_factory(self, wf, node, fac):
        def fn(p):
            n = p.workflows[wf.id].nodes[node.id]
            n.props["factory"] = fac
            d = FACTORIES.get(fac, {})
            if not n.props.get("arg") or n.props.get("arg") in [v["arg"] for v in FACTORIES.values()]:
                n.props["arg"] = d.get("arg", "")
            n.props["options"] = d.get("options", "")
            if fac == "samplesheet" and not n.props.get("columns"):
                from .examples import READS_COLS
                import copy
                n.props["columns"] = copy.deepcopy(READS_COLS)
                n.props["id_column"] = "sample"
        self.mutate("Change channel factory", fn)
        self.refresh()

    def _samplesheet_editor(self, wf, node):
        p = node.props
        cols = p.get("columns") or []
        self.hint("<b>Columns</b> — the ID column becomes meta.id; <i>meta</i> columns are added to the meta map; "
                  "<i>file</i> columns are staged as files. Two file columns named like fastq_1/fastq_2 also set "
                  "meta.single_end. Generates assets/schema_input.json.")
        f = self.form()
        self.combo(f, "ID column", [c["name"] for c in cols], p.get("id_column", ""),
                   lambda d: self.set_prop(wf.id, node.id, "id_column", d))
        self.line(f, "Separator", p.get("sep", ","), lambda t: self.set_prop(wf.id, node.id, "sep", t or ","))
        tbl = QTableWidget(len(cols), 5)
        tbl.setHorizontalHeaderLabels(["Column", "Type", "Meta", "Required", "Pattern"])
        tbl.verticalHeader().setVisible(False)
        tbl.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        tbl.horizontalHeader().setSectionResizeMode(4, QHeaderView.Stretch)
        types = ["string", "file", "integer", "number", "boolean"]

        def commit():
            out = []
            for r in range(tbl.rowCount()):
                name = (tbl.item(r, 0).text() if tbl.item(r, 0) else "").strip()
                if not name:
                    continue
                out.append({"name": name, "type": tbl.cellWidget(r, 1).currentText(),
                            "meta": tbl.cellWidget(r, 2).isChecked(),
                            "required": tbl.cellWidget(r, 3).isChecked(),
                            "pattern": tbl.item(r, 4).text() if tbl.item(r, 4) else ""})
            self.mutate("Edit samplesheet columns", lambda pr: pr.workflows[wf.id].nodes[node.id].props.__setitem__(
                "columns", out), key=(node.id, "columns"))

        def fill_row(r, c):
            tbl.setItem(r, 0, QTableWidgetItem(c.get("name", "")))
            cb = QComboBox()
            cb.addItems(types)
            cb.setCurrentText(c.get("type", "string"))
            cb.currentTextChanged.connect(lambda _t: commit())
            tbl.setCellWidget(r, 1, cb)
            for col, key in ((2, "meta"), (3, "required")):
                chk = QCheckBox()
                chk.setChecked(bool(c.get(key)))
                chk.toggled.connect(lambda _b: commit())
                tbl.setCellWidget(r, col, chk)
            tbl.setItem(r, 4, QTableWidgetItem(c.get("pattern", "")))

        for r, c in enumerate(cols):
            fill_row(r, c)
        tbl.itemChanged.connect(lambda _i: commit())
        tbl.setMinimumHeight(60 + 30 * max(2, len(cols)))
        self.v.addWidget(tbl)
        row = QHBoxLayout()
        add = QPushButton(icon("list-add"), "Add column")

        def add_col():
            tbl.blockSignals(True)
            r = tbl.rowCount()
            tbl.insertRow(r)
            fill_row(r, {"name": f"column{r + 1}", "type": "string", "meta": True})
            tbl.blockSignals(False)
            commit()
        add.clicked.connect(add_col)
        rm = QPushButton(icon("list-remove"), "Remove selected")

        def rm_col():
            rows = sorted({i.row() for i in tbl.selectedIndexes()}, reverse=True)
            for r in rows:
                tbl.removeRow(r)
            commit()
        rm.clicked.connect(rm_col)
        row.addWidget(add)
        row.addWidget(rm)
        row.addStretch(1)
        self.v.addLayout(row)

    # operator -------------------------------------------------------------------
    def _page_operator(self, wf, node):
        p = node.props
        op = p.get("op", "custom")
        spec = OPERATORS.get(op, OPERATORS["custom"])
        self.header(p.get("var", "ch"), "operator", f".{op}() — {spec.doc}")
        f = self.form()
        self.line(f, "Variable", p.get("var", ""), lambda t: self.set_prop(wf.id, node.id, "var", t.strip()),
                  "ch_result")
        cats = {}
        for o in OPERATORS.values():
            cats.setdefault(o.category, []).append(o.name)
        items = []
        for cat in sorted(cats):
            for name in sorted(cats[cat]):
                items.append((name, f"{name}  ({cat})"))
        self.combo(f, "Operator", items, op, lambda d: self._set_op(wf, node, d))
        if spec.variadic:
            sp = QSpinBox()
            sp.setRange(2, 32)
            sp.setValue(int(p.get("n_inputs", 2) or 2))
            sp.valueChanged.connect(lambda v: self.set_prop(wf.id, node.id, "n_inputs", v, "Change inputs"))
            f.addRow("Inputs", sp)
        args = p.get("args") or {}
        for nm, dflt, kind in spec.positional + spec.named:
            tip = {"str": "string (quoted automatically)", "bool": "true / false", "int": "number",
                   "raw": "Groovy expression"}.get(kind, "")
            self.line(f, nm + (":" if (nm, dflt, kind) in spec.named else ""), args.get(nm, ""),
                      lambda t, k=nm: self.set_prop_path(wf.id, node.id, ["args", k], t), dflt, tip)
        if spec.closure != "none":
            self.code(self.v, "Closure" + (" (required)" if spec.closure == "required" else " (optional)"),
                      p.get("closure", ""), "groovy", lambda t: self.set_prop(wf.id, node.id, "closure", t), 90,
                      tip=f"Full closure including braces, e.g. {spec.closure_default or '{ it -> it }'}")
            if spec.closure_default and not p.get("closure"):
                self.hint(f"Default: <code>{spec.closure_default}</code>")
        if spec.labels:
            self._labels_editor(wf, node, op)
        if op == "custom":
            self.code(self.v, "Operator chain", p.get("chain", ""), "groovy",
                      lambda t: self.set_prop(wf.id, node.id, "chain", t), 110,
                      tip="e.g. .map { meta, f -> [meta.id, f] }.groupTuple()")
        f2 = self.form()
        self._comment(f2, wf, node)

    def _set_op(self, wf, node, op):
        def fn(pr):
            n = pr.workflows[wf.id].nodes[node.id]
            n.props["op"] = op
            spec = OPERATORS[op]
            if spec.labels and not n.props.get("labels"):
                n.props["labels"] = [["first", "true"]] if op == "branch" else [["a", "it"], ["b", "it"]]
                n.props.setdefault("params", "it")
            valid = {k for k in (["in"] + spec.extra_inputs)}
            if spec.variadic:
                valid |= {f"in{i}" for i in range(2, 33)}
            wfo = pr.workflows[wf.id]
            wfo.edges = [e for e in wfo.edges if not (e.dst == node.id and e.dst_port not in valid)]
        self.mutate("Change operator", fn)
        self.refresh()

    def _labels_editor(self, wf, node, op):
        p = node.props
        f = self.form()
        self.line(f, "Closure params", p.get("params", "it"), lambda t: self.set_prop(wf.id, node.id, "params", t),
                  "meta, reads", "Names for the item's elements, e.g. meta, reads")
        self.hint("<b>Outputs</b> — one per line as <code>label: " + (
            "condition</code>. Items go to the first label whose condition is true; use <code>true</code> as "
            "a catch-all." if op == "branch" else "expression</code>. Every item is sent to every output."))
        text = "\n".join(f"{lab}: {cond}" for lab, cond in p.get("labels", []))

        def commit(t):
            rows = []
            for ln in t.split("\n"):
                m = re.match(r"^\s*([A-Za-z_]\w*)\s*:\s*(.*)$", ln)
                if m:
                    rows.append([m.group(1), m.group(2).strip()])
            self.set_prop(wf.id, node.id, "labels", rows, "Edit branch outputs")
        self.code(self.v, "", text, "groovy", commit, 90)
        self.code(self.v, "Statements before the labels (optional)", p.get("pre", ""), "groovy",
                  lambda t: self.set_prop(wf.id, node.id, "pre", t), 50)

    # subworkflow ----------------------------------------------------------------
    def _page_subworkflow(self, wf, node):
        pr = self.doc.project
        sub = pr.workflows.get(node.props.get("workflow"))
        self.header(node.props.get("alias") or (sub.name if sub else "?"), "subworkflow",
                    sub.description if sub else "Missing subworkflow")
        f = self.form()
        self.combo(f, "Workflow", [(w.id, w.name) for w in pr.subworkflows() if w.id != wf.id],
                   node.props.get("workflow"), lambda d: self.set_prop(wf.id, node.id, "workflow", d))
        self.line(f, "Alias", node.props.get("alias", ""),
                  lambda t: self.set_prop(wf.id, node.id, "alias", t.strip()), sub.name if sub else "")
        self._comment(f, wf, node)
        if sub:
            b = QPushButton(icon("go-next", "document-open"), f"Open {sub.name}")
            b.clicked.connect(lambda: self.openWorkflow.emit(sub.id))
            self.v.addWidget(b)
            ins = input_ports(pr, wf, node)
            if ins:
                self.hint("<b>Input defaults</b> (used when not connected)")
                f2 = self.form()
                for pi in ins:
                    self.line(f2, pi.key, (node.props.get("defaults") or {}).get(pi.key, ""),
                              lambda t, k=pi.key: self.set_prop_path(wf.id, node.id, ["defaults", k], t))

    # workflow I/O --------------------------------------------------------------
    def _io_common(self, wf, node, with_index=True):
        f = self.form()
        self.line(f, "Name", node.props.get("name", ""), lambda t: self._rename_io(wf.id, node.id, t.strip()))
        if with_index:
            sp = QSpinBox()
            sp.setRange(0, 99)
            sp.setValue(int(node.props.get("index", 0) or 0))
            sp.setToolTip("Position in the subworkflow call signature (take) or emit list")
            sp.valueChanged.connect(lambda v: self.set_prop(wf.id, node.id, "index", v, "Reorder"))
            f.addRow("Order", sp)
        return f

    def _rename_io(self, wf_id, node_id, new):
        def fn(p):
            from .actions import rename_io
            rename_io(p, wf_id, node_id, new)
        self.mutate("Rename", fn, key=(node_id, "name"))

    def _page_take(self, wf, node):
        self.header(node.props.get("name", "in"), "take", "A subworkflow input channel (take:)")
        f = self._io_common(wf, node)
        self.combo(f, "Shape", ["any", "tuple(val,path)", "path", "val", "tuple(val,path,path)"],
                   node.props.get("shape", "any"), lambda d: self.set_prop(wf.id, node.id, "shape", d),
                   editable=True, tip="Used for connection checks")
        self.line(f, "Comment", node.props.get("comment", ""),
                  lambda t: self.set_prop(wf.id, node.id, "comment", t), "channel: [ val(meta), [ reads ] ]")

    def _page_emit(self, wf, node):
        self.header(node.props.get("name", "out"), "emit", "A subworkflow output (emit:)")
        self._io_common(wf, node)

    def _page_publish(self, wf, node):
        self.header(node.props.get("name", "out"), "publish",
                    "Workflow output (publish: section + output block, Nextflow ≥ 25.10). Enable 'workflow "
                    "outputs' publishing in Pipeline settings.")
        f = self._io_common(wf, node, with_index=False)
        self.line(f, "Path", node.props.get("path", ""), lambda t: self.set_prop(wf.id, node.id, "path", t),
                  "folder under outputDir, or a closure { meta, f -> ... }")
        self.line(f, "Index file", node.props.get("index", ""), lambda t: self.set_prop(wf.id, node.id, "index", t),
                  "e.g. samples.csv", "Writes an index (CSV/JSON/YAML) of the published values")
        self.code(self.v, "Extra output directives", node.props.get("extra", ""), "groovy",
                  lambda t: self.set_prop(wf.id, node.id, "extra", t), 50)

    def _page_code(self, wf, node):
        p = node.props
        self.header(p.get("title") or "code", "code",
                    "Free-form Groovy in the workflow body. Inputs are channel variables available to the code; "
                    "outputs are variables it defines.")
        f = self.form()
        self.line(f, "Title", p.get("title", ""), lambda t: self.set_prop(wf.id, node.id, "title", t))

        def names(t):
            return [x.strip() for x in t.split(",") if x.strip()]
        self.line(f, "Inputs", ", ".join(p.get("inputs", [])),
                  lambda t: self.set_prop(wf.id, node.id, "inputs", names(t)), "ch_a, ch_b")
        self.line(f, "Outputs", ", ".join(p.get("outputs", [])),
                  lambda t: self.set_prop(wf.id, node.id, "outputs", names(t)), "ch_result")
        self._comment(f, wf, node)
        self.code(self.v, "Code", p.get("body", ""), "groovy", lambda t: self.set_prop(wf.id, node.id, "body", t), 220)
