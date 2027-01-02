"""A per-project cache of static-analysis tool results (R1.7, F3, ADR-038).

What it caches: the normalised result of one deterministic tool run (Semgrep, OSV-Scanner) on one uploaded archive. Never
a model response, a validation decision, a finding, a risk score or anything that depends on a person or a model
connection: those are recomputed on every run from the cached observations, so the cache can neither carry a model
opt-in across scans nor replay an authorization.

A hit has to return exactly what a fresh run would. The key is therefore a digest over every input that can change the
result, and the inputs are also stored in ``cache_entries.versions`` so an entry says what it was made from:

* the project, so one project never reads another's entry (and the entry is purged with the project);
* the digest of the uploaded archive (source and lockfiles);
* the tool's registered definition (version, argv, profile, binds) and the digest of every check the run can report on:
  the check's record, its rule files by digest and the weakness definition version, so editing one check's rule misses
  only the runs that include that check;
* the knowledge the tool reads: every file under the tool's read-only binds, by digest (the advisory snapshot);
* the ecosystem vocabulary: the lockfile names, formats and dependency directories the planner reads, by digest, so a
  vocabulary edit cannot be answered from a run made under the old one;
* the code that runs and reads the tool: the runner, the tool execution and failure modules, and the normalizers;
* the analyzer limits that decide whether a run succeeds;
* the explicit file targets the run was given;
* a format number, bumped when this module changes what an entry means.

A result is cached only when the tool finished ``ok``. A failure, a timeout and a ``no_targets`` answer are never stored.
Entries expire (``TTL_SECONDS``); an expired entry is a miss and is replaced.
"""

from __future__ import annotations

import hashlib
import json
import logging
from dataclasses import asdict
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, text
from sqlalchemy.exc import IntegrityError

from tracex.core.limits import Limits, repo_root
from tracex.deterministic.catalog import Registry, capability_digest
from tracex.deterministic.dispatch.runner import ToolResult, runner_limits
from tracex.deterministic.vocabulary import VocabularyError, ecosystems
from tracex.infrastructure.storage.checksums import sha256_bytes
from tracex.infrastructure.storage.deletions import drain, enqueue
from tracex.infrastructure.storage.objects import ObjectStore, ObjectStoreError

log = logging.getLogger("tracex.tool_cache")

CACHE_FORMAT = 4
TTL_SECONDS = 7 * 24 * 3600


def _canon(doc: Any) -> bytes:
    return json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()


@lru_cache(maxsize=256)
def _file_digest(path: str, size: int, mtime_ns: int) -> str:  # size and mtime only key the memo, so a changed file is read again
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _tree_digest(root: Path) -> str | None:
    """Digest of every file under ``root`` (path and content). None when it cannot be read: no key, no caching."""
    if not root.exists():
        return None
    files = [root] if root.is_file() else sorted(p for p in root.rglob("*") if p.is_file())
    parts = []
    for p in files:
        st = p.stat()
        parts.append([p.relative_to(root.parent).as_posix(), _file_digest(str(p), st.st_size, st.st_mtime_ns)])
    return sha256_bytes(_canon(parts))


def _code_digest(repo: Path) -> str:
    """The code the analyzers themselves run, which no project archive can tell us about.

    Two roots: the sandbox runner that turns a request into a tool run, and the deterministic package that decides what
    the tool is asked, what its output means and whether the answer may be reused. Recursive on purpose. A one-level glob
    keys the cache on whatever happens to sit at the top of these directories, so a module moved into a subpackage would
    leave the key without anything saying so, and every result cached before the move would still look current. The path
    is in the key as well as the content, because two files can share a name in different subpackages.

    A root that does not exist contributes nothing and says nothing, which is why the test asserts a change under each
    root separately: the rename in this phase is exactly the edit that would leave one of these paths pointing at a
    directory that is gone.
    """
    roots = (repo / "sandbox" / "runner", repo / "backend" / "src" / "tracex" / "deterministic")
    files = sorted(p for root in roots for p in root.rglob("*.py"))
    return sha256_bytes(_canon([[p.relative_to(repo).as_posix(), sha256_bytes(p.read_bytes())] for p in files]))


def inputs(reg: Registry, tool_id: str, *, project_id: Any, artifact_digest: str, limits: Limits,
           targets: list[str] | None, checks: list[str] | None = None,
           repo: Path | None = None) -> dict[str, Any] | None:
    """Every input that can change this tool's result on this archive, or None when one cannot be established."""
    repo = repo or repo_root()
    tool = reg.tools.get(tool_id)
    if tool is None or not tool.get("profile"):
        return None
    try:
        profile = (repo / "sandbox" / "profiles" / f"{tool['profile']}.json").read_bytes()
    except OSError:
        return None  # a missing profile must reach the runner, even if an older entry exists
    # The checks this run can report on: the caller passes the ones its plan selected, and a caller with no plan gets
    # every check that runs on this tool.
    check_ids = sorted(checks) if checks is not None else sorted(
        cid for cid, cap in reg.capabilities.items() if cap["tool_id"] == tool_id)
    knowledge: dict[str, str | None] = {}
    for bind in tool.get("extra_ro_binds", []):
        knowledge[str(bind[0])] = _tree_digest(repo / bind[0])
    if any(v is None for v in knowledge.values()):
        return None
    try:
        vocabulary = ecosystems(repo).digest()
    except VocabularyError:  # no vocabulary, no key: a run is never cached against a vocabulary that could not be read
        return None
    return {
        "format": CACHE_FORMAT, "project_id": str(project_id), "artifact_digest": artifact_digest, "tool_id": tool_id,
        "tool_definition": sha256_bytes(_canon(tool)),
        "checks": {cid: capability_digest(reg, cid, repo) for cid in check_ids},
        "knowledge": knowledge, "vocabularies": {"ecosystems": vocabulary}, "code": _code_digest(repo),
        "limits": runner_limits(limits), "profile_sha256": sha256_bytes(profile),
        "targets": None if targets is None else sha256_bytes(_canon(sorted(targets))),
    }


def key_digest(doc: dict[str, Any]) -> str:
    return sha256_bytes(_canon(doc))


def _object_key(project_id: Any, digest: str) -> str:
    return f"projects/{project_id}/runs/tool-cache/{digest}.json"


def lookup(engine: Engine, store: ObjectStore, project_id: Any, doc: dict[str, Any], now: datetime) -> ToolResult | None:
    """The cached result for these inputs, or None. A stored object that no longer matches its digest is a miss."""
    digest = key_digest(doc)
    with engine.connect() as c:
        row = c.execute(
            text("SELECT output_ref, versions FROM cache_entries WHERE project_id=:p AND key_digest=:k AND expires_at > :n"),
            {"p": project_id, "k": digest, "n": now}).first()
    if row is None:
        return None
    try:
        data = store.get(row.output_ref, row.versions["object_version"])
        if sha256_bytes(data) != row.versions["object_sha256"]:
            return None
        body = json.loads(data)
        # The set of checks the tool reported is stored as a sorted list, because JSON has no set; an entry written
        # before the field existed has none, which is the same "the tool reports nothing per check" it meant then.
        body["checks_seen"] = frozenset(body.get("checks_seen") or [])
        return ToolResult(**body)
    except (ObjectStoreError, KeyError, TypeError, ValueError):
        log.warning("cache entry unreadable, treated as a miss")
        return None


def store_result(engine: Engine, store: ObjectStore, project_id: Any, doc: dict[str, Any], result: ToolResult,
                 now: datetime) -> bool:
    """Keep a finished ``ok`` result. Returns False when nothing was stored (not ok, or the project is gone)."""
    if result.status != "ok":
        return False
    digest = key_digest(doc)
    body = asdict(result)
    body["checks_seen"] = sorted(body["checks_seen"])  # a set is not JSON; the sorted list is the same information
    # The digest of the output before it was scrubbed is written on the tool run's own row and nowhere else (IMP-21), so
    # a cached entry keeps no copy of it: this payload is a second place a value could surface, and a cache hit records
    # no digest rather than one read back out of here.
    body.pop("untruncated_output_digest", None)
    data = _canon(body)
    key = _object_key(project_id, digest)
    stored = store.put(key, data)
    versions = {**doc, "object_version": stored.version, "object_sha256": sha256_bytes(data)}
    try:
        with engine.begin() as c:
            # Serialize writers even for the first insert when there is no row to lock yet.
            # A sweeping worker can still expire the row first. In either order only the old version is queued.
            c.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": key})
            old = c.execute(text("SELECT output_ref, versions->>'object_version' AS version FROM cache_entries "
                                 "WHERE project_id=:p AND key_digest=:k FOR UPDATE"),
                            {"p": project_id, "k": digest}).first()
            if old and old.version:
                enqueue(c, project_id, f"{old.output_ref}@{old.version}", "cache")
            c.execute(
                text("INSERT INTO cache_entries(project_id,key_digest,output_ref,versions,expires_at) "
                     "VALUES (:p,:k,:o,CAST(:v AS jsonb),:e) ON CONFLICT (project_id,key_digest) DO UPDATE "
                     "SET output_ref=EXCLUDED.output_ref, versions=EXCLUDED.versions, expires_at=EXCLUDED.expires_at"),
                {"p": project_id, "k": digest, "o": key, "v": json.dumps(versions),
                 "e": now + timedelta(seconds=TTL_SECONDS)})
    except IntegrityError:  # the project was purged while the tool ran: remove the bytes just written
        store.delete_version(key, stored.version)
        return False
    return True


def sweep_expired(engine: Engine, store: ObjectStore, now: datetime, limit: int = 500) -> int:
    """Delete expired entries and their stored bytes. Idempotent; a bounded batch per pass."""
    with engine.begin() as c:
        rows = c.execute(
            text("DELETE FROM cache_entries WHERE id IN (SELECT id FROM cache_entries WHERE expires_at <= :n "
                 "ORDER BY expires_at LIMIT :l FOR UPDATE SKIP LOCKED) "
                 "RETURNING project_id, output_ref, versions->>'object_version' AS version"), {"n": now, "l": limit}).all()
        for row in rows:
            if row.version:
                enqueue(c, row.project_id, f"{row.output_ref}@{row.version}", "cache")
    drain(engine, store, "cache", limit)
    return len(rows)
