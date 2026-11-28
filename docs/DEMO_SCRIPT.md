# Demo script (3 to 5 minutes)

Record the live app (<!-- USER: add live URL --> or `python app.py` locally). Start with "Reset my demo session" so the ledger holds only the three seeded invoices.

1. **The problem.** One sentence: an invoice was paid twice, so the clerk needs to know what is safe to approve and what needs a human look. Say that an extractor only reads and plain Python rules decide the verdict.
2. **Clean invoice, GREEN.** Click "Clean invoice" (or upload `test_invoices/01_clean_digital.pdf`). Show the page on the left, the fields on the right, the "Verified in PDF text layer" badges, the GREEN banner. Say GREEN is rare by design.
3. **Duplicates, RED.** Click "Clean invoice" a second time: RED, same file. Click "Duplicate (re-typed)": vendor "Apex Road Works Ltd" with the seeded INV-8841, RED. Show that the Approve button is disabled and a supervisor override note is needed (simulated, unauthenticated).
4. **Consecutive number, GREEN.** Upload `test_invoices/04_consecutive.pdf` (INV-8842, different amount). It is GREEN: similar numbers alone do not trigger a flag.
5. **Messy cases, AMBER.** Click "Math error (EU format)": lines do not sum to the subtotal, the issue sits next to the exact field. Click "Messy phone photo" (or upload `06_phone_photo.jpg`): real OCR, "Not text-verifiable", AMBER. Say that 06 is a synthetic placeholder. <!-- USER: swap in a real phone photo if you have one -->
6. **Edit, re-validate, approve.** On an AMBER invoice, edit a field and watch the banner update. Tick the acknowledgement for each remaining flag, enter a reviewer name, approve, and export the JSON. Show the audit fields: untouched extractor output, final values, edit diff, validation snapshot.
7. **Evidence.** In a terminal run `.venv\Scripts\python.exe -m pytest -q` and `.venv\Scripts\python.exe eval.py --runs 3 --no-cache`. Point at the verdict match column and the identical-across-runs column. Show `docs/VERIFICATION_LOG.md` and what the tool got wrong (blurred VAT on 06, competing totals on 09).
8. **Known limits and AI use.** Read the Known limits list: simulated override, scans capped at AMBER, adversarial text risk, free-host sleep, synthetic data only, local grounding not independent. State that the AI in the product is the neural OCR, no LLM or API key is needed, and say how you used AI tools. <!-- USER: add your own account of AI tool use -->
