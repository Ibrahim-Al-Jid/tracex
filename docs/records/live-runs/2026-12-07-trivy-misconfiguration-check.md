# 2026-12-07: a real trivy run over the misconfiguration fixtures

What ran: Trivy 0.77.0, the binary and digest the worker image installs and `scripts/image_scan.sh` pins, on the two
fixtures the misconfiguration capability declares, with the pack's ignore file.

How it was obtained and checked: the release tarball from
`https://github.com/aquasecurity/trivy/releases/download/v0.77.0/trivy_0.77.0_Linux-64bit.tar.gz`, verified against
`c9504e6ff8184b91e8e7266c84ad8538f76347f1e5488e07cb083855883cd9a6` (the digest in `catalog/tools/trivy.json` and in
`backend/Dockerfile.worker`), then `trivy --version` printed `Version: 0.77.0`.

Command, as the tool definition's argv builds it:

```
trivy fs rules/misconfiguration/fixtures/positive --scanners misconfig --format json --output /tmp/trivy-pos.json \
  --quiet --skip-version-check --skip-check-update --offline-scan --severity HIGH,CRITICAL \
  --ignorefile rules/misconfiguration/.trivyignore --exit-code 0
```

Result on the positive fixture: one failing check, `DS-0002`, "Image user should not be 'root'", severity HIGH, on
`Dockerfile` line 5, which is the `USER root` line. Exit code 0.

Result on the clean fixture: the Dockerfile is read, and no check fails, so the normaliser produces no observation.

What this establishes: the pinned binary runs offline with the pack's ignore file, the positive fixture trips the
check the capability ships, the line the finding names is the line a person needs to open, and the clean fixture stays
clean.

What it does not establish: nothing here ran inside the sandbox or through the dispatcher. The end-to-end case in
`backend/tests/test_trivy_checks.py` does that and needs the worker image, so the docker job is where it runs. A run of
the full pipeline on a real upload is still the open item.

One thing the run settled: trivy 0.77.0 has no flag to run a named subset of its bundled checks, so the tool runs all
the Dockerfile checks and the registry boundary is what keeps a finding to a shipped capability. That is why an
unshipped check keeps its own id rather than being silently renamed.
