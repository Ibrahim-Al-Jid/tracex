"""Pilot trial runner: the product (API and worker) over development cases of the Express corpus, opt-in only.

Skipped unless ``TRACEX_TRIAL_OUT`` names a results file (JSON lines) and Semgrep is at the analyzer tool root. It is a
runner, not a test of behaviour: it asserts only that the harness did its job, never that a result is good.

* Development cases only by default. A holdout case id is refused before anything is read or sent (holdout discipline).
  The one exception is ``TRACEX_TRIAL_HALF=holdout`` with a frozen ``TRACEX_TRIAL_CONFIG_DIGEST`` (see ``holdout_cases``).
* ``TRACEX_TRIAL_MODE=rules`` scans with no model connection (the product's static part, the R arm); ``hybrid`` names a
  model connection built from ``TRACEX_TEST_<PROVIDER>_API_KEY`` and switches account code sharing on, so source of
  public third-party repositories goes to the provider. Never point it at private code.
* ``TRACEX_TRIAL_LIMIT`` runs the first N development cases; a finished case in the results file is skipped, never
  retried. A case the model side could not finish is written down as ``unmeasured`` with the reason, not rerun.
* Only source-like files are zipped (extensions below, no vendored or built directories, 1 MiB per file).

    TRACEX_TRIAL_OUT=/tmp/trial.jsonl TRACEX_TRIAL_MODE=hybrid TRACEX_TRIAL_LIMIT=5 python -m pytest tests/test_pilot_trial_live.py -q -s
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import sys
from pathlib import Path

import pytest
from pydantic import SecretStr
from tests.test_api_flow import ORIGIN, SECRET, env, repo_root, setup_project, zip_bytes  # noqa: F401  (env is a fixture)

from tracex.core.limits import load_limits
from tracex.core.settings import Settings
from tracex.infrastructure.storage.objects import LocalObjectStore
from tracex.intelligence.models import wiring
from tracex.worker import main as worker_main

OUT = os.environ.get("TRACEX_TRIAL_OUT", "")
MODE = os.environ.get("TRACEX_TRIAL_MODE", "rules")
TOOL_ROOT = Path(os.environ.get("TRACEX_ANALYZER_TOOL_ROOT", "/tmp/sg"))
PROVIDER = os.environ.get("TRACEX_TRIAL_PROVIDER", "openrouter")
KEY = os.environ.get(f"TRACEX_TEST_{PROVIDER.upper()}_API_KEY", "")
CORPUS = repo_root() / "evaluation" / "datasets" / "express-config-corpus"

SOURCE_EXT = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".json", ".npmrc"}
SKIP_DIRS = {"node_modules", ".git", "dist", "build", "coverage", "vendor", "bower_components", ".next"}
MAX_FILE = 1 << 20

# Two skips, kept apart on purpose. Without the opt-in file name there is nothing to run, and that is an environment skip the
# CI skip guard counts. Once opted in, a missing semgrep or bubblewrap is a broken tool install, which the guard must fail.
if not OUT:
    pytestmark = pytest.mark.skip(reason="TRACEX_TRIAL_OUT is not set: opt-in live trial, which also needs semgrep at the "
                                         "analyzer tool root and bubblewrap")
else:
    pytestmark = pytest.mark.skipif(not (TOOL_ROOT / "bin" / "semgrep").exists() or shutil.which("bwrap") is None,
                                    reason="needs semgrep at the analyzer tool root and bubblewrap")


def trial_zip(src: Path) -> bytes:
    files = {}
    for f in sorted(src.rglob("*")):
        rel = f.relative_to(src)
        if not f.is_file() or f.is_symlink() or SKIP_DIRS & set(rel.parts):
            continue
        if (f.suffix in SOURCE_EXT or f.name in {".npmrc", "package-lock.json", "npm-shrinkwrap.json"}) and f.stat().st_size <= MAX_FILE:
            files[rel.as_posix()] = f.read_bytes()
    return zip_bytes(files)


def holdout_cases() -> list[dict]:
    """The R1 pilot's holdout run: R on all 24 holdout cases, HM on the 10 declared in ``hm-subset-v1.json``.

    Refused unless ``TRACEX_TRIAL_CONFIG_DIGEST`` names a frozen configuration that ``holdout_guard.check`` accepts (the
    thresholds are approved, the split matches the labels, and that digest has no earlier holdout run). The scan result is
    not read here and nothing about a case can change which cases run: the subset file was committed before any ran.
    """
    sys.path.insert(0, str(repo_root() / "evaluation"))
    from tracex_eval import holdout_guard

    digest = os.environ.get("TRACEX_TRIAL_CONFIG_DIGEST", "")
    holdout_guard.check(digest)
    sys.path.insert(0, str(repo_root() / "evaluation" / "tools"))
    import freeze_config

    # The files that make the configuration are hashed now, so a change after the freeze refuses the run.
    assert freeze_config.config()["config_digest"] == digest, "the tree is not the frozen configuration"
    split = json.loads((CORPUS / "split.json").read_text())
    subset = json.loads((repo_root() / "evaluation" / "reports" / "hm-subset-v1.json").read_text())
    wanted = set(subset["hm_cases"] if MODE == "hybrid" else subset["r_cases"])
    assert wanted <= set(split["holdout"]) and len(wanted) == (10 if MODE == "hybrid" else 24)
    cases = json.loads((CORPUS / "cases.json").read_text())["cases"]
    return [c for c in cases if c["id"] in wanted]


def development_cases() -> list[dict]:
    split = json.loads((CORPUS / "split.json").read_text())
    cases = json.loads((CORPUS / "cases.json").read_text())["cases"]
    dev = set(split["development"])
    hold = set(split["holdout"])
    assert not dev & hold
    picked = [c for c in cases if c["id"] in dev]
    assert picked and not any(c["id"] in hold for c in picked)
    only = {x for x in os.environ.get("TRACEX_TRIAL_ONLY", "").split(",") if x}
    if only:
        picked = [c for c in picked if c["id"] in only]
    limit = int(os.environ.get("TRACEX_TRIAL_LIMIT", "0") or 0)
    return picked[:limit] if limit else picked


def _run_jobs(eng, settings, limits, store, factory) -> None:  # noqa: ANN001
    for _ in range(8):
        if worker_main.run_once(eng, settings, limits, store, "trial", seam_for=factory) is None:
            return
    raise AssertionError("the worker was still finding jobs after eight iterations")


MODEL_TROUBLE = re.compile(r"invalid_model_output|rate_limited|model_(unavailable|refused|error)|provider_|budget|stopped", re.I)


def test_trial(env, tmp_path):  # noqa: ANN001, F811
    out = Path(OUT)
    done = {json.loads(line)["id"] for line in out.read_text().splitlines() if line.strip()} if out.exists() else set()
    eng, _, login = env
    cl, h = login("trial")
    settings = Settings(session_secret=SecretStr(SECRET), allowed_origins=[ORIGIN], secret_store_dir=tmp_path / "sec",
                        analyzer_tool_root=TOOL_ROOT)
    limits = load_limits()
    cap = int(os.environ.get("TRACEX_TRIAL_MAX_PROCESSES", "0") or 0)
    if cap:
        # RLIMIT_NPROC counts every process and thread of the user, zombies included. A host that leaves orphaned
        # bwrap zombies (no init to reap them) fills the limit and every later sandbox fails to start. This raises the
        # per-tool process cap for the run only; it does not change what a tool reads or reports. Record it.
        limits = limits.model_copy(update={"analyzer_max_processes": cap})
    store = LocalObjectStore(tmp_path / "obj")
    factory = worker_main.SeamFactory(eng, wiring.build_gateway(eng, settings, limits))
    body: dict = {}
    if MODE == "hybrid":
        assert KEY, "hybrid mode needs the provider key in TRACEX_TEST_<PROVIDER>_API_KEY"
        created = cl.post("/v1/model-connections", json={"provider": PROVIDER, "api_key": KEY},
                          headers={**h, "Idempotency-Key": "trial-connection"})
        assert created.status_code == 201
        cid = created.json()["id"]
        verified = cl.post(f"/v1/model-connections/{cid}/verify", headers=h)
        assert verified.status_code == 200 and verified.json()["status"] == "ready", verified.json()
        shared = cl.put("/v1/account/code-sharing", json={"share_code_with_models": True}, headers=h)
        assert shared.status_code == 200 and shared.json()["share_code_with_models"] is True
        body = {"model_connection_id": cid}
    captured: list[str] = []

    class _Grab(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            if record.levelno >= logging.ERROR:
                exc = record.exc_info[1] if record.exc_info else None
                detail = f" | {type(exc).__name__}: {str(exc)[:160]} detail={getattr(exc, 'detail', '')[-300:]!r}" if exc else ""
                captured.append(f"{record.getMessage()[:160]}" + detail)

    logging.getLogger("tracex").addHandler(_Grab())
    for case in (holdout_cases() if os.environ.get("TRACEX_TRIAL_HALF") == "holdout" else development_cases()):
        captured.clear()
        if case["id"] in done:
            continue
        if MODE == "rules":  # the scan quota is per account: one account per case keeps the runner from measuring the quota
            cl, h = login(f"trial-{len(done)}")
        src = CORPUS / "sources" / case["id"]
        row: dict = {"id": case["id"], "mode": MODE}
        if not src.exists():
            row["status"] = "sources_missing"
        else:
            data = trial_zip(src)
            row["upload_bytes"] = len(data)
            try:
                pid, aid, _, _ = setup_project(cl, h, data)
                scan = cl.post(f"/v1/projects/{pid}/scans", json={"asset_id": aid, **body},
                               headers={**h, "Idempotency-Key": f"trial-{len(done)}-{case['id'][:40]}"})
                assert scan.status_code == 202, scan.text[:200]
                _run_jobs(eng, settings, limits, store, factory)
                sid = scan.json()["scan_id"]
                st = cl.get(f"/v1/projects/{pid}/scans/{sid}").json()
                state = st["state"]
                row["message"] = st.get("message")
                rep = cl.get(f"/v1/projects/{pid}/scans/{sid}/report")
                row["state"] = state
                if rep.status_code != 200:
                    row["status"] = "no_report"
                    row["server_errors"] = list(captured)
                else:
                    r = rep.json()
                    model = r["model"]
                    trouble = [x for x in r["limitations"] if MODEL_TROUBLE.search(x)]
                    findings = [{"weakness_id": f["weakness_id"], "path": f["locator"]["path"],
                                 "start": f["locator"].get("start_line", 1),
                                 "end": f["locator"].get("end_line", f["locator"].get("start_line", 1)),
                                 "origin": f["origin"]} for f in r["findings"]]
                    row.update(model={k: model[k] for k in ("calls", "charged_tokens", "stopped")},
                               limitations=r["limitations"], model_trouble=trouble, findings=findings)
                    if state in ("failed", "cancelled"):
                        row["status"] = "failed"
                    elif MODE == "hybrid" and (model["calls"] == 0 or model["stopped"] or trouble):
                        row["status"] = "unmeasured"
                    else:
                        row["status"] = "ok"
            except AssertionError as exc:
                row["status"] = "failed"
                row["detail"] = str(exc)[:200]
        with out.open("a") as fh:
            fh.write(json.dumps(row) + "\n")
        done.add(case["id"])
