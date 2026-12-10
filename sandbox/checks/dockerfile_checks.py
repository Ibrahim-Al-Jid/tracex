#!/usr/bin/python3
"""TOOL-011 Dockerfile checks. Runs inside the analyzer sandbox: standard library only, reads /work/src.

Checks (each has a capability, fixtures and a weakness record in the repository):
  df.dockerfile.remote-add         an ADD takes its source from a URL, a Git repository or a remote archive

It reads a file named exactly Dockerfile. Nothing is built and nothing is fetched: the instruction text is the whole
input, and a finding names a path, a rule and a line and never a byte of the file's content.

Output: {"results": [{check_id, path, start, end}], "scanned": [paths], "parse_errors": [paths]}.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

DOCKERFILE_NAME = "Dockerfile"
SKIP_DIRS = {"node_modules", ".git"}
REMOTE_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*://")
GIT_SOURCE = re.compile(r"^(git@[^:\s]+:.+|git://.+|ssh://.+)$", re.IGNORECASE)
ARCHIVE_SUFFIXES = (".tar", ".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.bz2", ".tbz2", ".tar.zst", ".zip", ".gz",
                    ".xz", ".bz2", ".zst", ".7z")


def _hit(check_id: str, rel: str, line: int) -> dict:
    return {"check_id": check_id, "path": rel, "start": line, "end": line}


# A Dockerfile is read as instructions rather than lines: a trailing backslash continues the instruction, a line whose
# first non-space character is # is a comment and is dropped (including inside a continuation, where the builder drops
# it too), and the instruction keyword is matched case-insensitively because the builder accepts any case. Nothing is
# executed and no image is built: the text is the whole input.


def _logical_lines(text: str) -> list[tuple[int, str]]:
    """(line the instruction starts on, the instruction with its continuations joined)."""
    out: list[tuple[int, str]] = []
    buffer, start = "", 0
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip()
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not buffer:
            start = number
        if line.endswith("\\"):
            buffer += line[:-1] + " "
            continue
        buffer += line
        out.append((start, buffer))
        buffer = ""
    if buffer.strip():
        out.append((start, buffer))
    return out


def _instructions(text: str) -> list[tuple[int, str, str]]:
    """(line, KEYWORD upper-cased, argument text) for every instruction in the file."""
    out: list[tuple[int, str, str]] = []
    for number, line in _logical_lines(text):
        parts = line.strip().split(None, 1)
        if parts:
            out.append((number, parts[0].upper(), parts[1] if len(parts) > 1 else ""))
    return out


def _tokens(text: str) -> list[str]:
    """Whitespace-separated words, with single and double quotes removed rather than splitting inside them."""
    out: list[str] = []
    current, quote = "", ""
    for char in text:
        if quote:
            if char == quote:
                quote = ""
            else:
                current += char
        elif char in ("'", '"'):
            quote = char
        elif char.isspace():
            if current:
                out.append(current)
                current = ""
        else:
            current += char
    if current:
        out.append(current)
    return out


def _program(token: str) -> str:
    return token.rsplit("/", 1)[-1].lower()


def _remote_source(source: str) -> str | None:
    """'git', 'archive' or 'url' when this ADD source is not a local path, None when it is."""
    if GIT_SOURCE.match(source):
        return "git"
    if REMOTE_SCHEME.match(source):
        return "archive" if source.lower().split("?", 1)[0].endswith(ARCHIVE_SUFFIXES) else "url"
    return None


def check_dockerfile_add(rel: str, text: str) -> list[dict]:
    """One result per ADD instruction that takes a remote source, at the instruction's line.

    Flags are dropped before the sources are read, so ``ADD --chown=... src dst`` reads ``src`` as the source and the
    destination is last. The JSON array form is not read, and a flag's own argument is never mistaken for a source
    because every flag this instruction takes is written ``--name=value`` or is a bare ``--link``.
    """
    out: list[dict] = []
    for number, keyword, arguments in _instructions(text):
        if keyword != "ADD":
            continue
        words = _tokens(arguments)
        while words and words[0].startswith("--"):
            words.pop(0)
        if len(words) < 2:
            continue
        if any(_remote_source(source) for source in words[:-1]):
            out.append(_hit("df.dockerfile.remote-add", rel, number))
    return out


def main(src: Path, dest: Path) -> int:
    results: list[dict] = []
    scanned: list[str] = []
    for path in sorted(src.rglob(DOCKERFILE_NAME)):
        rel = path.relative_to(src)
        if SKIP_DIRS & set(rel.parts) or path.is_symlink() or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        results += check_dockerfile_add(rel.as_posix(), text)
        scanned.append(rel.as_posix())
    dest.write_text(json.dumps({"results": results, "scanned": scanned, "parse_errors": []}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
