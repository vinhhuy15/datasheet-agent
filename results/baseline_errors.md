# Các câu sai ở v0.1-baseline

Lấy từ `baseline_dev.json` (7 câu) và `baseline_test.json` (6 câu). Nguyên nhân được đối
chiếu với đoạn text mà LLM thực sự nhận được.

| Nguyên nhân | dev | test | Tổng |
|---|---|---|---|
| Không tìm được đoạn cần | 5 | 2 | **7** |
| Đọc sai bảng | 2 | 3 | **5** |
| Tính sai | 0 | 1 | **1** |
| Nhầm đơn vị | 0 | 0 | 0 |
| Bịa số | 0 | 0 | 0 |

## Không tìm được đoạn cần

| Câu | Loại | Chuyện gì xảy ra |
|---|---|---|
| q017, q018, q019, q020 (dev), q042, q043 (test) | filter | Câu hỏi không nhắc mã nào và phải xét cả 30 con, trong khi chỉ lấy 5 đoạn. Không tìm được trang nào trong các trang cần. LLM trả "không tìm thấy". |
| q006 (dev) | lookup | Lấy đúng trang 1 của IRF530 nhưng nhầm đoạn: dòng "TC = 100 °C, 10 A" nằm ở đoạn khác của trang. Recall@5 vẫn tính là đạt vì chỉ đếm theo trang. |

## Đọc sai bảng

LLM có đủ số trong tay nhưng chọn nhầm cột. PDF được đọc thành mỗi ô một dòng và ô trống
biến mất, nên `44 | 53 | nC` không còn cho biết số nào là Typ, số nào là Max.

| Câu | Cần | Trả lời | Chuyện gì xảy ra |
|---|---|---|---|
| q022 (dev) | 145.2 mΩ·nC | 184.8 | 184.8 = 4.2 × 44: lấy Rds(on) Max (4.2) thay vì Typ (3.3). |
| q044 (test) | 19 mW | 24 mW | Lấy Qg Max (24 nC) thay vì Typ (19 nC). |
| q049 (test) | không tìm thấy | 76 nC | Datasheet chỉ ghi Typ, cột Max trống. LLM lấy Typ trả lời như Max. |
| q034 (test) | 25 A | 13 A | Bảng có hai cột theo kiểu vỏ (`25 \| 13`). 13 A không phải của vỏ TO-220. |
| q015 (dev) | STP55NF06L | IRLZ44N | Bảng của STP55NF06L bị trộn thành `0.016 \| 0.014 \| 0.020 \| 0.018`, khó biết số nào ứng với VGS = 5V. Câu này lúc đúng lúc sai giữa các lần chạy. |

## Tính sai

| Câu | Cần | Trả lời | Chuyện gì xảy ra |
|---|---|---|---|
| q046 (test) | 149 °C | 146 °C | Đoạn text ghi rõ RθJA = 62 °C/W, và 25 + 2 × 62 = 149. Không có số nào trong bảng dẫn tới 146, nên nhiều khả năng LLM nhẩm sai. |

## Hướng sửa

Chỉ chọn việc cần làm dựa trên câu dev. Câu test ghi ở đây để biết, không dùng để chỉnh.

1. `filter`: tra bảng thông số thay vì tìm đoạn văn (4 câu dev).
2. Đọc sai bảng: giữ tiêu đề cột đi kèm từng số khi trích bảng (q015, q022).
3. q006: đánh giá Recall theo đoạn thay vì theo trang, rồi mới chỉnh cách tìm.
