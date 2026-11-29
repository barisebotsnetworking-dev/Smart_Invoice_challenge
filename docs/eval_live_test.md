# Eval output

Engine: `local-rules-v1+rapidocr-1.4.4+s1200-t0.8-p3`. Runs per invoice: 1. 'Today' for the rules: 2026-11-28. Cache: none (`--no-cache` given).

| id | source | expected verdict | actual verdict | match | fields ok | line cells ok | identical across runs | avg s/run |
|---|---|---|---|---|---|---|---|---|
| L1_pdf | digital | GREEN | GREEN | yes | 11/11 | 8/8 | yes | 0.1 |
| L1_png | synthetic_scan | AMBER | AMBER | yes | 11/11 | 8/8 | yes | 4.2 |
| L1_jpg | synthetic_scan | AMBER | AMBER | yes | 10/11 | 8/8 | yes | 4.3 |
| L2_pdf | digital | GREEN | GREEN | yes | 11/11 | 8/8 | yes | 0.0 |
| L2_png | synthetic_scan | AMBER | AMBER | yes | 11/11 | 8/8 | yes | 2.9 |
| L2_jpg | synthetic_scan | AMBER | AMBER | yes | 10/11 | 8/8 | yes | 3.5 |
| L3_pdf | digital | RED | RED | yes | 11/11 | 8/8 | yes | 0.0 |
| L3_png | synthetic_scan | RED | RED | yes | 11/11 | 8/8 | yes | 2.8 |
| L3_jpg | synthetic_scan | RED | RED | yes | 11/11 | 6/8 | yes | 2.6 |
| L4_pdf | digital | AMBER | AMBER | yes | 11/11 | 8/8 | yes | 0.0 |
| L4_png | synthetic_scan | AMBER | AMBER | yes | 11/11 | 7/8 | yes | 3.7 |
| L4_jpg | synthetic_scan | AMBER | AMBER | yes | 11/11 | 7/8 | yes | 3.5 |
| L5_pdf | digital | AMBER | AMBER | yes | 11/11 | 8/8 | yes | 0.0 |
| L5_png | synthetic_scan | AMBER | AMBER | yes | 11/11 | 8/8 | yes | 4.0 |
| L5_jpg | synthetic_scan | AMBER | AMBER | yes | 11/11 | 7/8 | yes | 3.3 |
| L6_pdf | digital | AMBER | AMBER | yes | 11/11 | 8/8 | yes | 0.0 |
| L6_png | synthetic_scan | AMBER | AMBER | yes | 11/11 | 7/8 | yes | 3.6 |
| L6_jpg | synthetic_scan | AMBER | AMBER | yes | 11/11 | 6/8 | yes | 4.1 |
| L7_pdf | digital | RED | RED | yes | 11/11 | 8/8 | yes | 0.0 |
| L7_png | synthetic_scan | RED | AMBER | NO | 11/11 | 6/8 | yes | 2.8 |
| L7_jpg | synthetic_scan | RED | AMBER | NO | 11/11 | 6/8 | yes | 3.5 |

Verdicts matching: 19/21. Identical across runs means the extracted values, verdict and issue ids were byte-equal in every run.

## Differences from expected

### L1_pdf L1.pdf (digital)
Issues raised: none. Expected codes missing: none.
All expected fields and line items matched.

### L1_png L1.png (synthetic_scan)
Issues raised: NOT_TEXT_VERIFIABLE:document. Expected codes missing: none.
All expected fields and line items matched.

### L1_jpg L1.jpg (synthetic_scan)
Issues raised: NOT_TEXT_VERIFIABLE:document. Expected codes missing: none.

| item | expected | got |
|---|---|---|
| vendor_tax_id | GB 318 4420 66 | GB 318 442066 |

### L2_pdf L2.pdf (digital)
Issues raised: none. Expected codes missing: none.
All expected fields and line items matched.

### L2_png L2.png (synthetic_scan)
Issues raised: NOT_TEXT_VERIFIABLE:document. Expected codes missing: none.
All expected fields and line items matched.

### L2_jpg L2.jpg (synthetic_scan)
Issues raised: NOT_TEXT_VERIFIABLE:document. Expected codes missing: none.

| item | expected | got |
|---|---|---|
| vendor_tax_id | GB 472 9035 18 | GB 472903518 |

### L3_pdf L3.pdf (digital)
Issues raised: DUPLICATE_CONFIRMED:invoice_number. Expected codes missing: none.
All expected fields and line items matched.

### L3_png L3.png (synthetic_scan)
Issues raised: DUPLICATE_CONFIRMED:invoice_number, NOT_TEXT_VERIFIABLE:document. Expected codes missing: none.
All expected fields and line items matched.

### L3_jpg L3.jpg (synthetic_scan)
Issues raised: DUPLICATE_CONFIRMED:invoice_number, NOT_TEXT_VERIFIABLE:document. Expected codes missing: none.

| item | expected | got |
|---|---|---|
| line 0 description | Road resurfacing, Unit 4 | Road resurfacing,Unit 4 |
| line 1 description | Traffic management | Trafficmanagement |

### L4_pdf L4.pdf (digital)
Issues raised: LINE_SUM_VS_SUBTOTAL:subtotal. Expected codes missing: none.
All expected fields and line items matched.

### L4_png L4.png (synthetic_scan)
Issues raised: LINE_SUM_VS_SUBTOTAL:subtotal, NOT_TEXT_VERIFIABLE:document. Expected codes missing: none.

| item | expected | got |
|---|---|---|
| line 0 description | Kerb replacement, per metre | Kerb replacement,permetre |

### L4_jpg L4.jpg (synthetic_scan)
Issues raised: LINE_SUM_VS_SUBTOTAL:subtotal, NOT_TEXT_VERIFIABLE:document. Expected codes missing: none.

| item | expected | got |
|---|---|---|
| line 0 description | Kerb replacement, per metre | Kerbreplacement,permetre |

### L5_pdf L5.pdf (digital)
Issues raised: PO_MISSING:po_number. Expected codes missing: none.
All expected fields and line items matched.

### L5_png L5.png (synthetic_scan)
Issues raised: NOT_TEXT_VERIFIABLE:document, PO_MISSING:po_number. Expected codes missing: none.
All expected fields and line items matched.

### L5_jpg L5.jpg (synthetic_scan)
Issues raised: NOT_TEXT_VERIFIABLE:document, PO_MISSING:po_number. Expected codes missing: none.

| item | expected | got |
|---|---|---|
| line 0 description | Playground surface repair | Playground surfacerepair |

### L6_pdf L6.pdf (digital)
Issues raised: CREDIT_NOTE:document. Expected codes missing: none.
All expected fields and line items matched.

### L6_png L6.png (synthetic_scan)
Issues raised: NOT_TEXT_VERIFIABLE:document. Expected codes missing: CREDIT_NOTE.

| item | expected | got |
|---|---|---|
| line 1 description | Wiper blades, returned | Wiper blades,returned |

### L6_jpg L6.jpg (synthetic_scan)
Issues raised: NOT_TEXT_VERIFIABLE:document. Expected codes missing: CREDIT_NOTE.

| item | expected | got |
|---|---|---|
| line 0 description | Brake pads, returned | Brake pads,returned |
| line 1 description | Wiper blades, returned | Wiperblades,returned |

### L7_pdf L7.pdf (digital)
Issues raised: NOT_AN_INVOICE:document, PO_MISSING:po_number. Expected codes missing: none.
All expected fields and line items matched.

### L7_png L7.png (synthetic_scan)
Issues raised: NOT_TEXT_VERIFIABLE:document, PO_MISSING:po_number. Expected codes missing: NOT_AN_INVOICE.

| item | expected | got |
|---|---|---|
| line 0 description | Bin collections, October | Bin collections,October |
| line 1 quantity | 1 | None |

### L7_jpg L7.jpg (synthetic_scan)
Issues raised: NOT_TEXT_VERIFIABLE:document, PO_MISSING:po_number. Expected codes missing: NOT_AN_INVOICE.

| item | expected | got |
|---|---|---|
| line 0 description | Bin collections, October | Bin collections,October |
| line 1 quantity | 1 | None |

