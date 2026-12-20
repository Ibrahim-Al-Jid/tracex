"""Plain data types for the code index. No database access here."""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field

PARSER_VERSION = "tracex-lexer-1"
INDEX_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class IndexedFile:
    path: str
    digest: str
    language: str | None
    parse_state: str  # parsed | failed | unsupported
    reason: str | None = None  # why a file is unsupported or failed
    errors: tuple[dict[str, object], ...] = ()
    #: The file's line count, measured when the indexer read it, or None when the indexer did not read it. It is not
    #: persisted and it is not part of the index digest: it is a fact the run already paid for, carried so the
    #: validation stage does not reopen every file to count the same lines again (IMP-31).
    line_count: int | None = None


@dataclass(frozen=True)
class IndexedSymbol:
    key: str
    path: str
    name: str
    kind: str  # module | function | class | method | type | router | route | middleware | import | variable
    start_line: int
    end_line: int
    start_offset: int
    end_offset: int
    exported: bool = False

    def span(self) -> dict[str, int]:
        return {"start_line": self.start_line, "end_line": self.end_line, "start_offset": self.start_offset, "end_offset": self.end_offset}


@dataclass(frozen=True)
class IndexedEdge:
    source: str  # symbol key
    relation: str  # imports | handled_by | mounts | path_defined_by | calls_handler
    target: str | None  # symbol key, None when unresolved
    state: str  # resolved | unresolved
    path: str
    line: int
    reason: str | None = None  # why it is unresolved: dynamic_specifier, alias_not_resolved, ...


@dataclass
class CodeIndex:
    files: list[IndexedFile] = field(default_factory=list)
    symbols: list[IndexedSymbol] = field(default_factory=list)
    edges: list[IndexedEdge] = field(default_factory=list)
    external_modules: list[dict[str, object]] = field(default_factory=list)
    parser_version: str = PARSER_VERSION

    def summary(self) -> dict[str, object]:
        by_state: dict[str, int] = {}
        for f in self.files:
            by_state[f.parse_state] = by_state.get(f.parse_state, 0) + 1
        unresolved: dict[str, int] = {}
        for e in self.edges:
            if e.state == "unresolved":
                unresolved[e.reason or "unknown"] = unresolved.get(e.reason or "unknown", 0) + 1
        return {
            "parser_version": self.parser_version,
            "files": len(self.files),
            "files_by_state": dict(sorted(by_state.items())),
            "symbols": len(self.symbols),
            "routes": sum(1 for s in self.symbols if s.kind == "route"),
            "edges": len(self.edges),
            "unresolved_edges": dict(sorted(unresolved.items())),
            "external_modules": sorted({str(m["specifier"]) for m in self.external_modules}),
        }

    def digest(self) -> str:
        """Content digest of the whole index, for determinism checks (same snapshot, same index)."""
        body = json.dumps(
            {
                "v": INDEX_SCHEMA_VERSION,
                "parser": self.parser_version,
                # ``line_count`` is deliberately not in the digest: it measures the same bytes the digest already covers,
                # and an index stored before it existed must hash to the value it did then.
                "files": [{k: v for k, v in asdict(f).items() if k != "line_count"}
                          for f in sorted(self.files, key=lambda x: x.path)],
                "symbols": [asdict(s) for s in sorted(self.symbols, key=lambda x: x.key)],
                "edges": [asdict(e) for e in sorted(self.edges, key=lambda x: (x.source, x.relation, x.target or "", x.line))],
                "external": sorted(json.dumps(m, sort_keys=True) for m in self.external_modules),
            },
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(body.encode()).hexdigest()
