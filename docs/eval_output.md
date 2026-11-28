# Eval output

Engine: `local-rules-v1+rapidocr-1.4.4+s1200-t0.8-p3`. Runs per invoice: 3. 'Today' for the rules: 2026-11-28. Cache: none (`--no-cache` given).

| id | source | expected verdict | actual verdict | match | fields ok | line cells ok | identical across runs | avg s/run |
|---|---|---|---|---|---|---|---|---|
| 01 | digital | GREEN | GREEN | yes | 11/11 | 8/8 | yes | 0.0 |
| 02a | digital | RED | RED | yes | 11/11 | 8/8 | yes | 0.0 |
| 02b | digital | RED | RED | yes | 11/11 | 8/8 | yes | 0.0 |
| 03 | digital | RED | RED | yes | 11/11 | 8/8 | yes | 0.0 |
| 04 | digital | GREEN | GREEN | yes | 11/11 | 8/8 | yes | 0.0 |
| 05 | digital | AMBER | AMBER | yes | 11/11 | 8/8 | yes | 0.0 |
| 06 | synthetic_scan | AMBER | AMBER | yes | 10/11 | 6/8 | yes | 2.4 |
| 07 | synthetic_scan | AMBER | AMBER | yes | 11/11 | 7/8 | yes | 1.8 |
| 08a | digital | RED | RED | yes | 11/11 | 8/8 | yes | 0.0 |
| 08b | digital | AMBER | AMBER | yes | 11/11 | 8/8 | yes | 0.0 |
| 09 | digital | AMBER | AMBER | yes | 10/11 | 8/8 | yes | 0.0 |

Verdicts matching: 11/11. Identical across runs means the extracted values, verdict and issue ids were byte-equal in every run.

## Differences from expected

### 01 01_clean_digital.pdf (digital)
Issues raised: none. Expected codes missing: none.
All expected fields and line items matched.

### 02a 02a_duplicate_retyped.pdf (digital)
Issues raised: DUPLICATE_CONFIRMED:invoice_number. Expected codes missing: none.
All expected fields and line items matched.

### 02b 02b_same_file.pdf (digital)
Issues raised: DUPLICATE_CONFIRMED:invoice_number. Expected codes missing: none.
All expected fields and line items matched.

### 03 03_lookalike.pdf (digital)
Issues raised: DUPLICATE_CONFIRMED:invoice_number. Expected codes missing: none.
All expected fields and line items matched.

### 04 04_consecutive.pdf (digital)
Issues raised: none. Expected codes missing: none.
All expected fields and line items matched.

### 05 05_eu_format.pdf (digital)
Issues raised: LINE_SUM_VS_SUBTOTAL:subtotal. Expected codes missing: none.
All expected fields and line items matched.

### 06 06_phone_photo.jpg (synthetic_scan)
Issues raised: NOT_TEXT_VERIFIABLE:document, TOTAL_MISMATCH:total_amount. Expected codes missing: none.

| item | expected | got |
|---|---|---|
| tax_amount | 48.00 | None |
| line 0 description | Copper pipe 15mm, 3m length | Copperpipe15mm，3mlength |
| line 1 description | Compression fittings (box 50) | Compressionfittings(box50) |

### 07 07_handwritten.png (synthetic_scan)
Issues raised: NOT_TEXT_VERIFIABLE:document, PO_MISSING:po_number. Expected codes missing: none.

| item | expected | got |
|---|---|---|
| line 0 description | Emergency callout | Emergencycallout |

### 08a 08a_statement.pdf (digital)
Issues raised: NOT_AN_INVOICE:document, PO_MISSING:po_number. Expected codes missing: none.
All expected fields and line items matched.

### 08b 08b_ambiguous_date.pdf (digital)
Issues raised: DATE_AMBIGUOUS:invoice_date. Expected codes missing: none.
All expected fields and line items matched.

### 09 09_competing_totals.pdf (digital)
Issues raised: TOTAL_COMPETING:total_amount, TOTAL_MISMATCH:total_amount. Expected codes missing: none.

| item | expected | got |
|---|---|---|
| total_amount | 1104.00 | 3414.00 |

