"""D7: a model request holds only allowed files, each under the 2 MiB per-file cap (NFR-007, TEST-012).

Every refusal is asserted on its fixed code, and on the fact that nothing the file held is in the error.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from tracex.agents.models.scope import (
    CODE_SHARING_DISABLED,
    FILE_TOO_LARGE,
    GENERATED_OR_VENDORED,
    NOT_REQUESTED,
    UNSUPPORTED_LANGUAGE,
    ScopeViolation,
    plan_files,
    read_model_file,
    redact_text,
)
from tracex.core.limits import load_limits
from tracex.core.snapshot import Snapshot, SnapshotFile
from tracex.modules.ingestion.snapshot import LANGUAGES, snapshot_digest

LIMITS = load_limits()
CAP = LIMITS.model_eligible_file_bytes
CANARY = "TXCANARY-source-text-424242"


def snapshot(root: Path, files: dict[str, bytes]) -> Snapshot:
    """A snapshot built the way extract_zip builds one, without a ZIP (a 2 MiB file would trip the ratio guard)."""
    entries: list[SnapshotFile] = []
    for path, data in files.items():
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        entries.append(SnapshotFile(path, hashlib.sha256(data).hexdigest(), len(data), LANGUAGES.get(Path(path).suffix.lower())))
    return Snapshot(root=root.resolve(), normalized_digest=snapshot_digest(entries), files=entries, exclusions=[])


def reasons(plan) -> dict[str, str]:  # type: ignore[no-untyped-def]
    return {e.path: e.reason for e in plan.excluded}


def code_violation(snap, plan, path) -> str:  # type: ignore[no-untyped-def]
    with pytest.raises(ScopeViolation) as raised:
        read_model_file(snap, plan, path)
    assert CANARY not in str(raised.value) and raised.value.args == (raised.value.code,)
    return raised.value.code


def test_the_cap_is_the_limits_value_and_two_mebibytes() -> None:
    assert CAP == 2 * 1024 * 1024


def test_a_file_at_the_cap_is_sent_and_one_byte_over_is_not(tmp_path) -> None:
    at_cap = b"a" * (CAP - 1) + b"\n"
    snap = snapshot(tmp_path, {"at.js": at_cap, "over.js": at_cap + b"x"})
    plan = plan_files(snap.files, LIMITS.model_eligible_file_bytes, share_code=True)
    assert [f.path for f in plan.eligible] == ["at.js"]
    assert reasons(plan) == {"over.js": FILE_TOO_LARGE}
    assert read_model_file(snap, plan, "at.js").size == CAP
    assert code_violation(snap, plan, "over.js") == "file_not_allowed"


def test_the_cap_follows_the_configured_limit(tmp_path) -> None:
    small = LIMITS.model_copy(update={"model_eligible_file_bytes": 10})
    snap = snapshot(tmp_path, {"a.js": b"0123456789", "b.js": b"01234567890"})
    plan = plan_files(snap.files, small.model_eligible_file_bytes, share_code=True)
    assert [f.path for f in plan.eligible] == ["a.js"] and reasons(plan) == {"b.js": FILE_TOO_LARGE}


def test_a_file_that_grew_after_the_inventory_is_refused_on_its_real_size(tmp_path) -> None:
    snap = snapshot(tmp_path, {"a.js": b"const a = 1;\n"})
    plan = plan_files(snap.files, LIMITS.model_eligible_file_bytes, share_code=True)
    assert plan.eligible, "the inventory said it was small"
    (tmp_path / "a.js").write_bytes(b"x" * (CAP + 1))
    assert code_violation(snap, plan, "a.js") == FILE_TOO_LARGE


def test_a_file_that_changed_under_the_cap_is_refused_on_its_digest(tmp_path) -> None:
    snap = snapshot(tmp_path, {"a.js": b"const a = 1;\n"})
    plan = plan_files(snap.files, LIMITS.model_eligible_file_bytes, share_code=True)
    (tmp_path / "a.js").write_bytes(b"const a = 2;\n")
    assert code_violation(snap, plan, "a.js") == "file_changed"


def test_a_path_the_plan_does_not_hold_is_refused(tmp_path) -> None:
    snap = snapshot(tmp_path, {"a.js": b"1;\n"})
    (tmp_path.parent / "outside.js").write_text(CANARY)
    plan = plan_files(snap.files, LIMITS.model_eligible_file_bytes, share_code=True)
    for bad in ("../outside.js", "/etc/passwd", "missing.js", "a.js/../a.js", "nested/../a.js", ""):
        assert code_violation(snap, plan, bad) == "file_not_allowed", bad


def test_a_symlink_is_never_followed_even_when_the_plan_lists_the_path(tmp_path) -> None:
    secret = tmp_path.parent / "private.js"
    secret.write_text(f"const k = '{CANARY}';\n")
    snap = snapshot(tmp_path / "src", {"real.js": b"1;\n"})
    link = snap.root / "link.js"
    link.symlink_to(secret)
    data = secret.read_bytes()
    listed = [*snap.files, SnapshotFile("link.js", hashlib.sha256(data).hexdigest(), len(data), "javascript")]
    plan = plan_files(listed, LIMITS.model_eligible_file_bytes, share_code=True)
    assert "link.js" in plan.by_path(), "the inventory is not what stops this"
    assert code_violation(snap, plan, "link.js") in {"path_outside_snapshot", "file_unreadable"}


def test_a_symlink_to_another_file_inside_the_snapshot_is_not_followed_either(tmp_path) -> None:
    snap = snapshot(tmp_path, {"real.js": b"const a = 1;\n"})
    (snap.root / "alias.js").symlink_to(snap.root / "real.js")
    same = snap.files[0]
    alias = SnapshotFile("alias.js", same.digest, same.size, "javascript")
    plan = plan_files([*snap.files, alias], LIMITS.model_eligible_file_bytes, share_code=True)
    # The path is inside the root and the bytes match, so only O_NOFOLLOW stops it.
    assert code_violation(snap, plan, "alias.js") == "file_unreadable"
    assert read_model_file(snap, plan, "real.js").text == "const a = 1;\n"


def test_a_symlinked_directory_cannot_lead_out_of_the_snapshot(tmp_path) -> None:
    outside = tmp_path.parent / "outside_dir"
    outside.mkdir(exist_ok=True)
    (outside / "x.js").write_text(CANARY)
    snap = snapshot(tmp_path / "src", {"a.js": b"1;\n"})
    (snap.root / "d").symlink_to(outside, target_is_directory=True)
    data = (outside / "x.js").read_bytes()
    entry = SnapshotFile("d/x.js", hashlib.sha256(data).hexdigest(), len(data), "javascript")
    plan = plan_files([entry], LIMITS.model_eligible_file_bytes, share_code=True)
    assert code_violation(snap, plan, "d/x.js") == "path_outside_snapshot"


def test_a_directory_or_fifo_is_not_a_file(tmp_path) -> None:
    snap = snapshot(tmp_path, {"a.js": b"1;\n"})
    os.mkfifo(tmp_path / "pipe.js")
    entry = SnapshotFile("pipe.js", hashlib.sha256(b"").hexdigest(), 0, "javascript")
    plan = plan_files([entry], LIMITS.model_eligible_file_bytes, share_code=True)
    assert code_violation(snap, plan, "pipe.js") in {"file_unreadable"}


def test_code_sharing_off_excludes_every_file(tmp_path) -> None:
    snap = snapshot(tmp_path, {"a.js": b"1;\n", "b.ts": b"2;\n"})
    plan = plan_files(snap.files, LIMITS.model_eligible_file_bytes, share_code=False)
    assert plan.eligible == () and set(reasons(plan).values()) == {CODE_SHARING_DISABLED}
    assert code_violation(snap, plan, "a.js") == "file_not_allowed"


def test_only_requested_paths_are_eligible_and_an_empty_request_sends_nothing(tmp_path) -> None:
    snap = snapshot(tmp_path, {"a.js": b"1;\n", "b.js": f"// {CANARY}\n".encode()})
    plan = plan_files(snap.files, LIMITS.model_eligible_file_bytes, share_code=True, requested={"a.js"})
    assert [f.path for f in plan.eligible] == ["a.js"] and reasons(plan) == {"b.js": NOT_REQUESTED}
    assert code_violation(snap, plan, "b.js") == "file_not_allowed"
    assert plan_files(snap.files, LIMITS.model_eligible_file_bytes, share_code=True, requested=set()).eligible == ()


def test_unsupported_generated_and_vendored_files_are_excluded_with_a_reason(tmp_path) -> None:
    snap = snapshot(tmp_path, {
        "src/a.js": b"1;\n", "package-lock.json": b"{}", "README.md": b"hi", "node_modules/x/i.js": b"1;",
        "dist/bundle.js": b"1;", "src/app.min.js": b"1;", "types.d.ts": b"export {};", "build/o.ts": b"1;",
    })
    plan = plan_files(snap.files, LIMITS.model_eligible_file_bytes, share_code=True)
    assert [f.path for f in plan.eligible] == ["src/a.js"]
    assert reasons(plan) == {
        "package-lock.json": UNSUPPORTED_LANGUAGE, "README.md": UNSUPPORTED_LANGUAGE,
        "node_modules/x/i.js": GENERATED_OR_VENDORED, "dist/bundle.js": GENERATED_OR_VENDORED,
        "src/app.min.js": GENERATED_OR_VENDORED, "types.d.ts": GENERATED_OR_VENDORED, "build/o.ts": GENERATED_OR_VENDORED,
    }


def test_a_file_that_is_not_utf8_is_refused(tmp_path) -> None:
    snap = snapshot(tmp_path, {"a.js": b"\xff\xfe\x00bad"})
    plan = plan_files(snap.files, LIMITS.model_eligible_file_bytes, share_code=True)
    assert code_violation(snap, plan, "a.js") == "not_utf8"


def test_the_plan_is_deterministic_whatever_the_inventory_order(tmp_path) -> None:
    snap = snapshot(tmp_path, {"b.js": b"1;", "a.js": b"1;", "c.md": b"x"})
    cap = LIMITS.model_eligible_file_bytes
    assert plan_files(snap.files, cap, share_code=True) == plan_files(reversed(snap.files), cap, share_code=True)


@pytest.mark.parametrize("secret", [
    "sk-live_abcdefghijklmnop1234", "sk-ant-api03-abcdefghijklmnopqrstu", "sk-or-v1-0123456789abcdef0123",
    "AKIAABCDEFGHIJKLMNOP", "AIzaSyA-abcdefghijklmnopqrstuvwxyz0123", "ghp_abcdefghijklmnopqrstuvwxyz0123456789",
    "Bearer abcdefghijklmnop", CANARY,
])
def test_secret_shapes_in_an_allowed_file_are_replaced_before_the_text_leaves(tmp_path, secret) -> None:
    snap = snapshot(tmp_path, {"a.js": f"const k = '{secret}';\nrun(k);\n".encode()})
    plan = plan_files(snap.files, LIMITS.model_eligible_file_bytes, share_code=True)
    f = read_model_file(snap, plan, "a.js")
    assert secret not in f.text and "[REDACTED]" in f.text and f.redactions == 1
    assert "run(k);" in f.text, "only the value goes, the code stays"
    assert secret not in repr(f) and f.text not in repr(f)
    assert redact_text("nothing to hide here") == ("nothing to hide here", 0)





