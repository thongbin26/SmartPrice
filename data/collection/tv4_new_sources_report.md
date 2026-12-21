# TV4 — khảo sát và pilot nguồn mới (2026-12-18–19)

## Phạm vi và quyết định nguồn

Đây là báo cáo nguồn mới tại cổng pilot XTmobile (snapshot 2026-12-18–19). FPT Shop được remap/audit và chạy pilot giới hạn sau đó; kết quả mới nhất nằm trong [FPT quality report](fptshop_quality_report.md). Chưa mở rộng crawl quy mô lớn và chưa có cơ sở để khẳng định mục tiêu 1.000 dòng.

| Nguồn | robots / cơ chế trang | Kết luận và rủi ro dữ liệu |
|---|---|---|
| Di Động Thông Minh | `robots.txt` tải được; homepage và `/dien-thoai` được phép; không khai báo `Crawl-delay`, script dùng 2,5–4 giây/request. Trang category và trang máy trả SSR HTML tiếng Việt. | **Không đủ điều kiện làm retailer trong schema này.** [Quy chế hoạt động](https://didongthongminh.vn/quy-che-hoat-dong) mô tả DĐTM là nền tảng kết nối cửa hàng độc lập; giá do từng cửa hàng đăng, phụ thuộc khu vực và cửa hàng xác nhận. Vì vậy giá không gắn với một retailer duy nhất. Danh mục còn trộn máy mới/cũ và hàng nội địa. Không tạo crawler/CSV bán hàng cho nguồn này. |
| XTmobile | `robots.txt` khai báo sitemap index có 7 sitemap con; homepage và `/dien-thoai` được phép; không khai báo `Crawl-delay`, script dùng 2,5–4 giây/request. HTML sản phẩm SSR có giá hiện hành và phần **Thông số kỹ thuật** trong DOM; đủ dùng `requests + BeautifulSoup`, không cần Playwright. | **Đạt điều kiện pilot có điều kiện.** Trang sản phẩm có dung lượng, giá và màu trong cùng một trang; một số lựa chọn màu có nhãn `Likenew`, nên giữ bộ lọc trạng thái chặt và không nhân bản theo màu. Giá được lấy từ giá hiện hành cạnh nhãn `Giá sản phẩm`, bỏ giá gạch và các giá trả góp/ưu đãi riêng. Ví dụ trang [iPhone 17 Pro Max](https://www.xtmobile.vn/iphone-17-pro-max) công bố giá theo dung lượng, bảng thông số và cam kết máy mới/chính hãng. |

XTmobile không có liên kết ToS riêng được phát hiện trong footer khảo sát; đã kiểm tra các chính sách sản phẩm/đổi trả và chạy pilot theo cờ `--tos-confirmed` được yêu cầu lúc đó. **Cập nhật 2026-12-21:** [quy chế công bố](https://www.xtmobile.vn/chinh-sach-bao-mat-thong-tin) yêu cầu sự đồng ý cho sao chép/phân phối dịch vụ; cờ cũ không đủ căn cứ về quyền thu thập tự động và tái sử dụng dataset. Nguồn bị chặn mở rộng cho đến khi có cấp quyền được ghi nhận trong [báo cáo gate](source_selection_gate_20261221.md). Dừng ngay nguồn nếu gặp 403/429/503, CAPTCHA hoặc challenge.

## Kết quả pilot XTmobile

Đã chọn 25 URL trực tiếp từ các danh mục điện thoại/hãng được phát hiện trong HTML; kết quả gồm 19 dòng sạch, 10 `model_family_id`, 2 hãng (`Apple`: 13, `Samsung`: 6), tương đương 0,76 dòng/URL. Sáu URL Samsung bị bỏ qua do trang sản phẩm có biến thể mang nhãn `Likenew`; đây là tín hiệu tình trạng trong cùng vùng biến thể nên crawler loại cả trang để tránh lấy nhầm màu/giá máy cũ. Không có `fetch_error`, lỗi HTTP, robots skip hay trang không có giá trong mẫu 25 URL.

`data/interim/xtmobile.csv` có UTF-8 BOM và đúng 26 cột `COLUMNS`. `smartprice.validate --pilot` **PASS**. `smartprice.split --pilot --out-dir data/splits_pilot_xtmobile_v3` **PASS**, không rò rỉ family (train 13 dòng/6 family; calibration 3/2; test 3/2). Audit pilot: 0 non-NFC, 0 sentinel rỗng giả, 0 trùng `offer_id`, `(retailer, variant_id)` hoặc `source_url`; 0 `brand != Apple && os == iOS`; 0 nhãn phân giải lọt vào `screen_type`; 0 dấu hiệu máy cũ trong URL/title; 0 mẫu email/điện thoại trong CSV và `raw_records.jsonl`.

### Tỷ lệ thiếu theo 26 cột

| Cột | Thiếu | Cột | Thiếu |
|---|---:|---|---:|
| `offer_id` | 0.0% | `model_family_id` | 0.0% |
| `variant_id` | 0.0% | `model_name` | 0.0% |
| `brand` | 0.0% | `chipset` | 10.5% |
| `ram_gb` | 0.0% | `storage_gb` | 0.0% |
| `screen_size` | 0.0% | `screen_type` | 0.0% |
| `resolution_width` | 0.0% | `resolution_height` | 0.0% |
| `refresh_rate` | 89.5% | `rear_camera_mp` | 36.8% |
| `front_camera_mp` | 47.4% | `battery_mah` | 0.0% |
| `charging_watt` | 10.5% | `has_5g` | 0.0% |
| `has_ois` | 21.1% | `is_foldable` | 100.0% |
| `os` | 0.0% | `release_year` | 100.0% |
| `retailer` | 0.0% | `collected_at` | 0.0% |
| `source_url` | 0.0% | `sale_price_vnd` | 0.0% |

Các ô không được bảng thông số công bố để trống, gồm `release_year` và `is_foldable`; không điền suy đoán. Hai dòng thiếu `chipset` là model không công bố giá trị đó trong bảng thông số đã đọc. Màn hình, độ phân giải, RAM/ROM, pin, OS và 5G có đủ ở pilot này.

### Mẫu 5 dòng đầu

| Family | Biến thể | Model | Giá (VNĐ) |
|---|---|---|---:|
| `iphone-16` | `iphone-16-8gb-128gb` | iPhone 16 128GB (VN/A) | 18.699.000 |
| `iphone-16-plus` | `iphone-16-plus-8gb-128gb` | iPhone 16 Plus 128GB (VN/A) | 22.599.000 |
| `iphone-16-pro` | `iphone-16-pro-8gb-128gb` | iPhone 16 Pro 128GB (VN/A) | 24.599.000 |
| `iphone-16-pro` | `iphone-16-pro-8gb-256gb` | iPhone 16 Pro 256GB (VN/A) | 27.499.000 |
| `iphone-16-pro-max` | `iphone-16-pro-max-8gb-256gb` | iPhone 16 Pro Max 256GB (VN/A) | 29.999.000 |

### Giá, ngoại lệ và chuẩn hóa

| Thống kê giá (VNĐ) | Giá trị |
|---|---:|
| count | 19 |
| mean | 27.261.684 |
| median | 25.099.000 |
| std | 14.654.994 |
| min | 7.499.000 |
| Q1 | 15.499.000 |
| Q3 | 35.599.000 |
| max | 60.899.000 |
| IQR | 20.100.000 |
| MAD | 12.800.000 |

Kiểm tra trong family đánh dấu iPhone 17 Pro Max 2TB, giá 60.899.000, lệch hơn 30% so với median family. Đã đối chiếu trang XTmobile: đây là giá công khai của bản 2TB, tăng theo dung lượng và không phải giá máy cũ. Samsung Galaxy A57 có hai cấu hình cùng ROM 256GB: RAM 12GB giá 12.299.000 và RAM 8GB giá 10.499.000; chênh lệch phù hợp khác RAM, không phải đảo giá ROM. Hai trường hợp được giữ và ghi chú, không có ngoại lệ cần bỏ sau khi đối chiếu.

`unmatched_labels` còn lại chủ yếu là nhãn không thuộc 19 feature chuẩn như Bluetooth, GPU, GPS, trọng lượng, cổng kết nối, bảo mật, NFC, SIM, video call và các tiêu đề nhóm. Nhãn `Chipset (hãng SX CPU)`, `Màn hình rộng`, `Công nghệ pin`, `Dung lượng pin` và các hàng `Độ phân giải` được map riêng theo đúng bảng specs. Giá RAM/ROM được tách khỏi màu; `1 TB = 1024 GB`; RAM iPhone chỉ lấy khi bảng chính thức nêu. `model_family_id` bỏ dung lượng/RAM và màu, giữ slug lowercase ASCII. Không có family slug trùng với 11 family hiện có trong `fptshop.csv`; mẫu pilot chưa đủ để kết luận alias ghép chéo.

### URL bị loại

| Lý do | Số URL |
|---|---:|
| `skip_used_or_imported` | 6 |
| `ok` | 19 |
| `no_valid_price` | 0 |
| `fetch_error` / HTTP lỗi | 0 |
| `skipped_robots` | 0 |
| `skip_feature_phone` | 0 |

## Di Động Thông Minh — khảo sát, không pilot

Robots cho phép trang danh mục; khảo sát tìm thấy 46 liên kết ứng viên. Không xuất dữ liệu interim vì website nói rõ đây là nền tảng kết nối cửa hàng đối tác, các cửa hàng tự đăng giá theo khu vực và phải xác nhận còn hàng/giá. `source_log_didongthongminh.csv` ghi 0 dòng hợp lệ cùng lý do loại nguồn. Khảo sát cũng thấy category trộn “Mới” với “Đã qua sử dụng”, “nội địa” và giá theo khu vực, nên lọc máy mới đơn thuần không giải quyết được vấn đề quy nguồn.

## Số dòng hiện tại và bước tiếp theo

| Dataset | Dòng hiện có | Ghi chú |
|---|---:|---|
| FPT Shop | 15 | sau remap/pilot 2026-12-19; đã loại một basic phone; xem báo cáo FPT |
| XTmobile pilot | 19 | sau lọc và kiểm định |
| DĐTM | 0 | nguồn không phù hợp retailer attribution |
| Tổng đã có | 34 | còn 966 dòng đến mốc 1.000 |

Lệnh tái chạy khảo sát trước đây: `uv run python data/collection/khaosat_didongthongminh.py` và `uv run python data/collection/khaosat_xtmobile.py`. Lệnh pilot XTmobile với `--tos-confirmed` đã lỗi thời và không được chạy tiếp khi chưa có bằng chứng cấp quyền thu thập và tái sử dụng dữ liệu.

**Cổng dừng:** chờ TV4 xem xét tỷ lệ thiếu specs (đặc biệt 89.5% refresh rate và 100% release year/foldable) cùng việc 6 trang bị loại do lựa chọn màu Likenew. Chưa mở rộng crawl cho tới khi pilot được duyệt; DĐTM cần đổi sang schema nguồn marketplace/merchant-level nếu vẫn muốn dùng.
