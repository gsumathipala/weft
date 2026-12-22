# Weft user manual

Weft 1.0.0 · December 2026

## 1. Introduction

Weft 1.0 is a desktop app for Kubuntu/KDE (Qt 6) where you build Nextflow DSL2 pipelines by drawing them as graphs. It turns the graph into a standard nf-core-style pipeline, then checks it, test-runs it and runs it, with live progress shown on each node. Everything runs on your machine. The optional AI helper only talks to a model on your own computer or local network.

### What Weft produces

The output is a normal Nextflow project: `main.nf`, `nextflow.config`, `conf/*.config`, one folder per module, subworkflows, a parameter schema, a test profile with tiny test data, and an nf-test file. It runs with plain `nextflow run` on any machine and does not need Weft. You can keep it in git, share it or submit it to a cluster.

### Key concepts

| Term | Meaning in Weft |
| --- | --- |
| Project | A `.weft` file (JSON) that holds the whole design: modules, workflows, parameters, settings and run history. |
| Workflow | A graph on one canvas tab. The entry workflow is `main.nf`; any others are subworkflows. |
| Node | One element of a workflow: a channel source, operator, process call, subworkflow call, take/emit/publish point, or a block of Groovy code. |
| Port | A connection point on a node. Inputs are on the left, outputs on the right. The port’s shape shows the kind of channel item. |
| Edge | A wire from an output port to an input port. It becomes a channel passed in the code. |
| Module | A process definition (inputs, outputs, directives, container, script, stub). One module can be called several times under different aliases. |
| Call | One use of a module on the canvas. Each call has its own `ext.args`, publishing and resource settings, written to `conf/modules.config`. |
| Export | Writing the generated pipeline to a folder on disk. Weft also exports automatically before every lint or run. |

### Who it is for

- Bench scientists who know the tools they want to chain but not Groovy.
- Bioinformaticians who want nf-core conventions (meta maps, `versions.yml`, stubs, `ext.args`) done for them.
- Anyone who wants to read, reorganise or debug an existing `main.nf` as a picture.

## 2. Installation

Weft comes as one Debian package, `weft_1.0.0-1_all.deb`. It holds the app, this manual, the tutorial, the example pipelines, the menu entry, the icon, the `.weft` file type and a man page (`man weft`). A per-user install without root is also possible; see **Per-user install** below. Once installed, run `weft` or open **Science › Weft** from the application menu. Right-click the menu entry for **User manual** and **Tutorial**.

### Install the package

```bash
cd ~/weft
packaging/build-deb.sh                        # builds dist/weft_1.0.0-1_all.deb
sudo apt install ./dist/weft_1.0.0-1_all.deb
```

apt pulls in Ubuntu's own PySide6 and PyYAML packages (`python3-pyside6.*`, `python3-yaml`), so no virtual environment or pip is involved and Weft gets security updates with the rest of the system. The package installs to `/usr/lib/weft`, with the launcher at `/usr/bin/weft`. To copy Weft to another Kubuntu or Ubuntu 26.04 machine, copy the `.deb` file alone and run the same `apt install` there. Remove it with `sudo apt remove weft`.

Nextflow is not packaged by Ubuntu; install it from nextflow.io. The package recommends a Java runtime and git, and suggests Docker or Podman and Apptainer.

If you also have the per-user copy, remove it after installing the package (`~/weft/uninstall.sh`), because `~/.local/bin/weft` comes first on your `PATH` and would hide the packaged one.

### Requirements

| Component | Needed for | Version tested |
| --- | --- | --- |
| Python 3 | Running Weft | 3.11 or newer (3.13 here); PySide6 6.8 or newer (Ubuntu’s 6.10 and pip’s 6.12 both tested) |
| Nextflow | Lint, stub tests and runs | 24.10 or newer (26.04.6 here) |
| Java | Nextflow | 17 or newer (OpenJDK 25 here) |
| Docker, Singularity/Apptainer or Conda | Running real tools | Docker 29 here |
| git | Downloading nf-core modules | any |

You can design pipelines without Nextflow installed. Lint and run need it.

### Per-user install (no root)

```bash
cd ~/weft
./install.sh
```

The installer does the following:

1. Creates a virtual environment in `~/.local/share/weft/venv` with PySide6-Essentials and PyYAML (about 270 MB).
2. Copies the app to `~/.local/share/weft/app`.
3. Writes the launcher `~/.local/bin/weft`.
4. Adds the menu entry, the icon and the `.weft` file type, then refreshes the KDE menu cache.

If `~/.local/bin` is not on your `PATH`, the installer tells you.

### Update

After changing the source in `~/weft/app`, rebuild and reinstall the package (`packaging/build-deb.sh`, then `sudo apt install ./dist/weft_1.0.0-1_all.deb`), or, for the per-user copy, run `./install.sh` again; it reuses the existing environment and replaces only the app files. Either way the manual and tutorial are rebuilt with the app, because they live in `app/weft/docs`.

### Uninstall

```bash
~/weft/uninstall.sh          # removes the app, keeps settings
~/weft/uninstall.sh --purge  # also removes ~/.config/weft
```

Uninstalling never touches your `.weft` projects or exported pipelines.

### File association

`.weft` files open in Weft when double-clicked. Weft deliberately does not register itself for `.nf` files, so Nextflow scripts keep opening in your text editor. To open a `main.nf` in Weft, use **Open With › Weft** in Dolphin or run `weft path/to/main.nf`.

## 3. Quick start

This takes about five minutes: build a two-step QC pipeline, test it, then run it with real containers. The separate tutorial covers a full pipeline in depth.

1. Start Weft. It opens with the starter pipeline: a reads samplesheet feeding FASTQC.
2. In the **Library** search box, type `fastp`. Drag **FASTP** onto the canvas below FASTQC.
3. Drag from the samplesheet’s output port (the square on its right edge) to FASTP’s `reads` input. A wire appears.
4. Add **MULTIQC** the same way. Connect `FASTQC.zip` and `FASTP.json` to it through a **mix** operator, then a **collect** operator. MULTIQC wants all files in one task, which is what `collect` gives it.
5. Check the **Problems** panel at the bottom. It should show 0 errors. A red badge on a node means that node needs attention; click the problem to jump to it.
6. Press **Ctrl+F5** (Stub test). Weft exports the pipeline, creates tiny fake FASTQ files, and runs `nextflow run main.nf -profile test -stub`. Nodes turn green as their tasks complete.
7. Press **Ctrl+S** to save the project as a `.weft` file.
8. To run for real: in the **Run** panel, set Profile to `docker` and set `input` to your own samplesheet. Press **F5**.
9. When the run finishes, click **Results** to open the output folder, or **Report** for the Nextflow execution report.

The samplesheet format is a CSV with `sample,fastq_1,fastq_2` columns, one row per sample. Leave `fastq_2` empty for single-end reads.

```csv
sample,fastq_1,fastq_2
S1,/data/S1_R1.fastq.gz,/data/S1_R2.fastq.gz
S2,/data/S2_R1.fastq.gz,
```

## 4. Interface tour

The window has a central canvas with dockable panels around it. Every panel can be moved, tabbed together, floated or closed. **View › Reset layout** restores the default arrangement. Weft remembers your layout between sessions.

### Default layout

| Position | Panel | Purpose |
| --- | --- | --- |
| Left | Library | Everything you can add: channels, operators, workflow I/O, subworkflows, project modules, process templates and nf-core modules. |
| Centre | Canvas | One tab per open workflow. The entry workflow is called **main**; a subworkflow opens in its own tab. |
| Right | Inspector | Properties of the selected node, module or workflow. |
| Right (tabbed) | Pipeline | Pipeline-wide settings: General, Parameters, Resources, Profiles, Files. |
| Bottom | Run | Run options, console, task table, run history. |
| Bottom (tabbed) | Problems | Validation and lint results. |
| Bottom (tabbed) | Code | Live, read-only view of every generated file. |

### Toolbar

From left to right: New pipeline, Open, Save, Export pipeline, Undo, Redo, Fit to window, Auto layout, nextflow lint, Stub test, Run, Stop. Hover over a button to see what the next Undo will undo, for example *Undo Auto layout*.

### Menus

| Menu | Contents |
| --- | --- |
| File | New, Open, Open recent, Save, Save as, Import Nextflow pipeline (main.nf), Import processes from .nf file, Export pipeline, Open export folder, Settings, Quit |
| Edit | Undo, Redo, Cut, Copy, Paste, Duplicate, Select all, Extract selection to subworkflow |
| View | Fit to window, Zoom in, Zoom out, Auto layout, Reset layout |
| Pipeline | New subworkflow, Validate, nextflow lint, Pipeline settings, Download / update nf-core modules |
| Run | Stub test, Run, Stop, Clean work directory |
| Help | User manual (F1) and Tutorial, both shown in Weft’s own viewer with contents, search (Ctrl+F) and links between them, and readable offline; Quick guide; Nextflow documentation; nf-core modules website; About Weft |

### Status bar

The bottom-right corner shows the current error count (red dot) and warning count (amber dot), plus the Nextflow version Weft found. Messages about saves, exports and runs appear on the left.

### Title bar

The title shows the pipeline name and file name. A `*` means there are unsaved changes.

## 5. The canvas

The canvas is where you build the graph. Data flows left to right: each wire carries a channel from an output port to an input port.

### Reading a node

- **Header colour** shows the node kind: green for channel sources, purple for operators, blue for processes, orange for subworkflows, grey for code, pink for publish.
- **Title and subtitle**: the call alias or variable name, then the kind (process, subworkflow, operator name).
- **Ports**: inputs on the left, outputs on the right, each labelled with its channel name. A filled port is connected; a hollow port is not.
- **Status pill** (during and after a run): ✓ 2/2 completed, ▶ 1/2 running, ↻ 1/1 cached, ✗ 0/1 failed. Running nodes pulse.
- **Border colour** follows the run status: green done, amber running, teal cached, red failed.
- **Problem badge**: a red or amber marker when validation found an issue with this node.

### Port shapes

| Shape | Channel item | Typical example |
| --- | --- | --- |
| ● circle | `path`: a file or list of files | A reference FASTA, an index folder |
| ◆ diamond | `val`: a plain value | A number, a string, a list |
| ■ square | `tuple`: a meta map plus files | `[ [id:'S1', single_end:false], [R1, R2] ]` |

Weft compares the shapes at each end of a wire. A mismatch, such as feeding a plain file into a `tuple val(meta), path(reads)` input, draws a dashed amber wire and adds a warning to Problems.

### Connecting

- **Connect**: drag from an output port to an input port.
- **Add and connect in one step**: drag a wire from a port and drop it on empty canvas. A menu offers every node type; the new node arrives already wired.
- **Rewire**: drag the wire end away from a connected input, then drop it on a different input.
- **Disconnect**: drag a connected input’s wire away and drop it on empty canvas. You can also right-click a wire and choose **Delete connection**.
- **Insert between**: right-click a wire, then **Insert operator** (map, filter, view, collect, flatten, groupTuple, unique, first, ifEmpty, dump).
- An input accepts one wire. Connecting a second wire replaces the first. To merge channels, use a **mix** operator, which grows a new input every time you connect one.
- Weft refuses any connection that would create a cycle.

### Adding nodes

- Drag an item from the Library onto the canvas, or double-click it in the Library.
- Double-click empty canvas, or right-click it, for the full add menu: Channel, Operator, Process, Subworkflow, Workflow I/O.

### Selecting and editing

- Click a node to select it and show it in the Inspector. Ctrl+click adds to the selection; drag on empty canvas for a rubber-band selection.
- **Delete** or **Backspace** deletes the selected nodes and wires.
- **Ctrl+C / Ctrl+X / Ctrl+V** copy, cut and paste nodes, including the wires between them. Pasting works across workflows and across projects.
- **Ctrl+D** duplicates the selection.
- Right-click a node for Edit module, Find container, Show generated module, Copy, Duplicate, Extract to subworkflow, Disconnect all, Align (with several nodes selected) and Delete.
- Double-click a subworkflow node to open it in its own tab. Double-click any other node to bring the Inspector forward.

### Navigation and layout

| Action | How |
| --- | --- |
| Zoom | Mouse wheel, `+` / `-`, or Ctrl++ / Ctrl+- |
| Pan | Middle-drag, or Alt+left-drag |
| Scroll sideways | Shift+wheel |
| Fit everything | `F` or Ctrl+0 |
| Auto layout | Ctrl+L: arranges nodes in layers from sources to outputs |
| Snap to grid | On by default; change it in Settings |

Undo (Ctrl+Z) covers every change, including layout moves. Several quick edits to the same field merge into one undo step.

## 6. Node reference

There are eight node kinds. Each one becomes a specific piece of Nextflow code in the generated workflow.

### Channel sources

A source creates a channel. In the Inspector you set the **Variable** name (for example `ch_reads`), the **Factory**, its **Argument** (usually a `params.*` expression), **Options**, and **Extra operators (chained)**, which are appended to the factory call.

| Factory | Library label | Emits | Default argument |
| --- | --- | --- | --- |
| `samplesheet` | Samplesheet (CSV) | ■ `[meta, files]` per row | `params.input` |
| `fromFilePairs` | File pairs (reads) | ■ `[meta, [R1, R2]]` | `params.input` |
| `fromPath` | Files (glob) | ● each matching file | `params.input` |
| `file` | Single file (value) | ● one file, reusable by every task | `params.fasta` |
| `value` | Value | ◆ one value | `params.value` |
| `of` | Values (of) | ◆ each argument | `1, 2, 3` |
| `fromList` | From list | ◆ each list element | `['a', 'b']` |
| `fromSRA` | SRA accessions | ■ downloaded FASTQ pairs | `params.sra_ids` |
| `watchPath` | Watch path | ● files as they appear | `'data/*.fastq.gz'` |
| `empty` | Empty | nothing | none |
| `topic` | Topic | every output declared with that `topic:` | `'versions'` |
| `custom` | Custom expression | any Groovy channel expression | `channel.of(1)` |

**Samplesheet sources** have a column table. For each column you set its name and type (string, integer, number, boolean or file), whether it is required, whether it goes into the meta map, and a regex pattern. The ID column becomes `meta.id`. When there are two file columns named like `fastq_1` and `fastq_2`, `meta.single_end` is set automatically. The columns also generate `assets/schema_input.json`. File paths in a sheet may be absolute, remote URLs, or relative to the sheet's own folder, so a sheet kept next to its data stays valid when the folder is moved.

**File pairs**, **SRA** and **Files (glob)** sources have a **Meta** option. It wraps each item as `[[id: ..., single_end: ...], files]`, which is what nf-core-style modules expect.

### Operators

An operator node transforms channels. Most operators have one `in` port and one `out` port. Their **Closure** field holds the Groovy code, for example `{ meta, reads -> meta.single_end }` for filter. An empty closure uses the operator’s default and shows an info note.

| Category | Operators |
| --- | --- |
| Transform | map, flatMap, flatten |
| Filter | filter, unique, distinct, first, last, take, until, randomSample |
| Collect | collect, toList, toSortedList, collectFile |
| Group | groupTuple, transpose, buffer, collate |
| Combine | join, combine, cross (two inputs: left, right); mix, concat (any number of inputs) |
| Fork | branch, multiMap (one output per label) |
| Split | splitCsv, splitFasta, splitFastq, splitText, splitJson |
| Math | count, sum, min, max, reduce |
| Other | view, dump, ifEmpty, custom (any operator chain) |

**branch** and **multiMap** need output labels. Edit them in the Inspector’s label table. Each label becomes an output port, for example `paired` and `single`. For branch, each label has a condition; for multiMap, each label has an expression.

### Process calls

A process node is one call of a module. Its inputs and outputs come from the module’s declarations. If the module emits `versions`, the call is automatically mixed into `ch_versions`. See section 7.

### Subworkflow calls

A subworkflow node calls another workflow in the project. Its ports are that workflow’s **take** inputs and **emit** outputs. Double-click it to open it. Calls inside a subworkflow show up in run status as `SUBWORKFLOW:PROCESS`, and the subworkflow node adds up its children’s task counts.

### Take, Emit and Publish

| Node | Allowed in | Becomes |
| --- | --- | --- |
| Take | Subworkflows only | A `take:` input channel. The Order field sets its position in the call. |
| Emit | Subworkflows only | An `emit:` output. Emit nodes in the entry workflow are ignored. |
| Publish | Entry workflow only | A `publish:` entry plus an `output { }` target with a path, an optional index file and extra directives. It only takes effect when Publishing is set to *Workflow outputs*. |

### Code nodes

A code node holds free Groovy statements in the workflow body. You list its **Inputs** (variables it reads, each shown as a port) and **Outputs** (variables it defines, each shown as a port). Use it for logic that has no node of its own, such as building a channel from several parameters. When Weft imports a pipeline, any statement it cannot model becomes a code node, so nothing is lost.

## 7. Modules and processes

A module is a process definition stored once in the project. Each process node on a canvas is a call of a module. Edit the module and every call changes; edit the call and only that call changes. When you select a process node, the Inspector shows four tabs.

### Call tab: this call only

| Field | Effect in the generated code |
| --- | --- |
| Alias | `include { SAMTOOLS_SORT as SAMTOOLS_SORT_TRIMMED }`. You need one to call the same module twice in a workflow. Aliases are UPPER\_CASE. |
| ext.args | Extra command-line arguments, available as `$args` in the script. Written to `conf/modules.config`. |
| ext.args2 / ext.args3 | Second and third argument sets, for scripts that pipe one tool into another. |
| ext.prefix | Output file prefix, for example `{ "${meta.id}.trimmed" }`. |
| ext.when | A Groovy condition that skips the process when false, for example `{ !params.skip_qc }`. Every generated module has the nf-core `when: task.ext.when == null \|\| task.ext.when` block that reads it. |
| Publishing | Enabled, Folder (subfolder of `--outdir`), Pattern (a glob such as `*.html`) and Mode (copy, symlink, link…). |
| Resources | Overrides for cpus, memory and time on this call. |
| Extra config | Raw lines placed inside this call’s `withName` block. |

Inside a subworkflow, Weft writes the selector as `withName: '(.+:)?ALIGN_BWA:BWA_MEM'`, so the setting applies wherever that subworkflow is used.

### Module tab: the definition

- **Name** (UPPER\_CASE) and **Description**. Below them, *Used by N call(s)* shows where the module is used.
- **Inputs** and **Outputs**, one declaration per line, in standard Nextflow syntax:

```groovy
// inputs
tuple val(meta), path(reads)
path index
// outputs
tuple val(meta), path("*.bam"), emit: bam
path "versions.yml", emit: versions
```

Each input becomes a port named after its variable. A tuple’s port joins its non-meta names, for example `bam_bai`. Each output port takes its `emit:` name.

- **Directives**: Label (`process_single`, `process_low`, `process_medium`, `process_high`, `process_long`, `process_high_memory`), tag (for example `"$meta.id"`), error strategy, max retries, cache, and **Extra directives** for anything else.
- **Software**: Container (Docker/OCI image), Singularity image, Conda package (`bioconda::fastp=1.4.0`). Weft writes the nf-core ternary, so the Singularity image is used when the engine is Singularity or Apptainer and the Docker image otherwise.
- **Find biocontainer…** searches quay.io/biocontainers for a bioconda package name. Pick a tag and Weft fills in all three: the Docker image, the matching Galaxy Singularity image and the conda spec. This search sends only the tool name.

### Script tab

| Field | Meaning |
| --- | --- |
| Kind | `script` (bash, the usual), `shell` (`!{var}` interpolation), `exec` (native Groovy) or `raw` (you write the whole block yourself). |
| Groovy preamble | Lines before the command, for example `def args = task.ext.args ?: ''`. |
| Command | The bash command. Use `${var}` for Nextflow variables and `\$VAR` for shell variables. The highlighter colours the two differently. |
| Stub preamble / Stub | A fast fake command used with `-stub`, usually `touch` for each output. **Generate stub** writes one from the outputs, without any AI. |

The script editor has line numbers, current-line highlighting, Tab and Shift+Tab indenting, and Ctrl+/ to comment lines. Edits apply after a short pause in typing, or when the editor loses focus.

The templates write a `versions.yml` heredoc in the nf-core layout. Keep its indentation as it is: the closing `END_VERSIONS` must sit four spaces in.

### Docs tab

This tab holds the module’s category, keywords and tool list. Weft uses them to write `meta.yml` next to the module.

### Where modules come from

| Source | How to get it | Editable |
| --- | --- | --- |
| Template | Library › Process templates (37 built in, listed in section 16) | Yes. Adding a template copies it into the project as a local module. |
| New process | Library › Process templates › Utilities › NEW\_PROCESS | Yes |
| nf-core | Library › nf-core, after downloading the modules (section 13) | Read-only. Use **Fork to local module** to edit. |
| Import | File › Import processes from .nf file | Yes |

In the Library’s **Project modules** list you can right-click a module to duplicate, edit or delete it. Double-click it to add another call.

## 8. Pipeline settings

The **Pipeline** panel holds settings for the whole pipeline. You can also open it from **Pipeline › Pipeline settings**. It has five tabs.

### General

| Setting | Effect |
| --- | --- |
| Name, Description, Version, Authors, Home page, License | Written to the `manifest { }` block and the README. The name may use letters, digits, `.`, `_`, `-` and `/`. |
| Nextflow version | Minimum version, written to `manifest.nextflowVersion`. |
| Export folder | Where the pipeline is written. Defaults to a folder named after the pipeline, next to the `.weft` file. |
| Publishing | **publishDir** (classic, per call) or **Workflow outputs** (`publish:` plus `output { }`, Nextflow 25.10 or newer). |
| Publish mode | copy, symlink, link and so on. Runtime value is `params.publish_dir_mode`. |
| Collect software versions | Mixes every `versions` output into `ch_versions` and writes `pipeline_info/software_versions.yml`. |
| Validate parameters with nf-schema | Adds the nf-schema plugin, `validateParameters()` and samplesheet validation. |
| Bundle tiny test data and a test profile | Writes `assets/test/` and `conf/test.config` (section 12). |
| Generate nf-test pipeline test | Writes `tests/default.nf.test` and `nf-test.config`. |
| Execution report, timeline, trace and DAG | Files written to `<outdir>/pipeline_info/`. The Run panel also reads the trace to track progress. |
| Export unused modules | Also writes modules that no workflow calls. |

### Parameters

Each row becomes `params.<name>` in `nextflow.config` and an entry in `nextflow_schema.json`.

| Column | Meaning |
| --- | --- |
| Name | Identifier, for example `fasta` |
| Type | string, integer, number, boolean, file-path, directory-path, file-path-pattern |
| Default | Literal value or a Groovy expression (`"${projectDir}/assets/x"`, `null`, a number) |
| Req. | Required at run time |
| Group | Schema section, for example *Reference options* |
| Description, Help text | Shown in the schema and the Run panel form |
| Pattern, Allowed values, Mimetype, Hidden | Schema validation details |

The built-in parameters `input`, `outdir`, `publish_dir_mode` and `trace_report_suffix` are marked and cannot be removed. Using `params.x` anywhere without declaring it produces a warning, and the Inspector offers a **Declare params.x** button. Use **Up** and **Down** to reorder parameters.

### Resources

- **Resource limits** (Max cpus, memory, time) cap every request through `resourceLimits`. The defaults come from this computer’s cores and RAM, with a time limit of 48 h.
- The **labels** table sets cpus, memory and time per label. The defaults follow nf-core:

| Label | CPUs | Memory | Time |
| --- | --- | --- | --- |
| process\_single | 1 | 6 GB | 4 h |
| process\_low | 2 | 12 GB | 4 h |
| process\_medium | 6 | 36 GB | 8 h |
| process\_high | 12 | 72 GB | 16 h |
| process\_long | – | – | 20 h |
| process\_high\_memory | – | 200 GB | – |

- **Retry failed tasks with more resources** retries tasks that exit with code 104, 130–145 or 175 (out of memory, killed, time limit). Each attempt multiplies resources by `task.attempt`. **Max retries** defaults to 1.
- The labels `error_ignore` and `error_retry` are always available.

### Profiles

Tick the profiles to generate: debug, conda, mamba, docker, singularity, apptainer, podman, wave, slurm. A `test` profile is added when test data is on.

- **SLURM**: queue, account, cluster options and queue size. These fill the `slurm` profile.
- **Container registry**: added to images that have no registry. The default is `quay.io`.
- **Custom profiles**: raw text placed inside `profiles { }`.
- **Environment variables**: raw lines placed inside `env { }`.
- **Extra nextflow.config**: appended as-is at the end of the file.

Combine profiles at run time with commas, for example `test,docker` or `slurm,singularity`.

### Files

This tab holds extra files shipped with the pipeline. Scripts go in `bin/`; Nextflow puts `bin/` on the `PATH` of every task, and Weft marks those files executable. Static files, such as an adapter FASTA or a MultiQC config, go in `assets/`. **New**, **Import file**, **Edit** and **Delete** manage the list. When you import a file, Weft suggests `bin/` for scripts and `assets/` for anything else.

## 9. Generated code

Weft regenerates the pipeline as you edit. The **Code** panel shows every file live: pick a file on the left to see it with syntax highlighting, then copy it or save a copy. **Export** (Ctrl+E) writes the files to the export folder. Lint and every run export first, so what runs always matches the canvas.

### Layout of an exported pipeline

```text
my-pipeline/
├── main.nf                     entry workflow, includes, publish/output blocks
├── nextflow.config             manifest, params, profiles, plugins, reports
├── nextflow_schema.json        parameter schema (JSON Schema draft 2020-12)
├── nf-test.config
├── README.md                   usage, parameters, a Mermaid diagram of the pipeline
├── .gitignore
├── conf/
│   ├── base.config             default resources, labels, retry strategy, resourceLimits
│   ├── modules.config          per-call ext.args, ext.prefix, publishDir (withName)
│   └── test.config             the test profile
├── modules/local/<tool>/
│   ├── main.nf                 the process
│   └── meta.yml                nf-core-style documentation
├── modules/nf-core/...         nf-core modules used, copied as-is
├── subworkflows/local/<name>/main.nf
├── assets/
│   ├── samplesheet.csv         header-only template
│   ├── schema_input.json       samplesheet schema
│   └── test/                   tiny test data and test samplesheet
├── bin/                        your scripts (made executable)
└── tests/default.nf.test       nf-test stub test of the whole pipeline
```

### Conventions the code follows

- DSL2 with lower-case `channel.*` factories. It passes `nextflow lint` cleanly on Nextflow 26.04.
- nf-core module style: `tuple val(meta), ...` inputs, `task.ext.args` and `task.ext.prefix`, a `versions.yml` output, a `stub:` block, and a conditional container for Docker or Singularity.
- Per-call options live in `conf/modules.config`, not in the modules, so modules stay reusable.
- The software versions from every module are collected into `pipeline_info/software_versions.yml`.

### Exporting safely

Weft records the files it wrote in `.weft/manifest.json` inside the export folder. On the next export it removes files it wrote earlier that no longer exist in the design, such as a deleted module. It never touches files it did not write, such as `work/`, `results/` or your own notes. Unchanged files keep their timestamps, so `-resume` caching stays valid.

You can edit the exported files by hand, but the next export overwrites them. To keep a hand edit, put it in the project instead: in the module script, the Extra config fields, the Files tab, or a code node. Or import the edited pipeline back into Weft (section 13).

## 10. Validation and linting

Weft checks the design in two layers. Its own validator runs after every edit. The official `nextflow lint` runs on demand (Ctrl+Shift+L). Both report to the **Problems** panel. Click a problem to select the node, open its workflow tab or jump to the module it concerns.

### Severities

| Severity | Meaning | Blocks a run? |
| --- | --- | --- |
| Error | The generated code would not run or would be wrong | Weft warns you before running |
| Warning | Likely to fail in some setups, or probably a mistake | No |
| Info | Advice, for example a module with no stub | No |

### What the validator checks

| Area | Checks |
| --- | --- |
| Modules | UPPER\_CASE names; no duplicate names; parseable input and output declarations; valid emit names; non-empty script; no triple quotes in the script; a container (warning), a conda package (info) and a stub (info); a tag using `meta` only when an input declares `val(meta)` |
| Parameters | Valid and unique names; defaults that match the type; `params.x` used but not declared (warning); declared but never used (info) |
| Workflows | Valid, unique subworkflow names; no recursion; no cycles; empty workflows; take only in subworkflows; publish only in the entry workflow and only with workflow-outputs mode |
| Nodes | Unknown factory or operator; a factory with no argument; samplesheet columns; branch and multiMap labels; code node variables; duplicate or reserved variable names; process aliases (UPPER\_CASE, unique per workflow); missing modules or subworkflows |
| Wires | A port that no longer exists (after you edit a declaration); more than one wire into an input; required inputs left unconnected; shape mismatches between the two ends |

### nextflow lint

**Pipeline › nextflow lint** exports the pipeline, runs `nextflow lint -o json .` in the export folder, and lists each error and warning with its file and line. Lint findings are marked as such in Problems. The **Lint** button in the Run panel does the same.

A clean result shows 0 errors in the status bar dots and in the Problems tab. All six bundled examples lint with no errors.

## 11. Running and monitoring

The **Run** panel starts Nextflow in the export folder and shows its progress on the canvas while it runs. Every run first exports the pipeline and saves the parameter values to `.weft/run-params.json`, which is passed to Nextflow with `-params-file`.

### Run options

| Option | Effect |
| --- | --- |
| Profile | Comma-separated profiles, for example `test,docker`, `docker` or `slurm,singularity` |
| Resume | Adds `-resume`, so finished tasks are taken from the cache |
| Stub | Adds `-stub`, which runs stub blocks instead of the real commands |
| Preview | Adds `-preview`, which checks the workflow without running any task |
| Work dir | Custom `-work-dir`. Leave it empty for `work/` in the export folder. |
| Extra args | Any other `nextflow run` options |
| Parameters | A form built from the pipeline’s parameters. Required ones must be filled in. With `-profile test`, the bundled test data is used and `input` can stay empty. |

If validation found errors, Weft lists them and asks before running. The default output folder is `results/`, or `results-test/` for test-profile runs.

### Buttons

| Button | Action |
| --- | --- |
| Run (F5) | Export and start |
| Stop (Shift+F5) | Sends SIGTERM so Nextflow cancels its tasks cleanly; force-kills it if it does not stop |
| Lint | Runs `nextflow lint` |
| Report | Opens the latest execution report |
| Results | Opens the output folder |
| Clean | Runs `nextflow clean -f`, which deletes cached task results so the next `-resume` starts over |

### Live status

Weft follows a run through two channels. Nextflow’s weblog sends events to a small server inside Weft that listens only on 127.0.0.1. Weft also reads the execution trace file every two seconds, which catches cached tasks and any event the weblog missed. Each process node shows a status pill and border colour (section 5). Wires into running nodes animate. A subworkflow node adds up the tasks of everything inside it.

### Console tab

Shows Nextflow’s output, without colour codes. Error blocks are highlighted, and the final line gives the summary: completed, failed and cached counts.

### Tasks tab

One row per task: status, process, tag, hash, exit code, duration, CPU %, peak RSS and work directory. Double-click a row to open the task dialog. It has these parts:

- Tabs for `.command.sh`, `.command.out`, `.command.err`, `.command.log` and `.exitcode`.
- **Open work folder** and **Terminal here** (a terminal opened in the work directory).
- **Explain failure with local AI** for failed tasks (section 14).

To reproduce a failed task by hand, open **Terminal here** and run `bash .command.run`.

### History tab

Each run is saved in the project with its date, result, run name, duration, task count and the full command line. The history is saved in the `.weft` file, so it is kept with the design.

### Typical workflow

1. Run with **Stub** on and the `test` profile to check the wiring (seconds).
2. Run `test,docker` without Stub to check real tools on tiny data. Some tools reject the synthetic data; see section 17.
3. Run `docker` (or `singularity`) on real data.
4. After any fix, run again with **Resume** on, so only changed and downstream tasks run again.

## 12. Testing

Weft gives every pipeline a test profile with generated data. A stub run checks the wiring in seconds, with no containers and no real data.

### Stub test (Ctrl+F5)

**Run › Stub test** runs `nextflow run main.nf -profile test -stub` with output to `results-test/`. Each process runs its `stub:` block, which normally just creates empty output files with `touch`. This shows the following:

- every channel is connected and carries items of the right shape;
- every expected output file is named so the next step finds it;
- operators such as `join`, `groupTuple` and `branch` route items as intended;
- parameters and the publishing configuration work.

It does not test the tools themselves. A process without a stub runs its real command even in a stub run, and the validator notes this as info. Use **Generate stub** on the Script tab to add one.

### Generated test data

For each channel source in the entry workflow, Weft writes small placeholder files in `assets/test/` and points the matching parameter at them in `conf/test.config`.

| Source | Test data |
| --- | --- |
| Samplesheet or file pairs | Two samples, gzipped FASTQ pairs with a few synthetic reads, plus a test samplesheet |
| Reference file (a name containing fasta, fa, fna, genome, transcript, contig) | A small FASTA |
| BED and database parameters | Placeholder BED file or folder |

The test profile also caps resources at 2 CPUs, 6 GB and 1 hour, so it runs on any laptop. To add or override test parameters, use the **Test profile parameters** table on the Pipeline › Profiles tab.

### Running with real tools on test data

Use the profile `test,docker` without Stub. This pulls each container and runs each real tool on the tiny data. It is a good check that the container tags and command lines work. Some tools reject synthetic data: for example, QUAST rejects assemblies whose contigs are all shorter than 500 bp. Treat such failures as a data limitation, not a pipeline error, or set real test data through the test profile parameters.

### nf-test

When this option is on (Pipeline › General), Weft writes `tests/default.nf.test`, a pipeline-level test that runs `-profile test -stub` and asserts that the workflow succeeds. Run it with [nf-test](https://www.nf-test.com):

```bash
cd my-pipeline
nf-test test
```

nf-test is not bundled with Weft. Install it separately if you want to use it in CI.

## 13. Importing pipelines and nf-core

Weft can open an existing Nextflow DSL2 pipeline and turn it into an editable graph. It can also use the full nf-core/modules library as building blocks.

### Importing a pipeline

Use any of these three routes:

- **File › Import Nextflow pipeline (main.nf)…**
- Open a `main.nf` with **File › Open**, from Dolphin (**Open With › Weft**), or with `weft path/to/main.nf`.
- Command line: `weft --import path/to/main.nf project.weft`.

The importer reads the files this way:

1. Follows every `include { ... } from '...'` in `main.nf` and the included subworkflows. Modules under `modules/nf-core/` are loaded as nf-core modules, the rest as local ones.
2. Turns each workflow body into nodes:
   - channel factories become source nodes, including the samplesheet `splitCsv` idiom (columns recovered), `channel.value(file(...))` and the meta-map wrapping;
   - process and subworkflow calls become call nodes;
   - operator chains on known channels become operator nodes;
   - `take:`, `emit:` and `publish:` sections become I/O nodes, with output paths read from the `output { }` block.
3. Recognises the nf-core `ch_versions` pattern and switches on automatic version collection instead of copying it as code.
4. Reads parameters from `nextflow.config`, and their types, groups and help text from `nextflow_schema.json`. Reads the `manifest { }` block.
5. Copies `bin/` scripts into the project’s Files list.
6. Lays out every workflow automatically.

Any statement it cannot represent as a node becomes a **code node** holding the original text, wired to the variables it reads and writes. The resulting pipeline is equivalent to the original, but not always identical text. Any warnings are shown after the import.

Tested result: all six bundled examples survive export → import → export with identical task counts in a stub run. Imports of large nf-core pipelines have not been tested yet. Expect more code nodes where those use advanced Groovy.

### Importing processes only

**File › Import processes from .nf file…** reads every `process` in a file and adds each one to the project as a local module, without changing any workflow.

### nf-core modules

1. Choose **Pipeline › Download / update nf-core modules**. Weft makes a shallow git clone of github.com/nf-core/modules (about 100 MB) into `~/.cache/weft/nf-core-modules`. You can change the folder in Settings. Choose the same item again later to update it with `git pull`.
2. The **nf-core** section of the Library lists every module, for example `samtools/sort` or `bwa/mem`. The search box filters it.
3. Drag or double-click a module to add it. Weft loads its `main.nf` and `meta.yml`. The export copies the module unchanged into `modules/nf-core/<tool>/<subtool>/`.
4. nf-core modules are read-only, so they stay identical to upstream. To change one, use **Fork to local module** on the Inspector’s Module tab. It becomes an editable copy under `modules/local/`.

nf-core modules expect `tuple val(meta), ...` inputs. Feed them from a samplesheet, or from a file-pairs or glob source with **Meta** switched on.

## 14. Local AI helper

Weft can ask a language model running on your own machine or local network to draft, explain and debug. It refuses any endpoint outside your network, so your pipelines, scripts and logs never leave it. Everything else in Weft works without a model.

### Setup

Open **File › Settings › AI**.

| Setting | Default | Notes |
| --- | --- | --- |
| Endpoint | `http://127.0.0.1:8080/v1` | Any OpenAI-compatible server: llama.cpp `llama-server`, Ollama, LM Studio, vLLM |
| Model | the server’s default | Model name sent with each request |
| Timeout | in seconds | Raise it for long drafts on large models |

Accepted hosts are loopback (`127.0.0.1`, `localhost`, `::1`), private ranges (`10.*`, `172.16–31.*`, `192.168.*`), link-local addresses, and names ending in `.local` or `.lan`. Weft refuses any other host before it sends anything. Reasoning output wrapped in thinking tags is removed from the answers.

### What it does

| Where | Button | Result |
| --- | --- | --- |
| Inspector › Script tab | **Draft with local AI…** | Describe the tool and task. You get an nf-core-style process (inputs, outputs, container, script, stub) in a dialog. Apply it to the module or discard it. |
| Inspector › Script tab | **Explain** | A plain-language explanation of the module: what it runs, what it expects, what it produces. |
| Inspector › Script tab | **Generate stub** | A stub built from the outputs. This one is deterministic and needs no model. |
| Task dialog (failed task) | **Explain failure with local AI** | Sends the script, stderr, exit code and log tail to the model and shows the likely cause and fix. |

The model’s answers are suggestions. Check any drafted process: run lint, then a stub test, then a test run, before you rely on it.

## 15. Settings, shortcuts and command line

### Settings (File › Settings, Ctrl+,)

Settings are stored in `~/.config/weft/weft.conf`.

| Setting | Default | Purpose |
| --- | --- | --- |
| Nextflow executable | found on `PATH` | Set it if `nextflow` is installed somewhere else |
| JAVA\_HOME | inherited | Java used by Nextflow (passed as `NXF_JAVA_HOME`) |
| nf-core modules clone | `~/.cache/weft/nf-core-modules` | Where the nf-core library is downloaded |
| Theme (restart) | system | system follows your KDE colours, fonts and icons; dark and light force a theme |
| Snap nodes to grid | on | Node positions snap when dragged |
| Autosave | 2 minutes | Writes `<project>.weft.autosave` next to a saved project; 0 turns it off |
| AI endpoint, model, timeout | local llama.cpp | See section 14 |

### Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| Ctrl+N / Ctrl+O | New pipeline / Open |
| Ctrl+S / Ctrl+Shift+S | Save / Save as |
| Ctrl+E | Export pipeline |
| Ctrl+, | Settings |
| Ctrl+Q | Quit |
| Ctrl+Z / Ctrl+Shift+Z | Undo / Redo |
| Ctrl+X / Ctrl+C / Ctrl+V | Cut / Copy / Paste nodes |
| Ctrl+D | Duplicate selection |
| Ctrl+A | Select all |
| Delete, Backspace | Delete selection |
| Ctrl+G | Extract selection to subworkflow |
| Ctrl+0 or F | Fit to window |
| Ctrl++ / Ctrl+- (or + / -) | Zoom in / out |
| Ctrl+L | Auto layout |
| Ctrl+Shift+V | Validate now |
| Ctrl+Shift+L | nextflow lint |
| F5 | Run |
| Ctrl+F5 | Stub test |
| Shift+F5 | Stop |
| F1 | User manual |
| Ctrl+/ (in a code editor) | Comment or uncomment lines |

### Command line

```bash
weft                                     # open the GUI with the starter pipeline
weft project.weft                        # open a project
weft path/to/main.nf                     # import and open a pipeline
weft --list-examples                     # list bundled examples
weft --example viral-amplicon viral.weft # write an example project
weft --validate viral.weft               # print problems; exit code 1 if any error
weft --export viral.weft outdir          # generate the pipeline without the GUI
weft --import main.nf project.weft       # convert a pipeline into a project
weft --version
```

`--validate` and `--export` need no display, so they work in scripts and CI. For example, regenerate and lint a pipeline on every commit:

```bash
weft --validate pipeline.weft && weft --export pipeline.weft build && (cd build && nextflow lint .)
```

## 16. Examples and templates

### Bundled example pipelines

Open an example from **File › New pipeline…** (the gallery), or on the command line with `weft --example <name> file.weft`. Each one validates cleanly, lints with no errors and passes a stub test.

| Name | Pipeline | Stub tasks | Features it shows |
| --- | --- | --- | --- |
| `my-pipeline` | Starter: reads → FastQC | 2 | Samplesheet source, one process |
| `bacterial-isolate` | Bacterial isolate WGS: QC, trimming, SPAdes assembly, QUAST, Prokka, MLST, ABRicate, MultiQC | 15 | Fan-out from one assembly to several analyses; MultiQC collection |
| `viral-amplicon` | ARTIC-style amplicon consensus: fastp, BWA, primer trimming and consensus with iVar | 18 | An `ALIGN_BWA` subworkflow, `join` of BAM and BAI, an alias (`SAMTOOLS_SORT_TRIMMED`), `ext.args` |
| `nanopore-assembly` | Long reads: NanoPlot, Chopper, Flye, QUAST | 8 | Workflow outputs mode with Publish nodes |
| `metagenomic-profiling` | fastp, Kraken2 and Bracken profiling, MultiQC | 7 | A `branch` operator, `mix`, a code node |
| `rnaseq-quant` | RNA-seq: FastQC, fastp, Salmon index and quantification, MultiQC | 8 | A reference value channel used by every sample |

### Process templates

Templates are complete nf-core-style modules. Each has inputs with meta, a container tag checked on quay.io in December 2026, a matching Singularity image and conda spec, `ext.args` support, `versions.yml` and a stub.

| Category | Template | Tool and version |
| --- | --- | --- |
| Quality control | FASTQC | FastQC 0.12.1 |
| Quality control | FASTP | fastp 1.4.0 |
| Quality control | MULTIQC | MultiQC 1.35 |
| Quality control | NANOPLOT | NanoPlot 1.48.0 |
| Quality control | CHOPPER | Chopper 0.15.0 |
| Quality control | SEQKIT\_STATS | SeqKit 2.14.0 |
| Alignment | BWA\_INDEX, BWA\_MEM | BWA 0.7.19 |
| Alignment | MINIMAP2\_ALIGN | minimap2 2.31 (preset through `ext.args`, for example `-x map-ont`) |
| Alignment | SAMTOOLS\_SORT, SAMTOOLS\_INDEX, SAMTOOLS\_FLAGSTAT, SAMTOOLS\_DEPTH | samtools 1.25 |
| Alignment | BOWTIE2\_BUILD | Bowtie2 2.5.5 |
| Variants & consensus | BCFTOOLS\_CALL | bcftools 1.25 (mpileup and call) |
| Variants & consensus | IVAR\_TRIM, IVAR\_CONSENSUS | iVar 1.4.4 |
| Assembly | SPADES | SPAdes 4.3.0 (isolate, meta, rna or plasmid mode through `ext.args`) |
| Assembly | FLYE | Flye 2.9.7 (read type through `ext.mode`) |
| Assembly | MEGAHIT | MEGAHIT 1.2.9 |
| Assembly | QUAST | QUAST 5.3.0 |
| Taxonomy & typing | KRAKEN2 | Kraken2 2.17.2 (needs a database) |
| Taxonomy & typing | BRACKEN | Bracken 3.1 |
| Taxonomy & typing | MLST | mlst 2.35.0 (PubMLST schemes bundled) |
| Taxonomy & typing | NEXTCLADE\_RUN | Nextclade 3.30.0 (needs a dataset) |
| Annotation & AMR | PROKKA | Prokka 1.15.6 |
| Annotation & AMR | ABRICATE | ABRicate 1.4.0 (CARD, ResFinder, VFDB and others bundled) |
| Annotation & AMR | AMRFINDERPLUS | AMRFinderPlus 4.2.7 (needs a database folder) |
| RNA-seq | SALMON\_INDEX, SALMON\_QUANT | Salmon 2.14.0 |
| RNA-seq | FEATURECOUNTS | Subread 2.1.1 |
| Phylogenetics | MAFFT | MAFFT 7.525 |
| Phylogenetics | IQTREE | IQ-TREE 3.1.4 |
| Utilities | CAT\_FASTQ | Concatenates FASTQ files per sample (for example lanes) |
| Utilities | CUSTOM\_PYTHON | Your Python script from `bin/`, per sample (python:3.12-slim) |
| Utilities | CUSTOM\_R | Your R script on collected inputs (r-ver 4.5) |
| Utilities | NEW\_PROCESS | Blank starting point: one sample in, one result out |

To upgrade a tool, use **Find biocontainer…** on the module and pick a newer tag. The Docker image, Singularity image and conda spec are updated together.

## 17. Troubleshooting, FAQ and glossary

### Common problems

| Symptom | Cause | Fix |
| --- | --- | --- |
| “Could not start nextflow” in the console | Nextflow is not on `PATH` | Set **Nextflow executable** in Settings |
| Java errors when Nextflow starts | Wrong or missing Java | Set **JAVA\_HOME** in Settings to Java 17 or newer |
| `Input 'x' is not connected` | A required process input has no wire | Connect it, or give the module a default for that input |
| `Input 'x' has 2 connections` | Two wires into one input | Put a **mix** operator in front of it |
| Dashed amber wire, “Shape mismatch” | For example a plain `path` into a `tuple val(meta), path(...)` input | Switch on **Meta** on the source, or add a **map** that builds `[meta, file]` |
| Process runs once instead of once per sample | A queue channel was used where a value channel was needed, or the reverse | Use **Single file (value)** for references. Use **collect** before a step that should see all samples together. |
| `join` emits nothing | The keys differ, for example a meta map that changed between branches | Make both sides use the same key, often `meta.id` through a **map** |
| Docker “permission denied” | Your user is not in the `docker` group | `sudo usermod -aG docker $USER`, then log out and back in |
| Task fails with exit 137 or 140 | Out of memory or time | Raise the label or call resources. Keep **Retry with more resources** on. |
| QUAST fails on test data | The synthetic reads assemble to contigs under 500 bp | Expected on test data. Use real reads, or `--min-contig` through `ext.args`. |
| `-resume` re-runs everything | The work directory was cleaned, or the scripts changed | Expected after **Clean** or after editing a module |
| Old files remain in the export folder | They were not written by Weft | Weft only removes files listed in its `.weft/manifest.json`. Delete others yourself. |
| Weft closed unexpectedly | – | Reopen the project. If a newer `.weft.autosave` file exists next to it, open that and **Save as** over the original. |

For any failed task, open it from the Tasks tab, read `.command.err`, then use **Terminal here** and `bash .command.run` to reproduce it.

### FAQ

**Do I need Weft to run the exported pipeline?** No. It is plain Nextflow: `nextflow run my-pipeline -profile docker --input samplesheet.csv --outdir results`.

**Can I edit the generated code by hand?** Yes, but the next export overwrites it. Make the change in Weft, or import the edited pipeline.

**Can I run on a cluster?** Yes. Enable the `slurm` profile on Pipeline › Profiles, fill in queue and account, and run with `slurm,singularity`. You can also copy the exported folder to the cluster and run it there.

**Does Weft send anything over the internet?** Only when you ask it to: biocontainer tag searches (tool name only), the nf-core git clone and pull, and whatever Nextflow itself downloads (containers, plugins). The AI helper is limited to local endpoints.

**Where is my project stored?** In the `.weft` file you saved: one JSON file that holds the full design and run history. It works well in git.

### Glossary

| Term | Meaning |
| --- | --- |
| Channel | A stream of items flowing between steps. Queue channels are consumed once; value channels can be read by every task. |
| meta map | A Groovy map such as `[id: 'S1', single_end: false]` that travels with each sample’s files |
| Process | A step that runs a command once per input item, as a task |
| Task | One execution of a process, in its own folder under `work/` |
| Stub | A fast stand-in command used with `-stub` to test wiring |
| Profile | A named set of configuration options, for example `docker` or `test` |
| ext.args | Per-call extra command-line arguments set in `conf/modules.config` |
| Label | A named resource class, for example `process_medium` |
| Subworkflow | A reusable workflow with `take:` inputs and `emit:` outputs |
| Workflow outputs | Nextflow’s newer publishing model, using `publish:` and an `output { }` block |
| nf-core | A community collection of standardised Nextflow modules and pipelines |
| Biocontainers | Ready-made container images for bioconda packages, on quay.io |
