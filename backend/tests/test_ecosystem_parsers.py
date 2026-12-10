"""The three ecosystems step 1.1 adds, and the parsers that read them.

The vocabulary is data and the parsers are code, so the two are held together: every format the file names has a parser
and no parser is orphaned (``test_ecosystems_vocabulary.py``), and here each new format is read from a lockfile shaped
the way its ecosystem writes one. A lockfile that cannot be read is an error, never an empty inventory: a dependency
scan that reports zero packages from a file it could not parse is a false clean.
"""

from __future__ import annotations

import pytest

from tracex.deterministic.vocabulary import ecosystems
from tracex.modules.dependencies.lockfiles import LockfileError, parse_lockfile

GO_SUM = """github.com/pkg/errors v0.9.1 h1:FEBLx1zS214owpjy7qsBeixbURkuhQAwrK5UwLGTwt4=
github.com/pkg/errors v0.9.1/go.mod h1:bwawxfHBFNV+L2hUp1rHADufV3IMtnDRdf1r5NINEl0=
golang.org/x/text v0.3.7 h1:olpwvP2KacW1ZWvsR7e0h1Q2tXrgaBhCJr7YzWb1D0s=
"""

CARGO_LOCK = """version = 3

[[package]]
name = "serde"
version = "1.0.197"

[[package]]
name = "tokio"
version = "1.36.0"
"""

MAVEN_POM = """<project xmlns="http://maven.apache.org/POM/4.0.0">
  <dependencyManagement><dependencies>
    <dependency><groupId>org.slf4j</groupId><artifactId>slf4j-api</artifactId><version>2.0.12</version></dependency>
  </dependencies></dependencyManagement>
  <dependencies>
    <dependency><groupId>com.google.guava</groupId><artifactId>guava</artifactId><version>33.0.0-jre</version></dependency>
    <dependency><groupId>org.example</groupId><artifactId>managed</artifactId><version>${project.version}</version></dependency>
  </dependencies>
</project>"""


def test_the_engine_names_seven_ecosystems() -> None:
    assert set(ecosystems().lockfiles) == {"npm", "yarn", "pnpm", "pypi", "go", "cargo", "maven"}


def test_go_sum_inventories_each_module_once_and_skips_the_go_mod_line() -> None:
    inventory = parse_lockfile("go.sum", GO_SUM)
    assert inventory.packages == (("github.com/pkg/errors", "v0.9.1"), ("golang.org/x/text", "v0.3.7"))


def test_cargo_lock_reads_every_package_table() -> None:
    inventory = parse_lockfile("Cargo.lock", CARGO_LOCK)
    assert inventory.lockfile_version == 3
    assert inventory.packages == (("serde", "1.0.197"), ("tokio", "1.36.0"))


def test_a_pom_inventories_its_dependencies_and_skips_a_property_version() -> None:
    inventory = parse_lockfile("pom.xml", MAVEN_POM)
    assert inventory.packages == (("com.google.guava:guava", "33.0.0-jre"), ("org.slf4j:slf4j-api", "2.0.12"))


@pytest.mark.parametrize("declaration", [
    '<!DOCTYPE project SYSTEM "http://example.invalid/project.dtd">',
    '<!ENTITY xxe SYSTEM "file:///etc/passwd">',
])
def test_a_pom_declaring_a_document_type_or_an_entity_is_refused(declaration: str) -> None:
    """The parse is the standard library's, so the one thing that makes it dangerous is refused before it runs."""
    with pytest.raises(LockfileError, match="document type or entity declaration"):
        parse_lockfile("pom.xml", f'<?xml version="1.0"?>\n{declaration}\n<project></project>')


def test_an_oversized_pom_is_refused_before_it_is_parsed() -> None:
    """The reader is handed the whole file and nothing upstream caps it, so the pom reader caps it itself."""
    padding = "<!--" + ("x" * 4_000_001) + "-->"
    with pytest.raises(LockfileError, match="too large to read"):
        parse_lockfile("pom.xml", f"<project>{padding}</project>")


@pytest.mark.parametrize(("name", "content"), [
    ("go.sum", "not a sum line at all\n"),
    ("Cargo.lock", "[[package]\nname = broken"),
    ("pom.xml", "<project><dependency><groupId>a</groupId></dependency></project>"),
])
def test_a_lockfile_that_cannot_be_read_is_an_error_not_an_empty_inventory(name: str, content: str) -> None:
    with pytest.raises(LockfileError):
        parse_lockfile(name, content)
