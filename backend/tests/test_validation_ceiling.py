"""The validation ceiling: which capabilities can reach `validated` today (docs/records/validation-ceiling.md).

`validated` needs evidence level E3, and E3 needs every capability behind the candidate to be `supported`. Seventy-five
are: five promoted on 6 and 7 December 2026 (CAP-WK-001-express-session, CAP-WK-002-pypi-lockfile,
CAP-WK-025-aws-access-token, CAP-WK-017-npm-non-registry-dependency, CAP-WK-016-cors-any-origin-credentials), fifteen
more on the recorded scans of 10 December 2026, twenty-seven on the E3.3 scans of 22 December 2026, and twenty-eight on
the scans of 26 December 2026
(docs/records/live-runs/2026-12-26-phase3-promotion-scans.md). The remaining three capabilities are still `implemented`,
each with its reason in that record. This test pins the exact promoted set so a further promotion cannot
happen silently: it fails, and whoever promotes a capability updates the record with it.
"""
from __future__ import annotations

from pathlib import Path

from tracex.deterministic.adjudicate import validation
from tracex.deterministic.catalog import SUPPORT_STATES, load_registry

ROOT = Path(__file__).resolve().parents[2]

LOC = {"path": "app.js", "start_line": 3, "end_line": 3}


def _states() -> dict[str, str]:
    return {cid: rec["support_state"] for cid, rec in load_registry().capabilities.items()}


PROMOTED = {"CAP-WK-001-express-session": "supported", "CAP-WK-002-pypi-lockfile": "supported",
            "CAP-WK-025-aws-access-token": "supported", "CAP-WK-017-npm-non-registry-dependency": "supported",
            "CAP-WK-016-cors-any-origin-credentials": "supported"}

PROMOTED.update({cap: "supported" for cap in (
    "CAP-WK-014-django-cookie-httponly",
    "CAP-WK-014-flask-cookie-httponly",
    "CAP-WK-015-django-debug",
    "CAP-WK-015-flask-debug",
    "CAP-WK-027-kubernetes-use-specific-tags",
    "CAP-WK-033-kubernetes-no-mounted-hostpath",
    "CAP-WK-033-kubernetes-no-privileged-containers",
    "CAP-WK-034-kubernetes-no-auto-mount-service-token",
    "CAP-WK-035-gcp-api-key",
    "CAP-WK-036-github-fine-grained-pat",
    "CAP-WK-036-github-pat",
    "CAP-WK-036-gitlab-pat",
    "CAP-WK-037-private-key",
    "CAP-WK-038-connection-uri-password",
    "CAP-WK-039-aws-s3-block-public-acls",
    "CAP-WK-001-django-cookie-secure",
    "CAP-WK-001-flask-cookie-secure",
    "CAP-WK-028-dockerfile-remote-add",
    "CAP-WK-029-dockerfile-download-execute",
    "CAP-WK-041-shell-command-built-string",
    "CAP-WK-042-code-evaluated-from-value",
    "CAP-WK-043-sql-statement-built-strings",
    "CAP-WK-044-html-response-unencoded",
    "CAP-WK-045-archive-extract-entry-paths",
    "CAP-WK-046-upload-served-scriptable-ext",
    "CAP-WK-047-exception-detail-to-client",
    "CAP-WK-048-failure-path-fails-open",
    "CAP-WK-049-request-path-built-filename",
    "CAP-WK-050-unsafe-object-loader-untrusted",
    "CAP-WK-051-authz-from-client-role",
    "CAP-WK-052-request-url-outbound",
    "CAP-WK-053-csrf-exempt-route",
    "CAP-WK-054-session-cookie-samesite-none",
    "CAP-WK-055-django-secret-key-literal",
    "CAP-WK-056-allowed-hosts-wildcard",
    "CAP-WK-057-transport-security-off",
    "CAP-WK-058-password-hasher-md5-or-sha1",
    "CAP-WK-059-password-validation-off",
    "CAP-WK-060-drf-view-drops-authentication",
    "CAP-WK-061-authentication-middleware-missing",
    "CAP-WK-085-route-without-auth-guard",
    "CAP-WK-086-route-without-authz-check",
    "CAP-WK-025-generic-api-key",
    "CAP-WK-027-dockerfile-use-specific-tags",
    "CAP-WK-030-aws-ecs-no-plaintext-secrets",
    "CAP-WK-031-aws-ec2-no-public-ingress-acl",
    "CAP-WK-031-aws-ec2-no-public-ingress-sgr",
    "CAP-WK-039-aws-s3-no-public-access-with-acl",
    "CAP-WK-002-cargo-lockfile",
    "CAP-WK-002-go-mod",
    "CAP-WK-002-maven-pom",
    "CAP-WK-002-npm-lockfile",
    "CAP-WK-002-pnpm-lockfile",
    "CAP-WK-002-poetry-lockfile",
    "CAP-WK-002-yarn-lockfile",
    "CAP-WK-003-npm-lifecycle-script",
    "CAP-WK-003-npm-unpinned-range",
    "CAP-WK-014-express-session-httponly",
    "CAP-WK-015-errorhandler-unconditional",
    "CAP-WK-016-django-cors",
    "CAP-WK-016-fastify-cors",
    "CAP-WK-016-flask-cors",
    "CAP-WK-016-koa-cors",
    "CAP-WK-016-nestjs-cors",
    "CAP-WK-018-npm-insecure-lockfile-source",
    "CAP-WK-018-pypi-insecure-lockfile-source",
    "CAP-WK-019-npm-insecure-npmrc",
    "CAP-WK-020-pypi-insecure-index-url",
    "CAP-WK-021-pypi-install-hook",
    "CAP-WK-022-pypi-unpinned-range",
)})

def test_the_promoted_set_is_exactly_this() -> None:
    states = _states()
    assert states, "no capability records found"
    promoted = {cid: state for cid, state in states.items() if state == "supported"}
    assert promoted == PROMOTED, (
        "the set of `supported` capabilities changed, so docs/records/validation-ceiling.md has to record which one "
        "moved and on what evidence, and the live-run record with it: " + repr(promoted))


def test_every_other_capability_is_still_implemented() -> None:
    others = {cid: state for cid, state in _states().items() if cid not in PROMOTED}
    assert set(others.values()) == {"implemented"}, others


def test_every_promoted_capability_has_the_evidence_its_state_claims() -> None:
    registry = load_registry()
    for capability_id in sorted(PROMOTED):
        record = registry.capabilities[capability_id]
        assert (ROOT / record["fixtures"]["positive"]).is_dir(), capability_id
        assert (ROOT / record["fixtures"]["clean"]).is_dir(), capability_id
        assert record["limitations"], f"a supported capability has to state what it does not detect: {capability_id}"


def test_every_capability_state_is_on_the_ladder() -> None:
    assert set(_states().values()) <= set(SUPPORT_STATES)


def test_the_registry_reads_the_same_states_the_files_carry() -> None:
    reg = load_registry()
    assert {cid: cap["support_state"] for cid, cap in reg.capabilities.items()} == _states()


def test_an_implemented_capability_cannot_reach_e3() -> None:
    obs = {"kind": "rule_match", "rule_id": "r1", "weakness_id": "WK-001", "locator": dict(LOC), "payload": {},
           "capability": {"id": "CAP-1", "tool_id": "semgrep", "support_state": "implemented"}}
    subject = validation.Subject("WK-001", (obs,), {"app.js": 10}, frozenset({"app.js"}), frozenset({"r1"}))
    decision = validation.evaluate(subject)
    assert (decision.state, decision.level) == ("needs_review", "E2")
    assert any(p.name == "capability_supported" and p.state == "fail" for p in decision.predicates)


def test_a_supported_capability_is_what_opens_e3() -> None:
    obs = {"kind": "rule_match", "rule_id": "r1", "weakness_id": "WK-001", "locator": dict(LOC), "payload": {},
           "capability": {"id": "CAP-1", "tool_id": "semgrep", "support_state": "supported"}}
    subject = validation.Subject("WK-001", (obs,), {"app.js": 10}, frozenset({"app.js"}), frozenset({"r1"}))
    assert (validation.evaluate(subject).state, validation.evaluate(subject).level) == ("validated", "E3")
