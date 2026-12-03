"""The review's model budget and its duplicate guard live in shared storage.

Until now ``ReviewBudget`` kept the 12-call and 24,000-token ceilings and the set of request ids in
the memory of one process. A review runs under one lease, but a second process that held the same
review (a restarted attempt, a second worker, a manual re-run) had its own copy: it restored the
counters from ``model_usage`` and then spent up to the full ceilings again, and its duplicate guard
knew nothing of the first process's requests. The known-gaps note recorded this as an R1.5 obligation.

* ``review_budgets`` is one row per run carrying the ceilings, the five counters and the hard-stop
  flag. Every ceiling is enforced by the ``UPDATE`` that spends the call, so the database itself
  refuses the thirteenth call rather than trusting a counter read earlier.
* ``model_requests`` is one row per dispatched call carrying the reservation and the state of the
  logical request. The partial unique index ``uq_model_requests_live`` allows one live row per request
  id within one attempt of the review, which is what makes a duplicate request impossible across
  processes; a retry after a failure appends a new row, and the failed one stays as the record of the
  attempt. A later attempt of the same run may dispatch the same request id again, because the
  attempt that owned it is gone and the review's charge for it is already in ``review_budgets``.

Both tables are mutable (a budget row is updated on every call, a request row on every transition),
and both are deleted with the run by a project purge.
"""

from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

STATEMENTS = [
    "CREATE TABLE review_budgets ( id UUID DEFAULT gen_random_uuid() NOT NULL, project_id UUID NOT NULL, "
    "run_id UUID NOT NULL, call_limit INTEGER NOT NULL, token_limit BIGINT NOT NULL, calls INTEGER DEFAULT 0 NOT NULL, "
    "charged_tokens BIGINT DEFAULT 0 NOT NULL, cost NUMERIC(10, 4), costed_calls INTEGER DEFAULT 0 NOT NULL, "
    "stopped BOOLEAN DEFAULT false NOT NULL, created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, "
    "updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, CONSTRAINT pk_review_budgets PRIMARY KEY (id), "
    "CONSTRAINT uq_review_budgets_project_id_id UNIQUE (project_id, id), "
    "CONSTRAINT fk_review_budgets_project_id_projects FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE RESTRICT, "
    "CONSTRAINT fk_review_budgets_project_id_run_id_review_runs FOREIGN KEY(project_id, run_id) "
    "REFERENCES review_runs (project_id, id) ON DELETE RESTRICT, "
    "CONSTRAINT uq_review_budgets_project_id_run_id UNIQUE (project_id, run_id), "
    "CONSTRAINT ck_review_budgets_limits_nonnegative CHECK (call_limit >= 0 AND token_limit >= 0), "
    "CONSTRAINT ck_review_budgets_spend_nonnegative CHECK (calls >= 0 AND charged_tokens >= 0 AND costed_calls >= 0), "
    "CONSTRAINT ck_review_budgets_cost_nonnegative CHECK (cost IS NULL OR cost >= 0) )",
    "CREATE TABLE model_requests ( id UUID DEFAULT gen_random_uuid() NOT NULL, project_id UUID NOT NULL, "
    "run_id UUID NOT NULL, request_id UUID NOT NULL, attempt INTEGER DEFAULT 1 NOT NULL, "
    "state TEXT DEFAULT 'in_flight' NOT NULL, "
    "open BOOLEAN DEFAULT false NOT NULL, tokens BIGINT DEFAULT 0 NOT NULL, "
    "created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, "
    "updated_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, CONSTRAINT pk_model_requests PRIMARY KEY (id), "
    "CONSTRAINT uq_model_requests_project_id_id UNIQUE (project_id, id), "
    "CONSTRAINT fk_model_requests_project_id_projects FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE RESTRICT, "
    "CONSTRAINT fk_model_requests_project_id_run_id_review_runs FOREIGN KEY(project_id, run_id) "
    "REFERENCES review_runs (project_id, id) ON DELETE RESTRICT, "
    "CONSTRAINT ck_model_requests_state CHECK (state IN ('in_flight', 'completed', 'failed')), "
    "CONSTRAINT ck_model_requests_tokens_nonnegative CHECK (tokens >= 0), "
    "CONSTRAINT ck_model_requests_attempt_positive CHECK (attempt >= 1) )",
    "CREATE UNIQUE INDEX uq_model_requests_live ON model_requests (project_id, run_id, attempt, request_id) "
    "WHERE state IN ('in_flight','completed')",
    "CREATE INDEX ix_model_requests_project_id_run_id ON model_requests (project_id, run_id)",
]


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE model_requests")
    op.execute("DROP TABLE review_budgets")
