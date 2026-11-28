# Phase C evidence (eval + docs)
No review-c.json existed; fresh work. Project root as cwd, venv .venv (Python 3.12.1).
## eval.py
eval.py did not exist; written this phase (reuses tools/run_pipeline.py run_one).
```
.venv\Scripts\python.exe eval.py --runs 3 --no-cache --out docs/eval_output.md
```
Result (docs/eval_output.md, real output): 11/11 verdicts match, all runs identical. Field mismatches: 06 tax_amount (missing, blurred), 09 total_amount (3414.00 vs 1104.00, known-hard); line description mismatches on 06 (2) and 07 (1), OCR glued words.
## Clean-venv install and tests (requirements split, D6)
```
python -m venv %TEMP%\si_clean
%TEMP%\si_clean\Scripts\python.exe -m pip install -r requirements-dev.txt
%TEMP%\si_clean\Scripts\python.exe -m pip install --no-deps -r requirements-ocr.txt
%TEMP%\si_clean\Scripts\python.exe -m pip freeze | Select-String opencv   -> opencv-python-headless==5.1.0.95 only
%TEMP%\si_clean\Scripts\python.exe -m pytest <root> -q -p no:cacheprovider -> 204 passed in 18.26s
```
## Docs written
README.md (exact 8 headings + ### Known limits), docs/VERIFICATION_LOG.md, QUESTIONS_AND_ASSUMPTIONS.md, DEMO_SCRIPT.md, DECISIONS.md (D6, D7 added), render.yaml, requirements*.txt (requirements-cv.txt removed, requirements-ocr.txt added).
USER markers: live URL, demo link, answers from council, real phone photos for 06/07, AI-tool usage, Gemini comparison.
## Not run
Render build; live Gemini; browser; eval --engine/--models.
