"""AI readers for the reserve labels (R1.4): two blind readers and one adjudicator over OpenRouter.

This is the tool that produced `datasets/express-config-corpus/reserve-labels/`. It is not a person and it is not a
replacement for a human reader: `docs/foundation/reserve-labels-ai.md` records what it is, which models ran, the prompt,
and the limits that come with AI-produced labels.

What it does, mirroring `docs/foundation/evaluation-reserve.md` step 1 and 2 with models in the reader seats:

    sheet    the candidate lines for the reserve (`tracex_eval.blind_sheet reserve`), one row per line
    run      one reader: the sheet plus the weakness records plus the code around each candidate line, in chunks of
             whole cases. No label, no rule output, no other reader's judgement reaches the prompt.
    compare  agreement between two reader files (`tracex_eval.reserve_labels compare` does the same thing)
    adjudicate  the lines the two readers did not judge the same way, decided by a third model that sees the same
             source and the records but neither reader's judgement

The key is read from `OPENROUTER_API_KEY` and never written anywhere. Free models are used, so the prompt is sent to an
endpoint that does not carry a zero-data-retention guarantee: the key's own data policy decides that, and no product path
uses this script.

    export OPENROUTER_API_KEY=...
    python -m tracex_eval.blind_sheet reserve > /tmp/sheet.csv
    python evaluation/tools/reserve_ai_reader.py run --reader "ai-reader-1" --model baidu/ernie-5.5-flash-preview:free \\
        --sheet /tmp/sheet.csv --out /tmp/reader-1.json
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

WEAKNESSES = ("WK-001", "WK-014", "WK-015", "WK-016")
KINDS = ("cookie/session", "cors", "errorhandler")
WINDOW = 3
API = "https://openrouter.ai/api/v1/chat/completions"
ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / "evaluation" / "datasets" / "express-config-corpus"
SOURCES = CORPUS / ("reserve-enriched-sources" if os.environ.get("TRACEX_RESERVE_BATCH") == "enriched" else "reserve-sources")

SYSTEM = """You are an independent code-label reader for a security-review evaluation. You judge candidate source lines for four Express configuration weaknesses.

You have not seen any label, any static-analysis or rule output, and no other reader's judgement. Do not try to infer what a tool or another reader would say; judge the code itself.

The weakness records below are the project's definitions of the four weaknesses. They are definitions, not findings:

{records}

How to judge a candidate line:
- weakness: the marked line, or a line within {window} lines of it, is the setting or call that the record describes. Read the whole excerpt, not only the marked line: check the enclosing options object, whether a condition or environment variable guards the call, whether the import exists, and what the value actually is.
- not_weakness: the code is present but does not meet the record (a safe value, a guarded call, a different library or object, a test or example, a default that is already safe).
- unsure: the excerpt does not show enough to decide (the value is computed, the options object is elsewhere, the call is dynamic).
A safe value is not a weakness. Only the exact weakness described in the record counts.

Reply with ONE JSON object and nothing else, no markdown fences, no prose:
{{"judgements": [{{"case": "<case id>", "file": "<path>", "line": <int>, "judgement": "weakness|not_weakness|unsure", "weakness_id": "WK-0xx or empty"}}]}}
Give exactly one judgement for every candidate line listed, in the order listed. weakness_id is set only when judgement is "weakness", otherwise ""."""

ADJUDICATE = """You are the adjudicator for one candidate source line in a security-review evaluation. Two readers have judged the lines below and did not agree; you decide. You have not seen either judgement, and you must not try to infer them.

The weakness records below are the project's definitions of the four weaknesses. They are definitions, not findings:

{records}

For each candidate line: "weakness" when the marked line, or a line within {window} lines of it, is the setting or call the record describes; "not_weakness" when the code is there but does not meet the record; "unsure" only when the excerpt cannot support a decision. Read the whole excerpt, not only the marked line.

Reply with ONE JSON object and nothing else:
{{"decisions": [{{"case": "<case id>", "file": "<path>", "line": <int>, "judgement": "weakness|not_weakness", "weakness_id": "WK-0xx or empty", "reason": "<one line>"}}]}}
Every line needs a decision and it may not be "unsure": a line goes back to the sheet only if both readers and the adjudicator cannot decide it."""


def weakness_records(records_dir: Path | None = None) -> list[dict]:
    out = []
    for w in WEAKNESSES:
        d = json.loads(((records_dir or ROOT / "knowledge" / "weaknesses") / f"{w}.json").read_text())
        out.append({k: d[k] for k in ("id", "name", "cwe", "description", "evidence_predicates", "remediation", "limitations")})
    return out


def read_sheet(path: Path) -> list[dict]:
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    return [{"case": r["case"], "file": r["file"], "line": int(r["line"]), "kind": r["kind"]} for r in rows]


def excerpt(root: Path, case: str, rel: str, lines: list[int], small_file: int = 260) -> tuple[str, int]:
    """The code a reader sees: the whole file when it is small, otherwise its imports plus a window around each line."""
    text = (root / case / rel).read_text(encoding="utf-8", errors="replace").splitlines()
    n = len(text)
    keep: set[int] = set()
    if n <= small_file:
        keep = set(range(1, n + 1))
    else:
        keep |= set(range(1, min(45, n) + 1))
        for ln in lines:
            keep |= set(range(max(1, ln - 30), min(n, ln + 12) + 1))
    out, prev = [], 0
    for i in sorted(keep):
        if prev and i != prev + 1:
            out.append("...")
        out.append(f"{i:>5}: {text[i - 1]}")
        prev = i
    return "\n".join(out), n


def case_block(root: Path, case: str, rows: list[dict]) -> str:
    by_file: dict[str, list[dict]] = {}
    for r in rows:
        by_file.setdefault(r["file"], []).append(r)
    parts = [f"## Case {case}"]
    for rel in sorted(by_file):
        rs = by_file[rel]
        ex, total = excerpt(root, case, rel, [r["line"] for r in rs])
        cands = ", ".join(f"{r['line']} ({r['kind']})" for r in sorted(rs, key=lambda x: x["line"]))
        parts.append(f"### File {rel} ({total} lines)\nCandidate lines: {cands}\n```\n{ex}\n```")
    return "\n\n".join(parts)


def blocks(rows: list[dict], root: Path, max_rows: int = 110, max_chars: int = 150_000) -> list[list[str]]:
    cases: dict[str, list[dict]] = {}
    for r in rows:
        cases.setdefault(r["case"], []).append(r)
    out, cur, nrows = [], [], 0
    for case in sorted(cases):
        block = case_block(root, case, cases[case])
        if cur and (nrows + len(cases[case]) > max_rows or sum(map(len, cur)) + len(block) > max_chars):
            out.append(cur)
            cur, nrows = [], 0
        cur.append(block)
        nrows += len(cases[case])
    if cur:
        out.append(cur)
    return out


def expected_keys(text: str) -> list[tuple[str, str, int]]:
    keys, case, rel = [], None, None
    for line in text.splitlines():
        if line.startswith("## Case "):
            case = line[len("## Case "):].strip()
        elif line.startswith("### File "):
            rel = line[len("### File "):].rsplit(" (", 1)[0].strip()
        elif line.startswith("Candidate lines:"):
            keys += [(case, rel, int(n)) for n in re.findall(r"(\d+) \(", line)]
    return keys


def call(model: str, messages: list[dict], max_tokens: int, retries: int = 5) -> str:
    key = os.environ.get("OPENROUTER_API_KEY", "")
    if not key:
        raise SystemExit("set OPENROUTER_API_KEY: the script never stores or prints the key")
    body = json.dumps({"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": 0,
                       "usage": {"include": True}}).encode()
    last = None
    for attempt in range(retries):
        req = urllib.request.Request(API, data=body, headers={"Authorization": f"Bearer {key}",
                                                              "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=600) as r:
                doc = json.loads(r.read())
            if "error" in doc:
                raise RuntimeError(str(doc["error"])[:300])
            return doc["choices"][0]["message"].get("content") or ""
        except urllib.error.HTTPError as e:            # 429 and 5xx are retried; a spent daily free-model quota is not
            body = e.read()[:300]
            last = f"HTTP {e.code}: {body!r}"
            if e.code == 429 and b"free-models-per-day" in body:
                raise RuntimeError(last) from None
            time.sleep(min(45, 6 * (attempt + 1)))
        except Exception as e:                          # noqa: BLE001  a dropped stream is retried, not guessed
            last = repr(e)[:300]
            time.sleep(min(45, 6 * (attempt + 1)))
    raise RuntimeError(f"{model}: {last}")


def parse(content: str, field: str = "judgements") -> dict[tuple[str, str, int], tuple[str, str]]:
    if not content:
        return {}
    text = re.sub(r"^```(?:json)?|```$", "", content.strip(), flags=re.MULTILINE).strip()
    i, j = text.find("{"), text.rfind("}")
    if i < 0 or j < 0:
        return {}
    try:
        doc = json.loads(text[i:j + 1])
    except ValueError:
        return {}
    items = doc.get(field) if isinstance(doc, dict) else None
    if not isinstance(items, list):
        return {}
    out: dict[tuple[str, str, int], tuple[str, str]] = {}
    for x in items:
        try:
            k = (str(x["case"]), str(x["file"]), int(x["line"]))
            j2 = str(x["judgement"]).strip().lower().replace(" ", "_")
            w = str(x.get("weakness_id") or "").strip().upper()
        except (KeyError, TypeError, ValueError):
            continue
        if j2 not in ("weakness", "not_weakness", "unsure"):
            continue
        if j2 == "weakness" and w not in WEAKNESSES:
            j2, w = "unsure", ""
        out[k] = (j2, w if j2 == "weakness" else "")
    return out


def judge(model: str, blocks_: list[str], max_tokens: int, system: str, cache: Path | None, tag: str,
          depth: int = 0) -> dict[tuple[str, str, int], tuple[str, str]]:
    """One reply per group of cases. A truncated or unparsable reply is split and asked again, never guessed."""
    text = "\n\n".join(blocks_)
    want = expected_keys(text)
    saved = cache / f"{tag}-{depth}-{len(blocks_)}.json" if cache is not None else None
    if saved is not None and saved.exists() and json.loads(saved.read_text()).get("model") == model:
        content = json.loads(saved.read_text())["content"]  # a reply already received for this exact group is reused, not paid for again
    else:
        content = call(model, [{"role": "system", "content": system},
                               {"role": "user", "content": "Judge every candidate line in the cases below.\n\n" + text}],
                       max_tokens)
    got = {k: v for k, v in parse(content).items() if k in set(want)}
    if cache is not None:
        (cache / f"{tag}-{depth}-{len(blocks_)}.json").write_text(json.dumps(
            {"model": model, "expected": len(want), "parsed": len(got), "content": content}, indent=1))
    missing = [k for k in want if k not in got]
    if not missing:
        return got
    if len(blocks_) > 1:
        mid = len(blocks_) // 2
        print(json.dumps({"split": len(blocks_), "missing": len(missing)}), file=sys.stderr, flush=True)
        got.update(judge(model, blocks_[:mid], max_tokens, system, cache, tag, depth + 1))
        got.update(judge(model, blocks_[mid:], max_tokens, system, cache, tag, depth + 1))
        return got
    print(json.dumps({"unresolved": want[:1], "missing": len(missing)}), file=sys.stderr, flush=True)
    return got


def write_reader(path: Path, name: str, model: str, got: dict[tuple[str, str, int], tuple[str, str]], sheet_lines: int) -> None:
    doc = {"reader": name, "model": model,
           "blind_to": ["labels", "semgrep", "other reader", "reserve-labels.json"],
           "date": time.strftime("%Y-%m-%d"), "lines_in_sheet": sheet_lines,
           "judgements": [{"case": k[0], "file": k[1], "line": k[2], "judgement": v[0], "weakness_id": v[1]}
                          for k, v in sorted(got.items())]}
    path.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")


def cmd_run(args: argparse.Namespace) -> None:
    rows = read_sheet(args.sheet)
    groups = blocks(rows, args.sources, args.chunk_rows, args.chunk_chars)
    system = SYSTEM.format(records=json.dumps(weakness_records(), indent=1), window=WINDOW)
    args.cache.mkdir(parents=True, exist_ok=True)
    got: dict[tuple[str, str, int], tuple[str, str]] = {}
    for n, group in enumerate(groups, 1):
        part = judge(args.model, group, args.max_tokens, system, args.cache, f"{args.tag}-c{n:02d}")
        got.update(part)
        print(json.dumps({"chunk": n, "of": len(groups), "judged": len(part)}), flush=True)
    write_reader(args.out, args.reader, args.model, got, len(rows))
    print(json.dumps({"reader": args.reader, "model": args.model, "sheet_lines": len(rows), "judged": len(got),
                      "positives": sum(1 for v in got.values() if v[0] == "weakness")}))


def cmd_adjudicate(args: argparse.Namespace) -> None:
    """Decide the lines the two readers did not judge the same way, seeing neither judgement."""
    a = json.loads(Path(args.reader_a).read_text())["judgements"]
    b = json.loads(Path(args.reader_b).read_text())["judgements"]
    ka = {(j["case"], j["file"], j["line"]): (j["judgement"], j["weakness_id"]) for j in a}
    kb = {(j["case"], j["file"], j["line"]): (j["judgement"], j["weakness_id"]) for j in b}
    both = set(ka) & set(kb)
    agree = {k for k in both if ka[k] == kb[k] and ka[k][0] != "unsure"}
    dispute = sorted((set(ka) ^ set(kb)) | (both - agree))
    rows = [{"case": k[0], "file": k[1], "line": k[2], "kind": "adjudication"} for k in dispute]
    cases: dict[str, list[dict]] = {}
    for r in rows:
        cases.setdefault(r["case"], []).append(r)
    system = ADJUDICATE.format(records=json.dumps(weakness_records(), indent=1), window=WINDOW)
    args.cache.mkdir(parents=True, exist_ok=True)
    decisions: dict[tuple[str, str, int], tuple[str, str]] = {}
    order = sorted(cases)
    for start in range(0, len(order), args.cases_per_call):
        group = [case_block(args.sources, c, cases[c]) for c in order[start:start + args.cases_per_call]]
        text = "\n\n".join(group)
        want = expected_keys(text)
        content = call(args.model, [{"role": "system", "content": system},
                                    {"role": "user", "content": "Decide every candidate line below.\n\n" + text}],
                       args.max_tokens)
        (args.cache / f"adj-{start:03d}.json").write_text(json.dumps({"model": args.model, "content": content}, indent=1))
        got = {k: v for k, v in parse(content, "decisions").items() if k in set(want) and v[0] != "unsure"}
        decisions.update(got)
        print(json.dumps({"group": start // args.cases_per_call + 1, "lines": len(want), "decided": len(got)}), flush=True)
    doc = {"adjudicator": args.adjudicator, "model": args.model, "blind_to": ["labels", "semgrep", "reader judgements"],
           "date": time.strftime("%Y-%m-%d"), "lines_to_adjudicate": len(dispute),
           "decisions": [{"case": k[0], "file": k[1], "line": k[2], "judgement": v[0], "weakness_id": v[1]}
                         for k, v in sorted(decisions.items())]}
    Path(args.out).write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"lines_to_adjudicate": len(dispute), "decided": len(decisions)}))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="one blind reader over the sheet")
    r.add_argument("--reader", required=True)
    r.add_argument("--model", required=True)
    r.add_argument("--tag", required=True, help="prefix for the cached raw replies")
    r.add_argument("--sheet", type=Path, required=True)
    r.add_argument("--sources", type=Path, default=SOURCES)
    r.add_argument("--cache", type=Path, default=Path("/tmp/reserve-ai-reader"))
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--chunk-rows", type=int, default=110)
    r.add_argument("--chunk-chars", type=int, default=150_000)
    r.add_argument("--max-tokens", type=int, default=32_000)
    r.set_defaults(func=cmd_run)
    a = sub.add_parser("adjudicate", help="the lines the two readers did not judge the same way")
    a.add_argument("--reader-a", required=True)
    a.add_argument("--reader-b", required=True)
    a.add_argument("--adjudicator", required=True)
    a.add_argument("--model", required=True)
    a.add_argument("--sources", type=Path, default=SOURCES)
    a.add_argument("--cache", type=Path, default=Path("/tmp/reserve-ai-reader"))
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--cases-per-call", type=int, default=10)
    a.add_argument("--max-tokens", type=int, default=32_000)
    a.set_defaults(func=cmd_adjudicate)
    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
