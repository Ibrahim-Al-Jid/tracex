"""The entry-guard predicate (1.6, WK-045): what it reports, and what it accepts as the check.

Each test is one case of the acceptance matrix, written as a source string, so the boundary is pinned without a fixture:
the boundary decides whether the rule may claim the extraction is unprotected. The archive in every case is a name the
predicate never resolves, and nothing here imports or runs anything.
"""
from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

PREDICATE = Path(__file__).resolve().parents[1] / "checks" / "entry_guard.py"


def _load():
    sys.path.insert(0, str(PREDICATE.parent))
    spec = importlib.util.spec_from_file_location("tracex_entry_guard", PREDICATE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


_module = _load()
ArchiveConcept = _module.ArchiveConcept
unguarded_extractions = _module.unguarded_extractions

CONCEPT = ArchiveConcept(
    id="test.archive-extract-entry-paths",
    weakness_id="WK-901",
    sink_calls=frozenset({"extract", "extractall"}),
    listing_calls=frozenset({"namelist", "infolist", "getnames", "getmembers"}),
    all_entries_sinks=frozenset({"extractall"}),
    normalisers=frozenset({"realpath", "os.path.realpath", "abspath", "os.path.abspath", "resolve", "normpath",
                           "os.path.normpath"}),
    containment_checks=frozenset({"commonpath", "os.path.commonpath", "is_relative_to"}),
    archive_classes=frozenset({"ZipFile", "zipfile.ZipFile", "TarFile", "tarfile.TarFile", "tarfile.open"}),
)


def _findings(source: str) -> list[tuple[str, str, int]]:
    return [(found.function, found.sink, found.line) for found in unguarded_extractions(ast.parse(source), CONCEPT)]


# Case 1: no guard at all.
def test_case_1_no_guard_at_all_is_reported() -> None:
    source = """
@app.route("/unpack")
def unpack():
    for entry in archive.namelist():
        archive.extract(entry, UPLOADS)
"""
    assert _findings(source) == [("unpack", "extract", 5)]


# Case 2: a guard on a different path in the same handler.
def test_case_2_a_guard_on_a_different_path_is_reported() -> None:
    source = """
@app.route("/unpack")
def unpack():
    config = os.path.realpath(os.path.join(CONFIG_DIR, "settings.ini"))
    if os.path.commonpath([CONFIG_DIR, config]) != CONFIG_DIR:
        raise ValueError("config escapes")
    for entry in archive.namelist():
        archive.extract(entry, UPLOADS)
"""
    assert _findings(source) == [("unpack", "extract", 8)]


# Case 3: a prefix comparison on the joined but unnormalised path.
def test_case_3_a_prefix_comparison_on_the_joined_path_is_reported() -> None:
    source = """
@app.route("/unpack")
def unpack():
    for entry in archive.namelist():
        target = os.path.join(UPLOADS, entry)
        if not target.startswith(UPLOADS + os.sep):
            raise ValueError("entry escapes")
        archive.extract(entry, UPLOADS)
"""
    assert _findings(source) == [("unpack", "extract", 8)]


# Case 4: a check that only logs, or that raises only after the extraction has already happened.
def test_case_4_a_check_that_only_logs_is_reported() -> None:
    source = """
@app.route("/unpack")
def unpack():
    for entry in archive.namelist():
        if ".." in entry:
            log.warning("entry looks odd: %s", entry)
        archive.extract(entry, UPLOADS)
"""
    assert _findings(source) == [("unpack", "extract", 7)]


def test_case_4_a_check_that_raises_after_the_extraction_is_reported() -> None:
    source = """
@app.route("/unpack")
def unpack():
    for entry in archive.namelist():
        target = os.path.realpath(os.path.join(UPLOADS, entry))
        archive.extract(entry, UPLOADS)
        if os.path.commonpath([UPLOADS, target]) != UPLOADS:
            raise ValueError("entry escapes")
"""
    assert _findings(source) == [("unpack", "extract", 6)]


# Case 5: a guard on the destination rather than on the member.
def test_case_5_a_guard_on_the_destination_is_reported() -> None:
    source = """
@app.route("/unpack")
def unpack():
    destination = os.path.realpath(UPLOADS)
    if not destination.is_relative_to(BASE):
        raise ValueError("destination is outside the base directory")
    for entry in archive.namelist():
        archive.extract(entry, UPLOADS)
"""
    assert _findings(source) == [("unpack", "extract", 8)]


# Case 6: the member path is normalised and containment-checked, and failed validation prevents the extraction.
def test_case_6_normalised_and_checked_before_the_extraction_is_quiet() -> None:
    source = """
@app.route("/unpack")
def unpack():
    for entry in archive.namelist():
        target = os.path.realpath(os.path.join(UPLOADS, entry))
        if os.path.commonpath([UPLOADS, target]) != UPLOADS:
            raise ValueError("entry escapes the upload directory")
        archive.extract(entry, UPLOADS)
"""
    assert _findings(source) == []


# Case 7: the same check written inline, as the branch that the extraction sits in.
def test_case_7_the_check_inline_around_the_extraction_is_quiet() -> None:
    source = """
@app.route("/unpack")
def unpack():
    for entry in archive.namelist():
        target = (UPLOADS / entry).resolve()
        if target.is_relative_to(UPLOADS):
            archive.extract(entry, UPLOADS)
"""
    assert _findings(source) == []


# Case 8: a helper returns the check result and that result gates the extraction.
def test_case_8_a_helper_whose_result_gates_the_extraction_is_quiet() -> None:
    source = """
def contained(entry):
    target = os.path.realpath(os.path.join(UPLOADS, entry))
    return os.path.commonpath([UPLOADS, target]) == UPLOADS


@app.route("/unpack")
def unpack():
    for entry in archive.namelist():
        if not contained(entry):
            raise ValueError("entry escapes")
        archive.extract(entry, UPLOADS)
"""
    assert _findings(source) == []


# Case 9: the member comes from the archive listing rather than the request, with the containment check in place.
def test_case_9_a_listed_member_with_the_check_in_place_is_quiet() -> None:
    """The rule is about archive-supplied members: request data in the handler neither triggers it nor silences it.

    The check is against the destination the extraction writes into, which is where the entries land. Checking against a
    directory above it would be the wrong-directory case below, not this one.
    """
    source = """
@app.route("/unpack")
def unpack():
    destination = os.path.join(UPLOADS, request.args["dir"])
    for entry in archive.namelist():
        target = os.path.realpath(os.path.join(destination, entry))
        if not target.is_relative_to(destination):
            raise ValueError("entry escapes")
        archive.extract(entry, destination)
"""
    assert _findings(source) == []


def test_a_check_against_a_directory_above_the_destination_is_reported() -> None:
    """Containment in the upload root says nothing about staying inside the subdirectory the extraction writes into."""
    source = """
@app.route("/unpack")
def unpack():
    destination = os.path.join(UPLOADS, request.args["dir"])
    for entry in archive.namelist():
        target = os.path.realpath(os.path.join(destination, entry))
        if not target.is_relative_to(UPLOADS):
            raise ValueError("entry escapes the upload root")
        archive.extract(entry, destination)
"""
    assert _findings(source) == [("unpack", "extract", 9)]


# Case 10: the check tests one directory and the extraction writes into another.
def test_case_10_a_check_against_a_different_directory_is_reported() -> None:
    """A check on a directory the extraction does not write into shows nothing about where the entries land."""
    source = """
@app.route("/unpack")
def unpack():
    public = os.path.join(UPLOADS, "public")
    for entry in archive.namelist():
        target = os.path.realpath(os.path.join(UPLOADS, entry))
        if os.path.commonpath([public, target]) != public:
            raise ValueError("entry escapes the public directory")
        archive.extract(entry, INBOX)
"""
    assert _findings(source) == [("unpack", "extract", 9)]


# The rule's own edges, beyond the matrix.
def test_a_constant_member_is_not_an_entry_the_archive_supplied() -> None:
    source = """
@app.route("/unpack")
def unpack():
    archive.extract("report.txt", UPLOADS)
"""
    assert _findings(source) == []


def test_extractall_with_no_member_names_writes_the_whole_archive() -> None:
    source = """
@app.route("/unpack")
def unpack():
    archive = zipfile.ZipFile(payload)
    archive.extractall(UPLOADS)
"""
    assert _findings(source) == [("unpack", "extractall", 5)]


def test_a_function_that_is_not_a_handler_is_not_reported() -> None:
    source = """
def unpack():
    for entry in archive.namelist():
        archive.extract(entry, UPLOADS)
"""
    assert _findings(source) == []


def test_a_helper_that_does_not_return_the_check_does_not_gate() -> None:
    source = """
def log_entry(entry):
    target = os.path.realpath(os.path.join(UPLOADS, entry))
    log.info("extracting %s", target)


@app.route("/unpack")
def unpack():
    for entry in archive.namelist():
        log_entry(entry)
        archive.extract(entry, UPLOADS)
"""
    assert _findings(source) == [("unpack", "extract", 11)]


def test_the_finding_says_what_it_found() -> None:
    found = unguarded_extractions(ast.parse("""
@app.route("/unpack")
def unpack():
    archive = zipfile.ZipFile(payload)
    archive.extractall(UPLOADS)
"""), CONCEPT)
    assert [item.message for item in found] == [
        "archive entries are extracted here without a containment check gating the extraction"]


# Case 13, the receiver case: an object that is not an archive, with no listing call made on it.
def test_case_13_a_non_archive_object_with_no_listing_is_not_reported() -> None:
    """The receiver has to be the archive: an object nothing was listed from is not one, and is not reported.

    Measured at 1 before the receiver rule and 0 after it, which is what the rule is for.
    """
    source = """
@app.route("/store")
def store():
    upload.extractall(DEST)
"""
    assert _findings(source) == []


# Case 14, the price of the receiver rule: an archive handed to the handler as a parameter is not tied to an archive.
def test_case_14_an_archive_parameter_extracted_without_a_listing_is_not_reported() -> None:
    """The stated false negative, pinned: nothing in the source says the parameter is an archive."""
    source = """
@app.route("/unpack")
def unpack(archive):
    archive.extractall(DEST)
"""
    assert _findings(source) == []


# Case 15, the with form: the archive is bound by the with statement, not by an assignment.
def test_case_15_a_with_statement_archive_is_reported() -> None:
    source = """
@app.route("/unpack")
def unpack():
    with zipfile.ZipFile(payload) as archive:
        archive.extractall(DEST)
"""
    assert _findings(source) == [("unpack", "extractall", 5)]


# Case 16, the chained form: the archive is never bound, the construction is the receiver.
def test_case_16_a_chained_construction_is_reported() -> None:
    source = """
@app.route("/unpack")
def unpack():
    zipfile.ZipFile(payload).extractall(DEST)
"""
    assert _findings(source) == [("unpack", "extractall", 4)]


# Case 17, a chained construction listed first and extracted after.
def test_case_17_a_chained_listing_makes_the_receiver_an_archive() -> None:
    source = """
@app.route("/unpack")
def unpack():
    archive = zipfile.ZipFile(payload)
    for entry in archive.namelist():
        archive.extract(entry, DEST)
"""
    assert _findings(source) == [("unpack", "extract", 6)]
