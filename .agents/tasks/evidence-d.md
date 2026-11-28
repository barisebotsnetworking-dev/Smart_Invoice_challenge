# Evidence D

No review-d.json / review-d.md existed (Test-Path False for both), so there were no findings to fix.

- `.venv\Scripts\python.exe -m pytest -q` -> `204 passed in 18.25s`
- `.venv\Scripts\python.exe .agents\tasks\check_headings.py` -> `True` (README headings equal the BRIEF headings)
- `git grep` for AIza / sk- / ghp_ keys and `KEY = value` patterns -> only code reading env vars and test dummies (`SECRET_KEY="test-secret"`); no real secrets. `Test-Path .env` -> False; `git check-ignore .env` -> `.env`.
- `git grep` for hour/week/minute/sprint/ETA/timeline -> only Render sleep facts (15 min idle, ~1 min wake) and the "3-5 minute video" heading. No schedules.
- `.venv\Scripts\python.exe .agents\tasks\smoke_d.py` (Flask test client, real SQLite/OCR):
  - `GET /` 200; `POST /api/upload` 01_clean_digital.pdf 201, approve.allowed True; `GET /review/<id>` 200; `GET /healthz` 200
  - `POST /api/upload` b'garbage' as pdf -> 415 UNSUPPORTED_TYPE
  - `POST /api/samples/clean` twice (new session) -> 201 allowed True, then 201 allowed False with `DUPLICATE_CONFIRMED:invoice_number`
