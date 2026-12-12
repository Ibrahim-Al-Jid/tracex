# The checks that need no provider key, in one command, so nobody has to remember the list.
#
# CI runs the same commands on every push (.github/workflows/ci.yml) after `pip install -e "backend[dev]"` and
# `npm ci`, so this target assumes both are done: the editable install is what makes `tracex` importable to the
# OpenAPI check. The checks that do need a key are listed in docs/operations.md, which is also where a run
# of one gets recorded.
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

# The analyzer binaries the fixture suite and the tool tests run, at the versions and digests the product pins. The
# numbers here are the same ones in catalog/tools/*.json, backend/Dockerfile.worker and the tool-e2e job in
# .github/workflows/ci.yml: a suite that ran a different semgrep would prove something about a tool the product does not
# ship. `make install-analyzers` is what turns the tool-backed tests from skips into runs on a developer machine.
ANALYZER_ROOT ?= /tmp/sg
ANALYZER_DL ?= /tmp/dl
SEMGREP_VERSION := 1.187.0
OSV_VERSION := 2.7.1
OSV_SHA256 := fb7dab19a8bd9bbe5c3189f09d4b7ee1820c9553a23bac202648a56efd2f6ee8
GITLEAKS_VERSION := 8.30.1
GITLEAKS_SHA256 := 551f6fc83ea457d62a0d98237cbad105af8d557003051f41f3e7ca7b3f2470eb
TRIVY_VERSION := 0.77.0
TRIVY_SHA256 := c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6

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
