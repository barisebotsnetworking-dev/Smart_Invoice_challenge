"""Smoke test: render text with Pillow, OCR it with RapidOCR, and print timings and memory."""
import io
import time

import numpy as np
import psutil
from PIL import Image, ImageDraw, ImageFont

proc = psutil.Process()
rss0 = proc.memory_info().rss / 1e6

img = Image.new("RGB", (900, 420), "white")
d = ImageDraw.Draw(img)
try:
    f = ImageFont.truetype("arial.ttf", 30)
except OSError:
    f = ImageFont.load_default()
lines = [
    "Apex Roadworks Ltd",
    "Invoice No: INV-8841",
    "Invoice Date: 14/03/2026",
    "Subtotal 1,140.00",
    "VAT 20% 228.00",
    "Total Due GBP 1,368.00",
]
for i, t in enumerate(lines):
    d.text((30, 20 + i * 62), t, fill="black", font=f)

t0 = time.perf_counter()
from rapidocr_onnxruntime import RapidOCR  # noqa: E402

engine = RapidOCR()
load_s = time.perf_counter() - t0
rss_loaded = proc.memory_info().rss / 1e6

arr = np.array(img)[:, :, ::-1]
runs = []
for _ in range(3):
    t1 = time.perf_counter()
    result, _elapse = engine(arr)
    runs.append(time.perf_counter() - t1)

print("load_seconds", round(load_s, 2))
print("infer_seconds", [round(r, 2) for r in runs])
print("rss_before_MB", round(rss0, 1), "rss_after_load_MB", round(rss_loaded, 1))
print("rss_final_MB", round(proc.memory_info().rss / 1e6, 1))
print("peak_working_set_MB", round(proc.memory_info().peak_wset / 1e6, 1))
for box, text, conf in result or []:
    print(f"{float(conf):.3f} | {text}")
