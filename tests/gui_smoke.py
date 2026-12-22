import os, sys, traceback
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QTimer, QPointF
app = QApplication([])
from weft.theme import apply_theme
apply_theme(app, "system")
from weft.mainwindow import MainWindow
from weft.examples import EXAMPLES
from weft import actions
out = sys.argv[1]
errors = []
sys.excepthook = lambda *a: (errors.append("".join(traceback.format_exception(*a))), print("".join(traceback.format_exception(*a))))
w = MainWindow()
w.resize(1700, 1000)
w.show()
def pump(n=10):
    for _ in range(n):
        app.processEvents()
pump(30)
for i, (title, fn) in enumerate(EXAMPLES.items()):
    w._load_project(fn(), "")
    pump(20)
    c = w.canvas()
    c.fit(); pump(5)
    # select each node and render the inspector
    wf = w.doc.project.entry_wf
    for nid in list(wf.nodes):
        c.select_nodes([nid]); pump(3)
        for t in range(getattr(w.inspector.page, "_tabs", None).count() if getattr(w.inspector.page, "_tabs", None) else 0):
            w.inspector.page._tabs.setCurrentIndex(t); pump(1)
    w._refresh_views(); pump(5)
    w.grab().save(os.path.join(out, f"ex{i}.png"))
    for sub in w.doc.project.subworkflows():
        w.open_workflow(sub.id); pump(10)
        w.grab().save(os.path.join(out, f"ex{i}_sub.png"))
# editing operations
p = w.doc.project
wf = p.entry_wf
c = w.canvas()
w.open_workflow(p.entry); pump(5)
for payload in [{"type":"source","factory":"samplesheet"},{"type":"operator","op":"branch"},{"type":"operator","op":"join"},
                {"type":"template","name":"SPADES"},{"type":"code"},{"type":"publish"},{"type":"operator","op":"mix"}]:
    nid = w._add_node(p.entry, payload, QPointF(100, 900)); pump(3)
    c = w.canvas(); c.select_nodes([nid]); pump(3)
ids = list(w.doc.project.entry_wf.nodes)[:3]
w.canvas().select_nodes(ids); pump(2)
w.duplicate(); pump(5)
n_before = len(w.doc.project.workflows)
res = {}
w._mutate_wf(w.doc.project.entry, "x", lambda pr, wf: res.setdefault("s", actions.extract_subworkflow(pr, wf, ids, "GROUPED")))
pump(10)
print("subworkflows", n_before, "->", len(w.doc.project.workflows))
w.doc.undo.undo(); pump(5); w.doc.undo.undo(); pump(5); w.doc.undo.redo(); pump(5)
w.auto_layout(); pump(5)
w.d_pipeline.raise_(); pump(5)
for t in range(w.pipeline.tabs.count()):
    w.pipeline.tabs.setCurrentIndex(t); pump(2)
    w.grab().save(os.path.join(out, f"pipeline_tab{t}.png"))
w.d_run.raise_(); pump(5)
w.grab().save(os.path.join(out, "run.png"))
print("ERRORS:", len(errors))
