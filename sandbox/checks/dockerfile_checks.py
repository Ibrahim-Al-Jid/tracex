#!/usr/bin/python3
"""TOOL-011 Dockerfile checks. Runs inside the analyzer sandbox: standard library only, reads /work/src.

Checks (each has a capability, fixtures and a weakness record in the repository):
  df.dockerfile.remote-add         an ADD takes its source from a URL, a Git repository or a remote archive
  df.dockerfile.fetch-and-execute  a RUN downloads something and runs it in the same instruction

Both read a file named exactly Dockerfile. Nothing is built and nothing is fetched: the instruction text is the whole
input, and a finding names a path, a rule and a line and never a byte of the file's content.

Output: {"results": [{check_id, path, start, end}], "scanned": [paths], "parse_errors": [paths]}.
"""
from __future__ import annotations

import json
import posixpath
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

DOCKERFILE_NAME = "Dockerfile"
SKIP_DIRS = {"node_modules", ".git"}
DOWNLOADERS = {"curl", "wget"}
INTERPRETERS = {"sh", "bash", "dash", "zsh", "ash", "ksh", "python", "python2", "python3", "node", "nodejs",
                "perl", "ruby", "php"}
CHECKSUM_TOOLS = {"sha256sum", "sha1sum", "sha512sum", "md5sum", "shasum", "openssl"}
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


def _split_shell(command: str) -> list[tuple[str, str]]:
    """(operator before it, command) pairs, split on &&, ||, | and ; outside quotes and subshells."""
    segments: list[tuple[str, str]] = []
    operator, current, quote, depth, index = "", "", "", 0, 0
    while index < len(command):
        char = command[index]
        if quote:
            current += char
            if char == quote:
                quote = ""
            index += 1
            continue
        if char in ("'", '"'):
            quote = char
            current += char
            index += 1
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        elif depth == 0:
            pair = command[index:index + 2]
            if pair in ("&&", "||"):
                segments.append((operator, current.strip()))
                operator, current = pair, ""
                index += 2
                continue
            if char in ("|", ";"):
                segments.append((operator, current.strip()))
                operator, current = char, ""
                index += 1
                continue
        current += char
        index += 1
    segments.append((operator, current.strip()))
    return [(op, cmd) for op, cmd in segments if cmd]


def _substitutions(command: str) -> list[str]:
    """The bodies of every command substitution ``$(...)`` and every process substitution ``<(...)`` in a command."""
    bodies: list[str] = []
    index = 0
    while index < len(command):
        found = [(command.find(marker, index), len(marker)) for marker in ("$(", "<(")]
        found = [(at, size) for at, size in found if at >= 0]
        if not found:
            return bodies
        start, size = min(found)
        depth, position = 1, start + size
        while position < len(command) and depth:
            if command[position] == "(":
                depth += 1
            elif command[position] == ")":
                depth -= 1
            position += 1
        bodies.append(command[start + size:position - 1])
        index = position
    return bodies


def _file_key(path: str) -> str:
    """The name two paths share when they name one file: a bare name and ./name are the same file."""
    return posixpath.normpath(path)


def _remote_name(url: str) -> str:
    """The file curl -O writes for this URL: the last segment of its path, empty when the path names no file."""
    return posixpath.basename(urlsplit(url).path)


def _download(command: str) -> tuple[str, set[str]] | None:
    """(url, files) for a curl or wget in this command, or None. An empty file set means the body goes to stdout.

    The files are the destinations the downloader itself writes, resolved the way it resolves them: a short option
    cluster carries its own value (``-fsSLo out.sh``, ``-qO-``), and curl's ``-O`` names each file after the basename of
    the URL it was given rather than writing the body to stdout.
    """
    words = _tokens(command)
    while words and "=" in words[0] and not words[0].startswith("-"):
        words.pop(0)  # an inline environment assignment in front of the program
    if not words or _program(words[0]) not in DOWNLOADERS:
        return None
    program = _program(words[0])
    urls = [word for word in words[1:] if REMOTE_SCHEME.match(word)]
    if not urls:
        return None
    remote_name = False
    destination: str | None = None
    for position, word in enumerate(words[1:], 1):
        following = words[position + 1] if position + 1 < len(words) else ""
        if program == "curl":
            if word.startswith("--"):
                name, _, value = word.partition("=")
                if name == "--output":
                    destination = value or following or None
                elif name == "--remote-name":
                    remote_name = True
            elif word.startswith("-") and len(word) > 1:
                cluster = word[1:]
                if "o" in cluster:
                    destination = cluster.split("o", 1)[1] or following or None
                if "O" in cluster:
                    remote_name = True
        else:
            if word.startswith("--"):
                name, _, value = word.partition("=")
                if name == "--output-document":
                    document = value or following
                    destination = None if document == "-" else (document or None)
            elif word.startswith("-") and len(word) > 1:
                cluster = word[1:]
                if "O" in cluster:
                    document = cluster.split("O", 1)[1] or following
                    destination = None if document == "-" else (document or None)
    if remote_name:
        files = {_file_key(_remote_name(url)) for url in urls} - {""}
        return urls[0], files
    if destination:
        return urls[0], {_file_key(destination)}
    return urls[0], set()


def _interprets(command: str) -> bool:
    """Whether this command hands text to a shell or another interpreter."""
    words = _tokens(command)
    return bool(words) and _program(words[0]) in INTERPRETERS


# An interpreter flag whose value is text to run rather than a file to run.
_TEXT_FLAGS = {"-c", "-e", "-E", "-m", "-r", "-p"}


def _executed_file(command: str) -> str | None:
    """The file this command runs: the program itself when it is a path, or an interpreter's script argument.

    A script argument is a file whether it is named by an absolute path, by a relative one or by a bare name, because a
    shell given ``i.sh`` runs the ``i.sh`` in the working directory exactly as it runs ``./i.sh``.
    """
    words = _tokens(command)
    if not words:
        return None
    program = words[0]
    if program.startswith(("/", "./", "../")):
        return program
    if _program(program) in INTERPRETERS:
        expects_text = False
        for word in words[1:]:
            if expects_text:
                expects_text = False
                continue
            if word.startswith("-"):
                expects_text = word in _TEXT_FLAGS
                continue
            return word
    return None


def _checksum_check(command: str, piped: str) -> set[str]:
    """The files a checksum verification in this command covers."""
    words = _tokens(command)
    if not words:
        return set()
    program = _program(words[0])
    verifies = any(word in ("-c", "--check") for word in words[1:])
    if program == "openssl":
        verifies = "dgst" in [word.lower() for word in words[1:]] and any(word.startswith("-") for word in words[1:])
    if program not in CHECKSUM_TOOLS or not verifies:
        return set()
    covered = {word for word in words[1:] if word.startswith(("/", "./"))}
    if not covered:
        # ``echo "<hex>  /tmp/x" | sha256sum -c -``: the file is named inside the text piped in, in the checksum-file
        # format, so the path is taken out of the line rather than out of a word that has to start with it.
        covered = set(re.findall(r"(?<![\w./-])(\.{0,2}/[\w./-]+)", piped))
    return covered


def check_dockerfile_run(rel: str, text: str) -> list[dict]:
    """One result per RUN instruction that downloads something and runs it, at the instruction's line.

    Three shapes are read: a download piped into a shell or another interpreter, a download inside a command or process
    substitution handed to an interpreter, and a download to a file that the same instruction then runs, matched by
    name however the downloader wrote it and however the run names it. A checksum
    verification of that file, in the same chain and before the execution, gates it: the execution is not reported.
    """
    out: list[dict] = []
    for number, keyword, arguments in _instructions(text):
        if keyword != "RUN":
            continue
        segments = _split_shell(arguments)
        executed = False
        downloaded: set[str] = set()
        verified: set[str] = set()
        for position, (_operator, command) in enumerate(segments):
            previous = segments[position - 1][1] if position else ""
            download = _download(command)
            if download is not None:
                _url, files = download
                piped_on = position + 1 < len(segments) and segments[position + 1][0] == "|"
                if not files and piped_on and _interprets(segments[position + 1][1]):
                    executed = True
                else:
                    downloaded |= files
            if _interprets(command) and any(_download(body) is not None for body in _substitutions(command)):
                executed = True
            verified |= {_file_key(path) for path in _checksum_check(command, previous)}
            runs = _executed_file(command)
            if runs and _file_key(runs) in downloaded and _file_key(runs) not in verified:
                executed = True
        if executed:
            out.append(_hit("df.dockerfile.fetch-and-execute", rel, number))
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
        results += check_dockerfile_run(rel.as_posix(), text)
        scanned.append(rel.as_posix())
    dest.write_text(json.dumps({"results": results, "scanned": scanned, "parse_errors": []}, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
