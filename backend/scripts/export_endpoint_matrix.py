"""Write (or --check) the BE-04.01 endpoint-family matrix, the negative-path table and the B14 to B21 verdicts.

The matrix is generated from the declared policy in ``tracex.security.authz_matrix`` and from the tests that drive it,
so a route cannot be listed with a test that does not exist, and a new route cannot arrive without a row. The three
tables after it are written here because they are evidence rather than policy: each row names the test that covers it,
and ``tests/test_endpoint_matrix.py`` resolves every reference against the tree.
"""

from __future__ import annotations

import sys
from pathlib import Path

#: The row lists the tests own are imported, not copied: this script runs from the backend directory or from the
#: repository root, so the backend directory goes on the path before anything under it is imported.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tracex.core.limits import repo_root
from tracex.security.authz_matrix import ACCOUNT, ACCOUNT_SCOPE, NO_SCOPE, POLICY, PRE_SESSION, PUBLIC, RoutePolicy
from tests.test_authorization_matrix import (
    ACCOUNT_ROWS,
    MUTATIONS,
    PRE_SESSION_ROWS,
    PUBLIC_ROWS,
    SCOPED_ROWS,
)
from tests.test_be04_owner_paths import COVERED_ELSEWHERE, EXPECTED

#: The one place the output path is set: the file is generated evidence next to the tests that hold it true, not
#: project documentation (the repository docs/ directory belongs to another owner in this batch).
DOC = repo_root() / "backend" / "tests" / "evidence" / "endpoint-family-matrix.md"

AUTHZ = "tests/test_authorization_matrix.py::"
OWNER = "tests/test_be04_owner_paths.py::test_the_owner_path_answers_what_the_route_declares"

#: One key per test a cell can name. ``cells`` use ``KEY[METHOD path]``; the key resolves here, and the test that
#: reads this file resolves it again against the tree.
LEGEND: dict[str, str] = {
    "OWN": OWNER,
    "PUB": AUTHZ + "test_public_routes_answer_without_a_session",
    "ANON": AUTHZ + "test_account_route_requires_a_session",
    "SESSION": AUTHZ + "test_invalid_session_is_rejected_everywhere",
    "XACCT": AUTHZ + "test_cross_account_is_404_and_indistinguishable",
    "MALFORMED": AUTHZ + "test_malformed_identifier_is_404",
    "CSRF": AUTHZ + "test_mutation_requires_origin_and_csrf",
    "PRESESSION": AUTHZ + "test_pre_session_route_requires_origin",
}

#: The rows whose owner path is driven by a test of their own, in the order they appear in that legend.
NAMED: dict[tuple[str, str], str] = dict(COVERED_ELSEWHERE)
for _index, _row in enumerate(sorted(NAMED), start=1):
    LEGEND[f"E{_index}"] = NAMED[_row]

FAMILIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Health and contract", ("/v1/health", "/v1/openapi.json")),
    ("Authentication", ("/auth/",)),
    ("Session and account", ("/v1/session", "/v1/account", "/v1/logout")),
    ("Projects", ("/v1/projects/{project_id}/restore",)),
    ("Assets, uploads and artifacts", ("/v1/projects/{project_id}/assets", "/v1/projects/{project_id}/artifacts",
                                       "/v1/projects/{project_id}/upload-intents")),
    ("Scans", ("/v1/projects/{project_id}/scans",)),
    ("Findings and evidence", ("/v1/projects/{project_id}/scans/{scan_id}/findings",
                               "/v1/projects/{project_id}/scans/{scan_id}/evidence",
                               "/v1/projects/{project_id}/findings")),
    ("Reports", ("/v1/projects/{project_id}/scans/{scan_id}/report", "/v1/projects/{project_id}/scans/{scan_id}/export")),
    ("Model connections", ("/v1/model-connections",)),
    ("GitHub", ("/v1/github", "/v1/projects/{project_id}/github-intakes")),
)

FAMILY_ORDER = [name for name, _ in FAMILIES] + ["Projects"]


def family(p: RoutePolicy) -> str:
    """The endpoint family a row belongs to, by the most specific prefix that matches it."""
    for name, prefixes in FAMILIES:
        if any(p.path.startswith(prefix) for prefix in prefixes):
            return name
    return "Projects"


def _cell(status: int | str, key: str, row: str) -> str:
    return f"{status} · `{key}[{row}]`"


def _row_id(p: RoutePolicy) -> str:
    return f"{p.method} {p.path}"


def _route_row(p: RoutePolicy) -> str:
    row = _row_id(p)
    if (p.method, p.path) in EXPECTED:
        owner = _cell(EXPECTED[(p.method, p.path)], "OWN", row)
    else:
        owner = _cell("named", f"E{1 + sorted(NAMED).index((p.method, p.path))}", "")
        owner = owner.replace("[]", "")
    if p.access == PUBLIC:
        anonymous = _cell(200, "PUB", row)
        session = "-"
        origin = "-"
    elif p.access == PRE_SESSION:
        anonymous = "no session exists · `PRESESSION[" + row + "]`"
        session = "-"
        origin = "Origin only · `PRESESSION[" + row + "]`" if p.mutating else "-"
    else:
        anonymous = _cell(401, "ANON", row)
        session = f"401 · `SESSION[{row}-expired]`, `SESSION[{row}-revoked]`"
        origin = f"required · `CSRF[{row}]`" if p.mutating else "-"
    if p.scope == NO_SCOPE:
        cross = "n/a: no account object in the path"
        malformed = "n/a"
    else:
        cross = _cell(404, "XACCT", row)
        malformed = _cell(404, "MALFORMED", row)
    caller = {ACCOUNT: "Signed-in account", PRE_SESSION: "Anyone, no session yet", PUBLIC: "Anyone"}[p.access]
    return f"| {p.method} | `{p.path}` | {caller} | {owner} | {anonymous} | {session} | {cross} | {origin} | {malformed} |"


NEGATIVE_PATHS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("User-facing error codes",
     "Every refusal carries the one envelope: `code`, `message`, `request_id`, `retryable`; the code-to-status map is "
     "declared once and an unmapped code is a 500 rather than a guessed status.",
     ("tests/test_authorization_matrix.py::test_account_route_requires_a_session",
      "tests/test_error_levels.py::test_every_domain_code_has_a_status",
      "tests/test_error_levels.py::test_an_unmapped_code_answers_500_instead_of_a_guessed_status",
      "tests/test_request_body_limit.py::test_a_chunked_body_past_the_bound_is_refused")),
    ("Project and scan scope",
     "Another account's project, artifact version, connection, upload intent or installation answers the same 404 a "
     "missing id answers, with the same body.",
     ("tests/test_authorization_matrix.py::test_cross_account_is_404_and_indistinguishable",
      "tests/test_upload_hardening.py::test_cross_account_intent_is_not_found",
      "tests/test_upload_hardening.py::test_intent_from_another_project_cannot_be_used",
      "tests/test_github_installations.py::test_other_accounts_cannot_see_or_read_an_installation")),
    ("Stale cursor",
     "A cursor is signed and bound to its list; one from another list, another account or another scan is a 400, and a "
     "walk is neither broken nor repeated by rows arriving during it.",
     ("tests/test_pagination.py::test_cursor_roundtrip_and_tamper_detection",
      "tests/test_pagination.py::test_bad_foreign_and_cross_list_cursors_are_400",
      "tests/test_pagination.py::test_new_rows_during_a_walk_are_neither_repeated_nor_break_it",
      "tests/test_pagination.py::test_findings_and_evidence_cursors_do_not_cross_scans_or_accounts")),
    ("Idempotency replay and conflicting payload",
     "A retry with the same key replays the recorded answer; the same key with a different payload conflicts; a failed "
     "attempt does not consume the key; a key belongs to the account and project that used it.",
     ("tests/test_idempotency.py::test_project_create_replays_and_conflicts",
      "tests/test_idempotency.py::test_scan_create_replays_and_conflicts",
      "tests/test_idempotency.py::test_a_failed_attempt_does_not_consume_the_key",
      "tests/test_idempotency.py::test_a_key_belongs_to_the_account_that_used_it",
      "tests/test_api_concurrency.py::test_same_idempotency_key_creates_one_scan")),
    ("Concurrent cancellation and concurrent requests",
     "One winner for a cancel and for a finalize under real concurrency, the active-scan limit holds under parallel "
     "requests, and two tenants writing and reading in parallel never cross.",
     ("tests/test_api_concurrency.py::test_concurrent_cancel_is_single_winner",
      "tests/test_api_concurrency.py::test_concurrent_finalize_is_single_winner",
      "tests/test_api_concurrency.py::test_parallel_scans_respect_active_limit",
      "tests/test_multi_tenant_concurrency.py::test_two_tenants_writing_and_reading_in_parallel_never_cross")),
    ("Expired and revoked sessions",
     "An expired or revoked session is a 401 everywhere, and a session store that cannot be read is a denial, not "
     "anonymous access.",
     ("tests/test_authorization_matrix.py::test_invalid_session_is_rejected_everywhere",
      "tests/test_sec010_authz_fail_closed.py::test_the_outage_is_denial_and_not_anonymous_access",
      "tests/test_sec010_authz_fail_closed.py::test_a_mutation_is_denied_and_writes_nothing_when_the_session_store_fails")),
    ("Denied OAuth state",
     "A state issued to one session is refused for another, an expired state is refused, and a replayed callback "
     "registers nothing twice.",
     ("tests/test_github_install_flow.py::test_a_state_issued_to_one_session_is_refused_for_another",
      "tests/test_github_install_flow.py::test_an_expired_state_is_refused",
      "tests/test_github_install_flow.py::test_a_replayed_callback_registers_nothing_twice")),
    ("Secret redaction",
     "A planted secret reaches no log row, report or status; every known key shape is scrubbed; one module owns the "
     "patterns; a snippet is masked before it is stored.",
     ("tests/test_d7_redaction.py::test_a_planted_secret_in_source_reaches_no_log_row_report_or_status",
      "tests/test_r16_redaction_shapes.py::test_a_secret_of_this_shape_never_survives",
      "tests/test_redaction_boundaries.py::test_no_other_module_compiles_a_secret_shape",
      "tests/test_snippets.py::test_a_secret_in_the_block_is_masked_before_it_is_stored")),
    ("Historical export parity",
     "A stored report body keeps its shape and version, two runs whose ids differ project the same, and the export "
     "document keeps the shape a consumer was promised.",
     ("tests/test_report_projection.py::test_the_schema_version_stays_report_3",
      "tests/test_report_identity.py::test_two_runs_whose_ids_differ_still_project_the_same",
      "tests/test_report_body_contract.py::test_the_export_document_has_the_recorded_shape")),
    ("No production credentials or external data",
     "Every test in the default run uses a synthetic fixture and a local database; the only tests that reach an "
     "external service are the opt-in live ones, which are skipped without a credential.",
     ("tests/test_github_intake_live.py",
      "tests/test_model_gateway_live.py",
      "tests/test_aws_secret_store_live.py")),
)

SURFACES: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("Authentication",
     "Session issue, rotation, lockout, expired and revoked sessions, and a store outage that denies rather than admits.",
     "refuted as a gap",
     ("tests/test_auth_password.py::test_login_sets_hardened_cookie_and_session_works",
      "tests/test_auth_password.py::test_session_rotates_on_login_and_old_session_dies",
      "tests/test_auth_password.py::test_lockout_after_threshold_blocks_correct_password_then_expires",
      "tests/test_sec010_authz_fail_closed.py::test_a_read_is_denied_when_the_session_store_fails")),
    ("Authorization",
     "Every route against its own account, another account and no session; the matrix and the owner-path walk are the "
     "two halves of the same table.",
     "refuted as a gap",
     ("tests/test_authorization_matrix.py::test_matrix_covers_every_registered_route",
      "tests/test_be04_owner_paths.py::test_every_route_is_either_walked_or_named")),
    ("IDOR",
     "A foreign id and a missing id are one answer; a foreign child of your own project is a 404, not a leak.",
     "refuted as a gap",
     ("tests/test_authorization_matrix.py::test_cross_account_is_404_and_indistinguishable",
      "tests/test_authorization_matrix.py::test_malformed_identifier_is_404")),
    ("CSRF and Origin",
     "A mutation needs an allowed Origin and the session-bound token; the four pre-session routes need the Origin only.",
     "refuted as a gap",
     ("tests/test_authorization_matrix.py::test_mutation_requires_origin_and_csrf",
      "tests/test_authorization_matrix.py::test_pre_session_route_requires_origin")),
    ("Rate limits",
     "Shared through PostgreSQL, one bucket per action and key, refill capped, a failed request still counts, and an "
     "unreachable store refuses instead of admitting.",
     "refuted as a gap",
     ("tests/test_rate_limit_postgres.py::test_two_processes_share_one_bucket",
      "tests/test_rate_limit_postgres.py::test_attempts_inside_a_failed_request_still_count",
      "tests/test_rate_limit_postgres.py::test_an_unreachable_store_refuses_requests_instead_of_admitting_them",
      "tests/test_rate_limit_key.py::test_a_forwarded_header_from_an_untrusted_peer_is_ignored")),
    ("Upload and ZIP processing",
     "Compressed and expanded bounds, entry count, compression ratio, path traversal, digest pinning, spooling instead "
     "of holding the body, and a substituted object refused at finalize.",
     "refuted as a gap",
     ("tests/test_upload_hardening.py::test_compression_ratio_limit_is_enforced",
      "tests/test_upload_hardening.py::test_substituted_stored_bytes_are_rejected",
      "tests/test_upload_spool.py::test_a_32_mib_body_is_spooled_not_held_in_memory",
      "tests/test_archive_stream.py::test_a_path_that_is_also_a_parent_of_another_entry_is_refused")),
    ("GitHub OAuth and intake",
     "One-use state bound to the session, read-only scopes, revocation recorded, bounded redirects and downloads, the "
     "commit pinned before the download.",
     "refuted as a gap",
     ("tests/test_github_install_flow.py::test_an_installation_that_grants_more_than_read_is_sent_back_with_the_reason",
      "tests/test_github_redirect_safety.py::test_the_installation_token_does_not_follow_a_redirect_to_another_origin",
      "tests/test_github_intake.py::test_http_client_pins_the_commit_before_downloading",
      "tests/test_github_installations.py::test_access_revoked_after_registering_is_recorded_and_not_asked_again")),
    ("Source and model trust boundaries",
     "Instructions in source, in a package name, in a rule id or in model output cannot change authority; the file "
     "scope is bounded and a changed file is refused on its digest.",
     "refuted as a gap",
     ("tests/test_sec004_injection.py::test_instruction_text_in_source_sits_only_between_our_fence_markers_and_is_labelled_data",
      "tests/test_agent_context_fence.py::test_a_source_line_cannot_close_the_fence_it_is_quoted_in",
      "tests/test_sec002_forged_tool_request.py::test_a_tool_call_field_in_the_answer_fails_the_task_and_publishes_nothing",
      "tests/test_d7_model_scope.py::test_a_symlink_is_never_followed_even_when_the_plan_lists_the_path")),
    ("Provider credentials",
     "A key is stored once, replaced and revoked with its row, never returned or logged, and a failed cleanup leaves an "
     "orphan the store owns rather than a row pointing at nothing.",
     "refuted as a gap",
     ("tests/test_model_connection_secrets.py::test_a_key_written_before_a_failed_row_is_deleted_again",
      "tests/test_model_connection_secrets.py::test_a_cleanup_that_fails_is_logged_and_leaves_the_connection_working",
      "tests/test_d7_redaction.py::test_a_provider_sdk_that_logs_the_key_and_the_prompt_is_scrubbed_while_the_call_is_in_flight",
      "tests/test_api_extra.py::test_connection_never_returns_or_logs_the_key")),
    ("Runtime isolation",
     "What this tree proves: a cancel stops the tool and leaves no orphan process, and a lost claim stops the attempt. "
     "What it does not prove here: the deployment host's rootless sandbox, its memory and network bounds and the real "
     "tool binaries, which no test on this host runs (B20).",
     "partly unproven: see B20",
     ("tests/test_tool_cancel.py::test_a_cancel_stops_the_running_tool",
      "tests/test_tool_cancel.py::test_a_cancel_leaves_no_orphan_process_behind",
      "tests/test_lease_loss.py::test_a_lost_claim_stops_the_attempt_and_writes_nothing_after_it")),
    ("Report and evidence projection",
     "The stored body is immutable and versioned, snippets are masked and bounded, evidence keeps its digest, and a "
     "partial run says partial.",
     "refuted as a gap",
     ("tests/test_report_projection.py::test_the_body_is_the_canonical_serialisation_of_the_payload",
      "tests/test_report_identity.py::test_a_body_without_the_project_block_fails_parity",
      "tests/test_snippets.py::test_the_budget_is_spent_worst_first_and_says_what_it_left_out",
      "tests/test_report_unnamed_coverage.py::test_a_coverage_record_no_limitation_names_gets_a_line")),
    ("Storage",
     "One construction site, local and S3 adapters behind one port, identical bytes stored once, and a delete that is a "
     "no-op the second time.",
     "refuted as a gap",
     ("tests/test_storage_construction.py::test_only_the_bootstrap_module_constructs_a_store",
      "tests/test_upload_hardening.py::test_identical_bytes_are_stored_once_and_reused",
      "tests/test_object_store.py::test_two_workers_deleting_one_key_remove_it_once_and_do_not_raise",
      "tests/test_s3_object_store.py::test_a_put_creates_an_immutable_version_and_both_stay_readable")),
    ("Durable jobs",
     "Claims are fenced, a stale claim cannot write, a reclaim is a single winner, and a stop is not a failure.",
     "refuted as a gap",
     ("tests/test_lease_loss.py::test_the_heartbeat_reports_the_claim_it_lost",
      "tests/test_stop_and_job_states.py::test_a_worker_holding_no_claim_is_refused_with_a_stale_lease",
      "tests/test_lease_reclaim.py::test_an_expired_lease_is_reclaimed",
      "tests/test_worker_heartbeat.py::test_a_transient_error_is_retried_and_a_lost_claim_ends_the_renewal")),
    ("Project purge and restore",
     "A purge covers every project-scoped table, never touches an active project, races safely, and only the purge may "
     "delete the immutable rows.",
     "refuted as a gap",
     ("tests/test_project_purge.py::test_purge_table_order_covers_every_project_scoped_table",
      "tests/test_project_purge.py::test_two_purge_workers_racing_one_project_purge_it_once",
      "tests/test_project_purge.py::test_immutable_rows_can_only_be_deleted_by_the_purge",
      "tests/test_project_restore.py::test_delete_then_restore_inside_the_window_returns_the_project_and_its_artifacts")),
    ("Deployment",
     "Not provable in this checkout: no deployment host, no image build here, and the hosted CI run is the other side's "
     "to read. The local half is the workflow's own commands, run below.",
     "not run here",
     ("tests/test_nginx_body_limit.py::test_the_proxy_accepts_the_application_upload_limit",)),
    ("Audit integrity",
     "A denial is recorded once, in its own transaction, after the request's connection is released, and an audit that "
     "cannot be written refuses the request; the partitions keep the window.",
     "refuted as a gap",
     ("tests/test_authorization_matrix.py::test_denials_are_audited",
      "tests/test_denial_audit_pool.py::test_a_refusal_keeps_its_status_and_is_recorded_on_a_pool_of_one",
      "tests/test_project_delete.py::test_a_delete_that_cannot_be_audited_changes_nothing",
      "tests/test_audit_partitions.py::test_an_in_window_row_still_cannot_be_deleted")),
)

B_ROWS: tuple[tuple[str, str, str, tuple[str, ...]], ...] = (
    ("B14", "JSON body bound trusted Content-Length and returned before the response headers and metrics",
     "refuted: the bound counts the bytes that arrive, an understated or chunked body is a 413 through the same "
     "envelope (security headers, X-Request-Id, metrics), and the upload path keeps its own bound",
     ("tests/test_request_body_limit.py::test_a_chunked_body_past_the_bound_is_refused",
      "tests/test_request_body_limit.py::test_a_body_that_understates_its_length_is_refused",
      "tests/test_request_body_limit.py::test_the_upload_path_keeps_its_own_bound")),
    ("B15", "Denial audit on a second pooled connection while the request held its own",
     "refuted: the denial is collected during the request and written after its connection is released; a pool of one "
     "keeps the 404, records the row, and answers the next request; a pool timeout is a 503, not a 500",
     ("tests/test_denial_audit_pool.py::test_a_refusal_keeps_its_status_and_is_recorded_on_a_pool_of_one",
      "tests/test_pool_timeout.py::test_a_pool_timeout_answers_503_and_not_500")),
    ("B16", "Heartbeat stops on a stale lease while processing continues on its own checks",
     "refuted: the renewal reports the loss, the attempt stops at the next check and writes nothing after it, and a "
     "cancel stops the running tool with no orphan process",
     ("tests/test_lease_loss.py::test_a_lost_claim_stops_the_attempt_and_writes_nothing_after_it",
      "tests/test_lease_loss.py::test_the_heartbeat_reports_the_claim_it_lost",
      "tests/test_tool_cancel.py::test_a_cancel_leaves_no_orphan_process_behind")),
    ("B17", "Secret cleanup only logged, side effects outside the transaction",
     "refuted for the shapes tested: a row that does not land drops its key, a committed rotation drops the key it "
     "replaced, a revoke drops its key, and a cleanup that fails is logged and leaves the connection working. One "
     "residual is recorded, not claimed closed: a process killed between the key write and the commit leaves a key "
     "with no row, which the store owns and nothing reconciles",
     ("tests/test_model_connection_secrets.py::test_a_key_written_before_a_failed_row_is_deleted_again",
      "tests/test_model_connection_secrets.py::test_a_committed_rotation_drops_the_key_it_replaced",
      "tests/test_model_connection_secrets.py::test_a_revoke_drops_its_key_when_the_request_commits")),
    ("B18", "Snippet projection and pattern redaction may miss an unrecognised secret",
     "refuted for every shape the tests plant, and the claim stays bounded: the redactor knows the shapes it knows, so "
     "no test here asserts universal redaction. A planted secret reaches no log row, report or status",
     ("tests/test_d7_redaction.py::test_a_planted_secret_in_source_reaches_no_log_row_report_or_status",
      "tests/test_r16_redaction_shapes.py::test_a_secret_of_this_shape_never_survives",
      "tests/test_redaction_boundaries.py::test_no_other_module_compiles_a_secret_shape",
      "tests/test_snippets.py::test_a_secret_in_the_block_is_masked_before_it_is_stored")),
    ("B19", "Gitleaks and Trivy have no explicit specialist owner, so the routing policy is implicit",
     "refuted: the policy is written in this tree at `docs/blueprint/04-intelligence.md` lines 23 and 39 (deterministic "
     "only for the tools with no specialist, optional AI for the rest), and the planner assigns only observations whose "
     "tool has a specialist owner",
     ("tests/test_d5_specialists.py::test_three_profiles_load_and_each_tool_has_one_owner",
      "tests/test_authorization_matrix.py::test_matrix_covers_every_registered_route")),
    ("B20", "Isolation checks and limits are described but never proved on a deployment host",
     "confirmed as unproven here: no rootless sandbox, no real tool binaries and no deployment host exist in this "
     "checkout, so the row stays NOT RUN with its unblocking condition (an authorised host with the pinned scanners and "
     "the sandbox profile) and the smallest proof (the isolation suite plus one real tool run under the profile, with "
     "the process, memory and network bounds recorded)",
     ("tests/test_tool_cancel.py::test_a_cancel_stops_the_running_tool",)),
    ("B21", "GitHub OAuth, installation binding and long I/O are sensitive",
     "refuted for state, binding, revocation, scopes, redirects and the pinned commit. The pool question is answered by "
     "construction rather than by a test: the intake route holds no connection across the GitHub fetch (three short "
     "transactions around it), and no test drives a saturated pool through an intake, which is recorded rather than "
     "claimed",
     ("tests/test_github_install_flow.py::test_a_replayed_callback_registers_nothing_twice",
      "tests/test_github_install_flow.py::test_a_state_issued_to_one_session_is_refused_for_another",
      "tests/test_github_redirect_safety.py::test_an_archive_past_the_bound_is_refused_and_keeps_nothing",
      "tests/test_github_intake.py::test_import_is_scoped_to_the_callers_project_asset_and_installation")),
)

HEADER = """# BE-04.01 endpoint-family matrix

Every route this API answers, held to the same three callers, plus the negative paths, the threat surfaces and the
B14 to B21 verdicts that BE-04.01 asks for. Generated by `backend/scripts/export_endpoint_matrix.py` from the policy
table in `backend/src/tracex/security/authz_matrix.py` and the tests that drive it; do not edit it by hand, and
`backend/tests/test_endpoint_matrix.py` fails when it and the tree disagree.

## How to read a row

`Owner` is what the route answers the account that owns the object, with a request the route is meant to accept.
`Anonymous` is what a caller with no session gets. `Invalid session` is an expired and a revoked session. `Cross-account`
is a signed-in caller naming another account's object. `Origin and CSRF` is a mutation missing either. `Malformed id` is
a non-UUID in the path. Each cell names the status and the test that asserts it; the legend below resolves every key,
and the brackets carry the parametrised row.

## How it is run

```
cd backend
PYTHONPATH=src python -m pytest tests/test_authorization_matrix.py tests/test_be04_owner_paths.py -q
```

Exit code 0 on the tree this file was generated on. The tree state of each run (branch, commit, Python and PostgreSQL
versions) and its exit code are recorded in the BE-04.01 row of the stage report, which is where a run belongs: this
file records which test covers which row.

## Legend

| Key | Test |
| --- | --- |
"""


def _legend() -> str:
    return "".join(f"| `{key}` | `{value}` |\n" for key, value in sorted(LEGEND.items()))


def _table(head: str, rows: list[str]) -> str:
    return head + "\n".join(rows) + "\n"


def render() -> str:
    ordered = sorted(POLICY, key=lambda p: (FAMILY_ORDER.index(family(p)), p.path, p.method))
    route_rows = []
    current = ""
    for p in ordered:
        if family(p) != current:
            current = family(p)
            route_rows.append(f"| | **{current}** | | | | | | | | |")
        route_rows.append(_route_row(p))
    negatives = [f"| {name} | {what} | " + ", ".join(f"`{t}`" for t in tests) + " |"
                 for name, what, tests in NEGATIVE_PATHS]
    surfaces = [f"| {name} | {what} | {verdict} | " + ", ".join(f"`{t}`" for t in tests) + " |"
                for name, what, verdict, tests in SURFACES]
    b_rows = [f"| {row} | {risk} | {verdict} | " + ", ".join(f"`{t}`" for t in tests) + " |"
              for row, risk, verdict, tests in B_ROWS]
    parts = [
        HEADER,
        _legend(),
        "\n## The matrix\n",
        _table("| Method | Path | Caller | Owner | Anonymous | Invalid session | Cross-account | Origin and CSRF "
               "| Malformed id |", route_rows),
        "\n## Negative paths\n",
        _table("| Path | What is asserted | Tests |", negatives),
        "\n## Threat review, surface by surface\n",
        _table("| Surface | What this tree proves | Verdict | Tests |", surfaces),
        "\n## B14 to B21\n",
        _table("| Row | Risk as the register states it | Verdict | Tests |", b_rows),
    ]
    return "\n".join(parts)


def main() -> int:
    section = render()
    if "--check" in sys.argv:
        current = DOC.read_text() if DOC.exists() else ""
        if current != section:
            print(f"{DOC} is out of date. Run: python backend/scripts/export_endpoint_matrix.py", file=sys.stderr)
            return 1
        return 0
    DOC.parent.mkdir(parents=True, exist_ok=True)
    DOC.write_text(section)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
