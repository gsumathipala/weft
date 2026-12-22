"""Code editor widget with line numbers and syntax highlighting."""
from __future__ import annotations

import re

from PySide6.QtCore import QRect, QRegularExpression, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (QColor, QFont, QPainter, QSyntaxHighlighter, QTextCharFormat, QTextCursor, QTextFormat,
                           QKeySequence, QShortcut)
from PySide6.QtWidgets import QPlainTextEdit, QTextEdit, QWidget

from .theme import Theme


def fmt(color: str, bold=False, italic=False) -> QTextCharFormat:
    f = QTextCharFormat()
    f.setForeground(QColor(color))
    if bold:
        f.setFontWeight(QFont.Bold)
    if italic:
        f.setFontItalic(True)
    return f


GROOVY_KW = ("def if else for while return new in as instanceof true false null try catch finally throw switch case "
             "default break continue class static import assert").split()
NF_KW = ("process workflow include from input output script shell exec stub when take main emit publish output "
         "tuple val path file env stdin stdout eval each params task channel Channel nextflow log projectDir "
         "launchDir moduleDir workDir profiles manifest docker singularity apptainer conda podman executor "
         "withName withLabel includeConfig plugins validation env timeline report trace dag").split()
NF_DIRECTIVES = ("tag label cpus memory time container conda publishDir errorStrategy maxRetries maxForks cache "
                 "accelerator queue clusterOptions scratch stageInMode stageOutMode beforeScript afterScript "
                 "ext storeDir debug fair arch disk machineType resourceLabels resourceLimits secret spack").split()
BASH_KW = ("if then else elif fi for in do done while until case esac function return local export set unset "
           "echo cat mkdir cp mv rm ln touch gzip zcat find sed awk grep tee head tail sort cut").split()


class RuleHighlighter(QSyntaxHighlighter):
    """Regex rules plus multi-line comment / triple-quoted string states."""

    def __init__(self, doc, language: str):
        super().__init__(doc)
        self.language = language
        c = Theme.syn or {}
        g = lambda k, d: c.get(k, d)
        self.f_kw = fmt(g("keyword", "#c792ea"), bold=True)
        self.f_nf = fmt(g("nfkw", "#82aaff"))
        self.f_str = fmt(g("string", "#c3e88d"))
        self.f_com = fmt(g("comment", "#6b7686"), italic=True)
        self.f_num = fmt(g("number", "#f78c6c"))
        self.f_interp = fmt(g("interp", "#ffcb6b"))
        self.f_bash = fmt(g("bashvar", "#89ddff"))
        self.f_label = fmt(g("label", "#f07178"), bold=True)
        self.f_key = fmt(g("key", "#82aaff"))
        self.f_dir = fmt(g("builtin", "#ff9cac"))
        self.rules = []
        L = language
        if L in ("nextflow", "groovy", "config"):
            self._words(GROOVY_KW, self.f_kw)
            self._words(NF_KW, self.f_nf)
            self._words(NF_DIRECTIVES, self.f_dir)
            self.rules.append((QRegularExpression(r"^\s*(input|output|script|shell|exec|stub|when|take|main|emit|publish)\s*:"),
                               self.f_label))
            self.rules.append((QRegularExpression(r"\b\d+(\.\d+)?(\.(GB|MB|KB|TB|h|m|s|d))?\b"), self.f_num))
            self.rules.append((QRegularExpression(r"\b\w+(?=\s*:\s)"), self.f_key))
            self.rules.append((QRegularExpression(r"'[^'\\]*(\\.[^'\\]*)*'"), self.f_str))
            self.rules.append((QRegularExpression(r'"[^"\\]*(\\.[^"\\]*)*"'), self.f_str))
            self.rules.append((QRegularExpression(r"\$\{[^}]*\}|\$[A-Za-z_][\w.]*"), self.f_interp))
            self.rules.append((QRegularExpression(r"//[^\n]*"), self.f_com))
        elif L == "bash":
            self._words(BASH_KW, self.f_kw)
            self.rules.append((QRegularExpression(r"\b\d+\b"), self.f_num))
            self.rules.append((QRegularExpression(r"'[^']*'"), self.f_str))
            self.rules.append((QRegularExpression(r'"[^"\\]*(\\.[^"\\]*)*"'), self.f_str))
            # bash variables escaped from Nextflow: \$VAR, \$(...)
            self.rules.append((QRegularExpression(r"\\\$\{?[A-Za-z_(][\w)}]*"), self.f_bash))
            # Nextflow interpolation
            self.rules.append((QRegularExpression(r"(?<!\\)\$\{[^}]*\}|(?<!\\)\$[A-Za-z_][\w.]*"), self.f_interp))
            self.rules.append((QRegularExpression(r"(^|\s)#[^\n]*"), self.f_com))
        elif L == "python":
            self._words("def class if elif else for while return import from as in not and or is None True False "
                        "with try except finally lambda yield pass raise".split(), self.f_kw)
            self.rules.append((QRegularExpression(r"'[^']*'|\"[^\"]*\""), self.f_str))
            self.rules.append((QRegularExpression(r"\$\{[^}]*\}"), self.f_interp))
            self.rules.append((QRegularExpression(r"#[^\n]*"), self.f_com))
        elif L == "r":
            self._words("function if else for while return in TRUE FALSE NULL NA library".split(), self.f_kw)
            self.rules.append((QRegularExpression(r"'[^']*'|\"[^\"]*\""), self.f_str))
            self.rules.append((QRegularExpression(r"#[^\n]*"), self.f_com))
        elif L == "json":
            self.rules.append((QRegularExpression(r'"[^"]*"\s*(?=:)'), self.f_key))
            self.rules.append((QRegularExpression(r':\s*"[^"]*"'), self.f_str))
            self.rules.append((QRegularExpression(r"\b(true|false|null|-?\d+(\.\d+)?)\b"), self.f_num))
        elif L == "yaml":
            self.rules.append((QRegularExpression(r"^\s*-?\s*[\w.\-\"]+(?=\s*:)"), self.f_key))
            self.rules.append((QRegularExpression(r"'[^']*'|\"[^\"]*\""), self.f_str))
            self.rules.append((QRegularExpression(r"#[^\n]*"), self.f_com))
        elif L == "markdown":
            self.rules.append((QRegularExpression(r"^#+[^\n]*"), self.f_label))
            self.rules.append((QRegularExpression(r"`[^`]*`"), self.f_interp))
            self.rules.append((QRegularExpression(r"\*\*[^*]+\*\*"), self.f_kw))
        elif L == "csv":
            self.rules.append((QRegularExpression(r","), self.f_kw))

    def _words(self, words, f):
        self.rules.append((QRegularExpression(r"\b(" + "|".join(re.escape(w) for w in words) + r")\b"), f))

    def highlightBlock(self, text):
        for rx, f in self.rules:
            it = rx.globalMatch(text)
            while it.hasNext():
                m = it.next()
                self.setFormat(m.capturedStart(), m.capturedLength(), f)
        if self.language not in ("nextflow", "groovy", "config"):
            return
        # multi-line: /* */ comments (state 1) and triple-quoted strings (state 2 / 3)
        self.setCurrentBlockState(0)
        start = 0
        state = self.previousBlockState()
        markers = {1: ("*/", self.f_com), 2: ('"""', self.f_str), 3: ("'''", self.f_str)}
        if state in markers:
            end_tok, f = markers[state]
            end = text.find(end_tok)
            if end < 0:
                self.setFormat(0, len(text), f)
                self.setCurrentBlockState(state)
                return
            self.setFormat(0, end + len(end_tok), f)
            start = end + len(end_tok)
        while True:
            cands = [(text.find(tok, start), st) for st, tok in ((1, "/*"), (2, '"""'), (3, "'''"))]
            cands = [(i, st) for i, st in cands if i >= 0]
            if not cands:
                return
            i, st = min(cands)
            end_tok, f = markers[st]
            end = text.find(end_tok, i + len(end_tok) if st != 1 else i + 2)
            if end < 0:
                self.setFormat(i, len(text) - i, f)
                self.setCurrentBlockState(st)
                return
            self.setFormat(i, end + len(end_tok) - i, f)
            start = end + len(end_tok)


class _Gutter(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self):
        return QSize(self.editor.gutter_width(), 0)

    def paintEvent(self, event):
        self.editor.paint_gutter(event)


class CodeEditor(QPlainTextEdit):
    """Plain text editor with gutter, current-line highlight, smart indent and an
    `edited` signal emitted after a short pause in typing."""

    edited = Signal()

    def __init__(self, language: str = "nextflow", parent=None, readonly=False):
        super().__init__(parent)
        self.language = language
        self.setFont(Theme.mono)
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.setTabStopDistance(self.fontMetrics().horizontalAdvance(" ") * 4)
        self.setReadOnly(readonly)
        self.gutter = _Gutter(self)
        self.blockCountChanged.connect(self._update_gutter_width)
        self.updateRequest.connect(self._update_gutter)
        self.cursorPositionChanged.connect(self._highlight_line)
        self._update_gutter_width()
        self.highlighter = RuleHighlighter(self.document(), language)
        self._timer = QTimer(self, singleShot=True, interval=700)
        self._timer.timeout.connect(self.edited.emit)
        self.textChanged.connect(self._on_change)
        self._loading = False
        self._highlight_line()
        QShortcut(QKeySequence("Ctrl+/"), self, activated=self.toggle_comment)

    def set_text(self, text: str):
        if text == self.toPlainText():
            return
        self._loading = True
        sb = self.verticalScrollBar().value()
        self.setPlainText(text)
        self.verticalScrollBar().setValue(sb)
        self._loading = False

    def text(self) -> str:
        return self.toPlainText()

    def _on_change(self):
        if not self._loading and not self.isReadOnly():
            self._timer.start()

    def focusOutEvent(self, e):
        if self._timer.isActive():
            self._timer.stop()
            self.edited.emit()
        super().focusOutEvent(e)

    def gutter_width(self):
        digits = max(3, len(str(self.blockCount())))
        return 12 + self.fontMetrics().horizontalAdvance("9") * digits

    def _update_gutter_width(self, *_):
        self.setViewportMargins(self.gutter_width(), 0, 0, 0)

    def _update_gutter(self, rect, dy):
        if dy:
            self.gutter.scroll(0, dy)
        else:
            self.gutter.update(0, rect.y(), self.gutter.width(), rect.height())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        cr = self.contentsRect()
        self.gutter.setGeometry(QRect(cr.left(), cr.top(), self.gutter_width(), cr.height()))

    def paint_gutter(self, event):
        c = Theme.syn or {}
        p = QPainter(self.gutter)
        p.fillRect(event.rect(), QColor(c.get("gutter_bg", "#1f2026")))
        block = self.firstVisibleBlock()
        num = block.blockNumber()
        top = round(self.blockBoundingGeometry(block).translated(self.contentOffset()).top())
        bottom = top + round(self.blockBoundingRect(block).height())
        cur = self.textCursor().blockNumber()
        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                p.setPen(QColor(Theme.text if num == cur else c.get("gutter_fg", "#5c6370")))
                p.drawText(0, top, self.gutter.width() - 6, self.fontMetrics().height(), Qt.AlignRight,
                           str(num + 1))
            block = block.next()
            top = bottom
            bottom = top + round(self.blockBoundingRect(block).height())
            num += 1

    def _highlight_line(self):
        sel = []
        if not self.isReadOnly():
            s = QTextEdit.ExtraSelection()
            s.format.setBackground(QColor((Theme.syn or {}).get("current_line", "#2a2c34")))
            s.format.setProperty(QTextFormat.FullWidthSelection, True)
            s.cursor = self.textCursor()
            s.cursor.clearSelection()
            sel.append(s)
        self.setExtraSelections(sel + getattr(self, "_marks", []))

    def mark_lines(self, lines: list, color: str = "#e5484d"):
        marks = []
        for ln in lines:
            block = self.document().findBlockByNumber(max(0, ln - 1))
            if not block.isValid():
                continue
            s = QTextEdit.ExtraSelection()
            col = QColor(color)
            col.setAlpha(60)
            s.format.setBackground(col)
            s.format.setProperty(QTextFormat.FullWidthSelection, True)
            s.cursor = QTextCursor(block)
            marks.append(s)
        self._marks = marks
        self._highlight_line()

    def goto_line(self, line: int):
        block = self.document().findBlockByNumber(max(0, line - 1))
        if block.isValid():
            cur = QTextCursor(block)
            self.setTextCursor(cur)
            self.centerCursor()

    def keyPressEvent(self, e):
        if self.isReadOnly():
            return super().keyPressEvent(e)
        if e.key() == Qt.Key_Tab and not e.modifiers():
            cur = self.textCursor()
            if cur.hasSelection():
                self._indent_selection(+1)
            else:
                cur.insertText("    ")
            return
        if e.key() == Qt.Key_Backtab:
            self._indent_selection(-1)
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and not e.modifiers() & Qt.ShiftModifier:
            cur = self.textCursor()
            line = cur.block().text()[:cur.positionInBlock()]
            indent = re.match(r"^\s*", line).group(0)
            if line.rstrip().endswith(("{", "(", "[", ":")) and self.language != "bash":
                indent += "    "
            super().keyPressEvent(e)
            self.textCursor().insertText(indent)
            return
        super().keyPressEvent(e)

    def _indent_selection(self, d):
        cur = self.textCursor()
        start, end = sorted((cur.selectionStart(), cur.selectionEnd()))
        cur.setPosition(start)
        first = cur.blockNumber()
        cur.setPosition(end)
        last = cur.blockNumber()
        cur.beginEditBlock()
        for bn in range(first, last + 1):
            b = self.document().findBlockByNumber(bn)
            c = QTextCursor(b)
            if d > 0:
                c.insertText("    ")
            else:
                t = b.text()
                n = len(t) - len(t.lstrip(" "))
                for _ in range(min(4, n)):
                    c.deleteChar()
        cur.endEditBlock()

    def toggle_comment(self):
        if self.isReadOnly():
            return
        token = "//" if self.language in ("nextflow", "groovy", "config") else "#"
        cur = self.textCursor()
        start, end = sorted((cur.selectionStart(), cur.selectionEnd()))
        cur.setPosition(start)
        first = cur.blockNumber()
        cur.setPosition(end)
        last = cur.blockNumber()
        blocks = [self.document().findBlockByNumber(b) for b in range(first, last + 1)]
        all_commented = all(b.text().lstrip().startswith(token) for b in blocks if b.text().strip())
        cur.beginEditBlock()
        for b in blocks:
            t = b.text()
            c = QTextCursor(b)
            lead = len(t) - len(t.lstrip())
            c.setPosition(b.position() + lead)
            if all_commented:
                if t.lstrip().startswith(token + " "):
                    for _ in range(len(token) + 1):
                        c.deleteChar()
                elif t.lstrip().startswith(token):
                    for _ in range(len(token)):
                        c.deleteChar()
            elif t.strip():
                c.insertText(token + " ")
        cur.endEditBlock()


def language_for(path: str) -> str:
    p = path.lower()
    if p.endswith((".nf", ".nf.test")):
        return "nextflow"
    if p.endswith((".config",)) or p.endswith("nextflow.config"):
        return "config"
    if p.endswith(".json"):
        return "json"
    if p.endswith((".yml", ".yaml")):
        return "yaml"
    if p.endswith(".md"):
        return "markdown"
    if p.endswith(".py"):
        return "python"
    if p.endswith((".r", ".rmd")):
        return "r"
    if p.endswith((".csv", ".tsv")):
        return "csv"
    if p.endswith((".sh", ".bash")):
        return "bash"
    return "text"
