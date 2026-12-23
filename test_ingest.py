import unittest

from ingest import chunk_page


def count(lines):
    return [len(line.split()) for line in lines]


class ChunkPageTest(unittest.TestCase):
    def test_size_overlap_and_nothing_lost(self):
        lines = [f"a{i} b{i}" for i in range(500)]
        chunks = [c.split("\n") for c in chunk_page("\n".join(lines), count)]
        self.assertTrue(all(sum(count(c)) <= 400 for c in chunks))
        rebuilt = chunks[0]
        for prev, cur in zip(chunks, chunks[1:]):
            self.assertEqual(prev[-25:], cur[:25])  # 25 dòng = 50 token
            rebuilt = rebuilt + cur[25:]
        self.assertEqual(rebuilt, lines)

    def test_short_and_empty_page(self):
        self.assertEqual(chunk_page(" x \n\n y ", count), ["x\ny"])
        self.assertEqual(chunk_page(" \n ", count), [])

    def test_very_long_line_is_split(self):
        words = [f"w{i}" for i in range(1000)]
        chunks = chunk_page(" ".join(words), count)
        self.assertTrue(all(len(c.split()) <= 400 for c in chunks))
        self.assertEqual(set(" ".join(chunks).split()), set(words))


if __name__ == "__main__":
    unittest.main()
