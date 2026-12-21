# Data collection

## Quy trình
1. Mỗi người kiểm tra nguồn, điều khoản/robots.txt/quyền truy cập. Chỉ thu dữ liệu công khai được phép; không vượt chặn, không thu dữ liệu cá nhân. Tôn trọng giới hạn tốc độ, dừng nếu bị từ chối.
2. Lấy danh mục, URL sản phẩm/biến thể, thông số kỹ thuật và **giá bán công khai không có điều kiện**. Giữ raw theo nguồn và ngày. Ghi lỗi và số mẫu hợp lệ/thiếu.
3. Map từng dòng sang header `data/schema_template.csv`, dùng đơn vị trong `docs/DATA_SCHEMA.md`; ID canonical phối hợp TV2. Bàn giao `data/interim/<retailer>.csv`, không bỏ raw.
4. TV2 hợp nhất, kiểm tra trùng và làm sạch. Chỉ dataset chuẩn mới dùng vào validation/split. Không lấy dataset có sẵn từ Kaggle/UCI/Hugging Face.

## Nguồn ứng viên (chưa thử crawler và chưa xác nhận quyền/số lượng)
| Nguồn | URL tham khảo | Người khảo sát dự kiến |
|---|---|---|
| CellphoneS | https://cellphones.com.vn/mobile.html | TV2 |
| Hoàng Hà Mobile | https://hoanghamobile.com/dien-thoai-di-dong | TV2 |
| Thế Giới Di Động | https://www.thegioididong.com/dtdd | TV3 |
| Viettel Store | https://viettelstore.vn/dien-thoai | TV3 |
| FPT Shop | https://fptshop.com.vn/dien-thoai | TV4 |
| Di Động Việt | https://didongviet.vn/ | TV4 |

Ưu tiên một nguồn khả thi mỗi người; mở rộng khi thiếu mẫu. Requests/BeautifulSoup cho HTML tĩnh, Playwright nếu nội dung động và được phép. Nếu cần Playwright, chạy `uv run playwright install chromium` (sau cài dependencies). Không dùng script vượt xác thực/CAPTCHA hoặc giới hạn truy cập.

## Báo cáo nguồn
Mỗi người điền `source_log_template.csv` (copy sang file riêng), ghi số URL hợp lệ, số variant, số dòng, missing, thời gian, phương pháp và trạng thái quyền truy cập. `crawler_template.py` là khung ghi CSV, chưa thực hiện network. Copy thành `crawl_<retailer>.py` và hoàn thiện.

## FPT Shop (TV4)

The FPT collector checks `robots.txt`, reads the phone sitemap, uses a 2.5-second base delay with jitter and bounded request timeouts, records per-URL events/raw offers, and merges the interim CSV atomically. Continue with `--resume-from <events.jsonl>`; completed URLs are filtered before the batch limit. `--dry-run` refreshes and saves inventory without requesting product pages. Stop on 403, 429, 503, CAPTCHA or challenge. Raw runs remain local and should not be pushed with Git.

```powershell
uv run python data/collection/crawl_fptshop.py crawl --limit 50 --resume-from data/raw/fptshop/<run_id>/events.jsonl --tos-confirmed
uv run python -m smartprice.validate data/interim/fptshop.csv --pilot
```

The source log and `fptshop_expansion_gate_20261221.md` contain the latest inventory, batch counts, missing rates and collection scope.
