# Submission form answers (draft)

## Summary: the key points of your README

A council paid one invoice twice because staff retype invoices by hand and mistakes get through. I read the task as: show the clerk what is safe to approve and what needs a human look, and lean towards "check this", because a paid duplicate costs far more than a minute of checking.

I built SmartInvoice, a small Flask app. A clerk uploads a PDF, PNG or JPG. Digital PDFs are read from the text layer with a rule-based parser, and scans and photos are read with RapidOCR, a neural OCR model that runs on the server. There is no LLM, no API key, and no invoice data leaves the server. Plain Python rules then give RED (confirmed duplicate or not an invoice), AMBER (needs a look, with the exact field named) or GREEN (clean digital invoice, every check passed). The clerk can edit fields, the rules run again, and approve saves a full audit record.

I checked it with 200 pytest tests and 11 generated test invoices, several messy on purpose. eval.py ran each one 3 times: all 11 verdicts matched and every run gave the same result. The tool still misreads the total on the competing-totals invoice and misses a blurred VAT figure, but both end up AMBER.

Next I would test real phone photos and redacted council invoices, add one shared ledger with logins and real supervisor roles, and add a second reader for scans.

## Assumptions you made

- Nothing about the council was answered, so every rule below is my own assumption.
- Same vendor and same invoice number (after cleaning look-alike characters and leading zeros), or the same file, is a confirmed duplicate (RED).
- A similar vendor name with the same number, or the same vendor and amount within 14 days, is a possible duplicate (AMBER).
- A PO number is needed above 500.00 in the invoice's own currency.
- An invoice older than 180 days is stale. A date more than 2 days ahead is flagged.
- Arithmetic must match within 0.02, rounded half up.
- A date like 03/04/2026 is ambiguous and goes to AMBER. The tool never guesses day or month.
- Currency is read from the invoice and never assumed. Tax is only checked with arithmetic.
- Credit notes are AMBER. Statements and other non-invoices are RED.
- One invoice per file, up to 5 pages and 10 MB, PDF, PNG or JPG.
- Scans and photos can never be GREEN.
- Invoices should not leave the council's systems, so everything runs on the server and only synthetic data was used.
- A false "safe" is worse than a false "check this".
- The per-visitor ledger is for the demo only. Real use needs one shared ledger for all clerks.
- The supervisor override is simulated, with no login.

## How you used AI tools

- I planned the design and the rules myself, and used a chat assistant to brainstorm and stress-test the plan. <!-- USER: confirm which chat assistant -->
- I used the Kiro coding agent to write the code, the tests and first drafts of the docs from my brief.
- I checked the output by running pytest (200 tests pass), running eval.py on all 11 test invoices and comparing each verdict with what I expected, and using the app myself. Bugs found along the way are listed in the README with the test or measurement that shows each one.
- What I changed by hand: <!-- USER: confirm -->
- Inside the product the only AI is RapidOCR, a neural OCR model for scans and photos. No LLM is used.

## Roughly how long did you spend?

<!-- USER: fill in -->

## Submission checklist

| What to submit | Where it is |
|---|---|
| GitHub repo with a README covering setup, design choices, assumptions and known limits | `README.md`: "What I built and how to run it" (with "Run locally", "Deploy on Render" and "Design choices"), "Assumptions I made", and "Known limits" |
| Live link, or a short screen recording | Deploy steps in `README.md` under "Deploy on Render (free tier)". Recording guide in `docs/DEMO_SCRIPT.md`. Live URL: <!-- USER: add live URL --> Video: <!-- USER: add link --> |
| A "Questions & Assumptions" note | `docs/QUESTIONS_AND_ASSUMPTIONS.md` |
| A verification log: 5+ test invoices (including messy ones), what the tool got wrong, and how it was checked | `docs/VERIFICATION_LOG.md`, the 11 test invoices in `test_invoices/` with their `.expected.json` files, and the raw eval output in `docs/eval_output.md` |
