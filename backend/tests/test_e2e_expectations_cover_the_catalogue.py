"""Every capability in the catalogue is either named by an end-to-end expectation or exempt with a reason.

Two e2e cases enumerate which checks execute, skip or do not apply on a tree they build. Both drifted twice while 1.4
and 1.5 added capabilities, and each drift cost a CI cycle to find. This is the invariant that turns the whole class
into one failure here: a capability added to the catalogue has to be named by the map or listed as an exemption with a
reason, so the decision is made when the capability lands rather than when CI notices.

An exemption is a claim about a specific tree, not a way to silence a check: the maps still assert the state each named
check carries, and a stale exemption - one naming a check the catalogue no longer has - fails too.
"""

from __future__ import annotations

from tests.test_pipeline_e2e import POSITIVE_FIXTURE_EXECUTED
from tests.test_rule_packs_e2e import NO_JAVASCRIPT_EXPECTED

from tracex.deterministic.catalog import load_registry

CAPABILITIES = set(load_registry().capabilities)

NO_JAVASCRIPT_EXPECTED_EXEMPT = {
    "CAP-WK-001-django-cookie-secure": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-001-flask-cookie-secure": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-014-django-cookie-httponly": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-014-flask-cookie-httponly": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-015-django-debug": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-015-flask-debug": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-016-django-cors": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-016-fastify-cors": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-016-flask-cors": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-016-koa-cors": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-016-nestjs-cors": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-018-pypi-insecure-lockfile-source": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-020-pypi-insecure-index-url": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-021-pypi-install-hook": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-022-pypi-unpinned-range": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-023-pypi-non-registry-dependency": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-026-dockerfile-root-user": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-027-dockerfile-use-specific-tags": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-027-kubernetes-use-specific-tags": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-030-aws-ecs-no-plaintext-secrets": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-030-dockerfile-do-not-pass-secrets": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-031-aws-ec2-no-public-ingress-acl": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-031-aws-ec2-no-public-ingress-sgr": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-033-kubernetes-no-mounted-hostpath": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-033-kubernetes-no-privileged-containers": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-034-kubernetes-no-auto-mount-service-token": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-039-aws-s3-block-public-acls": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-039-aws-s3-no-public-access-with-acl": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-028-dockerfile-remote-add": "not applicable: no Dockerfile in this tree",
    "CAP-WK-029-dockerfile-download-execute": "not applicable: no Dockerfile in this tree",
    "CAP-WK-054-session-cookie-samesite-none": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-055-django-secret-key-literal": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-056-allowed-hosts-wildcard": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-057-transport-security-off": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-058-password-hasher-md5-or-sha1": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-059-password-validation-off": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-061-authentication-middleware-missing": "not applicable: no file of its type and no import of its framework in this tree",
}

POSITIVE_FIXTURE_EXECUTED_EXEMPT = {
    "CAP-WK-001-django-cookie-secure": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-001-flask-cookie-secure": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-002-npm-lockfile": "documented skip: the lockfile it needs is not in this tree",
    "CAP-WK-041-shell-command-built-string": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-042-code-evaluated-from-value": "not applicable: this tree has no Python source",
    "CAP-WK-054-session-cookie-samesite-none": "not applicable: this tree has no Python source",
    "CAP-WK-055-django-secret-key-literal": "not applicable: this tree has no Python source",
    "CAP-WK-056-allowed-hosts-wildcard": "not applicable: this tree has no Python source",
    "CAP-WK-057-transport-security-off": "not applicable: this tree has no Python source",
    "CAP-WK-058-password-hasher-md5-or-sha1": "not applicable: this tree has no Python source",
    "CAP-WK-059-password-validation-off": "not applicable: this tree has no Python source",
    "CAP-WK-060-drf-view-drops-authentication": "not applicable: this tree has no Python source",
    "CAP-WK-061-authentication-middleware-missing": "not applicable: this tree has no Python source",
    "CAP-WK-043-sql-statement-built-strings": "not applicable: this tree has no Python source",
    "CAP-WK-044-html-response-unencoded": "not applicable: this tree has no Python source",
    "CAP-WK-046-upload-served-scriptable-ext": "not applicable: this tree has no Python source",
    "CAP-WK-049-request-path-built-filename": "not applicable: this tree has no Python source",
    "CAP-WK-050-unsafe-object-loader-untrusted": "not applicable: this tree has no Python source",
    "CAP-WK-051-authz-from-client-role": "not applicable: this tree has no Python source",
    "CAP-WK-047-exception-detail-to-client": "not applicable: this tree has no Python source",
    "CAP-WK-048-failure-path-fails-open": "not applicable: this tree has no Python source",
    "CAP-WK-052-request-url-outbound": "not applicable: this tree has no Python source",
    "CAP-WK-053-csrf-exempt-route": "not applicable: this tree has no Python source",
    "CAP-WK-045-archive-extract-entry-paths": "not applicable: this tree has no Python source",
    # the route-guard pair 5.2 added: this tree carries app.js and no Python source either
    "CAP-WK-085-route-without-auth-guard": "not applicable: this tree has no Python source",
    "CAP-WK-086-route-without-authz-check": "not applicable: this tree has no Python source",
    "CAP-WK-002-pnpm-lockfile": "documented skip: the lockfile it needs is not in this tree",
    "CAP-WK-002-poetry-lockfile": "documented skip: the lockfile it needs is not in this tree",
    "CAP-WK-002-pypi-lockfile": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-002-yarn-lockfile": "documented skip: the lockfile it needs is not in this tree",
    # the three ecosystems 2.3 added: no Go module, Cargo or Maven build in this tree either
    "CAP-WK-002-go-mod": "documented skip: the lockfile it needs is not in this tree",
    "CAP-WK-002-cargo-lockfile": "documented skip: the lockfile it needs is not in this tree",
    "CAP-WK-002-maven-pom": "documented skip: the lockfile it needs is not in this tree",
    "CAP-WK-003-npm-lifecycle-script": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-003-npm-unpinned-range": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-014-django-cookie-httponly": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-014-flask-cookie-httponly": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-015-django-debug": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-015-errorhandler-unconditional": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-015-flask-debug": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-016-cors-any-origin-credentials": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-016-django-cors": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-016-fastify-cors": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-016-flask-cors": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-016-koa-cors": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-016-nestjs-cors": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-017-npm-non-registry-dependency": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-018-npm-insecure-lockfile-source": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-018-pypi-insecure-lockfile-source": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-019-npm-insecure-npmrc": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-020-pypi-insecure-index-url": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-021-pypi-install-hook": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-022-pypi-unpinned-range": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-023-pypi-non-registry-dependency": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-026-dockerfile-root-user": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-027-dockerfile-use-specific-tags": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-027-kubernetes-use-specific-tags": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-030-aws-ecs-no-plaintext-secrets": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-030-dockerfile-do-not-pass-secrets": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-031-aws-ec2-no-public-ingress-acl": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-031-aws-ec2-no-public-ingress-sgr": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-033-kubernetes-no-mounted-hostpath": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-033-kubernetes-no-privileged-containers": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-034-kubernetes-no-auto-mount-service-token": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-039-aws-s3-block-public-acls": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-039-aws-s3-no-public-access-with-acl": "not applicable: no file of its type and no import of its framework in this tree",
    "CAP-WK-028-dockerfile-remote-add": "not applicable: no Dockerfile in this tree",
    "CAP-WK-029-dockerfile-download-execute": "not applicable: no Dockerfile in this tree",
}


def test_the_no_javascript_expectation_names_every_capability_or_exempts_it() -> None:
    """The map names what it pins; everything else is exempt with the reason it is not pinned here."""
    assert not set(NO_JAVASCRIPT_EXPECTED) & set(NO_JAVASCRIPT_EXPECTED_EXEMPT)
    assert set(NO_JAVASCRIPT_EXPECTED) | set(NO_JAVASCRIPT_EXPECTED_EXEMPT) == CAPABILITIES


def test_the_positive_fixture_expectation_names_every_capability_or_exempts_it() -> None:
    assert not set(POSITIVE_FIXTURE_EXECUTED) & set(POSITIVE_FIXTURE_EXECUTED_EXEMPT)
    assert set(POSITIVE_FIXTURE_EXECUTED) | set(POSITIVE_FIXTURE_EXECUTED_EXEMPT) == CAPABILITIES


def test_no_exemption_names_a_check_the_catalogue_no_longer_has() -> None:
    """A stale exemption hides nothing, but it is a claim about a check that is gone, so it fails too."""
    stale = (set(NO_JAVASCRIPT_EXPECTED_EXEMPT) | set(POSITIVE_FIXTURE_EXECUTED_EXEMPT)) - CAPABILITIES
    assert stale == set()
    for cid, why in {**NO_JAVASCRIPT_EXPECTED_EXEMPT, **POSITIVE_FIXTURE_EXECUTED_EXEMPT}.items():
        assert why.strip(), cid
