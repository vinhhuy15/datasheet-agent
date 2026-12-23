import json
import unittest
from unittest.mock import patch

import run_eval
from ask import APIError
from run_eval import QUESTIONS, is_correct, parse_unit, score, summarize

EMPTY = {"answer": None, "unit": None, "sources": [], "found": False}


def src(part, page):
    return {"part": part, "page": page}


def reply(answer, unit=None, sources=()):
    return {"answer": answer, "unit": unit, "sources": list(sources), "found": True}


def number(value, unit, got, got_unit):
    return is_correct({"answer": value, "unit": unit}, reply(got, got_unit))


class RunEvalTest(unittest.TestCase):
    def test_same_value_in_other_units(self):
        for want, unit, got, got_unit in [
            (25, "mΩ", 0.025, "Ω"),
            (6.5, "mΩ", 6.5, "mohm"),
            (6.5, "mΩ", 6.5, "mOhms"),
            (22, "mΩ", 22, "m\u2126"),  # ký hiệu ohm, khác chữ omega
            (0.255, "μC", 255, "nC"),
            (0.255, "μC", 0.255, "\u00b5C"),  # dấu micro, khác chữ mu
            (3.33, "°C/W", 3.33, "K/W"),
            (2.5, "W", 2500, "mW"),
            (145.2, "mΩ·nC", 145.2, "nC*mΩ"),
            (145.2, "mΩ·nC", 0.1452, "Ω × nC"),
        ]:
            self.assertTrue(number(want, unit, got, got_unit), (got, got_unit))

    def test_wrong_value_or_unit(self):
        for want, unit, got, got_unit in [
            (25, "mΩ", 25, "Ω"),
            (25, "mΩ", 25, None),
            (25, "mΩ", 25, "nC"),
            (3.33, "°C/W", 3.33, "°C"),
            (3.33, "°C/W", 3.33, "W/°C"),
            (25, "mΩ", "IRLZ44N", "mΩ"),
            (25, "mΩ", [25], "mΩ"),
        ]:
            self.assertFalse(number(want, unit, got, got_unit), (got, got_unit))

    def test_one_percent_tolerance(self):
        self.assertTrue(number(100, "A", 100.9, "A"))
        self.assertFalse(number(100, "A", 101.1, "A"))

    def test_list_needs_every_part_and_nothing_else(self):
        q = {"answer": ["IRL540", "IRLZ34"], "unit": None}
        self.assertTrue(is_correct(q, reply(["irlz34", "IRL540"])))
        for got in (["IRL540"], ["IRL540", "IRLZ34", "IRF530"], ["IRL540", "IRLZ34N"]):
            self.assertFalse(is_correct(q, reply(got)))

    def test_score_answerable(self):
        q = {"answer": "A", "unit": None, "sources": [src("A", 2), src("B", 3)]}
        chunks = [src("A", 2), src("A", 2), src("C", 3)]
        got = score(q, chunks, reply("A", sources=[src("A", 2), src("C", 3)]))
        self.assertEqual(
            got, {"recall": [1, 2], "answer": [1, 1], "source": [1, 2], "refusal": [0, 0]}
        )
        # Từ chối câu có đáp án là sai, và không có nguồn nào để chấm
        got = score(q, chunks, EMPTY)
        self.assertEqual((got["answer"], got["source"]), ([0, 1], [0, 0]))

    def test_score_unanswerable(self):
        q = {"answer": None, "unit": None, "sources": []}
        self.assertEqual(score(q, [], EMPTY)["refusal"], [1, 1])
        self.assertEqual(score(q, [], reply(5, "A"))["refusal"], [0, 1])
        self.assertEqual(score(q, [], None)["refusal"], [0, 1])  # lỗi API không phải từ chối

    def test_summary_adds_counts_and_skips_missing_latency(self):
        a = {"recall": [1, 1], "answer": [1, 1], "source": [1, 1], "refusal": [0, 0]}
        b = {"recall": [0, 3], "answer": [0, 1], "source": [0, 0], "refusal": [0, 0]}
        rows = [{"scores": a, "seconds": s} for s in (1.0, 2.0, 9.0)]
        got = summarize([*rows, {"scores": b, "seconds": None}])
        self.assertEqual((got["recall"], got["answer"], got["seconds"]), ([3, 6], [3, 4], 2.0))

    def test_busy_server_is_retried_but_bad_request_is_not(self):
        def error(code):
            e = APIError.__new__(APIError)
            e.status_code, e.message = code, "lỗi giả"
            return e

        def call(*outcomes):
            with (
                patch.object(run_eval, "answer", side_effect=outcomes) as fake,
                patch.object(run_eval.time, "sleep"),
            ):
                got = run_eval.answer_timed("?", [], None, run_eval.Pacer())
            return got, fake.call_count

        (result, seconds, problem), calls = call(error(429), error(503), error(None), EMPTY)
        self.assertEqual((result, problem, calls), (EMPTY, None, 4))
        self.assertIsNotNone(seconds)
        (result, seconds, problem), calls = call(error(400), EMPTY)
        self.assertEqual((result, seconds, calls), (None, None, 1))
        self.assertIn("APIError", problem)
        self.assertEqual(call(*[error(503)] * 9)[1], run_eval.ATTEMPTS)

    def test_every_benchmark_answer_scores_as_correct(self):
        for line in QUESTIONS.read_text(encoding="utf-8").splitlines():
            q = json.loads(line)
            if q["answer"] is None:
                continue
            if q["unit"]:
                self.assertIsNotNone(parse_unit(q["unit"]), q["id"])
            self.assertTrue(is_correct(q, reply(q["answer"], q["unit"])), q["id"])


if __name__ == "__main__":
    unittest.main()
