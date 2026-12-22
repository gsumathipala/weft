import os, sys, subprocess, shutil
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from weft import codegen, examples
from weft.importer import import_pipeline
from weft.validate import validate
base = sys.argv[1]
for title, fn in examples.EXAMPLES.items():
    p = fn()
    src = os.path.join(base, "src", p.name); dst = os.path.join(base, "dst", p.name)
    shutil.rmtree(src, ignore_errors=True); shutil.rmtree(dst, ignore_errors=True)
    codegen.export(p, src)
    q, warns = import_pipeline(os.path.join(src, "main.nf"))
    errs = [x for x in validate(q) if x.severity == "error"]
    kinds = {}
    for wf in q.workflows.values():
        for n in wf.nodes.values():
            kinds[n.kind] = kinds.get(n.kind, 0) + 1
    codegen.export(q, dst)
    r = subprocess.run(["nextflow", "lint", "-o", "concise", "."], cwd=dst, capture_output=True, text=True)
    r2 = subprocess.run(["nextflow", "run", "main.nf", "-profile", "test", "-stub", "-ansi-log", "false"], cwd=dst, capture_output=True, text=True)
    last = [l for l in (r2.stdout + r2.stderr).splitlines() if l.startswith(("[SUCCESS]", "[FAILED]", "ERROR"))]
    print(f"{p.name:24s} modules={len(q.modules)} wfs={len(q.workflows)} nodes={kinds} errors={[e.message for e in errs][:3]} warns={warns[:2]}")
    print(f"    lint rc={r.returncode} {'' if r.returncode == 0 else (r.stdout+r.stderr)[-800:]}  run rc={r2.returncode} {last[-1:] if last else (r2.stdout+r2.stderr)[-600:]}")
