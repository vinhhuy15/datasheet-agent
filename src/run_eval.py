"""Chấm điểm hệ thống hỏi đáp bằng data/questions.jsonl.

    python src/run_eval.py               # 30 câu dev
    python src/run_eval.py --split test  # chỉ chạy khi đã làm xong hết

Chi tiết từng câu được lưu vào results/ để so các lần chạy với nhau.
"""

import argparse
import json
import re
import sys
import time
import unicodedata
from datetime import datetime
from io import TextIOWrapper
from statistics import median
from typing import Any

from google import genai
from google.genai import types

from ask import LLM, NOT_FOUND, APIError, answer, connect, format_result
from ingest import ROOT
from retrieve import TOP_K, retrieve

QUESTIONS = ROOT / "data" / "questions.jsonl"
RESULTS = ROOT / "results"
TOLERANCE = 0.01

CALLS_PER_MINUTE = 14  # gói miễn phí cho 15
ATTEMPTS = 5
RETRY_WAIT = 20  # giây
RETRY_CODES = {None, 429, 500, 502, 503, 504}

# --- Đổi đơn vị ---

PREFIXES = {"p": 1e-12, "n": 1e-9, "μ": 1e-6, "u": 1e-6, "m": 1e-3, "": 1.0, "k": 1e3, "M": 1e6}
UNIT = re.compile(r"([pnμumkM]?)(Ω|°C|A|V|W|C|F|J|s|Hz)")


def parse_unit(unit: str | None) -> tuple[float, tuple[str, ...]] | None:
    """Hệ số nhân và đơn vị gốc: "mΩ" → (0.001, ("Ω",)). Đơn vị lạ thì None."""
    # NFKC gộp các ký tự nhìn giống nhau: µ/μ, Ω (ohm)/Ω (omega), ℃/°C
    text = unicodedata.normalize("NFKC", unit or "").strip()
    text = re.sub(r"ohms?", "Ω", text, flags=re.IGNORECASE)
    top, _, bottom = text.partition("/")
    factor, names = 1.0, []
    for part, sign in ((top, 1), (bottom, -1)):
        for token in re.split(r"[\s·⋅×*.]+", part.strip()) if part else []:
            # Chênh 1 K bằng chênh 1 °C
            match = UNIT.fullmatch("°C" if token == "K" else token)
            if not match:
                return None
            factor *= PREFIXES[match[1]] ** sign
            names.append(match[2] if sign == 1 else "/" + match[2])
    return (factor, tuple(sorted(names))) if names else None


# --- Chấm một câu ---


def same_number(expected: float, unit: str, got: Any, got_unit: str | None) -> bool:
    want, have = parse_unit(unit), parse_unit(got_unit)
    if want is None:
        raise ValueError(f"questions.jsonl có đơn vị lạ: {unit}")
    if have is None or want[1] != have[1]:
        return False
    try:
        value = float(got) * have[0] / want[0]
    except (TypeError, ValueError):
        return False
    return abs(value - expected) <= TOLERANCE * abs(expected)


def is_correct(question: dict[str, Any], result: dict[str, Any]) -> bool:
    expected, got = question["answer"], result["answer"]
    if not result["found"]:
        return False
    if isinstance(expected, (int, float)):
        return same_number(expected, question["unit"], got, result["unit"])

    def parts(value: Any) -> set[str]:
        values = value if isinstance(value, list) else [value]
        return {str(v).strip().upper() for v in values}

    return parts(expected) == parts(got)


def pages(items: list[dict[str, Any]]) -> set[tuple[str, int]]:
    return {(i["part"], i["page"]) for i in items}


def score(
    question: dict[str, Any], chunks: list[dict[str, Any]], result: dict[str, Any] | None
) -> dict[str, Any]:
    """Mỗi chỉ số là [đạt, tổng]. result None nghĩa là gọi API hỏng, tính là sai."""
    needed, cited = pages(question["sources"]), pages(result["sources"] if result else [])
    answerable = question["answer"] is not None
    correct = result is not None and answerable and is_correct(question, result)
    refused = result is not None and not result["found"]
    return {
        "recall": [len(needed & pages(chunks)), len(needed)],
        "answer": [int(correct), int(answerable)],
        # Câu không có đáp án mà vẫn trả lời đã bị trừ ở refusal
        "source": [len(cited & needed), len(cited)] if answerable else [0, 0],
        "refusal": [int(refused and not answerable), int(not answerable)],
    }


# --- Chạy ---


class Pacer:
    """Giãn các lần gọi để không vượt giới hạn số lượt mỗi phút."""

    def __init__(self) -> None:
        self.next_call = 0.0

    def wait(self) -> None:
        time.sleep(max(0.0, self.next_call - time.monotonic()))
        self.next_call = time.monotonic() + 60 / CALLS_PER_MINUTE


def answer_timed(
    question: str, chunks: list[dict[str, Any]], client: genai.Client, pacer: Pacer
) -> tuple[dict[str, Any] | None, float | None, str | None]:
    """(kết quả, số giây của lần gọi thành công, lỗi)."""
    for attempt in range(1, ATTEMPTS + 1):
        pacer.wait()
        start = time.perf_counter()
        try:
            return answer(question, chunks, client), time.perf_counter() - start, None
        except Exception as e:  # một câu hỏng không được làm mất kết quả các câu khác
            # status_code None là mất kết nối hoặc quá giờ
            retry = isinstance(e, APIError) and e.status_code in RETRY_CODES
            if not retry or attempt == ATTEMPTS:
                return None, None, f"{type(e).__name__}: {e}"[:300]
        time.sleep(RETRY_WAIT)
    raise AssertionError("không tới được đây")


def run(questions: list[dict[str, Any]], client: genai.Client) -> list[dict[str, Any]]:
    retrieve("khởi động")  # nạp model trước để không tính vào độ trễ
    pacer = Pacer()
    rows = []
    for i, q in enumerate(questions, 1):
        print(f"\r{i}/{len(questions)}", end="", file=sys.stderr, flush=True)
        start = time.perf_counter()
        chunks = retrieve(q["question"])
        search_seconds = time.perf_counter() - start
        result, seconds, error = answer_timed(q["question"], chunks, client, pacer)
        rows.append({
            **q,
            "result": result,
            "error": error,
            "retrieved": [{k: c[k] for k in ("part", "page", "score")} for c in chunks],
            "seconds": None if seconds is None else round(search_seconds + seconds, 2),
            "scores": score(q, chunks, result),
        })
    print(file=sys.stderr)
    return rows


# --- Báo cáo ---

COLUMNS = {
    "recall": f"Recall@{TOP_K}",  # TOP_K đoạn cho mỗi mã được nhắc, xem retrieve()
    "answer": "Đúng đáp án",
    "source": "Đúng nguồn",
    "refusal": "Biết từ chối",
}


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    summary: dict[str, Any] = {
        name: [sum(r["scores"][name][i] for r in rows) for i in (0, 1)] for name in COLUMNS
    }
    seconds = [r["seconds"] for r in rows if r["seconds"] is not None]
    summary["seconds"] = round(median(seconds), 2) if seconds else None
    return {"questions": len(rows), **summary}


def table(summaries: dict[str, dict[str, Any]]) -> str:
    lines = [["Loại câu", "Số câu", *COLUMNS.values(), "Độ trễ"]]
    for name, s in summaries.items():
        cells = [f"{a}/{b} ({a / b:.0%})" if b else "-" for a, b in (s[c] for c in COLUMNS)]
        latency = "-" if s["seconds"] is None else f"{s['seconds']:.1f}s"
        lines.append([name, str(s["questions"]), *cells, latency])
    widths = [max(map(len, column)) for column in zip(*lines)]
    return "\n".join("  ".join(c.ljust(w) for c, w in zip(line, widths)) for line in lines)


def describe_miss(row: dict[str, Any]) -> str:
    want = row["answer"] if row["answer"] is not None else NOT_FOUND
    want = ", ".join(want) if isinstance(want, list) else f"{want} {row['unit'] or ''}"
    got = row["error"] or format_result(row["result"]).replace("\n", " | ")
    a, b = row["scores"]["recall"]
    return (
        f"{row['id']} [{row['type']}] {row['question']}\n"
        f"    cần: {want.strip()}\n    ra:  {got}\n    tìm được {a}/{b} trang cần"
    )


def main() -> None:
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    if isinstance(sys.stderr, TextIOWrapper):
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=["dev", "test"], default="dev")
    parser.add_argument("--name", help="lưu thành results/<name>_<split>.json")
    args = parser.parse_args()
    split = args.split

    lines = QUESTIONS.read_text(encoding="utf-8").splitlines()
    questions = [q for q in map(json.loads, lines) if q["split"] == split]
    # Thư viện tự gọi lại ngầm khi lỗi, làm sai độ trễ. Tắt đi, answer_timed tự lo.
    client = connect(types.HttpOptions(retry_options=types.HttpRetryOptions(attempts=1)))
    rows = run(questions, client)

    kinds = dict.fromkeys(r["type"] for r in rows)
    summaries = {k: summarize([r for r in rows if r["type"] == k]) for k in kinds}
    summaries["TỔNG"] = summarize(rows)

    misses = [r for r in rows if not (r["scores"]["answer"][0] or r["scores"]["refusal"][0])]
    if misses:
        print("Các câu sai:\n" + "\n".join(map(describe_miss, misses)) + "\n")
    print(table(summaries))

    broken = [r["id"] for r in rows if r["error"]]
    now = datetime.now()
    RESULTS.mkdir(exist_ok=True)
    # Có câu lỗi API thì điểm không dùng được, đừng ghi đè lên bản có tên
    named = args.name and not broken
    path = RESULTS / (
        f"{args.name}_{split}.json" if named else f"{split}-{now:%Y%m%d-%H%M%S}.json"
    )
    report = {"time": now.isoformat(timespec="seconds"), "split": split, "model": LLM,
              "top_k": TOP_K, "summary": summaries, "questions": rows}
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nChi tiết: {path.relative_to(ROOT)}")

    if broken:
        sys.exit(f"CẢNH BÁO: {len(broken)} câu bị lỗi khi gọi Gemini ({', '.join(broken)}), "
                 "đang tính là sai. Đừng dùng điểm này để so sánh.")


if __name__ == "__main__":
    main()
