"""Hỏi đáp trên datasheet: tìm đoạn, đưa cho Gemini, trả câu trả lời có nguồn.

    python src/ask.py "Rds(on) tối đa của IRLZ44N ở VGS = 5V?"
    python src/ask.py --json "..."   # in JSON để chấm tự động

Model này đã bỏ tham số temperature (gửi vào không có tác dụng), nên không đặt
temperature 0 được: chạy lại cùng một câu vẫn có thể ra khác.
"""

import argparse
import json
import os
import sys
from io import TextIOWrapper
from typing import Any

from dotenv import load_dotenv
from google import genai
from google.genai import types

# client.interactions ném họ lỗi riêng này, errors.APIError công khai không bắt được
from google.genai._interactions import APIError
from pydantic import BaseModel, Field, ValidationError

from ingest import ROOT
from retrieve import find_unknown_parts, retrieve

LLM = "gemini-3.5-flash-lite"
NOT_FOUND = "không tìm thấy"
NO_ANSWER = {"answer": None, "unit": None, "sources": [], "found": False}

SYSTEM = """\
Bạn trả lời câu hỏi về MOSFET, chỉ dựa vào các đoạn datasheet được cấp.

- Không dùng kiến thức có sẵn và không đoán. Thiếu thông tin thì trả found = false,
  answer = null, unit = null, sources = [].
- Mỗi đoạn mở đầu bằng số thứ tự, mã linh kiện và số trang. Chỉ lấy số liệu từ đoạn
  có đúng mã được hỏi; mã gần giống (khác một ký tự) là linh kiện khác.
- Điều kiện đo trong câu hỏi (VGS, nhiệt độ...) phải khớp với datasheet. Datasheet
  không ghi điều kiện đó thì là không tìm thấy; không nội suy, không lấy mức gần nhất.
- Dòng ID mà mạch đang chạy không phải điều kiện đo: Rds(on) đo ở dòng ID khác vẫn dùng
  được để tính, miễn đúng VGS và nhiệt độ.
- Phân biệt Min, Typ và Max. Cột được hỏi bị bỏ trống thì là không tìm thấy, không lấy
  cột khác thay thế. Bảng đã bị tách mỗi ô một dòng, nên hãy dò theo thứ tự tiêu đề cột.
- Được tính toán từ các số có trong đoạn nếu câu hỏi yêu cầu.
- answer: số nếu hỏi giá trị; mã linh kiện nếu hỏi con nào; danh sách mã nếu hỏi những
  con nào. Không kèm đơn vị trong answer.
- unit: đơn vị của answer, hoặc null nếu answer là mã linh kiện. Đổi điện trở dẫn
  Rds(on) sang mΩ; đại lượng khác giữ đơn vị của datasheet.
- sources: số thứ tự của những đoạn thật sự chứa số liệu đã dùng.
"""


class LLMAnswer(BaseModel):
    """Đúng những gì LLM phải trả. sources là số thứ tự đoạn, không phải số trang."""

    found: bool
    sources: list[int] = Field(description="Số thứ tự các đoạn đã dùng, từ 1")
    answer: float | str | list[str] | None
    unit: str | None


def build_input(question: str, chunks: list[dict[str, Any]]) -> str:
    blocks = [
        f"[{i}] {c['part']}, trang {c['page']}\n{c['text']}"
        for i, c in enumerate(chunks, 1)
    ]
    return "\n\n---\n\n".join(blocks) + f"\n\n---\n\nCâu hỏi: {question}"


def to_result(raw: LLMAnswer, chunks: list[dict[str, Any]]) -> dict[str, Any]:
    """Đổi số thứ tự đoạn thành mã + trang.

    Câu trả lời không dẫn được đoạn nào đã cấp thì coi như không tìm thấy.
    """
    sources = []
    for i in raw.sources:
        if 1 <= i <= len(chunks):
            source = {"part": chunks[i - 1]["part"], "page": chunks[i - 1]["page"]}
            if source not in sources:
                sources.append(source)
    if not raw.found or raw.answer is None or not sources:
        return dict(NO_ANSWER)
    return {"answer": raw.answer, "unit": raw.unit, "sources": sources, "found": True}


def connect(http_options: types.HttpOptions | None = None) -> genai.Client:
    load_dotenv(ROOT / ".env")
    if not (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")):
        sys.exit("Chưa có GEMINI_API_KEY. Chép .env.example thành .env rồi điền key.")
    return genai.Client(http_options=http_options)


def answer(
    question: str, chunks: list[dict[str, Any]], client: genai.Client
) -> dict[str, Any]:
    """{answer, unit, sources: [{part, page}], found}"""
    # Chặn bằng code: chỉ dặn trong prompt thì LLM có lúc lấy số của mã gần giống
    if find_unknown_parts(question):
        return dict(NO_ANSWER)
    interaction = client.interactions.create(
        model=LLM,
        system_instruction=SYSTEM,
        input=build_input(question, chunks),
        generation_config={"thinking_level": "low"},
        response_format={
            "type": "text",
            "mime_type": "application/json",
            "schema": LLMAnswer.model_json_schema(),
        },
        store=False,
    )
    if interaction.status != "completed" or not interaction.output_text:
        raise RuntimeError(f"Gemini không trả lời xong (status: {interaction.status})")
    return to_result(LLMAnswer.model_validate_json(interaction.output_text), chunks)


def ask(question: str, client: genai.Client) -> dict[str, Any]:
    return answer(question, retrieve(question), client)


def format_result(result: dict[str, Any]) -> str:
    if not result["found"]:
        return NOT_FOUND
    value = result["answer"]
    if isinstance(value, float):
        value = f"{value:.10g}"
    elif isinstance(value, list):
        value = ", ".join(value)
    sources = "; ".join(f"{s['part']} trang {s['page']}" for s in result["sources"])
    return f"{value} {result['unit'] or ''}".strip() + f"\nNguồn: {sources}"


def main() -> None:
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    if isinstance(sys.stderr, TextIOWrapper):
        sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser()
    parser.add_argument("question", help="câu hỏi về linh kiện")
    parser.add_argument("--json", action="store_true", help="in kết quả dạng JSON")
    args = parser.parse_args()

    client = connect()
    try:
        result = ask(args.question, client)
    except APIError as e:
        sys.exit(f"Gemini báo lỗi: {e.message}")
    except (RuntimeError, ValidationError) as e:
        sys.exit(f"Không đọc được câu trả lời: {e}")
    print(json.dumps(result, ensure_ascii=False) if args.json else format_result(result))


if __name__ == "__main__":
    main()
