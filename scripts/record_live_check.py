"""Record the output of a credential-gated live check in the repository.

A live check runs where the credential is, which is not this repository's test run. Its output is the evidence that it
ran, so it belongs in the repository as a file rather than in a conversation::

    python scripts/record_live_check.py --name openrouter-live -- \
        python -m pytest tests/test_model_gateway_live.py -q -rs

The file goes to ``docs/foundation/live-runs/<date>-<name>.md`` and carries the date, the commit the check ran
against, the command, the exit code, how long it took and the output, with anything shaped like a credential removed.
The command's own exit code is returned, so a failing check is recorded and still fails the shell.

Run it from the repository root. The backend's tests expect to be run from ``backend``, so change directory inside the
command rather than here, and pass no environment: the environment is where the key is.
"""

from __future__ import annotations

import argparse
import re
import shlex
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = REPO / "docs" / "foundation" / "live-runs"

#: What a credential looks like in output, and what replaces it. The checks themselves are written not to print one;
#: this is the net under that, because a record is kept for good and a key in it would be a leak with a date on it.
REDACTIONS = (
    (re.compile(r"sk-[A-Za-z0-9_-]{16,}"), "[redacted:openai-key]"),
    (re.compile(r"AIza[0-9A-Za-z_-]{30,}"), "[redacted:google-key]"),
    (re.compile(r"(?:ghp|gho|ghs|ghu)_[A-Za-z0-9]{20,}"), "[redacted:github-token]"),
    (re.compile(r"github_pat_[A-Za-z0-9_]{20,}"), "[redacted:github-token]"),
    (re.compile(r"xox[abprs]-[A-Za-z0-9-]{10,}"), "[redacted:slack-token]"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "[redacted:aws-key-id]"),
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._-]{16,}"), r"\1[redacted]"),
)

NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,40}")


def redact(text: str) -> str:
    """The text with anything shaped like a credential replaced."""
    for pattern, replacement in REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


def commit() -> str:
    """The commit the check ran against, or a plain note when this is not a git checkout."""
    try:
        done = subprocess.run(["git", "-C", str(REPO), "rev-parse", "--short", "HEAD"],
                              capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return "unknown (git is not available)"
    return done.stdout.strip() or "unknown (not a git checkout)"


def record(name: str, command: list[str], *, root: Path | None = None) -> tuple[Path, int]:
    """Run the command, write its record, and return the record's path and the command's exit code."""
    if not NAME.fullmatch(name):
        raise ValueError(f"{name!r} is not a slug: lower-case letters, digits and dashes only")
    if not command:
        raise ValueError("no command to run")
    started = time.monotonic()
    done = subprocess.run(command, capture_output=True, text=True, check=False)
    seconds = time.monotonic() - started
    output = redact((done.stdout or "") + (done.stderr or "")).strip()
    target_root = root or DEFAULT_ROOT
    target_root.mkdir(parents=True, exist_ok=True)
    path = target_root / f"{datetime.now(UTC).strftime('%Y-%m-%d')}-{name}.md"
    path.write_text(
        f"# Live check: {name}\n\n"
        f"- Date: {datetime.now(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')}\n"
        f"- Commit: {commit()}\n"
        f"- Command: `{shlex.join(command)}`\n"
        f"- Exit code: {done.returncode}\n"
        f"- Duration: {seconds:.1f} s\n\n"
        f"## Output\n\n"
        f"```\n{output or '(no output)'}\n```\n",
        encoding="utf-8",
    )
    return path, done.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--name", required=True, help="a slug for the check, such as openrouter-live")
    parser.add_argument("--root", type=Path, default=None, help="where to write the record (default: the repository)")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="the command to run, after --")
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    try:
        path, code = record(args.name, command, root=args.root)
    except ValueError as exc:
        print(f"record_live_check: {exc}", file=sys.stderr)
        return 2
    print(path)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
