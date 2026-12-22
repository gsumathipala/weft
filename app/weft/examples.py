"""Programmatic project builder and example pipelines."""
from __future__ import annotations

import copy

from . import library
from .model import Edge, Node, Param, Project, WorkflowDef, new_id

COLW = 290


class Builder:
    def __init__(self, project: Project, wf: WorkflowDef | None = None):
        self.p = project
        self.wf = wf or project.entry_wf

    def _node(self, kind, col, row, **props):
        n = Node(id=new_id("n"), kind=kind, x=col * COLW, y=row * 150.0, props=props)
        self.wf.nodes[n.id] = n
        return n

    def param(self, name, type="string", default="", description="", group="Input/output options", **kw):
        if not self.p.param(name):
            self.p.params.append(Param(name, type, default, description, group=group, **kw))

    def source(self, name, factory, arg, col, row, **props):
        return self._node("source", col, row, name=name, factory=factory, arg=arg,
                          options=props.pop("options", "checkIfExists: true" if factory in (
                              "fromFilePairs", "fromPath", "file") else ""), **props)

    def samplesheet(self, name, col, row, columns, arg="params.input", id_column="sample"):
        return self._node("source", col, row, name=name, factory="samplesheet", arg=arg, id_column=id_column,
                          columns=columns, options="")

    def proc(self, template, col, row, alias=None, **props):
        mod = library.get_template(template) if isinstance(template, str) else copy.deepcopy(template)
        mod = self.p.add_module(mod)
        return self._node("process", col, row, module=mod.id, alias=alias or mod.name,
                          publish={"enabled": True}, **props)

    def op(self, op, col, row, var, **props):
        return self._node("operator", col, row, op=op, var=var, **props)

    def take(self, name, col, row, index=0, **props):
        return self._node("take", col, row, name=name, index=index, **props)

    def emit(self, name, col, row, index=0):
        return self._node("emit", col, row, name=name, index=index)

    def publish(self, name, col, row, path="", index=""):
        return self._node("publish", col, row, name=name, path=path or name, index=index)

    def code(self, title, col, row, inputs, outputs, body):
        return self._node("code", col, row, title=title, inputs=inputs, outputs=outputs, body=body)

    def sub(self, workflow: WorkflowDef, col, row, **props):
        return self._node("subworkflow", col, row, workflow=workflow.id, alias=workflow.name, **props)

    def link(self, src, sport, dst, dport="in"):
        self.wf.edges.append(Edge(new_id("e"), src.id, sport, dst.id, dport))


READS_COLS = [
    {"name": "sample", "type": "string", "required": True, "meta": True, "pattern": "^\\S+$"},
    {"name": "fastq_1", "type": "file", "required": True, "meta": False, "pattern": "^\\S+\\.f(ast)?q\\.gz$"},
    {"name": "fastq_2", "type": "file", "required": False, "meta": False, "pattern": "^\\S+\\.f(ast)?q\\.gz$"},
]


def _multiqc(b: Builder, sources, col, row):
    """mix QC outputs -> strip meta -> collect -> MULTIQC"""
    first, *rest = sources
    mix = b.op("mix", col, row, "ch_multiqc_files", n_inputs=len(sources))
    for i, (node, port) in enumerate(sources):
        b.link(node, port, mix, "in" if i == 0 else f"in{i + 1}")
    strip = b.op("map", col + 1, row, "ch_multiqc_paths", closure="{ it -> it instanceof List ? it[1] : it }")
    b.link(mix, "out", strip)
    coll = b.op("collect", col + 2, row, "ch_multiqc_input")
    b.link(strip, "out", coll)
    mqc = b.proc("MULTIQC", col + 3, row)
    b.link(coll, "out", mqc, "multiqc_files")
    return mqc


def bacterial_isolate() -> Project:
    p = Project.new("bacterial-isolate")
    p.description = "Bacterial isolate WGS: read QC, trimming, de novo assembly, assembly QC, annotation, MLST and AMR screening."
    p.params[0].mimetype = "text/csv"
    p.params[0].schema = "assets/schema_input.json"
    b = Builder(p)
    ss = b.samplesheet("ch_samples", 0, 1, READS_COLS)
    fqc = b.proc("FASTQC", 1, 0)
    fp = b.proc("FASTP", 1, 2)
    b.link(ss, "out", fqc, "reads")
    b.link(ss, "out", fp, "reads")
    sp = b.proc("SPADES", 2, 2)
    b.link(fp, "reads", sp, "reads")
    qu = b.proc("QUAST", 3, 0)
    pk = b.proc("PROKKA", 3, 1, ext_args="--kingdom Bacteria")
    ml = b.proc("MLST", 3, 3)
    ab = b.proc("ABRICATE", 3, 4, ext_args="--db card")
    for n, port in ((qu, "consensus"), (pk, "fasta"), (ml, "fasta"), (ab, "assembly")):
        b.link(sp, "contigs", n, port)
    _multiqc(b, [(fqc, "zip"), (fp, "json"), (qu, "tsv"), (pk, "txt")], 4, 2)
    return p


def viral_amplicon() -> Project:
    p = Project.new("viral-amplicon")
    p.description = "Viral amplicon sequencing (e.g. ARTIC): trimming, alignment, primer trimming and consensus calling with iVar."
    b = Builder(p)
    p.params[0].description = "Glob for paired FASTQ files, e.g. 'data/*_R{1,2}.fastq.gz'"
    p.params[0].type = "file-path-pattern"
    b.param("fasta", "file-path", "", "Reference genome FASTA.", required=True)
    b.param("primer_bed", "file-path", "", "Primer scheme BED file (ARTIC/iVar format).", required=True)
    b.param("min_depth", "integer", "10", "Minimum depth to call a consensus base.", group="Consensus options")

    # subworkflow: ALIGN_BWA
    sub = WorkflowDef(id=new_id("w"), name="ALIGN_BWA", description="Align reads with BWA-MEM, sort and index.")
    p.workflows[sub.id] = sub
    sb = Builder(p, sub)
    t_reads = sb.take("reads", 0, 0, index=0, comment="channel: [ val(meta), [ reads ] ]", shape="tuple(val,path)")
    t_index = sb.take("index", 0, 1, index=1, comment="channel: path(bwa index)", shape="path")
    mem = sb.proc("BWA_MEM", 1, 0)
    sb.link(t_reads, "out", mem, "reads")
    sb.link(t_index, "out", mem, "index")
    srt = sb.proc("SAMTOOLS_SORT", 2, 0)
    sb.link(mem, "sam", srt, "input")
    idx = sb.proc("SAMTOOLS_INDEX", 3, 1)
    sb.link(srt, "bam", idx, "bam")
    fs = sb.proc("SAMTOOLS_FLAGSTAT", 3, 2)
    sb.link(srt, "bam", fs, "bam")
    j = sb.op("join", 4, 0, "ch_bam_bai", args={"by": "0"})
    sb.link(srt, "bam", j, "in")
    sb.link(idx, "bai", j, "right")
    e1 = sb.emit("bam_bai", 5, 0, index=0)
    sb.link(j, "out", e1)
    e2 = sb.emit("flagstat", 5, 2, index=1)
    sb.link(fs, "flagstat", e2)

    reads = b.source("ch_reads", "fromFilePairs", "params.input", 0, 1)
    ref = b.source("ch_fasta", "file", "params.fasta", 0, 3)
    bed = b.source("ch_primer_bed", "file", "params.primer_bed", 0, 4)
    fp = b.proc("FASTP", 1, 1)
    b.link(reads, "out", fp, "reads")
    bi = b.proc("BWA_INDEX", 1, 3)
    b.link(ref, "out", bi, "fasta")
    al = b.sub(sub, 2, 2)
    b.link(fp, "reads", al, "reads")
    b.link(bi, "index", al, "index")
    tr = b.proc("IVAR_TRIM", 3, 2)
    b.link(al, "bam_bai", tr, "bam_bai")
    b.link(bed, "out", tr, "bed")
    st2 = b.proc("SAMTOOLS_SORT", 4, 2, alias="SAMTOOLS_SORT_TRIMMED", ext_prefix='{ "${meta.id}.trim" }')
    b.link(tr, "bam", st2, "input")
    cons = b.proc("IVAR_CONSENSUS", 5, 2, ext_args="{ \"-t 0.75 -q 20 -m ${params.min_depth} -n N\" }")
    b.link(st2, "bam", cons, "bam")
    b.link(ref, "out", cons, "fasta")
    _multiqc(b, [(fp, "json"), (al, "flagstat"), (tr, "log")], 6, 3)
    return p


def nanopore_assembly() -> Project:
    p = Project.new("nanopore-assembly")
    p.description = "Oxford Nanopore long-read QC, filtering, de novo assembly and assembly QC. Uses workflow outputs (publish:)."
    p.config["publishing"] = "outputs"
    p.params[0].description = "Glob for ONT FASTQ files, e.g. 'data/*.fastq.gz'"
    p.params[0].type = "file-path-pattern"
    b = Builder(p)
    b.param("min_length", "integer", "1000", "Minimum read length kept by chopper.", group="Filtering options")
    reads = b.source("ch_reads", "fromPath", "params.input", 0, 1, meta=True)
    npl = b.proc("NANOPLOT", 1, 0)
    ch = b.proc("CHOPPER", 1, 2, ext_args="{ \"-q 10 -l ${params.min_length}\" }")
    b.link(reads, "out", npl, "ontfile")
    b.link(reads, "out", ch, "fastq")
    fl = b.proc("FLYE", 2, 2)
    b.link(ch, "fastq", fl, "reads")
    qu = b.proc("QUAST", 3, 1)
    b.link(fl, "fasta", qu, "consensus")
    pub1 = b.publish("assemblies", 3, 3, path="assembly")
    b.link(fl, "fasta", pub1)
    pub2 = b.publish("nanoplot", 2, 0, path="qc/nanoplot")
    b.link(npl, "html", pub2)
    pub3 = b.publish("quast", 4, 1, path="qc/quast")
    b.link(qu, "results", pub3)
    return p


def metagenomics() -> Project:
    p = Project.new("metagenomic-profiling")
    p.description = "Shotgun metagenomic taxonomic profiling with Kraken2 and Bracken, with a per-sample summary step."
    b = Builder(p)
    p.params[0].mimetype = "text/csv"
    p.params[0].schema = "assets/schema_input.json"
    b.param("kraken2_db", "directory-path", "", "Kraken2 database folder (also used by Bracken).", required=True,
            group="Database options")
    ss = b.samplesheet("ch_samples", 0, 1, READS_COLS)
    db = b.source("ch_kraken2_db", "file", "params.kraken2_db", 0, 3)
    fp = b.proc("FASTP", 1, 1)
    b.link(ss, "out", fp, "reads")
    br = b.op("branch", 2, 1, "ch_trimmed", params="meta, reads",
              labels=[["paired", "!meta.single_end"], ["single", "true"]])
    b.link(fp, "reads", br)
    mx = b.op("mix", 3, 1, "ch_for_kraken", n_inputs=2, comment="Both branches go to Kraken2 (shows branch + mix)")
    b.link(br, "paired", mx, "in")
    b.link(br, "single", mx, "in2")
    kr = b.proc("KRAKEN2", 4, 1)
    b.link(mx, "out", kr, "reads")
    b.link(db, "out", kr, "db")
    bk = b.proc("BRACKEN", 5, 1)
    b.link(kr, "report", bk, "report")
    b.link(db, "out", bk, "db")
    code = b.code("count samples", 6, 3, ["ch_bracken"], ["ch_sample_count"],
                  "ch_sample_count = ch_bracken\n    .count()\n    .view { n -> \"Profiled ${n} samples\" }")
    b.link(bk, "tsv", code, "ch_bracken")
    _multiqc(b, [(fp, "json"), (kr, "report")], 5, 3)
    return p


def rnaseq() -> Project:
    p = Project.new("rnaseq-quant")
    p.description = "RNA-seq transcript quantification with Salmon (selective alignment)."
    b = Builder(p)
    p.params[0].mimetype = "text/csv"
    p.params[0].schema = "assets/schema_input.json"
    b.param("transcriptome", "file-path", "", "Transcriptome FASTA used to build the Salmon index.", required=True,
            group="Reference options")
    ss = b.samplesheet("ch_samples", 0, 1, READS_COLS + [
        {"name": "condition", "type": "string", "required": False, "meta": True, "pattern": ""}])
    tx = b.source("ch_transcriptome", "file", "params.transcriptome", 0, 3)
    fqc = b.proc("FASTQC", 1, 0)
    fp = b.proc("FASTP", 1, 1)
    b.link(ss, "out", fqc, "reads")
    b.link(ss, "out", fp, "reads")
    si = b.proc("SALMON_INDEX", 1, 3)
    b.link(tx, "out", si, "transcriptome")
    sq = b.proc("SALMON_QUANT", 2, 2)
    b.link(fp, "reads", sq, "reads")
    b.link(si, "index", sq, "index")
    _multiqc(b, [(fqc, "zip"), (fp, "json"), (sq, "results")], 3, 1)
    return p


def blank() -> Project:
    p = Project.new("my-pipeline")
    b = Builder(p)
    reads = b.source("ch_reads", "fromFilePairs", "params.input", 0, 1)
    fqc = b.proc("FASTQC", 1, 1)
    b.link(reads, "out", fqc, "reads")
    p.params[0].type = "file-path-pattern"
    p.params[0].description = "Glob for paired FASTQ files, e.g. 'data/*_R{1,2}.fastq.gz'"
    return p


def _laid_out(fn):
    def build():
        from .canvas import auto_layout
        p = fn()
        for wf in p.workflows.values():
            for nid, (x, y) in auto_layout(p, wf).items():
                wf.nodes[nid].x, wf.nodes[nid].y = x, y
        return p
    build.__name__ = fn.__name__
    return build


EXAMPLES = {
    "Starter: reads → FastQC": _laid_out(blank),
    "Bacterial isolate: assembly, typing & AMR": _laid_out(bacterial_isolate),
    "Viral amplicon consensus (iVar, subworkflow)": _laid_out(viral_amplicon),
    "Nanopore assembly (workflow outputs)": _laid_out(nanopore_assembly),
    "Metagenomic profiling (branch, code node)": _laid_out(metagenomics),
    "RNA-seq quantification (Salmon)": _laid_out(rnaseq),
}
