"""Layout: turn PDF words or OCR boxes into text lines made of cells. Pure; no files, no OCR."""
import math
import statistics
from dataclasses import dataclass, field
from typing import List, Sequence, Tuple


@dataclass(frozen=True)
class Cell:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    conf: float = 1.0  # 1.0 for PDF text

    @property
    def cx(self) -> float:
        return (self.x0 + self.x1) / 2


@dataclass
class Line:
    page: int
    cells: List[Cell]
    page_h: float = 0.0
    text: str = field(init=False)
    x0: float = field(init=False)
    y0: float = field(init=False)
    x1: float = field(init=False)
    y1: float = field(init=False)
    conf: float = field(init=False)

    def __post_init__(self):
        self.text = "  ".join(c.text for c in self.cells)
        self.x0 = min(c.x0 for c in self.cells)
        self.y0 = min(c.y0 for c in self.cells)
        self.x1 = max(c.x1 for c in self.cells)
        self.y1 = max(c.y1 for c in self.cells)
        self.conf = min(c.conf for c in self.cells)

    @property
    def height(self) -> float:
        return max(self.y1 - self.y0, 1.0)

    def cell_spans(self) -> List[Tuple[int, int, Cell]]:
        """(start, end, cell) offsets of each cell inside self.text."""
        spans, pos = [], 0
        for c in self.cells:
            spans.append((pos, pos + len(c.text), c))
            pos += len(c.text) + 2
        return spans

    def cells_in_span(self, start: int, end: int) -> List[Cell]:
        out = [c for s, e, c in self.cell_spans() if s < end and e > start]
        return out or list(self.cells)

    def conf_in_span(self, start: int, end: int) -> float:
        return min(c.conf for c in self.cells_in_span(start, end))


def make_lines(items: Sequence[Cell], page_no: int, page_h: float) -> List[Line]:
    """Greedy y-centre clustering (0.5 x median height), then cell split on gaps > 1.0 x median height."""
    items = [c for c in items if c.text and c.text.strip()]
    if not items:
        return []
    h = max(statistics.median(c.y1 - c.y0 for c in items), 6.0)
    ordered = sorted(items, key=lambda c: (c.y0 + c.y1) / 2)
    groups: List[List[Cell]] = []
    means: List[float] = []
    for c in ordered:
        yc = (c.y0 + c.y1) / 2
        if groups and abs(yc - means[-1]) <= 0.5 * h:
            groups[-1].append(c)
            means[-1] = sum((x.y0 + x.y1) / 2 for x in groups[-1]) / len(groups[-1])
        else:
            groups.append([c])
            means.append(yc)
    lines: List[Line] = []
    for g in groups:
        g.sort(key=lambda c: c.x0)
        cells: List[Cell] = []
        cur = g[0]
        for nxt in g[1:]:
            if nxt.x0 - cur.x1 > 1.0 * h:
                cells.append(cur)
                cur = nxt
            else:
                cur = Cell(cur.text.rstrip() + " " + nxt.text.lstrip(), min(cur.x0, nxt.x0), min(cur.y0, nxt.y0),
                           max(cur.x1, nxt.x1), max(cur.y1, nxt.y1), min(cur.conf, nxt.conf))
        cells.append(cur)
        lines.append(Line(page=page_no, cells=cells, page_h=page_h))
    return lines


def lines_from_pdf(page_words: Sequence[tuple], page_no: int, page_h: float) -> List[Line]:
    """page_words: PyMuPDF 'words' tuples (x0, y0, x1, y1, text, block, line, word)."""
    cells = [Cell(str(w[4]), float(w[0]), float(w[1]), float(w[2]), float(w[3]), 1.0) for w in page_words]
    return make_lines(cells, page_no, page_h)


@dataclass
class OcrBox:
    quad: List[Tuple[float, float]]
    text: str
    conf: float


def lines_from_ocr(boxes: Sequence[OcrBox], page_no: int, page_h: float, page_w: float):
    """Deskew by the median text angle (>= 0.5 deg, clamped at 20 deg), then group like PDF words.

    Returns (lines, warnings).
    """
    warnings: List[str] = []
    angles = []
    for b in boxes:
        (x0, y0), (x1, y1) = b.quad[0], b.quad[1]
        w, hh = math.hypot(x1 - x0, y1 - y0), math.hypot(b.quad[3][0] - x0, b.quad[3][1] - y0)
        if w > 3 * max(hh, 1e-6):
            angles.append(math.degrees(math.atan2(y1 - y0, x1 - x0)))
    theta = statistics.median(angles) if angles else 0.0
    if abs(theta) > 20:
        warnings.append("LARGE_SKEW")
        theta = 0.0
    if abs(theta) < 0.5:
        theta = 0.0
    cos_t, sin_t = math.cos(math.radians(-theta)), math.sin(math.radians(-theta))
    cx0, cy0 = page_w / 2, page_h / 2
    cells = []
    for b in boxes:
        pts = [((x - cx0) * cos_t - (y - cy0) * sin_t + cx0, (x - cx0) * sin_t + (y - cy0) * cos_t + cy0)
               for x, y in b.quad]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        cells.append(Cell(b.text, min(xs), min(ys), max(xs), max(ys), b.conf))
    return make_lines(cells, page_no, page_h), warnings
