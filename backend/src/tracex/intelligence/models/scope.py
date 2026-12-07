"""What a model request may contain: allowed files, under the per-file cap (D7, NFR-007, TEST-012).

The deterministic tools gather evidence and the model judges the cases that need judgment. This module
is the one door between the snapshot and a model request: a prompt is built from ``ModelFile`` objects,
and a ``ModelFile`` can only come from ``read_model_file``, which refuses

* a path that is not in the plan (not in the snapshot, not requested, not source the model may see);
* a file larger than ``model_eligible_file_bytes``, judged on the bytes actually read and not on the size
  the inventory recorded, so a file that grew after the snapshot was taken is still refused;
* a file whose content no longer matches the digest the snapshot recorded;
* anything that resolves outside the snapshot root, a symlink included.

Which languages may pass comes from the ``model_visible`` flag on a language in ``engine/languages.json``. A tree
without that file, or with it before the flag lands, keeps the built-in set in ``MODEL_LANGUAGES``, so a language
never becomes visible to a model by accident.

A refusal is a ``ScopeViolation`` carrying a fixed code. It never carries a path's content, and the
message is the code, so nothing a file contained can reach a log or a report through it.

The code-sharing setting is an input here (``share_code``). No account setting stores it yet (see
``docs/gaps.md``), so the caller supplies it, and ``False`` excludes every file.

Secret-shaped values inside an allowed file are replaced before the text leaves this module. That is a
safety net for known shapes, not a promise that no secret can be present in source the model reads.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import stat
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Final

from tracex.core.limits import Limits, repo_root
from tracex.infrastructure.observability.redaction import redact_shapes
from tracex.intelligence.models.contracts import GenerationRequest, Message
from tracex.modules.code_intelligence.indexer import GENERATED_MARKERS
from tracex.modules.ingestion.snapshot import Snapshot, SnapshotFile

#: The languages the model may read before the language vocabulary says otherwise. Lockfiles, JSON and other data stay
#: with the deterministic tools.
MODEL_LANGUAGES: Final = frozenset({"javascript", "typescript"})

#: Where the language vocabulary lives once the engine folder carries it. A language's ``model_visible`` flag decides
#: whether a model request may contain it; a tree without the file keeps the built-in set above.
LANGUAGES_FILE = Path("engine/languages.json")


@dataclass(frozen=True)
class ModelLanguages:
    """The languages a model may read, read from the vocabulary that says which."""

    allowed: frozenset[str]


class ModelLanguagesUnavailable(RuntimeError):
    """``engine/languages.json`` is present and wrong. The service does not start on a scope it could not read."""


def load_model_languages(root: Path | None = None) -> ModelLanguages:
    """Read which languages a model may see from ``engine/languages.json``.

    A file that is present and wrong raises, the way the families file does: a broken catalogue must stop the service
    rather than leave the built-in set in place and say nothing. A record that is not an object is an error for the same
    reason, instead of being skipped into a file that looks like it has no flags at all.

    A file that records no ``model_visible`` flag yet keeps the built-in set: that is the vocabulary having landed
    before the flag, which is a legitimate state and the safe direction, because it narrows rather than widens what a
    model may read. A tree with no file keeps the built-in set too, until ``engine/languages.json`` ships: it is added by
    the change that carries the flag, and until then every tree is in that state. Once the file ships in both images, a
    missing one becomes an error like a missing families file, and this paragraph goes.
    """
    path = (root or repo_root()) / LANGUAGES_FILE
    if not path.is_file():
        # TEMPORARY, and closed by #248. ``engine/languages.json`` does not exist on this tree yet, so there is nothing
        # that can be missing: #248 adds the file and turns this branch into the same raise the families loader makes,
        # in the commit that makes the absence impossible. Until then this is the one absence path in the loaders that
        # does not fail closed, it is deliberate, and it is not to be read as what the loader intends.
        return ModelLanguages(MODEL_LANGUAGES)
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ModelLanguagesUnavailable(f"{LANGUAGES_FILE}: {exc}") from exc
    languages = doc.get("languages") if isinstance(doc, dict) else None
    if not isinstance(languages, dict) or not languages:
        raise ModelLanguagesUnavailable(f"{LANGUAGES_FILE}: no languages block")
    errors: list[str] = [f"{LANGUAGES_FILE}: {name} is not a record, so its model_visible flag cannot be read"
                         for name, record in sorted(languages.items()) if not isinstance(record, dict)]
    flags = {name: record.get("model_visible") for name, record in languages.items() if isinstance(record, dict)}
    if not any(isinstance(value, bool) for value in flags.values()) and not errors:
        return ModelLanguages(MODEL_LANGUAGES)
    errors += [f"{LANGUAGES_FILE}: {name} records model_visible as {value!r}, which is not a boolean"
               for name, value in sorted(flags.items()) if value is not None and not isinstance(value, bool)]
    if errors:
        raise ModelLanguagesUnavailable("; ".join(errors))
    return ModelLanguages(frozenset(name for name, value in flags.items() if value is True))


MODEL_SCOPE = load_model_languages()

#: Why a file is not in the plan. Fixed strings: they are the vocabulary of coverage and of the tests.
ExclusionReason = str
CODE_SHARING_DISABLED: Final = "code_sharing_disabled"
NOT_REQUESTED: Final = "not_requested"
UNSUPPORTED_LANGUAGE: Final = "unsupported_language"
GENERATED_OR_VENDORED: Final = "generated_or_vendored"
FILE_TOO_LARGE: Final = "file_too_large"

#: Message.content allows 2 MiB of characters. The context is refused before the request model would do it.
MAX_CONTEXT_CHARS: Final = 2_097_152


class ScopeViolation(Exception):  # noqa: N818 - a refusal, named for what it is
    """A model request would have gone beyond its scope. ``code`` is the whole message."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ExcludedFile:
    path: str
    reason: ExclusionReason


@dataclass(frozen=True)
class ModelFilePlan:
    """The files a model request may use, and the reason for each file it may not."""

    eligible: tuple[SnapshotFile, ...]
    excluded: tuple[ExcludedFile, ...]
    max_file_bytes: int

    def by_path(self) -> dict[str, SnapshotFile]:
        return {f.path: f for f in self.eligible}


@dataclass(frozen=True)
class ModelFile:
    """One file's text, ready for a prompt. ``text`` is already redacted and is never shown in a repr."""

    path: str
    digest: str
    size: int
    text: str
    redactions: int

    def __repr__(self) -> str:
        return f"ModelFile(path={self.path!r}, size={self.size}, redactions={self.redactions})"


def plan_model_files(
    files: Iterable[SnapshotFile], limits: Limits, *, share_code: bool, requested: Collection[str] | None = None,
) -> ModelFilePlan:
    """``plan_files`` with the cap taken from the limits."""
    return plan_files(files, limits.model_eligible_file_bytes, share_code=share_code, requested=requested)


def plan_files(
    files: Iterable[SnapshotFile], max_file_bytes: int, *, share_code: bool, requested: Collection[str] | None = None,
) -> ModelFilePlan:
    """Decide, from the inventory alone, which files a model request may use.

    ``requested`` is the set of paths the task is about (the files its evidence points at). ``None`` means
    no narrowing, and an empty set means nothing may be sent. A file is excluded for exactly one reason,
    checked in a fixed order, so the same inventory always gives the same plan.
    """
    cap = max_file_bytes
    wanted = None if requested is None else set(requested)
    eligible: list[SnapshotFile] = []
    excluded: list[ExcludedFile] = []
    for f in sorted(files, key=lambda x: x.path):
        reason: ExclusionReason | None = None
        if not share_code:
            reason = CODE_SHARING_DISABLED
        elif wanted is not None and f.path not in wanted:
            reason = NOT_REQUESTED
        elif f.language not in MODEL_SCOPE.allowed:
            reason = UNSUPPORTED_LANGUAGE
        elif any(m in f.path for m in GENERATED_MARKERS) or f.path.endswith((".min.js", ".d.ts")):
            reason = GENERATED_OR_VENDORED
        elif f.size > cap:
            reason = FILE_TOO_LARGE
        if reason is None:
            eligible.append(f)
        else:
            excluded.append(ExcludedFile(f.path, reason))
    return ModelFilePlan(tuple(eligible), tuple(excluded), cap)


def redact_text(text: str) -> tuple[str, int]:
    """Replace every known secret shape, returning the text and how many values were replaced.

    This is the one redactor (``infrastructure/observability/redaction.py``). A private key is replaced as a block
    and the number of line breaks is kept, so the line numbers of the text do not move.
    """
    return redact_shapes(text)


def line_count(data: bytes) -> int:
    """Lines as the deterministic tools and the evidence gate count them: by ``\\n`` only."""
    return data.count(b"\n") + (0 if not data or data.endswith(b"\n") else 1)


def split_lines(text: str) -> list[str]:
    """Split text into the lines a locator names. Only ``\\n`` ends a line, so this agrees with ``line_count``.

    ``str.splitlines`` also breaks on form feed, the information separators, NEL and the Unicode line and paragraph
    separators, which shifts every locator after one of them against the tools' own line numbers.
    """
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return [ln[:-1] if ln.endswith("\r") else ln for ln in lines]


def _open_beneath(root: Path, parts: tuple[str, ...]) -> int:
    """Open ``parts`` under ``root`` one component at a time, refusing a link at every level.

    Each step opens relative to the directory descriptor of the step before it with ``O_NOFOLLOW``, so there is no
    window between a check and the open in which a component could be swapped for a link (TOCTOU).
    """
    flags_dir = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_CLOEXEC", 0))
    try:
        for part in parts[:-1]:
            try:
                nxt = os.open(part, flags_dir, dir_fd=fd)
            except OSError as exc:
                exc.dir_level = exc.errno in (errno.ELOOP, errno.ENOTDIR)  # type: ignore[attr-defined]
                raise
            os.close(fd)
            fd = nxt
        # O_NONBLOCK keeps a FIFO from blocking the open; the regular-file check follows on the descriptor.
        last = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0), dir_fd=fd)
    finally:
        os.close(fd)
    return last


def read_model_file(snapshot: Snapshot, plan: ModelFilePlan, path: str) -> ModelFile:
    """Read one planned file, checking again at read time everything the plan only assumed."""
    entry = plan.by_path().get(path)
    if entry is None:
        raise ScopeViolation("file_not_allowed")
    pure = PurePosixPath(path)
    if pure.is_absolute() or ".." in pure.parts or "\\" in path or "\0" in path or not pure.parts:
        raise ScopeViolation("path_outside_snapshot")
    try:
        fd = _open_beneath(snapshot.root.resolve(), pure.parts)
    except OSError as exc:
        # A link at any level (ELOOP, or ENOTDIR where a directory was expected) is a way out of the snapshot.
        if getattr(exc, "dir_level", False):
            raise ScopeViolation("path_outside_snapshot") from exc
        raise ScopeViolation("file_unreadable") from exc
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ScopeViolation("file_unreadable")
        # One byte more than the cap: enough to tell "at the cap" from "over it" without reading the rest.
        data = handle.read(plan.max_file_bytes + 1)
    if len(data) > plan.max_file_bytes:
        raise ScopeViolation(FILE_TOO_LARGE)
    if hashlib.sha256(data).hexdigest() != entry.digest:
        raise ScopeViolation("file_changed")
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ScopeViolation("not_utf8") from exc
    redacted, count = redact_text(text)
    return ModelFile(path=path, digest=entry.digest, size=len(data), text=redacted, redactions=count)


def render_files(files: Sequence[ModelFile]) -> str:
    """The text block for a prompt: each file under its snapshot path, in the order given.

    A file's text is fenced with a marker that does not occur in it, so a file cannot close its own block
    and pass the rest of its content off as a later file.
    """
    parts: list[str] = []
    for f in files:
        marker = "-----END-OF-FILE"
        while marker in f.text:
            marker += "-"
        shown = f.path if f.path.isprintable() and "\u2028" not in f.path and "\u2029" not in f.path \
            else f.path.encode("unicode_escape").decode("ascii")
        parts.append(f"-----FILE {shown} sha256:{f.digest}\n{f.text}\n{marker}")
    return "\n".join(parts)


def build_scoped_request(
    *, provider: str, model: str | None, instructions: str, files: Sequence[ModelFile], max_output_tokens: int | None = None,
    timeout_seconds: float | None = None,
) -> GenerationRequest:
    """The only way this module builds a request: a system instruction and the files, nothing else.

    No metadata is attached, so no path or digest rides along outside the rendered text. The total is
    checked here, so an oversize context is a ``ScopeViolation`` and not a validation error that carries
    input.
    """
    if not instructions.strip():
        raise ScopeViolation("instructions_missing")
    body = render_files(files)
    if not body:
        raise ScopeViolation("no_files")
    if len(body) > MAX_CONTEXT_CHARS:
        raise ScopeViolation("context_too_large")
    return GenerationRequest(
        provider=provider, model=model, max_output_tokens=max_output_tokens, timeout_seconds=timeout_seconds,
        messages=(Message(role="system", content=instructions), Message(role="user", content=body)),
    )
