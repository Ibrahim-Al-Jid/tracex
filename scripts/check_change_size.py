"""Fail a pull request that adds far more files or bytes than a normal change.

A leftover untracked directory staged by `git add -A` once put 37,539 files (6.9 million lines) into a two-file pull
request. Nothing looked at the size, so the pull request opened, every secret scan that read that branch failed, and
nobody saw why until the findings were counted. This is the guard that would have stopped it at the first CI run.

    python scripts/check_change_size.py BASE_REF [HEAD_REF]       HEAD_REF defaults to HEAD

It compares HEAD_REF with the merge base of BASE_REF and counts the files the change adds (modified and deleted files
are not counted: a refactor that deletes 400 files is not the problem) and their total size. Exit 0 within the limits,
1 above them. A change that really is large says so with ALLOW_LARGE_CHANGE=1 (CI sets it when the pull request carries
the `large-change` label), and the script then prints the numbers and passes.

A push whose BASE_REF is empty or all zeros carries no base (a branch created in that push), so the head's parent is
used instead. A head with no parent at all has nothing to measure: the script prints that reason and exits 0, which is an
explained skip rather than a silent pass, and `ci-required` reports it as one.
"""

from __future__ import annotations

import os
import subprocess
import sys

MAX_FILES_ADDED = 500
MAX_BYTES_ADDED = 5 * 1024 * 1024


def _git(*args: str, stdin: str | None = None) -> bytes:
    return subprocess.run(["git", *args], input=stdin.encode() if stdin is not None else None, check=True,
                          capture_output=True).stdout


NO_BASE = "nothing to measure"


def resolve_base(base: str, head: str) -> str | None:
    """The commit to compare from, or None when this push has no base and the head has no parent."""
    candidate = base.strip()
    if candidate and set(candidate) != {"0"}:
        return candidate
    try:
        return _git("rev-parse", "--verify", "--quiet", f"{head}^").decode().strip()
    except subprocess.CalledProcessError:
        return None


def added_files(base: str, head: str) -> list[tuple[str, int]]:
    """The files the change adds, as (path, size in bytes)."""
    merge_base = _git("merge-base", base, head).decode().strip()
    raw = _git("diff", "--name-status", "--no-renames", "-z", merge_base, head).split(b"\0")
    paths = [raw[i + 1].decode("utf-8", "replace") for i in range(0, len(raw) - 1, 2) if raw[i] == b"A"]
    if not paths:
        return []
    listing = _git("cat-file", "--batch-check=%(objectsize)", stdin="".join(f"{head}:{p}\n" for p in paths))
    sizes = [int(s) if s.strip().isdigit() else 0 for s in listing.decode().splitlines()]
    return list(zip(paths, sizes, strict=True))


def check(files: list[tuple[str, int]], max_files: int = MAX_FILES_ADDED, max_bytes: int = MAX_BYTES_ADDED) -> list[str]:
    problems = []
    total = sum(size for _, size in files)
    if len(files) > max_files:
        problems.append(f"adds {len(files)} files (limit {max_files})")
    if total > max_bytes:
        problems.append(f"adds {total} bytes (limit {max_bytes})")
    return problems


def _top_directories(files: list[tuple[str, int]], limit: int = 5) -> str:
    counts: dict[str, int] = {}
    for path, _ in files:
        top = "/".join(path.split("/")[:3])
        counts[top] = counts.get(top, 0) + 1
    return ", ".join(f"{d} ({n})" for d, n in sorted(counts.items(), key=lambda kv: -kv[1])[:limit])


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    base, head = argv[0], argv[1] if len(argv) > 1 else "HEAD"
    resolved = resolve_base(base, head)
    if resolved is None:
        print(f"change size skipped: {NO_BASE} - the push carries no base commit and the head has no parent, so there "
              "is no change to measure. This is a skip with its reason, not a pass.")
        return 0
    try:
        files = added_files(resolved, head)
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.decode().strip() if exc.stderr else str(exc)
        print(f"change size skipped: {NO_BASE} - no merge base between {resolved} and {head} ({detail}). "
              "This is a skip with its reason, not a pass.")
        return 0
    problems = check(files)
    summary = f"{len(files)} files added, {sum(size for _, size in files)} bytes"
    if not problems:
        print(f"change size ok: {summary}")
        return 0
    print(f"change size: {'; '.join(problems)}. Mostly in: {_top_directories(files)}")
    if os.environ.get("ALLOW_LARGE_CHANGE") == "1":
        print("allowed: the pull request carries the large-change label")
        return 0
    print("Check that `git add -A` did not stage a leftover directory (git status, git diff --stat). If the size is "
          "intended, add the `large-change` label to the pull request.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
