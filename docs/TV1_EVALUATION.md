# TV1-07 và TV1-08 | SmartPrice v1.2 | 29/12/2026

## Quyết định cho TV4

Chọn `ridge_selected` để tuning theo MAE trung bình thấp nhất. Run `v1.2-cv-84ff2c65eac21fa6`, nền develop c1fe609. Dùng `experiments.tv1_evaluation.candidates()["ridge_selected"]`. Giữ pipeline imputation, scaling số, one-hot và bộ biến đổi TV3. Ngoài đặc trưng cơ sở, giữ pixel_count, ppi, log2_storage_gb, is_high_refresh, is_fast_charging và screen_tier. Không đưa ID, URL, target vào X.

Đường cơ sở trước tuning dùng Ridge alpha=1. TV4 có thể dùng GridSearchCV với model__alpha = [0.01, 0.03, 0.1, 0.3, 1, 3, 10, 30, 100, 300, 1000] và scoring="neg_mean_absolute_error". Truyền PredefinedSplit(df.fold.to_numpy() - 1) từ frozen_train, không xáo lại. So sánh trước/sau trên đúng 5 fold, theo dõi RMSE, R², MAPE và độ lệch. Báo cáo cả trường hợp không cải thiện. Chưa chạy tuning, chưa chọn model triển khai. Giữ calibration và test đóng.

## Tái lập

Giải nén riêng gói TRAIN v1.2 vào data/splits. Không cần dataset.csv hay splits.csv. Runner xác minh SHA256SUMS.txt và hai checksum train/fold với các cột train_sha256, folds_sha256 đã lưu tại results/metrics/random_forest_cv.csv. File tv1_run.json ghi phiên bản thực tế. Dùng Python 3.12 và thư mục đầu ra chưa tồn tại.

```bash
uv sync --frozen
uv run --frozen python -m experiments.tv1_evaluation --out results/metrics/recheck_v12
uv run --frozen python -m pytest -q
```

650 offer, 139 family, seed 42. Mỗi fold dùng 520 mẫu fit và 130 mẫu validation. Dùng fold đã bàn giao, kiểm tra family không giao thoa và fit lại toàn bộ pipeline theo fold. Dummy dùng median. Ridge alpha=1, RF 300 cây min_samples_leaf=2, XGB 200 cây depth=4 learning_rate=0.05. Hậu tố _fe thêm đủ 9 feature, _selected dùng gợi ý pilot TV3 cho Ridge hoặc XGB (chipset_family và screen_tier). RF đề xuất trùng RF gốc nên chỉ chạy một lần.

## Diễn giải

MAE Ridge chọn lọc 3.966.554đ giảm 64,03% so với Dummy, tốt hơn Ridge gốc ở cả 5 fold. XGBoost đầy đủ FE cách 11.663đ, thắng ở fold 3–5 và có MAPE 25,96% so với 38,71%. Ridge chọn lọc thắng ở fold 1–2, RMSE và độ lệch chuẩn MAE thấp hơn. Chênh lệch MAE nhỏ so với dao động giữa các fold, chưa đủ cơ sở kết luận hơn hẳn trên dữ liệu mới. Đối chiếu thêm sai số ở phân khúc giá thấp. MAE fit của Ridge chọn lọc 2,08 triệu so với validation 3,97 triệu. Không diễn giải CV sau chọn cấu hình như kết quả test độc lập.

Bảng model_comparison.csv dùng mean và độ lệch chuẩn mẫu qua 5 fold. tv1_cv_folds.csv ghi bias = dự đoán trừ giá thật, thời gian fit phụ thuộc máy. Dùng bảng pilot cũ cho lịch sử checkpoint riêng.

Mở notebooks/04_Modeling.ipynb trong môi trường dự án. Trước khi hiển thị, experiments.tv1_verify.read_report kiểm tra thông tin TRAIN, mã lần chạy, đủ từng cặp mô hình và fold, số mẫu và số family, sau đó tính lại bảng xếp hạng từ 45 dòng kết quả. Nếu MAE trung bình bằng nhau, ưu tiên độ lệch chuẩn MAE thấp hơn, tiếp đến RMSE trung bình thấp hơn. Bước này chỉ đọc ba tệp kết quả TV1.
