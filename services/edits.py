"""Clerk edits applied to the working values (final_values_json). Pure; the route layer persists the result.

Rules (design 15, review findings 3 and 5 of grounding):
- An edit whose value equals the current value is ignored: the field keeps its raw_text, readability and quote.
- Line items are compared row by row at the same index. Only changed or new rows become `clear`; untouched
  rows keep their stored readability, so fixing one row never hides another row's flag.
- A genuinely changed field is marked in values["_edited"][key] = True.
"""
import copy
import re
from datetime import datetime
from typing import Dict, Tuple

from services.parsers import NUM_RE

TEXT_FIELDS = ("vendor_name", "vendor_tax_id", "invoice_number", "po_number")
DATE_FIELDS = ("invoice_date", "due_date")
MONEY_FIELDS = ("subtotal", "tax_amount", "discount_amount", "total_amount")
CATEGORIES = ("invoice", "credit_note", "statement_or_other")
_ROW_KEYS = ("description", "quantity", "unit_price", "line_total_normalized")


def _clean(v):
    return v if v not in ("", None) else None


def apply_edits(values: dict, edits: dict) -> Tuple[dict, Dict[str, str]]:
    """Return (new_values, errors). If errors is non-empty nothing should be persisted."""
    new = copy.deepcopy(values)
    new.setdefault("_edited", {})
    errors: Dict[str, str] = {}
    for key, e in (edits or {}).items():
        try:
            if key in TEXT_FIELDS:
                _text(new, key, e, errors)
            elif key in DATE_FIELDS:
                _date(new, key, e, errors)
            elif key in MONEY_FIELDS:
                _money(new, key, e, errors)
            elif key == "currency":
                v = _clean(e if isinstance(e, str) else None)
                if v is not None and not re.fullmatch(r"[A-Z]{3}", v):
                    errors[key] = "Currency must be a 3-letter code such as GBP."
                elif v != new.get("currency"):
                    new["currency"] = v
                    new["_edited"][key] = True
            elif key == "line_items":
                _lines(new, e, errors)
            elif key == "has_handwritten_notes":
                if not isinstance(e, bool):
                    errors[key] = "Must be true or false."
                elif e != new.get(key):
                    new[key] = e
                    new["_edited"][key] = True
            elif key == "document_category":
                if e not in CATEGORIES:
                    errors[key] = "Unknown category."
                elif e != new.get(key):
                    new[key] = e
                    new["_edited"][key] = True
        except (TypeError, AttributeError, KeyError):
            errors[key] = "Malformed value."
    return new, errors


def _text(new, key, e, errors):
    v = e.get("value") if isinstance(e, dict) else None
    if not isinstance(v, str):
        errors[key] = "Expected a text value."
        return
    v = v.strip()
    if len(v) > 200:
        errors[key] = "At most 200 characters."
        return
    cur = new[key]
    if v == (cur.get("value") or ""):
        return
    if not v:
        new[key] = {"value": None, "raw_text": None, "readability": "missing", "source_quote": None}
    else:
        new[key] = {"value": v, "raw_text": v, "readability": "clear", "source_quote": None}
    new["_edited"][key] = True


def _date(new, key, e, errors):
    v = e.get("value") if isinstance(e, dict) else None
    if not isinstance(v, str):
        errors[key] = "Expected a date."
        return
    v = v.strip()
    if v:
        try:
            datetime.strptime(v, "%Y-%m-%d")
        except ValueError:
            errors[key] = "Use the format YYYY-MM-DD."
            return
    if v == (new[key].get("value") or ""):
        return
    new[key] = ({"value": v, "raw_text": v, "readability": "clear", "source_quote": None} if v else
                {"value": None, "raw_text": None, "readability": "missing", "source_quote": None})
    new["_edited"][key] = True


def _money(new, key, e, errors):
    v = e.get("normalized") if isinstance(e, dict) else None
    if not isinstance(v, str):
        errors[key] = "Expected an amount."
        return
    v = v.strip()
    if v and not NUM_RE.match(v):
        errors[key] = "Use digits with a dot decimal, for example 1140.00 (at most 14 digits)."
        return
    if v == (new[key].get("normalized") or ""):
        # The clerk can confirm the total as read (typically after TOTAL_COMPETING): same number, flagged as
        # clerk-checked. raw_text and the quote stay, so grounding keeps checking what the page prints.
        if key == "total_amount" and v and e.get("confirmed") is True:
            new[key]["readability"] = "clear"
            new["_edited"][key] = True
        return
    new[key] = ({"normalized": v, "raw_text": v, "readability": "clear", "source_quote": None} if v else
                {"normalized": None, "raw_text": None, "readability": "missing", "source_quote": None})
    new["_edited"][key] = True


def _lines(new, rows, errors):
    if not isinstance(rows, list) or len(rows) > 100:
        errors["line_items"] = "At most 100 line items."
        return
    stored = new.get("line_items") or []
    out = []
    for i, r in enumerate(rows):
        if not isinstance(r, dict):
            errors["line_items"] = "Malformed line item."
            return
        desc = (r.get("description") or "").strip() if isinstance(r.get("description"), str) else ""
        if not 1 <= len(desc) <= 200:
            errors[f"line_items.{i}"] = "Description must be 1 to 200 characters."
            return
        clean = {"description": desc}
        for k in _ROW_KEYS[1:]:
            v = _clean(r.get(k))
            if v is not None and not (isinstance(v, str) and NUM_RE.match(v.strip())):
                errors[f"line_items.{i}"] = f"{k} must be a number such as 12.50."
                return
            clean[k] = v.strip() if v is not None else None
        old = stored[i] if i < len(stored) else None
        if old is not None and all(_clean(old.get(k)) == clean[k] for k in _ROW_KEYS):
            out.append(old)  # unchanged row keeps readability, raw total and everything else
        else:
            out.append({**clean, "line_total_raw": clean["line_total_normalized"], "readability": "clear"})
    if out != stored:
        new["line_items"] = out
        new["_edited"]["line_items"] = True
