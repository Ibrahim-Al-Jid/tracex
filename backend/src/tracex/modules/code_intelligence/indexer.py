"""Build a snapshot-scoped code index: files, symbols, imports and Express routes.

Three passes keep the work deterministic and bounded:
  1. per file: tokenize, find declarations, imports, exports and router bindings (no cross-file knowledge)
  2. resolve relative imports against the snapshot's own files
  3. find Express route and middleware calls on known router objects and link their handlers

An edge that cannot be tied to a symbol inside the snapshot is kept as ``unresolved`` with a reason. External
packages are listed in ``external_modules`` and are not edges. Nothing is executed or evaluated.
"""

from __future__ import annotations

import posixpath
from dataclasses import dataclass, field
from pathlib import Path

from tracex.modules.code_intelligence.lexer import Token, tokenize
from tracex.modules.code_intelligence.model import CodeIndex, IndexedEdge, IndexedFile, IndexedSymbol
from tracex.modules.code_intelligence.python_index import add_python_index
from tracex.modules.ingestion.snapshot import Snapshot

HTTP_METHODS = {"get", "post", "put", "delete", "patch", "all", "options", "head"}
EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".json")
GENERATED_MARKERS = ("node_modules/", "dist/", "build/", "coverage/", ".next/")
BINARY_OPERATORS = {
    "+",
    "-",
    "*",
    "/",
    "%",
    "=",
    "=>",
    ",",
    "&&",
    "||",
    "??",
    "?",
    ":",
    ".",
    "?.",
    "==",
    "===",
    "!=",
    "!==",
    "<",
    ">",
    "<=",
    ">=",
    "|",
    "&",
    "^",
    "!",
    "~",
    "+=",
    "-=",
    "(",
    "[",
    "{",
}
CONTINUATION_START = {".", "?.", "(", "[", "?", ":", "&&", "||", "??", "+", "-", "*", "/", "=", "=>", ",", ")", "]", "}"}
ROUTER_FACTORIES = {"express", "Router"}


@dataclass
class ImportRecord:
    specifier: str | None  # None = not a literal (dynamic)
    bindings: list[tuple[str, str]]  # (local name, imported name); '*' = whole module / namespace; '' local = none
    line: int
    start: int
    end: int
    kind: str  # import | require | dynamic


@dataclass
class FileFacts:
    path: str
    symbols: list[IndexedSymbol] = field(default_factory=list)
    imports: list[ImportRecord] = field(default_factory=list)
    exports: dict[str, str] = field(default_factory=dict)  # export name -> local symbol name
    tokens: list[Token] = field(default_factory=list)
    text: str = ""


def _line_of(src: str, offset: int) -> int:
    return src.count("\n", 0, offset) + 1


def _sym(path: str, name: str, kind: str, start: int, end: int, src: str, exported: bool = False) -> IndexedSymbol:
    return IndexedSymbol(
        f"{path}:{kind}:{name}:{start}", path, name, kind, _line_of(src, start), _line_of(src, max(start, end - 1)), start, end, exported
    )


def _stmt_end(tokens: list[Token], j: int) -> int:
    """Index of the last token of the statement/expression starting at tokens[j]."""
    n, k, last = len(tokens), j, j
    while k < n:
        t = tokens[k]
        if t.kind == "punct" and t.value in "([{" and t.pair > k:
            k = t.pair
        last = k
        if t.kind == "punct" and t.value == ";":
            return k
        nxt = tokens[k + 1] if k + 1 < n else None
        if nxt is None:
            return k
        cur = tokens[k]
        if (
            nxt.line > cur.line
            and not (cur.kind == "punct" and cur.value in BINARY_OPERATORS and cur.value not in ("(", "[", "{"))
            and not (nxt.kind == "punct" and nxt.value in CONTINUATION_START)
        ):
            return k
        k += 1
    return last


def _find_body(tokens: list[Token], j: int) -> int | None:
    """From just after a parameter list, the index of the opening brace of the body (or None for overloads)."""
    k, n = j, len(tokens)
    while k < n:
        t = tokens[k]
        if t.kind == "punct":
            if t.value == "{":
                return k
            if t.value == ";":
                return None
            if t.value in "([" and t.pair > k:
                k = t.pair
        k += 1
    return None


def _binding_names(tokens: list[Token], i: int) -> tuple[list[tuple[str, str]], int, bool]:
    """Parse an identifier or destructuring pattern at i. Returns (bindings, index after, is_default_ident)."""
    t = tokens[i]
    if t.kind == "ident":
        return [(t.value, "*")], i + 1, True
    if t.kind == "punct" and t.value == "{" and t.pair > i:
        out: list[tuple[str, str]] = []
        k, end = i + 1, t.pair
        while k < end:
            if tokens[k].kind == "ident":
                imported = tokens[k].value
                local = imported
                if k + 2 < end + 1 and tokens[k + 1].value == ":" and tokens[k + 2].kind == "ident":
                    local = tokens[k + 2].value
                    k += 2
                out.append((local, imported))
            k += 1
        return out, t.pair + 1, False
    if t.kind == "punct" and t.value == "[" and t.pair > i:
        return [], t.pair + 1, False
    return [], i + 1, False


def _skip_type(tokens: list[Token], i: int) -> int:
    """Skip an optional ': Type' annotation after a binding."""
    if i < len(tokens) and tokens[i].value == ":":
        k = i + 1
        while k < len(tokens) and tokens[k].value not in ("=", ";"):
            t = tokens[k]
            if t.kind == "punct" and t.value in "([{" and t.pair > k:
                k = t.pair
            k += 1
        return k
    return i


def _require_call(tokens: list[Token], k: int) -> tuple[int, str | None, bool] | None:
    """If tokens[k] starts `require(`/`import(`: (index of closing paren, literal specifier or None, is_literal)."""
    if (
        k + 1 < len(tokens)
        and tokens[k].kind == "ident"
        and tokens[k].value in ("require", "import")
        and tokens[k + 1].value == "("
        and tokens[k + 1].pair > 0
    ):
        close = tokens[k + 1].pair
        inner = tokens[k + 2 : close]
        if len(inner) == 1 and (inner[0].kind == "str" or (inner[0].kind == "tmpl" and not inner[0].interpolated)):
            return close, inner[0].value, True
        return close, None, False
    return None


def extract_file(path: str, src: str, tokens: list[Token]) -> FileFacts:
    facts = FileFacts(path=path, tokens=tokens, text=src)
    handled_calls: set[int] = set()
    n, i = len(tokens), 0
    exported = False
    while i < n:
        t = tokens[i]
        if t.kind != "ident":
            if t.kind == "punct" and t.value == ";":
                exported = False
            i += 1
            continue
        v = t.value
        if v == "export":
            exported = True
            i += 1
            if i < n and tokens[i].value == "default":
                i += 1
                if i < n and tokens[i].kind == "ident" and tokens[i].value not in ("function", "class", "async"):
                    facts.exports["default"] = tokens[i].value
                    exported = False
                elif i < n and tokens[i].kind == "ident":
                    pass
                else:
                    end = _stmt_end(tokens, i)
                    facts.symbols.append(_sym(path, "default", "function", tokens[i].start, tokens[end].end, src, True))
                    facts.exports["default"] = "default"
                    exported = False
                    i = end + 1
            elif i < n and tokens[i].value == "{" and tokens[i].pair > i:
                k = i + 1
                while k < tokens[i].pair:
                    if tokens[k].kind == "ident":
                        local, shown = tokens[k].value, tokens[k].value
                        if k + 2 < tokens[i].pair + 1 and tokens[k + 1].value == "as" and tokens[k + 2].kind == "ident":
                            shown = tokens[k + 2].value
                            k += 2
                        facts.exports[shown] = local
                    k += 1
                i = tokens[i].pair + 1
                if i < n and tokens[i].value == "from":  # re-export: treated as an import of the module
                    exported = False
                exported = False
            continue
        if v == "import" and not (i + 1 < n and tokens[i + 1].value == "(") and not (i > 0 and tokens[i - 1].value == "."):
            k = i + 1
            if k < n and tokens[k].value == "type" and k + 1 < n and tokens[k + 1].value not in ("from", ","):
                k += 1
            bindings: list[tuple[str, str]] = []
            spec: str | None = None
            if k < n and tokens[k].kind == "str":
                spec, k = tokens[k].value, k + 1
            else:
                while k < n and not (tokens[k].value == "from" and k + 1 < n and tokens[k + 1].kind == "str"):
                    tk = tokens[k]
                    if tk.kind == "punct" and tk.value == "{" and tk.pair > k:
                        m = k + 1
                        while m < tk.pair:
                            if tokens[m].kind == "ident" and tokens[m].value != "type":
                                imported, local = tokens[m].value, tokens[m].value
                                if m + 2 < tk.pair + 1 and tokens[m + 1].value == "as" and tokens[m + 2].kind == "ident":
                                    local = tokens[m + 2].value
                                    m += 2
                                bindings.append((local, imported))
                            m += 1
                        k = tk.pair + 1
                        continue
                    if tk.kind == "punct" and tk.value == "*" and k + 2 < n and tokens[k + 1].value == "as":
                        bindings.append((tokens[k + 2].value, "*"))
                        k += 3
                        continue
                    if tk.kind == "ident":
                        bindings.append((tk.value, "default"))
                    if tk.value == ";":
                        break
                    k += 1
                if k + 1 < n and tokens[k].value == "from" and tokens[k + 1].kind == "str":
                    spec, k = tokens[k + 1].value, k + 2
            if spec is not None:
                facts.imports.append(ImportRecord(spec, bindings, t.line, t.start, tokens[min(k, n) - 1].end, "import"))
            i = k
            exported = False
            continue
        if v in ("const", "let", "var"):
            k = i + 1
            names, k2, is_ident = _binding_names(tokens, k) if k < n else ([], k, False)
            k2 = _skip_type(tokens, k2)
            if k2 < n and tokens[k2].value == "=" and k2 + 1 < n:
                init = k2 + 1
                end = _stmt_end(tokens, init)
                j = init
                if tokens[j].value == "await":
                    j += 1
                rc = _require_call(tokens, j) if j < n else None
                if rc is not None:
                    close, spec, literal = rc
                    handled_calls.add(j)
                    kind = "dynamic" if tokens[j].value == "import" else "require"
                    local_bindings = names if literal else []
                    facts.imports.append(ImportRecord(spec, local_bindings, t.line, t.start, tokens[end].end, kind))
                    if close < end and literal and tokens[close + 1].value == "." and is_ident:
                        # require('x').name: the binding is a member of the module, keep it as the module itself
                        pass
                    i = end + 1
                    exported = False
                    continue
                head = tokens[j]
                is_router = False
                if (
                    head.kind == "ident"
                    and head.value == "express"
                    and j + 1 < n
                    and tokens[j + 1].value == "("
                    or head.kind == "ident"
                    and head.value == "express"
                    and j + 3 < n
                    and tokens[j + 1].value == "."
                    and tokens[j + 2].value == "Router"
                    or head.kind == "ident"
                    and head.value == "Router"
                    and j + 1 < n
                    and tokens[j + 1].value == "("
                    or head.kind == "ident"
                    and head.value == "new"
                    and j + 1 < n
                    and tokens[j + 1].value == "Router"
                ):
                    is_router = True
                is_func = False
                if head.kind == "ident" and head.value in ("function", "async"):
                    is_func = True
                else:
                    # arrow: `(a, b) => ...` or `x => ...` possibly after `async`
                    m = j
                    if tokens[m].kind == "punct" and tokens[m].value == "(" and tokens[m].pair > m:
                        m = tokens[m].pair + 1
                        m = _skip_type(tokens, m) if m < n and tokens[m].value == ":" else m
                        is_func = m < n and tokens[m].value == "=>"
                    elif tokens[m].kind == "ident" and m + 1 < n and tokens[m + 1].value == "=>":
                        is_func = True
                if is_ident and names:
                    nm = names[0][0]
                    if is_router:
                        facts.symbols.append(_sym(path, nm, "router", t.start, tokens[end].end, src, exported))
                    elif is_func:
                        facts.symbols.append(_sym(path, nm, "function", t.start, tokens[end].end, src, exported))
                    elif exported:
                        facts.symbols.append(_sym(path, nm, "variable", t.start, tokens[end].end, src, True))
                    if exported:
                        facts.exports[nm] = nm
                i = end + 1 if end >= i else i + 1
                exported = False
                continue
            i += 1
            exported = False
            continue
        if v in ("function", "class") or (v == "async" and i + 1 < n and tokens[i + 1].value == "function"):
            if v == "async":
                i += 1
            is_class = tokens[i].value == "class"
            k = i + 1
            if k < n and tokens[k].value == "*":
                k += 1
            name = (
                tokens[k].value if k < n and tokens[k].kind == "ident" and tokens[k].value not in ("extends", "implements") else "default"
            )
            if name != "default":
                k += 1
            if is_class:
                body = _find_body(tokens, k)
            else:
                while k < n and tokens[k].value == "<" and False:
                    k += 1
                if k < n and tokens[k].value == "(" and tokens[k].pair > k:
                    body = _find_body(tokens, tokens[k].pair + 1)
                else:
                    body = _find_body(tokens, k)
            if body is not None and tokens[body].pair > body:
                end_tok = tokens[body].pair
                kind = "class" if is_class else "function"
                facts.symbols.append(
                    _sym(path, name, kind, t.start if v != "async" else tokens[i - 1].start, tokens[end_tok].end, src, exported)
                )
                if exported:
                    facts.exports[name if name != "default" else "default"] = name
                if is_class:
                    _class_methods(facts, tokens, body, name, src)
                i = end_tok + 1
            else:
                i = k
            exported = False
            continue
        if v in ("interface", "enum") and i + 2 < n and tokens[i + 1].kind == "ident" and tokens[i + 1].value not in ("extends",):
            body = _find_body(tokens, i + 2)
            if body is not None and tokens[body].pair > body:
                facts.symbols.append(_sym(path, tokens[i + 1].value, "type", t.start, tokens[tokens[body].pair].end, src, exported))
                if exported:
                    facts.exports[tokens[i + 1].value] = tokens[i + 1].value
                i = tokens[body].pair + 1
                exported = False
                continue
        if v == "type" and i + 2 < n and tokens[i + 1].kind == "ident" and tokens[i + 2].value in ("=", "<"):
            end = _stmt_end(tokens, i)
            facts.symbols.append(_sym(path, tokens[i + 1].value, "type", t.start, tokens[end].end, src, exported))
            if exported:
                facts.exports[tokens[i + 1].value] = tokens[i + 1].value
            i = end + 1
            exported = False
            continue
        # CommonJS exports
        if v == "module" and i + 3 < n and tokens[i + 1].value == "." and tokens[i + 2].value == "exports" and tokens[i + 3].value == "=":
            j = i + 4
            end = _stmt_end(tokens, j)
            head = tokens[j]
            if head.kind == "punct" and head.value == "{" and head.pair > j:
                k = j + 1
                while k < head.pair:
                    if tokens[k].kind == "ident" and (tokens[k + 1].value in (",", "}") or k + 1 == head.pair):
                        facts.exports[tokens[k].value] = tokens[k].value
                    elif tokens[k].kind == "ident" and tokens[k + 1].value == ":":
                        if tokens[k + 2].kind == "ident" and tokens[k + 3].value in (",", "}"):
                            facts.exports[tokens[k].value] = tokens[k + 2].value
                        k = _stmt_end(tokens, k + 2) if tokens[k + 2].value not in "([{" else tokens[k + 2].pair
                    k += 1
            elif head.kind == "ident" and (end == j or tokens[j + 1].value == ";") and head.value not in ("function", "class", "async"):
                facts.exports["default"] = head.value
            else:
                facts.symbols.append(_sym(path, "default", "function", head.start, tokens[end].end, src, True))
                facts.exports["default"] = "default"
            i = end + 1
            continue
        if (
            v == "exports"
            and i + 3 < n
            and tokens[i + 1].value == "."
            and tokens[i + 2].kind == "ident"
            and tokens[i + 3].value == "="
            and not (i > 0 and tokens[i - 1].value == ".")
        ):
            name = tokens[i + 2].value
            j = i + 4
            end = _stmt_end(tokens, j)
            if (
                tokens[j].kind == "ident"
                and (end == j or tokens[j + 1].value == ";")
                and tokens[j].value not in ("function", "async", "class")
            ):
                facts.exports[name] = tokens[j].value
            else:
                facts.symbols.append(_sym(path, name, "function", tokens[j].start, tokens[end].end, src, True))
                facts.exports[name] = name
            i = end + 1
            continue
        if (
            v in ("require", "import")
            and i + 1 < n
            and tokens[i + 1].value == "("
            and i not in handled_calls
            and not (i > 0 and tokens[i - 1].value == ".")
        ):
            rc = _require_call(tokens, i)
            if rc is not None:
                close, spec, literal = rc
                handled_calls.add(i)
                facts.imports.append(ImportRecord(spec, [], t.line, t.start, tokens[close].end, "dynamic" if v == "import" else "require"))
                i = close + 1
                exported = False
                continue
        i += 1
    # Calls nested inside function bodies or expressions: found by a flat scan so no import is silently missed.
    for k in range(n - 1):
        if k in handled_calls or tokens[k].kind != "ident" or (k > 0 and tokens[k - 1].value == "."):
            continue
        rc = _require_call(tokens, k)
        if rc is not None:
            close, spec, _literal = rc
            handled_calls.add(k)
            facts.imports.append(
                ImportRecord(
                    spec, [], tokens[k].line, tokens[k].start, tokens[close].end, "dynamic" if tokens[k].value == "import" else "require"
                )
            )
    facts.imports.sort(key=lambda r: (r.start, r.end))
    return facts


def _class_methods(facts: FileFacts, tokens: list[Token], body: int, cls: str, src: str) -> None:
    k, end = body + 1, tokens[body].pair
    while k < end:
        t = tokens[k]
        if (
            t.kind == "ident"
            and k + 1 < end
            and tokens[k + 1].value == "("
            and tokens[k + 1].pair > k
            and t.value not in ("if", "for", "while", "switch", "catch", "function")
        ):
            b = _find_body(tokens, tokens[k + 1].pair + 1)
            if b is not None and tokens[b].pair > b:
                facts.symbols.append(_sym(facts.path, f"{cls}.{t.value}", "method", t.start, tokens[tokens[b].pair].end, src))
                k = tokens[b].pair + 1
                continue
        if t.kind == "punct" and t.value in "([{" and t.pair > k:
            k = t.pair
        k += 1


def resolve_relative(path: str, spec: str, known: set[str]) -> str | None:
    base = posixpath.normpath(posixpath.join(posixpath.dirname(path), spec))
    if base.startswith("../") or base == "..":
        return None
    candidates = [base]
    if base.endswith((".js", ".mjs", ".cjs")):
        stem = base.rsplit(".", 1)[0]
        candidates += [stem + ".ts", stem + ".tsx"]
    candidates += [base + e for e in EXTENSIONS] + [posixpath.join(base, "index" + e) for e in EXTENSIONS]
    for c in candidates:
        if c in known:
            return c
    return None


def _split_args(tokens: list[Token], open_idx: int) -> list[tuple[int, int]]:
    """Top-level argument ranges [start, end) between a call's parentheses."""
    close = tokens[open_idx].pair
    out: list[tuple[int, int]] = []
    start, k = open_idx + 1, open_idx + 1
    while k < close:
        t = tokens[k]
        if t.kind == "punct" and t.value in "([{" and t.pair > k:
            k = t.pair + 1
            continue
        if t.kind == "punct" and t.value == ",":
            if k > start:
                out.append((start, k))
            start = k + 1
        k += 1
    if close > start:
        out.append((start, close))
    return out


def _is_inline_function(tokens: list[Token], a: int, b: int) -> bool:
    if tokens[a].kind == "ident" and tokens[a].value in ("function", "async"):
        return True
    k = a
    while k < b:
        t = tokens[k]
        if t.kind == "punct" and t.value in "([{" and t.pair > k:
            k = t.pair + 1
            continue
        if t.kind == "punct" and t.value == "=>":
            return True
        if t.kind == "punct" and t.value in (".", "?."):
            return False
        k += 1
    return False


def index_snapshot(snap: Snapshot, max_file_bytes: int) -> CodeIndex:
    index = CodeIndex()
    known = {f.path for f in snap.files}
    facts_by_path: dict[str, FileFacts] = {}
    # Pass 1
    for f in sorted(snap.files, key=lambda x: x.path):
        lang = f.language
        if lang == "python":
            continue  # Python has its own AST and module resolution.
        if lang not in ("javascript", "typescript"):
            index.files.append(IndexedFile(f.path, f.digest, lang, "unsupported", "not_javascript_or_typescript"))
            continue
        if any(m in f.path for m in GENERATED_MARKERS) or f.path.endswith((".min.js", ".d.ts")):
            index.files.append(IndexedFile(f.path, f.digest, lang, "unsupported", "generated_or_vendored"))
            continue
        if f.size > max_file_bytes:
            index.files.append(IndexedFile(f.path, f.digest, lang, "unsupported", "file_too_large"))
            continue
        try:
            src = (snap.root / f.path).read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            index.files.append(IndexedFile(f.path, f.digest, lang, "failed", "not_utf8"))
            continue
        tokens, errors = tokenize(src)
        if errors:
            index.files.append(
                IndexedFile(f.path, f.digest, lang, "failed", "parser_errors", tuple({"code": e.code, "line": e.line} for e in errors[:20]))
            )
            continue
        facts = extract_file(f.path, src, tokens)
        facts_by_path[f.path] = facts
        index.files.append(IndexedFile(f.path, f.digest, lang, "parsed"))
        mod = _sym(f.path, f.path, "module", 0, len(src), src)
        index.symbols.append(mod)
        index.symbols.extend(facts.symbols)
    # Pass 2: scopes and imports
    symbols_by_file: dict[str, dict[str, IndexedSymbol]] = {}
    modules: dict[str, IndexedSymbol] = {}
    for s in index.symbols:
        if s.kind == "module":
            modules[s.path] = s
        else:
            symbols_by_file.setdefault(s.path, {}).setdefault(s.name, s)  # first declaration wins; duplicates stay indexed

    def export_symbol(path: str, name: str) -> IndexedSymbol | None:
        facts = facts_by_path.get(path)
        if facts is None or name not in facts.exports:
            return None
        return symbols_by_file.get(path, {}).get(facts.exports[name])

    scope: dict[str, dict[str, tuple[str, IndexedSymbol | None, str | None]]] = {}  # path -> local -> (state, symbol, module)
    for path, facts in facts_by_path.items():
        file_scope = scope.setdefault(path, {})
        for rec in facts.imports:
            src_sym_cache: dict[str, IndexedSymbol] = {}

            def import_symbol(
                label: str,
                rec: ImportRecord = rec,
                path: str = path,
                cache: dict[str, IndexedSymbol] = src_sym_cache,
                text: str = facts.text,
            ) -> IndexedSymbol:
                if label not in cache:
                    sym = _sym(path, label, "import", rec.start, rec.end, text)
                    cache[label] = sym
                    index.symbols.append(sym)
                return cache[label]

            def add_edge(
                sym: IndexedSymbol, target: IndexedSymbol | None, reason: str | None, rec: ImportRecord = rec, path: str = path
            ) -> None:
                index.edges.append(
                    IndexedEdge(
                        sym.key,
                        "imports",
                        target.key if target else None,
                        "resolved" if target else "unresolved",
                        path,
                        rec.line,
                        None if target else reason,
                    )
                )

            labels = [b[0] for b in rec.bindings] or [rec.specifier or "<dynamic>"]
            if rec.specifier is None:
                for lab in labels:
                    add_edge(import_symbol(lab), None, "dynamic_specifier")
                    file_scope[lab] = ("unresolved", None, None)
                continue
            spec = rec.specifier
            if spec.startswith((".", "/")):
                target_path = resolve_relative(path, spec, known) if spec.startswith(".") else None
                if target_path is None or target_path not in modules:
                    reason = "target_not_in_snapshot" if target_path is None else "target_not_parsed"
                    for lab in labels:
                        add_edge(import_symbol(lab), None, reason)
                        file_scope[lab] = ("unresolved", None, None)
                    continue
                for local, imported in rec.bindings or [("", "*")]:
                    lab = local or spec
                    tgt: IndexedSymbol | None
                    if imported in ("*", "default"):
                        tgt = export_symbol(target_path, "default") or modules[target_path]
                    else:
                        tgt = export_symbol(target_path, imported)
                    add_edge(import_symbol(lab), tgt, None if tgt else "export_not_found")
                    if local:
                        file_scope[local] = ("resolved" if tgt else "unresolved", tgt, None)
            elif spec.startswith(("@/", "~/", "#")):
                for lab in labels:
                    add_edge(import_symbol(lab), None, "alias_not_resolved")
                    file_scope[lab] = ("unresolved", None, None)
            else:
                index.external_modules.append({"path": path, "specifier": spec, "line": rec.line})
                for local, _imp in rec.bindings:
                    file_scope[local] = ("external", None, spec)
    # Pass 3: routes
    for path, facts in facts_by_path.items():
        _routes(index, facts, symbols_by_file.get(path, {}), scope.get(path, {}))
    add_python_index(index, snap, max_file_bytes)
    index.symbols.sort(key=lambda s: s.key)
    index.edges.sort(key=lambda e: (e.source, e.relation, e.target or "", e.line))
    index.files.sort(key=lambda f: f.path)
    index.external_modules.sort(key=lambda m: (str(m["path"]), int(m["line"]), str(m["specifier"])))  # type: ignore[call-overload]
    return index


def _routes(
    index: CodeIndex, facts: FileFacts, local: dict[str, IndexedSymbol], scope: dict[str, tuple[str, IndexedSymbol | None, str | None]]
) -> None:
    tokens, src, path = facts.tokens, facts.text, facts.path
    routers = {name for name, s in local.items() if s.kind == "router"}
    routers |= {name for name, (st, sym, _m) in scope.items() if st == "resolved" and sym is not None and sym.kind == "router"}
    if not routers:
        return
    n = len(tokens)
    for i in range(n - 3):
        t = tokens[i]
        if not (
            t.kind == "ident"
            and t.value in routers
            and tokens[i + 1].value == "."
            and tokens[i + 2].kind == "ident"
            and tokens[i + 3].value == "("
            and tokens[i + 3].pair > 0
        ):
            continue
        if i > 0 and tokens[i - 1].value in (".", "?."):
            continue
        method = tokens[i + 2].value
        if method not in HTTP_METHODS and method not in ("use", "route"):
            continue
        open_idx = i + 3
        close = tokens[open_idx].pair
        args = _split_args(tokens, open_idx)
        kind = "middleware" if method == "use" else "route"
        path_text, start_arg, computed = "/", 0, False
        if args:
            a, b = args[0]
            first = tokens[a]
            if (
                b - a == 1
                and (first.kind == "str" or (first.kind == "tmpl" and not first.interpolated))
                or b - a == 1
                and first.kind == "regex"
            ):
                path_text, start_arg = first.value, 1
            elif method != "use" and not _is_inline_function(tokens, a, b):
                path_text, start_arg, computed = "<computed>", 1, True
        label = method.upper() if method != "route" else "ROUTE"
        sym = _sym(path, f"{label} {path_text}", kind, t.start, tokens[close].end, src)
        index.symbols.append(sym)
        line = t.line

        def edge(rel: str, target: IndexedSymbol | None, reason: str | None = None, line: int = line, sym: IndexedSymbol = sym) -> None:
            index.edges.append(
                IndexedEdge(
                    sym.key,
                    rel,
                    target.key if target else None,
                    "resolved" if target else "unresolved",
                    path,
                    line,
                    None if target else reason,
                )
            )

        if computed:
            edge("path_defined_by", None, "computed_route_path")
        if method == "route":
            edge("handled_by", None, "chained_route_not_followed")
            continue
        for a, b in args[start_arg:]:
            first = tokens[a]
            line = first.line
            if _is_inline_function(tokens, a, b):
                anon = _sym(path, f"<handler@{first.line}>", "function", first.start, tokens[b - 1].end, src)
                index.symbols.append(anon)
                edge("handled_by", anon, line=line)
                continue
            head_name = first.value if first.kind == "ident" else None
            if head_name is None:
                edge("handled_by", None, "unsupported_handler_expression", line=line)
                continue
            is_call = b - a >= 2 and tokens[a + 1].value in ("(", ".")
            target = local.get(head_name)
            state = scope.get(head_name)
            if target is not None and not (b - a >= 2 and tokens[a + 1].value == "."):
                edge("mounts" if target.kind == "router" and method == "use" else "handled_by", target, line=line)
            elif state is not None and state[0] == "external":
                continue  # library middleware: listed in external_modules, not an unknown edge
            elif state is not None and state[0] == "resolved" and state[1] is not None and not (b - a >= 2 and tokens[a + 1].value == "."):
                edge("mounts" if state[1].kind == "router" and method == "use" else "handled_by", state[1], line=line)
            else:
                edge("handled_by", None, "handler_not_found_in_snapshot" if not is_call else "call_not_resolved", line=line)


def index_directory_text(path: Path) -> str:  # small helper for tests and debugging
    return path.read_text(encoding="utf-8")
