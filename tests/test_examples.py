"""Export every example, lint it with nextflow lint and stub-run it with -profile test."""
import os, subprocess, sys, shutil
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
from weft import codegen, examples, validate  # noqa

out = sys.argv[1]
only = sys.argv[2:]
ok = True
for title, fn in examples.EXAMPLES.items():
    p = fn()
    if only and p.name not in only:
        continue
    d = os.path.join(out, p.name)
    shutil.rmtree(d, ignore_errors=True)
    codegen.export(p, d)
    probs = validate.validate(p)
    errs = [x for x in probs if x.severity == "error"]
    print(f"== {p.name}: {len(probs)} problems ({len(errs)} errors)")
    for x in probs:
        print("   ", x.severity, x.message)
    r = subprocess.run(["nextflow", "lint", "-o", "concise", "."], cwd=d, capture_output=True, text=True)
    print("   lint rc", r.returncode, (r.stdout + r.stderr).strip()[-3000:])
    r2 = subprocess.run(["nextflow", "run", "main.nf", "-profile", "test", "-stub", "-ansi-log", "false"],
                        cwd=d, capture_output=True, text=True)
    tail = (r2.stdout + r2.stderr).strip().splitlines()
    print("   stub rc", r2.returncode)
    print("\n".join("     " + l for l in tail[-25:]))
    ok = ok and r2.returncode == 0 and r.returncode == 0
print("ALL OK" if ok else "FAILURES")
