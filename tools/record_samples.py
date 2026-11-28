"""Record the sample extractions from a REAL run of the local pipeline (gate, prepare, OCR or text layer, parser).

Usage: python tools/record_samples.py [--dir test_invoices]
Writes <dir>/recordings/<id>.json for each sample button. Never hand-edit these files.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import Config  # noqa: E402
from services.document_service import extract_document  # noqa: E402
from services.extractors import get_extractor  # noqa: E402
from services.sample_service import RECORDED_LABEL, SAMPLES  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(Path(__file__).resolve().parent.parent / "test_invoices"))
    a = ap.parse_args()
    base = Path(a.dir)
    manifest = json.loads((base / "manifest.json").read_text(encoding="utf-8"))
    extractor = get_extractor(Config)
    (base / "recordings").mkdir(exist_ok=True)
    by_id = {e["id"]: e for e in manifest["invoices"]}
    for key, (inv_id, _title) in SAMPLES.items():
        entry = by_id[inv_id]
        raw = (base / entry["file"]).read_bytes()
        out = extract_document(raw, Config, extractor)
        if out.fallback:
            raise SystemExit(f"{inv_id}: extraction fell back ({out.fallback_reason}); not recording")
        rec = {"recorded_label": RECORDED_LABEL, "engine_id": out.result.engine_id,
               "generated_on": manifest["generated_on"], "file": entry["file"], "file_hash": out.file_hash,
               "source_kind": out.source_kind, "page_count": out.doc.page_count, "doc_text": out.doc_text,
               "raw_ai_json": out.result.to_raw_json()}
        path = base / "recordings" / f"{inv_id}.json"
        path.write_text(json.dumps(rec, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"recorded {key} -> {path.name} ({out.source_kind}, engine {out.result.engine_id})")


if __name__ == "__main__":
    main()
