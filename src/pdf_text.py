"""Trích text từ datasheet, giữ đúng ký hiệu đơn vị.

Một số PDF (ví dụ Infineon) gõ Ω, ≤, θ... bằng font Symbol/Wingdings, nên text
trích ra là mã vùng riêng U+F0xx. Phải đổi theo tên font, vì cùng một mã ở hai
font là hai ký tự khác nhau.
"""

import sys
import warnings
from io import TextIOWrapper

import pymupdf

# Bảng mã Adobe Symbol: byte trong font -> ký tự Unicode
_SYMBOL = {
    **dict(zip(
        map(ord, "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"),
        "ΑΒΧΔΕΦΓΗΙϑΚΛΜΝΟΠΘΡΣΤΥςΩΞΨΖαβχδεφγηιϕκλμνοπθρστυϖωξψζ",
    )),
    **{ord(c): c for c in " !#%&()+,./0123456789:;<=>?[]_{|}"},
    0x2D: "−", 0xA3: "≤", 0xA5: "∞", 0xAE: "→", 0xB0: "°", 0xB1: "±",
    0xB3: "≥", 0xB4: "×", 0xB5: "∝", 0xB7: "•", 0xB8: "÷", 0xB9: "≠",
    0xBB: "≈", 0xD6: "√", 0xD7: "⋅",
}
# Wingdings: số trong vòng tròn, dùng làm chú thích
_WINGDINGS = dict(zip(range(0x80, 0x8B), "⓪①②③④⑤⑥⑦⑧⑨⑩"))

# Hai cách viết của cùng một ký hiệu -> một dạng, để tìm kiếm khớp nhau
_SAME_SIGN = str.maketrans({"\u00b5": "\u03bc", "\u2126": "\u03a9"})


def fix_symbols(text: str, font: str) -> str:
    """Đổi mã U+F0xx về ký tự thật theo font của đoạn text."""
    if font.startswith("Symbol"):
        table = _SYMBOL
    elif font.startswith("Wingdings"):
        table = _WINGDINGS
    else:
        table = {}
    out = []
    for ch in text:
        if "\ue000" <= ch <= "\uf8ff":
            fixed = table.get(ord(ch) - 0xF000)
            if fixed is None:
                warnings.warn(f"Ký tự chưa biết U+{ord(ch):04X}, font {font}")
            else:
                ch = fixed
        out.append(ch)
    return "".join(out).translate(_SAME_SIGN)


def page_text(page: pymupdf.Page) -> str:
    """Giống page.get_text(), nhưng đã sửa ký hiệu."""
    text_page = page.get_textpage(flags=pymupdf.TEXTFLAGS_TEXT)
    blocks = text_page.extractDICT()["blocks"]
    return "".join(
        "".join(fix_symbols(s["text"], s["font"]) for s in line["spans"]) + "\n"
        for block in blocks
        for line in block.get("lines", [])
    )


def pdf_pages(path: str) -> list[str]:
    with pymupdf.open(path) as doc:
        return [page_text(page) for page in doc.pages()]


if __name__ == "__main__":
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    for path in sys.argv[1:]:
        print(f"===== {path} =====")
        print("".join(pdf_pages(path)))
