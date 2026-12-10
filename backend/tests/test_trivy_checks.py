"""The Trivy concept map, the register of the checks the pinned binary carries, and the generator that writes it (1.3).

A check id typed by hand is a label with nothing behind it, so every id the concept map names is checked against a
register read out of the pinned binary. These tests hold three things together: the committed register is exactly what
the generator writes for the same binary (byte for byte, in CI, against the binary itself); the register names the binary
by digest, revision and modified flag rather than by a version string alone; and both the loader and the generator refuse
rather than pass with nothing to compare against.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from tests.tool_requirements import DEFAULT_TOOL_ROOT, tool_reason

from tracex.core.limits import repo_root
from tracex.deterministic.trivy_checks import (
    CONCEPTS_FILE,
    TrivyChecksUnavailable,
    read_concepts,
    read_register,
    register_path,
    render_register,
)

ROOT = repo_root()
#: Where the analyzer tools are installed: the same root every other tool test resolves its binaries under.
TOOL_ROOT = Path(os.environ.get("TRACEX_ANALYZER_TOOL_ROOT", str(DEFAULT_TOOL_ROOT)))
VERSION = "0.77.0"
REGISTER = register_path(VERSION)
CONCEPTS = json.loads((ROOT / CONCEPTS_FILE).read_text(encoding="utf-8"))
REQUIRED_IDS = sorted({check for concept in CONCEPTS["concepts"] for check in concept["checks"]})
#: The pinned binary, as the register records it. The digest is the release tarball's, pinned in catalog/tools/trivy.json.
PINNED_SHA256 = "ced1c210b96d6c27142c6d08b2abcd5a818cc3248c9d98deb23e8f93ed39ac37"
PINNED_SIZE = 177332384
PINNED_REVISION = "4443afacf0ed5869ea54462418ba06d9aaecdc0d"


def _generator():
    spec = importlib.util.spec_from_file_location("extract_trivy_checks", ROOT / "tools" / "extract_trivy_checks.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_concept_map_names_the_six_concepts_their_weaknesses_and_their_fixture_lines() -> None:
    concepts = {entry["concept"]: entry for entry in CONCEPTS["concepts"]}
    assert set(concepts) == {"IMG-UNPINNED-BASE", "IMG-SECRET-ENV", "TF-OPEN-INGRESS", "TF-PUBLIC-STORAGE",
                             "K8S-PRIVILEGED", "K8S-TOKEN-AUTOMOUNT"}
    assert {entry["weakness_id"] for entry in concepts.values()} == {"WK-027", "WK-030", "WK-031", "WK-039", "WK-033",
                                                                    "WK-034"}
    assert all(set(entry["fixtures"]) == {"positive", "clean", "fixed", "near_miss"} for entry in concepts.values())
    assert len(REQUIRED_IDS) == 11
    assert concepts["TF-PUBLIC-STORAGE"]["cwe"] == "CWE-732"
    assert {entry["weakness_id"] for entry in CONCEPTS["reserved"]} >= {"WK-028", "WK-029", "WK-032"}


def test_the_shipped_concept_map_loads_against_the_shipped_register() -> None:
    register = read_register(ROOT, VERSION)
    concepts = read_concepts(ROOT)
    assert set(concepts.concepts) == {entry["concept"] for entry in CONCEPTS["concepts"]}
    for concept in concepts.concepts.values():
        assert all(register.holds(check_id) for check_id in concept.checks)
        assert not any(register.checks[check_id].deprecated for check_id in concept.checks)


def test_the_register_names_the_pinned_binary_by_digest_revision_and_modified_flag() -> None:
    register = read_register(ROOT, VERSION)
    assert register.sha256 == PINNED_SHA256
    assert register.size_bytes == PINNED_SIZE
    assert register.vcs_revision == PINNED_REVISION
    assert register.vcs_time == "2026-12-01T10:00:58Z"
    header = json.loads((ROOT / REGISTER).read_text(encoding="utf-8"))["header"]
    assert header["vcs_modified"] == "false"
    assert (header["goos"], header["goarch"]) == ("linux", "amd64")
    assert "extracted_at_utc" not in header, "the committed register carries no run timestamp"


def test_the_committed_register_is_exactly_what_the_generator_writes() -> None:
    """Byte identity without the binary: the committed file is the generator's own output for its own content."""
    committed = (ROOT / REGISTER).read_text(encoding="utf-8")
    generator = _generator()
    assert generator.render(json.loads(committed)) == committed
    assert render_register(json.loads(committed)) == generator.render(json.loads(committed))


def test_regenerating_from_the_pinned_binary_gives_the_committed_file_back(tmp_path: Path) -> None:
    """The real regeneration: the pinned binary in, the committed register out, byte for byte."""
    # The repo's convention for a tool binary: an absolute path under the analyzer tool root, never PATH and never a
    # per-tool environment variable. The tool-e2e job installs the pinned binary at <root>/bin/trivy with
    # TRACEX_ANALYZER_TOOL_ROOT set, and that job fails a skip whose reason does not name a credential, so this test has
    # to find the binary and run there rather than skip quietly.
    binary = TOOL_ROOT / "bin" / "trivy"
    if not binary.is_file():
        pytest.skip(tool_reason("trivy", root=TOOL_ROOT))
    out = tmp_path / REGISTER.name
    finished = subprocess.run([os.sys.executable, str(ROOT / "tools" / "extract_trivy_checks.py"),
                               "--binary", str(binary), "--out", str(out)],
                              capture_output=True, text=True, check=False)
    assert finished.returncode == 0, finished.stderr
    assert out.read_bytes() == (ROOT / REGISTER).read_bytes()


def test_the_generator_reads_the_binary_and_refuses_rather_than_writes_a_short_register(tmp_path: Path) -> None:
    generator = _generator()
    data = (b"# METADATA\n# title: latest tag used\n# custom:\n#   id: DS-0001\n#   severity: MEDIUM\n"
            b"package builtin.dockerfile.DS001\n")
    blocks = [generator.parse_block(data, start) for start in generator.metadata_offsets(data)]
    assert [row["id"] for row in generator.check_rows(blocks)] == ["DS-0001"]
    assert generator.check_rows(blocks)[0]["category"] == "dockerfile"

    with pytest.raises(generator.ExtractionError, match="did not report a version"):
        generator.document_for(Path("trivy"), data, blocks, None, None)
    with pytest.raises(generator.ExtractionError, match="no checks were found"):
        generator.document_for(Path("trivy"), b"", [], VERSION, None)
    with pytest.raises(generator.ExtractionError, match="which this binary does not carry"):
        generator.document_for(Path("trivy"), data, blocks, VERSION, None)


def _register_text(**override: object) -> str:
    document = json.loads((ROOT / REGISTER).read_text(encoding="utf-8"))
    for key, value in override.items():
        document["header"][key] = value
    return json.dumps(document, indent=1, ensure_ascii=False)


def _tree(tmp_path: Path, text: str | None = None) -> Path:
    (tmp_path / CONCEPTS_FILE).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / CONCEPTS_FILE, tmp_path / CONCEPTS_FILE)
    path = tmp_path / REGISTER
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_register_text() if text is None else text, encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize(("override", "message"), [
    ({"version": None}, "names no binary"),
    ({"version": "0.76.0"}, "was generated from trivy"),
    ({"sha256": "not-a-digest"}, "not the digest of the pinned binary"),
    ({"size_bytes": 0}, "not a byte count"),
    ({"vcs_revision": "not-a-revision"}, "not the commit the binary was built from"),
    ({"vcs_time": None}, "the binary's build has no recorded date"),
    ({"checks_source": ""}, "where the checks came from is unknown"),
    ({"count": 4}, "and the register lists"),
    ({"deprecated_count": 0}, "rows say deprecated"),
])
def test_a_register_that_cannot_be_verified_is_refused(tmp_path: Path, override: dict, message: str) -> None:
    with pytest.raises(TrivyChecksUnavailable, match=message):
        read_concepts(_tree(tmp_path, _register_text(**override)))


def test_a_missing_register_is_refused_rather_than_read_as_nothing_to_check(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    (root / REGISTER).unlink()
    with pytest.raises(TrivyChecksUnavailable, match="the pinned binary's register is missing"):
        read_concepts(root)


def test_a_register_that_holds_no_checks_is_refused(tmp_path: Path) -> None:
    document = json.loads((ROOT / REGISTER).read_text(encoding="utf-8"))
    document["checks"] = []
    with pytest.raises(TrivyChecksUnavailable, match="holds no checks"):
        read_concepts(_tree(tmp_path, json.dumps(document, indent=1, ensure_ascii=False)))


def test_an_id_the_register_does_not_hold_is_refused(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    document = json.loads((root / CONCEPTS_FILE).read_text(encoding="utf-8"))
    document["concepts"][0]["checks"] = ["DS-9999"]
    (root / CONCEPTS_FILE).write_text(json.dumps(document, indent=2), encoding="utf-8")
    with pytest.raises(TrivyChecksUnavailable, match="is not a check id the 0.77.0 register holds"):
        read_concepts(root)


def test_a_concept_without_its_four_fixture_lines_is_refused(tmp_path: Path) -> None:
    root = _tree(tmp_path)
    document = json.loads((root / CONCEPTS_FILE).read_text(encoding="utf-8"))
    del document["concepts"][0]["fixtures"]["near_miss"]
    (root / CONCEPTS_FILE).write_text(json.dumps(document, indent=2), encoding="utf-8")
    with pytest.raises(TrivyChecksUnavailable, match="four fixture lines"):
        read_concepts(root)
