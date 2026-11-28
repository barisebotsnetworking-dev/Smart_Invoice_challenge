"""Deterministic, label-driven invoice parser. Pure: takes Line objects, returns the extraction schema.

Never guesses: a field with no labelled hit is `missing`. Conflicting or ambiguous reads are `uncertain`
and the alternatives are kept in `candidates` so the rules engine can flag them.
Bump PARSER_VERSION on any change to this file, layout.py or ocr.py (it is part of the cache key).
"""
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Dict, List, Optional, Tuple

from services.duplicate_service import canon_invoice_no, canon_tax
from services.layout import Cell, Line
from services.parsers import normalize_money, normalize_quantity
from services.schemas import (ExtractedMoneyField, ExtractedTextField, InvoiceExtractionSchema,
                              LineItemExtraction)

PARSER_VERSION = "1"

SEP_CHARS = " \t:#.-\u2013="
CURRENCY_CODES = ("GBP", "USD", "EUR", "INR", "AUD", "CAD", "CHF", "SEK", "NOK", "DKK", "JPY", "CNY", "NZD",
                  "ZAR", "AED", "SGD")
SYMBOL_CODE = {"£": "GBP", "€": "EUR", "₹": "INR"}
# Words OCR may glue to a number ("TotalDue1,368.00"). Kept narrow so "INV8841" is never a money token.
_GLUED_LABELS = ("due", "total", "payable", "balance", "amount", "vat", "tax", "gst", "subtotal", "discount")

MONTHS = "jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec"
MONTH_NUM = {m: i + 1 for i, m in enumerate(MONTHS.split("|"))}

# ---------------------------------------------------------------- money tokens


@dataclass
class MoneyTok:
    raw: str
    start: int
    end: int
    code: Optional[str] = None  # currency code glued in front, e.g. GBP


_RUN = re.compile(r"\d[\d.,'\u2009]*")
_SYMBOL = re.compile(r"(?:£|€|₹|\$|(?<![A-Za-z])Rs\.?)\s?$")


def find_money_tokens(text: str) -> List[MoneyTok]:
    """Money-looking tokens: digits plus . , ' thin-space, optional symbol, (brackets) or sign.

    Rejects tokens glued to ordinary letters (INV8841, ABC1234.50), followed by % (rates), or longer than 16 digits.
    """
    out: List[MoneyTok] = []
    for m in _RUN.finditer(text):
        s, e = m.start(), m.end()
        run = m.group()
        while run and run[-1] in ".,'\u2009":
            run = run[:-1]
            e -= 1
        if not run or sum(ch.isdigit() for ch in run) > 16:
            continue
        if e < len(text) and text[e] == "%":
            continue
        if s > 0 and (text[s - 1] in ".," or text[s - 1].isdigit()):
            continue
        c, neg_prefix, code = s, False, None
        if c > 0 and text[c - 1] == "-":
            if c > 1 and text[c - 2].isalnum():
                continue  # identifier such as INV-5001
            neg_prefix, c = True, c - 1
        sym = _SYMBOL.search(text[:c])
        if sym:
            c = sym.start()
            if not neg_prefix and c > 0 and text[c - 1] == "-" and not (c > 1 and text[c - 2].isalnum()):
                neg_prefix, c = True, c - 1
        if c > 0 and text[c - 1].isalpha():
            pre = re.search(r"[A-Za-z]+$", text[:c]).group()
            up = pre.upper()
            hit = next((k for k in CURRENCY_CODES if up.endswith(k)), None)
            if hit:
                code = hit
            elif not pre.lower().endswith(_GLUED_LABELS):
                continue
        start, end = c, e
        if start > 0 and text[start - 1] == "(" or (start > 1 and text[start - 1] == " " and text[start - 2] == "("):
            k = text.find(")", end)
            if k != -1 and not text[end:k].strip():
                start = text.rfind("(", 0, start + 1)
                end = k + 1
        elif end < len(text) and text[end] == "-" and (end + 1 == len(text) or not text[end + 1].isalnum()):
            end += 1
        out.append(MoneyTok(text[start:end], start, end, code))
    return out


# ---------------------------------------------------------------- generic hits


@dataclass
class Hit:
    raw: str
    line: Line
    conf: float
    label: str
    cell: Optional[Cell] = None
    li: int = 0


TokenFn = Callable[[str], Optional[Tuple[str, int, int]]]


def _overlap(a: Cell, b: Cell) -> float:
    ov = min(a.x1, b.x1) - max(a.x0, b.x0)
    return ov / max(min(a.x1 - a.x0, b.x1 - b.x0), 1e-6)


def find_hits(lines: List[Line], label_re: "re.Pattern", token_fn: TokenFn, *, allow_below: bool = True,
              prefix_ok: Optional[Callable[[str], bool]] = None) -> List[Hit]:
    """All label hits in document order: value on the same line, or in the cell below a header cell."""
    hits: List[Hit] = []
    for li, line in enumerate(lines):
        skip_to = 0  # a label inside an already-read value (PO-4471 after "PO Number") is not a new label
        for m in label_re.finditer(line.text):
            if m.start() < skip_to:
                continue
            if prefix_ok and not prefix_ok(line.text[:m.start()]):
                continue
            rest = line.text[m.end():]
            stripped = rest.lstrip(SEP_CHARS)
            off = m.end() + len(rest) - len(stripped)
            t = token_fn(stripped)
            label = line.text[m.start():m.end()]
            spans = line.cell_spans()
            owner = next((sp for sp in spans if sp[0] <= m.start() < sp[1] + 1), None)
            if t:
                raw, a, b = t
                cell = next((c for s, e, c in spans if s <= off + a < e + 1), None)
                hits.append(Hit(raw, line, line.conf_in_span(m.start(), off + b), label, cell, li))
                skip_to = off + b
                continue
            if not allow_below or owner is None:
                continue
            s, e, cell = owner
            if line.text[s:m.start()].strip() or line.text[m.end():e].strip(SEP_CHARS + " "):
                continue  # label is not alone in its cell: not a header cell
            h = line.height
            for nl in lines[li + 1:]:
                if nl.page != line.page:
                    break
                gap = nl.y0 - line.y1
                if gap > 2.0 * h:
                    break
                if gap < -0.3 * h or nl is line:
                    continue
                found = None
                for c2 in nl.cells:
                    if _overlap(cell, c2) >= 0.3:
                        t2 = token_fn(c2.text.lstrip(SEP_CHARS))
                        if t2:
                            found = (t2[0], c2)
                            break
                if found:
                    hits.append(Hit(found[0], nl, min(found[1].conf, cell.conf), label, found[1], li))
                break
    return hits


# ---------------------------------------------------------------- field builders


def _tf(raw: Optional[str], value: Optional[str], conf: float, thr: float, quote: Optional[str],
        unc: bool = False) -> ExtractedTextField:
    if not raw and not value:
        return ExtractedTextField(value=None, raw_text=None, readability="missing", source_quote=None)
    r = "uncertain" if unc or conf < thr else "clear"
    return ExtractedTextField(value=value, raw_text=raw, readability=r, source_quote=quote)


def _missing_text() -> ExtractedTextField:
    return ExtractedTextField(value=None, raw_text=None, readability="missing", source_quote=None)


def _missing_money() -> ExtractedMoneyField:
    return ExtractedMoneyField(normalized=None, raw_text=None, readability="missing", source_quote=None)


def _mf(raw: Optional[str], conf: float, thr: float, quote: Optional[str], unc: bool = False) -> ExtractedMoneyField:
    if not raw:
        return _missing_money()
    norm, amb = normalize_money(raw)
    r = "uncertain" if (unc or amb or norm is None or conf < thr) else "clear"
    return ExtractedMoneyField(normalized=norm, raw_text=raw, readability=r, source_quote=quote)


# ---------------------------------------------------------------- title / category

_TITLE_RE = re.compile(
    r"(?:(?P<pre>tax|vat|sales|commercial|final|proforma|pro forma)\s+)?"
    r"(?P<kw>invoice|credit note|credit memo|statement of account|account statement|customer statement|statement|"
    r"delivery note|dispatch note|packing slip|quotation|quote|estimate|purchase order|remittance advice|receipt)"
    r"(?:\s+(?:copy|original|duplicate))?")
_OTHER_KW = {"statement of account", "account statement", "customer statement", "statement", "delivery note",
             "dispatch note", "packing slip", "quotation", "quote", "estimate", "purchase order",
             "remittance advice", "receipt"}
TITLE_WINDOW = 15


def _norm_title(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", unicodedata.normalize("NFKC", s).lower())).strip()


def detect_title(lines: List[Line]):
    """Topmost full-line title in the first 15 lines of page 1 decides. Returns (category, label, warnings)."""
    found = []
    page1 = [l for l in lines if l.page == lines[0].page][:TITLE_WINDOW] if lines else []
    for l in page1:
        for cand in [l.text] + [c.text for c in l.cells]:
            m = _TITLE_RE.fullmatch(_norm_title(cand))
            if m:
                kw, pre = m.group("kw"), m.group("pre")
                if pre in ("proforma", "pro forma") or kw in _OTHER_KW:
                    cat = "statement_or_other"
                elif kw in ("credit note", "credit memo"):
                    cat = "credit_note"
                else:
                    cat = "invoice"
                found.append((cat, cand.strip()))
                break
    if not found:
        return "invoice", "Unlabelled document", False, []
    warnings = [f"SECOND_TITLE:{lab}" for cat, lab in found[1:] if cat != found[0][0]]
    return found[0][0], found[0][1], True, warnings


# ---------------------------------------------------------------- vendor

# A suffix may be glued to the name by OCR ("SuppliesLtd"); only the capitalised long forms are accepted glued.
_LEGAL_END = re.compile(
    r"(?<![a-z])(?:ltd|limited|llc|llp|inc|plc|pvt|gmbh|ag|sarl|co|corp|company|s\.?a\.?)\.?$"
    r"|(?<=[a-z])(?-i:Ltd|Limited|GmbH|PLC|Plc|LLC|LLP)\.?$", re.I)


def _unglue(t: str) -> str:
    """OCR drops spaces ('HarlowPlumbingSuppliesLtd'). Split at lower-to-upper boundaries; raw_text stays exact."""
    return " ".join(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", w) if len(w) > 10 else w for w in t.split())
_BILL_TO = re.compile(r"(?<![a-z])(?:bill|invoice|sold|ship|deliver)\s*to(?![a-z])|(?<![a-z])(?:customer|attention)(?![a-z])", re.I)
_LABEL_WORDS = re.compile(r"(?<![a-z])(?:invoice|date|no|number|tax|vat|gst|tel|phone|fax|email|www|http)(?![a-z])|@", re.I)
_VENDOR_LABEL = re.compile(r"(?<![a-z])(?:supplier|vendor|from|seller|remit\s*to|issued\s*by)\s*[:\-]", re.I)


def _is_title_text(s: str) -> bool:
    return bool(_TITLE_RE.fullmatch(_norm_title(s)))


def parse_vendor(lines: List[Line], thr: float, ocr: bool = False):
    page1 = [l for l in lines if l.page == lines[0].page] if lines else []
    for l in page1:
        m = _VENDOR_LABEL.search(l.text)
        if m:
            rest = l.text[m.end():].strip()
            if rest:
                return _tf(rest, " ".join(rest.split()), l.conf_in_span(m.start(), len(l.text)), thr, l.text), {}
    cands: List[Tuple[Cell, Line]] = []
    for i, l in enumerate(page1[:12]):
        if l.page_h and l.y1 >= 0.30 * l.page_h:
            break
        if _BILL_TO.search(l.text):
            break
        for c in l.cells:
            t = " ".join(c.text.split())
            letters = sum(ch.isalpha() for ch in t)
            digits = sum(ch.isdigit() for ch in t)
            if letters < 2 or digits > 0.5 * max(len(t), 1) or _is_title_text(t) or _LABEL_WORDS.search(t):
                continue
            cands.append((c, l))
    for c, l in cands:
        t = " ".join(c.text.split())
        if _LEGAL_END.search(t):
            return _tf(t, _unglue(t) if ocr else t, c.conf, thr, l.text), {}
    if cands:
        c, l = cands[0]
        t = " ".join(c.text.split())
        extra = [{"raw_text": " ".join(x.text.split()), "role": "letterhead_alternative"} for x, _ in cands[1:3]]
        return _tf(t, _unglue(t) if ocr else t, c.conf, thr, l.text, unc=True), {"vendor_name": extra}
    return _missing_text(), {}


# ---------------------------------------------------------------- tax id

_TAX_LABEL = re.compile(
    r"(?<![a-z])(?:vat|gst|gstin|tin|tax|ein|pan|abn)(?![a-z])\s*(?:id|no|number|reg(?:istration)?\s*(?:no|number)?|#)?(?![a-z])"
    r"|(?<![a-z])company\s*(?:no|number|reg(?:istration)?)(?![a-z])", re.I)
_TAX_TOKEN = re.compile(r"(?:[A-Z]{2}[ \-]?)?\d[\dA-Z \-]{5,20}")
_TAX_STOP = re.compile(r"^(?:invoice|inv|tax|no|number|date|vat|gst|total|due|po|ref)$", re.I)
_CUSTOMER_LABEL = re.compile(r"(?<![a-z])(?:customer|client|buyer|your)(?![a-z])", re.I)
_SUPPLIER_LABEL = re.compile(r"(?<![a-z])(?:supplier|vendor|seller|our)(?![a-z])", re.I)
_BLOCK_ANCHOR = re.compile(r"(?<![a-z])(?:bill|invoice|sold|ship|deliver)\s*to(?![a-z])|(?<![a-z])(?:customer|client|buyer)(?![a-z])", re.I)


def _trim_tax_token(tok: str) -> Optional[str]:
    tok = tok.split("  ")[0]
    words = tok.split(" ")
    kept, seen_digit = [], False
    for w in words:
        wc = w.strip(":.#")
        if kept and (_TAX_STOP.match(wc) or (wc.isalpha() and seen_digit)):
            break
        kept.append(w)
        if any(ch.isdigit() for ch in w):
            seen_digit = True
    t = " ".join(kept).strip(" -.,;:")
    if len(t) < 6 or t.endswith("%"):
        return None
    last = t.split(" ")[-1]
    if re.search(r"[.,]\d{2}$", last) and find_money_tokens(last):
        return None
    return t


def _tax_token(rest: str):
    m = _TAX_TOKEN.match(rest)
    if not m:
        return None
    t = _trim_tax_token(m.group())
    return (t, 0, len(t)) if t else None


def parse_tax_id(lines: List[Line], thr: float):
    anchors = [(l, c) for l in lines for c in l.cells if _BLOCK_ANCHOR.search(c.text)]

    def in_customer_block(h: Hit) -> bool:
        if _CUSTOMER_LABEL.search(h.label) or _CUSTOMER_LABEL.search(h.line.text[:max(h.line.text.find(h.label), 0) + len(h.label)]):
            return True
        if _SUPPLIER_LABEL.search(h.line.text[:h.line.text.find(h.label) + len(h.label)]):
            return False
        for al, ac in anchors:
            same_or_below = (h.line.page > al.page) or (h.line.page == al.page and h.line.y0 >= al.y0 - 1)
            if same_or_below and h.cell is not None and abs(h.cell.x0 - ac.x0) <= 60 and h.line is not al:
                return True
        return False

    hits = [h for h in find_hits(lines, _TAX_LABEL, _tax_token, allow_below=False) if not in_customer_block(h)]
    if not hits:
        return _missing_text(), {}
    distinct = {canon_tax(h.raw) for h in hits}
    first = hits[0]
    value = " ".join(first.raw.split()).upper()
    cands = {}
    if len(distinct) > 1:
        cands["vendor_tax_id"] = [{"raw_text": h.raw, "source_quote": h.line.text} for h in hits]
    return _tf(first.raw, value, first.conf, thr, first.line.text, unc=len(distinct) > 1), cands


# ---------------------------------------------------------------- invoice number / PO

_INV_LABEL = re.compile(
    r"(?<![a-z])(?:tax\s*)?(?:invoice|inv|bill|document|doc|credit\s*note|cn)\s*(?:number|num|no|nr|#)\.?", re.I)
_INV_TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-/_.]{1,24}")
_DATE_RES = [
    re.compile(r"\d{4}-\d{2}-\d{2}"),
    re.compile(r"\d{1,2}[/\-.]\d{1,2}[/\-.]\d{2,4}"),
    re.compile(rf"\d{{1,2}}(?:st|nd|rd|th)?\s*(?:{MONTHS})[a-z]*\.?,?\s*\d{{4}}", re.I),
    re.compile(rf"(?:{MONTHS})[a-z]*\.?\s*\d{{1,2}}(?:st|nd|rd|th)?,?\s*\d{{4}}", re.I),
]
_PO_LABEL = re.compile(
    r"(?<![a-z])p\.?\s?o(?:\.?\s*(?:number|num|no|#|ref)(?![a-z])|(?![a-z])\.?)"
    r"|(?<![a-z])purchase\s*order(?:\s*(?:number|num|no|#))?(?![a-z])"
    r"|(?<![a-z])order\s*(?:number|no|ref)(?![a-z])|(?<![a-z])your\s*ref(?![a-z])", re.I)


def _id_token(rest: str):
    m = _INV_TOKEN.match(rest)
    if not m:
        return None
    t = m.group().rstrip(".,;:")
    if not any(ch.isdigit() for ch in t) or len(t) < 2:
        return None
    if any(r.fullmatch(t) for r in _DATE_RES) or re.fullmatch(r"\d{1,3}(?:[.,]\d{3})*[.,]\d{2}", t):
        return None
    return t, 0, len(t)


def _po_token(rest: str):
    if re.match(r"box\b", rest, re.I):
        return None
    return _id_token(rest)


def parse_invoice_number(lines: List[Line], thr: float):
    hits = find_hits(lines, _INV_LABEL, _id_token)
    if not hits:
        return _missing_text(), {}
    distinct = {canon_invoice_no(h.raw) for h in hits}
    f = hits[0]
    cands = {}
    if len(distinct) > 1:
        cands["invoice_number"] = [{"raw_text": h.raw, "source_quote": h.line.text} for h in hits]
    return _tf(f.raw, f.raw, f.conf, thr, f.line.text, unc=len(distinct) > 1), cands


def parse_po(lines: List[Line], thr: float):
    hits = find_hits(lines, _PO_LABEL, _po_token)
    if not hits:
        return _missing_text()
    f = hits[0]
    return _tf(f.raw, f.raw, f.conf, thr, f.line.text, unc=len({h.raw for h in hits}) > 1)


# ---------------------------------------------------------------- dates


def _date_token(rest: str):
    for r in _DATE_RES:
        m = r.match(rest)
        if m:
            return m.group(), 0, m.end()
    return None


def parse_date_token(raw: str) -> Tuple[Optional[str], str]:
    """-> (ISO | None, state) where state is ok | ambiguous | invalid. Never guesses d/m vs m/d."""
    s = raw.strip()
    try:
        m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s)
        if m:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat(), "ok"
        m = re.fullmatch(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})", s)
        if m:
            a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if y < 100:
                y += 2000
            if a > 12:
                d, mo = a, b
            elif b > 12:
                d, mo = b, a
            elif a == b:
                d, mo = a, b
            else:
                return None, "ambiguous"
            return date(y, mo, d).isoformat(), "ok"
        m = re.fullmatch(rf"(\d{{1,2}})(?:st|nd|rd|th)?\s*({MONTHS})[a-z]*\.?,?\s*(\d{{4}})", s, re.I)
        if m:
            return date(int(m.group(3)), MONTH_NUM[m.group(2).lower()], int(m.group(1))).isoformat(), "ok"
        m = re.fullmatch(rf"({MONTHS})[a-z]*\.?\s*(\d{{1,2}})(?:st|nd|rd|th)?,?\s*(\d{{4}})", s, re.I)
        if m:
            return date(int(m.group(3)), MONTH_NUM[m.group(1).lower()], int(m.group(2))).isoformat(), "ok"
    except ValueError:
        return None, "invalid"
    return None, "invalid"


_INV_DATE_LABEL = re.compile(r"(?<![a-z])(?:invoice\s*date|date\s*of\s*issue|issue\s*date|tax\s*point|document\s*date)(?![a-z])", re.I)
_BARE_DATE = re.compile(r"(?<![a-z])date(?![a-z])", re.I)
_BAD_DATE_PREFIX = re.compile(r"due|delivery|dispatch|order|payment|ship|print|expiry", re.I)
_DUE_LABEL = re.compile(r"(?<![a-z])(?:due\s*date|payment\s*due(?:\s*date)?|pay(?:ment)?\s*by|due\s*on)(?![a-z])", re.I)
_BARE_DUE = re.compile(r"(?<![a-z])due(?![a-z])", re.I)


def _date_field(hits: List[Hit], thr: float) -> ExtractedTextField:
    if not hits:
        return _missing_text()
    parsed = [(h, *parse_date_token(h.raw)) for h in hits]
    f, iso, state = parsed[0]
    distinct = {p[1] or p[0].raw for p in parsed}
    unc = state != "ok" or len(distinct) > 1
    return _tf(f.raw, iso, f.conf, thr, f.line.text, unc=unc)


def parse_invoice_date(lines: List[Line], thr: float):
    hits = find_hits(lines, _INV_DATE_LABEL, _date_token)
    if not hits:
        hits = find_hits(lines, _BARE_DATE, _date_token, prefix_ok=lambda p: not _BAD_DATE_PREFIX.search(p))
    return _date_field(hits, thr)


def parse_due_date(lines: List[Line], thr: float):
    hits = find_hits(lines, _DUE_LABEL, _date_token)
    if not hits:
        hits = find_hits(lines, _BARE_DUE, _date_token, allow_below=False)
    return _date_field(hits, thr)


# ---------------------------------------------------------------- money roles

_R_COMP = re.compile(r"^(?:balance\s*(?:brought|b\s*f|c\s*f|carried|forward)|previous\s*balance|amount\s*overdue|opening\s*balance)")
_R_T1 = re.compile(r"^(?:total\s*(?:amount\s*)?due|amount\s*due|balance\s*due|grand\s*total|total\s*payable|amount\s*payable|please\s*pay)")
_R_T2 = re.compile(r"^(?:invoice\s*total|total\s*amount|total\s*(?:incl|inc|including|gross)[a-z]*(?:\s*(?:vat|tax|gst))?|total\s*(?:gbp|eur|usd|inr))")
_R_SUB = re.compile(r"^(?:sub\s*total|net\s*(?:amount|total|value)|total\s*(?:excl|ex|before|net)[a-z]*(?:\s*(?:vat|tax|gst))?|goods\s*total)")
_R_DISC = re.compile(r"^(?:discount|rebate|promo|less\s*(?:discount|rebate|promo))")
_R_TAX = re.compile(r"^(?:total\s*)?(?:vat|gst|igst|cgst|sgst|sales\s*tax|tax)(?![a-z])(?:\s*(?:amount|total|charged|payable))?$")
_R_PAID = re.compile(r"^(?:amount\s*paid|payments?\s*received|deposit|paid\s*to\s*date)")
_R_T3 = re.compile(r"^total(?![a-z])(?!\s*(?:qty|quantity|items|units|weight))")
_STOP_WORDS = re.compile(r"payment\s*terms|bank|notes?(?![a-z])|thank", re.I)
_RATE = re.compile(r"(?:\s*\d+)+\s*%")


def _collapse(label: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9%]+", " ", unicodedata.normalize("NFKC", label).lower())).strip()


def classify_label(label: str, *, allow_t3: bool = True) -> Optional[str]:
    t = _collapse(label)
    if _R_COMP.match(t):
        return "competitor"
    if _R_T1.match(t):
        return "t1"
    if _R_T2.match(t):
        return "t2"
    if _R_SUB.match(t):
        return "subtotal"
    if _R_DISC.match(t):
        return "discount"
    if _R_TAX.match(_RATE.sub("", t).strip()):
        return "tax"
    if _R_PAID.match(t):
        return "paid"
    if allow_t3 and _R_T3.match(t):
        return "t3"
    return None


@dataclass
class RoleLine:
    li: int
    role: str
    raw: str
    line: Line
    conf: float
    code: Optional[str]
    norm: Optional[str]
    amb: bool


def _amount_for(lines: List[Line], li: int, label_ok: Callable[[str], Optional[str]]) -> Optional[RoleLine]:
    line = lines[li]
    toks = find_money_tokens(line.text)
    if toks:
        tok = toks[-1]
        rest = re.sub(r"(?i)\b(?:%s)\b" % "|".join(CURRENCY_CODES), "", line.text[tok.end:])
        if re.search(r"[A-Za-z]{2,}", rest):
            return None
        role = label_ok(line.text[:tok.start])
        if not role:
            return None
        norm, amb = normalize_money(tok.raw)
        return RoleLine(li, role, tok.raw, line, line.conf_in_span(tok.start, tok.end), tok.code, norm, amb)
    role = label_ok(line.text)
    if not role or role == "t3":
        return None
    h = line.height
    for nl_i in range(li + 1, len(lines)):
        nl = lines[nl_i]
        if nl.page != line.page or nl.y0 - line.y1 > 2.0 * h:
            break
        if nl.y0 - line.y1 < 0:
            continue
        for c in nl.cells:
            if any(_overlap(c, lc) >= 0.3 for lc in line.cells):
                tk = find_money_tokens(c.text)
                if tk:
                    norm, amb = normalize_money(tk[-1].raw)
                    return RoleLine(li, role, tk[-1].raw, nl, c.conf, tk[-1].code, norm, amb)
        break
    return None


# ---------------------------------------------------------------- line items

_G_QTY = re.compile(r"(?<![a-z])(?:qty|quantity|units|hours|hrs)(?![a-z])", re.I)
_G_PRICE = re.compile(r"(?<![a-z])(?:unit\s*price|price|rate|unit\s*cost)(?![a-z])", re.I)
_G_AMT = re.compile(r"(?<![a-z])(?:amount|line\s*total|total|net)(?![a-z])", re.I)
_G_DESC = re.compile(r"(?<![a-z])(?:description|item|details|particulars|service|product)", re.I)


def _groups_in(text: str) -> List[str]:
    out = []
    for name, rx in (("qty", _G_QTY), ("price", _G_PRICE), ("amount", _G_AMT), ("desc", _G_DESC)):
        if rx.search(text):
            out.append(name)
    return out


def _cell_group(text: str) -> Optional[str]:
    g = _groups_in(text)
    return g[0] if g else None


def find_header(lines: List[Line]) -> Optional[int]:
    for i, l in enumerate(lines):
        if find_money_tokens(l.text):
            continue
        groups = set(_groups_in(l.text))
        if len(groups) >= 2 and groups & {"qty", "price", "amount"}:
            return i
    return None


def _is_number_cell(text: str) -> bool:
    t = text.strip()
    toks = find_money_tokens(t)
    return len(toks) == 1 and toks[0].start == 0 and toks[0].end == len(t)


def _row_conf_unc(conf: float, thr: float, amb: bool) -> bool:
    return amb or conf < thr


def parse_line_items(lines: List[Line], header_i: Optional[int], body_end: int, thr: float, warnings: List[str]):
    if header_i is None:
        return []
    header = lines[header_i]
    anchors: Dict[str, Cell] = {}
    for c in header.cells:
        g = _cell_group(c.text)
        if g and g not in anchors:
            anchors[g] = c
    column_mode = len(anchors) >= 2 and len(header.cells) >= 2
    rows: List[dict] = []

    def add_row(desc, qty, price, total, conf, force_unc):
        desc = " ".join(desc.split())
        if not desc:
            return
        qn, qa = normalize_quantity(qty[0]) if qty else (None, False)
        pn, pa = normalize_money(price[0]) if price else (None, False)
        tn, ta = normalize_money(total[0]) if total else (None, False)
        unc = (force_unc or bool(qty and qn is None) or bool(price and pn is None) or bool(total and tn is None)
               or qa or pa or ta or conf < thr)
        rows.append(dict(description=desc, quantity=qn, unit_price=pn, line_total_normalized=tn,
                         line_total_raw=total[0] if total else None, readability="uncertain" if unc else "clear",
                         _conf=conf))

    for i in range(header_i + 1, body_end):
        l = lines[i]
        if _STOP_WORDS.search(l.text):
            break
        if len(set(_groups_in(l.text)) & {"qty", "price", "amount"}) >= 2 and not find_money_tokens(l.text):
            continue  # repeated header on a page break
        if len(rows) >= 100:
            warnings.append("LINE_ITEMS_TRUNCATED")
            break
        numeric = [c for c in l.cells if _is_number_cell(c.text)]
        if column_mode:
            if not numeric:  # a wrapped description line
                if rows:
                    rows[-1]["description"] += " " + " ".join(l.text.split())
                continue
            num_anchors = {g: a for g, a in anchors.items() if g in ("qty", "price", "amount")}
            desc = " ".join(c.text for c in l.cells if c not in numeric)
            cols: Dict[str, Cell] = {}
            for c in numeric:
                if not num_anchors:
                    break
                best = min(num_anchors, key=lambda g: min(abs(c.cx - num_anchors[g].cx), abs(c.x1 - num_anchors[g].x1)))
                cols[best] = c
            if num_anchors and cols:
                conf = min([c.conf for c in cols.values()] + [x.conf for x in l.cells if x not in numeric] or [1.0])
                add_row(desc, (cols["qty"].text.strip(),) if "qty" in cols else None,
                        (cols["price"].text.strip(),) if "price" in cols else None,
                        (cols["amount"].text.strip(),) if "amount" in cols else None, conf, False)
                continue
        # regex fallback: trailing numeric tokens from the right
        toks = find_money_tokens(l.text)
        chosen: List[MoneyTok] = []
        end = len(l.text)
        for tk in reversed(toks):
            if l.text[tk.end:end].strip():
                break
            chosen.insert(0, tk)
            end = tk.start
        if not chosen:
            if rows:
                rows[-1]["description"] += " " + " ".join(l.text.split())
            continue
        desc = l.text[:chosen[0].start]
        raws = [t.raw for t in chosen]
        qty = price = total = None
        force = False
        if len(raws) >= 3:
            qty, price, total = (raws[-3],), (raws[-2],), (raws[-1],)
            desc = l.text[:chosen[-3].start]
        elif len(raws) == 2:
            price, total = (raws[0],), (raws[1],)
            force = True
        else:
            total = (raws[0],)
            force = True
        add_row(desc, qty, price, total, l.conf_in_span(chosen[0].start, len(l.text)), force)
    out = []
    for r in rows:
        r.pop("_conf", None)
        out.append(LineItemExtraction(**r))
    return out


# ---------------------------------------------------------------- main


@dataclass
class ParseOutput:
    schema: InvoiceExtractionSchema
    candidates: Dict[str, List[dict]]
    found_title: bool
    warnings: List[str] = field(default_factory=list)


def _cand(r: RoleLine, role: str) -> dict:
    return {"raw_text": r.raw, "normalized": r.norm, "label": r.line.text, "source_quote": r.line.text, "role": role}


def parse_document(lines: List[Line], *, ocr: bool, document_quality: str, threshold: float = 0.80) -> ParseOutput:
    thr = threshold if ocr else 0.0
    candidates: Dict[str, List[dict]] = {}
    warnings: List[str] = []

    category, label, found_title, w = detect_title(lines)
    warnings += w
    vendor, c = parse_vendor(lines, thr, ocr)
    candidates.update(c)
    tax_id, c = parse_tax_id(lines, thr)
    candidates.update(c)
    inv_no, c = parse_invoice_number(lines, thr)
    candidates.update(c)
    po = parse_po(lines, thr)
    inv_date = parse_invoice_date(lines, thr)
    due_date = parse_due_date(lines, thr)

    # roles, in the order the design requires (no circularity)
    header_i = find_header(lines)
    base: Dict[int, RoleLine] = {}
    for i in range(len(lines)):
        r = _amount_for(lines, i, lambda lab: classify_label(lab, allow_t3=False))
        if r:
            base[i] = r
    body_end = len(lines)
    if header_i is not None:
        for i in range(header_i + 1, len(lines)):
            if i in base or _STOP_WORDS.search(lines[i].text):
                body_end = i
                break
    roles: Dict[int, RoleLine] = dict(base)
    for i in range(len(lines)):
        if i in roles or i == header_i or (header_i is not None and header_i < i < body_end):
            continue
        r = _amount_for(lines, i, lambda lab: "t3" if _R_T3.match(_collapse(lab)) else None)
        if r:
            roles[i] = r
    ordered = [roles[i] for i in sorted(roles)]

    def last(role: str) -> Optional[RoleLine]:
        xs = [r for r in ordered if r.role == role]
        return xs[-1] if xs else None

    sub = last("subtotal")
    disc = last("discount")
    subtotal = _mf(sub.raw, sub.conf, thr, sub.line.text) if sub else _missing_money()
    discount = _mf(disc.raw, disc.conf, thr, disc.line.text) if disc else _missing_money()

    taxes = [r for r in ordered if r.role == "tax"]
    if not taxes:
        tax = _missing_money()
    else:
        distinct = {(t.norm or t.raw) for t in taxes}
        if len(distinct) > 1:
            candidates["tax_amount"] = [_cand(t, "tax_line") for t in taxes]
            tax = ExtractedMoneyField(normalized=None, raw_text=taxes[0].raw, readability="uncertain",
                                      source_quote=taxes[0].line.text)
        else:
            tax = _mf(taxes[0].raw, taxes[0].conf, thr, taxes[0].line.text)

    # total
    total = _missing_money()
    total_line: Optional[RoleLine] = None
    for tier in ("t1", "t2", "t3"):
        xs = [r for r in ordered if r.role == tier]
        if xs:
            total_line = xs[-1]
            same_tier = xs
            break
    if total_line:
        vals = {}
        for r in same_tier:
            vals.setdefault(r.norm or r.raw, r)
        competing = len(vals) > 1
        comp_lines = [r for r in ordered if r.role == "competitor" and (r.norm or r.raw) != (total_line.norm or total_line.raw)]
        others = [r for r in ordered if r.role in ("t1", "t2", "t3") and r.role != total_line.role
                  and (r.norm or r.raw) != (total_line.norm or total_line.raw)]
        unc = competing or bool(comp_lines) or bool(others)
        if unc:
            cl = [_cand(r, "final_total") for r in vals.values()]
            cl += [_cand(r, "competitor") for r in comp_lines]
            cl += [_cand(r, "other_total") for r in others]
            candidates["total_amount"] = cl
        total = _mf(total_line.raw, total_line.conf, thr, total_line.line.text, unc=unc)

    # currency
    currency = None
    full = "\n".join(l.text for l in lines)
    if total_line and total_line.code:
        currency = total_line.code
    elif total_line and (m := re.search(r"(%s)(?![A-Za-z])" % "|".join(CURRENCY_CODES), total_line.line.text)):
        # upper-case code on the total line, also when OCR glued it to a label ("TotalDueGBP")
        currency = m.group(1)
    if currency is None:
        codes = set(re.findall(r"(?<![A-Za-z])(%s)(?![A-Za-z])" % "|".join(CURRENCY_CODES), full))
        codes |= {k for k in CURRENCY_CODES if re.search(r"\d%s|%s\d" % (k, k), full)}
        if len(codes) == 1:
            currency = codes.pop()
        elif not codes:
            syms = {SYMBOL_CODE[s] for s in SYMBOL_CODE if s in full}
            if re.search(r"(?<![A-Za-z])Rs\.?\s?\d", full):
                syms.add("INR")
            if len(syms) == 1:
                currency = syms.pop()

    items = parse_line_items(lines, header_i, body_end, thr, warnings)

    schema = InvoiceExtractionSchema(
        document_category=category, document_type_label=label, vendor_name=vendor, vendor_tax_id=tax_id,
        invoice_number=inv_no, po_number=po, invoice_date=inv_date, due_date=due_date, currency=currency,
        line_items=items, subtotal=subtotal, tax_amount=tax, discount_amount=discount, total_amount=total,
        has_handwritten_notes=False, document_quality=document_quality)
    return ParseOutput(schema=schema, candidates=candidates, found_title=found_title, warnings=warnings)
