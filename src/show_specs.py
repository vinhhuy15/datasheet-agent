"""Trang HTML để soát data/specs.csv bằng mắt: mỗi số trích ra có khung trên ảnh PDF.

    python src/show_specs.py                        # cả 30 linh kiện
    python src/show_specs.py STP55NF06L STP30NF10   # vài linh kiện

Ghi ra data/specs_check.html (không commit, vì chứa ảnh datasheet của hãng).
"""

import base64
import sys
from concurrent.futures import ProcessPoolExecutor
from html import escape
from io import TextIOWrapper
from itertools import groupby

import pymupdf

from extract import FIELDS, WORKERS, extract_part, read_sources
from ingest import PDF_DIR, ROOT

OUT = ROOT / "data" / "specs_check.html"
DPI = 110
COLORS = {"min": "#1f77b4", "typ": "#2a8f3c", "max": "#d1382c"}
COLUMNS = FIELDS[1:7] + ["note"]

STYLE = """
body { font: 14px/1.4 system-ui, sans-serif; margin: 0; color: #1d2430; background: #f4f5f7; }
header { position: sticky; top: 0; z-index: 2; background: #fff; border-bottom: 1px solid #d5d9e0; padding: 10px 20px; }
header a { margin-right: 10px; color: #2450a8; white-space: nowrap; display: inline-block; }
h1 { font-size: 17px; margin: 0 0 6px; } h2 { margin: 24px 20px 8px; scroll-margin-top: 130px; }
.page { display: flex; gap: 20px; padding: 0 20px 24px; align-items: flex-start; }
.sheet { position: relative; flex: 0 1 60%; border: 1px solid #d5d9e0; background: #fff; }
.sheet img { width: 100%; display: block; }
.box { position: absolute; border: 2px solid; border-radius: 3px; box-sizing: border-box; }
table { border-collapse: collapse; background: #fff; position: sticky; top: 130px; }
td, th { border: 1px solid #d5d9e0; padding: 3px 9px; text-align: left; }
tr.on td { background: #fff1b8; } .box.on { background: #ffd43b80; outline: 3px solid #ffd43b; }
.key { font-weight: 600; margin-right: 12px; }
"""
SCRIPT = """
document.querySelectorAll('[data-id]').forEach(e => {
  const pair = document.querySelectorAll(`[data-id="${e.dataset.id}"]`);
  e.onmouseenter = () => pair.forEach(x => x.classList.add('on'));
  e.onmouseleave = () => pair.forEach(x => x.classList.remove('on'));
});
"""


def _page_html(page: pymupdf.Page, rows: list[dict], prefix: str) -> str:
    image = base64.b64encode(page.get_pixmap(dpi=DPI).tobytes("png")).decode()
    width, height = page.rect.width, page.rect.height
    boxes, lines = [], []
    for i, row in enumerate(rows):
        x0, y0, x1, y1 = row["box"]
        color = COLORS[row["stat"]]
        boxes.append(
            f'<div class="box" data-id="{prefix}-{i}" style="border-color:{color};'
            f"left:{(x0 - 3) / width:.3%};top:{(y0 - 2) / height:.3%};"
            f'width:{(x1 - x0 + 6) / width:.3%};height:{(y1 - y0 + 4) / height:.3%}"></div>'
        )
        cells = "".join(f"<td>{escape(str(row[c]))}</td>" for c in COLUMNS)
        lines.append(f'<tr data-id="{prefix}-{i}">{cells}</tr>')
    head = "".join(f"<th>{c}</th>" for c in COLUMNS)
    return (
        f'<div class="page"><div class="sheet"><img alt="" src="data:image/png;base64,{image}">'
        f"{''.join(boxes)}</div><table><tr>{head}</tr>{''.join(lines)}</table></div>"
    )


def part_html(source: dict[str, str]) -> str:
    part = source["part"]
    out = [f'<h2 id="{part}">{part}</h2>']
    with pymupdf.open(PDF_DIR / source["filename"]) as doc:
        for number, rows in groupby(extract_part(source), key=lambda r: r["page"]):
            out.append(f'<h2 style="font-size:14px">{part}, trang {number}</h2>')
            out.append(_page_html(doc[number - 1], list(rows), f"{part}-{number}"))
    return "".join(out)


def main() -> None:
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    wanted = [a.upper() for a in sys.argv[1:]]
    sources = [s for s in read_sources() if not wanted or s["part"] in wanted]
    if not sources or len(sources) < len(set(wanted)):
        sys.exit("Có mã không nằm trong data/sources.csv")
    with ProcessPoolExecutor(WORKERS) as pool:
        body = "".join(pool.map(part_html, sources))
    links = "".join(f'<a href="#{s["part"]}">{s["part"]}</a>' for s in sources)
    legend = "".join(f'<span class="key" style="color:{c}">□ {k}</span>' for k, c in COLORS.items())
    OUT.write_text(
        '<!doctype html><html lang="vi"><meta charset="utf-8"><title>Soát thông số trích từ PDF</title>'
        f"<style>{STYLE}</style><header><h1>Soát thông số: rê chuột vào dòng hoặc khung để thấy cặp của nó</h1>"
        f"<div>{legend}</div>{links}</header>{body}<script>{SCRIPT}</script></html>",
        encoding="utf-8",
    )
    print(f"Mở bằng trình duyệt: {OUT}")


if __name__ == "__main__":
    main()
