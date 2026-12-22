# Weft tutorial: build a bacterial genome pipeline from scratch

Weft 1.0.0 · December 2026

## What you will build

In 14 lessons you build `bact-wgs`, a complete bacterial isolate WGS pipeline, starting from an empty canvas. It goes from raw Illumina reads to assemblies, assembly QC, MLST types, AMR genes, a MultiQC report and one summary table. Every step was checked on Weft 1.0 with Nextflow 26.04: the finished pipeline lints cleanly and passes its stub test.

![The bact-wgs pipeline after Lesson 13](tutorial-pipeline.png)


Reads are checked and trimmed in a READ\_QC subworkflow. A branch then sends paired-end and single-end samples to differently tuned SPAdes calls. Their contigs merge into one channel that feeds five analyses. MLST and ABRicate results flow into your own summary step.

### What you will learn

| Lessons | Skills |
| --- | --- |
| 1–3 | Projects, samplesheet sources with metadata, process calls, ports, stub tests, the task view |
| 4–6 | Chaining tools, fan-out, parameters, value channels, mix, map and collect |
| 7 | Per-call arguments, prefixes, publishing, resources and optional steps |
| 8–9 | Subworkflows, branch, aliases, metadata-driven arguments, code nodes |
| 10 | Writing your own module with a script in `bin/` |
| 11 | Lint, real Docker runs, resume and debugging a failed task |
| 12–14 | Workflow outputs, nf-core modules, importing, git, clusters and CI |

### Before you start

- Weft installed (`weft --version` prints 1.0.0), and Nextflow on your `PATH` (`nextflow -version`).
- Lessons 1–10 need no containers and no data: they use stub runs on generated test data.
- Lesson 11 needs Docker usable without sudo, two or three of your own Illumina isolates, and the AMRFinderPlus database (Lesson 5.4).
- Lesson 13 downloads the nf-core modules library (about 160 MB).
- Time: about 2–3 hours for lessons 1–10, plus run time for Lesson 11.

### Conventions

- **Bold** names are buttons, menus, fields or Library items: **Pipeline › Parameters** means the Parameters tab of the Pipeline panel.
- `Code` is text you type, or a name as it appears in generated code.
- Port names are written like FASTP `reads`: the node, then its port.
- Each lesson ends with a **Checkpoint**. If yours differs, check the Problems panel first; it names the node and the fix.
- Save often (Ctrl+S). Every change can be undone with Ctrl+Z.

## Lesson 1: Create the project and its input

**Goal:** an empty project named `bact-wgs` that reads a samplesheet of paired or single-end FASTQ files, with an extra column for the organism.

### 1.1 New project

1. Start Weft (`weft` in a terminal, or **Science › Weft**).
2. Choose **File › New pipeline…** (Ctrl+N). In the gallery, pick **Empty pipeline**. Set Pipeline name to `bact-wgs` and confirm.
3. Choose **File › Save as…** and save it as `~/pipelines/bact-wgs.weft`. The export folder defaults to `~/pipelines/bact-wgs/`, next to the project file.
4. Open the **Pipeline** panel’s **General** tab. Fill in Description (*Bacterial isolate WGS: QC, assembly, typing and AMR*), Version (`1.0.0`) and Authors.

### 1.2 The samplesheet source

1. In the Library, under **Channels**, drag **Samplesheet (CSV)** onto the left side of the canvas.
2. Select it. In the Inspector, set Variable to `ch_samples`. Leave Argument as `params.input`.
3. The column table already holds the standard read columns: `sample` (ID, meta), `fastq_1` (file, required) and `fastq_2` (file, optional).
4. Click **Add column** and create `organism`: type string, not required, **Meta** ticked. Each sample’s value becomes `meta.organism`. You will use it in Lesson 9.
5. Look at the output port on the node’s right edge. It is a square, which means it emits tuples: `[meta, [R1, R2]]`.

At run time your samplesheet will look like this:

```csv
sample,fastq_1,fastq_2,organism
EC01,/data/EC01_R1.fastq.gz,/data/EC01_R2.fastq.gz,Escherichia
KP07,/data/KP07_R1.fastq.gz,/data/KP07_R2.fastq.gz,Klebsiella_pneumoniae
SA12,/data/SA12.fastq.gz,,Staphylococcus_aureus
```

### 1.3 Look at the code

Open the **Code** panel and select `main.nf`. The source has become a `splitCsv` block that builds the meta map:

```groovy
ch_samples = channel.fromPath(params.input, checkIfExists: true)
    .splitCsv(header: true, strip: true)
    .map { row ->
        def meta = [id: row.sample]
        meta.organism = row.organism
        def files = [row.fastq_1, row.fastq_2].findAll { f -> f }.collect { f -> file(f ==~ '^(/|~|\\w+://).*' ? f : "${file(params.input).parent}/${f}", checkIfExists: true) }
        meta.single_end = files.size() == 1
        [meta, files]
    }
```

File paths in the sheet may be absolute, remote URLs, or relative. Relative paths are resolved against the samplesheet’s own folder, so a sheet that sits next to its FASTQ files works wherever the folder is copied.

Select `assets/schema_input.json` to see the samplesheet schema generated from your columns.

**Checkpoint:** one green node and no errors. Save with Ctrl+S.

## Lesson 2: Read QC and trimming

**Goal:** run FastQC on the raw reads and trim them with fastp. You will learn about process calls, ports and the module/call split.

### 2.1 Add FastQC

1. Type `fastqc` in the Library search box. Under **Process templates › Quality control**, drag **FASTQC** to the right of the samplesheet.
2. Drag from the samplesheet’s square output port to FASTQC’s `reads` input. The wire snaps on and the input port fills.
3. Select FASTQC. On the Inspector’s **Module** tab you can see:
   - Inputs: `tuple val(meta), path(reads)`
   - Outputs: `html`, `zip` and `versions`
   - Container: `quay.io/biocontainers/fastqc:0.12.1--hdfd78af_0`
4. On the **Script** tab, read the command: `fastqc $args --threads $task.cpus $reads`. `$args` comes from this call’s `ext.args`, and `$task.cpus` from the `process_medium` label.

### 2.2 Add fastp

1. Drag **FASTP** below FASTQC. Connect the samplesheet output to FASTP’s `reads` input as well. One output can feed many inputs: Nextflow sends a copy of each item down every wire.
2. FASTP has five outputs: `reads` (trimmed FASTQ), `json`, `html`, `log` and `versions`. Its Groovy preamble works out the single-end or paired-end arguments from `meta.single_end`, so one module handles both.

### 2.3 Module versus call

Select FASTP and open the **Call** tab. Settings here apply only to this use of FASTP. Type a stricter quality threshold into **ext.args**:

```text
--qualified_quality_phred 20 --length_required 50
```

In the Code panel, open `conf/modules.config`. The arguments appear in a `withName: 'FASTP'` block, together with a `publishDir` to `${params.outdir}/fastp`. The module file `modules/local/fastp/main.nf` is unchanged. This is the nf-core convention: modules stay generic, and per-pipeline choices live in config.

### 2.4 Tidy up

Press **Ctrl+L** to auto-layout, then **F** to fit everything in the window. Wires to outputs you have not used yet (`html`, `log`) are simply absent. Unconnected outputs are fine; unconnected inputs are errors.

**Checkpoint:** samplesheet → FASTQC and samplesheet → FASTP, 0 errors in the status bar.

## Lesson 3: Your first stub test

**Goal:** prove the wiring works in a few seconds, with no containers and no real data.

### 3.1 Run it

1. Press **Ctrl+F5** (**Run › Stub test**).
2. Weft exports to `~/pipelines/bact-wgs/`, writes two synthetic samples to `assets/test/`, and runs:

```bash
nextflow run main.nf -profile test -stub -ansi-log false -params-file .weft/run-params.json
```

3. Watch the canvas. FASTQC and FASTP turn amber with ▶ while running, then green with ✓ 2/2.
4. The Console tab ends with `[SUCCESS] completed=4 failed=0 cached=0`: two samples times two processes.

### 3.2 What a stub run proved

Each task ran its `stub:` block, which just `touch`es the expected output names. A green stub run tells you the following:

- the samplesheet parsed and produced `[meta, files]` tuples;
- every input received items of the shape it declares;
- each output glob (`*.html`, `*.fastp.fastq.gz`) matched a file;
- publishing copied the outputs to `results-test/`.

It says nothing about the tools themselves. That comes in Lesson 11.

### 3.3 Look at a task

1. Open the **Tasks** tab. Each row is one task: status, process, tag (the sample id, from `tag "$meta.id"`), hash and work directory.
2. Double-click the `FASTP (sample1)` row. The task dialog shows `.command.sh`, the exact script Nextflow ran with every variable filled in. With `-stub` it is the stub; in a real run it is the fastp command.
3. Click **Open work folder** to see the staged inputs (symlinks) and the outputs.
4. Click **Results** in the Run panel. `results-test/` has `fastqc/`, `fastp/` and `pipeline_info/`, with the execution report, timeline, trace and `software_versions.yml`.

### 3.4 Make it fail on purpose

This shows what errors look like before you meet a real one.

1. Delete the wire from the samplesheet to FASTP: right-click the wire, then **Delete connection**.
2. The Problems panel shows `Input 'reads' is not connected`, and FASTP gets a red badge. Click the problem: FASTP is selected.
3. Press **Ctrl+Z** to bring the wire back.

**Checkpoint:** a green stub run with 4 tasks.

## Lesson 4: Assembly and assembly QC

**Goal:** assemble each sample’s trimmed reads with SPAdes and assess the assemblies with QUAST.

### 4.1 SPAdes

1. Drag **SPADES** (Process templates › Assembly) to the right of FASTP.
2. Connect **FASTP `reads`** (the trimmed reads, not the raw samplesheet output) to SPADES `reads`.
3. Select SPADES and read the **Script** tab. The preamble defaults to `--isolate` and picks `-1/-2` or `-s` from `meta.single_end`. It passes the task’s memory to SPAdes. The output is renamed to `<sample>.contigs.fa.gz`.
4. On the **Module** tab, note the label `process_high`: 12 CPUs, 72 GB and 16 h by default. If your machine has less, the **Resource limits** on Pipeline › Resources (filled in from this computer) cap each request, so the task still runs.

### 4.2 QUAST

1. Drag **QUAST** to the right of SPADES.
2. Connect SPADES `contigs` to QUAST `consensus`. Both are square ports: the meta map travels with the contigs, so QUAST’s output names start with the sample id.

### 4.3 How channels pair up

You did not have to tell SPAdes which reads belong to which sample. Each item in a channel is self-contained: `[meta, files]`. A process with one input runs once per item, in parallel. Later, when a process needs two per-sample inputs together, you will match them by `meta` with **join**.

### 4.4 Test

Press **Ctrl+F5** again. You now get 8 tasks: FASTQC, FASTP, SPADES and QUAST, each run for two samples. While it runs, notice the order: SPADES for a sample starts as soon as its FASTP finishes. It does not wait for the other sample.

**Checkpoint:** samplesheet → FASTP → SPADES → QUAST, plus FASTQC; a green stub run with 8 tasks.

## Lesson 5: Typing and AMR

**Goal:** run MLST, ABRicate and AMRFinderPlus on every assembly. You will learn about fan-out, pipeline parameters and value channels.

### 5.1 Fan-out from the contigs

1. Drag **MLST**, **ABRICATE** and **AMRFINDERPLUS** (under Taxonomy & typing, and Annotation & AMR) into a column next to QUAST.
2. Connect SPADES `contigs` to MLST `fasta`, ABRICATE `assembly` and AMRFINDERPLUS `fasta`. SPADES now has four wires leaving one port. Each item is copied to all four.
3. Select ABRICATE and open the Call tab. Its preamble defaults to `--db card`. To screen ResFinder instead, set **ext.args** to `--db resfinder`.

### 5.2 A database parameter

AMRFINDERPLUS has a second input, `db`, a round `path` port. Its database is a folder that every task needs, so it comes from a pipeline parameter.

1. Open **Pipeline › Parameters** and click **Add**:

| Field | Value |
| --- | --- |
| Name | `amrfinder_db` |
| Type | directory-path |
| Default | *(empty)* |
| Req. | ticked |
| Group | Reference options |
| Description | AMRFinderPlus database folder |

2. In the Library under **Channels**, drag **Single file (value)** onto the canvas. Set Variable to `ch_amrfinder_db` and Argument to `params.amrfinder_db`.
3. Connect its output to AMRFINDERPLUS `db`.

### 5.3 Why a value channel

A queue channel is consumed: each item goes to one task. If the database were a `fromPath` queue channel holding one item, only the first sample would get it, and AMRFINDERPLUS would run once. A value channel (`channel.value(file(...))`) can be read any number of times, so every sample’s task gets the same database. Use **Single file (value)** for references, indexes and databases.

If you forget the parameter, the Problems panel shows `params.amrfinder_db is used in ... but not declared`, and the Inspector offers a **Declare params.amrfinder\_db** button.

### 5.4 Get the database (for real runs later)

```bash
mkdir -p ~/refs && cd ~/refs
docker run --rm -u $(id -u):$(id -g) -v "$PWD":/w -w /w \
  quay.io/biocontainers/ncbi-amrfinderplus:4.2.7--hf69ffd2_0 \
  amrfinder_update -d amrfinder_db
```

The database ends up in a dated subfolder inside `~/refs/amrfinder_db/`, with `latest` pointing at it. Use `~/refs/amrfinder_db/latest` as the parameter value.

### 5.5 Test

Stub test again (**Ctrl+F5**): 14 tasks. The test profile points `amrfinder_db` at a placeholder in `assets/test/`, so the stub run needs no download.

**Checkpoint:** contigs fan out to four analyses, and `amrfinder_db` appears in `nextflow.config`, in `nextflow_schema.json` and in the Run panel’s parameter form.

## Lesson 6: One MultiQC report

**Goal:** gather the QC outputs of every sample into a single MultiQC report. You will learn about mix, map and collect, the three operators used most.

### 6.1 The problem

MultiQC must run once, over all the files. Each QC output is a per-sample channel of `[meta, file]`. You need to merge three channels, drop the meta maps, and gather everything into one list.

### 6.2 Build it

1. **mix**: in the Library under **Operators › Combine**, drag **mix** onto the canvas. Set Variable to `ch_multiqc_files`.
2. Connect FASTQC `zip` to the mix’s `in` port. A new empty input, `in2`, appears. Connect FASTP `json` to it, then QUAST `tsv` to `in3`. A mix node grows one input per wire.
3. **map**: drag **map** (Operators › Transform) after the mix. Set Variable to `ch_multiqc_paths` and Closure to:

```groovy
{ _meta, f -> f }
```

The closure takes each `[meta, file]` and returns just the file. The leading underscore tells `nextflow lint` that `meta` is deliberately unused.

4. **collect**: drag **collect** (Operators › Collect) after the map. Set Variable to `ch_multiqc_input`. It waits for every item and emits one list.
5. Drag **MULTIQC** in and connect the collect’s output to its `multiqc_files` input. That port is round (`path`) with `stageAs: "?/*"`, which puts each file in its own numbered folder so files with the same name do not collide.

### 6.3 Shortcut: insert operators on a wire

Instead of dragging each operator in, you can connect the mix’s output straight to MULTIQC, then right-click the wire and choose **Insert operator › collect**. Do it again for **map**, which goes on the wire before the collect. Weft splits the wire and places the operator.

### 6.4 Software versions

You never wired a `versions` output, but every module emits one. Weft mixes them into `ch_versions` automatically (Pipeline › General › *Collect software versions*). After a run, `results-test/pipeline_info/software_versions.yml` lists every tool and version.

### 6.5 Test

Stub test: 15 tasks. MULTIQC runs once, after the last QUAST task finishes.

**Checkpoint:** a single MULTIQC task, and `results-test/multiqc/` exists.

## Lesson 7: Tune each call

**Goal:** control arguments, output names, what gets published, resources and optional steps, without touching the modules.

All of these live on the Inspector’s **Call** tab and are written to `conf/modules.config`. Watch that file in the Code panel as you go.

### 7.1 Arguments that depend on parameters

**ext.args** takes either a plain string, which Weft quotes for you, or a Groovy closure starting with `{`. A closure is evaluated per task, so it can use `params` and `meta`.

1. On **Pipeline › Parameters**, add `min_contig` (integer, default `500`, group *Assembly options*).
2. Select QUAST and set ext.args to:

```groovy
{ "--min-contig ${params.min_contig}" }
```

At run time, `--min_contig 200` changes it with no edits to the pipeline.

### 7.2 Output names

**ext.prefix** sets the base of the output file names. Most templates default to `${meta.id}`. For QUAST, set it to:

```groovy
{ "${meta.id}.assembly" }
```

The report becomes `sample1.assembly.report.tsv`.

### 7.3 Publishing

Each call publishes to `--outdir/<tool>` by default, copying every output except `versions.yml`.

| Want | Set on the Call tab |
| --- | --- |
| SPAdes contigs in `assemblies/` | Folder: `assemblies` |
| Only the HTML and JSON from fastp, not the trimmed reads | Pattern: `*.{html,json}` |
| Symlinks instead of copies for FastQC | Mode: `symlink` |
| Nothing published from a step | Untick *Publish this call’s outputs* |

The default Mode follows `params.publish_dir_mode`, so users can switch every step at once with `--publish_dir_mode symlink`.

### 7.4 Resources

SPAdes is the most memory-hungry step. To give this call more memory without changing the `process_high` label for everything else, enter `memory` `96.GB` under **Resources for this call**. On a laptop, the resource limits still cap it at your RAM.

With **Retry failed tasks with more resources** on (Pipeline › Resources), a SPAdes task killed for running out of memory (exit 137 or 140) is retried, with its request multiplied by `task.attempt`.

### 7.5 Optional steps

Make ABRicate optional:

1. Add the parameter `skip_abricate` (boolean, default `false`).
2. On ABRICATE’s Call tab, set **ext.when** to `{ !params.skip_abricate }`.

With `--skip_abricate true`, ABRicate tasks are skipped, and everything that does not depend on them still runs.

### 7.6 Test

Stub test. Then open `results-test/` and check the new `assemblies/` folder and the fastp folder (HTML and JSON only). Run it again from the Run panel with `skip_abricate` ticked in the parameter form. No ABRICATE tasks appear.

**Checkpoint:** `conf/modules.config` has `withName` blocks for FASTP, QUAST, SPADES and ABRICATE with your settings.

## Lesson 8: Package QC as a subworkflow

**Goal:** turn FastQC and fastp into a reusable `READ_QC` subworkflow and call it from the main workflow. You will learn about take, emit and nested run status.

### 8.1 Extract

1. Hold Ctrl and click **FASTQC** and **FASTP** to select both.
2. Press **Ctrl+G** (Edit › Extract selection to subworkflow) and name it `READ_QC`.
3. Weft does three things:
   - creates a new workflow `READ_QC` and opens it in a tab;
   - adds a **take** node for each channel that came in, and an **emit** node for each output used outside;
   - replaces the two processes on the main canvas with one orange `READ_QC` node, wired as before.

### 8.2 Inside the subworkflow

On the `READ_QC` tab you will find:

- one take node, `ch_samples`, feeding both processes. Rename it to `reads` in the Inspector: its name is the subworkflow’s input name;
- emit nodes `reads` (trimmed reads), `zip` (FastQC) and `json` (fastp).

The generated `subworkflows/local/read_qc/main.nf`:

```groovy
workflow READ_QC {
    take:
    reads

    main:
    ch_versions = channel.empty()
    FASTQC(reads)
    ch_versions = ch_versions.mix(FASTQC.out.versions)
    FASTP(reads)
    ch_versions = ch_versions.mix(FASTP.out.versions)

    emit:
    zip      = FASTQC.out.zip
    reads    = FASTP.out.reads
    json     = FASTP.out.json
    versions = ch_versions
}
```

The `versions` emit is added automatically. Back on the main workflow, Weft mixes it into the pipeline’s version collection.

### 8.3 Settings follow the calls

Your FASTP `ext.args` and publishing from Lesson 7 moved with the call. In `conf/modules.config` the selector is now `withName: '(.+:)?READ_QC:FASTP'`, which matches FASTP wherever READ\_QC is used.

### 8.4 Reuse

- Double-click the `READ_QC` node to open its tab. The **main** tab takes you back.
- **Pipeline › New subworkflow** makes an empty one. Add take and emit nodes from **Library › Workflow I/O**.
- Subworkflows are listed under **Library › Subworkflows**. Drag one in again to call it a second time, and give the second call an alias.

### 8.5 Test

Stub test. Same task count as before. In the Tasks tab, processes now appear as `READ_QC:FASTQC` and `READ_QC:FASTP`. On the main canvas, the READ\_QC node’s status pill adds up both: ✓ 4/4.

**Checkpoint:** the main canvas shows samplesheet → READ\_QC → SPADES, and the run is still green.

## Lesson 9: Route samples and use metadata

**Goal:** assemble paired-end and single-end samples with different SPAdes settings, pass each sample’s organism to AMRFinderPlus, and print a summary line. You will learn about branch, aliases, mix, meta-driven arguments and code nodes.

### 9.1 Branch on read layout

1. Delete the wire from READ\_QC `reads` to SPADES (select it and press Delete).
2. Drag **branch** (Operators › Fork) between them. Set Variable to `ch_trimmed` and **Closure params** to `meta, _reads`.
3. Open **Edit branch outputs** and add two labels, in this order:

| Label | Condition |
| --- | --- |
| `paired` | `!meta.single_end` |
| `single` | `true` |

Each item goes to the first label whose condition is true, so `single` catches everything else. The node now has two output ports: `paired` and `single`.

4. Connect READ\_QC `reads` to the branch input, and branch `paired` to SPADES `reads`.

### 9.2 A second call of the same module

1. In **Library › Project modules**, double-click **SPADES** to add a second call of the module you already have.
2. Weft gives it the alias `SPADES_2`. Change the alias on the Call tab to `SPADES_SE`. A module called twice in one workflow needs a different alias for each call.
3. Set ext.args on SPADES\_SE to `--careful`. This replaces the module’s default `--isolate`.
4. Connect branch `single` to SPADES\_SE `reads`.

The generated code includes the module twice:

```groovy
include { SPADES } from './modules/local/spades/main'
include { SPADES as SPADES_SE } from './modules/local/spades/main'
```

### 9.3 Merge the branches

1. Add a **mix** with Variable `ch_contigs`. Connect SPADES `contigs` and SPADES\_SE `contigs` to it.
2. Connect the mix output to QUAST `consensus`, MLST `fasta`, ABRICATE `assembly` and AMRFINDERPLUS `fasta`. Each new wire replaces the old one from SPADES, because an input takes one wire.

### 9.4 Metadata-driven arguments

AMRFinderPlus also screens for point mutations when told the organism. Your samplesheet’s `organism` column is already in `meta.organism` (Lesson 1). On AMRFINDERPLUS’s Call tab, set ext.args to:

```groovy
{ meta.organism ? "--organism ${meta.organism}" : '' }
```

The closure is evaluated for every sample, so samples with an organism get the flag and the rest run without it. Valid names come from `amrfinder --list_organisms`, for example `Escherichia`, `Klebsiella_pneumoniae` or `Staphylococcus_aureus`.

### 9.5 A code node

1. Add **Library › Workflow I/O › Groovy code**. Set Title to `count assemblies`, Inputs to `ch_contigs`, and leave Outputs empty.
2. Set Code to:

```groovy
ch_contigs
    .count()
    .view { n -> "Assembled ${n} genomes" }
```

3. Connect the mix output to the code node’s `ch_contigs` port.

Code nodes are for logic that has no node of its own. Their text goes into the workflow as written. Weft checks the variable names you list, and `nextflow lint` checks the code.

### 9.6 Test

Stub test. The console prints `Assembled 2 genomes`. Both test samples are paired-end, so SPADES\_SE shows no tasks. To exercise it, add a single-end row to the test data through Pipeline › Profiles › Test profile parameters, pointing `input` at your own samplesheet.

**Checkpoint:** READ\_QC → branch → two SPAdes calls → mix → four analyses and a code node. 0 errors, and lint is clean.

## Lesson 10: Write your own process

**Goal:** a `SUMMARISE_RESULTS` process that runs your own Python script on all MLST and ABRicate reports and writes one table: sample, scheme, ST and AMR genes. You will learn how to write modules, use `bin/` scripts, stage inputs and write stubs.

### 10.1 Add the script to the pipeline

1. Open **Pipeline › Files**, click **New**, and enter the path `bin/summarise.py`.
2. Paste in this script. It uses only the Python standard library, so a plain Python image is enough:

```python
#!/usr/bin/env python3
"""Combine MLST and AMR reports into one table: sample, scheme, ST, AMR genes."""
import argparse
import csv
import pathlib

ap = argparse.ArgumentParser()
ap.add_argument("--mlst", required=True, help="folder of *.mlst.tsv files")
ap.add_argument("--amr", required=True, help="folder of *.abricate.tsv files")
ap.add_argument("--out", required=True)
a = ap.parse_args()

rows = {}
for f in sorted(pathlib.Path(a.mlst).glob("*.tsv")):
    sample = f.name.split(".")[0]
    for line in f.read_text().splitlines():
        cols = line.split("\t")
        if len(cols) >= 3:
            rows.setdefault(sample, {}).update(scheme=cols[1], st=cols[2])
for f in sorted(pathlib.Path(a.amr).glob("*.tsv")):
    sample = f.name.split(".")[0]
    with f.open() as fh:
        genes = sorted({r["GENE"] for r in csv.DictReader(fh, delimiter="\t") if r.get("GENE")})
    rows.setdefault(sample, {})["genes"] = ",".join(genes)

with open(a.out, "w") as out:
    out.write("sample\tscheme\tst\tamr_genes\n")
    for sample in sorted(rows):
        r = rows[sample]
        out.write(f"{sample}\t{r.get('scheme', '-')}\t{r.get('st', '-')}\t{r.get('genes', '')}\n")
```

On export, Weft makes everything in `bin/` executable. Nextflow adds `bin/` to every task's `PATH`, so the script can be called by its name.

### 10.2 Create the module

1. Add **Process templates › Utilities › NEW\_PROCESS** to the canvas, then select it.
2. On the **Module** tab, rename it to `SUMMARISE_RESULTS` and set Description to *One table of ST and AMR genes per sample*.
3. Replace **Inputs** with:

```groovy
path(mlst, stageAs: "mlst/*")
path(amr, stageAs: "amr/*")
```

`stageAs` puts each set of reports in its own folder in the task directory, which is what the script expects.

4. Replace **Outputs** with:

```groovy
path "summary.tsv", emit: summary
path "versions.yml", emit: versions
```

5. Clear **tag**: there is no `meta` in this process, and the validator warns if a tag uses it. Leave the label as `process_single`.
6. Set Container to `docker.io/library/python:3.12-slim` and Conda to `conda-forge::python=3.12`.

### 10.3 Script and stub

On the **Script** tab:

- Clear **Groovy preamble**, which refers to `meta`.
- Set **Command** to the following:

```bash
summarise.py --mlst mlst --amr amr --out summary.tsv

cat <<-END_VERSIONS > versions.yml
"${task.process}":
    python: \$(python3 --version | cut -d" " -f2)
END_VERSIONS
```

`${task.process}` is a Nextflow variable, filled in before the script runs. `\$(...)` is escaped, so bash runs it inside the task.

- Set **Stub** to `touch summary.tsv versions.yml`. You can also click **Generate stub** to build it from the outputs.

### 10.4 Wire it

The process runs once over all samples, so each input needs every report in one list:

1. MLST `tsv` → **map** with closure `{ _meta, f -> f }` → **collect** → SUMMARISE\_RESULTS `mlst`.
2. ABRICATE `report` → **map** with the same closure → **collect** → SUMMARISE\_RESULTS `amr`.

This is the same pattern as MultiQC in Lesson 6.

### 10.5 Optional: draft it with the local AI

With the local model running, the Script tab's **Draft with local AI…** button turns a description such as *"Combine MLST and ABRicate TSVs into one table per sample with a Python script in bin/"* into a full process. Review what it gives you, just as you would review hand-written code.

### 10.6 Test

Stub test: 16 tasks, and `results-test/summarise/summary.tsv` exists, empty in a stub run. With `--skip_abricate true` from Lesson 7, SUMMARISE\_RESULTS is skipped too: a `collect` of an empty channel emits nothing. To keep it running, right-click the wire from the ABRicate collect to SUMMARISE\_RESULTS and choose **Insert operator › ifEmpty**, with value `[]`. An empty channel then becomes one empty list, and the script just reports no AMR genes.

**Checkpoint:** a custom module with a script in `bin/`, wired to all samples, and a green stub run.

## Lesson 11: Lint, run for real, resume and debug

**Goal:** run the pipeline on real isolates with Docker, recover from a failure without starting over, and learn how to debug a task.

### 11.1 Lint

Press **Ctrl+Shift+L**. `nextflow lint` checks every generated file, and the results join the Problems panel. You want 0 errors. Typical warnings point at unused closure parameters: prefix them with `_` as in Lessons 6 and 9.

### 11.2 Prepare real input

You need two or three of your own bacterial isolates (Illumina FASTQ) and the AMRFinderPlus database from Lesson 5.4. Write `~/runs/batch1/samplesheet.csv` with absolute paths:

```csv
sample,fastq_1,fastq_2,organism
EC01,/data/EC01_R1.fastq.gz,/data/EC01_R2.fastq.gz,Escherichia
KP07,/data/KP07_R1.fastq.gz,/data/KP07_R2.fastq.gz,Klebsiella_pneumoniae
```

The test profile’s synthetic reads are fine for stub runs, but not for real tools. They assemble into contigs too short for QUAST, and they carry placeholder organism names that AMRFinderPlus rejects.

### 11.3 Run

1. In the Run panel, set Profile to `docker`, and untick **Stub** and **Resume**.
2. In the parameter form, set `input` to the samplesheet, `outdir` to `/home/<you>/runs/batch1/results`, and `amrfinder_db` to `~/refs/amrfinder_db/latest`.
3. Press **F5**. The first run pulls each container image, which takes a few minutes. Docker must work for your user (`docker info` must succeed without sudo).
4. Watch the canvas. Several samples run in parallel. Each node’s pill counts its finished tasks, and wires into running nodes animate.
5. When it finishes, click **Report**. The execution report shows per-task CPU, memory and time. Use it to tune labels and call resources.

### 11.4 A failure on purpose

1. On ABRICATE’s Call tab, change ext.args to `--db not_a_database`.
2. Press **F5** with **Resume** ticked. Everything before ABRicate is taken from the cache: those nodes show ↻ in teal, and the console reports them as `cached`.
3. ABRICATE turns red with ✗. Nextflow stops the run: the default error strategy finishes running tasks and then exits.
4. In the **Tasks** tab, double-click the failed ABRICATE row. The **.command.err** tab shows ABRicate’s complaint about the unknown database, and the exit code is shown.
5. Optional: click **Explain failure with local AI**. It sends the script, stderr and log tail to your local model only.
6. Click **Terminal here** and run `bash .command.run`. You reproduce the failure in the exact container and environment, which is the fastest way to try fixes.

### 11.5 Fix and resume

1. Set ext.args back to `--db card`.
2. Press **F5** with Resume on. Only ABRICATE and SUMMARISE\_RESULTS run again. Everything else is cached, so a fix to a late step costs minutes, not hours.
3. Open the **History** tab. Both runs are there, with result, duration, task count and command line.

### 11.6 When resume does not help

Editing a module’s script, container or inputs changes its task hashes. That step and everything downstream of it run again, which is correct. **Run › Clean work directory** deletes the cache completely, after asking you to confirm.

**Checkpoint:** `results/summarise/summary.tsv` lists each isolate’s MLST scheme, ST and AMR genes, and `results/multiqc/multiqc_report.html` opens in your browser.

## Lesson 12: Publish with workflow outputs

**Goal:** replace the per-call `publishDir` settings with Nextflow's newer *workflow outputs*. One place in `main.nf` then declares exactly what the pipeline delivers.

### 12.1 Why

With `publishDir`, every process decides what to copy, and `results/` fills with intermediate files. With workflow outputs, you name the deliverables (assemblies, the summary table, the MultiQC report) and nothing else is published. Workflow outputs need Nextflow 25.10 or newer; this machine has 26.04.

### 12.2 Switch mode

1. Open **Pipeline › General**, and set Publishing to **Workflow outputs: publish: + output {}**.
2. Select any process. The Publishing fields are gone from its Call tab: per-call publishing does not apply in this mode.

### 12.3 Add publish nodes

Publish nodes live in the entry workflow (the **main** tab). Add three from **Library › Workflow I/O › Publish (workflow output)**:

| Name | Connect from | Path | Index file |
| --- | --- | --- | --- |
| `assemblies` | the `ch_contigs` mix output | `assemblies` | `assemblies.csv` |
| `summary` | SUMMARISE\_RESULTS `summary` | `.` |  |
| `multiqc` | MULTIQC `report` | `multiqc` |  |

Weft generates:

```groovy
    publish:
    assemblies = ch_contigs
    multiqc = MULTIQC.out.report
    summary = SUMMARISE_RESULTS.out.summary
}

output {
    assemblies {
        path 'assemblies'
        index {
            path 'assemblies.csv'
        }
    }
    multiqc {
        path 'multiqc'
    }
    summary {
        path '.'
    }
}
```

### 12.4 Test

Stub test, then look at `results-test/`. It holds only `assemblies/`, `assemblies.csv`, `multiqc/`, `summary.tsv` and `pipeline_info/`. The index file lists each sample's meta map next to its published assembly:

```csv
"[id:sample1, organism:A, single_end:false]",".../results-test/assemblies/sample1.contigs.fa.gz"
```

It is a machine-readable record of what was published, for each sample.

### 12.5 Going further

- **Path** can also be a closure, to place files by metadata. See the Nextflow documentation on workflow outputs for its exact form in your Nextflow version, and stub-test it before relying on it.
- **Extra output directives** take any other option of the `output { }` block.
- To go back, set Publishing to *publishDir* again. Your per-call settings from Lesson 7 were kept.

**Checkpoint:** `results-test/` holds only the three deliverables plus `pipeline_info/`.

## Lesson 13: nf-core modules and importing pipelines

**Goal:** add a community-maintained nf-core module to your pipeline, then bring an existing Nextflow pipeline into Weft.

### 13.1 Download the nf-core library (once)

1. Choose **Pipeline › Download / update nf-core modules**. Weft asks before making a shallow git clone of github.com/nf-core/modules into `~/.cache/weft/nf-core-modules`. It was about 160 MB in December 2026.
2. When it finishes, the Library’s **nf-core** section lists every module; there were 2,206 at that time. Run the same menu item again later to update with `git pull`.

### 13.2 Add seqkit/stats

Add assembly statistics with the nf-core `seqkit/stats` module:

1. Type `seqkit` in the Library search box. Under **nf-core**, double-click **seqkit/stats**.
2. A `SEQKIT_STATS` node appears. On its Module tab, the fields are read-only: nf-core modules stay exactly as upstream, and the export copies the whole module folder to `modules/nf-core/seqkit/stats/`.
3. Connect the `ch_contigs` mix output to its `reads` input. The port name comes from the module’s declaration; the module accepts any FASTA or FASTQ.
4. Stub test: 18 tasks, including two SEQKIT\_STATS tasks.

Things to know about current nf-core modules:

- Many report versions through `topic: versions` channels instead of a `versions.yml` file. Weft leaves those outputs as they are.
- Their containers often come from `community.wave.seqera.io`. These work with the docker and singularity profiles like any other image.
- To change one, click **Fork to local module** on the Module tab. The module becomes a local, editable module under `modules/local/` for every call that uses it.

### 13.3 Import an existing pipeline

Any DSL2 pipeline folder with a `main.nf` can be imported. For practice, use the pipeline you just built: you can compare the result with what you know.

1. Choose **File › Import Nextflow pipeline (main.nf)…** and pick `~/pipelines/bact-wgs/main.nf`.
2. Weft rebuilds the project: modules (SEQKIT\_STATS recognised as nf-core), parameters with their schema groups, the samplesheet with its four columns, `bin/summarise.py`, and the workflow graph, laid out automatically.
3. Some operator chains come back as **code nodes** rather than operator nodes. The code is identical, and you can keep editing it as text. Your hand-built graph had 5 operators; the import has a mix of operator and code nodes.
4. Export and stub test the imported project. It runs the same 18 tasks.

For a third-party pipeline, the same steps apply. Its modules, configs and schema come across. Advanced Groovy becomes code nodes, so the import never drops logic it does not understand. Check the Problems panel afterwards, then lint and stub test before trusting it.

**Checkpoint:** an nf-core module in your pipeline, and a successful re-import of your own pipeline.

## Lesson 14: Share and deploy

**Goal:** keep the pipeline under version control, run it on an HPC cluster, and check it automatically on every change.

### 14.1 Version control

The exported folder already has a `.gitignore`, which ignores `work/`, `results*/`, `.nextflow*` and `.nf-test*`. Commit the design and the generated code together:

```bash
cd ~/pipelines
git init
git add bact-wgs.weft bact-wgs/
git commit -m "bact-wgs 1.0.0"
```

The `.weft` file is JSON, so diffs are readable. The generated code lets reviewers who do not use Weft see exactly what runs. Bump **Version** on Pipeline › General for each release. It goes into `manifest.version` and the README.

### 14.2 Run on a SLURM cluster

1. On **Pipeline › Profiles**, tick **slurm** and fill in the SLURM queue (for example `short`) and account (for example `mylab`). Weft writes:

```groovy
slurm {
    process.executor = 'slurm'
    process.queue = 'short'
    process.clusterOptions = '--account=mylab'
    executor.queueSize = 50
}
```

2. Set **Resource limits** on Pipeline › Resources to your cluster’s largest node, for example 64 CPUs, 512 GB and 72 h. The defaults describe this computer.
3. Export, then copy the folder to the cluster, or push it to git and clone it there.
4. On the login node, run:

```bash
export NXF_SINGULARITY_CACHEDIR=$HOME/.singularity-cache
nextflow run bact-wgs/main.nf -profile slurm,singularity \
  --input samplesheet.csv --outdir results \
  --amrfinder_db /shared/db/amrfinder/latest -resume
```

The singularity profile uses the Galaxy-depot images that Weft filled in for each template. The nf-core modules pull their OCI images. Use `apptainer` instead of `singularity` if that is what your cluster provides. Run Nextflow inside `tmux` or `screen`, or submit it as a small job itself, so it survives logout.

### 14.3 Check every change automatically

Weft’s command line needs no display. A check script for CI or a git pre-commit hook:

```bash
#!/usr/bin/env bash
set -euo pipefail
weft --validate bact-wgs.weft                 # exit 1 on design errors
weft --export bact-wgs.weft bact-wgs          # regenerate the code
cd bact-wgs
nextflow lint .                               # official linter
nextflow run main.nf -profile test -stub      # wiring test, seconds, no containers
```

The last step can also be `nf-test test`, which runs the generated `tests/default.nf.test`.

### 14.4 Hand it to someone without Weft

The exported pipeline is self-contained. Send the folder or the git repository; the generated `README.md` explains the parameters and has a diagram. They need only Nextflow and a container engine:

```bash
nextflow run bact-wgs -profile docker --input samplesheet.csv --outdir results --amrfinder_db /path/to/db
```

**Checkpoint:** the pipeline is in git, a cluster command line is ready, and a check script passes.

## Exercises and next steps

Each exercise uses only what the lessons covered. After each one, stub-test; for the larger ones, also run on real data.

| # | Exercise | Hint |
| --- | --- | --- |
| 1 | Add Prokka annotation of each assembly, with `--kingdom Bacteria`, and include its summary in MultiQC. | Template PROKKA; connect `ch_contigs`; add its `txt` output to the MultiQC mix |
| 2 | Make AMRFinderPlus optional with a `skip_amrfinder` parameter. | `ext.when` as in Lesson 7.5 |
| 3 | Run SPAdes with `--isolate --cov-cutoff auto` only for `Staphylococcus_aureus` samples, and with the default for all others. | An ext.args closure on the SPADES call that tests `meta.organism`, as in Lesson 9.4 |
| 4 | Fail early, with a clear message, if a sample has no reads after trimming. | A **filter** or a code node with `error()`; check the size of the trimmed file |
| 5 | Add Kraken2 contamination screening on the trimmed reads, with the database as a parameter. | Template KRAKEN2; database through **Single file (value)**, as in Lesson 5 |
| 6 | Group samples by `meta.organism` and build one phylogeny per organism from the assemblies. | **map** to `[meta.organism, contigs]`, then **groupTuple**, then MAFFT and IQTREE. Core-genome alignment needs more tools; this exercise is about the channel logic. |
| 7 | Move typing and AMR (MLST, ABRicate, AMRFinderPlus, SUMMARISE\_RESULTS) into a `TYPING_AMR` subworkflow that takes contigs and the AMR database. | Select them and press Ctrl+G; check the take order |
| 8 | Replace the ABRICATE template with the nf-core `abricate/run` module. | Lesson 13; compare its input and output names |
| 9 | Make the pipeline run on Nanopore reads instead: NanoPlot, Chopper, Flye. | Look at the bundled `nanopore-assembly` example |
| 10 | Add a SLURM profile for your institute and run the pipeline there on 20 isolates. | Lesson 14.2; tune labels from the execution report |

### Where to go next

- Open the six bundled examples (**File › New pipeline…**) and read their graphs. Each shows a different pattern: subworkflows and join (viral-amplicon), branch and code nodes (metagenomic-profiling), workflow outputs (nanopore-assembly).
- The [Weft user manual](manual.md) (**Help › User manual**, F1) describes every panel, field and setting.
- Nextflow’s own documentation covers the operators in depth: [nextflow.io/docs](https://www.nextflow.io/docs/latest/).
- The nf-core module catalogue is at [nf-co.re/modules](https://nf-co.re/modules).
