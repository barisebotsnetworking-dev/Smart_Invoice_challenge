"""Evaluate the local extraction engine against test_invoices/*.expected.json.

Usage: python eval.py [--runs 3] [--no-cache] [--dir test_invoices] [--out docs/eval_output.md]

Runs the real pipeline (gate, prepare, extract, grounding, rules) `--runs` times per invoice and prints Markdown:
field-by-field accuracy, verdict match, and run-to-run consistency. Nothing is cached between runs (the pipeline
used here has no cache layer, so --no-cache is accepted for clarity and changes nothing).
"""
import argparse
import json
import sys
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from config import Config  # noqa: E402
from services.extractors import get_extractor  # noqa: E402
from services.seed_data import SEED_ROWS  # noqa: E402
from tools.run_pipeline import ledger_row_from, run_one  # noqa: E402

TEXT_FIELDS = ["vendor_name", "vendor_tax_id", "invoice_number", "po_number", "invoice_date", "due_date"]
MONEY_FIELDS = ["subtotal", "tax_amount", "discount_amount", "total_amount"]


def _t(s):
    return " ".join(str(s).split()).lower() if s not in (None, "") else None


def _m(s):
    if s in (None, ""):
        return None
    try:
        return Decimal(str(s))
    except InvalidOperation:
        return str(s)


def actual_fields(values: dict) -> dict:
    out = {k: values[k]["value"] for k in TEXT_FIELDS}
    out["currency"] = values["currency"]
    out.update({k: values[k]["normalized"] for k in MONEY_FIELDS})
    return out


def compare_fields(expected: dict, actual: dict):
    """Return list of (field, expected, actual, ok)."""
    rows = []
    for k, exp in expected.items():
        act = actual.get(k)
        ok = (_m(exp) == _m(act)) if k in MONEY_FIELDS else (_t(exp) == _t(act))
        rows.append((k, exp, act, ok))
    return rows


def compare_lines(expected: list, values: dict):
    got = values["line_items"]
    rows = []
    for i, e in enumerate(expected):
        g = got[i] if i < len(got) else None
        if g is None:
            rows.append((i, "description", e["description"], None, False))
            continue
        rows.append((i, "description", e["description"], g["description"], _t(e["description"]) == _t(g["description"])))
        for ek, gk in (("quantity", "quantity"), ("unit_price", "unit_price"), ("line_total", "line_total_normalized")):
            rows.append((i, ek, e.get(ek), g.get(gk), _m(e.get(ek)) == _m(g.get(gk))))
    if len(got) > len(expected):
        rows.append((len(expected), "extra rows", 0, len(got) - len(expected), False))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--no-cache", action="store_true")
    ap.add_argument("--dir", default=str(Path(__file__).resolve().parent / "test_invoices"))
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    base = Path(a.dir)
    manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    today = date.fromisoformat(manifest["generated_on"])
    extractor = get_extractor(Config)
    lines = [f"# Eval output", "",
             f"Engine: `{extractor.engine_id}`. Runs per invoice: {a.runs}. 'Today' for the rules: {today}. "
             f"Cache: none (`--no-cache` {'given' if a.no_cache else 'not given'}).", ""]
    summary = []
    detail = []
    first_runs: dict = {}
    for e in manifest["invoices"]:
        exp = json.loads((base / e["expected"]).read_text(encoding="utf-8"))
        runs = []
        for _ in range(a.runs):
            ledger = list(SEED_ROWS)
            for pid in e.get("prior", []):
                if pid not in first_runs:
                    pe = next(x for x in manifest["invoices"] if x["id"] == pid)
                    first_runs[pid] = run_one(pe, base, extractor, today, list(SEED_ROWS))
                ledger.append(ledger_row_from(first_runs[pid], pid))
            runs.append(run_one(e, base, extractor, today, ledger))
        first_runs.setdefault(e["id"], runs[0])
        sigs = [json.dumps({"v": r["values"], "verdict": r["result"].verdict,
                            "issues": sorted(i.id for i in r["result"].issues)}, sort_keys=True, default=str)
                for r in runs]
        consistent = len(set(sigs)) == 1
        r0 = runs[0]
        fr = compare_fields(exp["fields"], actual_fields(r0["values"]))
        lr = compare_lines(exp.get("line_items", []), r0["values"])
        ok_f = sum(1 for x in fr if x[3])
        ok_l = sum(1 for x in lr if x[4])
        verdict = r0["result"].verdict
        codes = sorted(i.id for i in r0["result"].issues)
        missing_codes = [c for c in exp.get("expected_codes", []) if not any(x.startswith(c) for x in codes)]
        avg = sum(r["seconds"] for r in runs) / len(runs)
        summary.append(
            f"| {e['id']} | {e['source']} | {exp['verdict']} | {verdict} | {'yes' if verdict == exp['verdict'] else 'NO'} | "
            f"{ok_f}/{len(fr)} | {ok_l}/{len(lr)} | {'yes' if consistent else 'NO'} | {avg:.1f} |")
        detail.append(f"### {e['id']} {e['file']} ({e['source']})")
        detail.append(f"Issues raised: {', '.join(codes) or 'none'}. Expected codes missing: {', '.join(missing_codes) or 'none'}.")
        wrong = [x for x in fr if not x[3]]
        wrong_l = [x for x in lr if not x[4]]
        if wrong or wrong_l:
            detail.append("")
            detail.append("| item | expected | got |")
            detail.append("|---|---|---|")
            for k, ex, ac, _ in wrong:
                detail.append(f"| {k} | {ex} | {ac} |")
            for i, k, ex, ac, _ in wrong_l:
                detail.append(f"| line {i} {k} | {ex} | {ac} |")
        else:
            detail.append("All expected fields and line items matched.")
        detail.append("")
    total_inv = len(manifest["invoices"])
    verdict_ok = sum(1 for s in summary if s.split("|")[5].strip() == "yes")
    lines += ["| id | source | expected verdict | actual verdict | match | fields ok | line cells ok | identical across runs | avg s/run |",
              "|---|---|---|---|---|---|---|---|---|"] + summary
    lines += ["", f"Verdicts matching: {verdict_ok}/{total_inv}. Identical across runs means the extracted values, "
              "verdict and issue ids were byte-equal in every run.", "", "## Differences from expected", ""] + detail
    text = "\n".join(lines) + "\n"
    print(text)
    if a.out:
        Path(a.out).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
