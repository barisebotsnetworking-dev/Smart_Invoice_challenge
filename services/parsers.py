"""Money and date parsing. Pure functions; every money value is a Decimal, never a float."""
import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, List, Optional, Tuple

NORM_RE = re.compile(r"^-?\d+(\.\d+)?$")
# Cap for every number the parser or an edit produces: 14 integer digits, 6 decimals.
NUM_RE = re.compile(r"^-?\d{1,14}(\.\d{1,6})?$")
CURRENCY_WORDS = re.compile(r"(?i)\b(rs|inr|usd|gbp|eur)\b\.?")


def round_money(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def parse_normalized(s: Optional[str]) -> Optional[Decimal]:
    """Strict. Also used for quantity and unit price, which must NOT be rounded to 2dp."""
    s = (s or "").strip()
    return Decimal(s) if NUM_RE.match(s) else None


def parse_printed(raw: Optional[str]) -> Tuple[Optional[Decimal], bool]:
    """Independent read of printed money text -> (value, ambiguous)."""
    original = (raw or "").strip()
    neg = (original.startswith("(") and original.endswith(")")) or original.startswith("-") or original.endswith("-")
    t = CURRENCY_WORDS.sub("", original)
    t = re.sub(r"[^\d,.]", "", t).strip(".,")
    if not t:
        return None, False
    ambiguous, dec = False, None
    if "," in t and "." in t:
        dec = "," if t.rfind(",") > t.rfind(".") else "."
    elif "," in t or "." in t:
        sep = "," if "," in t else "."
        if t.count(sep) == 1:
            if len(t.rsplit(sep, 1)[1]) == 3:
                ambiguous = True          # "1.140" / "1,140": thousands or decimals?
            else:
                dec = sep
    if dec:
        ip, fp = t.rsplit(dec, 1)
        t = re.sub(r"[.,]", "", ip) + "." + fp
    else:
        t = re.sub(r"[.,]", "", t)
    try:
        v = Decimal(t)
    except InvalidOperation:
        return None, False
    return (-v if neg else v), ambiguous


def _get(field: Any, key: str):
    return field.get(key) if isinstance(field, dict) else getattr(field, key, None)


def read_money(field: Any) -> Tuple[Optional[Decimal], List[str]]:
    n = parse_normalized(_get(field, "normalized"))
    p, amb = parse_printed(_get(field, "raw_text"))
    issues: List[str] = []
    if n is None and p is None:
        issues.append("unreadable amount")
    elif n is not None and p is not None and round_money(n) != round_money(p):
        issues.append(f"extracted number ({n}) differs from printed text ({_get(field, 'raw_text')})")
    if amb:
        issues.append(f"ambiguous separator in '{_get(field, 'raw_text')}', check the original")
    return (n if n is not None else p), issues


def money_or_zero(field: Any) -> Tuple[Decimal, List[str]]:
    """For OPTIONAL money fields (tax_amount, discount_amount): absent means zero, not an error."""
    if _get(field, "readability") == "missing" and not (_get(field, "normalized") or _get(field, "raw_text")):
        return Decimal("0.00"), []
    v, issues = read_money(field)
    return (v if v is not None else Decimal("0.00")), issues


def parse_and_check_date(iso_val: Optional[str], raw_text: Optional[str]) -> Tuple[Optional[date], bool, Optional[str]]:
    """(date, is_ambiguous, error). Ambiguous = numeric d/m/y where both parts <= 12 and differ. Never silently guess."""
    is_ambiguous = False
    if raw_text:
        m = re.search(r"\b(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2,4})\b", raw_text.strip())
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if 1 <= a <= 12 and 1 <= b <= 12 and a != b:
                is_ambiguous = True
    if not iso_val:
        return None, is_ambiguous, None
    try:
        return datetime.strptime(iso_val[:10], "%Y-%m-%d").date(), is_ambiguous, None
    except ValueError:
        return None, is_ambiguous, f"Unparseable date value: '{iso_val}'"


def normalize_money(raw: Optional[str]) -> Tuple[Optional[str], bool]:
    """Printed money text -> (dot-decimal string | None, ambiguous). Uses parse_printed; never float.

    Ambiguous separators give (None, True) so the rules flag the field.
    Two decimals or fewer are quantized to 2 dp; more decimals are kept (up to 6).
    """
    v, amb = parse_printed(raw)
    if amb:
        return None, True
    if v is None:
        return None, False
    try:
        if -v.as_tuple().exponent <= 2:
            v = round_money(v)
    except InvalidOperation:  # more digits than Decimal precision allows: not a usable amount
        return None, False
    s = format(v, "f")
    return (s, False) if NUM_RE.match(s) else (None, False)


def normalize_quantity(raw: Optional[str]) -> Tuple[Optional[str], bool]:
    """Quantity -> (dot-decimal | None, ambiguous). Not parse_printed: '0.125' would look like thousands there."""
    s = (raw or "").strip()
    if re.fullmatch(r"0[.,]\d{1,6}", s):  # leading zero: a fraction such as 0.125, never thousands
        return s.replace(",", "."), False
    if re.fullmatch(r"[1-9]\d{0,2}([.,]\d{3})+", s):  # 1.250 / 1,250: thousands or decimals? do not guess
        return None, True
    if re.fullmatch(r"\d{1,14}(\.\d{1,6})?", s):
        return s, False
    if re.fullmatch(r"\d{1,14},\d{1,2}", s):
        return s.replace(",", "."), False
    return None, False
