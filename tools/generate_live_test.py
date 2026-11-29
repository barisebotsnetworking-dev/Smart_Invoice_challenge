"""Live test pack: 7 scenarios, each as PDF, PNG and JPG, with an answer sheet.

Usage: python tools/generate_live_test.py [--today YYYY-MM-DD] [--out live_test]

The PNG and JPG are rendered from the PDF page, so all three print the same values. PNG is a clean scan.
JPG is a mild phone-style copy (about 1.5 degree tilt, light blur, JPEG quality 80). All data is synthetic.
Reuses the drawing helpers of tools/generate_test_invoices.py without changing that file.
"""
import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

from PIL import ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))
from generate_test_invoices import _write_expected, fmt, make_pdf, pick_date, render_png  # noqa: E402

DPI = 170
FORMATS = ("pdf", "png", "jpg")


def scenarios(today: date) -> list:
    def totals(sub, vat, total):
        t = [("Subtotal", sub)]
        if vat:
            t.append(("VAT 20%", vat))
        t.append(("Total Due GBP", total))
        return t

    def sc(key, k, vendor, addr, tax, inv_no, lines, sub, vat, total, po, title="INVOICE", verdict_pdf="GREEN",
           codes=(), cat="invoice", why="", due_days=30, due=True):
        d = pick_date(today, k)
        return dict(key=key, vendor=vendor, address=addr, tax_id=tax, title=title, inv_no=inv_no,
                    date=fmt(d, "mon"), due=fmt(d + timedelta(days=due_days), "mon") if due else None, po=po,
                    lines=lines, totals=totals(sub, vat, total), d=d, due_iso=(d + timedelta(days=due_days)).isoformat()
                    if due else None, verdict_pdf=verdict_pdf, codes=list(codes), cat=cat, why=why)

    return [
        sc("L1", 12, "Thornbury Highways Supplies Ltd", ["Unit 3, Depot Way", "Thornbury TB5 2QD"], "GB 318 4420 66",
           "INV-60417", [("Grit salt, 25kg bag", "40", "6.50", "260.00"),
                         ("Hi-vis jacket, class 3", "12", "14.75", "177.00")],
           "437.00", "87.40", "524.40", "PO-8123", why="Clean, balanced, PO present, VAT line."),
        sc("L2", 9, "Marlow Cleaning Products Ltd", ["18 Tannery Row", "Marlow MR2 6HF"], "GB 472 9035 18",
           "MCP-2209", [("Bin liners, roll of 100", "30", "8.20", "246.00"),
                        ("Hand sanitiser 5L", "6", "21.50", "129.00")],
           "375.00", None, "375.00", "PO-8140", why="Clean, balanced, PO present, no VAT, no discount."),
        sc("L3", 8, "Apex Roadworks Ltd.", ["14 Quarry Road", "Northvale NV2 4TT"], "GB 123 4567 89",
           "INV-8841", [("Road resurfacing, Unit 4", "1", "800.00", "800.00"),
                        ("Traffic management", "1", "340.00", "340.00")],
           "1,140.00", "228.00", "1,368.00", "PO-2210", verdict_pdf="RED", codes=["DUPLICATE_CONFIRMED"],
           why="Re-typed copy of seeded paid invoice INV-8841 (same VAT number, vendor spelled with a full stop)."),
        sc("L4", 6, "Ashdown Groundworks Ltd", ["Plot 9, Quarry Park", "Ashdown AD3 1ZT"], "GB 604 1187 52",
           "AG-3318", [("Kerb replacement, per metre", "4", "95.00", "380.00"),
                       ("Drain cover, cast iron", "3", "60.00", "180.00")],
           "600.00", "120.00", "720.00", "PO-8155", verdict_pdf="AMBER", codes=["LINE_SUM_VS_SUBTOTAL"],
           why="Lines add up to 560.00 but the subtotal prints 600.00."),
        sc("L5", 5, "Fenwick Play Equipment Ltd", ["7 Meadow Close", "Fenwick FW8 4PL"], "GB 215 7743 90",
           "FPE-1042", [("Playground surface repair", "1", "450.00", "450.00"),
                        ("Safety signage", "4", "50.00", "200.00")],
           "650.00", None, "650.00", None, verdict_pdf="AMBER", codes=["PO_MISSING"],
           why="Total 650.00 is above 500.00 and there is no PO number."),
        sc("L6", 4, "Kingsley Fleet Parts Ltd", ["Unit 12, Bridge Park", "Kingsley KG1 9RA"], "GB 533 2076 41",
           "CN-5530", [("Brake pads, returned", "2", "85.00", "170.00"),
                       ("Wiper blades, returned", "1", "60.00", "60.00")],
           "230.00", "46.00", "276.00", "PO-8101", title="CREDIT NOTE", verdict_pdf="AMBER", codes=["CREDIT_NOTE"],
           cat="credit_note", why="Document is a credit note."),
        sc("L7", 3, "Wexford Waste Services Ltd", ["Depot Road", "Wexford WX2 5NB"], None, "STM-0317",
           [("Bin collections, October", "1", "1,420.00", "1,420.00"),
            ("Bulky waste uplift", "1", "385.00", "385.00")],
           "1,805.00", None, "1,805.00", None, title="STATEMENT OF ACCOUNT", verdict_pdf="RED",
           codes=["NOT_AN_INVOICE"], cat="statement_or_other", due=False, why="Supplier statement, not an invoice."),
    ]


def money(s):
    return s.replace(",", "") if s else None


def build(today: date, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    items = []
    for s in scenarios(today):
        s["customer_vat"] = s["key"] != "L7"
        pdf, _ = make_pdf(s)
        vat = next((a for l, a in s["totals"] if l.startswith("VAT")), None)
        for fmt_ in FORMATS:
            fname = f"{s['key']}.{fmt_}"
            path = out / fname
            if fmt_ == "pdf":
                path.write_bytes(pdf)
            elif fmt_ == "png":
                render_png(pdf, DPI).save(path, format="PNG")
            else:
                im = render_png(pdf, DPI).filter(ImageFilter.GaussianBlur(0.6))
                im = im.rotate(1.5, resample=3, expand=True, fillcolor=(236, 236, 232))
                im.save(path, format="JPEG", quality=80)
            image = fmt_ != "pdf"
            verdict = "AMBER" if image and s["verdict_pdf"] == "GREEN" else s["verdict_pdf"]
            codes = list(s["codes"]) + (["NOT_TEXT_VERIFIABLE"] if image else [])
            exp = dict(
                verdict=verdict, codes=codes, doc_category=s["cat"], vendor_name=s["vendor"],
                vendor_tax_id=s["tax_id"], invoice_number=s["inv_no"], po_number=s["po"],
                invoice_date=s["d"].isoformat(), due_date=s["due_iso"], currency="GBP",
                subtotal=money(next(a for l, a in s["totals"] if l == "Subtotal")), tax_amount=money(vat),
                discount_amount=None, total_amount=money(s["totals"][-1][1]), line_items=s["lines"],
                notes=s["why"] + (" Scan or photo of the PDF: the app caps images at AMBER." if image else ""))
            ident = f"{s['key']}_{fmt_}"
            _write_expected(out, ident, fname, "synthetic_scan" if image else "digital", exp, [], today)
            items.append(dict(id=ident, file=fname, expected=f"{ident}.expected.json", prior=[],
                              source="synthetic_scan" if image else "digital"))
    (out / "manifest.json").write_text(
        json.dumps({"generated_on": today.isoformat(), "invoices": items}, indent=2), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--today", default=date.today().isoformat())
    ap.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "live_test"))
    a = ap.parse_args()
    build(date.fromisoformat(a.today), Path(a.out))
    print(f"generated into {a.out} (today={a.today})")


if __name__ == "__main__":
    main()
