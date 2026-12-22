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

from tracex.engine.stages.publish import _declared_inputs
from tracex.modules.reviews.projection import DECLARED_STALE_NOTE, DeclaredItem, declared_section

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


def test_a_report_with_a_contract_and_an_observation_carries_both(migrated_url: str) -> None:
    """E1.4's completion condition: a scope holding a contract and an observation renders both, and the old one is stale."""
    engine = create_engine(migrated_url)
    world = make_world(engine, with_artifact_version=True)
    contract_digest = "c" * 64
    with engine.begin() as c:
        contract = c.execute(
            text("INSERT INTO artifacts(project_id,asset_id,kind,label) "
                 "VALUES (:p,:a,'openapi','api.yaml') RETURNING id"),
            {"p": world["project_id"], "a": world["asset_id"]},
        ).scalar_one()
        version = c.execute(
            text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                 "VALUES (:p,:a,'k2','v1',:d,10) RETURNING id"),
            {"p": world["project_id"], "a": contract, "d": contract_digest},
        ).scalar_one()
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
    assert {item.kind for item in items} == {"openapi", "observation"}, "the contract and the observation both reach it"
    section = declared_section(items, source_created)
    rows = {row["kind"]: row for row in section["items"]}
    assert rows["openapi"]["label"] == "api.yaml" and rows["openapi"]["digest"] == contract_digest
    assert rows["observation"]["label"] == "aws-inventory" and rows["observation"]["environment"] == "production"
    assert rows["observation"]["stale"] is True and section["stale"] is True
    # The contract is dated by the artifact version it was uploaded as, so a contract that entered before the snapshot
    # this review read is stale, and one that entered after it is not.
    assert rows["openapi"]["captured_at"] is not None, "the publish path dates the contract from its artifact version"
    assert rows["openapi"]["stale"] is False
    with engine.begin() as c:
        c.execute(text("UPDATE artifact_versions SET created_at = :t WHERE id = :v"),
                  {"t": datetime.now(UTC) - timedelta(days=5), "v": version})
    engine.dispose()
    engine = create_engine(migrated_url)
    with engine.connect() as c:
        items, source_created = _declared_inputs(c, world["project_id"], world["asset_id"], world["scope_id"],
                                                 world["artifact_version_id"])
    engine.dispose()
    contract_row = {row["kind"]: row for row in declared_section(items, source_created)["items"]}["openapi"]
    assert contract_row["stale"] is True and contract_row["stale_note"] == DECLARED_STALE_NOTE
