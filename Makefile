# The checks that need no provider key, in one command, so nobody has to remember the list.
#
# CI runs the same commands in its pull-request run and on a push to `main` (.github/workflows/ci.yml) after
# `pip install -e "backend[dev]"` and `npm ci`, so this target assumes both are done: the editable install is what
# makes `tracex` importable to the OpenAPI check. `tree-facts`, `docs-paths`, `env-example` and `traceability` run on
# both events; `change-size` is pull-request only, because it measures the diff under review and not a commit that has
# already landed. The checks that do need a key are listed in docs/operations.md, which is also where a run of one
# gets recorded.
#
# `export_openapi.py` builds a real app, and the application defaults to production, where a missing SMTP relay refuses
# to start. CI sets TRACEX_ENVIRONMENT=development for the same check, so the target does too rather than requiring a
# relay to read a schema.
.PHONY: no-key-checks
no-key-checks:
	ruff check backend loadtest
	cd backend && mypy src
	TRACEX_ENVIRONMENT=development python backend/scripts/export_openapi.py --check
	python scripts/version_manifest.py
	cd backend && TRACEX_ENVIRONMENT=development python scripts/export_authorization_matrix.py --check
	python scripts/lint_ci_files.py
	python scripts/check_docs_paths.py
	python scripts/check_traceability.py
	python scripts/generate_coverage_matrix.py --check
	cd frontend && npm run check:types
	@echo "No key needed for any of the above. Key-gated checks: docs/operations.md"

# The analyzer binaries the fixture suite and the tool tests run, at the versions and digests the product pins. They are
# not written here: `catalog/tools/<id>.json` is the record, `tool-pins.env` beside it is generated from those records,
# and this file includes it - so a suite that ran a different semgrep than the product ships is not a state that can be
# written down. `python scripts/tool_pins.py --check` fails when the two disagree. `make install-analyzers` is what turns
# the tool-backed tests from skips into runs on a developer machine.
ANALYZER_ROOT ?= /tmp/sg
ANALYZER_DL ?= /tmp/dl
include catalog/tools/tool-pins.env
OSV_VERSION = $(OSV_SCANNER_VERSION)
OSV_SHA256 = $(OSV_SCANNER_SHA256)

.PHONY: install-analyzers
install-analyzers:
	@mkdir -p $(ANALYZER_ROOT)/bin $(ANALYZER_DL)
	@if [ ! -x $(ANALYZER_ROOT)/bin/semgrep ]; then \
		python3 -m venv $(ANALYZER_ROOT) && $(ANALYZER_ROOT)/bin/pip install semgrep==$(SEMGREP_VERSION); \
	fi
	@fetch() { if [ ! -s "$$3" ]; then curl -fsSL -o "$$3" "$$1"; fi; echo "$$2  $$3" | sha256sum -c -; }; \
		fetch https://github.com/google/osv-scanner/releases/download/v$(OSV_VERSION)/osv-scanner_linux_amd64 \
			$(OSV_SHA256) $(ANALYZER_DL)/osv-scanner; \
		fetch https://github.com/gitleaks/gitleaks/releases/download/v$(GITLEAKS_VERSION)/gitleaks_$(GITLEAKS_VERSION)_linux_x64.tar.gz \
			$(GITLEAKS_SHA256) $(ANALYZER_DL)/gitleaks.tar.gz; \
		fetch https://github.com/aquasecurity/trivy/releases/download/v$(TRIVY_VERSION)/trivy_$(TRIVY_VERSION)_Linux-64bit.tar.gz \
			$(TRIVY_SHA256) $(ANALYZER_DL)/trivy.tar.gz
	@install -m 0755 $(ANALYZER_DL)/osv-scanner $(ANALYZER_ROOT)/bin/osv-scanner
	@tar -xzf $(ANALYZER_DL)/gitleaks.tar.gz -C $(ANALYZER_ROOT)/bin gitleaks
	@tar -xzf $(ANALYZER_DL)/trivy.tar.gz -C $(ANALYZER_ROOT)/bin trivy
	@chmod +x $(ANALYZER_ROOT)/bin/gitleaks $(ANALYZER_ROOT)/bin/trivy
	@$(ANALYZER_ROOT)/bin/gitleaks version | grep -qx $(GITLEAKS_VERSION)
	@$(ANALYZER_ROOT)/bin/trivy --version | grep -q 'Version: $(TRIVY_VERSION)'
	@$(ANALYZER_ROOT)/bin/semgrep --version | grep -qx $(SEMGREP_VERSION)
	@$(ANALYZER_ROOT)/bin/osv-scanner --version
	@echo "Analyzers at $(ANALYZER_ROOT)/bin. The sandbox also needs bubblewrap (scripts/install_bubblewrap.sh) and,"
	@echo "on a kernel that restricts unprivileged user namespaces,"
	@echo "sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0 - the same two steps the tool-e2e job runs."

.PHONY: test-fixtures
test-fixtures: install-analyzers
	cd backend && python -m pytest tests/test_fixture_suite.py -q
