"""Recorded sample extractions.

Recordings in test_invoices/recordings/<id>.json are written by tools/record_samples.py from a REAL run of the
local pipeline over the generated sample files. They are never hand-written. Replay inserts the recorded
extraction and the app then evaluates the rules live.
"""
import json
from pathlib import Path
from typing import Dict, Optional

from config import BASE_DIR

SAMPLE_DIR = BASE_DIR / "test_invoices"
RECORDED_LABEL = "Recorded extraction (rules evaluated live)"

# key -> (invoice id in the manifest, button title)
SAMPLES: Dict[str, tuple] = {
    "clean": ("01", "Clean invoice"),
    "duplicate": ("02a", "Duplicate (re-typed)"),
    "math_eu": ("05", "Math error (EU format)"),
    "photo": ("06", "Messy phone photo"),
}


class SampleUnavailable(Exception):
    pass


def sample_buttons() -> list:
    return [{"key": k, "title": t} for k, (_, t) in SAMPLES.items()]


def load(key: str, sample_dir: Optional[Path] = None) -> dict:
    """Returns {"recording": dict, "file_bytes": bytes, "file_name": str}. Raises KeyError for an unknown key and
    SampleUnavailable when the recording or the sample file is missing."""
    inv_id = SAMPLES[key][0]
    base = Path(sample_dir) if sample_dir else SAMPLE_DIR
    rec_path = base / "recordings" / f"{inv_id}.json"
    try:
        rec = json.loads(rec_path.read_text(encoding="utf-8"))
        data = (base / rec["file"]).read_bytes()
    except (OSError, ValueError, KeyError) as exc:
        raise SampleUnavailable(f"sample {key} is not available") from exc
    return {"recording": rec, "file_bytes": data, "file_name": rec["file"]}
