import os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication
app = QApplication([])
from weft.theme import apply_theme; apply_theme(app)
from weft.mainwindow import MainWindow
from weft.examples import EXAMPLES
from weft.validate import validate
w = MainWindow(); w.show()
for _ in range(20): app.processEvents()
proj = EXAMPLES["Viral amplicon consensus (iVar, subworkflow)"]()
proj.export_dir = sys.argv[1]
w._load_project(proj, "")
done = {}
w.runs.finished.connect(lambda info: done.setdefault("info", info))
w.stub_test()
t0 = time.time()
while "info" not in done and time.time() - t0 < 300:
    app.processEvents(); time.sleep(0.02)
for _ in range(50): app.processEvents(); time.sleep(0.01)
info = done.get("info")
print("finished:", info and {k: info[k] for k in ("ok", "code", "summary", "tasks", "run_name")})
print("stats:", w.stats)
st = {}
for t in w.runs.tasks.values():
    st[t.get("status")] = st.get(t.get("status"), 0) + 1
print("task statuses:", st, "with workdir:", sum(1 for t in w.runs.tasks.values() if t.get("workdir")))
wf = w.doc.project.entry_wf
print("entry map:", {wf.nodes[k].props.get("alias") or wf.nodes[k].kind: v for k, v in w._status_map(wf).items()})
sub = w.doc.project.subworkflows()[0]
print("sub map:", {sub.nodes[k].props.get("alias"): v for k, v in w._status_map(sub).items()})
print("problems", [(p.severity, p.message) for p in validate(w.doc.project) if p.severity != "info"])
print("history", len(w.doc.project.runs))
