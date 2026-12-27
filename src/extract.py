"""Trích thông số chính từ bảng trong datasheet ra data/specs.csv, mỗi giá trị một dòng.

    python src/extract.py                 # cả 30 linh kiện
    python src/extract.py STP55NF06L      # chỉ in ra xem, không ghi file

Cột: part, param, stat, value, unit, vgs, temp, page, note
  stat   cột của datasheet: min, typ hoặc max. Bảng giới hạn (absolute maximum) là max.
  value  giữ nguyên số và đơn vị in trong datasheet. VGS "± 20" ghi là 20.
  vgs    điều kiện đo VGS (V); temp: nhiệt độ (°C). Trống là datasheet không ghi.
  note   phân biệt các giá trị cùng điều kiện: kiểu vỏ, package/silicon limited...
"""

import csv
import re
import sys
from collections.abc import Iterator
from concurrent.futures import ProcessPoolExecutor
from io import TextIOWrapper
from typing import Any

import pymupdf

from ingest import PDF_DIR, ROOT, SOURCES
from pdf_tables import Cell, Line, page_tables
from pdf_text import page_text

SPECS = ROOT / "data" / "specs.csv"
FIELDS = ["part", "param", "stat", "value", "unit", "vgs", "temp", "page", "note"]
WORKERS = 4
# Trang đồ thị có hàng chục nghìn nét vẽ, dò bảng rất lâu; trang bảng dưới 3000
MAX_DRAWINGS = 4000

# So trên tên đã bỏ hết khoảng trắng và dấu, vì mỗi hãng viết một kiểu
PARAMS = {
    "VDS": r"drain(to)?source(breakdown)?voltage",
    "VGS": r"gate(to)?sourcevoltage",
    "VGS(th)": r"thresholdvoltage(?!(temp|coeff))",
    "RDS(on)": r"drain(to)?sourceon(state)?resistance",
    "ID": r"continuo?u?sdraincurrent|draincurrentcontinuo?u?s",
    "Qg": r"totalgatecharge|gatechargetotal",
    "RθJC": r"junction(to)?case",
}
UNIT = re.compile(r"[mμ]?Ω|V|A|nC|[°ºo]C/W")

RATING_HEADS = {"value", "limit", "ratings", "rating"}
PACKAGE = re.compile(r"\b(TO-\d+\w*|D2PAK)\b")
NUMBER = re.compile(r"\s*±?\s*(\d+(?:\.\d+)?)")
VGS_AT = re.compile(r"VGS\s*(?:=|@|at)\s*(?:0\s*V\s*to\s*)?(\d+(?:\.\d+)?)", re.I)
# Hãng TI và onsemi ghi VGS ngay trong tên: "Gate Charge Total (10V)", "... at 10V"
CHARGE_AT = re.compile(r"(?:\(|\bat\s+)(\d+(?:\.\d+)?)\s*V\b")
TEMP = re.compile(r"T(C|J|A|amb|case)\s*=?\s*(\d+)\s*[°ºo]?\s*C\b")
AMBIENT = {"A", "amb"}


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def _find_param(name: str) -> str | None:
    return next((p for p, pattern in PARAMS.items() if re.search(pattern, _key(name))), None)


def _columns(table: list[list[Cell]], part: str) -> tuple[dict[int, str], int] | None:
    """({cột: stat}, số dòng tiêu đề) hoặc None nếu bảng không có tiêu đề."""
    for i, row in enumerate(table[:3]):
        keys = [_key(c) for c in row]
        stats = {n: k for n, k in enumerate(keys) if k in ("min", "typ", "max")}
        if not stats:
            stats = {n: "max" for n, k in enumerate(keys) if k in RATING_HEADS or k == _key(part)}
            # "Value" gộp trên hai cột kiểu vỏ: cột trống kế bên cũng là giá trị
            for n in list(stats):
                if n + 1 < len(row) - 1 and not row[n + 1]:
                    stats[n + 1] = "max"
        if stats:
            return stats, i + 1
    # Bảng nhiệt trở của ST và Fairchild chỉ có tên kiểu vỏ làm tiêu đề
    packages = {n: "max" for n, c in enumerate(table[0]) if PACKAGE.search(c) and not table[0][0]}
    return (packages, 1) if packages else None


def _unit(cells: list[Cell], y: float) -> str:
    """Đơn vị gần độ cao y nhất: đơn vị chung của vài dòng chỉ in một lần ở giữa."""
    lines = [line for c in cells for line in c.lines if UNIT.match(line.text)]
    if not lines:
        return ""
    unit = UNIT.match(_nearest(lines, y).text)
    return re.sub("[ºo]C", "°C", unit[0]) if unit else ""


def _nearest(lines: list[Line], y: float) -> Line:
    return min(lines, key=lambda line: abs(line.y - y))


def _condition(cells: list[Cell], pattern: re.Pattern[str], y: float) -> re.Match[str] | None:
    """Điều kiện đo ứng với giá trị ở độ cao y.

    Cả dòng bảng chỉ có một điều kiện thì mọi giá trị dùng chung. Nhiều điều kiện xếp
    chồng (VGS = 5V rồi VGS = 10V) thì lấy cái ngang hàng với giá trị.
    """
    matches = [m for c in cells for m in pattern.finditer(" ".join(c.split("\n")))]
    if len({m.groups() for m in matches}) <= 1:
        return matches[0] if matches else None
    stacked = [line for c in cells for line in c.lines if pattern.search(line.text)]
    return pattern.search(_nearest(stacked, y).text) if stacked else None


def _rows(table: list[list[Cell]], stats: dict[int, str], start: int) -> Iterator[dict[str, Any]]:
    packages = {}
    for row in table[: start + 1]:
        packages |= {n: row[n].replace("\n", " ") for n in stats if PACKAGE.search(row[n])}
    unit_col = max(stats) + 1
    electrical = "min" in stats.values() or "typ" in stats.values()
    ambient_table = re.search(r"TA\s*=\s*25", " ".join(table[0]))

    for row in table[start:]:
        names = [c for n, c in enumerate(row) if n < min(stats)]
        # Cột điều kiện đo cũng nằm trước Min/Typ/Max, nên chỉ xét tên ở hai ô đầu
        name = "".join(names[:1]) if _find_param("".join(names[:1])) else "".join(names[:2])
        param = _find_param(name)
        if param is None:
            continue
        conditions = [c for n, c in enumerate(row) if n not in stats and n != unit_col]
        units = [r[unit_col] for r in table[start:] if r[:1] == row[:1] and unit_col < len(r)]

        for n, stat in stats.items():
            for line in row[n].lines:
                number = NUMBER.match(line.text)
                if not number:
                    continue
                # Ô dồn Qg / Qgs / Qgd: chỉ lấy số ngang hàng với Qg
                symbols = row[0].lines
                if param == "Qg" and len(symbols) > 1 and _key(_nearest(list(symbols), line.y).text) != "qg":
                    continue

                vgs = _condition(conditions, VGS_AT, line.y) if param != "VGS" else None
                if param == "Qg":
                    vgs = CHARGE_AT.search(name) or vgs
                temp = _condition(conditions, TEMP, line.y)
                text = " ".join(" ".join(conditions).split())
                note = packages.get(n, "") if all(row[k] for k in packages) else ""
                if param == "ID" and not note:
                    limit = re.search(r"(package|silicon) limited", text, re.I)
                    if limit:
                        note = limit[0].lower()
                    elif (temp and temp[1] in AMBIENT) or (not temp and ambient_table):
                        note = "ambient"
                yield {
                    "param": param,
                    "stat": stat,
                    "value": number[1],
                    "unit": _unit(units, line.y),
                    "vgs": f"{float(vgs[1]):g}" if vgs else "",
                    "temp": temp[2] if temp else "",
                    "note": note,
                    "electrical": electrical,
                    "ambient_table": bool(ambient_table),
                    "box": line.box,
                }


def extract_page(page: pymupdf.Page, part: str) -> list[dict[str, Any]]:
    text = page_text(page)
    out = []
    previous: tuple[dict[int, str], int] | None = None  # (cột → stat, số cột của bảng)
    for table in page_tables(page):
        width = len(table[0])
        columns = _columns(table, part)
        if columns:
            stats, start = columns
        elif previous and previous[1] == width:
            stats, start = previous[0], 0  # bảng nối tiếp, tiêu đề nằm ở bảng trước
        elif width >= 6 and re.search(r"\bMin\.?\s+Typ\.?\s+Max", text):
            # Tiêu đề nằm ngoài khung: ba cột ngay trước đơn vị là Min, Typ, Max
            stats, start = dict(zip(range(width - 4, width - 1), ("min", "typ", "max"))), 0
        else:
            continue
        previous = (stats, width)
        out += _rows(table, stats, start)

    default_25 = re.search(r"25\s*[°ºo]?\s*C\s*,?\s*\(?\s*unless", text, re.I)
    for row in out:
        electrical, ambient_table = row.pop("electrical"), row.pop("ambient_table")
        if row["temp"] or row["param"] in ("RθJC", "VGS"):
            continue
        # Bảng đặc tính điện ghi chung "25°C unless otherwise specified" ở tiêu đề
        if (electrical and default_25) or (row["param"] == "ID" and ambient_table):
            row["temp"] = "25"
    return [{"part": part, **row, "page": (page.number or 0) + 1} for row in out]


def extract_part(source: dict[str, str]) -> list[dict[str, Any]]:
    """Mọi giá trị của một linh kiện, kèm box là vị trí con số trên trang."""
    rows = []
    with pymupdf.open(PDF_DIR / source["filename"]) as doc:
        for page in doc.pages():
            if not re.search(r"\bUnits?\b|\bRatings\b", page_text(page), re.I):
                continue
            if sum(len(d["items"]) for d in page.get_drawings()) < MAX_DRAWINGS:
                rows += extract_page(page, source["part"])
    return rows


def read_sources() -> list[dict[str, str]]:
    with SOURCES.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def main() -> None:
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    wanted = [a.upper() for a in sys.argv[1:]]
    sources = [s for s in read_sources() if not wanted or s["part"] in wanted]
    if not sources or len(sources) < len(set(wanted)):
        sys.exit("Có mã không nằm trong data/sources.csv")
    if wanted:
        for row in (r for s in sources for r in extract_part(s)):
            print("  ".join(str(row[f]).ljust(8) for f in FIELDS))
        return

    with ProcessPoolExecutor(WORKERS) as pool:
        rows = [row for part in pool.map(extract_part, sources) for row in part]
    with SPECS.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, FIELDS, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"Đã ghi {len(rows)} giá trị của {len(sources)} linh kiện vào {SPECS.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
