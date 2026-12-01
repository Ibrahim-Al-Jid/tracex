"""Write (or --check) the OpenAPI contract generated from the application. No database connection is made."""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

from pydantic import SecretStr
from sqlalchemy import create_engine

from tracex.api.app import create_app
from tracex.core.limits import load_limits, repo_root
from tracex.core.settings import Settings

TARGET = repo_root() / "contracts" / "openapi" / "tracex-r1.openapi.json"


def render() -> str:
    with tempfile.TemporaryDirectory() as d:
        settings = Settings(session_secret=SecretStr("x" * 40), secret_store_dir=Path(d) / "s", object_store_dir=Path(d) / "o")
        app = create_app(create_engine("postgresql+psycopg://u:p@localhost/none"), settings, load_limits())
        return json.dumps(app.openapi(), indent=2, sort_keys=True) + "\n"


def main() -> int:
    text = render()
    if "--check" in sys.argv:
        if not TARGET.exists() or TARGET.read_text() != text:
            print("OpenAPI contract is out of date. Run: python backend/scripts/export_openapi.py", file=sys.stderr)
            return 1
        return 0
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
