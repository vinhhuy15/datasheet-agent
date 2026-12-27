# datasheet-agent

Hỏi đáp thông số MOSFET trên 30 datasheet PDF. Câu trả lời luôn kèm mã linh kiện và số
trang; không đủ thông tin thì trả "không tìm thấy" thay vì đoán.

```
$ python src/ask.py "Rds(on) tối đa của IRLZ44N ở VGS = 5V?"
25 mΩ
Nguồn: IRLZ44N trang 2
```

## Cách hoạt động

1. `ingest.py` đọc PDF, cắt thành đoạn khoảng 400 token (không vượt qua trang), tạo vector
   bằng BGE-M3 và lưu vào Qdrant chạy trên máy.
2. `retrieve.py` tìm 5 đoạn gần nhất cho mỗi mã được nhắc trong câu hỏi. Không nhắc mã
   nào thì lấy 5 đoạn trong cả kho.
3. `ask.py` đưa các đoạn đó cho Gemini (`gemini-3.5-flash-lite`) và nhận về JSON gồm đáp
   án, đơn vị, nguồn. Mã không có trong kho bị chặn trước khi gọi Gemini.

## Kết quả (v0.1-baseline)

Bộ câu hỏi có 50 câu: 30 dev để phát triển, 20 test chỉ chạy một lần.

| | dev | test |
|---|---|---|
| Recall@5 (theo trang) | 32/42 (76%) | 23/28 (82%) |
| Đúng đáp án | 17/24 (71%) | **11/16 (69%)** |
| Đúng nguồn | 24/27 (89%) | 19/19 (100%) |
| Biết từ chối | 6/6 (100%) | 3/4 (75%) |
| Độ trễ trung vị | 2.2 s | 2.0 s |

Đúng đáp án theo loại câu:

| | lookup | compare | calc | filter |
|---|---|---|---|---|
| dev | 10/11 | 4/5 | 3/4 | 0/4 |
| test | 6/7 | 3/3 | 1/3 | 1/3 |

13 câu sai: 7 do không tìm được đoạn cần (6 là câu `filter`), 5 do đọc nhầm cột trong
bảng, 1 do tính sai. Chi tiết: [results/baseline_errors.md](results/baseline_errors.md).

Lưu ý khi đọc điểm:

- Đáp án do AI đọc từ PDF và kiểm tra bằng script, chưa có người soát lại từng câu.
- LLM không cho kết quả giống hệt mỗi lần. Cùng một cấu hình, dev từng ra 18/24 và 17/24.
- Bộ câu hỏi nhỏ, nên chênh một hai câu chưa nói lên điều gì.

## Cài đặt

Cần Python 3.12 và GPU NVIDIA hỗ trợ CUDA (đã chạy trên RTX 3050 4 GB).

```
python -m venv .venv
.venv\Scripts\activate
pip install torch==2.16.0 --index-url https://download.pytorch.org/whl/cu132
pip install pymupdf==2.3 sentence-transformers==6.3.0 qdrant-client==1.21.0 python-dotenv==1.2.4 google-genai==3.12.0
```

1. Chép `.env.example` thành `.env` và điền `GEMINI_API_KEY`.
2. PDF không nằm trong repo. Tải theo `data/sources.csv`: lưu mỗi `url` vào `data/pdf/`
   với tên ở cột `filename`.
3. Chạy `python src/ingest.py`.

## Chạy

```
python src/ask.py "câu hỏi"              # thêm --json để lấy kết quả dạng JSON
python src/run_eval.py                   # chấm 30 câu dev, khoảng 3 phút
cd src && python -m unittest             # test (cần PDF và đã chạy ingest)
```
