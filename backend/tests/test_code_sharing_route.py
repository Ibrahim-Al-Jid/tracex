"""The account's code-sharing choice: read, change, audit, and effect on the next run (D7)."""

from __future__ import annotations

from sqlalchemy import text
from tests.test_api_flow import env  # noqa: F401
from tests.test_github_intake import world  # noqa: F401

from tracex.intelligence.orchestration import seam


def test_the_choice_is_off_until_the_owner_turns_it_on_and_can_be_turned_off(world):  # noqa: F811
    eng, store, stub, ready = world
    cl, h, cid, pid, aid = ready()
    assert cl.get("/v1/account/code-sharing").json() == {"share_code_with_models": False}
    assert seam.share_code_for_run(eng, pid) is False
    on = cl.put("/v1/account/code-sharing", json={"share_code_with_models": True}, headers=h)
    assert on.status_code == 200 and on.json() == {"share_code_with_models": True}
    assert cl.get("/v1/account/code-sharing").json() == {"share_code_with_models": True}
    assert seam.share_code_for_run(eng, pid) is True  # the next run reads the new value
    cl.put("/v1/account/code-sharing", json={"share_code_with_models": False}, headers=h)
    assert seam.share_code_for_run(eng, pid) is False


def test_a_change_is_audited_once_and_repeating_it_is_not(world):  # noqa: F811
    eng, store, stub, ready = world
    cl, h, *_ = ready()
    for _ in range(2):
        cl.put("/v1/account/code-sharing", json={"share_code_with_models": True}, headers=h)
    cl.put("/v1/account/code-sharing", json={"share_code_with_models": False}, headers=h)
    with eng.connect() as c:
        kinds = [r.event_type for r in c.execute(text(
            "SELECT event_type FROM audit_events WHERE event_type LIKE 'account.code_sharing%' ORDER BY occurred_at, id"))]
    assert kinds == ["account.code_sharing_on", "account.code_sharing_off"]


def test_one_account_cannot_change_another_and_bad_bodies_are_refused(world):  # noqa: F811
    eng, store, stub, ready = world
    a, ha, *_ = ready("a")
    b, hb, *_ = ready("b")
    a.put("/v1/account/code-sharing", json={"share_code_with_models": True}, headers=ha)
    assert b.get("/v1/account/code-sharing").json() == {"share_code_with_models": False}
    assert b.put("/v1/account/code-sharing", json={"share_code_with_models": "maybe"}, headers=hb).status_code == 422
    assert b.put("/v1/account/code-sharing", json={}, headers=hb).status_code == 422
    assert b.put("/v1/account/code-sharing", json={"share_code_with_models": True}).status_code == 403  # no CSRF/Origin
