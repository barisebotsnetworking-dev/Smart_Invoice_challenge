"""Reproducible synthetic test invoices (reportlab PDFs, Pillow-degraded images) with expected results.

Usage: python tools/generate_test_invoices.py [--today YYYY-MM-DD] [--out test_invoices]

All data is synthetic. PDF bytes are stable (reportlab invariant mode), so 02b equals 01 byte for byte.
Files 06 and 07 are synthetic placeholders: images rendered from a PDF page and degraded with Pillow.
Replace them with real phone photos before the final verification run.
"""
import argparse
import io
import json
import random
import shutil
from datetime import date, timedelta
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw, ImageFilter
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

W, H = A4
CUSTOMER = ["City of Northvale Council", "Accounts Payable, Civic Centre", "Northvale NV1 1AA"]
CUSTOMER_VAT = "Customer VAT No: GB 999 8888 77"


def fmt(d: date, style: str) -> str:
    if style == "mon":
        return d.strftime("%d %b %Y")
    if style == "dot":
        return d.strftime("%d.%m.%Y")
    if style == "slash":
        return d.strftime("%d/%m/%Y")
    return d.isoformat()


def draw_invoice(c: canvas.Canvas, s: dict) -> dict:
    """Draw one invoice page. Returns bounding boxes (points, y from top) of figures that get degraded later."""
    pos = {}

    def text(x, ytop, t, size=10, bold=False, right=False):
        c.setFont("Helvetica-Bold" if bold else "Helvetica", size)
        (c.drawRightString if right else c.drawString)(x, H - ytop, t)
        w = c.stringWidth(t, "Helvetica-Bold" if bold else "Helvetica", size)
        return (x - w if right else x, ytop - size, x if right else x + w, ytop + 2)

    text(40, 60, s["vendor"], 16, True)
    for i, a in enumerate(s.get("address", [])):
        text(40, 78 + 12 * i, a, 9)
    if s.get("tax_id"):
        text(40, 78 + 12 * len(s.get("address", [])), f"{s.get('tax_label', 'VAT No')}: {s['tax_id']}", 9)
    text(40, 150, s["title"], 22, True)

    y = 190
    text(40, y, f"Invoice No: {s['inv_no']}")
    text(40, y + 16, f"Invoice Date: {s['date']}")
    if s.get("due"):
        text(40, y + 32, f"Due Date: {s['due']}")
    if s.get("po"):
        text(40, y + 48, f"PO Number: {s['po']}")
    text(340, y, "Bill To:", 10, True)
    for i, ln in enumerate(CUSTOMER):
        text(340, y + 16 * (i + 1), ln)
    if s.get("customer_vat", True):
        text(340, y + 16 * (len(CUSTOMER) + 1), CUSTOMER_VAT)

    th = 290
    for label, x, right in (("Description", 40, False), ("Qty", 330, True), ("Unit Price", 430, True),
                            ("Amount", 540, True)):
        text(x, th, label, 10, True, right)
    ry = th + 22
    for desc, q, p, t in s["lines"]:
        text(40, ry, desc)
        text(330, ry, q, right=True)
        text(430, ry, p, right=True)
        pos[f"line:{desc}"] = text(540, ry, t, right=True)
        ry += 18
    ry += 14
    for label, amt in s["totals"]:
        bold = label.lower().startswith("total due") or label.lower().startswith("amount due")
        text(360, ry, label, 10, bold)
        pos[label] = text(540, ry, amt, 10, bold, right=True)
        ry += 16
    foot = 700
    for i, f in enumerate(s.get("footer", ["Payment terms: 30 days from invoice date.",
                                           "Bank: Sort code 20-45-67  Account 12345678"])):
        text(40, foot + 12 * i, f, 9)
    return pos


def make_pdf(spec: dict) -> tuple:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, invariant=1)
    c.setTitle(spec["inv_no"])
    pos = draw_invoice(c, spec)
    c.showPage()
    c.save()
    return buf.getvalue(), pos


def render_png(pdf: bytes, dpi: int) -> Image.Image:
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    pix = doc[0].get_pixmap(dpi=dpi, alpha=False)
    im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    doc.close()
    return im


def box_px(box, dpi, pad=3):
    k = dpi / 72.0
    return tuple(int(v * k) + (-pad if i < 2 else pad) for i, v in enumerate(box))


def degrade_photo(pdf: bytes, pos: dict, blur_key: str, out: Path):
    """06: tilted, blurred phone-photo look, heavier blur on one figure, JPEG q55 at 120 dpi."""
    dpi = 120
    im = render_png(pdf, dpi)
    region = box_px(pos[blur_key], dpi)
    crop = im.crop(region).filter(ImageFilter.GaussianBlur(2.6))
    im.paste(crop, region[:2])
    im = im.filter(ImageFilter.GaussianBlur(0.7))
    im = im.rotate(3, resample=Image.BICUBIC, expand=True, fillcolor=(235, 235, 232))
    im.save(out, format="JPEG", quality=55)


def degrade_handwritten(pdf: bytes, pos: dict, key: str, out: Path):
    """07: PNG with jittered hand-drawn strokes beside the total, light rotation and noise."""
    rnd = random.Random(1234)
    dpi = 150
    im = render_png(pdf, dpi)
    d = ImageDraw.Draw(im)
    x0, y0, x1, y1 = box_px(pos[key], dpi)
    sx, sy = x0 - 470, y0 - 6
    for _ in range(5):  # a scribbled "-50" style note, as jittered strokes
        px, py = sx + rnd.randint(0, 60), sy + rnd.randint(0, 18)
        pts = [(px, py)]
        for _ in range(6):
            px += rnd.randint(8, 22)
            py += rnd.randint(-10, 10)
            pts.append((px, py))
        d.line(pts, fill=(25, 40, 120), width=3)
    im = im.rotate(-1.5, resample=Image.BICUBIC, expand=True, fillcolor=(250, 250, 250))
    px = im.load()
    for _ in range(4000):
        x, y = rnd.randrange(im.width), rnd.randrange(im.height)
        v = rnd.randint(150, 220)
        px[x, y] = (v, v, v)
    im.save(out, format="PNG")


def pick_date(today: date, k: int, pred=None) -> date:
    d = today - timedelta(days=k)
    while pred and not pred(d):
        d -= timedelta(days=1)
    return d


def build(today: date, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    items = []  # manifest

    def totals_gbp(sub, vat, total):
        t = [("Subtotal", sub)]
        if vat:
            t.append(("VAT 20%", vat))
        t.append(("Total Due GBP", total))
        return t

    d01 = pick_date(today, 10)
    specs = {}
    specs["01"] = dict(
        file="01_clean_digital.pdf", vendor="Brightwater Stationery Ltd",
        address=["Unit 7, Mill Lane Trading Estate", "Leeds LS11 5AB"], tax_id="GB 246 8101 35", title="INVOICE",
        inv_no="INV-5001", date=fmt(d01, "mon"), due=fmt(d01 + timedelta(days=30), "mon"), po="PO-4471",
        lines=[("A4 Copier Paper, 80gsm (box of 5)", "20", "18.00", "360.00"),
               ("Ring Binder A4, 4D (pack of 10)", "100", "9.00", "900.00")],
        totals=totals_gbp("1,260.00", None, "1,260.00"),
        exp=dict(verdict="GREEN", codes=[], vendor_name="Brightwater Stationery Ltd", vendor_tax_id="GB 246 8101 35",
                 invoice_number="INV-5001", po_number="PO-4471", invoice_date=d01.isoformat(),
                 due_date=(d01 + timedelta(days=30)).isoformat(), currency="GBP", subtotal="1260.00",
                 tax_amount=None, discount_amount=None, total_amount="1260.00",
                 line_items=[("A4 Copier Paper, 80gsm (box of 5)", "20", "18.00", "360.00"),
                             ("Ring Binder A4, 4D (pack of 10)", "100", "9.00", "900.00")],
                 notes="Clean digital PDF, valid PO, balanced, no VAT line, no discount. Must reach GREEN."))

    def apex(key, file, vendor, inv_no, k, lines, sub, vat, total, po, verdict, codes, notes, prior=(), date_style="mon"):
        d = pick_date(today, k)
        specs[key] = dict(
            file=file, vendor=vendor, address=["14 Quarry Road", "Northvale NV2 4TT"], tax_id="GB 123 4567 89",
            title="INVOICE", inv_no=inv_no, date=fmt(d, date_style), due=fmt(d + timedelta(days=30), date_style),
            po=po, lines=lines, totals=totals_gbp(sub, vat, total), prior=list(prior),
            exp=dict(verdict=verdict, codes=codes, vendor_name=vendor, vendor_tax_id="GB 123 4567 89",
                     invoice_number=inv_no, po_number=po, invoice_date=d.isoformat(),
                     due_date=(d + timedelta(days=30)).isoformat(), currency="GBP",
                     subtotal=sub.replace(",", ""), tax_amount=vat.replace(",", "") if vat else None,
                     discount_amount=None, total_amount=total.replace(",", ""), line_items=lines, notes=notes))

    apex_lines = [("Road resurfacing, Unit 4", "1", "800.00", "800.00"), ("Traffic management", "1", "340.00", "340.00")]
    apex("02a", "02a_duplicate_retyped.pdf", "Apex Road Works Ltd", "INV-8841", 20, apex_lines, "1,140.00", "228.00",
         "1,368.00", "PO-2210", "RED", ["DUPLICATE_CONFIRMED"],
         "Re-typed copy of seeded INV-8841 (vendor spelled 'Road Works'). Must be RED.")
    apex("03", "03_lookalike.pdf", "Apex Roadworks Ltd", "INV-884I", 18, apex_lines, "1,140.00", "228.00", "1,368.00",
         "PO-2210", "RED", ["DUPLICATE_CONFIRMED"], "Look-alike number INV-884I (letter I for digit 1) of seeded INV-8841.")
    apex("04", "04_consecutive.pdf", "Apex Roadworks Ltd", "INV-8842", 7,
         [("Gully cleaning, Zone B", "4", "120.00", "480.00"), ("Signage replacement", "2", "140.00", "280.00")],
         "760.00", "152.00", "912.00", "PO-2214", "GREEN", [],
         "Consecutive number, different amount: false-positive guard, must be GREEN.")

    d05 = pick_date(today, 10, lambda d: d.day >= 13)
    eu_lines = [("Beton C25/30, Lieferung", "2", "250,00", "500,00"), ("Bewehrungsstahl B500B", "1", "540,00", "540,00")]
    specs["05"] = dict(
        file="05_eu_format.pdf", vendor="Kessler Bauservice GmbH", address=["Industriestrasse 12", "70173 Stuttgart"],
        tax_id="DE 811 234 567", title="INVOICE", inv_no="INV-2231", date=fmt(d05, "dot"),
        due=fmt(d05 + timedelta(days=30), "dot"), po="PO-7788", lines=eu_lines,
        totals=[("Subtotal", "1.140,00"), ("Total Due EUR", "1.140,00")],
        exp=dict(verdict="AMBER", codes=["LINE_SUM_VS_SUBTOTAL"], vendor_name="Kessler Bauservice GmbH",
                 vendor_tax_id="DE 811 234 567", invoice_number="INV-2231", po_number="PO-7788",
                 invoice_date=d05.isoformat(), due_date=(d05 + timedelta(days=30)).isoformat(), currency="EUR",
                 subtotal="1140.00", tax_amount=None, discount_amount=None, total_amount="1140.00",
                 line_items=[("Beton C25/30, Lieferung", "2", "250.00", "500.00"),
                             ("Bewehrungsstahl B500B", "1", "540.00", "540.00")],
                 notes="European number format; lines sum to 1.040,00 but subtotal and total print 1.140,00."))

    d06 = pick_date(today, 9)
    specs["06"] = dict(
        file="06_phone_photo.jpg", vendor="Harlow Plumbing Supplies Ltd", address=["3 Canal Wharf", "Harlow HX3 9PQ"],
        tax_id=None, title="INVOICE", inv_no="INV-3307", date=fmt(d06, "mon"), due=fmt(d06 + timedelta(days=30), "mon"),
        po="PO-5120", lines=[("Copper pipe 15mm, 3m length", "12", "14.50", "174.00"),
                             ("Compression fittings (box 50)", "3", "22.00", "66.00")],
        totals=totals_gbp("240.00", "48.00", "288.00"), image="photo",
        exp=dict(verdict="AMBER", codes=["NOT_TEXT_VERIFIABLE"], vendor_name="Harlow Plumbing Supplies Ltd",
                 vendor_tax_id=None, invoice_number="INV-3307", po_number="PO-5120", invoice_date=d06.isoformat(),
                 due_date=(d06 + timedelta(days=30)).isoformat(), currency="GBP", subtotal="240.00",
                 tax_amount="48.00", discount_amount=None, total_amount="288.00",
                 line_items=[("Copper pipe 15mm, 3m length", "12", "14.50", "174.00"),
                             ("Compression fittings (box 50)", "3", "22.00", "66.00")],
                 notes="SYNTHETIC placeholder photo: PDF page rasterised, tilted 3 degrees, blurred (VAT figure "
                       "blurred more), JPEG q55. Replace with a real phone photo."))

    d07 = pick_date(today, 6)
    specs["07"] = dict(
        file="07_handwritten.png", vendor="Delta Heating Services Ltd", address=["22 Foundry Lane", "Delta DL4 7RT"],
        tax_id=None, title="INVOICE", inv_no="INV-6120", date=fmt(d07, "mon"), due=fmt(d07 + timedelta(days=14), "mon"),
        po=None, customer_vat=False,
        lines=[("Emergency callout", "1", "300.00", "300.00"), ("Boiler pump unit", "2", "250.00", "500.00")],
        totals=[("Subtotal", "800.00"), ("Total Due GBP", "800.00")], image="handwritten",
        exp=dict(verdict="AMBER", codes=["NOT_TEXT_VERIFIABLE", "PO_MISSING"], vendor_name="Delta Heating Services Ltd",
                 vendor_tax_id=None, invoice_number="INV-6120", po_number=None, invoice_date=d07.isoformat(),
                 due_date=(d07 + timedelta(days=14)).isoformat(), currency="GBP", subtotal="800.00",
                 tax_amount=None, discount_amount=None, total_amount="800.00",
                 line_items=[("Emergency callout", "1", "300.00", "300.00"), ("Boiler pump unit", "2", "250.00", "500.00")],
                 has_handwritten_notes=True,
                 notes="SYNTHETIC placeholder: jittered hand-drawn strokes beside the total as a discount note. "
                       "Handwriting is never detected automatically (known limit). Replace with a real photo."))

    d09 = pick_date(today, 9)
    specs["09"] = dict(
        file="09_competing_totals.pdf", vendor="Pennine Haulage Ltd", address=["Yard 3, Moorside Road", "Halifax HX1 2YY"],
        tax_id="GB 655 3190 28", title="INVOICE", inv_no="INV-9034", date=fmt(d09, "mon"),
        due=fmt(d09 + timedelta(days=30), "mon"), po="PO-3390",
        lines=[("Skip hire, 8 yard", "4", "140.00", "560.00"), ("Waste disposal", "3", "120.00", "360.00")],
        totals=[("Subtotal", "920.00"), ("VAT 20%", "184.00"), ("Invoice total", "1,104.00"),
                ("Balance brought forward", "2,310.00"), ("Amount due", "3,414.00")],
        exp=dict(verdict="AMBER", codes=["TOTAL_COMPETING", "TOTAL_MISMATCH"], vendor_name="Pennine Haulage Ltd",
                 vendor_tax_id="GB 655 3190 28", invoice_number="INV-9034", po_number="PO-3390",
                 invoice_date=d09.isoformat(), due_date=(d09 + timedelta(days=30)).isoformat(), currency=None,
                 subtotal="920.00", tax_amount="184.00", discount_amount=None, total_amount="1104.00",
                 line_items=[("Skip hire, 8 yard", "4", "140.00", "560.00"), ("Waste disposal", "3", "120.00", "360.00")],
                 known_hard=True,
                 notes="Built to break the tool: 'Amount due' 3,414.00 = invoice total 1,104.00 + balance brought "
                       "forward 2,310.00. The parser keeps 'Amount due', flags it, and gets total_amount wrong versus "
                       "this expected value (documented real error)."))

    specs["08a"] = dict(
        file="08a_statement.pdf", vendor="Meridian Utilities Ltd", address=["Meridian House", "Eastbridge EB1 3CD"],
        tax_id=None, title="Statement of Account", inv_no="STM-0042", date=fmt(pick_date(today, 5), "mon"), due=None,
        po=None, customer_vat=False,
        lines=[("Water charges, quarter 3", "1", "1,240.00", "1,240.00"), ("Sewerage charges", "1", "880.00", "880.00")],
        totals=[("Subtotal", "2,120.00"), ("Amount due", "2,120.00")],
        exp=dict(verdict="RED", codes=["NOT_AN_INVOICE"], vendor_name="Meridian Utilities Ltd", vendor_tax_id=None,
                 invoice_number="STM-0042", po_number=None, invoice_date=pick_date(today, 5).isoformat(),
                 due_date=None, currency=None, subtotal="2120.00", tax_amount=None, discount_amount=None,
                 total_amount="2120.00", line_items=[("Water charges, quarter 3", "1", "1,240.00", "1,240.00"),
                                                     ("Sewerage charges", "1", "880.00", "880.00")],
                 doc_category="statement_or_other", notes="Supplier statement, not an invoice: RED."))

    d08b = pick_date(today, 5, lambda d: d.day <= 12 and d.month <= 12 and d.day != d.month)
    specs["08b"] = dict(
        file="08b_ambiguous_date.pdf", vendor="Calder Valley Joinery Ltd", address=["9 Weir Street", "Calder CV2 8LM"],
        tax_id="GB 402 1177 05", title="INVOICE", inv_no="INV-7050", date=fmt(d08b, "slash"), due=None, po="PO-6001",
        lines=[("Oak door set, fitted", "4", "125.00", "500.00"), ("Skirting board, 3m", "20", "7.00", "140.00")],
        totals=[("Subtotal", "640.00"), ("Total Due GBP", "640.00")],
        exp=dict(verdict="AMBER", codes=["DATE_AMBIGUOUS"], vendor_name="Calder Valley Joinery Ltd",
                 vendor_tax_id="GB 402 1177 05", invoice_number="INV-7050", po_number="PO-6001",
                 invoice_date=None, due_date=None, currency="GBP", subtotal="640.00", tax_amount=None,
                 discount_amount=None, total_amount="640.00",
                 line_items=[("Oak door set, fitted", "4", "125.00", "500.00"), ("Skirting board, 3m", "20", "7.00", "140.00")],
                 notes=f"Date printed {fmt(d08b, 'slash')}: day and month both <= 12 and different, so ambiguous."))

    order = ["01", "02a", "02b", "03", "04", "05", "06", "07", "08a", "08b", "09"]
    for key in order:
        if key == "02b":
            src = out / specs["01"]["file"]
            f02b = "02b_same_file.pdf"
            shutil.copyfile(src, out / f02b)
            exp = dict(specs["01"]["exp"], verdict="RED", codes=["DUPLICATE_CONFIRMED"],
                       notes="Byte-identical re-upload of 01 (same file hash). Must be RED.")
            _write_expected(out, key, f02b, "digital", exp, ["01"], today)
            items.append(dict(id=key, file=f02b, expected=out / f"{key}.expected.json", prior=["01"], source="digital"))
            continue
        s = specs[key]
        f = out / s["file"]
        pdf, pos = make_pdf(s)
        if s.get("image") == "photo":
            degrade_photo(pdf, pos, "VAT 20%", f)
            source = "synthetic_scan"
        elif s.get("image") == "handwritten":
            degrade_handwritten(pdf, pos, "Total Due GBP", f)
            source = "synthetic_scan"
        else:
            f.write_bytes(pdf)
            source = "digital"
        _write_expected(out, key, s["file"], source, s["exp"], s.get("prior", []), today)
        items.append(dict(id=key, file=s["file"], expected=out / f"{key}.expected.json", prior=s.get("prior", []),
                          source=source))
    manifest = {"generated_on": today.isoformat(),
                "invoices": [dict(id=i["id"], file=i["file"], expected=Path(i["expected"]).name, prior=i["prior"],
                                  source=i["source"]) for i in items]}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")


def _write_expected(out: Path, key: str, file: str, source: str, e: dict, prior, today: date):
    doc = {
        "id": key, "file": file, "source": source,
        "document_category": e.get("doc_category", "invoice"),
        "fields": {k: e.get(k) for k in ("vendor_name", "vendor_tax_id", "invoice_number", "po_number", "invoice_date",
                                          "due_date", "currency", "subtotal", "tax_amount", "discount_amount",
                                          "total_amount")},
        "line_items": [dict(description=d, quantity=q, unit_price=_n(p), line_total=_n(t))
                       for d, q, p, t in e["line_items"]],
        "has_handwritten_notes": bool(e.get("has_handwritten_notes", False)),
        "verdict": e["verdict"], "expected_codes": e["codes"], "prior": list(prior),
        "known_hard": bool(e.get("known_hard", False)), "notes": e["notes"], "generated_on": today.isoformat(),
    }
    (out / f"{key}.expected.json").write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")


def _n(s: str) -> str:
    """Printed money -> dot-decimal string ('1.140,00' -> '1140.00', '1,260.00' -> '1260.00')."""
    s = s.strip()
    if "," in s and "." in s:
        dec = "," if s.rfind(",") > s.rfind(".") else "."
    elif "," in s and len(s.rsplit(",", 1)[1]) == 2:
        dec = ","
    else:
        dec = "." if "." in s else None
    if dec:
        ip, fp = s.rsplit(dec, 1)
        return ip.replace(",", "").replace(".", "") + "." + fp
    return s.replace(",", "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--today", default=date.today().isoformat())
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "test_invoices"))
    a = ap.parse_args()
    build(date.fromisoformat(a.today), Path(a.out))
    print(f"generated into {a.out} (today={a.today})")


if __name__ == "__main__":
    main()
