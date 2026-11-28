"""Synthetic 'already paid' ledger rows (session_id SEED). Shared by the DB seeding, tests and the pipeline runner."""
from typing import List

SEED_ROWS: List[dict] = [
    {"id": "seed-1", "session_id": "SEED", "vendor_name": "Apex Roadworks Ltd", "vendor_tax_id": "GB 123 4567 89",
     "invoice_number": "INV-8841", "invoice_date": "2026-03-14", "total_amount": "1368.00", "currency": "GBP",
     "file_hash": None, "status": "paid"},
    {"id": "seed-2", "session_id": "SEED", "vendor_name": "Northgate Office Supplies Ltd",
     "vendor_tax_id": "GB 987 6543 21", "invoice_number": "INV-20931", "invoice_date": "2026-03-02",
     "total_amount": "482.50", "currency": "GBP", "file_hash": None, "status": "paid"},
    {"id": "seed-3", "session_id": "SEED", "vendor_name": "Civic Print & Signage Ltd",
     "vendor_tax_id": "GB 555 0101 77", "invoice_number": "INV-7714", "invoice_date": "2026-02-20",
     "total_amount": "2210.40", "currency": "GBP", "file_hash": None, "status": "paid"},
]
