import math

from services.layout import OcrBox, lines_from_ocr, lines_from_pdf


def w(text, x0, y0, x1, y1):
    return (x0, y0, x1, y1, text, 0, 0, 0)


def test_pdf_words_group_into_lines_and_cells():
    words = [w("Invoice", 40, 100, 80, 110), w("No:", 83, 100, 100, 110), w("INV-1", 104, 100, 140, 110),
             w("Total", 40, 130, 70, 140), w("1,260.00", 400, 130, 450, 140)]
    lines = lines_from_pdf(words, 0, 842)
    assert [l.text for l in lines] == ["Invoice No: INV-1", "Total  1,260.00"]
    assert len(lines[1].cells) == 2


def test_ocr_boxes_are_deskewed_and_grouped():
    def quad(x, y, wd, ht, theta_deg):
        t = math.radians(theta_deg)
        c, s = math.cos(t), math.sin(t)
        pts = [(0, 0), (wd, 0), (wd, ht), (0, ht)]
        return [(x + px * c - py * s, y + px * s + py * c) for px, py in pts]

    boxes = []
    for row in range(4):  # a tilted page: every text row slopes by 3 degrees
        boxes.append(OcrBox(quad(100, 200 + row * 60, 300, 24, 3), f"Label{row}:", 0.99))
        boxes.append(OcrBox(quad(500, 200 + row * 60 + 500 * math.tan(math.radians(3)) - 0, 200, 24, 3), f"v{row}", 0.99))
    lines, warns = lines_from_ocr(boxes, 0, 1000, 1000)
    assert warns == []
    assert len(lines) == 4 and all(len(l.cells) == 2 for l in lines)


def test_ocr_confidence_is_min_over_cells():
    boxes = [OcrBox([(0, 0), (100, 0), (100, 20), (0, 20)], "Total", 0.99),
             OcrBox([(300, 0), (400, 0), (400, 20), (300, 20)], "1,2OO.00", 0.55)]
    lines, _ = lines_from_ocr(boxes, 0, 100, 500)
    assert lines[0].conf == 0.55


def test_large_skew_is_ignored_with_warning():
    quad = [(0, 0), (300, 150), (290, 175), (-10, 25)]
    _, warns = lines_from_ocr([OcrBox(quad, "x", 0.9)], 0, 500, 500)
    assert warns == ["LARGE_SKEW"]
