import unittest
from functools import cache
from pathlib import Path

from pdf_tables import pdf_tables

PDF_DIR = Path(__file__).parent.parent / "data" / "pdf"


@cache
def rows(name):
    return [row for _, table in pdf_tables(str(PDF_DIR / f"{name}.pdf")) for row in table]


@unittest.skipUnless(any(PDF_DIR.glob("*.pdf")), "chưa tải datasheet")
class TableTest(unittest.TestCase):
    def find(self, name, symbol):
        """Các dòng của bảng đặc tính điện có ô đầu bắt đầu bằng symbol."""
        return [r for r in rows(name) if r[0].startswith(symbol) and len(r) >= 6]

    def test_min_typ_max_columns_without_ruling_lines(self):
        [leak] = self.find("CSD18532KCS", "IDSS")
        self.assertEqual(leak[2:], ["", "", "1", "μA"])
        [threshold] = self.find("CSD18532KCS", "VGS(th)")
        self.assertEqual(threshold[2:], ["1.5", "1.8", "2.2", "V"])

    def test_upper_half_of_table_is_not_lost(self):
        [on] = self.find("IRF3205", "RDS(on)")
        self.assertEqual(on[2:6], ["–––", "–––", "8.0", "mΩ"])

    def test_merged_cells_repeat_name_and_unit(self):
        on = self.find("IRLZ44N", "RDS(on)")
        self.assertEqual([r[4] for r in on], ["0.022", "0.025", "0.035"])
        self.assertEqual({r[5] for r in on}, {"Ω"})
        [charge] = self.find("IRF540N", "Qg")[:1]
        self.assertEqual(charge[4:6], ["71", "nC"])

    def test_stacked_values_stay_in_order(self):
        [on] = self.find("STP55NF06L", "RDS(on)")
        self.assertEqual(on[4:6], ["0.016\n0.014", "0.020\n0.018"])


if __name__ == "__main__":
    unittest.main()
