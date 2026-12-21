"""Report every skipped test and why, with a class for each. A report, not a gate: it exits non-zero only in
required mode, when the local preparation, write or size step fails.

    python scripts/report_skips.py [--expect N] [PATH ...]

PATH is a file or a directory, searched to any depth for `*.txt`, which is how the CI artifacts arrive
(`shard-ids-1/skipped.txt`, `shard-ids-2/skipped.txt`, ...). Each file holds the `SKIPPED [n] path:line: reason` lines
that `pytest -rs` prints.

`--expect N` is the number of shard lists the run should have produced, and `--expect-tool N` is the number of
`tool-e2e` part lists. A shard or a part that dies before it uploads leaves no list, and a report over the lists that did
arrive would read as the whole set: with either flag, the report says how many it read out of how many it expected and
names the ones that are missing. Without it, the report says the count was not checked, so a short set is never
presented as a complete one.

Both kinds are read the same way: a shard's list arrives under `shard-ids-<n>/` and a tool part's under
`tool-skips-<n>/`, which is what names the missing one.

Why a report and not a gate. `scripts/check_skips.py` is the gate, and it asks this module for the class of every reason
rather than keeping a list of its own, so the two cannot read one skip two ways: that is how the gate came to file a
credential skip under "other" while this report called it a credential (`docs/testing/skip-guards.md`). The gate still
fails on a `tool` class and on an `unexplained` one, and this module is where the real set is printed: every skip, its
file and line, its reason, and a class, with anything nothing matches named as unexplained and its text shown rather
than folded into a neighbouring class.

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

The output goes to stdout, and to the job summary as Markdown when `GITHUB_STEP_SUMMARY` is set. The stdout copy is the
complete report and is never truncated. The job summary is bounded to the platform's per-step limit, because a step that
writes more than that has its summary upload aborted while the step and the job still succeed, so a report nobody
received reads as a green run. Over the limit, the summary keeps its counts and is cut, with the number of entries left
out and a pointer to the log.

What this does not do: the upload of the summary to the run is the platform's, and it happens after this step has ended.
This prepares, writes and size-bounds the file, and fails when one of those local steps fails. It cannot promise that the
upload is accepted.

Exit 0 for everything this report is for, including a missing path, an unreadable flag and nothing skipped: it reports
and blocks nothing. `--require-summary` is the one exception, and it is for the workflow rather than for the report:
with it, a local failure is fatal - no `GITHUB_STEP_SUMMARY`, a write that raises, or content still over the limit after
the cut - and the step exits 2. This prepares, writes and bounds the file, and that is all it can answer for. Whether
the run page accepts the summary afterwards is GitHub's decision, not this script's, and a report can still go missing
behind a green run for a reason nothing here can see.
"""

from __future__ import annotations

import os
import re
import sys
from collections import Counter
from pathlib import Path

LINE = re.compile(r"^SKIPPED \[(\d+)\] (\S+?): (.*)$")
SHARD = re.compile(r"shard-ids-(\d+)")
TOOL = re.compile(r"tool-skips-(\d+)")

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

#: The platform's per-step cap on a job summary. A step that writes more has its summary upload aborted and an error
#: annotation created, while the step and the job still succeed, so a report nobody received reads as a green run. The
#: annotation from the run this bound was written for read "$GITHUB_STEP_SUMMARY upload aborted, supports content up to a
#: size of 1024k, got 2499k".
#: https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-commands
SUMMARY_LIMIT_BYTES = 1024 * 1024

#: What the content is actually held to. The gap under the cap is headroom: the notice below is formatted after the cut
#: is decided, the file is opened in append mode, and a step that wrote twice would otherwise land exactly on the limit.
SUMMARY_BUDGET_BYTES = SUMMARY_LIMIT_BYTES - 64 * 1024

#: Appended when the summary had to be cut, so a short summary is never mistaken for a short report.
TRUNCATED = ("\n_{omitted} of these entries are not repeated here: the platform caps a step summary at {limit} bytes "
             "and a longer one is dropped without failing the job. The whole report is in the job log above._\n")


def classify(reason: str) -> str:
    for name, pattern in CLASSES:
        if pattern.search(reason):
            return name
    return "unexplained"


def parse(argv: list[str]) -> tuple[list[str], int | None, int | None, list[str], bool]:
    """The paths, the expected shard and tool counts, a note for anything unreadable as a flag, and whether the
    summary is required."""
    paths: list[str] = []
    expected: int | None = None
    tool_expected: int | None = None
    notes: list[str] = []
    require_summary = False
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--require-summary":
            require_summary = True
        elif arg == "--expect" or arg.startswith("--expect="):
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
        elif arg == "--expect-tool" or arg.startswith("--expect-tool="):
            if "=" in arg:
                value = arg.split("=", 1)[1]
            elif index + 1 < len(argv):
                index += 1
                value = argv[index]
            else:
                value = ""
            if value.isdigit():
                tool_expected = int(value)
            else:
                notes.append(f"--expect-tool needs a number, got {value!r}: the tool count is not checked")
        else:
            paths.append(arg)
        index += 1
    return paths, expected, tool_expected, notes, require_summary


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
    return _numbered(found, SHARD)


def tool_parts(found: list[Path]) -> set[int]:
    """Which `tool-e2e` part each list belongs to, read from the artifact directory name."""
    return _numbered(found, TOOL)


def _numbered(found: list[Path], pattern: re.Pattern[str]) -> set[int]:
    seen: set[int] = set()
    for path in found:
        for part in path.parts:
            match = pattern.fullmatch(part)
            if match is not None:
                seen.add(int(match.group(1)))
    return seen


def _lists_line(seen: set[int], expected: int | None, noun: str, label: str = "") -> str:
    if expected is None:
        return f"{len(seen)} {noun}(s), count not checked (no --expect{'-tool' if label else ''})"
    missing = [number for number in range(1, expected + 1) if number not in seen]
    if missing:
        named = ", ".join(f"{label} {number}" if label else str(number) for number in missing)
        return f"{len(seen)} of {expected} {noun}(s) (missing: {named})"
    return f"{len(seen)} of {expected} {noun}(s)"


def lists_line(seen: set[int], expected: int | None, tools: set[int] | None = None,
               tool_expected: int | None = None) -> str:
    """How many shard and tool lists were read, out of how many the run should have produced.

    The tool lists are mentioned only when the caller says how many to expect or one arrived, so a run that reads the
    shards alone says what it always said.
    """
    line = _lists_line(seen, expected, "shard list")
    tools = tools or set()
    if tool_expected is not None or tools:
        line += "; " + _lists_line(tools, tool_expected, "tool list", label="tool part")
    return line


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


def summary_text(lists: str, found: list[Path], total: int, unparsed: list[str], counts: Counter[str],
                 by_class: dict[str, list[tuple[str, str]]], notes: list[str],
                 budget: int = SUMMARY_BUDGET_BYTES) -> str:
    """The job summary as Markdown, bounded to the platform's per-step limit.

    The counts always survive, because they are the part a person reads first. What gets cut is the per-entry detail, and
    the cut is stated with how many entries were left out and where the whole report is. A summary that simply stops is
    the defect this bound exists to prevent, so the cut is never silent.
    """
    kept = ["### Skipped tests, by class", "",
            (f"{lists}, {len(found)} skip file(s), {total} skipped test(s), "
             f"{len(unparsed)} line(s) that were not SKIPPED lines."), "",
            "| Class | Skipped |", "|---|---|", f"| Skip lists | {lists} |"]
    kept.extend(f"| {name} | {counts.get(name, 0)} |" for name in ORDER)
    kept.append(f"| **total** | **{total}** |")
    kept.extend(f"\n- {note}\n" for note in notes)

    blocks: list[tuple[str, list[str]]] = []
    if by_class["unexplained"]:
        blocks.append(("#### Unexplained", [f"- `{where}`: {reason}"
                                            for where, reason in sorted(by_class["unexplained"])]))
    if unparsed:
        blocks.append(("#### Lines that were not SKIPPED lines", [f"- `{line}`" for line in unparsed]))

    used = len("\n".join(kept).encode("utf-8"))
    reserve = len(TRUNCATED.format(omitted=10 ** 6, limit=SUMMARY_LIMIT_BYTES).encode("utf-8")) + 2
    omitted = 0
    for title, lines in blocks:
        heading = f"\n{title}\n"
        if used + len(heading.encode("utf-8")) >= budget - reserve:
            omitted += len(lines)
            continue
        kept.append(heading)
        used += len(heading.encode("utf-8"))
        written = 0
        for line in lines:
            cost = len((line + "\n").encode("utf-8"))
            if used + cost >= budget - reserve:
                break
            kept.append(line)
            used += cost
            written += 1
        omitted += len(lines) - written
    if omitted:
        kept.append(TRUNCATED.format(omitted=omitted, limit=SUMMARY_LIMIT_BYTES))
    return "\n".join(kept) + "\n"


def main(argv: list[str]) -> int:
    paths, expected, tool_expected, notes, require_summary = parse(argv)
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
    lists = lists_line(shards(found), expected, tool_parts(found), tool_expected)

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
    if require_summary and not summary:
        print("error: --require-summary was given and GITHUB_STEP_SUMMARY is not set, so the report has nowhere to go",
              file=sys.stderr)
        return 2
    if summary:
        try:
            with open(summary, "a", encoding="utf-8") as handle:
                handle.write(summary_text(lists, found, total, unparsed, counts, by_class, notes))
        except OSError as exc:
            print(f"error: the job summary could not be written to {summary}: {exc}", file=sys.stderr)
            return 2
        # The bound above should make this unreachable; it is checked anyway, because the failure it guards against is
        # one the platform reports without failing the job, and a future edit to the bound should not be able to bring
        # it back silently.
        size = Path(summary).stat().st_size
        if size > SUMMARY_LIMIT_BYTES:
            print(f"error: the job summary is {size} bytes and the platform's limit is {SUMMARY_LIMIT_BYTES}, so it "
                  f"would be dropped without failing this job", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
