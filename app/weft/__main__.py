"""Weft entry point.

  weft [project.weft | pipeline/main.nf]      open the GUI
  weft --export project.weft OUTDIR           generate the pipeline (headless)
  weft --validate project.weft                print problems; exit 1 on errors
  weft --import main.nf project.weft          convert a pipeline into a project
  weft --example NAME project.weft            write an example project (--list-examples)
  weft --manual | --tutorial                  open the GUI with the user manual or the tutorial
  weft --docs                                 print where the Markdown manual and tutorial are
"""
from __future__ import annotations

import argparse
import os
import sys


def cli(argv) -> int | None:
    ap = argparse.ArgumentParser(prog="weft", description="Visual studio for Nextflow DSL2 pipelines")
    ap.add_argument("path", nargs="?", help="project (.weft) or main.nf to open")
    ap.add_argument("--export", nargs=2, metavar=("PROJECT", "OUTDIR"))
    ap.add_argument("--validate", metavar="PROJECT")
    ap.add_argument("--import", dest="import_", nargs=2, metavar=("MAIN_NF", "PROJECT"))
    ap.add_argument("--example", nargs=2, metavar=("NAME", "PROJECT"))
    ap.add_argument("--list-examples", action="store_true")
    ap.add_argument("--version", action="store_true")
    ap.add_argument("--manual", action="store_true", help="open the user manual")
    ap.add_argument("--tutorial", action="store_true", help="open the tutorial")
    ap.add_argument("--docs", action="store_true", help="print the folder holding the manual and tutorial")
    a = ap.parse_args(argv)
    for f in [x for x in ((a.export or [None])[0], a.validate, (a.import_ or [None])[0]) if x]:
        if not os.path.isfile(f):
            print(f"weft: no such file: {f}", file=sys.stderr)
            return 2
    if a.version:
        from . import __version__
        print(f"weft {__version__}")
        return 0
    if a.docs:
        from .docs import DOCS_DIR
        print(DOCS_DIR)
        return 0
    if a.list_examples:
        from .examples import EXAMPLES
        for title, fn in EXAMPLES.items():
            print(f"{fn().name:24s} {title}")
        return 0
    if a.example:
        from .examples import EXAMPLES
        for title, fn in EXAMPLES.items():
            p = fn()
            if a.example[0] in (p.name, title):
                p.save(a.example[1])
                print(f"wrote {a.example[1]}")
                return 0
        print("unknown example; see --list-examples", file=sys.stderr)
        return 2
    if a.export:
        from .codegen import export
        from .model import Project
        p = Project.load(a.export[0])
        files = export(p, a.export[1])
        print(f"exported {len(files)} files to {os.path.abspath(a.export[1])}")
        return 0
    if a.validate:
        from .model import Project
        from .validate import validate
        probs = validate(Project.load(a.validate))
        for pr in probs:
            print(f"{pr.severity:8s} {pr.where or '':24s} {pr.message}")
        return 1 if any(p.severity == "error" for p in probs) else 0
    if a.import_:
        from .importer import import_pipeline
        proj, warnings = import_pipeline(a.import_[0])
        proj.save(a.import_[1])
        for w in warnings:
            print("warning:", w, file=sys.stderr)
        print(f"wrote {a.import_[1]} ({len(proj.modules)} modules, {len(proj.workflows)} workflows)")
        return 0
    return None


def main():
    rc = cli(sys.argv[1:])
    if rc is not None:
        sys.exit(rc)
    if os.environ.get("QT_QPA_PLATFORM") is None and not os.environ.get("DISPLAY") and \
            not os.environ.get("WAYLAND_DISPLAY"):
        print("No display found; use --export / --validate for headless use.", file=sys.stderr)
        sys.exit(2)
    from PySide6.QtCore import QSettings, Qt
    from PySide6.QtGui import QGuiApplication, QIcon
    from PySide6.QtWidgets import QApplication

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv[:1])
    app.setApplicationName("weft")
    app.setApplicationDisplayName("Weft")
    app.setOrganizationName("weft")
    app.setDesktopFileName("weft")
    from .theme import apply_theme
    apply_theme(app, QSettings("weft", "weft").value("theme", "system"))
    here = os.path.dirname(os.path.abspath(__file__))
    ic = os.path.join(here, "icon.svg")
    if os.path.isfile(ic):
        app.setWindowIcon(QIcon(ic))
    from .mainwindow import MainWindow
    args = [x for x in sys.argv[1:] if not x.startswith("-")]
    w = MainWindow(args[0] if args else None)
    w.show()
    if "--manual" in sys.argv or "--tutorial" in sys.argv:
        w.open_doc("manual" if "--manual" in sys.argv else "tutorial")
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
