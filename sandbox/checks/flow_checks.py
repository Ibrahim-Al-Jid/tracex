#!/usr/bin/python3
"""TOOL-010 request-to-sink flow checks. Runs inside the analyzer sandbox: standard library only, reads /work/src.

One concept per rule id, each a ``route_sink`` concept record: the sources are request data, the sinks are the closed
list the concept names, the sanitisers are the closed list it names, and the flow has to stay inside one function body.
The predicate decides; this file only walks the tree and writes what it decided.

Output: {"results": [{check_id, path, start, end, function}], "scanned": [paths], "parse_errors": [paths]}.
Reports locators only, never file content. A file that does not parse is recorded as a parse error rather than skipped
in silence: a check that quietly read nothing must not look like a check that found nothing.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from route_sink import Concept, reach

SKIP_DIRS = {"node_modules", ".git", ".venv", "venv", "site-packages", "build", "dist", "__pycache__", ".tox"}

#: The request properties a source may be read from. The concept names them; the predicate reads only these.
REQUEST_PROPERTIES = frozenset({"args", "form", "json", "data", "values", "files", "headers", "cookies",
                                "GET", "POST", "body", "query", "params"})

CONCEPTS: tuple[Concept, ...] = (
    Concept(
        id="fc.python.shell-command-built-string",
        weakness_id="WK-041",
        sink_calls=frozenset({
            "subprocess.run", "subprocess.call", "subprocess.check_call", "subprocess.check_output",
            "subprocess.Popen", "os.system", "os.popen", "os.execv", "os.execve", "os.spawnv", "commands.getoutput",
        }),
        source_properties=REQUEST_PROPERTIES,
        # A shell argument that went through one of these is quoted for the shell. ``urllib.parse.quote`` is not here:
        # it percent-encodes for a URL and quotes nothing for a shell.
        sanitisers=frozenset({"shlex.quote", "shlex_quote", "pipes.quote"}),
    ),
)


def scan(src: Path, concepts: tuple[Concept, ...] = CONCEPTS) -> dict:
    """Every flow the concepts claim, over every Python file under ``src``."""
    results: list[dict] = []
    scanned: list[str] = []
    bad: list[str] = []
    for path in sorted(src.rglob("*.py")):
        rel = path.relative_to(src)
        if SKIP_DIRS & set(rel.parts) or path.is_symlink() or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        scanned.append(rel.as_posix())
        for concept in concepts:
            try:
                found = reach(text, concept, filename=rel.as_posix())
            except SyntaxError:
                bad.append(rel.as_posix())
                break
            results += [{"check_id": concept.id, "path": rel.as_posix(), "start": r.line, "end": r.line,
                         "function": r.function} for r in found]
    return {"results": results, "scanned": sorted(set(scanned)), "parse_errors": sorted(set(bad))}


def main(src: Path, dest: Path) -> int:
    dest.write_text(json.dumps(scan(src), sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
