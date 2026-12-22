"""Best-effort import of an existing Nextflow pipeline into a Weft project.

Processes are imported exactly. Workflow bodies are converted statement by
statement: channel factories, process/subworkflow calls and operator chains
become nodes; anything else becomes a Groovy code node, so nothing is lost.
"""
from __future__ import annotations

import json
import os
import re

from .canvas import auto_layout
from .model import Edge, Node, Param, Project, WorkflowDef, new_id, sanitize_ident
from .nfparse import (decl_input_names, decl_output_names, find_blocks, load_nfcore_module, parse_includes,
                      parse_processes, parse_workflow_body, split_statements, split_top, unquote)
from .graph import FACTORIES


def _resolve(base_dir, inc_path):
    p = os.path.normpath(os.path.join(base_dir, inc_path))
    for cand in (p, p + ".nf", os.path.join(p, "main.nf")):
        if os.path.isfile(cand):
            return cand
    return None


class PipelineImporter:
    def __init__(self, main_path: str):
        self.main_path = os.path.abspath(main_path)
        self.root = os.path.dirname(self.main_path)
        self.project = Project.new(os.path.basename(self.root) or "imported")
        self.project.entry_wf.nodes.clear()
        self.warnings = []
        self.file_cache = {}
        self.callables = {}  # file path -> {name: ('process', module_id) | ('workflow', wf_id)}
        self.pending_wfs = []
        self._output_paths = {}

    def read(self, path):
        if path not in self.file_cache:
            with open(path, encoding="utf-8") as fh:
                self.file_cache[path] = fh.read()
        return self.file_cache[path]

    # ------------------------------------------------------------------
    def run(self) -> Project:
        text = self.read(self.main_path)
        self._load_file(self.main_path)
        entry_body = None
        for name, body, _s, _e in find_blocks(text, "workflow"):
            if not name:
                entry_body = body
        for name, body, _s, _e in find_blocks(text, "output"):
            for m in re.finditer(r"(?m)^\s*(\w+)\s*\{\s*\n?\s*path\s+(['\"])(.*?)\2", body):
                self._output_paths[m.group(1)] = m.group(3)
        scope = self._scope_for(self.main_path)
        if entry_body is not None:
            pw = parse_workflow_body("main", entry_body)
            self._convert(self.project.entry_wf, pw, scope)
        else:
            named = self.callables.get(self.main_path, {})
            if named:
                self.warnings.append("main.nf has no entry workflow; only named workflows were imported")
        # subworkflows referenced anywhere
        while self.pending_wfs:
            wf, pw, sc = self.pending_wfs.pop(0)
            self._convert(wf, pw, sc)
        self._load_params()
        for wf in self.project.workflows.values():
            pos = auto_layout(self.project, wf)
            for nid, (x, y) in pos.items():
                wf.nodes[nid].x, wf.nodes[nid].y = x, y
        if any("ch_versions" in (n.props.get("body") or "") for w in self.project.workflows.values()
               for n in w.nodes.values()):
            self.project.config["collect_versions"] = False
        # bin/ scripts
        bindir = os.path.join(self.root, "bin")
        if os.path.isdir(bindir):
            for fn in sorted(os.listdir(bindir)):
                full = os.path.join(bindir, fn)
                try:
                    if os.path.isfile(full) and os.path.getsize(full) < 1_000_000:
                        with open(full, encoding="utf-8") as fh:
                            self.project.extra_files[f"bin/{fn}"] = fh.read()
                except (OSError, UnicodeDecodeError):
                    self.warnings.append(f"Skipped binary file bin/{fn}")
        return self.project

    def _load_file(self, path, depth=0):
        """Load processes/workflows declared in (and included by) a file."""
        if path in self.callables or depth > 12:
            return
        self.callables[path] = {}
        text = self.read(path)
        rel = os.path.relpath(path, self.root)
        m = re.match(r"^modules/nf-core/(.+)/main\.nf$", rel.replace(os.sep, "/"))
        if m:
            mod = load_nfcore_module(self.root, m.group(1))
            procs = [mod] if mod else []
        else:
            procs = parse_processes(text)
            for p in procs:
                p.category = "Imported"
        for proc in procs:
            mod = self.project.add_module(proc)
            self.callables[path][proc.name] = ("process", mod.id)
        for name, body, _s, _e in find_blocks(text, "workflow"):
            if not name:
                continue
            wf = self.project.workflow_by_name(name)
            if wf is None:
                wf = WorkflowDef(id=new_id("w"), name=name)
                self.project.workflows[wf.id] = wf
                self.pending_wfs.append((wf, parse_workflow_body(name, body), None if False else path))
            self.callables[path][name] = ("workflow", wf.id)
        for _n, _a, inc in parse_includes(text):
            if inc.startswith("plugin/"):
                continue
            target = _resolve(os.path.dirname(path), inc)
            if target:
                self._load_file(target, depth + 1)
            else:
                self.warnings.append(f"Include not found: {inc} (from {rel})")

    def _scope_for(self, path):
        """name/alias -> ('process'|'workflow', id) visible in a file."""
        scope = dict(self.callables.get(path, {}))
        text = self.read(path)
        for name, alias, inc in parse_includes(text):
            if inc.startswith("plugin/"):
                continue
            target = _resolve(os.path.dirname(path), inc)
            if target and name in self.callables.get(target, {}):
                scope[alias] = (self.callables[target][name], name)
        # normalise to (kind, id, original_name)
        out = {}
        for k, v in scope.items():
            if isinstance(v, tuple) and len(v) == 2 and isinstance(v[0], tuple):
                (kind, oid), orig = v
                out[k] = (kind, oid, orig)
            else:
                kind, oid = v
                out[k] = (kind, oid, k)
        return out

    # ------------------------------------------------------------------
    def _convert(self, wf: WorkflowDef, pw, scope_or_path):
        scope = scope_or_path if isinstance(scope_or_path, dict) else self._scope_for(scope_or_path)
        known = {}  # expression text -> (node_id, port)
        p = self.project

        def add(kind, **props):
            n = Node(id=new_id("n"), kind=kind, props=props)
            wf.nodes[n.id] = n
            return n

        def link(src, dst_node, dst_port):
            wf.edges.append(Edge(new_id("e"), src[0], src[1], dst_node.id, dst_port))

        def refs_in(expr):
            found = []
            for key in sorted(known, key=len, reverse=True):
                if re.search(r"(?<![\w.$])" + re.escape(key) + r"(?![\w])", expr):
                    if not any(key in f and key != f for f in found):
                        found.append(key)
            return found

        def code_node(stmt, outputs, title="code"):
            refs = refs_in(stmt)
            inputs = []
            body = stmt
            for r in refs:
                nm = sanitize_ident(r.replace(".out.", "_").replace(".", "_"))
                if nm != r:
                    body = re.sub(r"(?<![\w.$])" + re.escape(r) + r"(?![\w])", nm, body)
                inputs.append(nm)
            n = add("code", title=title, inputs=inputs, outputs=outputs, body=body)
            for r, nm in zip(refs, inputs):
                link(known[r], n, nm)
            for o in outputs:
                known[o] = (n.id, o)
            return n

        for i, t in enumerate(pw.takes):
            n = add("take", name=t, index=i)
            known[t] = (n.id, "out")

        def wire_args(node, ports, args, alias):
            for k, (port, arg) in enumerate(zip(ports, args)):
                arg = arg.strip()
                if arg in known:
                    link(known[arg], node, port)
                elif refs_in(arg):
                    var = sanitize_ident(f"ch_{alias.lower()}_{port}")
                    code_node(f"{var} = {arg}", [var], f"{alias} {port}")
                    link(known[var], node, port)
                else:
                    node.props.setdefault("defaults", {})[port] = arg

        def register_outputs(alias, node, out_names):
            for i, nm in enumerate(out_names):
                known[f"{alias}.out.{nm}"] = (node.id, nm)
                known[f"{alias}.out[{i}]"] = (node.id, nm)
            if out_names:
                known[f"{alias}.out"] = (node.id, out_names[0])

        uses_versions_idiom = False
        for stmt in pw.main:
            s = stmt.strip()
            # nf-core software-versions idiom: regenerated automatically by Weft
            if re.match(r"^ch_versions\s*=\s*[Cc]hannel\s*\.\s*empty\s*\(\s*\)$", s) or \
                    re.match(r"^ch_versions\s*=\s*ch_versions\s*\.\s*mix\s*\(\s*[\w.]+\.out\.versions"
                             r"(\s*\.\s*first\s*\(\s*\))?\s*\)$", s) or \
                    (s.startswith("ch_versions") and "collectFile" in s and "=" not in s.split("\n")[0]):
                uses_versions_idiom = True
                continue
            m_call = re.match(r"^([A-Z_][A-Z0-9_]*)\s*\((.*)\)\s*$", s, re.S)
            if m_call and m_call.group(1) in scope:
                alias = m_call.group(1)
                kind, oid, orig = scope[alias]
                args = split_top(m_call.group(2)) if m_call.group(2).strip() else []
                if kind == "process":
                    mod = p.modules[oid]
                    node = add("process", module=oid, alias=alias, publish={"enabled": True})
                    wire_args(node, decl_input_names(mod.inputs), args, alias)
                    register_outputs(alias, node, decl_output_names(mod.outputs))
                else:
                    sub = p.workflows[oid]
                    node = add("subworkflow", workflow=oid, alias=alias)
                    sub_pw = next((x for (w, x, _sc) in self.pending_wfs if w.id == oid), None)
                    takes = sub_pw.takes if sub_pw else [t.props.get("name") for t in sub.nodes_of("take")]
                    emits = [e[0] for e in sub_pw.emits] if sub_pw else [e.props.get("name") for e in
                                                                          sub.nodes_of("emit")]
                    wire_args(node, takes, args, alias)
                    register_outputs(alias, node, emits)
                continue
            src = self._parse_source(s)
            if src and not refs_in(src["arg"] + src["options"] + src["chain"]):
                n = add("source", **src)
                known[src["name"]] = (n.id, "out")
                continue
            m_op = re.match(r"^([A-Za-z_]\w*)\s*=\s*([A-Za-z_][\w.]*?)\s*(\.\s*\w+.*)$", s, re.S)
            if m_op and m_op.group(2) in known and not refs_in(m_op.group(3)):
                var, base, chain = m_op.groups()
                n = add("operator", op="custom", var=var, chain=chain.strip())
                link(known[base], n, "in")
                known[var] = (n.id, "out")
                continue
            m_asg = re.match(r"^([A-Za-z_]\w*)\s*=", s)
            outputs = [m_asg.group(1)] if m_asg and not s.startswith(("def ",)) else []
            code_node(s, outputs, outputs[0] if outputs else "statement")
        if uses_versions_idiom:
            self.project.config["collect_versions"] = True
            self._versions_idiom = True
        for kind, pairs in (("emit", pw.emits), ("publish", pw.publish)):
            for i, (name, expr) in enumerate(pairs):
                if kind == "emit" and name == "versions" and expr.strip() == "ch_versions":
                    continue
                if kind == "publish":
                    n = add(kind, name=name, path=self._output_paths.get(name, name))
                else:
                    n = add(kind, name=name, index=i)
                if expr in known:
                    link(known[expr], n, "in")
                elif refs_in(expr):
                    var = sanitize_ident(f"ch_{kind}_{name}")
                    code_node(f"{var} = {expr}", [var], f"{kind} {name}")
                    link(known[var], n, "in")
                else:
                    var = sanitize_ident(f"ch_{kind}_{name}")
                    code_node(f"{var} = {expr}", [var], f"{kind} {name}")
                    link(known[var], n, "in")
        if pw.publish:
            self.project.config["publishing"] = "outputs"

    @staticmethod
    def _parse_source(s):
        """Recognise `var = channel.factory(args)<chain>`, including the value(file(...)) idiom
        and the samplesheet splitCsv/map idiom (kept as chain)."""
        from .nfparse import code_mask, match_brace
        m = re.match(r"^([A-Za-z_]\w*)\s*=\s*[Cc]hannel\s*\.\s*(\w+)\s*\(", s)
        if not m:
            return None
        var, fac = m.group(1), m.group(2)
        ob = m.end() - 1
        cb = match_brace(s, ob, code_mask(s))
        if cb < 0:
            return None
        args = s[ob + 1:cb]
        rest = s[cb + 1:].strip()
        parts = split_top(args)
        pos = [a for a in parts if not re.match(r"^\w+\s*:", a)]
        opts = [a for a in parts if re.match(r"^\w+\s*:", a)]
        meta = False
        if fac == "value" and len(pos) == 1 and re.match(r"^file\s*\(.*\)$", pos[0], re.S):
            inner = pos[0][pos[0].index("(") + 1:pos[0].rindex(")")]
            ip = split_top(inner)
            return {"name": var, "factory": "file", "arg": ", ".join(a for a in ip if not re.match(r"^\w+\s*:", a)),
                    "options": ", ".join(a for a in ip if re.match(r"^\w+\s*:", a)), "chain": rest, "meta": False}
        mm = re.match(r"^\.map\s*\{\s*id\s*,\s*reads\s*->\s*\[\s*\[\s*id\s*:\s*id\s*,\s*single_end\s*:\s*reads"
                      r"\.size\(\)\s*==\s*1\s*\]\s*,\s*reads\s*\]\s*\}", rest)
        if fac in ("fromFilePairs", "fromSRA"):
            if mm:
                meta, rest = True, rest[mm.end():].strip()
        if fac == "fromPath" and re.match(r"^\.splitCsv\s*\(", rest):
            ss = PipelineImporter._parse_samplesheet(rest)
            if ss:
                return {"name": var, "factory": "samplesheet", "arg": pos[0] if pos else "params.input",
                        "options": "", "chain": "", "meta": False, **ss}
        mp = re.match(r"^\.map\s*\{\s*f\s*->\s*\[\s*\[\s*id\s*:\s*f\.simpleName\s*,\s*single_end\s*:\s*true\s*\]"
                      r"\s*,\s*f\s*\]\s*\}", rest)
        if fac in ("fromPath", "watchPath") and mp:
            meta, rest = True, rest[mp.end():].strip()
        if fac not in FACTORIES or fac in ("file", "samplesheet", "custom"):
            return {"name": var, "factory": "custom", "arg": s.split("=", 1)[1].strip(), "options": "", "chain": "",
                    "meta": False}
        return {"name": var, "factory": fac, "arg": ", ".join(pos), "options": ", ".join(opts), "chain": rest,
                "meta": meta}

    @staticmethod
    def _parse_samplesheet(rest):
        """Recover samplesheet columns from the `.splitCsv(header: true).map { row -> ... }` idiom
        (Weft's own output and the common nf-core hand-written form). Returns None if not that idiom."""
        from .nfparse import code_mask, match_brace
        m = re.match(r"^\.splitCsv\s*\(([^)]*)\)\s*\.map\s*\{\s*(\w+)\s*->", rest)
        if not m or "header" not in m.group(1):
            return None
        row = m.group(2)
        ob = rest.index("{", m.start())
        cb = match_brace(rest, ob, code_mask(rest))
        if cb < 0 or rest[cb + 1:].strip():
            return None
        body = rest[m.end():cb]
        sep = re.search(r"sep\s*:\s*['\"](.+?)['\"]", m.group(1))
        mid = re.search(r"\[\s*id\s*:\s*" + row + r"\.(\w+)", body)
        if not mid:
            return None
        id_col = mid.group(1)
        cols = [{"name": id_col, "type": "string", "required": True, "meta": True, "pattern": "^\\S+$"}]
        for mm in re.finditer(r"meta\.(\w+)\s*=\s*" + row + r"\.(\w+)\s*(as\s+Integer|as\s+Double|==\s*'true')?", body):
            t = {"as Integer": "integer", "as Double": "number"}.get(re.sub(r"\s+", " ", mm.group(3) or ""), "")
            if (mm.group(3) or "").startswith("=="):
                t = "boolean"
            cols.append({"name": mm.group(2), "type": t or "string", "required": False, "meta": True})
        mf = re.search(r"\[\s*((?:" + row + r"\.\w+\s*,?\s*)+)\]", body)
        files = re.findall(row + r"\.(\w+)", mf.group(1)) if mf else []
        for i, f in enumerate(files):
            pat = "^\\S+\\.f(ast)?q\\.gz$" if re.search(r"f(ast)?q", f) else ""
            cols.append({"name": f, "type": "file", "required": i == 0, "meta": False, "pattern": pat})
        known = {c["name"] for c in cols}
        for extra in re.findall(row + r"\.(\w+)", body):
            if extra not in known:
                return None  # uses columns in ways we cannot represent: keep as raw chain
        out = {"columns": cols, "id_column": id_col}
        if sep and sep.group(1) != ",":
            out["sep"] = sep.group(1)
        if len(files) == 1 and re.search(r"\[\s*meta\s*,\s*files\s*\]", body):
            out["files_as_list"] = True
        return out

    # ------------------------------------------------------------------
    def _load_params(self):
        cfg = os.path.join(self.root, "nextflow.config")
        params = {}
        if os.path.isfile(cfg):
            text = self.read(cfg)
            for _n, body, _s, _e in find_blocks(text, "params"):
                for st in split_statements(body):
                    m = re.match(r"^(\w+)\s*=\s*(.+)$", st, re.S)
                    if m:
                        params[m.group(1)] = m.group(2).strip()
            for m in re.finditer(r"(?m)^\s*params\.(\w+)\s*=\s*(.+)$", text):
                params.setdefault(m.group(1), m.group(2).strip())
            mm = re.search(r"manifest\s*\{(.*?)\n\}", text, re.S)
            if mm:
                for key, attr in (("name", "name"), ("description", "description"), ("version", "version"),
                                  ("homePage", "homepage"), ("nextflowVersion", "nextflow_version")):
                    m2 = re.search(r"\b" + key + r"\s*=\s*(['\"])(.*?)\1", mm.group(1))
                    if m2:
                        setattr(self.project, attr, m2.group(2))
        schema = {}
        sp = os.path.join(self.root, "nextflow_schema.json")
        if os.path.isfile(sp):
            try:
                with open(sp) as fh:
                    sj = json.load(fh)
                for gid, g in (sj.get("$defs") or sj.get("definitions") or {}).items():
                    for name, prop in (g.get("properties") or {}).items():
                        schema[name] = (g.get("title", gid), prop, name in (g.get("required") or []))
            except (OSError, ValueError):
                pass
        existing = {x.name for x in self.project.params}
        for name, raw in params.items():
            val = unquote(raw) if raw not in ("null", "true", "false") else ("" if raw == "null" else raw)
            typ = "boolean" if raw in ("true", "false") else ("integer" if re.match(r"^-?\d+$", raw) else
                                                             ("number" if re.match(r"^-?\d+\.\d+$", raw) else "string"))
            group, prop, req = schema.get(name, ("Pipeline options", {}, False))
            fmt = prop.get("format", "")
            if fmt in ("file-path", "directory-path", "file-path-pattern"):
                typ = fmt
            elif prop.get("type") in ("integer", "number", "boolean"):
                typ = prop["type"]
            if name in existing:
                prm = self.project.param(name)
                prm.default = val
                continue
            self.project.params.append(Param(name, typ, val, prop.get("description", ""), group=group, required=req,
                                             enum=",".join(str(x) for x in prop.get("enum", [])),
                                             pattern=prop.get("pattern", ""), hidden=bool(prop.get("hidden"))))


def import_pipeline(main_path: str):
    imp = PipelineImporter(main_path)
    proj = imp.run()
    return proj, imp.warnings
