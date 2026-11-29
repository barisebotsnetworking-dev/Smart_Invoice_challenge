# Live test pack: answer sheet

Seven scenarios, each as PDF, PNG and JPG (21 files). All data is made up. Dates are set against 2026-11-28
(`python tools/generate_live_test.py --today 2026-11-28`). Run the generator again with today's date if you
test much later, so the invoice dates are not stale.

The PNG and JPG are drawn from the same PDF page, so the printed values are identical. The PNG is a clean
scan. The JPG is tilted about 1.5 degrees, lightly blurred and saved at JPEG quality 80.

How to read the verdicts: the app never gives GREEN to a scan or photo, so L1 and L2 are AMBER as PNG/JPG
and carry the issue "Scan or photo: the values cannot be checked against a PDF text layer. A human must
check them." That line is also added to every other image result.

Upload each file in a fresh session (Reset first) or the app will match it against your own earlier upload.
L3 in a second format after the first would still be RED.

The bill-to on every invoice is City of Northvale Council. Currency is GBP.

## Scenarios

| | L1 | L2 | L3 |
|---|---|---|---|
| Title | INVOICE | INVOICE | INVOICE |
| Vendor | Thornbury Highways Supplies Ltd | Marlow Cleaning Products Ltd | Apex Roadworks Ltd. (full stop) |
| VAT No | GB 318 4420 66 | GB 472 9035 18 | GB 123 4567 89 |
| Invoice No | INV-60417 | MCP-2209 | INV-8841 |
| Invoice Date | 16 Nov 2026 | 19 Nov 2026 | 20 Nov 2026 |
| Due Date | 16 Dec 2026 | 19 Dec 2026 | 20 Dec 2026 |
| PO Number | PO-8123 | PO-8140 | PO-2210 |
| Subtotal | 437.00 | 375.00 | 1,140.00 |
| VAT | 87.40 | none | 228.00 |
| Total | 524.40 | 375.00 | 1,368.00 |

| | L4 | L5 | L6 | L7 |
|---|---|---|---|---|
| Title | INVOICE | INVOICE | CREDIT NOTE | STATEMENT OF ACCOUNT |
| Vendor | Ashdown Groundworks Ltd | Fenwick Play Equipment Ltd | Kingsley Fleet Parts Ltd | Wexford Waste Services Ltd |
| VAT No | GB 604 1187 52 | GB 215 7743 90 | GB 533 2076 41 | none printed |
| Invoice No | AG-3318 | FPE-1042 | CN-5530 | STM-0317 |
| Invoice Date | 22 Nov 2026 | 23 Nov 2026 | 24 Nov 2026 | 25 Nov 2026 |
| Due Date | 22 Dec 2026 | 23 Dec 2026 | 24 Dec 2026 | none printed |
| PO Number | PO-8155 | none printed | PO-8101 | none printed |
| Subtotal | 600.00 | 650.00 | 230.00 | 1,805.00 |
| VAT | 120.00 | none | 46.00 | none |
| Total | 720.00 | 650.00 | 276.00 | 1,805.00 |

## Line items (Description, Qty, Unit Price, Amount)

| Scenario | Description | Qty | Unit Price | Amount |
|---|---|---|---|---|
| L1 | Grit salt, 25kg bag | 40 | 6.50 | 260.00 |
| L1 | Hi-vis jacket, class 3 | 12 | 14.75 | 177.00 |
| L2 | Bin liners, roll of 100 | 30 | 8.20 | 246.00 |
| L2 | Hand sanitiser 5L | 6 | 21.50 | 129.00 |
| L3 | Road resurfacing, Unit 4 | 1 | 800.00 | 800.00 |
| L3 | Traffic management | 1 | 340.00 | 340.00 |
| L4 | Kerb replacement, per metre | 4 | 95.00 | 380.00 |
| L4 | Drain cover, cast iron | 3 | 60.00 | 180.00 |
| L5 | Playground surface repair | 1 | 450.00 | 450.00 |
| L5 | Safety signage | 4 | 50.00 | 200.00 |
| L6 | Brake pads, returned | 2 | 85.00 | 170.00 |
| L6 | Wiper blades, returned | 1 | 60.00 | 60.00 |
| L7 | Bin collections, October | 1 | 1,420.00 | 1,420.00 |
| L7 | Bulky waste uplift | 1 | 385.00 | 385.00 |

## Expected verdicts

Reasons are the texts the app shows (checked by uploading through the Flask test client).

| Scenario | PDF | PNG | JPG | Reason shown |
|---|---|---|---|---|
| L1 clean, PO, VAT | GREEN | AMBER | AMBER | PDF: no issues. Images: scan or photo, a human must check. |
| L2 clean, PO, no VAT | GREEN | AMBER | AMBER | Same as L1. |
| L3 duplicate of seeded INV-8841 | RED | RED | RED | "This invoice has already been entered: same vendor + canonical invoice number." |
| L4 arithmetic error | AMBER | AMBER | AMBER | "The lines add up to 560.00, but the subtotal says 600.00." |
| L5 over 500.00, no PO | AMBER | AMBER | AMBER | "No purchase order number, and the total is above 500.00 (invoice currency)." |
| L6 credit note | AMBER | AMBER | AMBER | PDF: "Credit note: not for standard payment." |
| L7 statement | RED | RED | RED | "This is not an invoice (STATEMENT OF ACCOUNT). Do not pay from it." Also PO_MISSING (amber, total above 500.00). |

## Result of the real run (eval.py --dir live_test, see docs/eval_live_test.md)

Verdicts matched 19 of 21. All 7 PDFs matched, including every reason.

### Known misses

- L7.png and L7.jpg: expected RED, the app gives AMBER. RapidOCR reads the title "STATEMENT OF ACCOUNT"
  correctly, but the app still treats the page as an invoice ("Unlabelled document"), so the NOT_AN_INVOICE
  issue is not raised. The only issues shown are the scan notice and the missing PO. The title is not picked
  up from OCR text. This looks like an app gap, not a bad test file.
- L6.png and L6.jpg: verdict AMBER as expected, but for the wrong reason. The "Credit note" issue is missing
  for the same cause (title read by OCR but not recognised). Only the scan notice shows.
- OCR drops spaces in some places, for example "Trafficmanagement", "Playground surfacerepair" and a VAT No
  read as "GB 318 442066" (L1.jpg) or "472903518" (L2.jpg). These are cosmetic here and do not change a
  verdict, but check the fields on screen before approving a scan.
- L7 line 2 quantity is not read from the images (printed as 1).
