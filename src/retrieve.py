"""Tìm các đoạn datasheet gần nghĩa nhất với câu hỏi.

    python src/retrieve.py "Rds(on) tối đa của IRLZ44N ở VGS = 5V?"
"""

import sys
from functools import cache
from io import TextIOWrapper
from typing import Any

from qdrant_client import QdrantClient

from ingest import COLLECTION, QDRANT_DIR, load_model

TOP_K = 5

# Nạp model mất vài giây, nên chỉ nạp một lần cho mọi câu hỏi
_model = cache(load_model)


def retrieve(question: str, k: int = TOP_K) -> list[dict[str, Any]]:
    """k đoạn gần nhất, xếp từ gần đến xa: {part, page, text, score}."""
    vector = _model().encode(
        question, normalize_embeddings=True, show_progress_bar=False
    )
    # Mở rồi đóng ngay: Qdrant local chỉ cho một chương trình dùng mỗi lúc
    client = QdrantClient(path=str(QDRANT_DIR))
    try:
        points = client.query_points(COLLECTION, query=vector.tolist(), limit=k).points
    finally:
        client.close()
    return [{**(p.payload or {}), "score": p.score} for p in points]


if __name__ == "__main__":
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) != 2:
        sys.exit('Cách dùng: python src/retrieve.py "câu hỏi"')
    for i, chunk in enumerate(retrieve(sys.argv[1]), 1):
        print(f"[{i}] {chunk['part']} trang {chunk['page']} (điểm {chunk['score']:.3f})")
        print("    " + " | ".join(chunk["text"].splitlines()[1:9]))
