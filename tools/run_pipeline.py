"""Run the real local pipeline (gate, prepare, extract, grounding, rules) over test_invoices and print verdicts.

Usage: python tools/run_pipeline.py [--dir test_invoices] [--only 01,04]
Uses the manifest's generated_on date as 'today'. Prior invoices are inserted into the ledger first.
"""
import argparse
import json
import sys
import time
from datetime import date
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import Config  # noqa: E402
from services.document_service import extract_document  # noqa: E402
from services.extractors import get_extractor  # noqa: E402
from services.seed_data import SEED_ROWS  # noqa: E402
from services.validation_service import ValidationContext, evaluate  # noqa: E402


def run_one(entry: dict, base: Path, extractor, today: date, ledger: list) -> dict:
    raw = (base / entry["file"]).read_bytes()
    t0 = time.monotonic()
    out = extract_document(raw, Config, extractor)
    secs = time.monotonic() - t0
    values = out.result.schema.model_dump()
    meta = out.result.meta
    ctx = ValidationContext(
        source_kind=out.source_kind, fallback=out.fallback, fallback_reason=out.fallback_reason,
        file_hash=out.file_hash, grounding=out.grounding, candidates=out.result.candidates,
        pages_read=meta.get("pages_read", 1), pages_total=meta.get("pages_total", 1),
        ocr_conf=meta.get("ocr_mean_conf"),
        partial_text_layer=any(w.startswith("PARTIAL_TEXT_LAYER") for w in meta.get("warnings", [])))
    res = evaluate(values, ctx, ledger, current_id=None, today=today, po_threshold=Config.PO_THRESHOLD,
                   stale_days=Config.STALE_DAYS)
    return {"values": values, "result": res, "out": out, "seconds": secs}


def ledger_row_from(run: dict, entry_id: str) -> dict:
    v = run["values"]
    return {"id": f"prior-{entry_id}", "session_id": "demo", "vendor_name": v["vendor_name"]["value"],
            "vendor_tax_id": v["vendor_tax_id"]["value"], "invoice_number": v["invoice_number"]["value"],
            "invoice_date": v["invoice_date"]["value"], "total_amount": v["total_amount"]["normalized"],
            "file_hash": run["out"].file_hash, "status": "pending"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(Path(__file__).resolve().parent.parent / "test_invoices"))
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    base = Path(a.dir)
    manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    today = date.fromisoformat(manifest["generated_on"])
    extractor = get_extractor(Config)
    only = {x.strip() for x in a.only.split(",") if x.strip()}
    cache: dict = {}
    print(f"engine={extractor.engine_id} today={today}")
    print("id   | expected | actual | match | issues")
    for e in manifest["invoices"]:
        exp = json.loads((base / e["expected"]).read_text(encoding="utf-8"))
        ledger = list(SEED_ROWS)
        for pid in e.get("prior", []):
            if pid not in cache:
                pe = next(x for x in manifest["invoices"] if x["id"] == pid)
                cache[pid] = run_one(pe, base, extractor, today, list(SEED_ROWS))
            ledger.append(ledger_row_from(cache[pid], pid))
        if only and e["id"] not in only:
            continue
        r = run_one(e, base, extractor, today, ledger)
        cache.setdefault(e["id"], r)
        res = r["result"]
        codes = [i.id for i in res.issues]
        print(f"{e['id']:<4} | {exp['verdict']:<8} | {res.verdict:<6} | {'yes' if res.verdict == exp['verdict'] else 'NO '} | "
              f"{', '.join(codes) or '-'} ({r['seconds']:.1f}s)")


if __name__ == "__main__":
    main()
