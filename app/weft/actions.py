"""Graph editing operations (pure functions on a Project, used inside Document.mutate)."""
from __future__ import annotations

import copy
import json

from . import library
from .examples import READS_COLS
from .graph import FACTORIES, OPERATORS, input_ports, output_ports, op_input_keys
from .model import Edge, Node, WorkflowDef, new_id, sanitize_ident


def used_names(project, wf):
    names = set()
    for n in wf.nodes.values():
        p = n.props
        for k in ("name", "var", "alias"):
            if p.get(k):
                names.add(p[k])
        if n.kind == "code":
            names.update(p.get("outputs", []))
        if n.kind == "process" and not p.get("alias"):
            m = project.modules.get(p.get("module"))
            if m:
                names.add(m.name)
    return names


def unique(base, taken):
    if base not in taken:
        return base
    k = 2
    while f"{base}_{k}" in taken:
        k += 1
    return f"{base}_{k}"


def make_node(project, wf, payload: dict, x: float, y: float, nfcore_loader=None):
    t = payload.get("type")
    taken = used_names(project, wf)
    props = {}
    kind = t
    if t == "source":
        fac = payload.get("factory", "fromPath")
        d = FACTORIES.get(fac, FACTORIES["custom"])
        base = {"fromFilePairs": "ch_reads", "fromPath": "ch_files", "samplesheet": "ch_samples",
                "file": "ch_reference", "value": "ch_value", "fromSRA": "ch_sra"}.get(fac, "ch_input")
        props = {"name": unique(base, taken), "factory": fac, "arg": d["arg"], "options": d["options"]}
        if fac == "samplesheet":
            props.update(columns=copy.deepcopy(READS_COLS), id_column="sample")
        if fac in ("fromFilePairs", "fromSRA"):
            props["meta"] = True
    elif t == "operator":
        op = payload.get("op", "map")
        spec = OPERATORS.get(op, OPERATORS["custom"])
        props = {"op": op, "var": unique(f"ch_{sanitize_ident(op, lower=True)}", taken)}
        if spec.closure == "required":
            props["closure"] = spec.closure_default
        if spec.labels:
            props["params"] = "meta, reads"
            props["labels"] = ([["paired", "!meta.single_end"], ["single", "true"]] if op == "branch" else
                               [["meta", "meta"], ["reads", "reads"]])
        if spec.variadic:
            props["n_inputs"] = 2
        for nm, dflt, _k in spec.positional + spec.named:
            if dflt and nm in ("size", "n", "by", "header", "name"):
                props.setdefault("args", {})[nm] = dflt
        if op == "custom":
            props["chain"] = ".map { it -> it }"
    elif t in ("template", "module", "nfcore"):
        kind = "process"
        if t == "template":
            mod = library.get_template(payload["name"])
            existing = project.module_by_name(mod.name)
            mod = existing or project.add_module(mod)
        elif t == "module":
            mod = project.modules[payload["id"]]
        else:
            existing = None
            mod = nfcore_loader(payload["path"]) if nfcore_loader else None
            if mod is None:
                raise ValueError(f"Cannot load nf-core module {payload.get('path')}")
            existing = project.module_by_name(mod.name)
            mod = existing or project.add_module(mod)
        props = {"module": mod.id, "alias": unique(mod.name, taken), "publish": {"enabled": True}}
    elif t == "subworkflow":
        sub = project.workflows[payload["id"]]
        props = {"workflow": sub.id, "alias": unique(sub.name, taken)}
    elif t == "take":
        idx = len(wf.nodes_of("take"))
        props = {"name": unique("ch_in" if idx else "ch_input", taken), "index": idx, "shape": "any",
                 "comment": ""}
    elif t == "emit":
        idx = len(wf.nodes_of("emit"))
        props = {"name": unique("out", {n.props.get("name") for n in wf.nodes_of("emit")}), "index": idx}
    elif t == "publish":
        props = {"name": unique("results", {n.props.get("name") for n in wf.nodes_of("publish")}),
                 "path": "results", "index": ""}
    elif t == "code":
        props = {"title": "code", "inputs": ["ch_in"], "outputs": [unique("ch_out", taken)],
                 "body": f"{unique('ch_out', taken)} = ch_in\n    .map {{ it -> it }}"}
    else:
        raise ValueError(f"unknown item {t}")
    n = Node(id=new_id("n"), kind=kind, x=x, y=y, props=props)
    wf.nodes[n.id] = n
    return n


def connect(project, wf, old_edge_id, src, sport, dst, dport):
    """Connect src.sport -> dst.dport. Inputs take a single connection: an existing
    connection into dport is replaced."""
    if old_edge_id:
        wf.edges = [e for e in wf.edges if e.id != old_edge_id]
    if src == dst:
        return None
    if any(e.src == src and e.src_port == sport and e.dst == dst and e.dst_port == dport for e in wf.edges):
        return None
    dnode = wf.nodes.get(dst)
    if dnode is None:
        return None
    if dnode.kind == "operator" and OPERATORS.get(dnode.props.get("op"), OPERATORS["custom"]).variadic:
        keys = op_input_keys(dnode)
        if any(e.dst == dst and e.dst_port == dport for e in wf.edges):
            free = [k for k in keys if not any(e.dst == dst and e.dst_port == k for e in wf.edges)]
            if free:
                dport = free[0]
            else:
                dnode.props["n_inputs"] = len(keys) + 1
                dport = f"in{len(keys) + 1}"
    wf.edges = [e for e in wf.edges if not (e.dst == dst and e.dst_port == dport)]
    # refuse cycles
    reach = {dst}
    changed = True
    while changed:
        changed = False
        for e in wf.edges:
            if e.src in reach and e.dst not in reach:
                reach.add(e.dst)
                changed = True
    if src in reach:
        return "cycle"
    e = Edge(new_id("e"), src, sport, dst, dport)
    wf.edges.append(e)
    return e


def delete(project, wf, node_ids, edge_ids):
    for nid in node_ids:
        wf.remove_node(nid)
    wf.edges = [e for e in wf.edges if e.id not in set(edge_ids)]


def copy_nodes(project, wf, node_ids) -> str:
    ids = set(node_ids)
    nodes = [wf.nodes[i].to_dict() for i in node_ids if i in wf.nodes]
    edges = [e.to_dict() for e in wf.edges if e.src in ids and e.dst in ids]
    mods = {}
    for n in nodes:
        if n["kind"] == "process":
            m = project.modules.get(n["props"].get("module"))
            if m:
                mods[m.id] = m.to_dict()
    return json.dumps({"weft_clipboard": 1, "nodes": nodes, "edges": edges, "modules": list(mods.values())})


def paste_nodes(project, wf, data: str, x=None, y=None, offset=40.0):
    from .model import ProcessDef
    try:
        d = json.loads(data)
    except ValueError:
        return []
    if not isinstance(d, dict) or not d.get("weft_clipboard"):
        return []
    mod_map = {}
    for md in d.get("modules", []):
        m = ProcessDef.from_dict(md)
        if m.id in project.modules:
            mod_map[m.id] = m.id
        else:
            existing = project.module_by_name(m.name)
            if existing:
                mod_map[m.id] = existing.id
            else:
                project.modules[m.id] = m
                mod_map[m.id] = m.id
    nodes = [Node.from_dict(n) for n in d.get("nodes", [])]
    if not nodes:
        return []
    minx = min(n.x for n in nodes)
    miny = min(n.y for n in nodes)
    dx = (x - minx) if x is not None else offset
    dy = (y - miny) if y is not None else offset
    idmap = {}
    for n in nodes:
        taken = used_names(project, wf)
        new = Node(id=new_id("n"), kind=n.kind, x=n.x + dx, y=n.y + dy, props=copy.deepcopy(n.props))
        p = new.props
        if n.kind == "process":
            p["module"] = mod_map.get(p.get("module"), p.get("module"))
        for k in ("var", "alias"):
            if p.get(k):
                p[k] = unique(p[k], taken)
        if n.kind in ("source", "take") and p.get("name"):
            p["name"] = unique(p["name"], taken)
        if n.kind in ("emit", "publish") and p.get("name"):
            p["name"] = unique(p["name"], {x.props.get("name") for x in wf.nodes_of(n.kind)})
        if n.kind == "code":
            p["outputs"] = [unique(o, taken) for o in p.get("outputs", [])]
        if n.kind == "subworkflow" and p.get("workflow") not in project.workflows:
            continue
        wf.nodes[new.id] = new
        idmap[n.id] = new.id
    for ed in d.get("edges", []):
        e = Edge.from_dict(ed)
        if e.src in idmap and e.dst in idmap:
            wf.edges.append(Edge(new_id("e"), idmap[e.src], e.src_port, idmap[e.dst], e.dst_port))
    return list(idmap.values())


def extract_subworkflow(project, wf, node_ids, name):
    """Move the selected nodes into a new subworkflow and replace them with a call."""
    sel = {i for i in node_ids if i in wf.nodes and wf.nodes[i].kind not in ("take", "emit", "publish")}
    if not sel:
        return None
    name = sanitize_ident(name, upper=True)
    sub = WorkflowDef(id=new_id("w"), name=name, description=f"Extracted from {wf.name}")
    project.workflows[sub.id] = sub
    xs = [wf.nodes[i].x for i in sel]
    ys = [wf.nodes[i].y for i in sel]
    cx, cy = sum(xs) / len(xs), sum(ys) / len(ys)
    minx, miny = min(xs), min(ys)
    for i in sel:
        n = wf.nodes.pop(i)
        n.x -= minx - 300
        n.y -= miny
        sub.nodes[n.id] = n
    call = Node(id=new_id("n"), kind="subworkflow", x=cx, y=cy, props={"workflow": sub.id, "alias": name})
    wf.nodes[call.id] = call
    keep, takes, emits = [], {}, {}
    taken = used_names(project, sub)
    for e in wf.edges:
        sin, din = e.src in sel, e.dst in sel
        if sin and din:
            sub.edges.append(e)
        elif not sin and din:
            key = (e.src, e.src_port)
            if key not in takes:
                src_node = wf.nodes.get(e.src)
                base = (src_node.props.get("name") or src_node.props.get("var") or e.src_port) if src_node else "in"
                if src_node and src_node.kind in ("process", "subworkflow"):
                    base = f"ch_{e.src_port}"
                tname = unique(sanitize_ident(base), taken)
                taken.add(tname)
                t = Node(id=new_id("n"), kind="take", x=0, y=len(takes) * 120.0,
                         props={"name": tname, "index": len(takes), "shape": "any"})
                sub.nodes[t.id] = t
                takes[key] = t
                keep.append(Edge(new_id("e"), e.src, e.src_port, call.id, tname))
            sub.edges.append(Edge(new_id("e"), takes[key].id, "out", e.dst, e.dst_port))
        elif sin and not din:
            key = (e.src, e.src_port)
            if key not in emits:
                ename = unique(sanitize_ident(e.src_port), {x.props.get("name") for x in emits.values()})
                maxx = max(n.x for n in sub.nodes.values())
                em = Node(id=new_id("n"), kind="emit", x=maxx + 320, y=len(emits) * 120.0,
                          props={"name": ename, "index": len(emits)})
                sub.nodes[em.id] = em
                emits[key] = em
                sub.edges.append(Edge(new_id("e"), e.src, e.src_port, em.id, "in"))
            keep.append(Edge(new_id("e"), call.id, emits[key].props["name"], e.dst, e.dst_port))
        else:
            keep.append(e)
    wf.edges = keep
    return sub


def new_subworkflow(project, name="NEW_SUBWORKFLOW"):
    taken = {w.name for w in project.workflows.values()} | {m.name for m in project.modules.values()}
    name = unique(sanitize_ident(name, upper=True), taken)
    sub = WorkflowDef(id=new_id("w"), name=name, description="")
    t = Node(id=new_id("n"), kind="take", x=0, y=0, props={"name": "ch_input", "index": 0, "shape": "any",
                                                          "comment": ""})
    e = Node(id=new_id("n"), kind="emit", x=600, y=0, props={"name": "out", "index": 0})
    sub.nodes[t.id] = t
    sub.nodes[e.id] = e
    sub.edges.append(Edge(new_id("e"), t.id, "out", e.id, "in"))
    project.workflows[sub.id] = sub
    return sub


def prune_stale_edges(project, wf):
    """Remove edges whose ports no longer exist (after editing declarations)."""
    keep = []
    for e in wf.edges:
        s, d = wf.nodes.get(e.src), wf.nodes.get(e.dst)
        if not s or not d:
            continue
        if e.src_port in {p.key for p in output_ports(project, wf, s)} and \
                e.dst_port in {p.key for p in input_ports(project, wf, d)}:
            keep.append(e)
    removed = len(wf.edges) - len(keep)
    wf.edges = keep
    return removed


def rename_io(project, wf_id, node_id, new):
    """Rename a take/emit/publish node and keep the wires on every call of its workflow attached."""
    wf = project.workflows.get(wf_id)
    n = wf.nodes.get(node_id) if wf else None
    if not n:
        return
    old = n.props.get("name", "")
    n.props["name"] = new
    if n.kind not in ("take", "emit") or not old or old == new:
        return
    for other in project.workflows.values():
        for call in other.nodes.values():
            if call.kind != "subworkflow" or call.props.get("workflow") != wf_id:
                continue
            for e in other.edges:
                if n.kind == "take" and e.dst == call.id and e.dst_port == old:
                    e.dst_port = new
                elif n.kind == "emit" and e.src == call.id and e.src_port == old:
                    e.src_port = new
            d = call.props.get("defaults")
            if n.kind == "take" and isinstance(d, dict) and old in d:
                d[new] = d.pop(old)
