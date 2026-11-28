# Questions and assumptions

Questions I would ask the council, each with the assumption the tool makes until it gets an answer.

<!-- USER: add any answers received -->

| # | Question | Assumption in the tool |
|---|---|---|
| 1 | Which country, currency and tax regime do the invoices follow? | Currency is extracted from the document and never assumed. Tax is checked arithmetically only (subtotal + tax - discount = total). Numeric dates where day and month are both 12 or less and differ (`03/04/2026`) are ambiguous and go to AMBER. |
| 2 | Which payment or ERP system receives the data, and in what format? | No integration. The approved record can be exported as JSON. The tool never triggers payment. |
| 3 | What counts as a duplicate (re-issued invoices, recurring bills, credit notes)? | RED: the same file, or the same vendor and the same canonical invoice number (look-alike characters such as I/1 and leading zeros are normalised). AMBER: the same vendor and the same amount within 14 days with a different number, or a similar vendor name with the same number. Credit notes are AMBER. Rejected invoices do not block. Invoice-number similarity alone never flags. |
| 4 | Is there a PO threshold or an approved supplier list? | A PO number is required when the total exceeds 500.00 in the invoice's own currency (configurable `PO_THRESHOLD`). No supplier-list check. |
| 5 | Who approves what, and what must the audit trail hold? | A clerk approves after acknowledging every flagged issue. RED needs a supervisor override note, which is simulated and unauthenticated. Each approval stores the untouched extractor output, final values, the edit diff, the validation snapshot, engine id, reviewer name and timestamp. |
| 6 | May real invoices (bank details, sole traders' names) go to a cloud AI, and what is the retention? | The prototype uses synthetic data only. The default engine runs entirely on the server and sends nothing out. An optional cloud LLM engine would need terms that exclude training and set retention, agreed with the council first. |
| 7 | What are the volumes, page counts and formats? | One invoice per file, up to 5 pages and 10 MB, as PDF, PNG or JPG. Only the first 3 pages are OCR'd; pages not read are flagged. HEIC is not supported. |
| 8 | Which costs more: a false "safe" or a false "check this"? | A false "safe" (a duplicate paid). The tool leans to AMBER and GREEN is rare by design. |

## Policy assumptions (all configurable in `.env`, defaults shown)

- Duplicate window for same vendor and amount: 14 days.
- Stale invoice: older than 180 days (`STALE_DAYS`). A date more than 2 days in the future is flagged.
- Arithmetic tolerance: 0.02, rounded half up.
- PO threshold: 500.00 in the invoice's own currency (`PO_THRESHOLD`).
- A scan or photo with no text layer can never be GREEN.
- Handwritten notes are flagged only when the clerk ticks the checkbox; the tool does not detect handwriting.

## Demo-only simplifications

- Duplicate checks cover three seeded "already paid" invoices and the current visitor's own rows. A real deployment needs one global ledger across all clerks.
- Free hosting storage is ephemeral, so the database is reseeded on every boot.
