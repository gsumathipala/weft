"""Optional helper backed by a LOCAL OpenAI-compatible endpoint (llama.cpp, etc.).

Only loopback or private-network endpoints are accepted: no pipeline code or
task logs are ever sent to a third-party service.
"""
from __future__ import annotations

import ipaddress
import json
import re
from urllib.parse import urlparse

from PySide6.QtCore import QByteArray, QObject, QTimer, QUrl, Signal
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit,
                               QPushButton, QTextBrowser, QVBoxLayout)

from .codegen import gen_module
from .nfparse import parse_decl, parse_processes

SYSTEM = ("You are an expert Nextflow DSL2 and bioinformatics engineer. Write processes in nf-core style: "
          "tuple val(meta) inputs where appropriate, `def args = task.ext.args ?: ''` and "
          "`def prefix = task.ext.prefix ?: \"${meta.id}\"`, outputs with emit: names, a versions.yml output, "
          "use $task.cpus for threads, escape shell variables as \\$VAR inside the script string, and include a "
          "stub: block that creates empty output files. Be concise and correct.")


def is_local_endpoint(url: str) -> bool:
    try:
        host = urlparse(url).hostname or ""
    except ValueError:
        return False
    if host in ("localhost", "localhost.localdomain"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_private or ip.is_link_local
    except ValueError:
        return host.endswith((".local", ".lan", ".home.arpa"))


def strip_thinking(text: str) -> str:
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()


def generate_stub(mod) -> str:
    """Deterministic stub: create every declared output."""
    lines = []
    for ln in mod.outputs:
        d = parse_decl(ln)
        if not d:
            continue
        for part in d.parts:
            if part.kind != "path":
                continue
            arg = part.arg.split(",")[0].strip()
            if re.match(r"^[A-Za-z_]\w*$", arg):
                continue  # passes an input through
            name = arg.strip("'\"")
            if name == "versions.yml":
                continue
            name = name.replace("**", "*").replace("*", "${prefix}")
            name = re.sub(r"\{([^,}]+),[^}]*\}", r"\1", name)
            name = name.replace("?", "x")
            base = name.rsplit("/", 1)[-1]
            if "/" in name:
                lines.append(f"mkdir -p {name.rsplit('/', 1)[0]}")
            if name.endswith(".gz"):
                lines.append(f'echo "" | gzip > {name}')
            elif "." not in base or name.endswith("/"):
                lines.append(f"mkdir -p {name}")
            else:
                lines.append(f"touch {name}")
    if any("versions.yml" in x for x in mod.outputs):
        lines += ["cat <<-END_VERSIONS > versions.yml", '"${task.process}":', "    tool: stub", "END_VERSIONS"]
    return "\n".join(lines) + "\n"


class LocalLLM(QObject):
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.nam = QNetworkAccessManager(self)
        self.reply = None

    def endpoint(self):
        return (self.settings.value("ai_endpoint", "http://127.0.0.1:8080/v1") or "").rstrip("/")

    def ask(self, prompt: str, system: str = SYSTEM, max_tokens: int = 4096):
        url = self.endpoint()
        if not url:
            self.failed.emit("No local model endpoint configured (Settings › Local AI).")
            return
        if not is_local_endpoint(url):
            self.failed.emit(f"Refusing to send data to {url}: only local or private-network endpoints are "
                             "allowed.")
            return
        req = QNetworkRequest(QUrl(url + "/chat/completions"))
        req.setHeader(QNetworkRequest.ContentTypeHeader, "application/json")
        req.setRawHeader(b"Authorization", b"Bearer local")
        req.setTransferTimeout(int(self.settings.value("ai_timeout", 600)) * 1000)
        body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                "temperature": 0.2, "max_tokens": max_tokens, "stream": False}
        model = self.settings.value("ai_model", "")
        if model:
            body["model"] = model
        self.reply = self.nam.post(req, QByteArray(json.dumps(body).encode()))
        self.reply.finished.connect(self._finished)

    def cancel(self):
        if self.reply is not None:
            self.reply.abort()

    def _finished(self):
        r = self.reply
        self.reply = None
        if r is None:
            return
        data = bytes(r.readAll()).decode("utf-8", "replace")
        if r.error() != QNetworkReply.NoError:
            self.failed.emit(f"{r.errorString()}\n{data[:500]}")
            r.deleteLater()
            return
        r.deleteLater()
        try:
            j = json.loads(data)
            msg = j["choices"][0]["message"]
            text = msg.get("content") or ""
        except (ValueError, KeyError, IndexError):
            self.failed.emit("Unexpected response: " + data[:500])
            return
        self.done.emit(strip_thinking(text))


class AssistantDialog(QDialog):
    def __init__(self, llm: LocalLLM, title: str, prompt: str, intro: str = "", parent=None,
                 on_apply=None, apply_label="Apply"):
        super().__init__(parent)
        self.llm = llm
        self.on_apply = on_apply
        self.setWindowTitle(title)
        self.resize(900, 700)
        lay = QVBoxLayout(self)
        lab = QLabel(intro or f"Local model at <code>{llm.endpoint()}</code>. Nothing leaves this machine.")
        lab.setWordWrap(True)
        lay.addWidget(lab)
        self.prompt = QPlainTextEdit(prompt)
        self.prompt.setMaximumHeight(180)
        lay.addWidget(self.prompt)
        row = QHBoxLayout()
        self.go = QPushButton("Ask")
        self.go.setObjectName("primary")
        self.go.clicked.connect(self._ask)
        self.cancel = QPushButton("Cancel request")
        self.cancel.setEnabled(False)
        self.cancel.clicked.connect(llm.cancel)
        self.status = QLabel("")
        row.addWidget(self.go)
        row.addWidget(self.cancel)
        row.addWidget(self.status, 1)
        lay.addLayout(row)
        self.out = QTextBrowser()
        self.out.setOpenExternalLinks(True)
        lay.addWidget(self.out, 1)
        bb = QDialogButtonBox()
        self.apply_btn = None
        if on_apply:
            self.apply_btn = bb.addButton(apply_label, QDialogButtonBox.AcceptRole)
            self.apply_btn.setEnabled(False)
            self.apply_btn.clicked.connect(self._apply)
        bb.addButton(QDialogButtonBox.Close).clicked.connect(self.reject)
        lay.addWidget(bb)
        self.answer = ""
        llm.done.connect(self._done)
        llm.failed.connect(self._failed)
        self._t = 0
        self._timer = QTimer(self, interval=1000)
        self._timer.timeout.connect(self._tick)

    def _tick(self):
        self._t += 1
        self.status.setText(f"Waiting for the local model… {self._t}s (a cold model can take ~30 s to load)")

    def _ask(self):
        self.go.setEnabled(False)
        self.cancel.setEnabled(True)
        self._t = 0
        self._timer.start()
        self.out.setPlainText("")
        self.llm.ask(self.prompt.toPlainText())

    def _done(self, text):
        self._timer.stop()
        self.go.setEnabled(True)
        self.cancel.setEnabled(False)
        self.status.setText(f"Answered in {self._t}s")
        self.answer = text
        self.out.setMarkdown(text)
        if self.apply_btn:
            self.apply_btn.setEnabled(True)

    def _failed(self, msg):
        self._timer.stop()
        self.go.setEnabled(True)
        self.cancel.setEnabled(False)
        self.status.setText("Request failed")
        self.out.setPlainText(msg)

    def _apply(self):
        if self.on_apply and self.on_apply(self.answer):
            self.accept()

    def done(self, r):
        try:
            self.llm.done.disconnect(self._done)
            self.llm.failed.disconnect(self._failed)
        except (RuntimeError, TypeError):
            pass
        super().done(r)


def extract_process(answer: str):
    blocks = re.findall(r"```(?:nextflow|groovy|nf)?\s*\n(.*?)```", answer, re.S)
    for b in blocks + [answer]:
        procs = parse_processes(b)
        if procs:
            return procs[0]
    return None


class Assistant(QObject):
    """High-level actions used by the UI."""

    def __init__(self, doc, settings, parent_widget):
        super().__init__(parent_widget)
        self.doc = doc
        self.settings = settings
        self.parent = parent_widget
        self.llm = LocalLLM(settings, self)

    def module_action(self, mid, action):
        mod = self.doc.project.modules.get(mid)
        if not mod:
            return
        if action == "stub":
            stub = generate_stub(mod)
            self.doc.mutate("Generate stub", lambda p: setattr(p.modules[mid], "stub", stub))
            return
        if action == "explain":
            prompt = ("Explain what this Nextflow process does, its inputs and outputs, and point out any bugs or "
                      "nf-core convention problems:\n\n```nextflow\n" + gen_module(mod) + "```")
            AssistantDialog(self.llm, f"Explain {mod.name}", prompt, parent=self.parent).exec()
            return
        if action == "draft":
            prompt = (f"Write a Nextflow DSL2 process named {mod.name}.\n"
                      f"Tool and task: {mod.description or 'describe the tool and what it should do here'}\n"
                      f"Current inputs:\n" + "\n".join(mod.inputs) + "\nCurrent outputs:\n" + "\n".join(mod.outputs) +
                      "\nReturn only one ```nextflow code block containing the complete process, including "
                      "container and conda directives with real biocontainers tags if you know them.")

            def apply(answer):
                proc = extract_process(answer)
                if not proc:
                    QMessageBox.warning(self.parent, "Draft", "No process block could be parsed from the answer.")
                    return False

                def fn(p):
                    m = p.modules[mid]
                    for attr in ("inputs", "outputs", "tag", "label", "cpus", "memory", "time", "preamble",
                                 "script", "stub", "stub_preamble", "kind", "extra_directives", "when"):
                        v = getattr(proc, attr)
                        if v or attr in ("script",):
                            setattr(m, attr, v)
                    for attr in ("container", "container_singularity", "conda"):
                        if getattr(proc, attr):
                            setattr(m, attr, getattr(proc, attr))
                self.doc.mutate("Apply AI draft", fn)
                return True
            AssistantDialog(self.llm, f"Draft {mod.name} with local AI", prompt,
                            "Describe the tool and command; the answer can be applied to the module (undo with "
                            "Ctrl+Z).", self.parent, on_apply=apply, apply_label="Apply to module").exec()

    def explain_failure(self, task, texts, parent=None):
        prompt = (f"A Nextflow task failed. Process {task.get('process')} ({task.get('tag')}), exit status "
                  f"{task.get('exit')}. Explain the most likely cause and how to fix it (pipeline code, "
                  f"resources, container or input data).\n\n.command.sh:\n```bash\n"
                  f"{texts.get('.command.sh', '')[-6000:]}\n```\n\n.command.err (tail):\n```\n"
                  f"{texts.get('.command.err', '')[-6000:]}\n```\n\n.command.log (tail):\n```\n"
                  f"{texts.get('.command.log', '')[-3000:]}\n```")
        AssistantDialog(self.llm, "Explain failure", prompt, parent=parent or self.parent).exec()
