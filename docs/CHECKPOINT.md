# SmartPrice · Checkpoint ngày 15/12/2026

## Baseline dự đoán giá bán

Mỗi quan sát là một cấu hình điện thoại tại một nhà bán lẻ. Mục tiêu là dự đoán giá bán bằng đồng Việt Nam cho dòng máy chưa xuất hiện khi huấn luyện. Dummy Median luôn dự đoán trung vị giá của phần train trong từng fold. Ridge dùng đặc trưng sản phẩm và nhà bán lẻ với alpha bằng 1.

Mỗi dòng dưới đây là trung bình của 5 fold trên train. Đơn vị sai số là triệu đồng. Độ lệch chuẩn mẫu đo sự khác nhau giữa các fold. Cột FE cho biết có dùng thêm 9 đặc trưng hay không.

| Mô hình | FE | MAE ± độ lệch chuẩn | RMSE | R² | MAPE |
|---|---|---:|---:|---:|---:|
| Dummy Median | Không | 10,474 ± 3,567 | 14,498 | −0,260 | 81,18% |
| Ridge | Không | 4,024 ± 0,420 | 5,382 | 0,790 | 39,60% |
| Ridge | Có | 3,919 ± 0,444 | 5,261 | 0,801 | 37,73% |
| Random Forest | Không | 3,550 ± 0,994 | 5,276 | 0,815 | 25,84% |
| Random Forest | Có | 3,764 ± 1,267 | 5,772 | 0,796 | 26,53% |
| XGBoost | Không | 3,659 ± 1,086 | 5,357 | 0,800 | 26,97% |
| XGBoost | Có | 3,636 ± 1,083 | 5,387 | 0,801 | 26,64% |

Random Forest có MAE thấp nhất. MAE trên train là 0,944 triệu đồng, thấp hơn đáng kể so với 3,550 triệu trên validation. Cần kiểm tra quá khớp khi bổ sung dữ liệu. Chênh lệch MAE với XGBoost có FE chỉ khoảng 86 nghìn đồng, nhỏ so với độ lệch chuẩn giữa các fold. Chưa chốt mô hình cuối.

## Tái lập từ thư mục gốc

Dùng Python 3.12. Dữ liệu thật, bảng ánh xạ ID và danh sách ID từng fold do nhóm lưu riêng. Bảng so sánh và notebook tổng hợp có thể xem ngay trên GitHub.

1. Chạy `uv sync --locked` và `uv run pytest -q`.
2. Giải nén gói dữ liệu pilot vào bản checkout sạch để có `data/processed/pilot.csv`, `data/splits/checkpoint_pilot/splits.csv` và `split_manifest.json` trong cùng thư mục với splits. Nếu chỉ có CSV nguồn, làm theo mục bên dưới.
3. Chạy các lệnh sau. Lệnh đầu kiểm tra dữ liệu, lệnh thứ hai chạy riêng baseline, lệnh cuối huấn luyện lại cả 7 cấu hình.

```sh
uv run python -m smartprice.validate data/processed/pilot.csv --pilot
uv run python -m smartprice.checkpoint --baseline-only
uv run python -m smartprice.checkpoint --out results/metrics/recheck
```

So sánh ba SHA-256 trong manifest với [bản pilot](../results/metrics/checkpoint_pilot/manifest.json). Nếu đã có kết quả, truyền thư mục mới qua `--out`. Lệnh không ghi đè kết quả cũ. Xem [mã thực nghiệm](../smartprice/checkpoint.py) để kiểm tra tham số, pipeline và cách tính điểm. Lần chạy báo cáo sử dụng CPU, scikit-learn 1.9.1, XGBoost 3.4.1, NumPy 2.5.5 và pandas 2.3.3.

### Tạo lại từ CSV nguồn khi chưa có gói pilot

Để khớp checksum ngày 15/12, chạy các lệnh sau tại commit `d0590c0`. Với phiên bản hiện tại, xem [hướng dẫn 20/12](PR_REVIEW.md).

Dùng đúng 8 file trong [danh sách checksum](../results/metrics/checkpoint_pilot/inputs.sha256) tại `data/interim/checkpoint/`. Dùng bản Viettel Store ngày 14/12. Không trộn các phiên bản và không ghi đè snapshot đã khóa.

```sh
uv run python data/collection/merge_sources.py --interim data/interim/checkpoint --out data/processed/pilot.csv
uv run python -m smartprice.validate data/processed/pilot.csv --pilot
uv run python -m smartprice.split data/processed/pilot.csv --pilot --out-dir data/splits/checkpoint_pilot
```

## Kiểm soát dữ liệu

- Đọc 977 dòng từ CellphoneS, Clickbuy, Hoàng Hà, MediaMart, Minh Tuấn, Nguyễn Kim, Thế Giới Di Động và Viettel Store. Tách RAM khỏi dung lượng lưu trữ theo tên cấu hình, sửa 6 trường hợp ghi lặp RAM. Loại 17 dòng thiếu dung lượng, 14 máy phổ thông, 2 bản ghi trùng nhà bán lẻ và biến thể, 1 giá Viettel Store đã được ghi nhận lỗi. Còn 943 dòng, 214 dòng máy và 397 biến thể. [Thống kê chất lượng](../results/metrics/checkpoint_pilot/quality.csv) phản ánh đúng đợt gộp này. Nhật ký crawler phản ánh từng lần thu thập riêng.
- Tạm loại MobileCity để rà soát điều kiện sử dụng. Chưa đưa dữ liệu FPT Shop và Di Động Việt vào đợt chạy này vì chưa xác minh được CSV. Chưa kiểm tra trực tuyến toàn bộ giá và thông số.
- Dùng seed 42, chia theo dòng máy sau khi chuẩn hóa các hậu tố khuyến mãi. Train gồm 568 dòng thuộc 138 nhóm, calibration gồm 151 dòng thuộc 33 nhóm, test gồm 224 dòng thuộc 43 nhóm. Mọi cấu hình dùng cùng GroupKFold. Chỉ fit imputer, encoder và scaler trên phần huấn luyện mỗi fold. Không dùng giá của calibration hoặc test để chọn mô hình.
- Notebook EDA dùng train. Xem thêm [tiền xử lý](../notebooks/02_Preprocessing.ipynb), [so sánh đặc trưng](../notebooks/03_Feature_Engineering.ipynb), [Random Forest](../notebooks/experiments/02_random_forest.ipynb) và [XGBoost](../notebooks/experiments/03_xgboost.ipynb).

## Sau checkpoint

Xác minh CSV bổ sung, rà soát các alias dòng máy, kiểm tra giá và nguồn. Khi có ít nhất 1.000 quan sát hợp lệ, tạo dataset và split chính thức mới theo [quy trình ML](ML_PROTOCOL.md). Chạy lại với `--official --dataset data/processed/dataset.csv --split-dir data/splits --out results/metrics/v1`. Chọn mô hình bằng CV trước khi hiệu chỉnh khoảng dự đoán và đánh giá test. API và giao diện chưa tích hợp mô hình.
