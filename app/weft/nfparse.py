"""Parsing of Nextflow source: declarations, processes, includes and workflows.

This is a pragmatic Groovy-aware scanner, not a full parser. It understands
strings (including GString interpolation), comments and bracket nesting, which
is enough to split Nextflow scripts into blocks and statements reliably.
"""
from __future__ import annotations

import os
import re
import textwrap
from dataclasses import dataclass, field

from .model import ProcessDef, new_id

# ----------------------------------------------------------------------------
# lexical helpers


def code_mask(text: str, comments: list | None = None) -> list:
    """Return a list of bools: True where the character is plain code (not in a
    string or comment). Code inside ${...} interpolation is treated as string.
    If a list is passed as `comments`, (start, end) spans of comments are appended."""
    n = len(text)
    mask = [False] * n
    stack = ["code"]
    interp_depth = []
    i = 0
    while i < n:
        top = stack[-1]
        c = text[i]
        if top in ("code", "interp"):
            if text.startswith("//", i):
                j = text.find("\n", i)
                j = n if j < 0 else j
                if comments is not None and top == "code":
                    comments.append((i, j))
                i = j
                continue
            if text.startswith("/*", i):
                j = text.find("*/", i + 2)
                j = n if j < 0 else j + 2
                if comments is not None and top == "code":
                    comments.append((i, j))
                i = j
                continue
            if text.startswith('"""', i):
                stack.append("tdq"); i += 3; continue
            if text.startswith("'''", i):
                stack.append("tsq"); i += 3; continue
            if c == '"':
                stack.append("dq"); i += 1; continue
            if c == "'":
                stack.append("sq"); i += 1; continue
            if top == "interp":
                if c == "{":
                    interp_depth[-1] += 1
                elif c == "}":
                    if interp_depth[-1] == 0:
                        stack.pop(); interp_depth.pop(); i += 1; continue
                    interp_depth[-1] -= 1
            else:
                mask[i] = True
            i += 1
            continue
        # inside strings
        if c == "\\":
            i += 2
            continue
        if top in ("dq", "tdq") and text.startswith("${", i):
            stack.append("interp"); interp_depth.append(0); i += 2; continue
        if top == "dq" and c == '"':
            stack.pop(); i += 1; continue
        if top == "sq" and c == "'":
            stack.pop(); i += 1; continue
        if top == "tdq" and text.startswith('"""', i):
            stack.pop(); i += 3; continue
        if top == "tsq" and text.startswith("'''", i):
            stack.pop(); i += 3; continue
        if c == "\n" and top in ("dq", "sq"):
            stack.pop()  # unterminated single-line string: recover
        i += 1
    return mask


OPEN = {"(": ")", "[": "]", "{": "}"}
CLOSE = {")", "]", "}"}


def match_brace(text: str, open_idx: int, mask=None) -> int:
    """Index of the bracket closing the one at open_idx, or -1."""
    mask = mask or code_mask(text)
    depth = 0
    for i in range(open_idx, len(text)):
        if not mask[i]:
            continue
        ch = text[i]
        if ch in OPEN:
            depth += 1
        elif ch in CLOSE:
            depth -= 1
            if depth == 0:
                return i
    return -1


CONT_END = (".", ",", "?", ":", "=", "+", "-", "*", "&&", "||", "->", "(", "[", "{", "|", "&")
CONT_START = (".", "?", ":", "&&", "||", "|", "+")


def split_statements(text: str) -> list:
    """Split a block body into top-level statements (strings preserved)."""
    mask = code_mask(text)
    parts = []
    depth = 0
    start = 0
    for i, ch in enumerate(text):
        if not mask[i]:
            continue
        if ch in OPEN:
            depth += 1
        elif ch in CLOSE:
            depth = max(0, depth - 1)
        elif (ch == "\n" or ch == ";") and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    # strip comments from the ends and merge continuation lines
    out = []
    for raw in parts:
        s = _strip_comments(raw).strip()
        if not s:
            continue
        if out and (out[-1].rstrip().endswith(CONT_END) or s.startswith(CONT_START)) \
                and not re.match(r"^\w+:\s*$", s) and not re.match(r"^\w+:\s*$", out[-1]):
            out[-1] = out[-1].rstrip() + "\n" + s
        else:
            out.append(s)
    return out


def _strip_comments(s: str) -> str:
    spans = []
    code_mask(s, spans)
    if not spans:
        return s
    out, last = [], 0
    for a, b in spans:
        out.append(s[last:a])
        last = b
    out.append(s[last:])
    return "".join(out)


def split_top(text: str, sep: str = ",") -> list:
    """Split on a separator at bracket depth 0, outside strings."""
    mask = code_mask(text)
    parts, depth, start = [], 0, 0
    for i, ch in enumerate(text):
        if not mask[i]:
            continue
        if ch in OPEN:
            depth += 1
        elif ch in CLOSE:
            depth -= 1
        elif ch == sep and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    return [p.strip() for p in parts if p.strip()]


def unquote(s: str) -> str:
    s = s.strip()
    for q in ('"""', "'''", '"', "'"):
        if len(s) >= 2 * len(q) and s.startswith(q) and s.endswith(q):
            return s[len(q):-len(q)]
    return s


# ----------------------------------------------------------------------------
# declarations

OPTION_KEYS = {"emit", "optional", "topic", "arity", "stageAs", "includeInputs", "hidden", "followLinks",
               "maxDepth", "type", "glob"}
ELEMENT_QUALS = {"val", "path", "file", "env", "stdin", "stdout", "eval", "each", "tuple"}


@dataclass
class DeclPart:
    qual: str
    arg: str  # inner argument text (unparsed)

    @property
    def name(self) -> str:
        a = self.arg.strip()
        if self.qual == "stdout":
            return "stdout"
        if self.qual == "eval":
            return "eval"
        first = split_top(a)[0] if a else ""
        if re.match(r"^[A-Za-z_]\w*$", first):
            return first
        u = unquote(first)
        if self.qual == "env":
            return re.sub(r"\W", "", u).lower() or "env"
        u = re.sub(r"\$\{[^}]*\}|\$\w+|[*?{}\[\]]", "", u)
        base = os.path.basename(u.rstrip("/"))
        if "." in base:
            stem, ext = base.rsplit(".", 1)
            if ext in ("gz", "bz2", "zst", "xz") and "." in stem:
                ext = stem.rsplit(".", 1)[1]
            if stem in ("versions",):
                return "versions"
            cand = ext
        else:
            cand = base
        cand = re.sub(r"\W", "_", cand).strip("_")
        return cand.lower() or "file"

    @property
    def kind(self):
        return "path" if self.qual == "file" else self.qual


@dataclass
class Decl:
    text: str
    qual: str
    parts: list = field(default_factory=list)
    options: dict = field(default_factory=dict)

    @property
    def is_tuple(self):
        return self.qual == "tuple"

    @property
    def emit(self):
        return self.options.get("emit", "")

    @property
    def optional(self):
        return self.options.get("optional", "").strip() == "true"

    @property
    def shape(self) -> str:
        if self.is_tuple:
            return "tuple(" + ",".join(p.kind for p in self.parts) + ")"
        return self.parts[0].kind if self.parts else self.qual

    def input_name(self) -> str:
        if self.is_tuple:
            names = [p.name for p in self.parts]
            non_meta = [n for n in names if n not in ("meta", "meta2", "meta3")]
            return ("_".join(non_meta) if non_meta else names[-1]) if names else "input"
        return self.parts[0].name if self.parts else self.qual

    def output_name(self) -> str:
        if self.emit:
            return self.emit
        if self.is_tuple:
            names = [p.name for p in self.parts if p.kind != "val"] or [p.name for p in self.parts]
            return names[-1] if names else "out"
        return self.parts[0].name if self.parts else self.qual


def _parse_element(tok: str):
    tok = tok.strip()
    m = re.match(r"^(\w+)\s*\((.*)\)\s*$", tok, re.S)
    if m and m.group(1) in ELEMENT_QUALS:
        return DeclPart(m.group(1), m.group(2).strip())
    m = re.match(r"^(\w+)\s+(.+)$", tok, re.S)
    if m and m.group(1) in ELEMENT_QUALS:
        return DeclPart(m.group(1), m.group(2).strip())
    if tok in ("stdout", "stdin"):
        return DeclPart(tok, "")
    return None


def parse_decl(text: str) -> Decl | None:
    text = " ".join(text.strip().split())
    if not text:
        return None
    toks = split_top(text)
    if not toks:
        return None
    first = toks[0]
    qual = None
    parts = []
    options = {}
    m = re.match(r"^tuple\s+(.+)$", first, re.S)
    if m:
        qual = "tuple"
        toks = [m.group(1)] + toks[1:]
    for t in toks:
        om = re.match(r"^(\w+)\s*:\s*(.+)$", t, re.S)
        if om and om.group(1) in OPTION_KEYS and not _parse_element(t):
            options[om.group(1)] = om.group(2).strip()
            continue
        el = _parse_element(t)
        if el is None:
            # unknown token: keep as raw val
            el = DeclPart("val", t)
        if el.qual == "tuple":
            continue
        parts.append(el)
    if qual is None:
        qual = parts[0].qual if parts else "val"
        if len(parts) > 1:
            qual = "tuple"
    return Decl(text=text, qual=qual, parts=parts, options=options)


def decl_input_names(lines) -> list:
    """Unique port names for input declarations, in order."""
    names = []
    for ln in lines:
        d = parse_decl(ln)
        base = d.input_name() if d else "input"
        nm = base
        k = 2
        while nm in names:
            nm = f"{base}{k}"
            k += 1
        names.append(nm)
    return names


def decl_output_names(lines) -> list:
    names = []
    for ln in lines:
        d = parse_decl(ln)
        base = d.output_name() if d else "out"
        nm = base
        k = 2
        while nm in names:
            nm = f"{base}{k}"
            k += 1
        names.append(nm)
    return names


def with_emit(line: str, emit: str) -> str:
    d = parse_decl(line)
    if d is None or d.emit:
        return line
    return f"{line.rstrip()}, emit: {emit}"


# ----------------------------------------------------------------------------
# processes

SECTION_RE = re.compile(r"^\s*(input|output|when|script|shell|exec|stub|topic)\s*:\s*(.*)$")
DIRECTIVES = {"tag": "tag", "label": "label", "cpus": "cpus", "memory": "memory", "time": "time",
              "errorStrategy": "error_strategy", "maxRetries": "max_retries", "cache": "cache"}


def _sections(body: str) -> dict:
    """Split a process body into its labelled sections (preserving text)."""
    mask = code_mask(body)
    lines = body.split("\n")
    secs = {"directives": []}
    cur = "directives"
    pos = 0
    depth = 0
    for ln in lines:
        start = pos
        pos += len(ln) + 1
        line_is_code_start = start < len(mask) and (mask[start] or not ln.strip() or ln[:1].isspace())
        stripped = ln.strip()
        in_code = True
        # a section label must begin in code context at depth 0
        if stripped:
            first_idx = start + (len(ln) - len(ln.lstrip()))
            in_code = first_idx < len(mask) and mask[first_idx]
        m = SECTION_RE.match(ln)
        if m and in_code and depth == 0 and line_is_code_start:
            cur = m.group(1)
            secs.setdefault(cur, [])
            if m.group(2).strip():
                secs[cur].append(m.group(2))
        else:
            secs.setdefault(cur, []).append(ln)
        for i in range(start, min(pos - 1, len(body))):
            if mask[i]:
                if body[i] in OPEN:
                    depth += 1
                elif body[i] in CLOSE:
                    depth = max(0, depth - 1)
    return {k: "\n".join(v) for k, v in secs.items()}


def _parse_container(stmt: str):
    strs = re.findall(r"'([^']+)'|\"([^\"$]+)\"", stmt)
    vals = [a or b for a, b in strs]
    sing, dock = "", ""
    for v in vals:
        if v.startswith(("https://", "oras://", "docker://", "shub://", "library://")) and not sing:
            sing = v
        elif not dock and re.search(r"[/:]", v) and " " not in v and "singularity" != v:
            dock = v
    if not vals:
        dock = unquote(stmt)
    return dock, sing


def _triple_block(text: str):
    """Return (preamble, body, quote, after) for the first triple-quoted string."""
    mask = code_mask(text)
    for q in ('"""', "'''"):
        i = -1
        for k in range(len(text) - 2):
            if text.startswith(q, k) and mask[k] is False and (k == 0 or mask[k - 1] or text[k - 1] in " \t\n"):
                i = k
                break
        if i >= 0:
            j = text.find(q, i + 3)
            while j > 0 and text[j - 1] == "\\":
                j = text.find(q, j + 1)
            if j > 0:
                return text[:i], text[i + 3:j], q, text[j + 3:]
    return text, None, None, ""


def _dedent(s: str) -> str:
    s = textwrap.dedent(s.strip("\n"))
    return s.rstrip() + ("\n" if s.strip() else "")


def find_blocks(text: str, keyword: str):
    """Yield (name, body, start, end) for `keyword NAME {` blocks at top level."""
    mask = code_mask(text)
    pat = re.compile(r"(?m)^[ \t]*" + keyword + r"\b\s*([A-Za-z_]\w*)?\s*\{")
    for m in pat.finditer(text):
        if not mask[m.start(0) + len(m.group(0)) - len(m.group(0).lstrip())]:
            continue
        ob = m.end() - 1
        cb = match_brace(text, ob, mask)
        if cb < 0:
            continue
        yield (m.group(1) or ""), text[ob + 1:cb], m.start(), cb + 1


def parse_process(name: str, body: str) -> ProcessDef:
    secs = _sections(body)
    p = ProcessDef(id=new_id("m"), name=name, label="")
    extra = []
    for stmt in split_statements(secs.get("directives", "")):
        m = re.match(r"^(\w+)\s*(.*)$", stmt, re.S)
        if not m:
            extra.append(stmt)
            continue
        key, val = m.group(1), m.group(2).strip()
        if val.startswith("(") and val.endswith(")"):
            val = val[1:-1].strip()
        if key == "container":
            p.container, p.container_singularity = _parse_container(val)
        elif key == "conda":
            p.conda = unquote(val)
        elif key == "label":
            if not p.label:
                p.label = unquote(val)
            else:
                extra.append(stmt)
        elif key in DIRECTIVES:
            setattr(p, DIRECTIVES[key], val)
        else:
            extra.append(stmt)
    p.extra_directives = "\n".join(extra)
    p.inputs = [" ".join(s.split()) for s in split_statements(secs.get("input", ""))]
    p.outputs = [" ".join(s.split()) for s in split_statements(secs.get("output", ""))]
    p.when = " ".join(secs.get("when", "").split())
    for kind in ("script", "shell", "exec"):
        if kind in secs:
            raw = secs[kind]
            if kind == "exec":
                p.kind = "exec"
                p.script = _dedent(raw)
                break
            pre, bodytxt, q, _after = _triple_block(raw)
            if bodytxt is None:
                p.kind = "raw" if kind == "script" else "shell"
                p.preamble = _dedent(raw)
                p.script = ""
            else:
                p.kind = "shell" if kind == "shell" else "script"
                p.preamble = _dedent(pre)
                p.script = _dedent(bodytxt)
            break
    if "stub" in secs:
        pre, bodytxt, q, _after = _triple_block(secs["stub"])
        if bodytxt is not None:
            p.stub = _dedent(bodytxt)
            pre = _dedent(pre)
            # drop lines repeated from the script preamble (nf-core repeats args/prefix)
            known = {ln.strip() for ln in p.preamble.split("\n") if ln.strip()}
            p.stub_preamble = "\n".join(ln for ln in pre.split("\n") if ln.strip() and ln.strip() not in known)
        else:
            p.stub = _dedent(secs["stub"])
    return p


def parse_processes(text: str) -> list:
    return [parse_process(name, body) for name, body, _s, _e in find_blocks(text, "process") if name]


def parse_meta_yml(path: str, mod: ProcessDef):
    try:
        import yaml
    except ImportError:
        return
    try:
        with open(path, encoding="utf-8") as fh:
            meta = yaml.safe_load(fh) or {}
    except Exception:
        return
    mod.description = (meta.get("description") or mod.description or "").strip()
    mod.keywords = list(meta.get("keywords") or [])
    tools = []
    for t in meta.get("tools") or []:
        if isinstance(t, dict):
            for tname, info in t.items():
                info = info or {}
                tools.append({"name": tname, "description": str(info.get("description", "")).strip(),
                              "homepage": info.get("homepage", "") or "", "doi": info.get("doi", "") or "",
                              "licence": ", ".join(info.get("licence") or []) if isinstance(info.get("licence"), list)
                              else str(info.get("licence", "") or "")})
    mod.tools = tools


def load_nfcore_module(modules_root: str, rel: str) -> ProcessDef | None:
    """Load an nf-core module (rel like 'samtools/sort') from a modules repo clone."""
    d = os.path.join(modules_root, "modules", "nf-core", rel)
    main = os.path.join(d, "main.nf")
    if not os.path.isfile(main):
        return None
    with open(main, encoding="utf-8") as fh:
        text = fh.read()
    procs = parse_processes(text)
    if not procs:
        return None
    mod = procs[0]
    mod.source = "nf-core"
    mod.nfcore_path = rel
    mod.category = "nf-core"
    files = {}
    for root, _dirs, fnames in os.walk(d):
        for fn in fnames:
            full = os.path.join(root, fn)
            relp = os.path.relpath(full, d)
            if relp.split(os.sep)[0] == "tests" and not fn.endswith((".nf.test", ".config")):
                continue
            try:
                if os.path.getsize(full) > 512_000:
                    continue
                with open(full, encoding="utf-8") as fh:
                    files[relp] = fh.read()
            except (OSError, UnicodeDecodeError):
                continue
    mod.files = files
    if os.path.isfile(os.path.join(d, "meta.yml")):
        parse_meta_yml(os.path.join(d, "meta.yml"), mod)
    return mod


def list_nfcore_modules(modules_root: str) -> list:
    base = os.path.join(modules_root, "modules", "nf-core")
    out = []
    if not os.path.isdir(base):
        return out
    for root, _dirs, files in os.walk(base):
        if "main.nf" in files:
            rel = os.path.relpath(root, base)
            if "/tests" in rel or rel.startswith("tests"):
                continue
            out.append(rel.replace(os.sep, "/"))
    return sorted(out)


# ----------------------------------------------------------------------------
# includes and workflows

INCLUDE_RE = re.compile(r"include\s*\{([^}]*)\}\s*from\s*['\"]([^'\"]+)['\"]")


def parse_includes(text: str) -> list:
    """[(name, alias, path)]"""
    out = []
    for m in INCLUDE_RE.finditer(text):
        for item in re.split(r"[;\n]", m.group(1)):
            item = item.strip()
            if not item:
                continue
            mm = re.match(r"^(\w+)(?:\s+as\s+(\w+))?$", item)
            if mm:
                out.append((mm.group(1), mm.group(2) or mm.group(1), m.group(2)))
    return out


@dataclass
class ParsedWorkflow:
    name: str
    takes: list = field(default_factory=list)  # [name]
    main: list = field(default_factory=list)  # statements
    emits: list = field(default_factory=list)  # [(name, expr)]
    publish: list = field(default_factory=list)  # [(name, expr)]


def parse_workflow_body(name: str, body: str) -> ParsedWorkflow:
    wf = ParsedWorkflow(name=name)
    mask = code_mask(body)
    cur = "main"
    chunks = {"take": [], "main": [], "emit": [], "publish": []}
    pos = 0
    depth = 0
    for ln in body.split("\n"):
        start = pos
        pos += len(ln) + 1
        m = re.match(r"^\s*(take|main|emit|publish)\s*:\s*(.*)$", ln)
        first_idx = start + (len(ln) - len(ln.lstrip()))
        if m and depth == 0 and first_idx < len(mask) and mask[first_idx]:
            cur = m.group(1)
            if m.group(2).strip():
                chunks[cur].append(m.group(2))
        else:
            chunks[cur].append(ln)
        for i in range(start, min(pos - 1, len(body))):
            if mask[i]:
                if body[i] in OPEN:
                    depth += 1
                elif body[i] in CLOSE:
                    depth = max(0, depth - 1)
    wf.takes = [s.strip() for s in split_statements("\n".join(chunks["take"])) if re.match(r"^\w+$", s.strip())]
    wf.main = split_statements("\n".join(chunks["main"]))
    for kind in ("emit", "publish"):
        for s in split_statements("\n".join(chunks[kind])):
            m = re.match(r"^(\w+)\s*=\s*(.+)$", s, re.S)
            if m:
                getattr(wf, "emits" if kind == "emit" else "publish").append((m.group(1), m.group(2).strip()))
            elif re.match(r"^[\w.]+$", s):
                nm = s.split(".")[-1]
                getattr(wf, "emits" if kind == "emit" else "publish").append((nm, s))
    return wf


def parse_workflows(text: str) -> list:
    return [parse_workflow_body(name, body) for name, body, _s, _e in find_blocks(text, "workflow")]
