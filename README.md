# Weft — visual Nextflow studio

Weft is a native desktop IDE (PySide6/Qt 6) for designing Nextflow DSL2 pipelines as graphs. It generates
nf-core-style pipeline code, then lints, stub-tests and runs it with live per-node progress. It works
offline. Its optional AI helper talks only to a model on this machine or the local network.

![Weft after a stub test of the bacterial-isolate example: every node shows its task count, SPAdes is open in the Inspector, and the Tasks table lists all 15 tasks](screenshots/weft-main.png)

## Install

One Debian package holds everything: the app, the user manual, the tutorial, the six example pipelines,
the menu entry (with Manual and Tutorial actions), icon, `.weft` file type and man page.

```bash
packaging/build-deb.sh                          # → dist/weft_1.0.0-1_all.deb (about 200 KB)
sudo apt install ./dist/weft_1.0.0-1_all.deb    # pulls Ubuntu's python3-pyside6.* and python3-yaml
sudo apt remove weft
```

No venv or pip: it uses the system Python and Ubuntu's PySide6 (tested with 6.10). Copy the `.deb`
to another Ubuntu/Kubuntu 26.04 machine to install it there.

Per-user alternative without root (bundles PySide6 from pip in a venv, about 270 MB):

```bash
./install.sh            # ~/.local/share/weft, launcher ~/.local/bin/weft, menu entry Science › Weft
./uninstall.sh          # keeps settings; --purge removes ~/.config/weft too
```

Requirements: Python ≥ 3.11, Nextflow (≥ 24.10; tested on 26.04), Java 17+, plus Docker,
Singularity/Apptainer or Conda to run real tools. Nextflow is not in Ubuntu's archive: get it from nextflow.io.

## Documentation

- **User manual**: Help › User manual (F1), `weft --manual`, or `app/weft/docs/manual.md`
- **Tutorial** (14 lessons, builds a bacterial WGS pipeline): Help › Tutorial, `weft --tutorial`,
  or `app/weft/docs/tutorial.md`
- `man weft` once the package is installed; installed copies are in `/usr/share/doc/weft/`

Both open in Weft's own viewer (contents, Ctrl+F search, links between them) and work offline.

![The tutorial in Weft's built-in documentation viewer](screenshots/weft-tutorial.png)

## Using it

| Area | What it does |
|---|---|
| **Library** (left) | Channel factories, ~40 operators, workflow I/O, subworkflows, project modules, 37 curated bioinformatics process templates (QC, alignment, variants, assembly, taxonomy, AMR, RNA-seq, phylogenetics) and your local nf-core/modules clone. Drag onto the canvas, or double-click. |
| **Canvas** | Typed ports: ● path, ◆ val, ■ tuple. Drag from an output to an input to connect, drag an input wire away to rewire or disconnect. Ctrl+G extracts the selection into a subworkflow, Ctrl+L auto-layouts. Wheel zooms, middle-drag or Alt+drag pans. |
| **Inspector** (right) | Per call: alias, `ext.args`/`prefix`/`when`, publishing, resources. Per module: inputs/outputs, directives, containers (with quay.io tag lookup), script and stub with syntax highlighting, meta docs. Also operator closures, branch labels and samplesheet columns. |
| **Pipeline** | Parameters (written to `nextflow.config` and `nextflow_schema.json`), resource labels and limits, profiles (docker, singularity, apptainer, conda, SLURM, custom), workflow outputs vs `publishDir`. |
| **Code** | Live read-only view of every generated file. |
| **Problems** | Graph validation (unconnected inputs, shape mismatches, cycles, undeclared params…) plus `nextflow lint` results. Click to jump. |
| **Run** | Profile, `-resume`, `-stub`, `-preview`, parameter form. Tasks stream live onto the nodes via weblog plus the execution trace. The task table opens `.command.*` files and work dirs. Run history. |

Shortcuts: **F5** run · **Ctrl+F5** stub test (`-profile test -stub`, synthetic data bundled) · **Shift+F5** stop ·
**Ctrl+E** export · **Ctrl+Z / Ctrl+Shift+Z** undo/redo.

Opening an existing `main.nf` imports it: includes, nf-core modules, subworkflows, params and schema.
Statements Weft cannot model become editable *code* nodes, so nothing is lost.

## Generated pipeline layout

```
main.nf  nextflow.config  nextflow_schema.json  nf-test.config  README.md
conf/{base,modules,test}.config
modules/local/<tool>/{main.nf,meta.yml}   modules/nf-core/...   subworkflows/local/<name>/main.nf
assets/{samplesheet.csv,schema_input.json,test/}   bin/   tests/default.nf.test
```

It is plain Nextflow, with no runtime dependency on Weft.

## Command line

```bash
weft project.weft | main.nf             # open GUI
weft --list-examples
weft --example viral-amplicon viral.weft
weft --validate viral.weft              # exit 1 on errors
weft --export viral.weft outdir
weft --import path/to/main.nf project.weft
weft --manual | --tutorial              # open the GUI on the docs
weft --docs                             # print where the Markdown docs are
```

## AI helper (optional, local only)

Settings › AI: an OpenAI-compatible endpoint. The default is llama.cpp at `http://127.0.0.1:8080/v1`. Only
loopback, private-network and `.local`/`.lan` hosts are accepted. It drafts processes, explains modules and
failed tasks, and writes stubs. A deterministic stub generator works without any model.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install PySide6 pyyaml pyflakes
PYTHONPATH=app .venv/bin/python -m weft
.venv/bin/python tests/test_examples.py /tmp/out      # export + validate + lint + stub-run every example
.venv/bin/python tests/roundtrip.py /tmp/rt           # export → import → export → lint + stub-run
.venv/bin/python tests/gui_smoke.py /tmp/shots        # offscreen GUI exercise with screenshots
.venv/bin/python tests/run_test.py /tmp/run           # live run tracking through the GUI
.venv/bin/python tests/run_fail_resume.py /tmp/rf     # resume caching and failed-task handling
```

## License

MIT; see [LICENSE](LICENSE). Weft is not affiliated with or endorsed by the Nextflow or nf-core projects.
