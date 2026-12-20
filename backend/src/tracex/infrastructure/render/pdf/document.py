"""The document the report becomes: the stored body turned into lines, tables and sections.

The input is the report body the run published and nothing else: no finding, coverage or project row is read here, so the
paper and the JSON export cannot say different things about the same scan. That also decides what happens to an older
report: a body written before the run recorded names carries no name fields, and this module prints the identifier it
does have and says the name was not recorded at scan time. It never looks a name up, because a lookup would show today's
database on a page that is meant to be a record of last week's scan.

Nothing here knows what a page is: it builds a `Document` and the page half in `page.py` lays it out. That is the split
this module exists for - the content rules change when the report changes, the layout changes when the paper does, and
neither has to be read to change the other. The constants below are shared because they are the one vocabulary both halves
speak: a point size or a margin is a fact about the paper that the content half needs when it decides how much of a code
block fits.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Final

from tracex.infrastructure.render.pdf.typeface import stack

PAGE_WIDTH: Final = 595.0
PAGE_HEIGHT: Final = 842.0
MARGIN: Final = 48.0
CONTENT_WIDTH: Final = PAGE_WIDTH - 2 * MARGIN
BOTTOM: Final = 56.0

# The two constants that used to sit here were the defect UNC-11 named: half an em per character for prose and a flat
# six tenths for code, used to decide where a line had to break. Both are gone. A width now comes from the font file the
# text is set in (``typeface``), including the width of one cell of the gutter below, so a line breaks where the faces
# say it has to rather than where an average said it would.

#: Code is set a little smaller than prose so a full line of it fits the column without a wrap nobody needs.
CODE_SIZE: Final = 8.0

#: What marks a line the finding is about, in the gutter beside its number.
GUTTER_MARK: Final = ">"

#: The one state a stored block can carry, and the words the page prints for it. A block is kept at publish time only
#: when its bytes still hash to the digest the scan recorded for that file, so this is the only value this renderer can
#: honestly print; a block that says anything else is not printed at all, because the page has no words for it that
#: would not be a claim the body does not support.
VERIFIED_BLOCK: Final = "digest_verified"
VERIFIED_WORDS: Final = "digest-verified against the scan"

NOT_RECORDED: Final = "not recorded at scan time"

#: The first report schema in which publish guarantees a limitation line for every check that did not run.
REPORT_SCHEMA_WITH_REASONS: Final = "report-2"


def _schema_version(body: dict[str, Any]) -> int | None:
    """The number a body's schema carries, or None when it names none this renderer can order."""
    schema = str(body.get("schema_version") or "")
    try:
        return int(schema.rsplit("-", 1)[1])
    except (IndexError, ValueError):
        return None


#: What the renderer does with the reason guarantee for one body.
ENFORCE: Final = "enforce"   # report-2 and later: a body that breaks it does not render
DEGRADE: Final = "degrade"   # schema unreadable: render, and say on the page that it cannot be confirmed
SKIP: Final = "skip"         # report-0 or report-1: predates the guarantee, renders as it is


def _reason_guarantee(body: dict[str, Any]) -> str:
    """How the reason guarantee applies to this body: enforced, degraded to a visible statement, or skipped.

    It is enforced for report-2 and later. A body that says it is report-0 or report-1 predates the guarantee and
    renders as it is. A body that does not say which schema it is does not get to claim it predates anything, so the
    guarantee still applies to it; but it degrades to a statement on the page rather than an exception, because a
    historical report nobody can open is worse than one that says what it cannot confirm.
    """
    version = _schema_version(body)
    minimum = _schema_version({"schema_version": REPORT_SCHEMA_WITH_REASONS}) or 0
    if version is None:
        return DEGRADE
    return ENFORCE if version >= minimum else SKIP

#: Where the per-check detail lives, said once at the end: the paper carries the verdict, not the reference table.
CLOSING_LINE: Final = "Every check is listed in the app, with why it failed, was skipped or did not apply."



@dataclass(frozen=True)
class Line:
    text: str
    size: float = 9.0
    bold: bool = False
    #: Points to move the line right, so a limitation's detail reads as belonging under its lead line.
    indent: float = 0.0
    #: A numbered limitation reads as one thought, so it moves to the next page whole rather than splitting at a break.
    keep_together: bool = False
    #: Set in Courier. A code line is monospaced so its columns line up with the gutter beside it and with each other.
    mono: bool = False
    #: What the gutter prints beside a code line: the line's number in the file, and a mark on the lines the finding is
    #: about. Drawn once, beside the first piece, so a wrapped line does not look like a second line of the file.
    gutter: str = ""
    #: Lines that share a block number are one element and move to the next page together. A code block is taller than
    #: one line, so keep_together on a line cannot hold it: the layout measures the run and places it whole.
    block: int | None = None


@dataclass(frozen=True)
class Table:
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    widths: tuple[float, ...]

    def __post_init__(self) -> None:
        if len(self.columns) != len(self.widths):
            raise ValueError("every column needs a width")
        if any(len(row) != len(self.columns) for row in self.rows):
            raise ValueError("every row needs one cell per column")


@dataclass(frozen=True)
class Section:
    title: str
    lines: tuple[Line, ...] = ()
    tables: tuple[Table, ...] = ()


@dataclass(frozen=True)
class Document:
    title: str
    header: tuple[Line, ...]
    sections: tuple[Section, ...]
    footer_left: str
    #: What pages after the first say at the top: the report is identifiable without repeating the whole title block.
    running_header: str = ""


# --- the document, built from the body only


def _name(block: Any, key: str, what: str, identifier: str | None) -> str:
    """A recorded name, or the identifier plus the words that say the name was not recorded.

    A body written before the run recorded names may not even carry the identifier: the project id was never in the
    body, only the scan. Then the line says the name was not recorded and nothing else, rather than borrowing an
    identifier the scan did not record.
    """
    value = block.get(key) if isinstance(block, dict) else None
    if isinstance(value, str) and value.strip():
        return value.strip()
    return f"{identifier} ({what} {NOT_RECORDED})" if identifier else f"{what} {NOT_RECORDED}"


def _counts(findings: list[dict[str, Any]], key: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for finding in findings:
        value = str(finding.get(key) or "unknown")
        out[value] = out.get(value, 0) + 1
    return dict(sorted(out.items()))


def _location(locator: dict[str, Any]) -> str:
    path = str(locator.get("path") or "?")
    if "package" in locator:
        package = f"{locator.get('package')}@{locator.get('version')}"
        advisory = locator.get("advisory_id")
        return f"{path}: {package}" + (f" ({advisory})" if advisory else "")
    if "start_line" in locator:
        end = locator.get("end_line")
        return f"{path}:{locator['start_line']}" + (f"-{end}" if end and end != locator["start_line"] else "")
    return path


#: Worst first, so the summary line can name the highest severity a run produced.
_SEVERITY_RANK: Final = {"critical": 5, "high": 4, "medium": 3, "low": 2, "info": 1, "none": 0}


def _finding_ref(finding: dict[str, Any]) -> str:
    return str(finding.get("finding_id") or "")[:8]


#: The priority vocabulary, worst first by number. Anything else sorts after every P-number rather than before one.
_PRIORITY: Final = re.compile(r"^P(\d+)$")


def _priority_rank(priority: str) -> int:
    match = _PRIORITY.match(priority)
    return int(match.group(1)) if match else 99


def _reading_order(finding: dict[str, Any]) -> tuple[int, int, str, int]:
    """Where one finding belongs in the report: worst severity, then priority, then the place in the file.

    The body orders findings by weakness id, which is a stable identity and not an order a reader wants: a low finding
    in WK-001 came before a critical one in WK-002. This is the order the table's caption has always claimed (ERR-21),
    and the detail sections and the verdict read in it too, so the page never shows one finding first and another
    worst.
    """
    locator = finding.get("locator") or {}
    severity = _SEVERITY_RANK.get(str(finding.get("severity") or ""), -1)
    return (-severity, _priority_rank(str(finding.get("priority") or "")),
            str(locator.get("path") or ""), int(locator.get("start_line") or 0))


def _reading_order_findings(findings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(findings, key=_reading_order)


def _weakness_label(finding: dict[str, Any]) -> str:
    identifier = str(finding.get("weakness_id") or "unknown")
    name = finding.get("weakness_name")
    if isinstance(name, str) and name.strip():
        return f"{identifier} {name.strip()}"
    return f"{identifier} (weakness name {NOT_RECORDED})"


def _validation_words(finding: dict[str, Any]) -> str:
    validation = finding.get("validation") or {}
    level = validation.get("evidence_level") or "?"
    method = validation.get("method") or "?"
    policy = validation.get("policy_version") or "?"
    words = f"{level} by {method} (policy {policy})"
    contradictions = validation.get("contradictions") or []
    if contradictions:
        words += "; contradictions: " + "; ".join(str(c) for c in contradictions)
    return words


def _findings_table(findings: list[dict[str, Any]]) -> Table | None:
    if not findings:
        return None
    rows = tuple(
        (_finding_ref(f), str(f.get("weakness_id") or ""), str(f.get("severity") or ""),
         str(f.get("confidence") or ""), str(f.get("priority") or ""), str(f.get("validation_state") or ""),
         str(f.get("lifecycle") or ""), _location(f.get("locator") or {}))
        for f in findings
    )
    return Table(("Ref", "Weakness", "Severity", "Confidence", "Priority", "Validation", "Change", "Location"),
                 rows, (52.0, 58.0, 50.0, 58.0, 46.0, 66.0, 52.0, 117.0))


def _did_not_run(counts: dict[str, Any]) -> tuple[str, tuple[str, ...]]:
    """The words for the checks that did not run, and the states they name, so the counts line does not repeat them."""
    failed = int(counts.get("failed", 0) or 0)
    skipped = int(counts.get("skipped", 0) or 0)
    parts: list[str] = []
    named: list[str] = []
    if failed:
        parts.append(f"{failed} check{'s' if failed != 1 else ''} failed")
        named.append("failed")
    if skipped:
        # The noun is spelled out only when no failed clause came first: "2 checks failed and 1 was skipped" carries its
        # subject from the clause before it, and "and 3 were skipped" after a finding has nothing to attach to.
        subject = f"{skipped} check{'s' if skipped != 1 else ''}" if not failed else str(skipped)
        parts.append(f"{subject} {'was' if skipped == 1 else 'were'} skipped")
        named.append("skipped")
    return " and ".join(parts), tuple(named)


def _summary_line(body: dict[str, Any], findings: list[dict[str, Any]]) -> tuple[Line, tuple[str, ...]]:
    """One plain sentence, and a run that did not finish says so first.

    A partial run must not read as a clean one. A reader skimming the verdict would take "no findings" as the whole
    answer while checks never ran, so the incompleteness leads, the finding follows, and the states the sentence names
    are returned so the counts line below does not say them a second time. A completed run with no findings gets the
    plain line, because there is nothing to warn about.
    """
    counts = (body.get("coverage") or {}).get("counts") or {}
    if findings:
        worst = max((str(f.get("severity") or "") for f in findings), key=lambda word: _SEVERITY_RANK.get(word, -1),
                    default="")
        # The first finding in the report's own order, which is the worst one: the sentence points a reader at the place
        # to look first, and that is not whichever row the body happened to list first (ERR-21).
        where = _location(_reading_order_findings(findings)[0].get("locator") or {})
        noun = "finding" if len(findings) == 1 else "findings"
        about = f"{len(findings)} {noun}, worst severity {worst or 'unknown'}, first in {where}"
    else:
        about = "no findings"
    if str(body.get("status") or "") == "completed":
        if not findings:
            # A clean report is the one most likely to be forwarded, and "No findings" alone cannot tell twelve checks
            # that passed from nothing having run at all. The count is the body's, printed when it carries one.
            executed = _executed_count(body)
            if executed:
                return Line(f"No findings in {executed} check{'s' if executed != 1 else ''}.", size=10.0, bold=True), ()
            return Line("No findings.", size=10.0, bold=True), ()
        return Line(f"{about}.", size=10.0, bold=True), ()
    did_not_run, named = _did_not_run(counts)
    joiner = "and" if findings else "but"
    return Line(f"Incomplete: {about}, {joiner} {did_not_run or 'the scan did not finish'}.", size=10.0, bold=True), named


def _exclusion_line(body: dict[str, Any]) -> Line | None:
    """One line, only when something was excluded, so a reader knows the review did not cover everything."""
    exclusions = body.get("exclusions") or []
    if not exclusions:
        return None
    paths = [str(e.get("path") or e.get("target") or "?") for e in exclusions]
    shown = ", ".join(paths[:3])
    more = f" and {len(paths) - 3} more" if len(paths) > 3 else ""
    noun = "path was" if len(paths) == 1 else "paths were"
    return Line(f"{len(paths)} {noun} excluded from this run: {shown}{more}.")


def _checks_line(counts: dict[str, Any], named: tuple[str, ...]) -> Line | None:
    """What the checks line says, or nothing when the sentence above already said all of it.

    A state the sentence named is not repeated, and a state with no checks is not printed. When exactly one state is
    left it becomes a sentence rather than a label, and it says "the other" only when there is something above it to be
    other than: a label with a single count reads like a fragment, and "the other" with nothing named reads like a
    mistake. Two or more states keep the label, because a list of counts is what a reader compares between runs.
    """
    states = [(word, int(counts.get(key, 0) or 0))
              for word, key in (("failed", "failed"), ("skipped", "skipped"), ("not applicable", "not_applicable"))
              if word not in named and int(counts.get(key, 0) or 0)]
    if not states:
        return None
    if len(states) > 1:
        return Line("Checks: " + ", ".join(f"{count} {word}" for word, count in states))
    word, count = states[0]
    noun = "check" if count == 1 else "checks"
    lead = "The other " if named else ""
    if word == "not applicable":
        return Line(f"{lead}{count} {noun} did not apply to this source.")
    if word == "failed":
        return Line(f"{lead}{count} {noun} failed.")
    return Line(f"{lead}{count} {noun} {'was' if count == 1 else 'were'} skipped.")


def _executed_count(body: dict[str, Any]) -> int | None:
    """How many checks the body says ran, or None when it does not say.

    The number is read from the body's own coverage counts and never derived from anything else on the page: a clean
    report that counted checks itself would be inventing the one number it has to be able to defend. None is the answer
    for a body that carries no count, and the line then says only what it can.
    """
    counts = (body.get("coverage") or {}).get("counts") or {}
    value = counts.get("executed") if isinstance(counts, dict) else None
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return None
    try:
        return int(value)
    except ValueError:
        return None


def _verdict_lines(body: dict[str, Any], findings: list[dict[str, Any]],
                   named: tuple[str, ...] = ()) -> tuple[Line, ...]:
    """The counts a reader needs and nothing they already read in the sentence above.

    Findings and validation share one line, and only when there are findings: with none, the sentence above has already
    said so and a count of zero would repeat it. The check states follow, minus any state the sentence above named, and
    a single state becomes a sentence of its own.
    """
    counts = (body.get("coverage") or {}).get("counts") or {}
    checks = _checks_line(counts, named)
    tail: tuple[Line, ...] = (checks,) if checks is not None else ()
    if not findings:
        return tail
    severity_words = ", ".join(f"{k} {v}" for k, v in _counts(findings, "severity").items()) or "none"
    validation_words = ", ".join(f"{k} {v}" for k, v in _counts(findings, "validation_state").items()) or "none"
    return (Line(f"Findings: {len(findings)} ({severity_words}); validation: {validation_words}"), *tail)


def _slug(text: str) -> str:
    """A file-name slug: lowercase ASCII, every run of other characters becomes one hyphen.

    Empty when the text has nothing a Latin slug keeps - which is what a project named in Arabic, Greek, Cyrillic or CJK
    reaches. The caller then uses the identifier it has, and ``utf8_name`` spells the name itself in the second half of
    the header.
    """
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


#: What a saved file cannot carry on the platforms it is saved on, plus the control characters.
_UNSAFE_IN_NAME: Final = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')


def _saveable(text: str) -> str:
    """A name kept as written and made safe to save: separators and control characters out, length bounded."""
    return _UNSAFE_IN_NAME.sub("", text).strip().strip(".")[:80]


def _day(body: dict[str, Any]) -> str:
    generated = str(body.get("generated_at") or "")
    return generated[:10] if len(generated) >= 10 and generated[4] == "-" else "undated"


def _suffix(ordinal: int) -> str:
    return "" if ordinal <= 1 else f"-{ordinal}"


def file_name(body: dict[str, Any], ordinal: int) -> str:
    """The ASCII name a downloaded report gets: project, day, and its number when it is not the first of that day.

    The slug comes from the body, so a download names what that run recorded rather than what the registry says today.
    A project name a Latin slug keeps nothing of - the Arabic case - falls through to the asset identifier and then to
    the scan id, rather than to the word "report": the file still says which scan it is, and ``utf8_name`` carries the
    name itself for the clients that read it. A body that records none of the three is "report", because a name is
    never borrowed from a lookup.
    """
    project = body.get("project") or {}
    asset = body.get("asset") or {}
    name = project.get("name") if isinstance(project, dict) else None
    identifier = asset.get("identifier") if isinstance(asset, dict) else None
    slug = ""
    for candidate in (name, identifier, body.get("scan_id")):
        if isinstance(candidate, str) and candidate.strip():
            slug = _slug(candidate)
            if slug:
                break
    return f"TraceX-{slug or 'report'}-{_day(body)}{_suffix(ordinal)}.pdf"


def utf8_name(body: dict[str, Any], ordinal: int) -> str | None:
    """The same name in the project's own characters, for the ``filename*`` half of the download header.

    None when the body records no project name, and when the name is ASCII: then the first name already spells it and a
    second spelling would only give a client two names to choose between. A name that is not ASCII keeps its
    characters, so a project named in Arabic downloads as that name on every client that reads RFC 5987 - which is every
    browser - and as the identifier on one that does not.
    """
    project = body.get("project") or {}
    name = project.get("name") if isinstance(project, dict) else None
    if not isinstance(name, str) or name.strip().isascii():
        return None
    spelled = _saveable(name)
    if not spelled:
        return None
    return f"TraceX-{spelled}-{_day(body)}{_suffix(ordinal)}.pdf"


def _require_reasons(body: dict[str, Any], limitations: list[str]) -> None:
    """Refuse to draw a verdict count whose reason is nowhere on the paper.

    Since report-2 the publish path guarantees a limitation line for every check that did not execute and did not
    simply not apply (the backstop in the pipeline names any the specific lines missed). The paper no longer carries
    the coverage table, so that guarantee is the only place the reason can appear. If a body breaks it, the render
    fails and names the check rather than printing a count a reader cannot explain. Bodies from before report-2
    predate the guarantee and render as they are.

    A body whose schema cannot be read is held to the guarantee but degrades instead of failing: it renders with a
    statement on the page saying the guarantee cannot be confirmed for it, and naming any check that has no reason.
    A report a reader cannot open is worse than one that says what it cannot confirm, and a body that cannot say which
    schema it is has not earned the benefit of the doubt a report-0 body gets.
    """
    # DEFECT FIX, not a side effect of report-3: this compared the schema for equality, so any version above report-2
    # skipped the guarantee silently - a fail-open in a guarantee the paper advertises. It is a minimum now.
    mode = _reason_guarantee(body)
    if mode == SKIP:
        return
    missing = [str(rec.get("check_id")) for rec in (body.get("coverage") or {}).get("records") or []
               if rec.get("state") not in ("executed", "not_applicable")
               and not any(names_a_run_check(line, (str(rec.get("check_id")),)) for line in limitations)]
    if mode == DEGRADE:
        # Held to the guarantee, but the failure is visible instead of fatal: a body that cannot say which schema it is
        # cannot claim to predate the guarantee, and it cannot be allowed to print a count with no reason either.
        line = ("this report does not record the schema it was written with, so the guarantee that every check which "
                "did not run has its reason on the page cannot be confirmed for it")
        if missing:
            line += f"; no reason is named for: {', '.join(sorted(missing))}"
        limitations.append(line)
        return
    if missing:
        raise ValueError(f"no limitation line names why these checks did not run: {', '.join(sorted(missing))}")


def _footer_text(project_block: Any) -> str:
    """What every page's footer says. A schema id belongs inside the report, not in a line a reader sees on each page."""
    recorded = project_block.get("name") if isinstance(project_block, dict) else None
    text = "TraceX scan report"
    if isinstance(recorded, str) and recorded.strip():
        text = f"{text}, {recorded.strip()}"
    # A very long name would run into the page number on the right.
    return text if len(text) <= 90 else "TraceX scan report"


def _clause_breaks(text: str) -> list[int]:
    """Where a limitation may be broken: just after a colon or semicolon that is not inside a bracket.

    A break inside an unclosed parenthesis leaves a line ending on the semicolon and the next one opening with the
    closing bracket, which reads as a mistake. So a bracket at depth closes before a colon or semicolon counts.
    """
    breaks: list[int] = []
    depth = 0
    last = 0
    for index, char in enumerate(text):
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(0, depth - 1)
        # A break right after a two-word lead ("semgrep:") would leave a stub line of its own, which reads worse than
        # the wall it replaced, so a break also needs a run of text behind it.
        elif char in ";:" and depth == 0 and text[index + 1:index + 2] == " " and index - last >= 24:
            breaks.append(index + 1)
            last = index + 1
    return breaks


def _limitation_lines(number: int | None, text: str) -> tuple[Line, ...]:
    """One limitation, broken at its own clause marks so a long one is not one wall of text.

    A number is printed only when there is one: the run's own limitations are numbered from 1 in the order the section
    prints them, so a reader can follow the list down the page, and a standing limitation is printed plain, because it
    is the same sentence on every report and nobody cites it.

    The break is display only. The pieces are cut after a colon or a semicolon outside any bracket, so joined by
    single spaces they read exactly as the stored string, which the JSON keeps verbatim. If that reconstruction does
    not hold, the limitation stays on one line rather than being altered.
    """
    lead = f"{number}. " if number is not None else ""
    pieces: list[str] = []
    start = 0
    for index in _clause_breaks(text):
        pieces.append(text[start:index].rstrip())
        start = index + 1
    pieces.append(text[start:])
    pieces = [piece for piece in pieces if piece]
    if len(pieces) < 2 or " ".join(pieces) != text:
        return (Line(f"{lead}{text}", size=8.5, keep_together=True),)
    head, *rest = pieces
    return (Line(f"{lead}{head}", size=8.5, keep_together=True),) + tuple(
        Line(piece, size=8.5, indent=14.0) for piece in rest)


def _run_check_tokens(body: dict[str, Any]) -> tuple[str, ...]:
    """Every check id and check name this run recorded, so a limitation can be matched without a judgement call.

    A coverage id is qualified, ``agent:AGT-002``, while the limitation text names the bare form, ``AGT-002``, so both
    forms are tokens: the full id and the name after the last colon.
    """
    tokens: list[str] = []
    for record in (body.get("coverage") or {}).get("records") or []:
        if not isinstance(record, dict):
            continue
        for key in ("check_id", "name", "check_name"):
            value = record.get(key)
            if not isinstance(value, str) or not value.strip():
                continue
            tokens.append(value.strip())
            bare = value.strip().rsplit(":", 1)[-1]
            # A bare name shorter than three characters or with no letter is not an identifier, and matching it would
            # let text like "(exit 1)" promote a standing limitation into this-scan on the strength of a number. No
            # real check id is excluded by this, because every one carries letters.
            if bare != value.strip() and len(bare) >= 3 and any(char.isalpha() for char in bare):
                tokens.append(bare)
    return tuple(dict.fromkeys(tokens))


def names_a_run_check(text: str, tokens: tuple[str, ...]) -> bool:
    """Whether this limitation names one of this run's checks, as a whole token.

    A substring is not a name: ``CAP-WK-001`` inside ``CAP-WK-0010`` is a different check, and matching it would put a
    standing limitation in the run's group. The boundary excludes the characters an id or a name is made of, so the
    match is the whole token and nothing shorter. Case is not a distinction here: an id is written in one case by the
    coverage record and may be cited in another by the sentence about it.
    """
    return any(re.search(r"(?<![A-Za-z0-9_\-:])" + re.escape(token) + r"(?![A-Za-z0-9_\-:])", text, re.IGNORECASE)
               for token in tokens)


#: The name this rule had before the publish stage needed it too; kept so the call sites that spell it stay readable.
_names_a_run_check = names_a_run_check


def _limitations_section(body: dict[str, Any], limitations: list[str]) -> Section:
    """The limitations, the ones that name a check from this run first, then the standing ones under a small heading.

    The numbers belong to the section, not to the stored list: the run's own limitations are numbered 1, 2, 3 in the
    order they are printed, so a report whose only one of them is a check reads "1." whatever position that sentence
    holds in the body. Numbering by body position made the first line of the section read "4.", a number a reader
    cannot resolve anywhere on the page. A standing limitation prints no number at all, because the sentence is the
    same on every report and nobody cites it.
    """
    tokens = _run_check_tokens(body)
    from_run = [text for text in limitations if _names_a_run_check(text, tokens)]
    standing = [text for text in limitations if not _names_a_run_check(text, tokens)]
    lines: list[Line] = [line for n, text in enumerate(from_run, start=1) for line in _limitation_lines(n, text)]
    if standing:
        if from_run:
            lines.append(Line(""))
        lines.append(Line("Standing limitations", size=9.0, bold=True))
        lines.extend(line for text in standing for line in _limitation_lines(None, text))
    return Section("Limitations", lines=tuple(lines))


def _line_number(stored: dict[str, Any]) -> int | None:
    """The line's number in the file, when the body carries one that is a number."""
    value = stored.get("number")
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _masked_count(snippet: dict[str, Any]) -> int:
    """How many lines of this block had a secret masked out of them, or 0."""
    value = snippet.get("masked_lines")
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        return 0
    return value


def _range_words(snippet: dict[str, Any]) -> str:
    """The range a block shows, in words: the stored window, widened by the context, not the offending lines alone."""
    first, last = snippet.get("start_line"), snippet.get("end_line")
    if isinstance(first, int) and isinstance(last, int) and not isinstance(first, bool):
        return f"line {first}" if first == last else f"lines {first}-{last}"
    return f"line range {NOT_RECORDED}"


def _code_lines(finding: dict[str, Any], block: int) -> tuple[Line, ...]:
    """The code block a finding carries, as lines to draw, or nothing when it carries none.

    The block is printed as stored: one line of the file per line of the page, in the order the body holds them, each
    with its number in the gutter and a mark on the lines the finding is about. The digest is not repeated under the
    block because the Evidence line above already prints it, and how many findings got no block belongs in the
    Limitations, not under each one.

    A block whose verification is not the state the publish path guarantees is not printed. The page's words for a block
    are "digest-verified against the scan", and printing source under any other state would be showing code to a reader
    under a claim the body does not support. Nothing is marked as unverified instead: a block that failed the check was
    dropped before the body was stored, so there is nothing here to mark.
    """
    snippet = finding.get("snippet")
    if not isinstance(snippet, dict) or str(snippet.get("verification") or "") != VERIFIED_BLOCK:
        return ()
    stored = [line for line in (snippet.get("lines") or []) if isinstance(line, dict)]
    if not stored:
        return ()
    digits = max((len(str(number)) for number in (_line_number(line) for line in stored) if number is not None),
                 default=1)
    # The gutter is the mark column, a space, and the number right-aligned to the widest number in the block; one more
    # space separates it from the code. Every code line starts at that same x, which is what lets a wrapped line
    # continue under its own text rather than under the gutter.
    gutter_width = (digits + 3) * CODE_SIZE * stack(mono=True).cell
    lines: list[Line] = [Line(f"Code: {snippet.get('path') or '?'} {_range_words(snippet)} {VERIFIED_WORDS}",
                              block=block)]
    for stored_line in stored:
        number = _line_number(stored_line)
        text = str(stored_line.get("text") or "").replace("\t", "    ")
        gutter = ""
        if number is not None:
            gutter = f"{GUTTER_MARK if stored_line.get('offending') else ' '} {number:>{digits}}"
        lines.append(Line(text, size=CODE_SIZE, mono=True, gutter=gutter, indent=gutter_width, block=block))
    masked = _masked_count(snippet)
    if masked:
        # A reader has to know the text beside the number is not the file's own: a masked secret looks like short code.
        lines.append(Line(f"{masked} line{'s' if masked != 1 else ''} masked", size=8.0, indent=gutter_width,
                          block=block))
    return tuple(lines)


def build_document(body: dict[str, Any]) -> Document:
    """The report as a document, from the stored body alone. No database, no registry, no file system."""
    findings = _reading_order_findings(list(body.get("findings") or []))
    project_block = body.get("project") or {}
    scopes = body.get("scopes") or [{}]
    asset_block = body.get("asset") or {}
    project_identifier = project_block.get("id") or body.get("project_id")
    asset_identifier = asset_block.get("id") or scopes[0].get("asset_id")
    project = _name(project_block, "name", "project name", str(project_identifier) if project_identifier else None)
    asset = _name(asset_block, "identifier", "asset name", str(asset_identifier) if asset_identifier else None)

    header = (
        Line(f"Project: {project}"),
        Line(f"Asset: {asset}"),
        Line(f"Scan: {body.get('scan_id') or 'unknown'}"),
        Line(f"Generated: {body.get('generated_at') or 'unknown'}"),
        Line(f"Status: {body.get('status') or 'unknown'}"),
    )

    summary, named = _summary_line(body, findings)
    verdict = (summary, *_verdict_lines(body, findings, named))
    exclusion = _exclusion_line(body)
    if exclusion is not None:
        verdict = (*verdict, exclusion)
    sections: list[Section] = [Section("Verdict", lines=verdict)]

    findings_table = _findings_table(findings)
    if findings_table is not None:
        sections.append(Section("Findings",
                                lines=(Line("One row per finding, ordered by severity, then priority, then location."),),
                                tables=(findings_table,)))

    detail_lines: list[Line] = []
    for position, f in enumerate(findings):
        detail_lines.append(Line(f"{_finding_ref(f)}  {_weakness_label(f)}", size=10.0, bold=True))
        detail_lines.append(Line(f"Location: {_location(f.get('locator') or {})}"))
        detail_lines.append(Line(f"Severity {f.get('severity') or '?'}, confidence {f.get('confidence') or '?'}, "
                                 f"priority {f.get('priority') or '?'}, change {f.get('lifecycle') or '?'}"))
        detail_lines.append(Line(f"Validation: {_validation_words(f)}"))
        for evidence in f.get("evidence") or []:
            digest = str(evidence.get("content_digest") or "")[:12]
            detail_lines.append(Line(f"Evidence: {_location(evidence.get('locator') or {})} (digest {digest})"))
        resolution = f.get("suggested_resolution")
        if isinstance(resolution, str) and resolution.strip():
            detail_lines.append(Line(f"Resolution: {resolution.strip()}"))
        # The block comes last, after the resolution, and only when the finding carries one: a finding with no block
        # prints no code section at all rather than a line saying there is none.
        detail_lines.extend(_code_lines(f, position))
        detail_lines.append(Line(""))
    if detail_lines:
        sections.append(Section("Finding detail", lines=tuple(detail_lines)))

    limitations = [str(x) for x in (body.get("limitations") or [])]
    _require_reasons(body, limitations)
    if limitations:
        sections.append(_limitations_section(body, limitations))

    # The coverage table, the snapshot digest, the artifact version, the code index, the model and the manifest are
    # not on the paper: the app is the detailed reference, and the report says so in one line rather than claiming a
    # completeness two pages cannot carry.
    # Its own element with a gap above it, at body size: under the standing list it would read as one more of them.
    sections.append(Section("", lines=(Line(""), Line(CLOSING_LINE))))

    return Document(title=f"TraceX scan report {str(body.get('scan_id') or '')[:8]}".strip(),
                    header=header, sections=tuple(sections),
                    footer_left=_footer_text(project_block),
                    running_header=f"{project} - scan {str(body.get('scan_id') or '')[:8]}")


