"""Smoke test: OCR a full-page-size (1414x2000) synthetic image; print time and peak memory.

Usage: smoke_ocr_page.py [JSON of RapidOCR kwargs, e.g. '{"det_limit_side_len": 960}']
"""
import json
import sys
import time

import numpy as np
import psutil
from PIL import Image, ImageDraw, ImageFont
from rapidocr_onnxruntime import RapidOCR

kwargs = json.loads(sys.argv[1]) if len(sys.argv) > 1 else {}
font = ImageFont.truetype("arial.ttf", 26)
img = Image.new("RGB", (1414, 2000), "white")
d = ImageDraw.Draw(img)
for i in range(40):
    d.text((60, 40 + i * 48), f"Item {i} Consulting services line  {i + 1} x 12.50   {(i + 1) * 12.5:,.2f}",
           fill="black", font=font)
engine = RapidOCR(**kwargs)
arr = np.array(img)[:, :, ::-1]
t = time.perf_counter()
result, _ = engine(arr)
print("kwargs", kwargs, "page_infer_s", round(time.perf_counter() - t, 2), "lines", len(result))
m = psutil.Process().memory_info()
print("rss_MB", round(m.rss / 1e6), "peak_MB", round(m.peak_wset / 1e6))
