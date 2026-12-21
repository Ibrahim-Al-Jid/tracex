"""Build a snapshot-scoped code index: files, symbols, imports and Express routes.

Three passes keep the work deterministic and bounded:
  1. per file: tokenize, find declarations, imports, exports and router bindings (no cross-file knowledge)
  2. resolve relative imports against the snapshot's own files
  3. find Express route and middleware calls on known router objects and link their handlers

An edge that cannot be tied to a symbol inside the snapshot is kept as ``unresolved`` with a reason. External
packages are listed in ``external_modules`` and are not edges. Nothing is executed or evaluated.
"""
from __future__ import annotations

from pathlib import Path

from tracex.core.snapshot import Snapshot
from tracex.modules.code_intelligence.extract import FileFacts, ImportRecord, _sym, extract_file
from tracex.modules.code_intelligence.lexer import tokenize
from tracex.modules.code_intelligence.model import CodeIndex, IndexedEdge, IndexedFile, IndexedSymbol
from tracex.modules.code_intelligence.python_index import add_python_index
from tracex.modules.code_intelligence.resolve import resolve_relative
from tracex.modules.code_intelligence.routes import _routes

# The three passes and the model are reachable from here because that is where callers already look for them;
# this module owns the assembly and nothing else now.
__all__ = ["FileFacts", "ImportRecord", "extract_file", "resolve_relative", "index_snapshot",
           "index_directory_text", "GENERATED_MARKERS"]

GENERATED_MARKERS = ("node_modules/", "dist/", "build/", "coverage/", ".next/")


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
        lines = src.count("\n") + (1 if src and not src.endswith("\n") else 0)
        tokens, errors = tokenize(src)
        if errors:
            index.files.append(
                IndexedFile(f.path, f.digest, lang, "failed", "parser_errors",
                            tuple({"code": e.code, "line": e.line} for e in errors[:20]), line_count=lines)
            )
            continue
        facts = extract_file(f.path, src, tokens)
        facts_by_path[f.path] = facts
        index.files.append(IndexedFile(f.path, f.digest, lang, "parsed", line_count=lines))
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


def index_directory_text(path: Path) -> str:  # small helper for tests and debugging
    return path.read_text(encoding="utf-8")
