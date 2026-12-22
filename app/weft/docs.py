"""Built-in, offline viewer for the user manual and the tutorial."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import (QDesktopServices, QKeySequence, QPalette, QShortcut, QTextCursor, QTextDocument,
                           QTextImageFormat)
from PySide6.QtWidgets import (QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QMainWindow,
                               QSplitter, QTextBrowser, QToolBar, QWidget)

DOCS_DIR = Path(__file__).with_name("docs")
DOCS = {"manual": ("User manual", "manual.md"), "tutorial": ("Tutorial", "tutorial.md")}


def doc_path(key: str) -> Path:
    return DOCS_DIR / DOCS[key][1]


class DocViewer(QMainWindow):
    """One window showing either document; links between them switch in place."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.resize(1100, 800)
        self.toc = QListWidget()
        self.toc.setMinimumWidth(220)
        self.toc.itemActivated.connect(self._jump)
        self.toc.itemClicked.connect(self._jump)
        self.view = QTextBrowser()
        self.view.setOpenLinks(False)
        self.view.anchorClicked.connect(self._link)
        self.view.document().setDefaultStyleSheet(
            "code, pre { font-family: monospace; } table { border-collapse: collapse; }"
            " td, th { padding: 3px 8px; }")
        self.view.document().setDocumentMargin(18)

        split = QSplitter()
        split.addWidget(self.toc)
        split.addWidget(self.view)
        split.setStretchFactor(1, 1)
        split.setSizes([260, 840])
        self.setCentralWidget(split)

        tb = QToolBar("Documents")
        tb.setMovable(False)
        self.addToolBar(tb)
        self._doc_actions = {}
        for key, (title, _) in DOCS.items():
            a = tb.addAction(title, lambda k=key: self.show_doc(k))
            a.setCheckable(True)
            self._doc_actions[key] = a
        tb.addSeparator()
        self.find = QLineEdit()
        self.find.setPlaceholderText("Find in document (Enter: next, Shift+Enter: previous)")
        self.find.setClearButtonEnabled(True)
        self.find.returnPressed.connect(lambda: self._find(False))
        QShortcut(QKeySequence("Shift+Return"), self.find, lambda: self._find(True))
        QShortcut(QKeySequence.StandardKey.Find, self, self.find.setFocus)
        QShortcut(QKeySequence("F3"), self, lambda: self._find(False))
        holder = QWidget()
        lay = QHBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.find)
        tb.addWidget(holder)
        self.key = None

    # ------------------------------------------------------------------ docs
    def show_doc(self, key: str, heading: str | None = None):
        if key != self.key:
            path = doc_path(key)
            self.view.document().setMetaInformation(QTextDocument.MetaInformation.DocumentUrl,
                                                    QUrl.fromLocalFile(str(path)).toString())
            self.view.setSearchPaths([str(DOCS_DIR)])
            text = path.read_text(encoding="utf-8") if path.exists() else f"# Missing\n\n{path} not found."
            self.view.setMarkdown(text)
            self.key = key
            self.setWindowTitle(f"Weft — {DOCS[key][0]}")
            self._style_code()
            self._fit_images()
            self._build_toc()
        for k, a in self._doc_actions.items():
            a.setChecked(k == key)
        if heading:
            for i in range(self.toc.count()):
                if heading.lower() in self.toc.item(i).text().lower():
                    item = self.toc.item(i)
                    QTimer.singleShot(0, lambda it=item: self._jump(it))
                    break
        else:
            self.view.moveCursor(QTextCursor.MoveOperation.Start)
        self.show()
        self.raise_()
        self.activateWindow()

    def _style_code(self):
        """Tint fenced code blocks so they stand apart from prose."""
        pal = self.view.palette()
        base = pal.color(QPalette.ColorRole.Base)
        tint = base.darker(106) if base.lightness() > 128 else base.lighter(135)
        c = QTextCursor(self.view.document())
        block = self.view.document().begin()
        while block.isValid():
            fmt = block.blockFormat()
            if fmt.nonBreakableLines():
                fmt.setBackground(tint)
                fmt.setLeftMargin(max(fmt.leftMargin(), 12))
                c.setPosition(block.position())
                c.setBlockFormat(fmt)
            block = block.next()

    def _fit_images(self):
        """Scale pictures down to the view width (they are stored at 2x)."""
        width = max(300, self.view.viewport().width() - 60)
        c = QTextCursor(self.view.document())
        block = self.view.document().begin()
        while block.isValid():
            it = block.begin()
            while not it.atEnd():
                frag = it.fragment()
                if frag.isValid() and frag.charFormat().isImageFormat():
                    img = frag.charFormat().toImageFormat()
                    natural = self.view.document().resource(QTextDocument.ResourceType.ImageResource,
                                                            QUrl(img.name()))
                    if natural is not None and hasattr(natural, "width") and natural.width() > 0:
                        w = min(width, natural.width() // 2 if natural.width() > 1000 else natural.width())
                        new = QTextImageFormat(img)
                        new.setWidth(w)
                        new.setHeight(natural.height() * w / natural.width())
                        c.setPosition(frag.position())
                        c.setPosition(frag.position() + frag.length(), QTextCursor.MoveMode.KeepAnchor)
                        c.setCharFormat(new)
                it += 1
            block = block.next()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.key:
            self._fit_images()

    def _build_toc(self):
        self.toc.clear()
        block = self.view.document().begin()
        while block.isValid():
            level = block.blockFormat().headingLevel()
            if level in (2, 3) and block.text().strip():
                it = QListWidgetItem(("    " if level == 3 else "") + block.text().strip())
                it.setData(Qt.ItemDataRole.UserRole, block.position())
                if level == 2:
                    f = it.font()
                    f.setBold(True)
                    it.setFont(f)
                self.toc.addItem(it)
            block = block.next()

    def _jump(self, item: QListWidgetItem):
        doc = self.view.document()
        block = doc.findBlock(item.data(Qt.ItemDataRole.UserRole))
        c = QTextCursor(block)
        self.view.setTextCursor(c)
        top = doc.documentLayout().blockBoundingRect(block).top()
        self.view.verticalScrollBar().setValue(int(top) - 8)
        self.toc.setCurrentItem(item)

    def _link(self, url: QUrl):
        name = url.fileName() if (url.isRelative() or url.isLocalFile()) else ""
        for key, (_, fname) in DOCS.items():
            if name == fname:
                self.show_doc(key)
                return
        if url.scheme() in ("http", "https", "mailto"):
            QDesktopServices.openUrl(url)
        elif url.hasFragment() and not name:
            self.view.scrollToAnchor(url.fragment())

    def _find(self, backward: bool):
        text = self.find.text()
        if not text:
            return
        flags = QTextDocument.FindFlag.FindBackward if backward else QTextDocument.FindFlag(0)
        if not self.view.find(text, flags):              # wrap around
            c = self.view.textCursor()
            c.movePosition(QTextCursor.MoveOperation.End if backward else QTextCursor.MoveOperation.Start)
            self.view.setTextCursor(c)
            self.view.find(text, flags)


__all__ = ["DocViewer", "doc_path", "DOCS"]
