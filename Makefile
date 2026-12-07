# The checks that need no provider key, in one command, so nobody has to remember the list.
#
# CI runs the same commands on every push (.github/workflows/ci.yml) after `pip install -e "backend[dev]"` and
# `npm ci`, so this target assumes both are done: the editable install is what makes `tracex` importable to the
# OpenAPI check. The checks that do need a key are listed in docs/operations.md, which is also where a run
# of one gets recorded.
.PHONY: no-key-checks
no-key-checks:
	ruff check backend loadtest
	cd backend && mypy src
	python backend/scripts/export_openapi.py --check
	python scripts/version_manifest.py
	cd backend && TRACEX_ENVIRONMENT=development python scripts/export_authorization_matrix.py --check
	python scripts/lint_ci_files.py
	python scripts/check_docs_paths.py
	python scripts/check_traceability.py
	python scripts/generate_coverage_matrix.py --check
	cd frontend && npm run check:types
	@echo "No key needed for any of the above. Key-gated checks: docs/operations.md"
