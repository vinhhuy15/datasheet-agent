import csv
import unittest
from functools import cache

from extract import PARAMS, extract_part, read_sources
from ingest import PDF_DIR, ROOT


@cache
def rows(part):
    [source] = [s for s in read_sources() if s["part"] == part]
    return extract_part(source)


def values(part, param, *fields):
    return [tuple(r[f] for f in fields) for r in rows(part) if r["param"] == param]


@unittest.skipUnless(any(PDF_DIR.glob("*.pdf")), "chưa tải datasheet")
class ExtractTest(unittest.TestCase):
    def test_stacked_values_pair_with_their_own_vgs(self):
        self.assertEqual(
            values("STP55NF06L", "RDS(on)", "stat", "value", "unit", "vgs"),
            [("typ", "0.016", "Ω", "5"), ("typ", "0.014", "Ω", "10"),
             ("max", "0.020", "Ω", "5"), ("max", "0.018", "Ω", "10")],
        )
        # Con này xếp ngược lại: 10V nằm trên 5V
        self.assertEqual(
            values("STP40NF10L", "RDS(on)", "stat", "value", "vgs")[2:],
            [("max", "0.033", "10"), ("max", "0.036", "5")],
        )

    def test_only_total_charge_is_taken_from_stacked_qg_cell(self):
        # Ô Typ là 27/7/10 (Qg/Qgs/Qgd), ô Max chỉ có 37
        self.assertEqual(values("STP55NF06L", "Qg", "stat", "value", "vgs"),
                         [("typ", "27", "4.5"), ("max", "37", "4.5")])

    def test_blank_column_gives_no_row(self):
        self.assertEqual(values("STP55NF06L", "VGS(th)", "stat"), [("min",), ("typ",)])
        self.assertEqual(values("CSD19505KCS", "Qg", "stat", "value"), [("typ", "76")])

    def test_package_columns_and_current_limits_are_told_apart(self):
        self.assertIn(("25", "100", "D2PAK TO-220"), values("STP30NF10", "ID", "value", "temp", "note"))
        self.assertIn(("13", "100", "TO-220FP"), values("STP30NF10", "ID", "value", "temp", "note"))
        self.assertEqual(
            values("CSD18532KCS", "ID", "value", "temp", "note"),
            [("100", "25", "package limited"), ("169", "25", "silicon limited"),
             ("116", "100", "silicon limited")],
        )

    def test_table_without_unit_column_or_header(self):
        self.assertEqual(
            values("FDP8870", "RDS(on)", "stat", "value", "unit", "vgs", "temp")[4:],
            [("typ", "0.0051", "Ω", "10", "175"), ("max", "0.0065", "Ω", "10", "175")],
        )
        self.assertEqual(values("FDP8870", "ID", "value", "vgs", "note"),
                         [("156", "10", ""), ("147", "4.5", ""), ("19", "10", "ambient")])


@unittest.skipUnless((ROOT / "data" / "specs.csv").exists(), "chưa chạy extract.py")
class SpecsFileTest(unittest.TestCase):
    def setUp(self):
        def read(name):
            with (ROOT / "data" / name).open(encoding="utf-8", newline="") as f:
                return list(csv.DictReader(f))

        self.specs, self.truth = read("specs.csv"), read("specs_truth.csv")

    def get(self, part, param, stat, vgs=None):
        return [float(r["value"]) * (1000 if r["unit"] == "Ω" else 1) for r in self.specs
                if (r["part"], r["param"], r["stat"]) == (part, param, stat)
                and (vgs is None or r["vgs"] == vgs)]

    def test_every_part_has_every_param_with_a_unit(self):
        found = {(r["part"], r["param"]) for r in self.specs}
        self.assertEqual(found, {(t["part"], p) for t in self.truth for p in PARAMS})
        self.assertEqual({r["unit"] for r in self.specs}, {"V", "A", "Ω", "mΩ", "nC", "°C/W"})

    def test_matches_truth(self):
        for t in self.truth:
            part = t["part"]
            with self.subTest(part):
                self.assertIn(float(t["vds_max"]), self.get(part, "VDS", "max") + self.get(part, "VDS", "min"))
                self.assertIn(float(t["id_max"]), self.get(part, "ID", "max"))
                [on] = [v for r, v in zip(
                    [r for r in self.specs if (r["part"], r["param"], r["stat"]) == (part, "RDS(on)", "max")
                     and r["vgs"] == t["rds_on_vgs"] and r["temp"] == "25"],
                    self.get(part, "RDS(on)", "max", t["rds_on_vgs"]))]
                self.assertAlmostEqual(on, float(t["rds_on_max_mohm"]))
                typ = self.get(part, "Qg", "typ")
                if t["qg_typ"]:
                    self.assertIn(float(t["qg_typ"]), typ)
                else:
                    self.assertEqual(typ, [])

    def test_values_are_plausible(self):
        groups = {}
        for r in self.specs:
            key = tuple(r[f] for f in ("part", "param", "vgs", "temp", "page", "note"))
            self.assertNotIn((r["stat"], r["page"]), groups.setdefault(key, {}), f"trùng: {r}")
            groups[key][r["stat"], r["page"]] = float(r["value"])
        for key, g in groups.items():
            ordered = [g[s, key[4]] for s in ("min", "typ", "max") if (s, key[4]) in g]
            self.assertEqual(ordered, sorted(ordered), key)


if __name__ == "__main__":
    unittest.main()
