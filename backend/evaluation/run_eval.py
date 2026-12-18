"""Evaluate the full pipeline on the labeled dataset and report measured metrics (Task 7).

Runs every file through the same code the product uses (processing -> LLM extraction ->
grounding -> validation) and compares the output with labels.json.

Metrics
- Field accuracy for each of the 9 required fields (a correct null counts as correct)
- Hallucination count: a value returned where the document has none
- Line-item accuracy and exact-match invoice rate (every field correct)
- Document success rate (processed as expected; broken files rejected cleanly)
- Failure rate (documents that failed unexpectedly)
- Review-flag recall on invoices with planted errors/missing data, and false-review rate on clean ones
- Processing time per document (mean, p50, p95) overall, per stage and per category

Usage
  python -m evaluation.run_eval                     # uses LLM_PROVIDER from the environment (.env)
  python -m evaluation.run_eval --provider gemini --sleep 4    # pause between documents (free-tier rate limits)
  python -m evaluation.run_eval --provider oracle   # perfect stand-in LLM: measures the pipeline ceiling only
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import statistics
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from rapidfuzz import fuzz

from app.extraction.grounding import normalise_date, to_decimal
from app.extraction.providers import MockProvider, get_provider
from app.extraction.schema import FIELD_NAMES
from app.pipeline import run_pipeline

HERE = Path(__file__).parent
FIELDS = [*FIELD_NAMES, "line_items"]


# ------------------------------------------------------------------------------ comparison
def _key(s) -> str:
    return "".join(ch for ch in str(s or "").lower() if ch.isalnum())


def field_equal(name: str, truth, pred) -> bool:
    if truth is None or pred is None:
        return truth is None and pred is None
    if name in ("subtotal", "tax", "total"):
        return abs(to_decimal(truth) - to_decimal(pred)) <= to_decimal(0.01)
    if name == "invoice_date":
        return normalise_date(str(pred))[0] == truth
    if name == "currency":
        return str(truth).upper() == str(pred).upper()
    if name == "invoice_number":
        return _key(truth) == _key(pred)
    return _key(truth) == _key(pred) or fuzz.ratio(_key(truth), _key(pred)) >= 95


def line_equal(t: dict, p: dict) -> bool:
    nums = all(
        (t[k] is None and p.get(k) is None) or (t[k] is not None and p.get(k) is not None and abs(to_decimal(t[k]) - to_decimal(p[k])) <= to_decimal(0.01))
        for k in ("quantity", "unit_price", "amount")
    )
    return nums and fuzz.token_set_ratio(t["description"] or "", p.get("description") or "") >= 90


def compare_invoice(truth: dict, pred: dict | None) -> dict:
    out = {"fields": {}, "hallucinated": [], "missed": [], "wrong": [], "lines_total": len(truth["line_items"]), "lines_correct": 0}
    for f in FIELD_NAMES:
        t = truth[f]
        p = None if pred is None else pred.get(f)
        ok = field_equal(f, t, p)
        out["fields"][f] = ok
        if not ok:
            (out["hallucinated"] if t is None else out["missed"] if p is None else out["wrong"]).append(f)
    pred_lines = list(pred["line_items"]) if pred else []
    for tl in truth["line_items"]:
        match = next((pl for pl in pred_lines if line_equal(tl, pl)), None)
        if match is not None:
            out["lines_correct"] += 1
            pred_lines.remove(match)
    out["fields"]["line_items"] = out["lines_correct"] == len(truth["line_items"]) and not pred_lines
    out["extra_lines"] = len(pred_lines)
    out["exact"] = all(out["fields"].values())
    return out


def match_invoices(truths: list[dict], preds: list[dict]) -> list[tuple[dict, dict | None]]:
    """Pair predicted invoices with labeled ones: by invoice number first, then by order."""
    remaining = list(preds)
    pairs: list[tuple[dict, dict | None]] = []
    for t in truths:
        hit = next((p for p in remaining if t["invoice_number"] and _key(p.get("invoice_number")) == _key(t["invoice_number"])), None)
        if hit is None and remaining and not t["invoice_number"]:
            hit = remaining[0]
        if hit is not None:
            remaining.remove(hit)
        pairs.append((t, hit))
    return pairs


# ------------------------------------------------------------------------------ oracle
def oracle_provider(labels: dict) -> MockProvider:
    """A 'perfect LLM' that returns the labeled values. Measures OCR + grounding + validation only."""
    by_number = {inv["invoice_number"]: inv for d in labels["documents"] for inv in d["invoices"] if inv["invoice_number"]}
    no_number = [inv for d in labels["documents"] for inv in d["invoices"] if not inv["invoice_number"]]

    def wrap(v, money=False):
        ev = None if v is None else (f"{v:,.2f}" if money else str(v))
        return {"value": v, "confidence": 0.95 if v is not None else 0, "evidence": ev}

    def to_llm(inv):
        out = {f: wrap(inv[f], f in ("subtotal", "tax", "total")) for f in FIELD_NAMES}
        out["line_items"] = [{**li, "confidence": 0.95} for li in inv["line_items"]]
        return {**out, "pages": [], "warnings": []}

    def respond(prompt: str):
        found = [to_llm(inv) for num, inv in by_number.items() if num in prompt]
        found += [to_llm(inv) for inv in no_number if inv["supplier_name"] and inv["supplier_name"] in prompt]
        return {"invoices": found}

    return MockProvider(respond, model="oracle")


# ------------------------------------------------------------------------------ run
def pct(n: int, d: int) -> str:
    return f"{100 * n / d:.1f}%" if d else "n/a"


def percentile(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    k = (len(values) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (k - lo)


def run(dataset: Path, provider_name: str | None, sleep: float, limit: int | None) -> dict:
    labels = json.loads((dataset / "labels.json").read_text())
    docs = labels["documents"][:limit] if limit else labels["documents"]
    if provider_name == "oracle":
        provider = oracle_provider(labels)
    else:
        provider = get_provider(provider_name)

    rows, started = [], time.perf_counter()
    for i, d in enumerate(docs, start=1):
        data = (dataset / "files" / d["file"]).read_bytes()
        t0 = time.perf_counter()
        res = run_pipeline(d["file"], data, provider=provider)
        wall_ms = int((time.perf_counter() - t0) * 1000)
        preds = [o.invoice.simple() for o in res.invoices]
        review = [o.validation.needs_review for o in res.invoices]
        comparisons = [compare_invoice(t, p) for t, p in match_invoices(d["invoices"], preds)]
        ok = (res.status == "failed") if d["expect"] == "failed" else (res.status != "failed" and len(preds) == len(d["invoices"]))
        rows.append({
            "file": d["file"], "category": d["category"], "expect": d["expect"], "expect_review": d["expect_review"],
            "status": res.status, "error": (res.error or {}).get("code"), "error_stage": (res.error or {}).get("stage"),
            "success": ok, "invoices_expected": len(d["invoices"]), "invoices_found": len(preds),
            "flagged_review": any(review), "comparisons": comparisons, "wall_ms": wall_ms, "timings_ms": res.timings_ms,
            "used_ocr": bool(res.document and res.document.used_ocr),
            "images_sent": res.extraction.images_sent if res.extraction else 0,
            "llm_calls": res.extraction.llm_calls if res.extraction else 0,
        })
        status = "OK " if ok else "BAD"
        exact = sum(c["exact"] for c in comparisons)
        print(f"[{i:>2}/{len(docs)}] {status} {d['file']:<22} {res.status:<13} invoices {len(preds)}/{len(d['invoices'])}  exact {exact}/{len(comparisons)}  {wall_ms} ms")
        if sleep and i < len(docs):
            time.sleep(sleep)
    total_s = time.perf_counter() - started
    return summarise(rows, provider, total_s, dataset)


def summarise(rows: list[dict], provider, total_s: float, dataset: Path) -> dict:
    comps = [c for r in rows for c in r["comparisons"]]
    field_ok = {f: sum(c["fields"][f] for c in comps) for f in FIELDS}
    n = len(comps)
    processed_expected = [r for r in rows if r["expect"] == "processed"]
    clean = [r for r in processed_expected if not r["expect_review"]]
    planted = [r for r in processed_expected if r["expect_review"]]
    times = [r["wall_ms"] for r in rows if r["expect"] == "processed" and r["status"] != "failed"]
    by_cat = defaultdict(list)
    for r in rows:
        by_cat[r["category"]].append(r)

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "provider": provider.name, "model": provider.model,
        "dataset": {"documents": len(rows), "invoices": n, "path": str(dataset)},
        "field_accuracy": {f: field_ok[f] / n if n else None for f in FIELDS},
        "overall_field_accuracy": sum(field_ok.values()) / (n * len(FIELDS)) if n else None,
        "exact_invoice_rate": sum(c["exact"] for c in comps) / n if n else None,
        "line_item_accuracy": sum(c["lines_correct"] for c in comps) / max(1, sum(c["lines_total"] for c in comps)),
        "hallucinated_values": sum(len(c["hallucinated"]) for c in comps),
        "missed_values": sum(len(c["missed"]) for c in comps),
        "wrong_values": sum(len(c["wrong"]) for c in comps),
        "document_success_rate": sum(r["success"] for r in rows) / len(rows),
        "failure_rate": sum(1 for r in processed_expected if r["status"] == "failed") / max(1, len(processed_expected)),
        "corrupted_rejected_cleanly": f"{sum(r['success'] for r in rows if r['expect'] == 'failed')}/{sum(1 for r in rows if r['expect'] == 'failed')}",
        "review_recall_on_planted_issues": sum(r["flagged_review"] for r in planted) / max(1, len(planted)),
        "false_review_rate_on_clean": sum(r["flagged_review"] for r in clean) / max(1, len(clean)),
        "time_ms": {"mean": statistics.mean(times) if times else 0, "p50": percentile(times, 0.5), "p95": percentile(times, 0.95),
                    "max": max(times) if times else 0},
        "stage_mean_ms": {s: statistics.mean([r["timings_ms"].get(s, 0) for r in rows if r["timings_ms"].get(s) is not None and r["status"] != "failed"] or [0])
                          for s in ("processing", "extraction", "validation")},
        "throughput_docs_per_min": len(rows) / total_s * 60 if total_s else None,
        "total_runtime_s": total_s,
        "llm_calls": sum(r["llm_calls"] for r in rows),
        "images_sent": sum(r["images_sent"] for r in rows),
        "by_category": {
            cat: {
                "documents": len(rs),
                "success": sum(r["success"] for r in rs) / len(rs),
                "field_accuracy": (lambda cs: sum(sum(c["fields"].values()) for c in cs) / (len(cs) * len(FIELDS)) if cs else None)(
                    [c for r in rs for c in r["comparisons"]]),
                "mean_ms": statistics.mean([r["wall_ms"] for r in rs]),
            } for cat, rs in sorted(by_cat.items())
        },
        "errors": [{"file": r["file"], "category": r["category"], "status": r["status"], "error": r["error"],
                    "missed": sorted({f for c in r["comparisons"] for f in c["missed"]}),
                    "wrong": sorted({f for c in r["comparisons"] for f in c["wrong"]}),
                    "hallucinated": sorted({f for c in r["comparisons"] for f in c["hallucinated"]})}
                   for r in rows if not r["success"] or any(not c["exact"] for c in r["comparisons"])],
    }
    return {"summary": summary, "rows": rows}


def write_report(result: dict, out_dir: Path) -> Path:
    s, rows = result["summary"], result["rows"]
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "results.json").write_text(json.dumps(result, indent=2, default=str))
    with (out_dir / "per_document.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["file", "category", "status", "success", "invoices_found", "invoices_expected", "exact_invoices", "flagged_review", "wall_ms", "error"])
        for r in rows:
            w.writerow([r["file"], r["category"], r["status"], r["success"], r["invoices_found"], r["invoices_expected"],
                        sum(c["exact"] for c in r["comparisons"]), r["flagged_review"], r["wall_ms"], r["error"] or ""])

    f = lambda v: f"{100 * v:.1f}%" if isinstance(v, float) else str(v)  # noqa: E731
    oracle = s["model"] == "oracle"
    lines = [
        f"# Evaluation report — {s['provider']} / {s['model']}",
        "",
        f"Generated {s['generated_at']} on {s['dataset']['documents']} labeled documents containing {s['dataset']['invoices']} invoices.",
        "",
    ]
    if oracle:
        lines += ["> **Pipeline ceiling run.** The LLM was replaced by an oracle that returns the labeled values,",
                  "> so these numbers measure OCR, grounding and validation only. They are **not** AI extraction accuracy.", ""]
    lines += [
        "## Headline metrics", "",
        "| Metric | Value |", "|---|---|",
        f"| Overall field accuracy (9 fields) | **{f(s['overall_field_accuracy'])}** |",
        f"| Invoices with every field correct | {f(s['exact_invoice_rate'])} |",
        f"| Line-item accuracy | {f(s['line_item_accuracy'])} |",
        f"| Document success rate | **{f(s['document_success_rate'])}** |",
        f"| Failure rate (unexpected failures) | {f(s['failure_rate'])} |",
        f"| Corrupted files rejected cleanly | {s['corrupted_rejected_cleanly']} |",
        f"| Hallucinated values (value returned where the document has none) | **{s['hallucinated_values']}** |",
        f"| Missed values / wrong values | {s['missed_values']} / {s['wrong_values']} |",
        f"| Review flag raised on planted problems (recall) | {f(s['review_recall_on_planted_issues'])} |",
        f"| Review flag raised on clean invoices (false-review rate) | {f(s['false_review_rate_on_clean'])} |",
        f"| Processing time per document: mean / p50 / p95 | {s['time_ms']['mean']:.0f} / {s['time_ms']['p50']:.0f} / {s['time_ms']['p95']:.0f} ms |",
        f"| Mean time per stage: processing / extraction / validation | {s['stage_mean_ms']['processing']:.0f} / {s['stage_mean_ms']['extraction']:.0f} / {s['stage_mean_ms']['validation']:.0f} ms |",
        f"| LLM calls / page images sent | {s['llm_calls']} / {s['images_sent']} |",
        f"| Throughput (single worker, sequential) | {s['throughput_docs_per_min']:.1f} documents/min |",
        "",
        "## Accuracy per field", "",
        "| Field | Accuracy |", "|---|---|",
        *[f"| {k} | {f(v)} |" for k, v in s["field_accuracy"].items()],
        "",
        "## By document category", "",
        "| Category | Docs | Success | Field accuracy | Mean time |", "|---|---|---|---|---|",
        *[f"| {c} | {v['documents']} | {f(v['success'])} | {f(v['field_accuracy']) if v['field_accuracy'] is not None else 'n/a'} | {v['mean_ms']:.0f} ms |"
          for c, v in s["by_category"].items()],
        "",
        "## Documents with errors", "",
    ]
    if s["errors"]:
        lines += ["| File | Category | Status | Missed | Wrong | Hallucinated |", "|---|---|---|---|---|---|"]
        lines += [f"| {e['file']} | {e['category']} | {e['status']}{' (' + e['error'] + ')' if e['error'] else ''} | {', '.join(e['missed']) or '—'} | {', '.join(e['wrong']) or '—'} | {', '.join(e['hallucinated']) or '—'} |"
                  for e in s["errors"]]
    else:
        lines.append("None.")
    lines += ["", "## Method", "",
              "- Each file runs through the production pipeline (`app.pipeline.run_pipeline`).",
              "- Money values must match within 0.01; dates must match exactly; names are compared case- and punctuation-insensitively.",
              "- A field that is absent from the document is correct only if the system returns null.",
              "- Expected-failure files (corrupted/empty) count as a success when they are rejected with a clear error.",
              "- Times are wall-clock on the machine that ran the evaluation, one document at a time.",
              "- Dataset: `evaluation/dataset` (regenerate with `python -m evaluation.build_dataset`). It is synthetic, so labels are exact;",
              "  see the README for its limits."]
    path = out_dir / "report.md"
    path.write_text("\n".join(lines) + "\n")
    return path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dataset", default=str(HERE / "dataset"))
    ap.add_argument("--provider", default=None, help="gemini | anthropic | ollama | oracle (default: LLM_PROVIDER)")
    ap.add_argument("--sleep", type=float, default=float(os.environ.get("EVAL_SLEEP", 0)), help="seconds between documents")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    result = run(Path(a.dataset), a.provider, a.sleep, a.limit)
    s = result["summary"]
    out = Path(a.out) if a.out else HERE / "results" / (s["provider"] if s["model"] != "oracle" else "oracle")
    path = write_report(result, out)
    print(f"\nOverall field accuracy {pct(round(s['overall_field_accuracy'] * 10000), 10000)} · success rate "
          f"{s['document_success_rate']:.1%} · hallucinated values {s['hallucinated_values']}\nReport: {path}")


if __name__ == "__main__":
    main()
