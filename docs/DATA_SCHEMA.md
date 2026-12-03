# 02. Data Schema — Quy chuẩn dữ liệu chung

**Phiên bản:** v0.1 (chốt cùng nhóm trước khi crawl hàng loạt).  
**Đơn vị quan sát:** một cấu hình/phiên bản smartphone mới tại một nhà bán lẻ trong đợt thu thập. Một phiên bản bán ở các nhà bán lẻ khác nhau là các quan sát giá khác nhau, nhưng không độc lập; cần báo cáo số nhóm/phiên bản riêng và xác nhận cách đếm với người hướng dẫn. Không nhân bản theo màu hoặc theo ngày nếu giá không đổi.

## Tệp dữ liệu và quy ước
- `data/raw/<retailer>/`: dữ liệu nguyên gốc, nguồn và timestamp. Không ghi đè bản cũ.
- `data/interim/<retailer>.csv`: từng nguồn đã map sang header `data/schema_template.csv` (có thể còn thiếu trường; chưa fit biến đổi).
- `data/processed/dataset.csv`: dữ liệu hợp nhất, chuẩn hóa, đã loại trùng; vẫn giữ đặc trưng gốc, chưa học imputation, encoding, scaling.
- CSV UTF-8 (có thể dùng UTF-8-SIG), dấu phẩy, dấu chấm thập phân. Ô trống là missing, không dùng `0`, `N/A`, `-1` thay thiếu. Các cột nhị phân `0`/`1`/trống. Không dùng RAM ảo.
- Tiền VNĐ nguyên dương, không ký hiệu hoặc dấu phân cách hàng nghìn. Quy ước dung lượng 1 TB = 1024 GB. Ngày ISO `YYYY-MM-DD`, giờ địa phương Việt Nam.

## Các cột canonical
R = bắt buộc có giá trị tại bàn giao dataset cuối; O = cho phép thiếu có ghi nhận. Tất cả các cột phải có mặt trong header. Dữ liệu thô có thể khác cấu trúc; thành viên map về chuẩn khi tạo interim.

| Cột | Kiểu / đơn vị | R/O | Vai trò | Ví dụ |
|---|---|---|---|---|
| `offer_id` | string | R | ID quan sát duy nhất | `cellphones__samsung-galaxy-a56-8-256` |
| `model_family_id` | slug | R | Nhóm model cho split | `samsung-galaxy-a56` |
| `variant_id` | slug | R | Phiên bản cấu hình | `samsung-galaxy-a56-8-256` |
| `model_name` | string | R | Tên sản phẩm để đối soát | `Galaxy A56 5G` |
| `brand` | string | R | Feature | `Samsung` |
| `chipset` | string | O | Feature | `Exynos 1580` |
| `ram_gb` | số / GB | O | Feature | `8` |
| `storage_gb` | số / GB | O | Feature | `256` |
| `screen_size` | số / inch | O | Feature | `6.7` |
| `screen_type` | string | O | Feature | `AMOLED` |
| `resolution_width` | số / px | O | Feature | `1080` |
| `resolution_height` | số / px | O | Feature | `2340` |
| `refresh_rate` | số / Hz | O | Feature | `120` |
| `rear_camera_mp` | số / MP | O | Feature (camera chính) | `50` |
| `front_camera_mp` | số / MP | O | Feature | `12` |
| `battery_mah` | số / mAh | O | Feature | `5000` |
| `charging_watt` | số / W | O | Feature (sạc có dây) | `45` |
| `has_5g` | 0/1 | O | Feature | `1` |
| `has_ois` | 0/1 | O | Feature | `1` |
| `is_foldable` | 0/1 | O | Feature | `0` |
| `os` | string | O | Feature | `Android` |
| `release_year` | integer / năm | O | Feature | `2025` |
| `retailer` | string | R | Feature | `CellphoneS` |
| `collected_at` | ISO date | R | Metadata / tính tuổi | `2026-12-03` |
| `source_url` | HTTPS/HTTP URL | R | Metadata, truy xuất nguồn | URL sản phẩm |
| `sale_price_vnd` | integer / VNĐ | R | Target y | `8490000` |

## Quy tắc định danh và hợp nhất
- ID family/variant viết thường, không dấu, dùng chữ, số và gạch ngang. Các nguồn thống nhất brand, model family và biến thể; cùng family kể cả RAM/ROM khác nhau nằm cùng một nhóm. Ví dụ Galaxy A56 8/128 và 8/256 dùng cùng `model_family_id`; variant khác nhau. Nếu SKU còn khác chipset hoặc phiên bản thị trường, bổ sung hậu tố vào variant. Không gộp phiên bản cấu hình thực sự khác biệt.
- TV2 giữ bảng ánh xạ tên gọi theo nguồn; nếu chưa xác định cấu hình, xác minh hoặc loại mẫu mơ hồ thay vì tự suy diễn. `offer_id` ổn định = retailer slug + `__` + variant_id. Mỗi retailer–variant giữ một mức giá tại đợt khảo sát, chọn bản mới nhất có giá công khai hợp lệ theo quy tắc thống nhất. Lưu nguồn và ngày.
- Thiếu giá hoặc giá ≤ 0: loại. Các giá cao hợp lệ không tự động là outlier. Trường kỹ thuật không có hoặc không xác định: để missing, không đoán.
- Mỗi quan sát chuẩn cần ít nhất 5 feature nghiệp vụ có giá trị, tính cả brand và retailer; toàn bộ tập cần đủ đa dạng cấu hình. Báo cáo số dòng, số family/variant, số mẫu theo nguồn và tỷ lệ missing từng cột. Không dùng dữ liệu khóa trước để đủ số lượng.

## Đặc trưng đưa vào mô hình
`smartprice/config.py` là danh sách cột chung. Không đưa `offer_id`, `variant_id`, `model_family_id`, `model_name`, `source_url`, `sale_price_vnd` trực tiếp vào X. `collected_at` có thể dùng để tạo tuổi sản phẩm, sau đó bỏ khỏi ma trận đầu vào. Không dùng giá gốc, giá giảm, mức giảm, giá theo GB hoặc phân khúc suy ra từ target. Nếu thiếu ngày ra mắt, chỉ tính tuổi theo năm và nêu giới hạn. TV3 thiết kế feature engineering (PPI, pixel count, nhóm chipset, tuổi sản phẩm...), TV2/TV3 phối hợp để fit biến đổi chỉ trên train/fold train.

## Nghiệm thu
```powershell
uv run python -m smartprice.validate data/processed/dataset.csv
```
Công cụ chỉ kiểm tra hợp đồng cơ bản; không thay thế kiểm tra chất lượng, nguồn gốc và tính độc lập của dữ liệu. Cột bổ sung được thống nhất qua PR trước khi sửa schema. Cần kiểm tra lại khả năng đạt 1.000 quan sát trong ngày đầu khảo sát; nếu không khả thi, báo trưởng nhóm/giảng viên để điều chỉnh phạm vi hợp lệ.
