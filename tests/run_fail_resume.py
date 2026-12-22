import os, sys, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication
app = QApplication([])
from weft.theme import apply_theme; apply_theme(app)
from weft.mainwindow import MainWindow
from weft.examples import EXAMPLES
w = MainWindow(); w.show()
for _ in range(20): app.processEvents()
def run(opts):
    done = {}
    con = w.runs.finished.connect(lambda info: done.setdefault("info", info))
    w.run_pipeline(opts)
    t0 = time.time()
    while "info" not in done and time.time() - t0 < 300:
        app.processEvents(); time.sleep(0.02)
    for _ in range(30): app.processEvents(); time.sleep(0.01)
    w.runs.finished.disconnect(con)
    st = {}
    for t in w.runs.tasks.values():
        st[t.get("status")] = st.get(t.get("status"), 0) + 1
    return done["info"], st
proj = EXAMPLES["Bacterial isolate: assembly, typing & AMR"]()
proj.export_dir = sys.argv[1]
w._load_project(proj, "")
base = dict(profile="test", stub=True, resume=False, preview=False, workdir="", extra="")
info, st = run(base)
print("run1", info["ok"], info["summary"], st)
info, st = run(dict(base, resume=True))
print("resume", info["ok"], info["summary"], st)
# make SPADES fail
m = w.doc.project.module_by_name("SPADES")
w.doc.mutate("break", lambda p: setattr(p.module_by_name("SPADES"), "stub", "echo boom >&2\nexit 3\n"))
info, st = run(dict(base, resume=True))
print("fail", info["ok"], info["code"], info["summary"], st)
print("errors:", info["errors"][:3])
failed = [t for t in w.runs.tasks.values() if t.get("status") == "FAILED"]
print("failed task workdir resolves:", bool(failed and w.runs.resolve_workdir(failed[0])), failed[0].get("exit") if failed else None)
wf = w.doc.project.entry_wf
print({wf.nodes[k].props.get("alias"): v for k, v in w._status_map(wf).items() if v.get("failed")})
