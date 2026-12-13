"""Nothing in the web app reads or writes a per-connection model preference any more.

`modules/models/preference.ts` read `localStorage["tracex-model:<id>"]`, the project review screen used it to preselect a
model, and no part of the app ever wrote the key: the only value the read could return was one an older build or a person
left in the browser. The read is gone and the screen falls back to the account's default model, which is a choice the
server actually stores.

This scan lives in the backend suite because the frontend's tsconfig loads no node types, so a source scan cannot
typecheck there. It is the same shape as `test_agent_run_writers.py`: the rule is a statement about the source, and a new
reader or writer fails it the moment it appears rather than being caught by a list someone has to remember to update.
"""

from __future__ import annotations

from pathlib import Path

FRONTEND = Path(__file__).resolve().parents[2] / "frontend" / "src"
KEY = "tracex-model"


def test_no_module_reads_or_writes_a_stored_model_preference() -> None:
    offenders = [
        path.relative_to(FRONTEND).as_posix()
        for path in sorted(FRONTEND.rglob("*"))
        if path.suffix in {".ts", ".tsx"} and KEY in path.read_text(encoding="utf-8")
    ]
    assert offenders == [], f"a stored model preference is back in {offenders}"
