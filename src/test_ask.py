import unittest

from ask import LLMAnswer, answer, build_input, format_result, to_result

CHUNKS = [
    {"part": "IRLZ44N", "page": 2, "text": "IRLZ44N\na"},
    {"part": "IRLZ34", "page": 1, "text": "IRLZ34\nb"},
    {"part": "IRLZ44N", "page": 2, "text": "IRLZ44N\nc"},
]
EMPTY = {"answer": None, "unit": None, "sources": [], "found": False}


def result(**kw):
    raw = {"found": True, "sources": [1], "answer": 25, "unit": "mΩ", **kw}
    return to_result(LLMAnswer.model_validate(raw), CHUNKS)


class AskTest(unittest.TestCase):
    def test_chunk_numbers_become_part_and_page(self):
        got = result(sources=[1, 3])  # hai đoạn cùng một trang chỉ ghi một lần
        self.assertEqual(got["sources"], [{"part": "IRLZ44N", "page": 2}])
        self.assertEqual(format_result(got), "25 mΩ\nNguồn: IRLZ44N trang 2")

    def test_answer_without_real_source_is_rejected(self):
        for sources in ([], [0], [-1], [4]):
            self.assertEqual(result(sources=sources), EMPTY)

    def test_unknown_part_never_reaches_the_llm(self):
        # client None: nếu có gọi LLM thì test đã nổ
        self.assertEqual(answer("Rds(on) của IRLZ34N?", CHUNKS, None), EMPTY)

    def test_not_found(self):
        self.assertEqual(result(found=False), EMPTY)
        self.assertEqual(format_result(EMPTY), "không tìm thấy")

    def test_part_list_answer(self):
        got = result(answer=["IRLZ44N", "IRLZ34"], unit=None, sources=[1, 2])
        self.assertEqual(
            format_result(got),
            "IRLZ44N, IRLZ34\nNguồn: IRLZ44N trang 2; IRLZ34 trang 1",
        )

    def test_input_labels_every_chunk(self):
        text = build_input("hỏi gì?", CHUNKS)
        self.assertIn("[2] IRLZ34, trang 1", text)
        self.assertTrue(text.endswith("Câu hỏi: hỏi gì?"))


if __name__ == "__main__":
    unittest.main()
