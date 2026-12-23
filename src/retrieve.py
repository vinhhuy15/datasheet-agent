"""Tìm các đoạn datasheet gần nghĩa nhất với câu hỏi.

Câu hỏi nhắc mã nào thì chỉ tìm trong datasheet của mã đó: các mã gần giống nhau
(IRLZ44N, IRFZ44N) có vector gần như nhau nên rất dễ lấy nhầm con.

    python src/retrieve.py "Rds(on) tối đa của IRLZ44N ở VGS = 5V?"
"""

import csv
import re
import sys
from functools import cache
from io import TextIOWrapper
from typing import Any

from qdrant_client import QdrantClient, models

from ingest import COLLECTION, QDRANT_DIR, SOURCES, load_model

TOP_K = 5

# Ít nhất 2 chữ cái rồi 2 chữ số (IRF540N, AO3400), hoặc kiểu 2N7002
PART_LIKE = re.compile(r"[A-Z]{2,}\d{2,}[A-Z0-9]*|\dN\d{3,}[A-Z]*")
# Cũng có dạng đó nhưng là kiểu vỏ, tiêu chuẩn, hoặc thông số viết liền (VGS10V)
NOT_A_PART = re.compile(
    r"(TO|SOT|SOIC|SO|SC|DFN|QFN|PQFN|LFPAK|AEC|IEC|ISO"
    r"|VGS|VDS|VDD|VSD|VTH|RDS|ID|IDS|IDM|IDSS|IGSS|EAS|QG|QGS|QGD|TA|TC|TJ)\d"
)

# Nạp model mất vài giây, nên chỉ nạp một lần cho mọi câu hỏi
_model = cache(load_model)


def _only(part: str) -> models.Filter:
    match = models.MatchValue(value=part)
    return models.Filter(must=[models.FieldCondition(key="part", match=match)])


@cache
def known_parts() -> frozenset[str]:
    with SOURCES.open(encoding="utf-8", newline="") as f:
        return frozenset(row["part"] for row in csv.DictReader(f))


def _words(question: str) -> list[str]:
    # PbF chỉ là hậu tố "không chì" khi đặt hàng, vẫn là cùng một con
    words = re.findall(r"[A-Z0-9]+", question.upper())
    return list(dict.fromkeys(w.removesuffix("PBF") for w in words))


def find_parts(question: str) -> list[str]:
    """Các mã có trong kho được nhắc tới, theo thứ tự xuất hiện.

    So nguyên cả từ, nên IRLZ34N (không có trong kho) không bị nhận thành IRLZ34.
    """
    return [w for w in _words(question) if w in known_parts()]


def find_unknown_parts(question: str) -> list[str]:
    """Các từ trông như mã linh kiện nhưng không có trong kho."""
    return [
        w
        for w in _words(question)
        if PART_LIKE.fullmatch(w) and not NOT_A_PART.match(w) and w not in known_parts()
    ]


def retrieve(question: str, k: int = TOP_K) -> list[dict[str, Any]]:
    """Các đoạn gần nhất: {part, page, text, score}.

    Lấy k đoạn cho mỗi mã được nhắc tới; không nhắc mã nào thì k đoạn trong cả kho.
    """
    vector = _model().encode(
        question, normalize_embeddings=True, show_progress_bar=False
    )
    # Mở rồi đóng ngay: Qdrant local chỉ cho một chương trình dùng mỗi lúc
    client = QdrantClient(path=str(QDRANT_DIR))
    try:
        points = [
            point
            for part in find_parts(question) or [None]
            for point in client.query_points(
                COLLECTION,
                query=vector.tolist(),
                query_filter=_only(part) if part else None,
                limit=k,
            ).points
        ]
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
