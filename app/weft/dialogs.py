"""Dialogs: settings, biocontainer lookup, new project gallery."""
from __future__ import annotations

import json
import os
import re

from PySide6.QtCore import QUrl, Qt
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QSpinBox,
                               QToolButton, QVBoxLayout)

from .examples import EXAMPLES
from .theme import icon


class SettingsDialog(QDialog):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.s = settings
        self.setWindowTitle("Weft settings")
        self.resize(640, 420)
        lay = QVBoxLayout(self)
        f = QFormLayout()
        lay.addLayout(f)

        def path_row(key, default, directory=False):
            e = QLineEdit(settings.value(key, default))
            b = QToolButton()
            b.setIcon(icon("document-open-folder" if directory else "document-open"))

            def browse():
                if directory:
                    d = QFileDialog.getExistingDirectory(self, key, e.text() or os.path.expanduser("~"))
                else:
                    d, _ = QFileDialog.getOpenFileName(self, key, e.text() or os.path.expanduser("~"))
                if d:
                    e.setText(d)
            b.clicked.connect(browse)
            h = QHBoxLayout()
            h.addWidget(e)
            h.addWidget(b)
            return e, h

        self.nf, h = path_row("nextflow_path", "")
        self.nf.setPlaceholderText("auto-detect on PATH")
        f.addRow("Nextflow executable", h)
        self.java, h = path_row("java_home", "", True)
        self.java.setPlaceholderText("system default")
        f.addRow("JAVA_HOME", h)
        self.nfc, h = path_row("nfcore_modules_dir", os.path.expanduser("~/.cache/weft/nf-core-modules"), True)
        f.addRow("nf-core modules clone", h)
        self.theme = QComboBox()
        self.theme.addItems(["system", "dark", "light"])
        self.theme.setCurrentText(settings.value("theme", "system"))
        f.addRow("Theme (restart)", self.theme)
        self.snap = QCheckBox("Snap nodes to grid")
        self.snap.setChecked(settings.value("snap", "true") in ("true", True))
        f.addRow("", self.snap)
        self.autosave = QSpinBox()
        self.autosave.setRange(0, 60)
        self.autosave.setSuffix(" min (0 = off)")
        self.autosave.setValue(int(settings.value("autosave_min", 2)))
        f.addRow("Autosave", self.autosave)
        f.addRow(QLabel("<b>Local AI</b> — OpenAI-compatible endpoint on this machine or your LAN only"))
        self.ai = QLineEdit(settings.value("ai_endpoint", "http://127.0.0.1:8080/v1"))
        f.addRow("Endpoint", self.ai)
        self.model = QLineEdit(settings.value("ai_model", ""))
        self.model.setPlaceholderText("optional model alias")
        f.addRow("Model", self.model)
        self.timeout = QSpinBox()
        self.timeout.setRange(10, 3600)
        self.timeout.setSuffix(" s")
        self.timeout.setValue(int(settings.value("ai_timeout", 600)))
        f.addRow("Timeout", self.timeout)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._save)
        bb.rejected.connect(self.reject)
        lay.addStretch(1)
        lay.addWidget(bb)

    def _save(self):
        s = self.s
        s.setValue("nextflow_path", self.nf.text().strip())
        s.setValue("java_home", self.java.text().strip())
        s.setValue("nfcore_modules_dir", self.nfc.text().strip())
        s.setValue("theme", self.theme.currentText())
        s.setValue("snap", "true" if self.snap.isChecked() else "false")
        s.setValue("autosave_min", self.autosave.value())
        s.setValue("ai_endpoint", self.ai.text().strip())
        s.setValue("ai_model", self.model.text().strip())
        s.setValue("ai_timeout", self.timeout.value())
        self.accept()


class ContainerLookupDialog(QDialog):
    """Find biocontainers image tags on quay.io (network) and fill a module's software fields."""

    def __init__(self, tool_guess: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Find biocontainer")
        self.resize(560, 520)
        self.result = None
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("Queries quay.io/biocontainers for image tags of a bioconda package. "
                             "The matching Galaxy singularity image and conda spec are filled too."))
        row = QHBoxLayout()
        self.tool = QLineEdit(tool_guess)
        self.tool.setPlaceholderText("bioconda package, e.g. samtools")
        self.tool.returnPressed.connect(self.search)
        b = QPushButton(icon("edit-find", "system-search"), "Search")
        b.clicked.connect(self.search)
        row.addWidget(self.tool)
        row.addWidget(b)
        lay.addLayout(row)
        self.status = QLabel("")
        self.status.setObjectName("hint")
        lay.addWidget(self.status)
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(lambda _i: self._accept())
        lay.addWidget(self.list)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.nam = QNetworkAccessManager(self)
        if tool_guess:
            self.search()

    def search(self):
        tool = self.tool.text().strip().lower()
        if not re.match(r"^[a-z0-9][a-z0-9._-]*$", tool):
            self.status.setText("Enter a bioconda package name")
            return
        self.status.setText(f"Searching quay.io/biocontainers/{tool}…")
        self.list.clear()
        req = QNetworkRequest(QUrl(f"https://quay.io/api/v1/repository/biocontainers/{tool}/tag/"
                                   f"?limit=100&onlyActiveTags=true"))
        req.setTransferTimeout(20000)
        reply = self.nam.get(req)
        reply.finished.connect(lambda: self._got(reply, tool))

    def _got(self, reply, tool):
        data = bytes(reply.readAll()).decode("utf-8", "replace")
        err = reply.error()
        reply.deleteLater()
        if err != QNetworkReply.NoError:
            self.status.setText(f"Not found or offline ({reply.errorString()})")
            return
        try:
            tags = [t["name"] for t in json.loads(data).get("tags", []) if "--" in t["name"]]
        except (ValueError, KeyError):
            tags = []
        tags = [t for t in tags if not re.search(r"-(amd64|arm64|aarch64)$", t)]

        def key(t):
            v = t.split("--")[0]
            return [int(p) if p.isdigit() else 0 for p in re.split(r"[._-]", v)]
        tags.sort(key=key, reverse=True)
        for t in tags:
            it = QListWidgetItem(f"{tool}:{t}")
            it.setData(Qt.UserRole, (tool, t))
            self.list.addItem(it)
        if tags:
            self.list.setCurrentRow(0)
        self.status.setText(f"{len(tags)} tags (newest first)" if tags else "No tags found")

    def _accept(self):
        it = self.list.currentItem()
        if not it:
            self.reject()
            return
        tool, tag = it.data(Qt.UserRole)
        self.result = {"container": f"biocontainers/{tool}:{tag}",
                       "container_singularity": f"https://depot.galaxyproject.org/singularity/{tool}:{tag}",
                       "conda": f"bioconda::{tool}={tag.split('--')[0]}"}
        self.accept()


class NewProjectDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("New pipeline")
        self.resize(620, 420)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel("<b>Start from</b>"))
        self.list = QListWidget()
        it = QListWidgetItem(icon("document-new"), "Empty pipeline")
        it.setData(Qt.UserRole, "")
        self.list.addItem(it)
        for title, fn in EXAMPLES.items():
            p = fn()
            it = QListWidgetItem(icon("run-build", "applications-science"), f"{title}")
            it.setToolTip(p.description)
            it.setData(Qt.UserRole, title)
            self.list.addItem(it)
        self.list.setCurrentRow(1)
        self.list.itemDoubleClicked.connect(lambda _i: self.accept())
        self.desc = QLabel("")
        self.desc.setWordWrap(True)
        self.desc.setObjectName("hint")
        self.list.currentItemChanged.connect(lambda it, _p: self.desc.setText(it.toolTip() if it else ""))
        lay.addWidget(self.list)
        lay.addWidget(self.desc)
        f = QFormLayout()
        self.name = QLineEdit("")
        self.name.setPlaceholderText("keep template name")
        f.addRow("Pipeline name", self.name)
        lay.addLayout(f)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def build(self):
        from .model import Project
        key = self.list.currentItem().data(Qt.UserRole) if self.list.currentItem() else ""
        p = EXAMPLES[key]() if key else Project.new("my-pipeline")
        if self.name.text().strip():
            p.name = self.name.text().strip()
        return p
