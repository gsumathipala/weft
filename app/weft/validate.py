"""Static checks of a project graph (fast, run on every edit)."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .codegen import has_cycle
from .graph import FACTORIES, OPERATORS, input_ports, output_ports
from .model import IDENT_RE, PROC_NAME_RE
from .nfparse import decl_output_names, parse_decl

RESERVED = {"channel", "Channel", "params", "workflow", "task", "process", "file", "files", "log", "nextflow",
            "projectDir", "launchDir", "moduleDir", "baseDir", "it", "this", "def", "in", "as", "if", "else",
            "return", "true", "false", "null", "new", "for", "while", "include", "from", "output", "main"}


@dataclass
class Problem:
    severity: str  # error | warning | info
    message: str
    wf_id: str = ""
    node_id: str = ""
    module_id: str = ""
    where: str = ""


def shapes_compatible(a: str, b: str):
    """Return None if fine, else a short reason."""
    if not a or not b or "any" in (a, b):
        return None
    if a == b:
        return None
    ta, tb = a.startswith("tuple("), b.startswith("tuple(")
    if ta and tb:
        na, nb = a[6:-1].split(","), b[6:-1].split(",")
        if len(na) != len(nb):
            return f"tuple of {len(na)} elements goes into a tuple of {len(nb)}"
        return None  # val/path mixing inside tuples is common (files as vals)
    if ta != tb:
        return f"{a} goes into {b}"
    if {a, b} <= {"val", "path", "each", "env"}:
        return None if "each" in (a, b) else (f"{a} goes into {b}" if {a, b} == {"val", "path"} else None)
    return None


def _params_referenced(project) -> dict:
    refs = {}
    pat = re.compile(r"\bparams\.([A-Za-z_]\w*)")

    def scan(text, where):
        for m in pat.finditer(text or ""):
            refs.setdefault(m.group(1), where)

    for m in project.modules.values():
        for attr in ("preamble", "script", "stub", "stub_preamble", "extra_directives", "when", "tag"):
            scan(getattr(m, attr), f"module {m.name}")
        for ln in m.inputs + m.outputs:
            scan(ln, f"module {m.name}")
        for fname, txt in m.files.items():
            if fname.startswith("tests/") or "/tests/" in fname:
                continue  # nf-core module tests use their own params
            scan(txt, f"module {m.name}")
    for wf in project.workflows.values():
        for n in wf.nodes.values():
            for k, v in n.props.items():
                if isinstance(v, str):
                    scan(v, f"{wf.name}")
                elif isinstance(v, dict):
                    for vv in v.values():
                        if isinstance(vv, str):
                            scan(vv, f"{wf.name}")
                elif isinstance(v, list):
                    for item in v:
                        if isinstance(item, (list, tuple)):
                            for vv in item:
                                if isinstance(vv, str):
                                    scan(vv, wf.name)
    cfg = project.config
    for key in ("extra_config", "custom_profiles", "env"):
        scan(cfg.get(key, ""), "configuration")
    for _k, v in cfg.get("test_params", []):
        scan(str(v), "test profile")
    for txt in project.extra_files.values():
        scan(txt, "project files")
    return refs


def _sub_recursion(project, wf, stack=()):
    if wf.id in stack:
        return True
    for n in wf.nodes.values():
        if n.kind == "subworkflow":
            sub = project.workflows.get(n.props.get("workflow"))
            if sub and _sub_recursion(project, sub, stack + (wf.id,)):
                return True
    return False


def validate(project) -> list:
    P = []
    add = lambda sev, msg, **kw: P.append(Problem(sev, msg, **kw))
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._/-]*$", project.name or ""):
        add("error", "Pipeline name must start with a letter or digit and contain only letters, digits, . _ - /")
    outputs_mode = project.config.get("publishing") == "outputs"

    # modules ------------------------------------------------------------
    names_seen = {}
    for m in project.modules.values():
        mk = dict(module_id=m.id, where=f"module {m.name}")
        if not PROC_NAME_RE.match(m.name):
            add("error", f"Process name '{m.name}' must be UPPER_CASE (letters, digits, underscores)", **mk)
        if m.name in names_seen:
            add("error", f"Two modules are both named {m.name}", **mk)
        names_seen[m.name] = m.id
        if m.readonly:
            continue
        if not m.outputs:
            add("warning", f"{m.name} declares no outputs", **mk)
        for ln in m.inputs + m.outputs:
            d = parse_decl(ln)
            if d is None or not d.parts:
                add("error", f"{m.name}: cannot parse declaration '{ln}'", **mk)
        outs = decl_output_names(m.outputs)
        for nm in outs:
            if not IDENT_RE.match(nm):
                add("error", f"{m.name}: output name '{nm}' is not a valid identifier (set emit:)", **mk)
        if m.kind in ("script", "shell") and not m.script.strip():
            add("error", f"{m.name} has an empty script", **mk)
        if '"""' in m.script or '"""' in m.stub:
            add("error", f"{m.name}: script must not contain triple quotes", **mk)
        if not m.container.strip() and not m.container_singularity.strip() and m.kind != "exec":
            add("warning", f"{m.name} has no container: it will fail under docker/singularity profiles", **mk)
        if not m.conda.strip() and m.kind != "exec" and project.config.get("profiles", {}).get("conda"):
            add("info", f"{m.name} has no conda package: the conda profile cannot provide its tools", **mk)
        if not m.stub.strip() and m.kind != "exec":
            add("info", f"{m.name} has no stub block: -stub test runs will execute the real command", **mk)
        if m.tag.strip() and "meta" in m.tag and not any("meta" in x for x in m.inputs):
            add("warning", f"{m.name}: tag uses meta but no input declares val(meta)", **mk)

    # params ---------------------------------------------------------------
    seen = set()
    for prm in project.params:
        if not IDENT_RE.match(prm.name):
            add("error", f"Parameter '{prm.name}' is not a valid identifier", where="parameters")
        if prm.name in seen:
            add("error", f"Parameter '{prm.name}' is defined twice", where="parameters")
        seen.add(prm.name)
        if prm.type in ("integer", "number") and str(prm.default).strip() and \
                not re.match(r"^-?\d+(\.\d+)?([eE]-?\d+)?$", str(prm.default).strip()):
            add("warning", f"Parameter '{prm.name}' is {prm.type} but its default is '{prm.default}'",
                where="parameters")
    refs = _params_referenced(project)
    for name, where in refs.items():
        if name not in seen:
            add("warning", f"params.{name} is used in {where} but not declared", where="parameters")
    for prm in project.params:
        if not prm.builtin and prm.name not in refs:
            add("info", f"Parameter '{prm.name}' is declared but never used", where="parameters")

    # workflows ------------------------------------------------------------
    wf_names = set()
    for wf in project.workflows.values():
        wk = dict(wf_id=wf.id)
        if not wf.entry:
            if not IDENT_RE.match(wf.name):
                add("error", f"Subworkflow name '{wf.name}' is not a valid identifier", **wk)
            if wf.name in wf_names or project.module_by_name(wf.name):
                add("error", f"Name '{wf.name}' is used by more than one workflow or module", **wk)
            wf_names.add(wf.name)
            if _sub_recursion(project, wf):
                add("error", f"Subworkflow {wf.name} calls itself (directly or indirectly)", **wk)
        if not wf.nodes:
            add("warning", f"Workflow {wf.name} is empty", **wk)
        if has_cycle(wf):
            add("error", f"Workflow {wf.name} contains a cycle: channels cannot feed back", **wk)
        aliases, variables = {}, {}
        for n in wf.nodes.values():
            nk = dict(wf_id=wf.id, node_id=n.id, where=wf.name)
            p = n.props
            if n.kind == "process":
                mod = project.modules.get(p.get("module"))
                if not mod:
                    add("error", "Process node refers to a missing module", **nk)
                    continue
                alias = p.get("alias") or mod.name
                if not PROC_NAME_RE.match(alias):
                    add("error", f"Alias '{alias}' must be UPPER_CASE", **nk)
                if alias in aliases:
                    add("error", f"{alias} is called twice in {wf.name}: give the second call a different alias",
                        **nk)
                aliases[alias] = n.id
            elif n.kind == "subworkflow":
                sub = project.workflows.get(p.get("workflow"))
                if not sub:
                    add("error", "Subworkflow node refers to a missing workflow", **nk)
                    continue
                if sub.entry:
                    add("error", "The entry workflow cannot be called as a subworkflow", **nk)
                alias = p.get("alias") or sub.name
                if alias in aliases:
                    add("error", f"{alias} is called twice in {wf.name}", **nk)
                aliases[alias] = n.id
            elif n.kind == "source":
                var = p.get("name", "")
                fac = p.get("factory")
                if fac not in FACTORIES:
                    add("error", f"Unknown channel factory '{fac}'", **nk)
                if fac not in ("empty",) and not (p.get("arg") or "").strip() and fac != "samplesheet":
                    add("error", f"Channel {var}: the factory needs an argument", **nk)
                if fac == "samplesheet":
                    cols = p.get("columns") or []
                    if not cols:
                        add("error", f"Samplesheet {var} has no columns", **nk)
                    for c in cols:
                        if not IDENT_RE.match(c.get("name", "")):
                            add("error", f"Samplesheet column '{c.get('name')}' is not a valid identifier", **nk)
                variables.setdefault(var, []).append(n.id)
            elif n.kind == "operator":
                var = p.get("var", "")
                op = p.get("op")
                spec = OPERATORS.get(op)
                if not spec:
                    add("error", f"Unknown operator '{op}'", **nk)
                    continue
                if spec.labels:
                    labs = [lab for lab, _c in p.get("labels", []) if lab]
                    if not labs:
                        add("error", f"{op} {var} needs at least one output label", **nk)
                    for lab in labs:
                        if not IDENT_RE.match(lab):
                            add("error", f"{op} label '{lab}' is not a valid identifier", **nk)
                    if len(set(labs)) != len(labs):
                        add("error", f"{op} {var} has duplicate labels", **nk)
                if spec.closure == "required" and not (p.get("closure") or "").strip():
                    add("info", f"{var}: .{op} has no closure; the default {spec.closure_default} is used", **nk)
                variables.setdefault(var, []).append(n.id)
            elif n.kind == "code":
                for o in p.get("outputs", []):
                    if not IDENT_RE.match(o):
                        add("error", f"Code node output '{o}' is not a valid identifier", **nk)
                for i in p.get("inputs", []):
                    if not IDENT_RE.match(i):
                        add("error", f"Code node input '{i}' is not a valid identifier", **nk)
            elif n.kind == "take":
                if wf.entry:
                    add("error", "take: is only allowed in subworkflows", **nk)
                variables.setdefault(p.get("name", ""), []).append(n.id)
            elif n.kind == "emit":
                if wf.entry:
                    add("warning", "emit: in the entry workflow is ignored; use Publish nodes", **nk)
            elif n.kind == "publish":
                if not wf.entry:
                    add("error", "Publish nodes are only allowed in the entry workflow", **nk)
                elif not outputs_mode:
                    add("warning", "Publish node is ignored: set Publishing to 'workflow outputs' in "
                                   "Pipeline settings", **nk)
                if not IDENT_RE.match(p.get("name", "")):
                    add("error", f"Publish name '{p.get('name')}' is not a valid identifier", **nk)
        for var, ids in variables.items():
            if not IDENT_RE.match(var or ""):
                add("error", f"'{var}' is not a valid variable name", wf_id=wf.id, node_id=ids[0], where=wf.name)
            elif var in RESERVED:
                add("error", f"'{var}' is a reserved name", wf_id=wf.id, node_id=ids[0], where=wf.name)
            if len(ids) > 1:
                add("error", f"Variable '{var}' is defined by {len(ids)} nodes", wf_id=wf.id, node_id=ids[1],
                    where=wf.name)
            if var in aliases:
                add("error", f"'{var}' is both a variable and a process/subworkflow name", wf_id=wf.id,
                    node_id=ids[0], where=wf.name)
        for kind in ("take", "emit", "publish"):
            nm = [n.props.get("name") for n in wf.nodes_of(kind)]
            if len(nm) != len(set(nm)):
                add("error", f"Duplicate {kind} names in {wf.name}", wf_id=wf.id)

        # ports and edges --------------------------------------------------
        port_cache = {}
        for n in wf.nodes.values():
            port_cache[n.id] = ({p.key: p for p in input_ports(project, wf, n)},
                                {p.key: p for p in output_ports(project, wf, n)})
        into = {}
        for e in wf.edges:
            if e.src not in wf.nodes or e.dst not in wf.nodes:
                add("error", "A connection points to a deleted node", wf_id=wf.id)
                continue
            ins, _ = port_cache[e.dst]
            _, outs = port_cache[e.src]
            if e.src_port not in outs:
                add("error", f"Connection from a port that no longer exists ('{e.src_port}')", wf_id=wf.id,
                    node_id=e.src, where=wf.name)
                continue
            if e.dst_port not in ins:
                add("error", f"Connection into a port that no longer exists ('{e.dst_port}')", wf_id=wf.id,
                    node_id=e.dst, where=wf.name)
                continue
            into.setdefault((e.dst, e.dst_port), []).append(e)
            why = shapes_compatible(outs[e.src_port].shape, ins[e.dst_port].shape)
            if why:
                add("warning", f"Shape mismatch on {e.src_port} → {e.dst_port}: {why}", wf_id=wf.id, node_id=e.dst,
                    where=wf.name)
        for n in wf.nodes.values():
            ins, _ = port_cache[n.id]
            for key, pi in ins.items():
                es = into.get((n.id, key), [])
                if len(es) > 1:
                    add("error", f"Input '{key}' has {len(es)} connections; combine channels with mix first",
                        wf_id=wf.id, node_id=n.id, where=wf.name)
                if not es and pi.required:
                    add("error", f"Input '{key}' is not connected", wf_id=wf.id, node_id=n.id, where=wf.name)
    return P
