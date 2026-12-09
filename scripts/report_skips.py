"""Report every skipped test and why, with a class for each. A report, not a gate: it always exits 0.

    python scripts/report_skips.py [--expect N] [PATH ...]

PATH is a file or a directory, searched to any depth for `*.txt`, which is how the CI artifacts arrive
(`shard-ids-1/skipped.txt`, `shard-ids-2/skipped.txt`, ...). Each file holds the `SKIPPED [n] path:line: reason` lines
that `pytest -rs` prints.

`--expect N` is the number of shard lists the run should have produced. A shard that dies before it uploads leaves no
list, and a report over the lists that did arrive would read as the whole set: with `--expect`, the report says how many
it read out of how many it expected and names the shards that are missing. Without it, the report says the count was not
checked, so a short set is never presented as a complete one.

Why a report and not a gate. `scripts/check_skips.py` is the gate, and it decides by matching the reason against a
hand-written list of tool names (semgrep, osv-scanner, bubblewrap): a skip for a tool the list does not name is counted,
put in the "other" bucket, and the job stays green. That is the failure
`docs/records/ci-failures/2026-12-07-tool-tests-that-never-ran.md` records, and the same record rejects widening the
list by hand, because a hand-written list of tools in the workflow is the shape of the bug. A wider rule has to be
written against the real skip set, so this prints that set: every skip, its file and line, its reason, and a class.

The classes, tested in this order:

* ``credential`` - the reason names a key, a region, a prefix or another value the environment has to be given
  (``API_KEY``, ``credentials``, ``AWS_REGION``, ``SECRET_PREFIX``, ``is not set``, ``TRACEX_TEST_*``, ``TRACEX_LIVE_*``).
* ``platform`` - the reason names the operating system, the kernel, user namespaces, a permission or a host capability.
* ``version`` - the reason names a Python or tool version the environment does not have.
* ``tool`` - the reason names a binary the environment does not have. This class is separate from ``platform`` because a
  missing binary in CI is a broken install rather than a property of the host, and it is separate from
  ``unexplained`` because its cause is stated.
* ``unexplained`` - nothing above matched. The raw reason is printed with it, and it is never folded into a neighbouring
  class: this is the class the report exists for, so a short clean list must not be bought by hiding a long one.

A line that is not a `SKIPPED` line is counted as unparsed and printed too, for the same reason.

The output goes to stdout, and to the job summary as Markdown when `GITHUB_STEP_SUMMARY` is set. Exit 0 always, including
when a path is missing, when a flag is unreadable and when nothing was skipped: this job reports and blocks nothing.
"""

from __future__ import annotations

import os
import re
import sys
from collections import Counter
from pathlib import Path

LINE = re.compile(r"^SKIPPED \[(\d+)\] (\S+?): (.*)$")
SHARD = re.compile(r"shard-ids-(\d+)")

# Order matters: the first class whose pattern matches wins. Credential first, because a reason can name both a key and a
# tool ("TRACEX_TEST_OPENROUTER_API_KEY is not set (also needs semgrep and bubblewrap)") and the key is the thing the
# environment could not supply. scripts/check_skips.py makes the same call in the same order.
CLASSES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("credential", re.compile(r"API_KEY|credentials|AWS_REGION|SECRET_PREFIX|is not set|TRACEX_TEST_|TRACEX_LIVE_|"
                              r"not configured|no key", re.IGNORECASE)),
    ("platform", re.compile(r"sys\.platform|win32|windows|darwin|macos|requires linux|not on linux|posix|"
                            r"user namespace|kernel|requires root|not root|/dev/kvm|capabilit|filesystem", re.IGNORECASE)),
    ("version", re.compile(r"requires python|python 3\.\d|python>|python <|version (is|must)|too old|deprecated|"
                           r"requires [a-z-]+ ?[<>]=? ?\d", re.IGNORECASE)),
    ("tool", re.compile(r"semgrep|osv-scanner|gitleaks|trivy|bubblewrap|bwrap|/tmp/sg|tool root|tool image|binary|"
                        r"not installed|not found", re.IGNORECASE)),
)
ORDER = ("credential", "platform", "version", "tool", "unexplained")


def classify(reason: str) -> str:
    for name, pattern in CLASSES:
        if pattern.search(reason):
            return name
    return "unexplained"


def parse(argv: list[str]) -> tuple[list[str], int | None, list[str]]:
    """The paths, the expected number of shard lists, and a note for anything that could not be read as a flag."""
    paths: list[str] = []
    expected: int | None = None
    notes: list[str] = []
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--expect" or arg.startswith("--expect="):
            if "=" in arg:
                value = arg.split("=", 1)[1]
            elif index + 1 < len(argv):
                index += 1
                value = argv[index]
            else:
                value = ""
            if value.isdigit():
                expected = int(value)
            else:
                notes.append(f"--expect needs a number, got {value!r}: the shard count is not checked")
        else:
            paths.append(arg)
        index += 1
    return paths, expected, notes


def files(paths: list[str]) -> tuple[list[Path], list[str]]:
    """Every file to read, and a line for each path that named none."""
    found: list[Path] = []
    notes: list[str] = []
    for raw in paths:
        path = Path(raw)
        if path.is_dir():
            inside = sorted(path.rglob("*.txt"))
            if not inside:
                notes.append(f"{raw}: a directory with no *.txt anywhere in it, so it holds no skip list")
            found.extend(inside)
        elif path.is_file():
            found.append(path)
        else:
            notes.append(f"{raw}: no such file or directory")
    return found, notes


def shards(found: list[Path]) -> set[int]:
    """Which shard each list belongs to, read from the artifact directory name."""
    seen: set[int] = set()
    for path in found:
        for part in path.parts:
            match = SHARD.fullmatch(part)
            if match is not None:
                seen.add(int(match.group(1)))
    return seen


def lists_line(seen: set[int], expected: int | None) -> str:
    if expected is None:
        return f"{len(seen)} shard list(s), count not checked (no --expect)"
    missing = [number for number in range(1, expected + 1) if number not in seen]
    if missing:
        return f"{len(seen)} of {expected} shard list(s) (missing: {', '.join(str(n) for n in missing)})"
    return f"{len(seen)} of {expected} shard list(s)"


def read(path: Path) -> tuple[list[tuple[int, str, str]], list[str]]:
    """The skips in one file as (count, location, reason), and every line that was not one."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [], [f"{path}: cannot be read ({exc})"]
    skips: list[tuple[int, str, str]] = []
    unparsed: list[str] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        match = LINE.match(line.strip())
        if match is None:
            unparsed.append(line.strip())
            continue
        skips.append((int(match.group(1)), match.group(2), match.group(3)))
    return skips, unparsed


def main(argv: list[str]) -> int:
    paths, expected, notes = parse(argv)
    found, file_notes = files(paths or ["/tmp/ids"])
    notes = notes + file_notes
    skips: list[tuple[str, str]] = []
    unparsed: list[str] = []
    for path in found:
        read_skips, read_unparsed = read(path)
        for count, location, reason in read_skips:
            skips.extend([(location, reason)] * count)
        unparsed.extend(read_unparsed)

    counts: Counter[str] = Counter()
    by_class: dict[str, list[tuple[str, str]]] = {name: [] for name in ORDER}
    for location, reason in skips:
        kind = classify(reason)
        counts[kind] += 1
        by_class[kind].append((location, reason))
    total = sum(counts.values())
    lists = lists_line(shards(found), expected)

    print(lists)
    print(f"read {len(found)} skip file(s); {total} skipped test(s); {len(unparsed)} line(s) that were not SKIPPED lines")
    for note in notes:
        print(f"note: {note}")
    print()
    print(f"{'class':<12}{'skipped':>8}")
    for name in ORDER:
        print(f"{name:<12}{counts.get(name, 0):>8}")
    print(f"{'total':<12}{total:>8}")

    if total == 0:
        print()
        print("no test was skipped in the files that were read.")
    for name in ORDER:
        if not by_class[name]:
            continue
        print()
        print(f"{name}:")
        for location, reason in sorted(by_class[name]):
            print(f"  {location}: {reason}")

    if unparsed:
        print()
        print("not SKIPPED lines, printed rather than dropped:")
        for line in unparsed:
            print(f"  {line}")

    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as handle:
            handle.write("### Skipped tests, by class\n\n")
            handle.write(f"{lists}, {len(found)} skip file(s), {total} skipped test(s), "
                         f"{len(unparsed)} line(s) that were not SKIPPED lines.\n\n")
            handle.write("| Class | Skipped |\n|---|---|\n")
            handle.write(f"| Shard lists | {lists} |\n")
            for name in ORDER:
                handle.write(f"| {name} | {counts.get(name, 0)} |\n")
            handle.write(f"| **total** | **{total}** |\n")
            for note in notes:
                handle.write(f"\n- {note}\n")
            if by_class["unexplained"]:
                handle.write("\n#### Unexplained\n\n")
                for location, reason in sorted(by_class["unexplained"]):
                    handle.write(f"- `{location}`: {reason}\n")
            if unparsed:
                handle.write("\n#### Lines that were not SKIPPED lines\n\n")
                for line in unparsed:
                    handle.write(f"- `{line}`\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
