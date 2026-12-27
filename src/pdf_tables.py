"""Trích bảng thông số từ datasheet.

find_tables() của PyMuPDF chỉ được dùng để lấy khung ô. Chữ trong ô được ghép
lại ở đây để sửa ký hiệu theo font và giữ chỉ số dưới (V(BR)DSS, RDS(on)).
"""

import sys
from io import TextIOWrapper
from typing import NamedTuple

import pymupdf

from pdf_text import fix_symbols

_MARGIN = 60.0  # bề rộng dò chữ bên phải bảng, tính bằng point
_EDGE_TOLERANCE = 2.0  # hai mép ô gần nhau hơn mức này coi là một


class Line(NamedTuple):
    text: str
    box: tuple[float, float, float, float]  # x0, y0, x1, y1 trên trang

    @property
    def y(self) -> float:
        return (self.box[1] + self.box[3]) / 2


class Cell(str):
    """Chữ trong ô, kèm vị trí từng dòng để ghép các giá trị xếp chồng."""

    lines: tuple[Line, ...]

    def __new__(cls, lines=()):
        lines = tuple(lines)
        cell = super().__new__(cls, "\n".join(line.text for line in lines))
        cell.lines = lines
        return cell


def _chars(page):
    """(x, y_giữa, baseline, cỡ chữ, x0, x1, ký tự) của mọi ký tự trên trang."""
    out = []
    for block in page.get_text("rawdict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                for c in span["chars"]:
                    x0, y0, x1, y1 = c["bbox"]
                    out.append((
                        (x0 + x1) / 2, (y0 + y1) / 2, c["origin"][1], span["size"],
                        x0, x1, fix_symbols(c["c"], span["font"]),
                    ))
    return out


def _cell_text(chars, rect):
    inside = [c for c in chars if rect.x0 <= c[0] < rect.x1 and rect.y0 <= c[1] < rect.y1]
    lines = []  # [baseline của chữ to nhất, cỡ, ký tự...]
    for c in sorted(inside, key=lambda c: -c[3]):  # chữ to trước, chỉ số bám theo sau
        for line in lines:
            if abs(c[2] - line[0]) < 0.5 * line[1]:
                line[2].append(c)
                break
        else:
            lines.append([c[2], c[3], [c]])
    out = []
    for baseline, size, members in sorted(lines, key=lambda l: l[0]):
        text, right = "", None
        for c in sorted(members, key=lambda c: c[4]):
            if right is not None and c[4] - right > 0.2 * size:
                text += " "
            text += c[6]
            right = c[5]
        if text.strip():
            box = (min(c[4] for c in members), baseline - 0.8 * size,
                   max(c[5] for c in members), baseline + 0.2 * size)
            out.append(Line(" ".join(text.split()), box))
    return Cell(out)


def _missing_column_lines(page, tables):
    """Đường dọc ảo giữa các tiêu đề Min/Typ/Max khi PDF không vẽ đường kẻ."""
    words = page.get_text("words")
    heads = [w for w in words if w[4].rstrip(".").lower() in ("min", "typ", "max")]
    drawings = [d["rect"] for d in page.get_drawings()]
    lines = []
    for table in tables:
        box = pymupdf.Rect(table.bbox)
        row = sorted((w for w in heads if box.contains(pymupdf.Point(w[0], w[1]))), key=lambda w: (round(w[1]), w[0]))
        for left, right in zip(row, row[1:]):
            if abs(left[1] - right[1]) > 2:
                continue
            drawn = any(
                r.width < 2 and left[2] - 1 < r.x0 < right[0] + 1 and r.y0 < left[3] and r.y1 > left[1]
                for r in drawings
            )
            if not drawn:
                x = (left[2] + right[0]) / 2
                lines.append(((x, box.y0), (x, box.y1)))
    return lines


def _find(page):
    tables = list(page.find_tables(use_layout=False).tables)
    extra = _missing_column_lines(page, tables)
    if extra:
        tables = list(page.find_tables(add_lines=extra, use_layout=False).tables)

    # Đôi khi nửa trên của bảng bị bỏ sót: dò lại riêng phần trang phía trên
    for i, table in enumerate(tables):
        box = pymupdf.Rect(table.bbox)
        clip = pymupdf.Rect(0, 0, page.rect.width, box.y0 - 5)
        if clip.height < 40:
            continue
        for other in page.find_tables(clip=clip, use_layout=False).tables:
            bigger = pymupdf.Rect(other.bbox)
            if bigger.y0 < box.y0 - 20 and bigger.y1 >= box.y1 - 5:
                tables[i] = other
    return tables


def _edges(values):
    out = []
    for v in sorted(values):
        if not out or v - out[-1] > _EDGE_TOLERANCE:
            out.append(v)
    return out


def _horizontal_lines(page):
    """(y, x0, x1) của mọi đường kẻ ngang trên trang."""
    out = []
    for drawing in page.get_drawings():
        for item in drawing["items"]:
            if item[0] == "l" and abs(item[1].y - item[2].y) < 1:
                out.append((item[1].y, min(item[1].x, item[2].x), max(item[1].x, item[2].x)))
            elif item[0] == "re":
                r = item[1]
                ys = [r.y0] if r.height < 2 else [r.y0, r.y1]
                out.extend((y, r.x0, r.x1) for y in ys)
    return [line for line in out if line[2] - line[1] > 3]


def _join_merged(rows, xs, ys, lines):
    """Gộp ô gộp dọc: cột không có đường kẻ ngang trong khi cột khác có.

    Mọi dòng trong ô gộp nhận toàn bộ chữ của ô (tên thông số, đơn vị, điều kiện).
    """
    def ruled(y, x):
        return any(abs(ly - y) <= _EDGE_TOLERANCE and x0 <= x <= x1 for ly, x0, x1 in lines)

    middles = [(a + b) / 2 for a, b in zip(xs, xs[1:])]
    drawn = [[ruled(y, x) for x in middles] for y in ys]
    for col in range(len(middles)):
        start = 0
        for end in range(1, len(rows) + 1):
            edge = drawn[end]
            if end < len(rows) and not edge[col] and any(edge):
                continue
            run = rows[start:end]
            # Ô lặp lại cùng một chữ thì chỉ giữ một lần
            text = Cell(line for c in {r[col]: r[col] for r in run if r[col]}.values() for line in c.lines)
            for r in run:
                r[col] = text
            start = end


def _grid(table, chars, lines):
    cells = [pymupdf.Rect(c) for c in table.cells if c]
    xs = _edges([v for c in cells for v in (c.x0, c.x1)])
    ys = _edges([v for c in cells for v in (c.y0, c.y1)])
    texts = {}
    rows = []
    margins = []
    for y0, y1 in zip(ys, ys[1:]):
        row = []
        for x0, x1 in zip(xs, xs[1:]):
            middle = pymupdf.Point((x0 + x1) / 2, (y0 + y1) / 2)
            cell = next((c for c in cells if c.contains(middle)), None)
            # Ô gộp dọc (đơn vị, điều kiện đo) lặp lại ở mọi dòng;
            # ô gộp ngang chỉ ghi ở cột đầu.
            if cell is None or cell.x0 < x0 - _EDGE_TOLERANCE:
                row.append(Cell())
                continue
            key = (cell.x0, cell.y0, cell.x1, cell.y1)
            if key not in texts:
                texts[key] = _cell_text(chars, cell)
            row.append(texts[key])
        rows.append(row)
        margins.append(_cell_text(chars, pymupdf.Rect(xs[-1], y0, xs[-1] + _MARGIN, y1)))
    _join_merged(rows, xs, ys, lines)
    # Bảng không kẻ mép phải thì cột đơn vị nằm ngoài khung: lấy lại thành cột cuối
    if not any(c.lower() in ("unit", "units") for row in rows for c in row):
        rows = [[*row, margin] for row, margin in zip(rows, margins)]
    rows = [row for row in rows if any(row)]
    keep = [i for i in range(len(rows[0]) if rows else 0) if any(r[i] for r in rows)]
    return [[r[i] for i in keep] for r in rows]


def page_tables(page: pymupdf.Page) -> list[list[list[Cell]]]:
    chars, lines = _chars(page), _horizontal_lines(page)
    grids = [_grid(t, chars, lines) for t in _find(page)]
    return [g for g in grids if len(g) >= 2 and len(g[0]) >= 2]


def pdf_tables(path: str) -> list[tuple[int, list[list[Cell]]]]:
    """Danh sách (số trang tính từ 1, bảng)."""
    with pymupdf.open(path) as doc:
        return [(n, table) for n, page in enumerate(doc.pages(), 1) for table in page_tables(page)]


if __name__ == "__main__":
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    for path in sys.argv[1:]:
        for n, table in pdf_tables(path):
            print(f"===== {path} trang {n} =====")
            for row in table:
                print(" | ".join(cell.replace("\n", " / ") for cell in row))
