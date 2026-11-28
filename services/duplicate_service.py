"""Duplicate detection. Pure functions over a ledger passed in by the caller.

RED needs a confirmed duplicate: same file hash, or same canonical invoice number with an exact vendor match.
Invoice-number similarity alone never flags.
"""
import re
from datetime import datetime
from decimal import Decimal  # noqa: F401  (kept for callers that type against it)
from difflib import SequenceMatcher
from typing import Optional

from services.parsers import parse_normalized

LOOKALIKE = str.maketrans({"o": "0", "i": "1", "l": "1"})
LEGAL = r"\b(ltd|limited|llc|inc|plc|pvt|co|company)\b"


def canon_vendor(s):
    return re.sub(r"[^a-z0-9]", "", re.sub(LEGAL, "", (s or "").lower()))


def canon_tax(t):
    return re.sub(r"[^a-z0-9]", "", (t or "").lower())


def canon_invoice_no(s):  # "INV-884I" -> same as "INV-8841"; "INV-0042" -> same as "INV-42"
    s = re.sub(r"[^a-z0-9]", "", (s or "").lower()).translate(LOOKALIKE)
    return re.sub(r"(?<=\D)0+(?=\d)", "", s)


def vendor_match(a_name, a_tax, b_name, b_tax) -> Optional[str]:  # "exact" | "fuzzy" | None
    if canon_tax(a_tax) and canon_tax(a_tax) == canon_tax(b_tax):
        return "exact"
    ca, cb = canon_vendor(a_name), canon_vendor(b_name)
    if not (ca and cb):
        return None
    if ca == cb:
        return "exact"
    return "fuzzy" if SequenceMatcher(None, ca, cb).ratio() >= 0.9 else None


def visible_ledger(rows, session_id):
    """Per-session isolation: the global SEED rows plus this visitor's own rows, nothing else."""
    return [r for r in rows if r.get("session_id") in ("SEED", session_id)]


def _hydrate_row(row):
    h = dict(row)
    h["total_decimal"] = parse_normalized(str(row.get("total_amount") or ""))
    d = str(row.get("invoice_date") or "")[:10]
    try:
        h["invoice_date_obj"] = datetime.strptime(d, "%Y-%m-%d").date() if d else None
    except ValueError:
        h["invoice_date_obj"] = None
    return h


def find_duplicates(vendor_name, vendor_tax_id, inv_no, total, inv_date, file_hash, ledger, current_id=None):
    live = [_hydrate_row(p) for p in ledger if p.get("status") != "rejected" and p.get("id") != current_id]
    c_inv = canon_invoice_no(inv_no)
    hard, soft, soft_ids = [], [], set()
    for p in live:  # PASS 1
        vm = vendor_match(vendor_name, vendor_tax_id, p.get("vendor_name"), p.get("vendor_tax_id"))
        same_no = bool(c_inv) and c_inv == canon_invoice_no(p.get("invoice_number"))
        if file_hash and p.get("file_hash") == file_hash:
            hard.append(("Same file already uploaded", p))
        elif same_no and vm == "exact":
            hard.append(("Same vendor + canonical invoice number", p))
        elif same_no and vm == "fuzzy":
            soft.append(("Same invoice number, vendor name differs slightly (probable duplicate)", p))
            soft_ids.add(p.get("id"))
    if hard:
        return hard, []
    for p in live:  # PASS 2
        vm = vendor_match(vendor_name, vendor_tax_id, p.get("vendor_name"), p.get("vendor_tax_id"))
        if (vm and p.get("id") not in soft_ids and total is not None and p.get("total_decimal") is not None
                and total == p["total_decimal"] and inv_date and p.get("invoice_date_obj")
                and abs((inv_date - p["invoice_date_obj"]).days) <= 14):
            soft.append(("Same vendor + identical amount within 14 days, different number", p))
    return [], soft
