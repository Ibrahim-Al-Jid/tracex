"""The ``declared`` section: what the owner declared, and which of it may describe an earlier state.

E1.4 asks for a report that carries the declared inputs beside the observed findings, with a ``stale`` flag on a
declaration captured before the source version the review read. The flag is a comparison between two timestamps the
body itself carries, so a reader can recompute it, and an item with no capture time is not stale: nothing says it is
old, and calling it stale would be a guess.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import create_engine, text
from tests.helpers import make_world

from tracex.engine.stages.publish import _declared_bytes, _declared_inputs
from tracex.modules.reviews.projection import (
    DECLARED_BYTES_MISMATCH,
    DECLARED_BYTES_UNREADABLE,
    DECLARED_BYTES_UNREADABLE_NOTE,
    DECLARED_BYTES_VERIFIED,
    DECLARED_DIGEST_MISMATCH_NOTE,
    DECLARED_STALE_NOTE,
    DeclaredItem,
    declared_section,
)

SOURCE = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)


def _observation(captured_at: datetime | None, label: str = "aws-inventory") -> DeclaredItem:
    return DeclaredItem(kind="observation", label=label, source=label, digest="a" * 64, captured_at=captured_at,
                        environment="production")


def test_an_observation_captured_before_the_source_version_is_stale_and_says_so() -> None:
    section = declared_section([_observation(SOURCE - timedelta(days=1))], SOURCE)
    row = section["items"][0]
    assert row["stale"] is True and row["stale_note"] == DECLARED_STALE_NOTE
    assert section["stale"] is True and section["stale_note"] == DECLARED_STALE_NOTE


def test_an_observation_captured_after_the_source_version_is_current() -> None:
    section = declared_section([_observation(SOURCE + timedelta(hours=1))], SOURCE)
    assert section["items"][0]["stale"] is False and section["items"][0]["stale_note"] is None
    assert section["stale"] is False and section["stale_note"] is None


def test_an_item_with_no_capture_time_is_not_called_stale() -> None:
    """Nothing says an undated declaration is old, so the flag is false rather than a guess."""
    section = declared_section([DeclaredItem(kind="openapi", label="api.yaml", digest="b" * 64)], SOURCE)
    assert section["items"][0]["stale"] is False and section["items"][0]["stale_note"] is None
    assert section["items"][0]["captured_at"] is None


def test_a_contract_that_entered_before_the_source_snapshot_is_stale() -> None:
    """A contract uploaded before the code changed may no longer describe the code, and the flag is why it is shown."""
    contract = DeclaredItem(kind="openapi", label="api.yaml", digest="b" * 64, captured_at=SOURCE - timedelta(days=2))
    row = declared_section([contract], SOURCE)["items"][0]
    assert row["stale"] is True and row["stale_note"] == DECLARED_STALE_NOTE


def test_a_contract_that_entered_after_the_source_snapshot_is_current() -> None:
    contract = DeclaredItem(kind="openapi", label="api.yaml", digest="b" * 64, captured_at=SOURCE + timedelta(minutes=5))
    row = declared_section([contract], SOURCE)["items"][0]
    assert row["stale"] is False and row["stale_note"] is None


def test_the_section_is_stale_when_any_row_is() -> None:
    section = declared_section([_observation(SOURCE + timedelta(hours=1), "new"), _observation(SOURCE - timedelta(days=2), "old")],
                               SOURCE)
    assert [row["stale"] for row in section["items"]] == [False, True]
    assert section["stale"] is True


def test_rows_are_ordered_by_kind_then_label() -> None:
    """Two runs of one snapshot write the same document, so the order cannot come from the order the rows were read in."""
    items = [DeclaredItem(kind="policy", label="b.yaml"), DeclaredItem(kind="openapi", label="z.yaml"),
             DeclaredItem(kind="openapi", label="a.yaml")]
    assert [row["label"] for row in declared_section(items, SOURCE)["items"]] == ["a.yaml", "z.yaml", "b.yaml"]


def test_a_policy_whose_bytes_verified_and_that_is_current_is_not_stale() -> None:
    """The bytes were read and hashed to the recorded digest, so the row is current and carries the size it recorded."""
    item = DeclaredItem(kind="policy", label="p.md", digest="a" * 64, captured_at=SOURCE + timedelta(hours=1),
                        bytes_state=DECLARED_BYTES_VERIFIED, size_bytes=12)
    row = declared_section([item], SOURCE)["items"][0]
    assert row["stale"] is False and row["stale_note"] is None
    assert row["size_bytes"] == 12


def test_a_policy_whose_bytes_did_not_match_its_digest_is_stale_and_says_why() -> None:
    """A file replaced under its row is named: stale, with the sentence about the bytes, not the sentence about age."""
    item = DeclaredItem(kind="policy", label="p.md", digest="a" * 64, bytes_state=DECLARED_BYTES_MISMATCH,
                        size_bytes=12)
    section = declared_section([item], SOURCE)
    row = section["items"][0]
    assert row["stale"] is True and row["stale_note"] == DECLARED_DIGEST_MISMATCH_NOTE
    assert section["stale"] is True and section["stale_note"] == DECLARED_DIGEST_MISMATCH_NOTE


def test_a_policy_that_is_old_and_mismatched_says_the_bytes_did_not_match() -> None:
    """Two faults at once: the harder one is the one the row names, because a recent file can still be the wrong one."""
    item = DeclaredItem(kind="policy", label="p.md", digest="a" * 64, captured_at=SOURCE - timedelta(days=3),
                        bytes_state=DECLARED_BYTES_MISMATCH)
    row = declared_section([item], SOURCE)["items"][0]
    assert row["stale"] is True and row["stale_note"] == DECLARED_DIGEST_MISMATCH_NOTE


def test_a_policy_whose_bytes_could_not_be_read_is_stale_and_says_which_fault() -> None:
    """An object that is gone, or a store that would not answer, is not a mismatch and must not be reported as one."""
    item = DeclaredItem(kind="policy", label="p.md", digest="a" * 64, bytes_state=DECLARED_BYTES_UNREADABLE)
    row = declared_section([item], None)["items"][0]
    assert row["stale"] is True and row["stale_note"] == DECLARED_BYTES_UNREADABLE_NOTE


def test_the_section_names_the_worst_fault_any_of_its_rows_found() -> None:
    """One sentence for the section, chosen in a fixed order, so two runs of one body read the same way."""
    items = [DeclaredItem(kind="policy", label="a.md", bytes_state=DECLARED_BYTES_MISMATCH),
             _observation(SOURCE - timedelta(days=2))]
    section = declared_section(items, SOURCE)
    assert [row["stale"] for row in section["items"]] == [True, True]
    assert section["stale_note"] == DECLARED_DIGEST_MISMATCH_NOTE


class _RefusingStore:
    """A store that fails the test when something with no stored bytes is read from it."""

    def get_verified(self, key: str, version: str, expected_digest: str) -> bytes:
        raise AssertionError(f"read {key!r} {version!r}, which has no bytes recorded for it")


def test_an_item_with_no_stored_bytes_is_left_unread() -> None:
    """Only a policy with a version to read is read: an observation is a record, and a policy with no key is not a file."""
    items = [DeclaredItem(kind="observation", label="aws-inventory", digest="a" * 64),
             DeclaredItem(kind="policy", label="p.md", digest="b" * 64)]
    assert _declared_bytes(_RefusingStore(), items) == items  # type: ignore[arg-type]


def test_a_report_with_a_contract_and_an_observation_carries_both(migrated_url: str) -> None:
    """E1.4's completion condition: a scope holding contracts and an observation renders all of them, dated."""
    engine = create_engine(migrated_url)
    world = make_world(engine, with_artifact_version=True)
    older = datetime.now(UTC) - timedelta(days=5)
    with engine.begin() as c:
        for label, created_at, digest in (("api-old.yaml", older, "c" * 64), ("api-new.yaml", None, "e" * 64)):
            version = _contract(c, world, label, digest, created_at)
            c.execute(
                text("INSERT INTO scope_artifacts(project_id,run_id,scope_id,artifact_version_id,role) "
                     "VALUES (:p,:r,:s,:v,'declared')"),
                {"p": world["project_id"], "r": world["run_id"], "s": world["scope_id"], "v": version},
            )
        c.execute(
            text("INSERT INTO imported_observations(project_id,asset_id,source,captured_at,environment,content,"
                 "content_digest,content_digest_serialization,content_bytes,record_count) "
                 "VALUES (:p,:a,'aws-inventory',:c,'production','{}'::jsonb,:d,'jcs-rfc8785-v1',2,0)"),
            {"p": world["project_id"], "a": world["asset_id"], "c": datetime.now(UTC) - timedelta(days=3),
             "d": "d" * 64},
        )
    with engine.connect() as c:
        items, source_created = _declared_inputs(c, world["project_id"], world["asset_id"], world["scope_id"],
                                                 world["artifact_version_id"])
    engine.dispose()
    assert {item.kind for item in items} == {"openapi", "observation"}, "both contracts and the observation reach it"
    rows = {row["label"]: row for row in declared_section(items, source_created)["items"]}
    assert rows["api-old.yaml"]["captured_at"] is not None, "the publish path dates a contract by its artifact version"
    assert rows["api-old.yaml"]["stale"] is True and rows["api-old.yaml"]["stale_note"] == DECLARED_STALE_NOTE
    assert rows["api-new.yaml"]["stale"] is False and rows["api-new.yaml"]["stale_note"] is None
    assert rows["aws-inventory"]["environment"] == "production" and rows["aws-inventory"]["stale"] is True


def _contract(c, world, label, digest, created_at):  # noqa: ANN001, ANN202
    """A contract the owner uploaded, as its artifact version. The table is append-only, so it is dated on insert."""
    artifact = c.execute(
        text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'openapi',:l) RETURNING id"),
        {"p": world["project_id"], "a": world["asset_id"], "l": label},
    ).scalar_one()
    values = {"p": world["project_id"], "a": artifact, "d": digest}
    if created_at is None:
        return c.execute(
            text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                 "VALUES (:p,:a,:k,'v1',:d,10) RETURNING id"),
            {**values, "k": label},
        ).scalar_one()
    return c.execute(
        text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes,"
             "created_at) VALUES (:p,:a,:k,'v1',:d,10,:t) RETURNING id"),
        {**values, "k": label, "t": created_at},
    ).scalar_one()
