"""Cắt datasheet thành đoạn, tạo embedding BGE-M3, ghi vào Qdrant local.

    python src/ingest.py            # nạp lại toàn bộ từ đầu
    python src/ingest.py --show 10  # in ngẫu nhiên 10 đoạn đã lưu để soát
"""

import argparse
import csv
import random
import sys
from collections.abc import Callable
from io import TextIOWrapper
from pathlib import Path
from typing import TYPE_CHECKING

from qdrant_client import QdrantClient, models

from pdf_text import pdf_pages

if TYPE_CHECKING:
    from sentence_transformers import SentenceTransformer

ROOT = Path(__file__).parent.parent
PDF_DIR = ROOT / "data" / "pdf"
SOURCES = ROOT / "data" / "sources.csv"
QDRANT_DIR = ROOT / "data" / "qdrant"
COLLECTION = "datasheets"
MODEL = "BAAI/bge-m3"
CHUNK_TOKENS = 400
OVERLAP_TOKENS = 50
BATCH = 8

CountTokens = Callable[[list[str]], list[int]]


def _pieces(text: str, count: CountTokens, limit: int) -> list[tuple[str, int]]:
    """Các dòng có chữ kèm số token. Dòng dài quá limit thì tách đôi theo từ."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    out = []
    for line, n in zip(lines, count(lines) if lines else []):
        words = line.split()
        if n > limit and len(words) > 1:
            mid = len(words) // 2
            halves = " ".join(words[:mid]) + "\n" + " ".join(words[mid:])
            out += _pieces(halves, count, limit)
        else:
            out.append((line, n))
    return out


def chunk_page(
    text: str,
    count: CountTokens,
    size: int = CHUNK_TOKENS,
    overlap: int = OVERLAP_TOKENS,
) -> list[str]:
    """Cắt text của một trang ở ranh giới dòng, mỗi đoạn tối đa `size` token.

    Đoạn sau lặp lại tối đa `overlap` token cuối của đoạn trước.
    """
    pieces = _pieces(text, count, size - overlap)
    chunks = []
    start = 0
    while start < len(pieces):
        end, total = start, 0
        while end < len(pieces) and (end == start or total + pieces[end][1] <= size):
            total += pieces[end][1]
            end += 1
        chunks.append("\n".join(line for line, _ in pieces[start:end]))
        if end == len(pieces):
            break
        back, kept = end, 0
        while back - 1 > start and kept + pieces[back - 1][1] <= overlap:
            back -= 1
            kept += pieces[back][1]
        start = back
    return chunks


def build_chunks(count: CountTokens) -> list[dict]:
    """Payload {part, page, text} của mọi PDF trong sources.csv; page tính từ 1."""
    with SOURCES.open(encoding="utf-8", newline="") as f:
        sources = list(csv.DictReader(f))
    return [
        {"part": row["part"], "page": page, "text": f"{row['part']}\n{chunk}"}
        for row in sources
        for page, text in enumerate(pdf_pages(str(PDF_DIR / row["filename"])), 1)
        for chunk in chunk_page(text, count)
    ]


def load_model() -> "SentenceTransformer":
    """BGE-M3 fp16. Lúc nạp và lúc tìm phải dùng chung một model."""
    import torch
    from sentence_transformers import SentenceTransformer

    if not torch.cuda.is_available():
        sys.exit("Cần GPU CUDA để chạy BGE-M3 ở fp16.")
    return SentenceTransformer(
        MODEL, device="cuda", model_kwargs={"dtype": torch.float16}
    )


def ingest() -> None:
    model = load_model()

    def count(lines: list[str]) -> list[int]:
        ids = model.tokenizer(lines, add_special_tokens=False)["input_ids"]
        return [len(i) for i in ids]

    chunks = build_chunks(count)
    print(f"{len(chunks)} đoạn từ {len({c['part'] for c in chunks})} linh kiện")
    vectors = model.encode(
        [c["text"] for c in chunks],
        batch_size=BATCH,
        normalize_embeddings=True,
        show_progress_bar=True,
    )

    # Embedding xong mới xóa bản cũ, để lỗi giữa chừng không làm mất dữ liệu
    client = QdrantClient(path=str(QDRANT_DIR))
    try:
        if client.collection_exists(COLLECTION):
            client.delete_collection(COLLECTION)
        client.create_collection(
            COLLECTION,
            vectors_config=models.VectorParams(
                size=vectors.shape[1], distance=models.Distance.COSINE
            ),
        )
        client.upload_collection(
            COLLECTION, vectors=vectors, payload=chunks, ids=range(len(chunks))
        )
        saved = client.count(COLLECTION).count
    finally:
        client.close()
    if saved != len(chunks):
        sys.exit(f"Chỉ lưu được {saved}/{len(chunks)} đoạn.")
    print(f"Đã lưu {saved} đoạn vào {QDRANT_DIR}")


def show(n: int) -> None:
    client = QdrantClient(path=str(QDRANT_DIR))
    try:
        total = client.count(COLLECTION).count
        ids = random.sample(range(total), min(n, total))
        for point in client.retrieve(COLLECTION, ids):
            p = point.payload or {}
            print(f"===== #{point.id} | {p['part']} | trang {p['page']} =====")
            print(p["text"], end="\n\n")
    finally:
        client.close()


if __name__ == "__main__":
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--show", type=int, metavar="N", help="in N đoạn ngẫu nhiên")
    args = parser.parse_args()
    if args.show:
        show(args.show)
    else:
        ingest()
