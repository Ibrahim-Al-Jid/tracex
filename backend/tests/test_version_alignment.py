"""One version string: pyproject, the package and the API title must agree (R1 release alignment)."""
from __future__ import annotations

import tomllib
from pathlib import Path

from tests.test_api_flow import env  # noqa: F401  (fixture)

import tracex


def test_pyproject_package_and_api_report_the_same_version(env) -> None:  # noqa: ANN001, F811
    pyproject = tomllib.loads((Path(__file__).resolve().parents[1] / "pyproject.toml").read_text())
    eng, _, login = env
    cl, _ = login("ver")
    assert pyproject["project"]["version"] == tracex.__version__ == cl.get("/v1/openapi.json").json()["info"]["version"]
