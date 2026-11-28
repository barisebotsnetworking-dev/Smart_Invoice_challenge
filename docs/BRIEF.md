SmartInvoice build brief. Target directory (absolute): the project root above (Windows, PowerShell; use ; not &&; never cd). Step agents must use absolute paths. No worktree. A previous attempt was aborted; the target directory may contain a few empty/partial folders (.git, .venv, database/, services/, static/, templates/, tests/, test_invoices/, .agents/). Reuse .git/.venv if valid, overwrite anything partial. Do not push anywhere.

HEAVY task: multi-subsystem build (Flask app, local document-extraction engine incl. OCR, rules engine, SQLite, UI, test-invoice generation, eval harness, docs). Step agents must use web search for current facts (RapidOCR/onnxruntime install + API, PyMuPDF API, Render free tier, library versions).

=== MAJOR CHANGE FROM THE USER (overrides anything below that conflicts) ===
The user has NO Gemini API key and wants to use ONLY FREE tools with NO API key required. Therefore:
- The DEFAULT and primary extraction engine is a LOCAL, KEY-FREE pipeline: (a) digital PDFs: PyMuPDF text layer with word/line positions; (b) images (PNG/JPG) and scanned PDFs: render pages to images and run RapidOCR (pip package `rapidocr-onnxruntime` or its current successor; verify by web search that it installs on this machine's Python version via pip with no OS binaries, and check its memory footprint is OK for Render free tier 512 MB; if it does not fit, make OCR lazy-loaded and fall back gracefully to the manual AMBER form, logging it in DECISIONS.md). No Tesseract, no torch if avoidable. (c) A deterministic, label-driven field parser (regex + layout heuristics, multilingual-light: Invoice No / Invoice # / Inv No / Bill No, Date / Invoice Date, Due Date, PO / Purchase Order, Tax ID / VAT / GST / TIN / Company No, Subtotal, Tax / VAT / GST, Discount, Total / Amount Due / Grand Total / Balance Due, Currency symbols/codes, line-item table detection by qty/unit price/amount columns, document_category detection by title keywords: "Statement", "Credit Note", "Delivery Note", "Quote" etc.) that outputs EXACTLY the same InvoiceExtractionSchema (below), filling raw_text (exact printed characters), normalized (dot-decimal), readability (clear / uncertain / missing; for OCR use per-line OCR confidence below a threshold, e.g. <0.80, => uncertain), source_quote (the matched line). It must never guess: null/missing when a label is not found; when two competing totals are found (e.g. "Balance brought forward" vs "Amount due"), prefer the labelled final-total keywords, mark readability "uncertain" and keep both candidates in a `candidates` note so the rules engine flags AMBER.
- The AI claim: the challenge says the tool "uses AI to read an invoice". The neural OCR model (RapidOCR = PaddleOCR detection+recognition models in ONNX) is the AI component for scans/photos; document it honestly in README (and say no LLM is required; digital PDFs are read by deterministic parsing). Do not overclaim.
- OPTIONAL extra engine: a Gemini engine (google-genai, model from GEMINI_MODEL; verify current model IDs by web search; do NOT use gemini-2.5-flash, deprecated and rerouted from 1 Dec 2026) used only if EXTRACTION_ENGINE=gemini (or auto and GEMINI_API_KEY present). Keep it behind a clean `Extractor` interface (services/extractors/ base, local_extractor, gemini_extractor), with retry 3x 1s/2s/4s on 429/5xx, DAILY_LIVE_CAP (50) and SESSION_LIVE_CAP (8) applying only to the Gemini engine. It cannot be live-tested (no key): list as UNVERIFIED, test it only with mocked clients. Default EXTRACTION_ENGINE=local. App must work fully with an empty .env.
- Because the local engine reads digital PDFs from the same text layer used for grounding, "text-layer grounding" is no longer an independent check for local+digital PDFs. Be honest: still verify the printed raw_text of the four required fields appears in the text layer (cheap, catches parser bugs), show the badges, but document in DECISIONS.md and Known limits that independence only exists for the Gemini engine. For images/scanned PDFs: badge "Not text-verifiable (scan/photo)" and cap at AMBER (OCR text is not independently verified).
- Recorded sample buttons: since no key is needed, the recordings MUST come from a real run of the local pipeline over the generated sample files; label them "Recorded extraction (rules evaluated live)". If something is hand-written it must be labelled "synthetic fixture".
- eval.py: runs the local engine (default) on each test invoice 3 times with --no-cache, reports field-by-field accuracy vs expected.json, verdict match, run-to-run consistency (should be deterministic; say so), Markdown table output; optional --engine gemini / --models for comparison if a key exists. No quota warnings needed except for the optional Gemini mode.
- Real local runs mean docs/VERIFICATION_LOG.md can be built from REAL eval output for the local engine. Report honestly what the parser got wrong and fix or document it. Only the Gemini engine comparison stays a `<!-- USER -->` marker.
- Stack changes: add rapidocr-onnxruntime (+ numpy/opencv-python-headless as its dependencies require) to requirements.txt, pinned after tests pass. Remove google-genai from hard requirements if it makes install heavy: make it optional (`requirements-gemini.txt`) and import lazily.

=== CHALLENGE TEXT (source of truth; if it conflicts with the brief, follow the challenge and log it in docs/DECISIONS.md) ===
"The Invoice That Almost Got Paid. Associate Developer, Early Careers, SmartDocs. A city council's accounts team receives hundreds of supplier invoices a week as PDFs and scans. Staff retype them into the payment system, and mistakes slip through. Last month one invoice was paid twice. They want a small web tool that uses AI to read an invoice and produce structured data a clerk can trust. Task: build a tool where a clerk uploads an invoice and sees the extracted fields (vendor, invoice number, dates, line items, totals). The clerk should be able to tell what is safe to approve and what needs a human look. Any AI tools allowed; the author is responsible for every line. The council is a real customer with real constraints: write down the questions you would ask them; where answers are missing, state assumptions and carry on. Deploy on free hosting if possible. Submit: GitHub repo with README (setup, design choices, assumptions, known limits); live link or short screen recording; a 'Questions & Assumptions' note; a verification log: 5+ test invoices (include messy ones), what the tool got wrong, how it was checked; tell them how AI tools were used. README structure: '# <Challenge name>: <Your name>', '## The problem, in my words', '## Questions I asked (and the answers), and questions I'd still ask', '## Assumptions I made', '## What I built and how to run it', '## How I checked it works', '## How I used AI tools', '## What I'd do next with more time', '## Demo: <link to a 3–5 minute video>'."

=== OPERATING RULES ===
Senior full-stack engineer; complete, working, deployable project named SmartInvoice. Real problem: a council paid one invoice twice; the tool must show a clerk what is safe to approve and what needs a human look. 1) Re-read the challenge. 2) Web-search for anything version/API specific; today is 28 Nov 2026. 3) After each phase re-read requirements, run tests, review own code, probe failure cases (empty fields, failed OCR, odd formats, duplicates). The brief may contain mistakes; fix with evidence and log in docs/DECISIONS.md. 4) VERIFY BY RUNNING; never fabricate results; list unverified items. 5) No questions to the user unless truly blocked; record assumptions in docs/QUESTIONS_AND_ASSUMPTIONS.md. 6) NO schedules, hour estimates or timelines anywhere. 7) Secrets only in .env (git-ignored); commit .env.example. 8) Where only the user knows a fact (time spent, AI tools used, live URL, demo video link, real phone photos) leave `<!-- USER: fill in -->`; never invent. 9) Author: Adepu Vishal.

=== PRODUCT ===
Clerk uploads a supplier invoice (PDF, PNG or JPG; up to 5 pages). Tool extracts vendor, invoice number, dates, line items, totals; deterministic Python rules decide: RED = do not pay (confirmed duplicate, or not an invoice); AMBER = needs a human look (exact reasons pointing at exact fields); GREEN = safe to approve (rare by design). KEY PRINCIPLE: the extractor only reads the document; Python rules decide the verdict; no extractor outputs a verdict or confidence-as-verdict. Do NOT claim immunity to prompt injection/adversarial text: injected text on an invoice could distort extracted values. Mitigations: printed-vs-normalized cross-checks, text-layer check, clerk sees original beside data; document residual risk under Known limits.

=== STACK ===
Python 3 + Flask + Jinja2 + Bootstrap 5 (CDN) + vanilla JS, no build step. PyMuPDF (page count, PNG previews, text layer), Pillow (ImageOps.exif_transpose, resize max 2000px, pixel limit), decimal.Decimal for all money, sqlite3 (per-request connection, WAL, busy_timeout=5000), pytest, gunicorn, python-dotenv, pydantic, rapidocr-onnxruntime. reportlab dev-only (requirements-dev.txt) for test invoices. Hosting: Render free tier, start `gunicorn --timeout 120 --threads 4 app:app` (consider `--workers 1` due to RAM and OCR model load; justify). Filesystem ephemeral: seed DB on every boot; service sleeps ~15 min idle, ~1 min wake; show UI banner + README note. Provide render.yaml or README deploy steps and pinned requirements.txt. Screen recording is an accepted fallback.

=== PIPELINE ===
1. File gate: magic bytes (%PDF, PNG 89504E47, JPEG FFD8FF); reject HEIC/HEIF (ftypheic/ftypheif/ftypmif1 at offset 4) with "Apple HEIC photos are not supported. Convert to JPG, PNG or PDF."; max 10 MB; max 5 pages; UUID filenames; per-IP rate limit; encrypted/corrupt PDFs -> manual AMBER form, no crash.
2. Prep: SHA-256; page PNG previews; text layer.
3. Extraction via the Extractor interface (local default). Cache by (file_hash, engine_id). Any failure (OCR failure, parser finds nothing, Gemini cap/429) -> editable AMBER manual form; a failure must NEVER produce GREEN.
4. Grounding: digital PDF with >= 30 non-whitespace chars of text layer: check printed raw_text of vendor name, invoice number, invoice date, total appears in the text layer (whitespace/case-normalized). Badges: "Verified in PDF text layer" / "Not found in text layer" / "Not text-verifiable (scan/photo)".
5. Rules engine (pure Python, fully unit-tested) -> verdict.
6. Clerk review UI: inline edit, re-run rules, approve/reject, audit record, JSON export.

=== SCHEMA (services/schemas.py) ===
from pydantic import BaseModel, Field
from typing import List, Optional, Literal
ReadabilityStatus = Literal["clear", "uncertain", "missing"]
DocCategory = Literal["invoice", "credit_note", "statement_or_other"]
class ExtractedTextField(BaseModel):
    value: Optional[str] = Field(None, description="Normalized value, or null if absent. Never guess.")
    raw_text: Optional[str] = Field(None, description="Exact characters printed on the document")
    readability: ReadabilityStatus
    source_quote: Optional[str] = Field(None, description="Short verbatim snippet from the document")
class ExtractedMoneyField(BaseModel):
    normalized: Optional[str] = Field(None, description="Strict dot-decimal string e.g. '1140.00', no symbols")
    raw_text: Optional[str] = Field(None, description="Exact printed monetary text e.g. '1.140,00' or '£1,450.00'")
    readability: ReadabilityStatus
    source_quote: Optional[str] = None
class LineItemExtraction(BaseModel):
    description: str
    quantity: Optional[str] = Field(None, description="Dot-decimal string e.g. '0.125' or '2'")
    unit_price: Optional[str] = Field(None, description="Dot-decimal string")
    line_total_normalized: Optional[str] = None
    line_total_raw: Optional[str] = None
    readability: ReadabilityStatus
class InvoiceExtractionSchema(BaseModel):
    document_category: DocCategory
    document_type_label: str
    vendor_name: ExtractedTextField
    vendor_tax_id: ExtractedTextField
    invoice_number: ExtractedTextField
    po_number: ExtractedTextField
    invoice_date: ExtractedTextField
    due_date: ExtractedTextField
    currency: Optional[str] = Field(None, description="3-letter ISO code if printed, else null")
    line_items: List[LineItemExtraction]
    subtotal: ExtractedMoneyField
    tax_amount: ExtractedMoneyField
    discount_amount: ExtractedMoneyField
    total_amount: ExtractedMoneyField
    has_handwritten_notes: bool = False
    document_quality: Literal["high", "medium", "poor"]
(Local extractor sets has_handwritten_notes=False unless detectable; document that handwriting detection is limited without an LLM, and make the clerk-facing UI offer a "Clerk: mark handwritten notes present" checkbox that re-runs rules => AMBER. Quality for OCR derived from mean OCR confidence.)

=== MONEY AND DATE PARSING (services/parsers.py): implement exactly this behaviour ===
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from datetime import datetime, date
from typing import Optional, Tuple, List, Any
import re
NORM_RE = re.compile(r"^-?\d+(\.\d+)?$")
CURRENCY_WORDS = re.compile(r"(?i)\b(rs|inr|usd|gbp|eur)\b\.?")
def round_money(v: Decimal) -> Decimal:
    return v.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
def parse_normalized(s: Optional[str]) -> Optional[Decimal]:
    """Strict. Also used for quantity and unit price, which must NOT be rounded to 2dp."""
    s = (s or "").strip()
    return Decimal(s) if NORM_RE.match(s) else None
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
        issues.append(f"model's number ({n}) differs from printed text ({_get(field, 'raw_text')})")
    if amb:
        issues.append(f"ambiguous separator in '{_get(field, 'raw_text')}', check the original")
    return (n if n is not None else p), issues
def money_or_zero(field: Any) -> Tuple[Decimal, List[str]]:
    """For OPTIONAL money fields (tax_amount, discount_amount): absent means zero, not an error."""
    if _get(field, "readability") == "missing" and not (_get(field, "normalized") or _get(field, "raw_text")):
        return Decimal("0.00"), []
    return read_money(field)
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
(The issue message wording "model's number" should read "extracted number" since the local engine is not a model. Verify the code gives: "1.140,00"->1140.00; "1,140.00"->1140.00; "1140,50"->1140.50; "1.140"->ambiguous; "1.140.000"->1140000; "Rs. 500.00"->500.00; "₹1,45,000.50"->145000.50; "(1,200.00)"->-1200.00; "£1,450.00"->1450.00. If the code has a bug, fix with evidence and log it.) Rules: total_amount and invoice number/date/vendor REQUIRED; tax and discount use money_or_zero; if subtotal missing derive from line-item sum without flagging; skip a line's multiplication check when quantity or unit price missing; never silently guess a locale. The local extractor must produce `normalized` using the SAME parse_printed logic for unambiguous cases and leave `normalized` null (readability uncertain) for ambiguous separators, so the rules flag them.

=== DUPLICATE ENGINE (services/duplicate_service.py): implement exactly ===
import re
from difflib import SequenceMatcher
from decimal import Decimal
from datetime import date, datetime
from typing import List, Dict, Any, Tuple, Optional
from services.parsers import parse_normalized
LOOKALIKE = str.maketrans({"o": "0", "i": "1", "l": "1"})
LEGAL = r"\b(ltd|limited|llc|inc|plc|pvt|co|company)\b"
def canon_vendor(s):  return re.sub(r"[^a-z0-9]", "", re.sub(LEGAL, "", (s or "").lower()))
def canon_tax(t):     return re.sub(r"[^a-z0-9]", "", (t or "").lower())
def canon_invoice_no(s):   # "INV-884I" -> same as "INV-8841"; "INV-0042" -> same as "INV-42"
    s = re.sub(r"[^a-z0-9]", "", (s or "").lower()).translate(LOOKALIKE)
    return re.sub(r"(?<=\D)0+(?=\d)", "", s)
def vendor_match(a_name, a_tax, b_name, b_tax) -> Optional[str]:   # "exact" | "fuzzy" | None
    if canon_tax(a_tax) and canon_tax(a_tax) == canon_tax(b_tax):
        return "exact"
    ca, cb = canon_vendor(a_name), canon_vendor(b_name)
    if not (ca and cb):
        return None
    if ca == cb:
        return "exact"
    return "fuzzy" if SequenceMatcher(None, ca, cb).ratio() >= 0.9 else None
def _hydrate_row(row):
    h = dict(row)
    h["total_decimal"] = parse_normalized(str(row.get("total_amount") or ""))
    d = str(row.get("invoice_date") or "")[:10]
    try:    h["invoice_date_obj"] = datetime.strptime(d, "%Y-%m-%d").date() if d else None
    except ValueError: h["invoice_date_obj"] = None
    return h
def find_duplicates(vendor_name, vendor_tax_id, inv_no, total, inv_date, file_hash, ledger, current_id=None):
    live = [_hydrate_row(p) for p in ledger if p.get("status") != "rejected" and p.get("id") != current_id]
    c_inv = canon_invoice_no(inv_no)
    hard, soft, soft_ids = [], [], set()
    for p in live:                                   # PASS 1
        vm = vendor_match(vendor_name, vendor_tax_id, p.get("vendor_name"), p.get("vendor_tax_id"))
        same_no = bool(c_inv) and c_inv == canon_invoice_no(p.get("invoice_number"))
        if file_hash and p.get("file_hash") == file_hash:
            hard.append(("Same file already uploaded", p))
        elif same_no and vm == "exact":
            hard.append(("Same vendor + canonical invoice number", p))
        elif same_no and vm == "fuzzy":
            soft.append(("Same invoice number, vendor name differs slightly (probable duplicate)", p)); soft_ids.add(p.get("id"))
    if hard:
        return hard, []
    for p in live:                                   # PASS 2
        vm = vendor_match(vendor_name, vendor_tax_id, p.get("vendor_name"), p.get("vendor_tax_id"))
        if (vm and p.get("id") not in soft_ids and total is not None and p.get("total_decimal") is not None
                and total == p["total_decimal"] and inv_date and p.get("invoice_date_obj")
                and abs((inv_date - p["invoice_date_obj"]).days) <= 14):
            soft.append(("Same vendor + identical amount within 14 days, different number", p))
    return [], soft
Verify required cases with real tests: "Apex Road Works Ltd" vs "Apex Roadworks Ltd" + same number -> RED; "Apex Roadwork Ltd" + same number -> AMBER not RED (confirm ratio >= 0.9 actually holds; if not, log and adjust minimally); INV-884I == INV-8841; INV-0042 == INV-42; consecutive INV-1042 vs INV-1043 NOT flagged; different vendors same number -> no flag. Rules: never flag on invoice-number similarity alone; RED = confirmed duplicate only (same file hash, or same canonical number + exact vendor match); fuzzy vendor only AMBER; rejected rows never block; re-run duplicate checks on every clerk edit (pass current_id); ledger rows store normalized money/dates as text.

=== VERDICT RULES (services/validation_service.py) ===
RED (CRITICAL_HOLD), strictly two causes: (1) confirmed duplicate; (2) document_category == "statement_or_other". Normal Approve disabled; needs a Supervisor Override Note (simulated, unauthenticated; say so in README).
AMBER (NEEDS_REVIEW), any of: credit_note ("not for standard payment"); required field (vendor_name, invoice_number, invoice_date, total_amount) missing or uncertain; any read_money issue; arithmetic mismatch > 0.02 (ROUND_HALF_UP): qty x unit price vs line total, sum of lines vs subtotal, subtotal + tax - discount vs total; ambiguous date; due date before invoice date; future date (> +2 days); stale (> STALE_DAYS, default 180); no PO number when total > PO_THRESHOLD (default 500.00, invoice's own currency, configurable); handwritten notes (clerk checkbox or detected) or poor quality; scan/photo/scanned PDF without text layer (not text-verifiable); digital PDF whose required-field raw_text not found in text layer; soft duplicate; fallback mode (corrupt/encrypted PDF, extraction failure) => empty editable form.
Approve stays disabled until the clerk ticks an acknowledgement box next to EVERY flagged issue (or edits the field and re-validation clears it). Each issue carries a field key so the UI shows it next to the exact field.
GREEN (SAFE_TO_APPROVE) requires ALL of: category invoice; four required fields clear AND grounded in text layer; no money issues; math balances; no duplicate/soft match; no policy/date issues. GREEN MUST be reachable for a clean digital invoice with no discount and no tax line (mandatory regression test, and the generated test invoice 01 must really reach GREEN through the real local pipeline end to end).

=== DATA, SESSIONS, AUDIT ===
Tables: invoices (id, session_id, file_hash, vendor_name, vendor_tax_id, invoice_number, invoice_date, total_amount text, currency, status [pending/approved/rejected/paid], verdict, model_used (store engine id e.g. "local-rules+rapidocr-<version>"), raw_ai_json, final_values_json, edit_diff_json, validation_snapshot_json, override_note, reviewer_name, created_at, approved_at, file/preview paths), extraction_cache(file_hash, engine_id, json), daily_usage, session_usage.
Seed on every boot: 3 realistic synthetic "already paid" invoices, session_id "SEED" (global, read-only); one must be Apex Roadworks Ltd, INV-8841, with a tax ID.
Per-session isolation: signed-cookie session id; duplicate checks against SEED + that visitor's rows only; "Reset my demo session" deletes only the visitor's rows; warn if cookies blocked. State in README/assumptions that this is a DEMO device only and production needs a GLOBAL ledger across all clerks.
On Approve store: raw_ai_json (untouched extractor output), final_values_json, edit_diff_json ({field:{before,after}}), validation_snapshot_json (verdict, triggered rules, acknowledged warnings), engine id, reviewer name, timestamp. Export approved record as JSON (CSV stretch). Tool never triggers payment.
Sample buttons ("Clean invoice", "Duplicate (re-typed)", "Math error (EU format)", "Messy phone photo"): replay recorded extraction JSON produced by a REAL local-pipeline run over the sample files, insert into the visitor's session, evaluate with the LIVE rules engine so a second click triggers a real duplicate catch. Badge "Recorded extraction (rules evaluated live)".

=== UI (Bootstrap 5, vanilla JS) ===
Index: drag-and-drop upload with "Reading invoice..." spinner, sample buttons, visitor ledger table, Reset button, banner re free-host sleep and storage reset. Review page: split screen. Left: page images/PNG previews. Right: big verdict banner, issue list with tick-boxes and field highlighting, grounding badges, editable fields and line-items table, "mark handwritten notes present" checkbox, Approve/Reject, override note box for RED. Inline edits POST to /api/validate (JSON), re-run all rules incl. duplicates, update banner live. Jinja autoescape on; previews via send_from_directory with X-Content-Type-Options: nosniff; SECRET_KEY from env; SameSite=Lax cookies.

=== TESTS AND VERIFICATION (must be real) ===
pytest, at least 25 tests (plus extractor tests), covering at minimum: parse_printed cases listed above; money_or_zero; quantity 0.125 not rounded; ROUND_HALF_UP comparisons; GREEN reachable for clean invoice with no discount/tax (regression); consecutive INV-1042 vs INV-1043 different totals NOT flagged; INV-884I vs INV-8841 hard duplicate; INV-0042 vs INV-42; same file hash; "Apex Road Works Ltd" vs "Apex Roadworks Ltd" same number RED; "Apex Roadwork Ltd" AMBER not RED; different vendors same number no flag; soft duplicate within 14 days vs beyond; rejected rows ignored; self excluded on edit; ambiguous date, due before invoice, future, stale; math mismatch; missing PO over threshold; credit note AMBER; statement RED; scan with no text layer cannot be GREEN; extraction failure AMBER never GREEN; session isolation (other sessions ignored; SEED visible to all); local extractor tests on generated PDFs (labels, EU format, line items, competing totals); Gemini extractor tested with a mocked client only.
Test invoices in test_invoices/ each with *.expected.json (expected fields + verdict), generated by a reproducible script (tools/generate_test_invoices.py) with reportlab and degraded with Pillow (rotation, blur, low DPI, handwriting-style marks). Core set: 01 clean digital PDF (valid PO, balanced) -> GREEN; 02a re-typed duplicate of seeded INV-8841 with vendor "Apex Road Works Ltd" -> RED; 04 consecutive INV-8842, different amount, valid PO -> GREEN (false-positive guard); 05 European-format amounts (1.140,00) with line items not summing to total -> AMBER; 06 phone-photo style tilted, blurred tax figure -> AMBER; 07 handwritten-style discount note, total above threshold, no PO -> AMBER; 09 built to break the tool (faded digit or two competing totals "Balance brought forward" vs "Amount due") -> AMBER or a documented real extractor error. Strong set if core solid: 02b same file re-uploaded, 03 lookalike INV-884I, 08a supplier statement (RED), 08b ambiguous date 03/04/2026 (AMBER). Files 06 and 07 are synthetic placeholders (image-only, no text layer, so they exercise real RapidOCR and are never GREEN); mark them synthetic in the log and tell the user to replace them with real phone photos before the final run. Use RapidOCR on them for real; report what OCR actually got wrong.
eval.py as specified above. docs/VERIFICATION_LOG.md built from REAL eval output: which invoices are real vs synthetic, what the tool got wrong, how each error was found and checked, what changed. Do not invent errors or successes.

=== DOCUMENTS ===
README.md EXACT structure: `# The Invoice That Almost Got Paid: Adepu Vishal` then exactly eight `##` sections in order: `## The problem, in my words`; `## Questions I asked (and the answers), and questions I'd still ask`; `## Assumptions I made`; `## What I built and how to run it` (setup incl. empty-.env local run, design choices, deploy steps, and `### Known limits`: unauthenticated simulated override; scans with no text layer capped at AMBER; adversarial/prompt-injection-style text residual risk; free-host sleep and ephemeral storage; synthetic-only data; per-session ledger demo-only; HEIC unsupported; rule-based parser/OCR readability is a weak signal and handwriting is not detected automatically; local engine's grounding is not independent); `## How I checked it works`; `## How I used AI tools` (factual draft: the Kiro agent implemented the code from the user's brief; the user planned and reviewed; list real bugs caught only if reproduced by a test; mark user-only details with `<!-- USER: confirm -->`; state the neural OCR is the AI-in-product and no LLM API is needed); `## What I'd do next with more time` (include every unbuilt stretch item, incl. LLM engine live validation, second-read agreement for scans, supervisor modal, CSV export, keep-alive pinger); `## Demo: <link to a 3–5 minute video>` (leave `<!-- USER: add link -->`). Live URL marker: `<!-- USER: add live URL -->`.
docs/QUESTIONS_AND_ASSUMPTIONS.md: council questions each with assumption: 1 country/currency/tax regime -> currency extracted never assumed, tax checked arithmetically only, ambiguous numeric dates AMBER; 2 payment/ERP system and import format -> no integration, export JSON; 3 what counts as duplicate (re-issues, recurring bills, credit notes) -> RED same file or same vendor + canonical number, AMBER same vendor + same amount within 14 days or fuzzy vendor + same number, credit notes AMBER, rejected don't block; 4 PO threshold / supplier list -> PO required above 500.00 in invoice currency, no supplier-list check; 5 who approves what, audit -> clerk approves after acknowledging every flag, RED needs simulated supervisor note, full audit snapshot; 6 may real invoices (bank details, sole traders' names) go to a cloud AI, retention? -> prototype uses only synthetic data; default engine runs entirely locally with no data leaving the server, an optional cloud LLM engine would need paid/no-training terms; 7 volumes, page counts, formats -> one invoice per file, up to 5 pages, 10 MB, PDF/PNG/JPG; 8 is false "safe" or false "check this" costlier -> bias to AMBER, GREEN rare. Also list policy assumptions: 14-day window, 180-day stale limit, ±0.02 tolerance, PO threshold currency. Leave `<!-- USER: add any answers received -->` under the questions section.
docs/DECISIONS.md: every deviation from brief/challenge and every bug found, with evidence (first entry: switch from Gemini-first to local-first, key-free, because the user has no API key). docs/DEMO_SCRIPT.md: ordered outline for a 3–5 minute video: problem -> clean invoice GREEN -> duplicates RED (re-typed) then consecutive number GREEN -> messy photo/math error AMBER -> edit, re-validate, approve with audit -> pytest and eval output -> known limits.

=== SCOPE AND ORDER ===
CORE: local extractor + rules engine + verdicts; parsers; duplicate engine + pytest; split-screen review UI with inline edit, re-validate, approve/reject; core test invoices + eval.py + VERIFICATION_LOG; README, Q&A, DECISIONS. STRONG: grounding; per-session ledgers; extraction cache + recorded samples; ack tick-boxes; full audit record; strong-set invoices; optional Gemini engine behind the interface (mock-tested). STRETCH (unbuilt => 'next steps'): second-read agreement for GREEN on scans; supervisor modal; CSV export; keep-alive pinger.
Order: research (RapidOCR install + smoke test on this machine, PyMuPDF API) -> skeleton/config -> parsers + duplicates + validation + tests -> local extractor + test-invoice generator -> DB/sessions/app/UI -> eval + docs -> deployment config -> final self-review. Repo layout: app.py, config.py, requirements.txt, requirements-dev.txt, requirements-gemini.txt (optional), render.yaml, .env.example (EXTRACTION_ENGINE=local, GEMINI_API_KEY, GEMINI_MODEL, SECRET_KEY, DAILY_LIVE_CAP, SESSION_LIVE_CAP, PO_THRESHOLD, STALE_DAYS), .gitignore (.env, .venv, venv, __pycache__, *.db, uploads/), services/ (schemas.py, parsers.py, duplicate_service.py, validation_service.py, document_service.py, extractors/{__init__,base,local_extractor,gemini_extractor}.py), database/db.py, templates/ (base, index, review), static/, test_invoices/, tools/, eval.py, tests/, docs/. Use the project .venv for installs.
Review loops: reviewer is always last and gates on a real pytest run and (for the app loop) really exercising the Flask app via test client or a short-lived server: upload fallback, sample replay, duplicate catch on 2nd click, /api/validate, approve, export. Final step: re-read this brief and the challenge, run pytest and the app, grep for secrets, check README headings exactly, ensure no timelines/hour estimates anywhere, write docs/final-report.md. Final message must be short: what was built, exact commands to run locally and deploy, what could NOT be verified (live Gemini engine; real phone photos), and the `<!-- USER: ... -->` items the user must fill in. No marketing language.

User's original message (authoritative): "I am really sorry to say i really don't have any gemini api key i just said the idea is given by gemini i need to use only the free apis thats it. and also in the project i thing in the challenge their is no any llm's usage i think so. can you make it one more time please"
