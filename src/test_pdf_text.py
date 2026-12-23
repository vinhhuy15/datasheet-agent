import unittest
import warnings
from pathlib import Path

from pdf_text import fix_symbols, pdf_pages

PDF_DIR = Path(__file__).parent.parent / "data" / "pdf"


class FixSymbolsTest(unittest.TestCase):
    def test_symbol_font(self):
        self.assertEqual(fix_symbols("8.0m\uf057", "SymbolMT"), "8.0mΩ")
        self.assertEqual(fix_symbols("\uf0a3 \uf071 \uf06d \uf044", "SymbolMT"), "≤ θ μ Δ")

    def test_wingdings_font(self):
        self.assertEqual(fix_symbols("110A\uf085", "Wingdings-Regular"), "110A⑤")

    def test_unknown_is_kept_and_warned(self):
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always")
            self.assertEqual(fix_symbols("\uf057", "Arial"), "\uf057")
        self.assertEqual(len(seen), 1)


@unittest.skipUnless(any(PDF_DIR.glob("*.pdf")), "chưa tải datasheet")
class DatasheetTest(unittest.TestCase):
    def test_no_private_use_left(self):
        for path in PDF_DIR.glob("*.pdf"):
            with self.subTest(path.name):
                text = "".join(pdf_pages(str(path)))
                self.assertFalse([c for c in text if "\ue000" <= c <= "\uf8ff"])
                self.assertIn("Ω", text)


if __name__ == "__main__":
    unittest.main()
