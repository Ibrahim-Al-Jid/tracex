"""Where the detection knowledge sits and what files make it up.

These four facts are what the catalogue and the licence register both need, and nothing else: a folder name, the two
suffixes a rule file can carry, and the dotfile names a scanner reads its config from. They live here, in a module that
imports nothing from this package, because the register has to read them and the catalogue has to read the register: with
them inside the catalogue, the register imported the catalogue and the catalogue could only reach the register from
inside a function. A deferred import is a cycle that has not been fixed, and it hides the next one.
"""

from __future__ import annotations

from pathlib import Path

ENGINE_DIR = "catalog"
# A tool's rule files are YAML, and a tool whose behaviour a config file changes keeps that file in the same folder:
# gitleaks reads TOML. Both are digested, because a config change has to change the digest the cache keys on, while only
# the YAML files define rules.
RULE_SUFFIXES = (".yml", ".yaml")
CONFIG_SUFFIXES = (".toml",)
# A config file can also be a dotfile with no suffix at all: trivy reads .trivyignore, and a dotfile that changes what a
# scanner reports is as much a part of the record as a TOML file is. Listed by name, because there is no suffix to match.
CONFIG_NAMES = (".trivyignore",)
DIGESTED_SUFFIXES = RULE_SUFFIXES + CONFIG_SUFFIXES


def engine_root(root: Path) -> Path:
    """The one folder the detection knowledge lives in."""
    return root / ENGINE_DIR
