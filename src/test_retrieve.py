import json
import unittest

from ingest import ROOT
from retrieve import TOP_K, find_parts, known_parts, retrieve


class FindPartsTest(unittest.TestCase):
    def test_finds_known_parts_in_order(self):
        for question, parts in [
            ("Rds(on) của IRLZ44N?", ["IRLZ44N"]),
            ("rds(on) của irlz44n?", ["IRLZ44N"]),
            ("IRLZ44NPbF chịu bao nhiêu ampe?", ["IRLZ44N"]),
            ("IRFZ44N/IRF1404, IRFZ44N: con nào?", ["IRFZ44N", "IRF1404"]),
            ("Con nào có VDS 100V?", []),
        ]:
            self.assertEqual(find_parts(question), parts, question)

    def test_similar_part_is_not_a_match(self):
        self.assertIn("IRLZ34", known_parts())
        self.assertEqual(find_parts("Rds(on) của IRLZ34N?"), [])

    def test_benchmark_names_every_part_it_needs(self):
        lines = (ROOT / "data" / "questions.jsonl").read_text(encoding="utf-8")
        for q in map(json.loads, lines.splitlines()):
            needed = {s["part"] for s in q["sources"]} if q["type"] != "filter" else set()
            self.assertEqual(set(find_parts(q["question"])), needed, q["id"])


class RetrieveTest(unittest.TestCase):
    """Cần data/qdrant/ (python src/ingest.py)."""

    def test_only_named_parts_are_searched(self):
        got = [c["part"] for c in retrieve("Rds(on) của IRFZ44N và IRLZ44N?")]
        self.assertEqual(got, ["IRFZ44N"] * TOP_K + ["IRLZ44N"] * TOP_K)

    def test_whole_store_is_searched_without_a_part(self):
        self.assertEqual(len(retrieve("Con nào chịu được 100V?")), TOP_K)


if __name__ == "__main__":
    unittest.main()
