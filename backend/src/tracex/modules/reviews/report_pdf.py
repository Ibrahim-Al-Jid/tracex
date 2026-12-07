"""The PDF report: the stored report body, laid out on paper (TRX-05, ADR-029).

The input is the report body the run published and nothing else: no finding, coverage or project row is read here, so
the paper and the JSON export cannot say different things about the same scan. That also decides what happens to an
older report: a body written before the run recorded names carries no name fields, and this module prints the
identifier it does have and says the name was not recorded at scan time. It never looks a name up, because a lookup
would show today's database on a page that is meant to be a record of last week's scan.

The layout is deliberately plain: A4, one column, a header with the scan on every page, page numbers in the footer, and
tables for the parts that are tabular. Nothing decorative is drawn and no section is invented: a part of the body with
nothing in it is left out rather than printed as an empty table.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Final

PAGE_WIDTH: Final = 595.0
PAGE_HEIGHT: Final = 842.0
MARGIN: Final = 48.0
CONTENT_WIDTH: Final = PAGE_WIDTH - 2 * MARGIN
BOTTOM: Final = 56.0

#: Helvetica's average advance is close enough to half the point size for wrapping prose; nothing is justified, so a
#: slightly wide estimate only costs a line break.
CHAR_WIDTH: Final = 0.5

NOT_RECORDED: Final = "not recorded at scan time"

#: Room a right-aligned cell keeps from the right edge of its column, so a count does not touch the prose beside it.
RIGHT_PAD: Final = 10.0


@dataclass(frozen=True)
class Line:
    text: str
    size: float = 9.0
    bold: bool = False
    #: Points to move the line right, so a limitation's detail reads as belonging under its lead line.
    indent: float = 0.0
    #: A numbered limitation reads as one thought, so it moves to the next page whole rather than splitting at a break.
    keep_together: bool = False


@dataclass(frozen=True)
class Table:
    columns: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    widths: tuple[float, ...]
    #: One per column, "left" or "right". A count is right-aligned so it sits under the end of its heading instead of
    #: drifting away from it; prose stays left-aligned.
    align: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if len(self.columns) != len(self.widths):
            raise ValueError("every column needs a width")
        if any(len(row) != len(self.columns) for row in self.rows):
            raise ValueError("every row needs one cell per column")
        if self.align and len(self.align) != len(self.columns):
            raise ValueError("every column needs an alignment when one is given")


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


def _finding_ref(finding: dict[str, Any]) -> str:
    return str(finding.get("finding_id") or "")[:8]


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


def _coverage_table(body: dict[str, Any]) -> Table | None:
    records = (body.get("coverage") or {}).get("records") or []
    if not records:
        return None
    rows = tuple(
        (str(r.get("check_id") or ""), str(r.get("state") or ""), str(r.get("eligible_count", "")),
         str(r.get("reviewed_count", "")), str(r.get("reason") or ""))
        for r in records
    )
    return Table(("Check", "State", "Eligible", "Reviewed", "Reason"), rows,
                 (176.0, 70.0, 54.0, 62.0, 137.0), ("left", "left", "right", "right", "left"))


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


def _exclusions_table(body: dict[str, Any], cap: int = 30) -> tuple[Table | None, tuple[Line, ...]]:
    exclusions = body.get("exclusions") or []
    if not exclusions:
        return None, ()
    rows = tuple((str(e.get("path") or e.get("target") or "?"), str(e.get("reason") or "")) for e in exclusions[:cap])
    lines: tuple[Line, ...] = ()
    if len(exclusions) > cap:
        lines = (Line(f"{len(exclusions) - cap} more excluded path(s) are in the JSON report."),)
    return Table(("Path", "Reason"), rows, (220.0, 279.0)), lines


def _verdict_lines(body: dict[str, Any], findings: list[dict[str, Any]]) -> tuple[Line, ...]:
    counts = (body.get("coverage") or {}).get("counts") or {}
    severity_words = ", ".join(f"{k} {v}" for k, v in _counts(findings, "severity").items()) or "none"
    validation_words = ", ".join(f"{k} {v}" for k, v in _counts(findings, "validation_state").items()) or "none"
    checks_words = ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "none"
    lines = [
        Line(f"Findings: {len(findings)} ({severity_words})", size=10.0, bold=True),
        Line(f"Validation: {validation_words}"),
        Line(f"Checks: {checks_words}"),
    ]
    not_applicable = int(counts.get("not_applicable", 0) or 0)
    not_run = {k: int(v) for k, v in counts.items() if k not in ("executed", "not_applicable") and v}
    if not_run:
        words = ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in sorted(not_run.items()))
        sentence = f"{words} and {not_applicable} not applicable to this source"
    elif not_applicable:
        sentence = f"every registered check ran, and {not_applicable} did not apply to this source"
    else:
        sentence = "every registered check ran on this source"
    lines.append(Line(f"Coverage: {sentence}. See Coverage for each check."))
    return tuple(lines)


def _provenance_lines(body: dict[str, Any]) -> tuple[Line, ...]:
    index = body.get("code_index") or {}
    model = body.get("model") or {}
    manifest = body.get("manifest") or {}
    files_by_state = index.get("files_by_state") or {}
    states = "(" + ", ".join(f"{k} {v}" for k, v in sorted(files_by_state.items())) + ")" if files_by_state else ""
    models = ", ".join(model.get("models") or [])
    return (
        Line(f"Report schema: {body.get('schema_version') or 'unknown'}"),
        Line(f"Snapshot digest: {body.get('snapshot_digest') or 'unknown'}"),
        Line(f"Artifact version: {body.get('artifact_version_id') or NOT_RECORDED}"),
        Line(f"Code index: {index.get('files', 0)} file(s) {states}, {index.get('symbols', 0)} symbol(s), "
             f"{index.get('routes', 0)} route(s), {index.get('edges', 0)} edge(s), "
             f"{len(index.get('unresolved_edges') or {})} unresolved kind(s)"),
        Line(f"External modules: {len(index.get('external_modules') or [])}"),
        Line(f"Model: {model.get('provider') or 'none configured'}"
             + (f", {models}" if models else "")
             + f", {model.get('calls', 0)} call(s), {model.get('charged_tokens', 0)} token(s)"
             + (", stopped at its budget" if model.get("stopped") else "")),
        Line(f"Manifest: classifier {manifest.get('classifier_version') or 'unknown'}, "
             f"config digest {str(manifest.get('config_digest') or 'unknown')[:16]}"),
    )


def _comparison_lines(body: dict[str, Any]) -> tuple[Line, ...]:
    comparison = body.get("comparison") or {}
    previous = comparison.get("previous_run_id")
    if not previous:
        return (Line("First run for this asset; nothing to compare."),)
    return (Line(
        f"Previous run {str(previous)[:8]}: {comparison.get('new', 0)} new, {comparison.get('persisting', 0)} persisting, "
        f"{comparison.get('reopened', 0)} reopened, {len(comparison.get('not_observed') or [])} not observed, "
        f"{len(comparison.get('not_comparable') or [])} not comparable"),)


def _fallback_section(body: dict[str, Any]) -> Section | None:
    fallbacks = body.get("fallbacks") or []
    if not fallbacks:
        return None
    rows = tuple((str(f.get("unit") or ""), str(f.get("reason") or ""), str(f.get("model_calls", "")),
                  str(f.get("charged_tokens", "")), str(f.get("message") or "")) for f in fallbacks)
    return Section("Degraded model steps",
                   lines=(Line("These steps were answered by the deterministic fallback instead of a model."),),
                   tables=(Table(("Unit", "Reason", "Calls", "Tokens", "Message"), rows,
                                 (110.0, 90.0, 40.0, 45.0, 214.0)),))


def _slug(text: str) -> str:
    """A file-name slug: lowercase, every run of other characters becomes one hyphen, no leading or trailing hyphen."""
    cleaned = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return cleaned or "report"


def file_name(body: dict[str, Any], ordinal: int) -> str:
    """The name a downloaded report gets: project, day, and its number when it is not the first of that day.

    The project slug comes from the body, so a download names what that run recorded rather than what the registry says
    today. A body written before names were recorded has no project name, and then the asset identifier stands in, and
    failing that the word "report": a name is never borrowed from a lookup.
    """
    project = body.get("project") or {}
    asset = body.get("asset") or {}
    name = project.get("name") if isinstance(project, dict) else None
    identifier = asset.get("identifier") if isinstance(asset, dict) else None
    if isinstance(name, str) and name.strip():
        slug = _slug(name)
    elif isinstance(identifier, str) and identifier.strip():
        slug = _slug(identifier)
    else:
        slug = "report"
    generated = str(body.get("generated_at") or "")
    day = generated[:10] if len(generated) >= 10 and generated[4] == "-" else "undated"
    suffix = "" if ordinal <= 1 else f"-{ordinal}"
    return f"TraceX-{slug}-{day}{suffix}.pdf"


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
    for index, char in enumerate(text):
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(0, depth - 1)
        elif char in ";:" and depth == 0 and text[index + 1:index + 2] == " ":
            breaks.append(index + 1)
    return breaks


def _limitation_lines(number: int, text: str) -> tuple[Line, ...]:
    """A numbered limitation, broken at its own clause marks so a long one is not one wall of text.

    The break is display only. The pieces are cut after a colon or a semicolon outside any bracket, so joined by
    single spaces they read exactly as the stored string, which the JSON keeps verbatim. If that reconstruction does
    not hold, the limitation stays on one line rather than being altered.
    """
    pieces: list[str] = []
    start = 0
    for index in _clause_breaks(text):
        pieces.append(text[start:index].rstrip())
        start = index + 1
    pieces.append(text[start:])
    pieces = [piece for piece in pieces if piece]
    if len(pieces) < 2 or " ".join(pieces) != text:
        return (Line(f"{number}. {text}", keep_together=True),)
    head, *rest = pieces
    return (Line(f"{number}. {head}", keep_together=True),) + tuple(Line(piece, indent=14.0) for piece in rest)


def build_document(body: dict[str, Any]) -> Document:
    """The report as a document, from the stored body alone. No database, no registry, no file system."""
    findings = list(body.get("findings") or [])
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

    sections: list[Section] = [Section("Verdict", lines=_verdict_lines(body, findings))]

    findings_table = _findings_table(findings)
    if findings_table is not None:
        sections.append(Section("Findings",
                                lines=(Line("One row per finding, ordered by priority, then severity, then location."),),
                                tables=(findings_table,)))

    detail_lines: list[Line] = []
    for f in findings:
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
        detail_lines.append(Line(""))
    if detail_lines:
        sections.append(Section("Finding detail", lines=tuple(detail_lines)))

    coverage = _coverage_table(body)
    if coverage is not None:
        sections.append(Section("Coverage",
                                lines=(Line("Every registered check this run considered, printed in full and never "
                                            "summarised away."),),
                                tables=(coverage,)))

    limitations = [str(x) for x in (body.get("limitations") or [])]
    if limitations:
        sections.append(Section("Limitations", lines=tuple(
            line for n, text in enumerate(limitations, start=1) for line in _limitation_lines(n, text))))

    exclusions_table, exclusion_lines = _exclusions_table(body)
    if exclusions_table is not None:
        sections.append(Section("Exclusions", lines=exclusion_lines, tables=(exclusions_table,)))

    sections.append(Section("Change since the previous run", lines=_comparison_lines(body)))
    sections.append(Section("How this report was produced", lines=_provenance_lines(body)))

    fallback = _fallback_section(body)
    if fallback is not None:
        sections.append(fallback)

    return Document(title=f"TraceX scan report {str(body.get('scan_id') or '')[:8]}".strip(),
                    header=header, sections=tuple(sections),
                    footer_left=_footer_text(project_block))


# --- the page layout and the file


@dataclass
class _Page:
    ops: list[tuple[float, float, str, float, bool]] = field(default_factory=list)
    rules: list[tuple[float, float, float]] = field(default_factory=list)


def _wrap(text: str, width: float, size: float, bold: bool = False) -> list[str]:
    limit = max(8, int(width / (size * CHAR_WIDTH * (1.06 if bold else 1.0))))
    if len(text) <= limit:
        return [text]
    lines: list[str] = []
    current = ""
    for word in text.split(" "):
        while len(word) > limit:  # one long token: split it rather than run off the page
            if current:
                lines.append(current)
                current = ""
            lines.append(word[:limit])
            word = word[limit:]
        candidate = f"{current} {word}".strip()
        if len(candidate) <= limit:
            current = candidate
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines or [""]


class _Layout:
    def __init__(self, document: Document) -> None:
        self.document = document
        self.page = _Page()
        self.pages: list[_Page] = [self.page]
        self.y = PAGE_HEIGHT - MARGIN
        self._header_height = 0.0

    def _new_page(self) -> None:
        self.page = _Page()
        self.pages.append(self.page)
        self.y = PAGE_HEIGHT - MARGIN
        self._header()

    def _room(self, height: float) -> None:
        if self.y - height < BOTTOM:
            self._new_page()

    def _header(self) -> None:
        self.page.ops.append((MARGIN, self.y, self.document.title, 15.0, True))
        self.y -= 20.0
        for line in self.document.header:
            self.page.ops.append((MARGIN, self.y, line.text, 9.0, False))
            self.y -= 12.0
        self.page.rules.append((self.y + 6.0, MARGIN, PAGE_WIDTH - MARGIN))
        self.y -= 10.0
        self._header_height = PAGE_HEIGHT - MARGIN - self.y

    def section(self, section: Section) -> None:
        self._room(60.0)
        self.y -= 6.0
        self.page.ops.append((MARGIN, self.y, section.title, 12.5, True))
        self.y -= 16.0
        for line in section.lines:
            if not line.text:
                self.y -= 6.0
                continue
            left = MARGIN + line.indent
            pieces = _wrap(line.text, CONTENT_WIDTH - line.indent, line.size, line.bold)
            if line.keep_together:
                self._room(len(pieces) * (line.size + 3.5))
            for piece in pieces:
                self._room(line.size + 4.0)
                self.page.ops.append((left, self.y, piece, line.size, line.bold))
                self.y -= line.size + 3.5
        for table in section.tables:
            self.table(table)

    def table(self, table: Table) -> None:
        self._room(40.0)
        self._row(table.columns, table.widths, 9.0, True, table.align)
        self.page.rules.append((self.y + 9.0, MARGIN, MARGIN + sum(table.widths)))
        for row in table.rows:
            self._row(row, table.widths, 8.5, False, table.align)

    def _row(self, cells: tuple[str, ...], widths: tuple[float, ...], size: float, bold: bool,
             align: tuple[str, ...] = ()) -> None:
        wrapped = [_wrap(cell, width - 6.0, size, bold) for cell, width in zip(cells, widths, strict=True)]
        height = max(len(w) for w in wrapped) * (size + 3.0) + 4.0
        self._room(height)
        top = self.y
        x = MARGIN
        for index, (lines, width) in enumerate(zip(wrapped, widths, strict=True)):
            yy = top
            for piece in lines:
                left = x
                if align and align[index] == "right":
                    # The count ends inside its column, under the end of its heading, with room before the next one.
                    left = x + width - RIGHT_PAD - len(piece) * size * CHAR_WIDTH
                self.page.ops.append((left, yy, piece, size, bold))
                yy -= size + 3.0
            x += width
        self.y = top - height

    def finish(self) -> list[_Page]:
        return self.pages


def _escape(text: str) -> str:
    out = []
    for ch in text:
        if ch in "()\\":
            out.append("\\" + ch)
        elif 32 <= ord(ch) < 127:
            out.append(ch)
        else:
            out.append("?")
    return "".join(out)


def _content(page: _Page, footer: tuple[str, str]) -> str:
    parts = ["BT"]
    for x, y, text, size, bold in page.ops:
        parts.append(f"/{'F2' if bold else 'F1'} {size:.1f} Tf 1 0 0 1 {x:.2f} {y:.2f} Tm ({_escape(text)}) Tj")
    parts.append("ET")
    for y, x1, x2 in page.rules:
        parts.append(f"0.5 w 0.6 G {x1:.2f} {y:.2f} m {x2:.2f} {y:.2f} l S")
    parts.append(f"BT /F1 8 Tf 1 0 0 1 {MARGIN:.2f} 30.00 Tm ({_escape(footer[0])}) Tj ET")
    right = f"Page {footer[1]}"
    parts.append(f"BT /F1 8 Tf 1 0 0 1 {PAGE_WIDTH - MARGIN - len(right) * 4.0:.2f} 30.00 Tm "
                 f"({_escape(right)}) Tj ET")
    return "\n".join(parts)


def render(document: Document) -> bytes:
    """The document as PDF bytes. Uncompressed, so a reader (and a test) can find the text it was given."""
    layout = _Layout(document)
    layout._header()
    for section in document.sections:
        layout.section(section)
    pages = layout.finish()

    objects: list[bytes] = []

    def add(payload: bytes) -> int:
        objects.append(payload)
        return len(objects)

    catalog = add(b"")
    pages_obj = add(b"")
    font_regular = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    font_bold = add(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    page_ids: list[int] = []
    for number, page in enumerate(pages, start=1):
        stream = _content(page, (document.footer_left, f"{number} of {len(pages)}")).encode("latin-1", "replace")
        content_id = add(b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream")
        page_ids.append(add(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {PAGE_WIDTH:.2f} {PAGE_HEIGHT:.2f}] "
            f"/Resources << /Font << /F1 {font_regular} 0 R /F2 {font_bold} 0 R >> >> "
            f"/Contents {content_id} 0 R >>".encode()))
    objects[catalog - 1] = b"<< /Type /Catalog /Pages 2 0 R >>"
    kids = " ".join(f"{pid} 0 R" for pid in page_ids).encode()
    objects[pages_obj - 1] = b"<< /Type /Pages /Kids [" + kids + b"] /Count " + str(len(page_ids)).encode() + b" >>"

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: list[int] = []
    for number, payload in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + payload + b"\nendobj\n"
    xref_at = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode() + b"0000000000 65535 f \n"
    for offset in offsets:
        out += f"{offset:010d} 00000 n \n".encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF\n").encode()
    return bytes(out)


def render_body(body: str) -> bytes:
    """The stored report body (the exact JSON string the run published) as a PDF."""
    return render(build_document(json.loads(body)))
