"""Rules engine. Pure Python: no DB, no clock (today is injected), no extractor verdicts.

RED = confirmed duplicate or not an invoice. AMBER = needs a human look. GREEN = safe to approve (rare by design).
"""
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Literal, Optional, Set

from services.duplicate_service import find_duplicates
from services.parsers import parse_and_check_date, parse_normalized, parse_printed, read_money, round_money

TOLERANCE = Decimal("0.02")
REQUIRED_TEXT = ("vendor_name", "invoice_number")
GROUND_KEYS = ("vendor_name", "invoice_number", "invoice_date", "total_amount")
STATUS_LABEL = {"RED": "CRITICAL_HOLD", "AMBER": "NEEDS_REVIEW", "GREEN": "SAFE_TO_APPROVE"}
FALLBACK_TEXT = {
    "CORRUPT_FILE": "the file could not be opened", "ENCRYPTED_PDF": "the PDF is password-protected",
    "OCR_UNAVAILABLE": "text recognition is not available", "OCR_FAILED": "text recognition failed",
    "OCR_TIMEOUT": "reading took too long", "OCR_BUSY": "the reader was busy",
    "NOTHING_FOUND": "no invoice fields were recognised", "ENGINE_CAP": "the AI reader's usage limit was reached",
    "ENGINE_ERROR": "the reader failed",
}


@dataclass(frozen=True)
class Issue:
    code: str
    field: str
    severity: Literal["red", "amber"]
    message: str
    detail: Optional[dict] = None

    @property
    def id(self) -> str:
        return f"{self.code}:{self.field}"

    def to_dict(self) -> dict:
        return {"id": self.id, "code": self.code, "field": self.field, "severity": self.severity,
                "message": self.message, "detail": self.detail}


@dataclass
class ValidationContext:
    source_kind: str  # digital_pdf | scanned_pdf | image | fallback
    fallback: bool = False
    fallback_reason: Optional[str] = None
    file_hash: Optional[str] = None
    grounding: Dict[str, str] = field(default_factory=dict)
    candidates: Dict[str, List[dict]] = field(default_factory=dict)
    pages_read: int = 1
    pages_total: int = 1
    ocr_conf: Optional[float] = None
    partial_text_layer: bool = False
    initial_verdict: Optional[str] = None


@dataclass
class ValidationResult:
    verdict: str
    status_label: str
    issues: List[Issue]
    duplicates: Dict[str, List[dict]]
    computed: Dict[str, Optional[str]]


@dataclass
class ApproveDecision:
    allowed: bool
    unacked: List[str]
    needs_override_note: bool
    reason: Optional[str]
    edited_after_red: bool


def _f(values: dict, key: str) -> dict:
    v = values.get(key)
    return v if isinstance(v, dict) else {}


def _dup_row(reason: str, p: dict) -> dict:
    return {"reason": reason, "id": p.get("id"), "vendor_name": p.get("vendor_name"),
            "invoice_number": p.get("invoice_number"), "invoice_date": p.get("invoice_date"),
            "total_amount": p.get("total_amount"), "status": p.get("status")}


def evaluate(values: dict, ctx: ValidationContext, ledger: List[dict], *, current_id: Optional[str], today: date,
             po_threshold: Decimal, stale_days: int) -> ValidationResult:
    issues: List[Issue] = []
    seen: Set[str] = set()

    def add(code: str, fld: str, sev: str, msg: str, detail: Optional[dict] = None) -> None:
        i = Issue(code, fld, sev, msg, detail)
        if i.id not in seen:  # never two issues for the same code and field
            seen.add(i.id)
            issues.append(i)

    edited = values.get("_edited") or {}
    competing = False

    # --- category
    cat = values.get("document_category")
    if cat == "statement_or_other":
        add("NOT_AN_INVOICE", "document", "red",
            f"This is not an invoice ({values.get('document_type_label') or 'other document'}). Do not pay from it.")
    elif cat == "credit_note":
        add("CREDIT_NOTE", "document", "amber", "Credit note: not for standard payment.")

    # --- TOTAL_COMPETING (cleared once the clerk edits the total)
    cands = ctx.candidates.get("total_amount") or []
    distinct = {c.get("normalized") or c.get("raw_text") for c in cands}
    if len(distinct) >= 2 and not edited.get("total_amount"):
        competing = True
        add("TOTAL_COMPETING", "total_amount", "amber",
            "Two or more different totals were found on the document. Check which one is the amount to pay.",
            {"candidates": cands})

    # --- money helper
    def money(name: str, kind: str) -> Optional[Decimal]:
        f = _f(values, name)
        norm, raw, read = f.get("normalized"), f.get("raw_text"), f.get("readability")
        if not (norm or raw):
            if kind == "required":
                add("REQUIRED_MISSING", name, "amber", f"{name.replace('_', ' ').capitalize()} is missing.")
                return None
            return Decimal("0.00") if kind == "optional" else None
        v, probs = read_money(f)
        coded = False
        for p in probs:
            if p.startswith("unreadable"):
                add("MONEY_UNREADABLE", name, "amber", f"The amount in {name.replace('_', ' ')} cannot be read.")
            elif p.startswith("extracted number"):
                add("MONEY_PRINTED_MISMATCH", name, "amber", p[0].upper() + p[1:] + ".")
            elif p.startswith("ambiguous"):
                add("MONEY_AMBIGUOUS_SEPARATOR", name, "amber", p[0].upper() + p[1:] + ".")
                v = None  # never use a guessed locale reading in arithmetic
            coded = True
        if not coded and read == "uncertain":
            if kind == "required":
                if not (name == "total_amount" and competing):
                    add("REQUIRED_UNCERTAIN", name, "amber",
                        f"{name.replace('_', ' ').capitalize()} was read with low certainty. Check the original.")
            else:
                add("FIELD_UNCERTAIN", name, "amber",
                    f"{name.replace('_', ' ').capitalize()} was read with low certainty. Check the original.")
        if v is not None and not _num_ok(v):
            add("MONEY_UNREADABLE", name, "amber", f"The amount in {name.replace('_', ' ')} is out of range.")
            return None
        return v

    def _num_ok(v: Decimal) -> bool:
        return abs(v) < Decimal("1e15")

    # --- required text fields
    for name in REQUIRED_TEXT:
        f = _f(values, name)
        if not (f.get("value") or "").strip() or f.get("readability") == "missing":
            add("REQUIRED_MISSING", name, "amber", f"{name.replace('_', ' ').capitalize()} is missing.")
        elif f.get("readability") == "uncertain":
            add("REQUIRED_UNCERTAIN", name, "amber",
                f"{name.replace('_', ' ').capitalize()} was read with low certainty. Check the original.")
    for name in ("vendor_tax_id", "po_number"):
        f = _f(values, name)
        if f.get("readability") == "uncertain":
            add("FIELD_UNCERTAIN", name, "amber",
                f"{name.replace('_', ' ').capitalize()} was read with low certainty. Check the original.")

    # --- dates
    def date_field(name: str, required: bool) -> Optional[date]:
        f = _f(values, name)
        iso, raw = f.get("value"), f.get("raw_text")
        d, amb, err = parse_and_check_date(iso, raw)
        if amb:
            add("DATE_AMBIGUOUS", name, "amber",
                f"The date '{raw}' could be day/month or month/day. Check the original.")
            return None
        if err or (d is None and raw):
            add("DATE_UNPARSEABLE", name, "amber", f"The date '{raw or iso}' cannot be read as a valid date.")
            return None
        if d is None:
            if required:
                add("REQUIRED_MISSING", name, "amber", f"{name.replace('_', ' ').capitalize()} is missing.")
            return None
        if f.get("readability") == "uncertain":
            add("REQUIRED_UNCERTAIN" if required else "FIELD_UNCERTAIN", name, "amber",
                f"{name.replace('_', ' ').capitalize()} was read with low certainty. Check the original.")
        return d

    inv_date = date_field("invoice_date", True)
    due_date = date_field("due_date", False)
    if inv_date and due_date and due_date < inv_date:
        add("DUE_BEFORE_INVOICE", "due_date", "amber", "The due date is before the invoice date.")
    if inv_date and inv_date > today + timedelta(days=2):
        add("DATE_FUTURE", "invoice_date", "amber", "The invoice date is in the future.")
    if inv_date and (today - inv_date).days > stale_days:
        add("DATE_STALE", "invoice_date", "amber", f"The invoice is older than {stale_days} days.")

    # --- money
    total = money("total_amount", "required")
    printed_sub = money("subtotal", "subtotal")
    tax = money("tax_amount", "optional")
    discount = money("discount_amount", "optional")

    # --- line items
    lines_sum: Optional[Decimal] = None
    all_have_total = bool(values.get("line_items"))
    running = Decimal("0")
    for i, li in enumerate(values.get("line_items") or []):
        key = f"line_items.{i}"
        if li.get("readability") == "uncertain":
            add("LINE_UNCERTAIN", key, "amber", f"Line {i + 1} was read with low certainty. Check the original.")
        q, p = parse_normalized(li.get("quantity")), parse_normalized(li.get("unit_price"))
        t = parse_normalized(li.get("line_total_normalized"))
        if t is None:
            pv, pamb = parse_printed(li.get("line_total_raw"))
            t = None if pamb else pv
        if t is None or not _num_ok(t):
            all_have_total = False
            continue
        running += t
        if q is not None and p is not None:
            try:
                if abs(round_money(q * p) - round_money(t)) > TOLERANCE:
                    add("LINE_MATH", key, "amber",
                        f"Line {i + 1}: quantity x unit price = {round_money(q * p)}, but the line total is {t}.")
            except (InvalidOperation, ArithmeticError):
                add("MONEY_UNREADABLE", key, "amber", f"Line {i + 1} has numbers that are out of range.")
    if all_have_total:
        lines_sum = running

    sub_used: Optional[Decimal] = None
    expected: Optional[Decimal] = None
    try:
        if printed_sub is not None and lines_sum is not None and abs(round_money(lines_sum) - round_money(printed_sub)) > TOLERANCE:
            add("LINE_SUM_VS_SUBTOTAL", "subtotal", "amber",
                f"The lines add up to {round_money(lines_sum)}, but the subtotal says {round_money(printed_sub)}.")
        sub_used = printed_sub if printed_sub is not None else lines_sum
        soft_tax_fields = {"subtotal", "tax_amount", "discount_amount"}
        uncertain_parts = any(_f(values, n).get("readability") == "uncertain" for n in soft_tax_fields)
        if sub_used is not None and total is not None and not uncertain_parts:
            expected = sub_used + (tax or Decimal("0")) - abs(discount or Decimal("0"))
            if abs(round_money(expected) - round_money(total)) > TOLERANCE:
                add("TOTAL_MISMATCH", "total_amount", "amber",
                    f"Subtotal + tax - discount = {round_money(expected)}, but the total says {round_money(total)}.")
    except (InvalidOperation, ArithmeticError):
        add("MONEY_UNREADABLE", "total_amount", "amber", "The amounts are out of range and cannot be checked.")

    # --- policy
    po = (_f(values, "po_number").get("value") or "").strip()
    if not po and total is not None and total > po_threshold:
        add("PO_MISSING", "po_number", "amber",
            f"No purchase order number, and the total is above {po_threshold} (invoice currency).")
    if values.get("has_handwritten_notes"):
        add("HANDWRITTEN", "document", "amber", "Handwritten notes are marked on this document.")
    if values.get("document_quality") == "poor" and not ctx.fallback:
        add("POOR_QUALITY", "document", "amber", "The document quality is poor. Check every field against the original.")
    if ctx.source_kind in ("scanned_pdf", "image"):
        add("NOT_TEXT_VERIFIABLE", "document", "amber",
            "Scan or photo: the values cannot be checked against a PDF text layer. A human must check them.")
    if ctx.source_kind == "digital_pdf":
        for k in GROUND_KEYS:
            if ctx.grounding.get(k) == "not_found":
                add("NOT_IN_TEXT_LAYER", k, "amber", f"The printed {k.replace('_', ' ')} was not found in the PDF text.")
    if ctx.fallback:
        add("EXTRACTION_FALLBACK", "document", "amber",
            f"Automatic reading failed ({FALLBACK_TEXT.get(ctx.fallback_reason or '', 'unknown reason')}). "
            "Enter the values by hand.")
    if ctx.pages_read < ctx.pages_total:
        add("PAGES_NOT_READ", "document", "amber",
            f"Only {ctx.pages_read} of {ctx.pages_total} pages were read. Check the rest by hand.")
    if ctx.partial_text_layer:
        add("PARTIAL_TEXT_LAYER", "document", "amber",
            "A page of this PDF is an image without text. That page was not read.")

    # --- duplicates
    vend, inv_no = _f(values, "vendor_name"), _f(values, "invoice_number")
    taxf = _f(values, "vendor_tax_id")
    tax_for_dup = None if taxf.get("readability") == "uncertain" else taxf.get("value")
    dup_total = parse_normalized(_f(values, "total_amount").get("normalized")) or total
    hard, soft = find_duplicates(vend.get("value"), tax_for_dup, inv_no.get("value"), dup_total, inv_date,
                                 ctx.file_hash, ledger, current_id)
    hard_d = [_dup_row(r, p) for r, p in hard]
    soft_d = [_dup_row(r, p) for r, p in soft]
    if hard_d:
        add("DUPLICATE_CONFIRMED", "invoice_number", "red",
            "This invoice has already been entered: " + hard_d[0]["reason"].lower() + ".", {"matches": hard_d})
    if soft_d:
        add("DUPLICATE_PROBABLE", "invoice_number", "amber",
            "This invoice may be a duplicate of an earlier one. Check before paying.", {"matches": soft_d})

    verdict = "RED" if any(i.severity == "red" for i in issues) else ("AMBER" if issues else "GREEN")
    if verdict == "GREEN" and (ctx.fallback or ctx.source_kind != "digital_pdf"
                               or any(ctx.grounding.get(k) != "verified" for k in GROUND_KEYS)):
        add("INTERNAL_GUARD", "document", "amber", "Internal check: this document cannot be GREEN. Review it.")
        verdict = "AMBER"

    def s(v: Optional[Decimal]) -> Optional[str]:
        try:
            return None if v is None else str(round_money(v))
        except (InvalidOperation, ArithmeticError):
            return None

    return ValidationResult(verdict, STATUS_LABEL[verdict], issues, {"hard": hard_d, "soft": soft_d},
                            {"lines_sum": s(lines_sum), "subtotal_used": s(sub_used), "expected_total": s(expected)})


def approve_gate(result: ValidationResult, acknowledged: Set[str], override_note: Optional[str], *,
                 initial_verdict: Optional[str]) -> ApproveDecision:
    """Approve needs every current issue acknowledged. RED, or edited-after-RED, also needs a 10..500 char note."""
    ids = [i.id for i in result.issues]
    unacked = [i for i in ids if i not in acknowledged]
    edited_after_red = initial_verdict == "RED" and result.verdict != "RED"
    needs_note = result.verdict == "RED" or edited_after_red
    note = (override_note or "").strip()
    if unacked:
        return ApproveDecision(False, unacked, needs_note, "Acknowledge every flagged issue first.", edited_after_red)
    if needs_note and not (10 <= len(note) <= 500):
        return ApproveDecision(False, [], True, "A supervisor override note of 10 to 500 characters is required.",
                               edited_after_red)
    return ApproveDecision(True, [], needs_note, None, edited_after_red)
