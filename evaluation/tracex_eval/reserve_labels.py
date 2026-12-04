"""Labels for the reserve: two blind readers, an adjudication of every disagreement, and a guard on scoring (R1.4).

A reader gets ``python -m tracex_eval.blind_sheet reserve`` (candidate lines only: no label, no Semgrep output, no other
reader's judgement) and returns a JSON file in ``datasets/express-config-corpus/reserve-labels/``:

    {"reader": "<name>", "blind_to": ["labels", "semgrep", "other reader"],
     "judgements": [{"case": "...", "file": "...", "line": 12, "judgement": "weakness|not_weakness|unsure", "weakness_id": "WK-001"}]}

``compare`` measures agreement. ``merge`` keeps every line both readers call the same weakness and needs an adjudication
decision (a third person, who also sees neither Semgrep output nor either judgement before deciding) for every other line, so
no label comes from one reader alone. ``write`` freezes ``reserve-labels.json`` against the manifest digest. Only then does
``labelled_cases`` return cases, and ``check_run`` allows a run, once per configuration digest, logged like the holdout.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Any

from tracex_eval import express_corpus as ec
from tracex_eval import reserve, thresholds

DIR = ec.ROOT / f"{reserve.PREFIX}-labels"
LABELS = ec.ROOT / f"{reserve.PREFIX}-labels.json"
LOG = Path(__file__).resolve().parents[1] / "reports" / f"{reserve.PREFIX}-access-log.jsonl"
JUDGEMENTS = ("weakness", "not_weakness", "unsure")
REQUIRED_BLIND = {"labels", "semgrep", "other reader"}


class LabelsError(RuntimeError):
    pass


Key = tuple[str, str, int]


def manifest_digest() -> str:
    return hashlib.sha256(reserve.MANIFEST.read_bytes()).hexdigest()


def read_reader(doc: Any) -> dict[Key, tuple[str, str]]:
    """One reader's file as {(case, file, line): (judgement, weakness_id)}. Refuses a reader who saw labels or tool output."""
    if not isinstance(doc, dict) or not doc.get("reader") or not REQUIRED_BLIND <= set(doc.get("blind_to", [])):
        raise LabelsError("a reader file names the reader and states blind_to labels, semgrep and other reader")
    out: dict[Key, tuple[str, str]] = {}
    for j in doc.get("judgements", []):
        k = (j["case"], j["file"], int(j["line"]))
        w = j.get("weakness_id", "") if j["judgement"] == "weakness" else ""
        if j["judgement"] not in JUDGEMENTS or (j["judgement"] == "weakness" and w not in ec.WEAKNESSES) or k in out:
            raise LabelsError(f"bad or repeated judgement at {k}")
        out[k] = (j["judgement"], w)
    return out


def compare(a: dict[Key, tuple[str, str]], b: dict[Key, tuple[str, str]]) -> dict[str, Any]:
    """Agreement on the lines both readers judged, and the lines to adjudicate (different, unsure, or judged by one only)."""
    both = sorted(set(a) & set(b))
    agree = [k for k in both if a[k] == b[k] and a[k][0] != "unsure"]
    disagree = sorted(set(a) ^ set(b)) + [k for k in both if k not in set(agree)]
    pos_a = sum(a[k][0] == "weakness" for k in both)
    pos_b = sum(b[k][0] == "weakness" for k in both)
    n = len(both)
    po = sum((a[k][0] == "weakness") == (b[k][0] == "weakness") for k in both) / n if n else None
    pe = (pos_a / n * pos_b / n + (1 - pos_a / n) * (1 - pos_b / n)) if n else None
    kappa = None if po is None or pe is None or pe == 1 else round((po - pe) / (1 - pe), 3)
    return {"lines_both": n, "agreed": len(agree), "to_adjudicate": sorted(set(disagree)), "kappa_weakness_vs_not": kappa}


def merge(a: dict[Key, tuple[str, str]], b: dict[Key, tuple[str, str]], decisions: dict[Key, tuple[str, str]]) -> dict[str, list[dict[str, Any]]]:
    """Per-case labels. Every line to adjudicate needs a decision that is not 'unsure'."""
    cmp = compare(a, b)
    final: dict[Key, tuple[str, str]] = {k: a[k] for k in set(a) & set(b) if k not in set(cmp["to_adjudicate"])}
    for k in cmp["to_adjudicate"]:
        d = decisions.get(k)
        if d is None or d[0] == "unsure":
            raise LabelsError(f"no adjudication decision for {k}")
        final[k] = d
    labels: dict[str, list[dict[str, Any]]] = {}
    for (case, file, line), (j, w) in sorted(final.items()):
        if j == "weakness":
            labels.setdefault(case, []).append({"weakness_id": w, "file": file, "line": line})
    return labels


def write(reader_files: list[Path], adjudication: Path) -> dict[str, Any]:
    if len(reader_files) != 2:
        raise LabelsError("two reader files are required")
    docs = [json.loads(p.read_text(encoding="utf-8")) for p in reader_files]
    if docs[0]["reader"] == docs[1]["reader"]:
        raise LabelsError("the two readers must be different people")
    a, b = (read_reader(d) for d in docs)
    adj = json.loads(adjudication.read_text(encoding="utf-8"))
    decisions = {(j["case"], j["file"], int(j["line"])): (j["judgement"], j.get("weakness_id", "")) for j in adj["decisions"]}
    labels = merge(a, b, decisions)
    man = reserve.load()
    doc = {"version": 1, "manifest_sha256": manifest_digest(), "readers": [d["reader"] for d in docs],
           "adjudicator": adj["adjudicator"], "agreement": {k: v for k, v in compare(a, b).items() if k != "to_adjudicate"},
           "cases": [{k: c[k] for k in ("id", "repository", "commit", "license")} | {"labels": labels.get(c["id"], [])}
                     for c in man["cases"]]}
    LABELS.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    return doc


def labelled_cases(path: Path = LABELS) -> list[dict[str, Any]]:
    """The reserve cases with their labels, or a refusal: no labels, a changed manifest, or fewer than two readers."""
    if not path.exists():
        raise LabelsError("the reserve has no labels yet: two blind readers and an adjudication are needed")
    doc = json.loads(path.read_text(encoding="utf-8"))
    if doc["manifest_sha256"] != manifest_digest():
        raise LabelsError("the manifest changed after the labels were frozen")
    if len(set(doc["readers"])) < 2 or not doc.get("adjudicator"):
        raise LabelsError("two different readers and an adjudicator are required")
    return ec.validate({"version": 1, "cases": doc["cases"]})


def read_log(path: Path = LOG) -> list[dict[str, Any]]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()] if path.exists() else []


def check_run(config_digest: str, path: Path = LOG, labels: Path = LABELS) -> None:
    """Raise unless this configuration may be scored on the reserve: labelled, thresholds approved, first time."""
    if not config_digest:
        raise LabelsError("a frozen configuration digest is required")
    labelled_cases(labels)
    thresholds.require_approved()
    if any(r["config_digest"] == config_digest for r in read_log(path)):
        raise LabelsError("this configuration was already scored on the reserve: freeze a new configuration")


def record_run(config_digest: str, result_digest: str, who: str, path: Path = LOG, labels: Path = LABELS) -> dict[str, Any]:
    check_run(config_digest, path, labels)
    row = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "who": who, "config_digest": config_digest,
           "result_digest": result_digest, "manifest_sha256": manifest_digest()}
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, sort_keys=True) + "\n")
    return row


def compare_cli(a: str, b: str) -> None:
    r = compare(read_reader(json.loads(Path(a).read_text())), read_reader(json.loads(Path(b).read_text())))
    print(json.dumps({**r, "to_adjudicate": [list(k) for k in r["to_adjudicate"]]}, indent=1))


if __name__ == "__main__":
    if sys.argv[1:2] == ["compare"] and len(sys.argv) == 4:
        compare_cli(sys.argv[2], sys.argv[3])
    elif sys.argv[1:2] == ["write"] and len(sys.argv) == 5:
        write([Path(sys.argv[2]), Path(sys.argv[3])], Path(sys.argv[4]))
    else:
        sys.exit("usage: python -m tracex_eval.reserve_labels compare <reader-a.json> <reader-b.json> | write <a> <b> <adjudication.json>")
