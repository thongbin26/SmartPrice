# 03. Quy chuẩn thực nghiệm Machine Learning

## Dữ liệu và phiên bản
TV2 bàn giao `data/processed/dataset.csv` đã chuẩn hóa nhưng **chưa fit các phép biến đổi học từ dữ liệu**. TV1 khóa file và lập split manifest gồm SHA-256. Dữ liệu có thể chia sẻ qua Drive nếu được phép; mỗi thành viên phải dùng đúng phiên bản/checksum. Không thay đổi dữ liệu giữa các lần so sánh mà không tạo phiên bản mới.

## Chia tập chống Data Leakage
Mục tiêu: dự đoán trên dòng điện thoại chưa thấy. Nhóm theo `model_family_id` (không theo offer hoặc variant) để mọi phiên bản/cửa hàng của cùng model family chỉ thuộc một tập. `smartprice.split` dùng GroupShuffleSplit với seed 42: khoảng 65% nhóm train, 15% calibration, 20% test. Tỷ lệ dòng có thể lệch do kích thước nhóm. Calibration chỉ dành cho khoảng dự đoán sau chọn mô hình; test khóa đến cuối, không dùng để chọn feature/model/hyperparameter. Trên train dùng GroupKFold (3–5 folds, mặc định 5 nếu đủ nhóm) cho huấn luyện, tuning và so sánh. Lý do: các cấu hình cùng dòng có tương quan mạnh, random split từng dòng có thể đánh giá quá lạc quan; group split mô phỏng bài toán định giá dòng chưa từng thấy; CV trên train giúp so sánh ổn định hơn và test độc lập phản ánh khả năng tổng quát hóa. Báo cáo số mẫu và nhóm từng tập.

```powershell
uv run python -m smartprice.split data/processed/dataset.csv --out-dir data/splits
```
`data/splits/splits.csv`: offer_id, model_family_id, split; `split_manifest.json`: checksum, seed, counts. TV1 quản lý. Các notebook dùng `smartprice.split.load_partition()` để kiểm tra checksum và lấy đúng tập. Không ghi đè split đã khóa. Với dữ liệu thực dưới 1.000 dòng, tạo pilot riêng theo hướng dẫn README, không coi là dữ liệu nghiệm thu.

## Pipeline thống nhất
1. TV3 nghiên cứu đặc trưng bằng train; TV2 chuẩn hóa dữ liệu và viết transformer. Các biến đổi học thống kê (imputation, one-hot, scaling, frequency encoding, feature selection) nằm trong `Pipeline`/`ColumnTransformer`, fit trong từng fold train. Dùng `OneHotEncoder(handle_unknown="ignore")` cho danh mục; scaling cần cho Ridge, không bắt buộc cho cây. Không target encoding ở MVP để giảm nguy cơ leakage.
2. TV1: DummyRegressor(strategy="median") và Ridge; TV2: RandomForestRegressor; TV4: XGBRegressor. Dùng cùng định nghĩa target và nhóm feature cơ sở, có thể điều chỉnh preprocessing theo thuật toán và ghi rõ. TV3 làm ablation trên CV: với/không feature mới, không chọn bằng test.
3. Tất cả dùng cùng `GroupKFold` và `random_state=42` ở thuật toán có hỗ trợ. `smartprice.metrics.regression_metrics()` trả MAE/RMSE (VNĐ), R², MAPE (%). MAE là tiêu chí chính, RMSE/R² hỗ trợ. MAPE chỉ dùng khi mọi giá thật dương. Bảng CV gồm trung bình và độ lệch chuẩn. Không gọi R² là accuracy.
4. TV1 chọn ứng viên dựa trên CV; TV4 tuning ứng viên bằng RandomizedSearchCV (group splits), so sánh trước/sau trên cùng CV; hạn chế tài nguyên, bắt đầu 10–20 cấu hình. Sau khi chốt, fit trên train; calibration không fit model nếu dùng split conformal. TV1 quản lý lượt đánh giá cuối trên test và bảng đối sánh. Nếu calibration không đủ nhóm thì nêu giới hạn, không gán phần trăm tin cậy tùy ý. Khoảng conformal cơ bản giả định trao đổi được; tương quan trong nhóm có thể làm độ bao phủ khác dự kiến, cần kiểm tra coverage và độ rộng trên test, không bảo đảm từng cá thể.
5. TV3: SHAP global (summary/bar), local (waterfall/force, tối thiểu một mẫu), residual plot và sai số theo thương hiệu/phân khúc; không suy diễn SHAP là quan hệ nhân quả. Dùng mô hình đã chốt để xuất giải thích; không chỉnh mô hình sau khi xem test.
6. TV4 bàn giao toàn bộ pipeline chạy `predict` trên một DataFrame feature gốc, không chỉ estimator; custom transformer phải nằm trong module import được dưới `smartprice/`, không chỉ định nghĩa trong notebook. Lưu `backend/model/best_model.joblib`, model metadata (phiên bản dữ liệu/thư viện, schema, metrics, phạm vi, đường dẫn artifact). Chỉ nạp file tin cậy do nhóm tạo. TV1 tích hợp vào FastAPI.

## Sản phẩm thực nghiệm
- `results/metrics/<model>_cv.csv`: mỗi fold, model, run_id, mae_vnd, rmse_vnd, r2, mape_pct. `results/metrics/model_comparison.csv`: tổng hợp CV + test cuối, ghi rõ split/version.
- `results/metrics/tuning_comparison.csv`: trước/sau, cùng folds. `results/figures/`: EDA, residual, SHAP, ablation.
- `04_Modeling.ipynb` là notebook tổng hợp; notebook từng model ở `notebooks/experiments/`, tránh ghi đè lẫn nhau. TV1 chỉ merge sau khi code chạy được và các kết quả có thể tái lập.

## Quy tắc quan trọng
Không sử dụng dữ liệu giả trong kết quả chính thức; không fit scaler/imputer/encoder toàn bộ dataset; không tối ưu bằng test; không đưa target hoặc biến suy ra từ target vào feature; không báo cáo metric chưa đo. Mục tiêu cải thiện baseline là mục tiêu thử nghiệm, không hứa trước R² hay MAE.
