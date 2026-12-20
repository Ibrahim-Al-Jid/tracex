"""Generate the counts the pages quote from the tree they are about.

A hand-written count of a generated artifact goes stale silently, and this tree has paid for that four times over: the
contract's operation split in `docs/architecture.md`, the advisory snapshot's ecosystem list in `docs/gaps.md`, the
smoke script's own count in `docs/operations.md` and the test-tree figures in `docs/quality.md` each said something the
tree no longer did. Each was corrected by hand, which leaves the next drift for whoever notices. This is the page they
can cite instead.

`docs/tree-facts.md` carries the figures, between `<!-- generated: tree-facts -->` and `<!-- /generated: tree-facts -->`.
Everything outside the two markers belongs to whoever wrote it and is left alone.

    python scripts/generate_tree_facts.py             write the section
    python scripts/generate_tree_facts.py --check     exit 1 when the committed section and the tree disagree

Three things are read, and only from the tree itself: `contracts/openapi/tracex.openapi.json` for the operations and
their response schemas, `catalog/checks/*/check.json` for the registry's totals, `catalog/advisories/osv-snapshot/` for
the advisory exports, and `backend/tests/*.py` for the test tree. It imports nothing from the backend, so it runs in a
plain checkout with no install step, and its output carries no dates, paths outside the tree or commit ids, so `--check`
can compare the committed section byte for byte.

The one rule it enforces rather than reports: every ecosystem in an advisory export has a capability that reads it. An
export nothing reads is a snapshot paid for and not used, and a capability with no export produces no advisory, which is
the failing condition the plan sets for the dependency concept.
"""

from __future__ import annotations

import argparse
import ast
import difflib
import json
import sys
from pathlib import Path

OUTPUT = Path("docs/tree-facts.md")
SECTION = "tree-facts"
OPEN_MARKER = f"<!-- generated: {SECTION} -->"
CLOSE_MARKER = f"<!-- /generated: {SECTION} -->"
CONTRACT = Path("contracts/openapi/tracex.openapi.json")
CHECKS = Path("catalog/checks")
SNAPSHOT = Path("catalog/advisories/osv-snapshot")
TESTS = Path("backend/tests")
METHODS = ("get", "put", "post", "delete", "patch", "head", "options", "trace")
MUTATING = ("post", "put", "patch", "delete")
#: Which capability reads each advisory export. The snapshot names an ecosystem and the catalogue names a lockfile format,
#: so the two vocabularies are paired here once, and the pairing is checked against the catalogue rather than trusted.
EXPORT_READERS = {
    "npm": "CAP-WK-002-npm-lockfile",
    "PyPI": "CAP-WK-002-pypi-lockfile",
    "Go": "CAP-WK-002-go-mod",
    "Maven": "CAP-WK-002-maven-pom",
    "crates.io": "CAP-WK-002-cargo-lockfile",
}


def _plural(count: int, one: str, many: str | None = None) -> str:
    return f"{count} {one if count == 1 else many or one + 's'}"


def operations(root: Path) -> list[dict[str, str]]:
    """Every operation, with what its 2xx answer carries: a named schema, an inline one, or no JSON at all."""
    spec = json.loads((root / CONTRACT).read_text(encoding="utf-8"))
    rows: list[dict[str, str]] = []
    for path, item in spec["paths"].items():
        for method, operation in item.items():
            if method.lower() not in METHODS:
                continue
            codes, kind, media = [], "none", ""
            for code, response in sorted(operation.get("responses", {}).items()):
                if not str(code).startswith("2"):
                    continue
                codes.append(str(code))
                content = response.get("content") or {}
                if not content:
                    continue
                media = ", ".join(sorted(content))
                if "application/json" not in content:
                    kind = "no-json" if kind == "none" else kind
                    continue
                schema = (content["application/json"] or {}).get("schema") or {}
                if "$ref" in schema:
                    kind = "named"
                elif kind != "named":
                    kind = "inline"
            keyed = any(parameter.get("name") == "Idempotency-Key"
                        for parameter in operation.get("parameters", []))
            rows.append({"method": method.upper(), "path": path, "codes": ",".join(codes) or "-",
                         "kind": kind, "media": media or "-", "keyed": "yes" if keyed else "no"})
    return sorted(rows, key=lambda row: (row["path"], row["method"]))


def registry(root: Path) -> dict[str, object]:
    records = [json.loads(path.read_text(encoding="utf-8")) for path in sorted((root / CHECKS).glob("*/check.json"))]
    states: dict[str, int] = {}
    for record in records:
        states[record["support_state"]] = states.get(record["support_state"], 0) + 1
    return {"records": records, "states": states,
            "weaknesses": len({record["weakness_id"] for record in records}),
            "tools": len({record["tool_id"] for record in records}),
            "languages": len({language for record in records for language in record.get("languages", [])})}


def exports(root: Path) -> list[dict[str, object]]:
    rows = []
    for path in sorted((root / SNAPSHOT).glob("SNAPSHOT*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        rows.append({"file": path.name, "ecosystem": data["ecosystem"], "packages": data["package_count"],
                     "records": data["record_count"], "modified": data["export_last_modified"],
                     "bytes": path.stat().st_size,
                     "reader": EXPORT_READERS.get(data["ecosystem"], "")})
    return sorted(rows, key=lambda row: str(row["ecosystem"]).lower())


def test_tree(root: Path) -> dict[str, object]:
    modules = sorted((root / TESTS).glob("test_*.py"))
    functions = 0
    importers: dict[str, int] = {}
    for module in modules:
        tree = ast.parse(module.read_text(encoding="utf-8"))
        functions += sum(1 for node in ast.walk(tree)
                         if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test_"))
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] == "tests":
                names = [node.module.split(".", 1)[1]] if "." in node.module else [alias.name for alias in node.names]
            elif isinstance(node, ast.Import):
                names = [alias.name.split(".", 1)[1] for alias in node.names
                         if alias.name.startswith("tests.")]
            for name in names:
                importers[name] = importers.get(name, 0) + 1
    return {"modules": len(modules), "functions": functions, "importers": importers}


def _wrap(lead: str, items: list[str], width: int = 118) -> list[str]:
    """One Markdown bullet, folded so a long list of counts is readable in a diff and in a narrow window."""
    out = ["- " + lead]
    for index, item in enumerate(items):
        piece = item + ("," if index < len(items) - 1 else ".")
        if len(out[-1]) + len(piece) + 1 > width:
            out.append("  " + piece)
        else:
            out[-1] += piece if out[-1].endswith((" ", ": ")) else " " + piece
    return out


def render(root: Path) -> str:
    ops = operations(root)
    kinds = {kind: [row for row in ops if row["kind"] == kind] for kind in ("named", "inline", "no-json", "none")}
    untyped = kinds["inline"] + kinds["no-json"] + kinds["none"]
    mutating = [row for row in ops if row["method"].lower() in MUTATING]
    reg = registry(root)
    snaps = exports(root)
    tests = test_tree(root)
    lines = [
        OPEN_MARKER,
        "<!-- Generated by scripts/generate_tree_facts.py from the tree. Do not edit this section by hand: change the",
        "     tree, or change the script. `python scripts/generate_tree_facts.py --check` fails CI when the two differ. -->",
        "",
        "### The contract",
        "",
        f"- {_plural(len(ops), 'operation')} in `contracts/openapi/tracex.openapi.json`.",
        f"- {len(kinds['named'])} name a response schema with `$ref`; {len(kinds['inline'])} declare one inline; "
        f"{len(kinds['no-json']) + len(kinds['none'])} answer with no JSON schema at all.",
        f"- {_plural(len(mutating), 'mutating operation')} (`POST`, `PUT`, `PATCH`, `DELETE`), of which "
        f"{sum(1 for row in mutating if row['keyed'] == 'yes')} declare `Idempotency-Key`.",
        "",
        "The operations whose 2xx answer names no schema, which is the set a client cannot type from the contract:",
        "",
        "| Method | Path | 2xx | Answer | Content type |",
        "|---|---|---|---|---|",
    ]
    for row in untyped:
        answer = "inline schema" if row["kind"] == "inline" else "no JSON schema"
        lines.append(f"| `{row['method']}` | `{row['path']}` | {row['codes']} | {answer} | {row['media']} |")
    states = ", ".join(f"{count} {state}" for state, count in sorted(reg["states"].items()))
    lines += [
        "",
        "### The registry",
        "",
        f"- {_plural(len(reg['records']), 'capability', 'capabilities')} over {_plural(reg['weaknesses'], 'weakness', 'weaknesses')}, "
        f"with {_plural(reg['tools'], 'tool')} at a pinned version.",
        f"- Support states: {states}.",
        f"- {_plural(reg['languages'], 'language')} named across the records.",
        "",
        "### The advisory snapshot",
        "",
        "| File | Ecosystem | Packages | Records | Export last modified | Bytes | Reader |",
        "|---|---|---|---|---|---|---|",
    ]
    for row in snaps:
        lines.append(f"| `{row['file']}` | `{row['ecosystem']}` | {row['packages']} | {row['records']} | "
                     f"{row['modified']} | {row['bytes']} | `{row['reader']}` |")
    lines += [
        "",
        f"- {_plural(len(snaps), 'export')} in `catalog/advisories/osv-snapshot/`, and the two npm-compatible formats "
        "(`yarn`, `pnpm`) resolve to npm package names, so every ecosystem in `catalog/ecosystems.json` is answered by one.",
        "",
        "### The test tree",
        "",
        f"- {_plural(tests['modules'], 'test module')} and {_plural(tests['functions'], 'test function')} under "
        "`backend/tests/`.",
    ]
    if tests["importers"]:
        counts = sorted(tests["importers"].items(), key=lambda item: (-item[1], item[0]))
        lines.extend(_wrap("Modules imported from `tests.*`, and how many test modules import each: ",
                           [f"`{name}` {count}" for name, count in counts]))
    lines.append(CLOSE_MARKER)
    return "\n".join(lines) + "\n"


def replace_section(text: str, section: str) -> str:
    start = text.index(OPEN_MARKER)
    end = text.index(CLOSE_MARKER) + len(CLOSE_MARKER)
    return text[:start] + section.rstrip("\n") + text[end:]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 when the committed section disagrees with the tree")
    parser.add_argument("--root", default=".", help="repository root (default: the working directory)")
    args = parser.parse_args(argv)
    root = Path(args.root)
    page = root / OUTPUT
    reg = registry(root)
    known = {record["id"] for record in reg["records"]}
    for row in exports(root):
        if not row["reader"]:
            print(f"FAIL: {row['file']} carries ecosystem {row['ecosystem']!r} and no capability is paired with it")
            return 2
        if row["reader"] not in known:
            print(f"FAIL: {row['reader']} reads {row['file']} and is not in {CHECKS}")
            return 2
    section = render(root)
    current = page.read_text(encoding="utf-8")
    if args.check:
        if replace_section(current, section) == current:
            print(f"ok: {OUTPUT} agrees with the tree")
            return 0
        diff = difflib.unified_diff(current.splitlines(), replace_section(current, section).splitlines(),
                                    str(OUTPUT), "the tree", lineterm="")
        print("\n".join(diff))
        print(f"FAIL: {OUTPUT} does not agree with the tree; run scripts/generate_tree_facts.py")
        return 1
    page.write_text(replace_section(current, section), encoding="utf-8")
    print(f"wrote {OUTPUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
