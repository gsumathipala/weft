"""Project data model for Weft.

A project holds module definitions (processes), workflows (graphs of nodes and
edges), pipeline parameters and configuration. Everything serialises to plain
JSON (*.weft files).
"""
from __future__ import annotations

import copy
import json
import os
import re
import uuid
from dataclasses import asdict, dataclass, field, fields

FORMAT_VERSION = 1
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
PROC_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")


def new_id(prefix: str = "n") -> str:
    return prefix + uuid.uuid4().hex[:10]


def sanitize_ident(text: str, upper: bool = False, lower: bool = False) -> str:
    s = re.sub(r"[^A-Za-z0-9_]", "_", (text or "").strip())
    s = re.sub(r"_+", "_", s).strip("_") or "x"
    if s[0].isdigit():
        s = "_" + s
    if upper:
        s = s.upper()
    if lower:
        s = s.lower()
    return s


def _from_dict(cls, data: dict):
    names = {f.name for f in fields(cls)}
    return cls(**{k: v for k, v in (data or {}).items() if k in names})


@dataclass
class ProcessDef:
    """A Nextflow process (module). Inputs/outputs are Nextflow declaration lines."""

    id: str
    name: str
    description: str = ""
    category: str = "Custom"
    inputs: list = field(default_factory=list)
    outputs: list = field(default_factory=list)
    tag: str = ""
    label: str = "process_single"
    cpus: str = ""
    memory: str = ""
    time: str = ""
    error_strategy: str = ""
    max_retries: str = ""
    cache: str = ""
    extra_directives: str = ""
    conda: str = ""
    container: str = ""  # docker / OCI image
    container_singularity: str = ""  # https://depot.galaxyproject.org/... or oras://
    when: str = "task.ext.when == null || task.ext.when"
    kind: str = "script"  # script | exec
    preamble: str = ""
    script: str = ""
    stub_preamble: str = ""
    stub: str = ""
    keywords: list = field(default_factory=list)
    tools: list = field(default_factory=list)  # [{name, description, homepage, doi, licence}]
    source: str = "local"  # local | nf-core
    nfcore_path: str = ""  # e.g. "samtools/sort"
    files: dict = field(default_factory=dict)  # original files for nf-core modules

    @property
    def readonly(self) -> bool:
        return self.source == "nf-core"

    def module_dir(self) -> str:
        if self.source == "nf-core" and self.nfcore_path:
            return f"modules/nf-core/{self.nfcore_path}"
        return f"modules/local/{self.name.lower()}"

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "ProcessDef":
        return _from_dict(cls, d)


PARAM_TYPES = ["string", "integer", "number", "boolean", "file-path", "directory-path", "file-path-pattern"]


@dataclass
class Param:
    name: str
    type: str = "string"
    default: str = ""
    description: str = ""
    help: str = ""
    group: str = "Input/output options"
    required: bool = False
    pattern: str = ""
    enum: str = ""  # comma separated
    mimetype: str = ""
    schema: str = ""  # e.g. assets/schema_input.json
    hidden: bool = False
    builtin: bool = False

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        return _from_dict(cls, d)


@dataclass
class Node:
    id: str
    kind: str  # source | process | operator | subworkflow | take | emit | publish | code
    x: float = 0.0
    y: float = 0.0
    props: dict = field(default_factory=dict)

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        return _from_dict(cls, d)


@dataclass
class Edge:
    id: str
    src: str
    src_port: str
    dst: str
    dst_port: str

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, d):
        return _from_dict(cls, d)


@dataclass
class WorkflowDef:
    id: str
    name: str
    entry: bool = False
    description: str = ""
    nodes: dict = field(default_factory=dict)  # id -> Node
    edges: list = field(default_factory=list)

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "entry": self.entry,
            "description": self.description,
            "nodes": [n.to_dict() for n in self.nodes.values()],
            "edges": [e.to_dict() for e in self.edges],
        }

    @classmethod
    def from_dict(cls, d):
        wf = cls(id=d["id"], name=d.get("name", "WORKFLOW"), entry=d.get("entry", False),
                 description=d.get("description", ""))
        for nd in d.get("nodes", []):
            n = Node.from_dict(nd)
            wf.nodes[n.id] = n
        wf.edges = [Edge.from_dict(e) for e in d.get("edges", [])]
        return wf

    # graph helpers -------------------------------------------------------
    def edges_into(self, node_id: str, port: str | None = None):
        return [e for e in self.edges if e.dst == node_id and (port is None or e.dst_port == port)]

    def edges_from(self, node_id: str, port: str | None = None):
        return [e for e in self.edges if e.src == node_id and (port is None or e.src_port == port)]

    def remove_node(self, node_id: str):
        self.nodes.pop(node_id, None)
        self.edges = [e for e in self.edges if e.src != node_id and e.dst != node_id]

    def nodes_of(self, kind: str):
        return [n for n in self.nodes.values() if n.kind == kind]


def default_labels():
    return [
        {"label": "process_single", "cpus": "1", "memory": "6.GB", "time": "4.h"},
        {"label": "process_low", "cpus": "2", "memory": "12.GB", "time": "4.h"},
        {"label": "process_medium", "cpus": "6", "memory": "36.GB", "time": "8.h"},
        {"label": "process_high", "cpus": "12", "memory": "72.GB", "time": "16.h"},
        {"label": "process_long", "cpus": "", "memory": "", "time": "20.h"},
        {"label": "process_high_memory", "cpus": "", "memory": "200.GB", "time": ""},
    ]


def _host_limits():
    cpus = os.cpu_count() or 4
    mem_gb = 16
    try:
        with open("/proc/meminfo") as fh:
            for line in fh:
                if line.startswith("MemTotal:"):
                    mem_gb = max(2, int(int(line.split()[1]) / 1024 / 1024 * 0.9))
                    break
    except OSError:
        pass
    return str(cpus), f"{mem_gb}.GB"


def default_config() -> dict:
    cpus, mem = _host_limits()
    return {
        "publishing": "publishDir",  # publishDir | outputs (workflow output block)
        "publish_mode": "copy",
        "collect_versions": True,
        "nf_schema": False,
        "nf_schema_version": "2.5.1",
        "generate_tests": True,
        "generate_test_data": True,
        "docker_registry": "quay.io",
        "resource_limits": {"cpus": cpus, "memory": mem, "time": "48.h"},
        "labels": default_labels(),
        "retry": True,
        "max_retries": "1",
        "profiles": {"debug": True, "conda": True, "mamba": True, "docker": True, "singularity": True,
                     "apptainer": True, "podman": False, "wave": False, "slurm": False},
        "slurm": {"queue": "", "account": "", "cluster_options": "", "queue_size": "50"},
        "custom_profiles": "",
        "test_params": [],  # [[name, value]]
        "env": "",  # raw lines inside env { }
        "extra_config": "",
        "trace_reports": True,
    }


BUILTIN_PARAMS = [
    Param("input", "file-path", "", "Path to comma-separated samplesheet or input files.",
          group="Input/output options", required=True, builtin=True),
    Param("outdir", "directory-path", "results", "Output directory where results are saved.",
          group="Input/output options", required=True, builtin=True),
    Param("publish_dir_mode", "string", "copy", "Method used to save pipeline results to output directory.",
          group="Generic options", enum="symlink,rellink,link,copy,copyNoFollow,move", hidden=True, builtin=True),
    Param("trace_report_suffix", "string", "", "Suffix to add to the trace report filenames (default: timestamp).",
          group="Generic options", hidden=True, builtin=True),
]


@dataclass
class Project:
    name: str = "my-pipeline"
    version: str = "1.0.0dev"
    description: str = ""
    author: str = ""
    homepage: str = ""
    license: str = "MIT"
    nextflow_version: str = "!>=25.04.0"
    params: list = field(default_factory=list)
    modules: dict = field(default_factory=dict)
    workflows: dict = field(default_factory=dict)
    entry: str = ""
    config: dict = field(default_factory=default_config)
    extra_files: dict = field(default_factory=dict)  # relative path -> text (bin/ scripts, assets)
    run_params: dict = field(default_factory=dict)
    runs: list = field(default_factory=list)
    export_dir: str = ""
    notes: str = ""

    # construction -----------------------------------------------------
    @classmethod
    def new(cls, name: str = "my-pipeline") -> "Project":
        p = cls(name=name)
        p.params = [copy.deepcopy(x) for x in BUILTIN_PARAMS]
        wf = WorkflowDef(id=new_id("w"), name="main", entry=True)
        p.workflows[wf.id] = wf
        p.entry = wf.id
        return p

    @property
    def entry_wf(self) -> WorkflowDef:
        return self.workflows[self.entry]

    def subworkflows(self):
        return [w for w in self.workflows.values() if not w.entry]

    def param(self, name):
        for p in self.params:
            if p.name == name:
                return p
        return None

    def module_by_name(self, name):
        for m in self.modules.values():
            if m.name == name:
                return m
        return None

    def workflow_by_name(self, name):
        for w in self.workflows.values():
            if w.name == name:
                return w
        return None

    def add_module(self, mod: ProcessDef) -> ProcessDef:
        """Add a module, reusing an identical-name module when present."""
        existing = self.module_by_name(mod.name)
        if existing:
            return existing
        if mod.id in self.modules:
            mod.id = new_id("m")
        self.modules[mod.id] = mod
        return mod

    def module_usage(self, module_id):
        out = []
        for wf in self.workflows.values():
            for n in wf.nodes.values():
                if n.kind == "process" and n.props.get("module") == module_id:
                    out.append((wf, n))
        return out

    # serialisation ----------------------------------------------------
    def to_dict(self) -> dict:
        return {
            "format": "weft",
            "format_version": FORMAT_VERSION,
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "author": self.author,
            "homepage": self.homepage,
            "license": self.license,
            "nextflow_version": self.nextflow_version,
            "params": [p.to_dict() for p in self.params],
            "modules": [m.to_dict() for m in self.modules.values()],
            "workflows": [w.to_dict() for w in self.workflows.values()],
            "entry": self.entry,
            "config": self.config,
            "extra_files": self.extra_files,
            "run_params": self.run_params,
            "runs": self.runs[-50:],
            "export_dir": self.export_dir,
            "notes": self.notes,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Project":
        p = cls()
        for k in ("name", "version", "description", "author", "homepage", "license", "nextflow_version",
                  "entry", "export_dir", "notes"):
            if k in d:
                setattr(p, k, d[k])
        p.params = [Param.from_dict(x) for x in d.get("params", [])]
        p.modules = {}
        for md in d.get("modules", []):
            m = ProcessDef.from_dict(md)
            p.modules[m.id] = m
        p.workflows = {}
        for wd in d.get("workflows", []):
            w = WorkflowDef.from_dict(wd)
            p.workflows[w.id] = w
        cfg = default_config()
        for k, v in (d.get("config") or {}).items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
        p.config = cfg
        p.extra_files = dict(d.get("extra_files", {}))
        p.run_params = dict(d.get("run_params", {}))
        p.runs = list(d.get("runs", []))
        if not p.workflows:
            wf = WorkflowDef(id=new_id("w"), name="main", entry=True)
            p.workflows[wf.id] = wf
        if p.entry not in p.workflows:
            ents = [w for w in p.workflows.values() if w.entry] or list(p.workflows.values())
            p.entry = ents[0].id
            ents[0].entry = True
        return p

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=1)

    @classmethod
    def from_json(cls, text: str) -> "Project":
        return cls.from_dict(json.loads(text))

    def save(self, path: str):
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(self.to_json())
        os.replace(tmp, path)

    @classmethod
    def load(cls, path: str) -> "Project":
        with open(path, encoding="utf-8") as fh:
            return cls.from_json(fh.read())

    def clone(self) -> "Project":
        return Project.from_dict(json.loads(self.to_json()))
