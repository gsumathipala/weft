"""Node kinds, the operator catalogue and port computation."""
from __future__ import annotations

from dataclasses import dataclass, field

from .nfparse import decl_input_names, decl_output_names, parse_decl

# ----------------------------------------------------------------------------
# channel factories

FACTORIES = {
    "fromFilePairs": {"label": "File pairs (reads)", "shape": "tuple(val,path)",
                      "arg": "params.input", "options": "checkIfExists: true",
                      "doc": "Emits [id, [read1, read2]] tuples for files matching a glob such as "
                             "'data/*_R{1,2}.fastq.gz'. Optional: size: 1 for single-end."},
    "fromPath": {"label": "Files (glob)", "shape": "path", "arg": "params.input",
                 "options": "checkIfExists: true",
                 "doc": "Emits each file matching a path or glob pattern."},
    "samplesheet": {"label": "Samplesheet (CSV)", "shape": "tuple(val,path)", "arg": "params.input",
                    "options": "",
                    "doc": "Reads a CSV samplesheet and builds [meta, files] tuples. Configure the ID, "
                           "metadata and file columns; generates assets/schema_input.json."},
    "file": {"label": "Single file (value)", "shape": "path", "arg": "params.fasta",
             "options": "checkIfExists: true",
             "doc": "A value channel holding one file, e.g. a reference genome. Value channels can be "
                    "consumed any number of times."},
    "value": {"label": "Value", "shape": "val", "arg": "params.value", "options": "",
              "doc": "A value channel holding a single value."},
    "of": {"label": "Values (of)", "shape": "val", "arg": "1, 2, 3", "options": "",
           "doc": "Emits each argument as an item."},
    "fromList": {"label": "From list", "shape": "val", "arg": "['a', 'b']", "options": "",
                 "doc": "Emits each element of a list."},
    "fromSRA": {"label": "SRA accessions", "shape": "tuple(val,path)", "arg": "params.sra_ids",
                "options": "",
                "doc": "Downloads FASTQ files for SRA/ENA accessions (needs NCBI_API_KEY for heavy use)."},
    "watchPath": {"label": "Watch path", "shape": "path", "arg": "'data/*.fastq.gz'", "options": "",
                  "doc": "Watches a folder and emits files as they appear (stream processing)."},
    "empty": {"label": "Empty", "shape": "any", "arg": "", "options": "",
              "doc": "An empty channel."},
    "topic": {"label": "Topic", "shape": "any", "arg": "'versions'", "options": "",
              "doc": "Collects every output declared with `topic:` of that name (Nextflow 25.04+)."},
    "custom": {"label": "Custom expression", "shape": "any", "arg": "channel.of(1)", "options": "",
               "doc": "Any Groovy expression that evaluates to a channel."},
}


# ----------------------------------------------------------------------------
# operators


@dataclass
class OpSpec:
    name: str
    category: str
    doc: str
    closure: str = "none"  # none | optional | required
    closure_default: str = ""
    positional: list = field(default_factory=list)  # [(name, default, kind)]
    named: list = field(default_factory=list)  # [(name, default, kind)]
    extra_inputs: list = field(default_factory=list)
    variadic: bool = False
    labels: bool = False  # branch / multiMap
    passthrough: bool = False


def _o(*a, **k):
    return OpSpec(*a, **k)


OPERATORS = {o.name: o for o in [
    # transforming
    _o("map", "Transform", "Transforms each item with a closure.", "required", "{ meta, reads -> [meta, reads] }"),
    _o("flatMap", "Transform", "Maps each item to a collection whose elements are emitted individually.",
       "required", "{ it -> it }"),
    _o("filter", "Filter", "Emits only the items for which the closure is true.", "required",
       "{ meta, reads -> !meta.single_end }"),
    _o("collect", "Collect", "Collects all items into a single list (a value channel).", "optional", "",
       named=[("flat", "", "bool"), ("sort", "", "raw")]),
    _o("toList", "Collect", "Collects all items into one list without flattening."),
    _o("toSortedList", "Collect", "Collects all items into a sorted list.", "optional", ""),
    _o("flatten", "Transform", "Flattens nested lists so each element is emitted individually."),
    _o("groupTuple", "Group", "Groups tuples sharing the same key.", named=[
        ("by", "", "raw"), ("size", "", "int"), ("sort", "", "raw"), ("remainder", "", "bool")]),
    _o("transpose", "Group", "Transposes each tuple: the inverse of groupTuple.", named=[
        ("by", "", "raw"), ("remainder", "", "bool")]),
    _o("reduce", "Math", "Folds items into a single value.", "required", "{ a, b -> a + b }",
       positional=[("seed", "", "raw")]),
    _o("buffer", "Group", "Groups items in buffers of a given size.", named=[
        ("size", "2", "int"), ("skip", "", "int"), ("remainder", "", "bool")]),
    _o("collate", "Group", "Groups items into lists of a given length.", positional=[
        ("size", "2", "int"), ("step", "", "int")]),
    _o("unique", "Filter", "Removes duplicate items.", "optional", ""),
    _o("distinct", "Filter", "Removes consecutive duplicate items.", "optional", ""),
    _o("first", "Filter", "Emits the first item (or first matching a condition).", "optional", ""),
    _o("last", "Filter", "Emits the last item."),
    _o("take", "Filter", "Emits the first n items.", positional=[("n", "1", "int")]),
    _o("randomSample", "Filter", "Emits n randomly chosen items.", positional=[("n", "10", "int"), ("seed", "", "int")]),
    _o("count", "Math", "Counts the items.", "optional", ""),
    _o("sum", "Math", "Sums the items.", "optional", ""),
    _o("min", "Math", "Emits the minimum item.", "optional", ""),
    _o("max", "Math", "Emits the maximum item.", "optional", ""),
    _o("ifEmpty", "Other", "Emits a default value (or fails) when the channel is empty.",
       positional=[("value", "[]", "raw")]),
    _o("view", "Other", "Prints each item to the console; passes items through.", "optional", "",
       passthrough=True),
    _o("dump", "Other", "Prints items when the pipeline runs with -dump-channels.", "optional", "",
       named=[("tag", "", "str"), ("pretty", "", "bool")], passthrough=True),
    _o("until", "Filter", "Emits items until the closure returns true.", "required", "{ it == 'STOP' }"),
    _o("splitCsv", "Split", "Parses CSV text or files into rows.", named=[
        ("header", "true", "bool"), ("sep", "", "str"), ("skip", "", "int"), ("strip", "", "bool"),
        ("quote", "", "str")]),
    _o("splitFasta", "Split", "Splits FASTA files into chunks.", named=[
        ("by", "1000", "int"), ("file", "true", "bool"), ("record", "", "raw"), ("size", "", "str")]),
    _o("splitFastq", "Split", "Splits FASTQ files into chunks.", named=[
        ("by", "100000", "int"), ("pe", "", "bool"), ("file", "true", "bool"), ("record", "", "raw")]),
    _o("splitText", "Split", "Splits text files into lines or chunks.", named=[
        ("by", "", "int"), ("file", "", "bool")]),
    _o("splitJson", "Split", "Splits JSON arrays or objects into items.", named=[("path", "", "str")]),
    _o("collectFile", "Collect", "Collects items into one or more files.", "optional", "", named=[
        ("name", "'collected.txt'", "str"), ("newLine", "true", "bool"), ("sort", "", "raw"),
        ("storeDir", "", "raw"), ("keepHeader", "", "bool"), ("skip", "", "int"), ("seed", "", "raw")]),
    # combining
    _o("join", "Combine", "Joins items from two channels by a matching key (inner join by default).",
       extra_inputs=["right"], named=[("by", "", "raw"), ("remainder", "", "bool"),
                                      ("failOnMismatch", "", "bool"), ("failOnDuplicate", "", "bool")]),
    _o("combine", "Combine", "Cartesian product of two channels, or matching by key with by:.",
       extra_inputs=["right"], named=[("by", "", "raw")]),
    _o("cross", "Combine", "Emits pairs of items with matching keys.", "optional", "", extra_inputs=["right"]),
    _o("mix", "Combine", "Merges items from several channels into one (order not kept).", variadic=True),
    _o("concat", "Combine", "Concatenates channels, keeping their order.", variadic=True),
    # forking
    _o("branch", "Fork", "Routes each item to one of several output channels by condition.", labels=True),
    _o("multiMap", "Fork", "Sends each item to several output channels, transforming it for each.", labels=True),
    # other
    _o("custom", "Other", "Any chain of operators, e.g. .map { ... }.filter { ... }", "none"),
]}


def op_input_keys(node) -> list:
    spec = OPERATORS.get(node.props.get("op"), OPERATORS["custom"])
    keys = ["in"] + list(spec.extra_inputs)
    if spec.variadic:
        n = max(2, int(node.props.get("n_inputs", 2) or 2))
        keys = ["in"] + [f"in{i}" for i in range(2, n + 1)]
    return keys


# ----------------------------------------------------------------------------
# ports


@dataclass
class PortInfo:
    key: str
    label: str
    shape: str = "any"
    required: bool = True
    detail: str = ""


def _sorted_by_index(nodes):
    return sorted(nodes, key=lambda n: (int(n.props.get("index", 0) or 0), n.y, n.x))


def workflow_has_versions(project, wf, _seen=None) -> bool:
    if not project.config.get("collect_versions", True):
        return False
    _seen = _seen or set()
    if wf.id in _seen:
        return False
    _seen.add(wf.id)
    for n in wf.nodes.values():
        if n.kind == "process":
            mod = project.modules.get(n.props.get("module"))
            if mod and "versions" in decl_output_names(mod.outputs):
                return True
        elif n.kind == "subworkflow":
            sub = project.workflows.get(n.props.get("workflow"))
            if sub and workflow_has_versions(project, sub, _seen):
                return True
    return False


def take_nodes(wf):
    return _sorted_by_index(wf.nodes_of("take"))


def emit_nodes(wf):
    return _sorted_by_index(wf.nodes_of("emit"))


def input_ports(project, wf, node) -> list:
    k = node.kind
    if k == "process":
        mod = project.modules.get(node.props.get("module"))
        if not mod:
            return []
        names = decl_input_names(mod.inputs)
        out = []
        for nm, line in zip(names, mod.inputs):
            d = parse_decl(line)
            has_default = bool((node.props.get("defaults") or {}).get(nm, "").strip())
            out.append(PortInfo(nm, nm, d.shape if d else "any", not has_default, line))
        return out
    if k == "subworkflow":
        sub = project.workflows.get(node.props.get("workflow"))
        if not sub:
            return []
        res = []
        for t in take_nodes(sub):
            nm = t.props.get("name", "in")
            has_default = bool((node.props.get("defaults") or {}).get(nm, "").strip())
            res.append(PortInfo(nm, nm, t.props.get("shape", "any") or "any", not has_default,
                                t.props.get("comment", "")))
        return res
    if k == "operator":
        spec = OPERATORS.get(node.props.get("op"), OPERATORS["custom"])
        keys = op_input_keys(node)
        res = []
        for key in keys:
            res.append(PortInfo(key, key, "any", True, spec.doc if key == "in" else ""))
        return res
    if k in ("emit", "publish"):
        return [PortInfo("in", node.props.get("name", "out"), "any", True)]
    if k == "code":
        return [PortInfo(nm, nm, "any", True) for nm in node.props.get("inputs", [])]
    return []


def output_ports(project, wf, node) -> list:
    k = node.kind
    if k == "source":
        f = FACTORIES.get(node.props.get("factory"), FACTORIES["custom"])
        shape = f["shape"]
        if node.props.get("factory") == "samplesheet":
            n_files = len([c for c in node.props.get("columns", []) if c.get("type") == "file"])
            shape = "tuple(val,path)" if n_files else "tuple(val)"
        if node.props.get("factory") in ("fromPath", "watchPath") and node.props.get("meta"):
            shape = "tuple(val,path)"
        if node.props.get("chain", "").strip():
            shape = "any"
        return [PortInfo("out", node.props.get("name", "ch"), shape, True, f["doc"])]
    if k == "process":
        mod = project.modules.get(node.props.get("module"))
        if not mod:
            return []
        names = decl_output_names(mod.outputs)
        out = []
        for nm, line in zip(names, mod.outputs):
            d = parse_decl(line)
            out.append(PortInfo(nm, nm, d.shape if d else "any", not (d and d.optional), line))
        return out
    if k == "subworkflow":
        sub = project.workflows.get(node.props.get("workflow"))
        if not sub:
            return []
        res = [PortInfo(e.props.get("name", "out"), e.props.get("name", "out"), "any") for e in emit_nodes(sub)]
        if workflow_has_versions(project, sub) and not any(p.key == "versions" for p in res):
            res.append(PortInfo("versions", "versions", "path"))
        return res
    if k == "operator":
        spec = OPERATORS.get(node.props.get("op"), OPERATORS["custom"])
        if spec.labels:
            return [PortInfo(lab, lab, "any") for lab, _c in node.props.get("labels", []) if lab]
        return [PortInfo("out", "out", "any")]
    if k == "take":
        return [PortInfo("out", node.props.get("name", "in"), node.props.get("shape", "any") or "any")]
    if k == "code":
        return [PortInfo(nm, nm, "any") for nm in node.props.get("outputs", [])]
    return []


def node_title(project, node) -> str:
    k = node.kind
    p = node.props
    if k == "process":
        mod = project.modules.get(p.get("module"))
        return p.get("alias") or (mod.name if mod else "PROCESS")
    if k == "subworkflow":
        sub = project.workflows.get(p.get("workflow"))
        return p.get("alias") or (sub.name if sub else "SUBWORKFLOW")
    if k == "operator":
        return p.get("var") or p.get("op", "op")
    if k == "source":
        return p.get("name", "ch")
    if k in ("take", "emit", "publish"):
        return p.get("name", k)
    if k == "code":
        return p.get("title") or "code"
    return k


def node_subtitle(project, node) -> str:
    k = node.kind
    p = node.props
    if k == "process":
        mod = project.modules.get(p.get("module"))
        if mod and p.get("alias") and p.get("alias") != mod.name:
            return f"process · {mod.name}"
        return "process" + (" · nf-core" if mod and mod.source == "nf-core" else "")
    if k == "subworkflow":
        return "subworkflow"
    if k == "operator":
        return f".{p.get('op', '')}()"
    if k == "source":
        f = p.get("factory", "custom")
        return "channel." + f if f not in ("samplesheet", "file", "custom") else {
            "samplesheet": "samplesheet", "file": "file value", "custom": "expression"}[f]
    if k == "take":
        return "take"
    if k == "emit":
        return "emit"
    if k == "publish":
        return "publish"
    if k == "code":
        return "groovy"
    return ""


KIND_LABELS = {"source": "Channel", "process": "Process", "operator": "Operator", "subworkflow": "Subworkflow",
               "take": "Take", "emit": "Emit", "publish": "Publish", "code": "Code"}
