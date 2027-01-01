# SmartPrice v1.2 · Quyết định chọn mô hình ngày 01/01/2027

Chốt **ridge_selected_log**, Ridge trên ln(giá), alpha 10, bộ đặc trưng chọn lọc của Ridge, biến đổi ngược bằng exp. Giữ XGBoost FE làm đối chứng. Quyết định này tiếp nối [kiểm tra TV4](TV4_PRICE_AUDIT.md). Handoff Ridge alpha 1 ở gốc chỉ là hồ sơ cũ. Dùng bộ tệp mới tạo cùng lần chạy cho Ridge Log. Trạng thái phục vụ là candidate, chưa có khoảng dự đoán hay kết quả đánh giá độc lập.

## Bằng chứng

Chỉ dùng TRAIN v1.2, 650 tin, 139 dòng máy, 5 fold cố định, 130 tin mỗi fold. Mọi bước học đều fit lại trong 4 fold. Giữ cả giá lỗi trong các chỉ số OOF. Đơn vị tiền là triệu đồng. RMSE và R² tính gộp trên 650 dự đoán, SD mẫu tính trên 5 MAE.

| Mô hình | MAE ± SD | RMSE | R² | MAPE | Trung vị lỗi tuyệt đối | P95 | Lỗi lớn nhất | Giá ≤ 0 OOF / fit đủ |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Ridge Selected | 3,967 ± 0,778 | 5,288 | 0,869 | 38,71% | 3,061 | 10,178 | 24,035 | 15 / 8 |
| XGBoost FE | 3,978 ± 1,681 | 6,228 | 0,818 | 25,96% | 2,052 | 13,700 | 27,954 | 0 / 0 |
| Ridge Log | 3,740 ± 1,397 | 6,250 | 0,817 | 24,91% | 1,948 | 11,879 | 46,439 | 0 / 0 |

MAE theo tin là tiêu chí chính trong [quy trình](ML_PROTOCOL.md). Ridge Log giảm 5,70% so với Ridge và 5,98% so với XGBoost. Sai lệch trung bình (dự đoán trừ giá thật) là −0,054 triệu so với +0,237 và −1,056 triệu. Ridge Selected ổn định hơn nhưng 14/15 giá lỗi OOF nằm dưới 5 triệu. XGBoost có MAE trên phần fit trung bình 0,845 triệu so với 3,978 ngoài fold, dấu hiệu khớp quá sát tập học. Ridge Log tương ứng 2,435 và 3,740 triệu.

Ridge Log thắng XGBoost ở fold 1 và 3, thua ở 2, 4 và 5. Chỉ 58/139 dòng máy có MAE tốt hơn. Khi mỗi dòng máy có cùng trọng số, XGBoost nhỉnh hơn (3,549 so với 3,577 triệu). Bootstrap ghép cặp 10.000 lần lấy lại cả dòng máy, seed 42, cho khoảng phân vị 95% của chênh MAE theo tin Log trừ XGBoost từ −1,228 đến +0,665 triệu. Khoảng này chứa 0 và chỉ mô tả sai số OOF cố định. Đã chọn alpha trên chính các fold này. Chưa chứng minh ưu thế trên dữ liệu độc lập.

## Phân khúc và rủi ro

| Giá thật | n | Ridge | XGBoost | Log | Bias Log |
|---|---:|---:|---:|---:|---:|
| Dưới 5 | 133 | 2,56 | 1,13 | 1,13 | +0,84 |
| 5 đến dưới 10 | 199 | 3,09 | 1,72 | 1,70 | +0,73 |
| 10 đến dưới 20 | 101 | 4,19 | 4,37 | 3,04 | +1,19 |
| 20 đến dưới 40 | 153 | 5,12 | 5,30 | 6,57 | −3,92 |
| Từ 40 | 64 | 6,50 | 13,15 | 9,84 | +2,90 |

Ridge Log dự đoán vượt 67,99 triệu ở 11 tin thuộc 3 dòng máy trong fold 1 và 2. Đỉnh 102,43 triệu, lỗi lớn nhất ở fold 2. Không cắt ngọn. API cảnh báo khi giá vượt trần quan sát. Theo hãng, MAE Log của Apple 6,47 (104 tin), Samsung 5,28 (137), OPPO 3,39 (105), Xiaomi 2,36 (134). Thận trọng với các hãng ít tin và khác biệt cơ cấu phân khúc.

Thử che thông số khi dự đoán trên cùng 560 tin có đủ hãng, nơi bán, ngày, RAM, bộ nhớ và pin. Giữ nguyên mô hình mỗi fold. MAE tăng từ 3,48 lên 7,07 với Log, 3,62 lên 6,44 với XGBoost, 3,78 lên 11,58 với Ridge. Đây là một kiểu nhập tối thiểu. Chưa đo mọi tổ hợp thiếu. Ưu tiên nhập đầy đủ khi demo. API cảnh báo khi chỉ đủ 5 trường nghiệp vụ.

## Giải thích và cách dựng

Ridge dùng Linear SHAP và XGBoost dùng Tree SHAP. Ridge Log dùng Shapley theo nhóm với một mốc cố định là vector trung bình các cột sau tiền xử lý TRAIN. Với mỗi nhóm, cộng các chênh lệch có trọng số trong không gian log thành d_i. Giá của liên minh S bằng exp(log_base + tổng d_i thuộc S). Tích phân đóng góp biên khi mỗi nhóm khác tham gia với xác suất t từ 0 đến 1 cho Shapley trên thang đồng. Dùng Gauss–Legendre chính xác cho đa thức bậc tối đa số nhóm trừ một. Mốc là trung bình nhân của dự đoán TRAIN. Đây là giải thích so với mốc trong không gian đã biến đổi, không suy ra tác động nhân quả.

Kiểm tra bộ giải thích trên 650 tin sau fit đầy đủ, sai lệch cộng tối đa lần lượt 3, 44, 3 đồng, ngưỡng API 100 đồng. Phép kiểm tra bao gồm cả 8 giá Ridge mà API từ chối. Đã kiểm tra health, metadata và predict với một yêu cầu mẫu cho mỗi ứng viên. Kiểm tra cộng đúng không đo độ chính xác dự đoán.

Đặt gói TRAIN ở data/splits. Dùng thư mục đích mới bên ngoài repo.

~~~bash
uv run --frozen python -m experiments.deployment_review ../review-v12
uv run --frozen python -m experiments.deployment_candidate ../ridge-log-v12
uv run --frozen python -m pytest -q
~~~

Đối chiếu [kết quả tổng hợp](../results/metrics/deployment/summary.json) và [chi tiết](../results/metrics/deployment/segments.csv). Cột above_segment_max so với giá thật lớn nhất trong từng lát cắt. Chỉ dòng tổng hợp dùng cực đại toàn TRAIN. Để chạy thử, truyền model_dir là thư mục ridge-log-v12 và release_path là model_release.json bên trong cho backend.main.create_app. Giữ riêng joblib, handoff và release. Không trộn với tệp TV4 cũ. Chưa mở Calibration hoặc Test, chưa phát hành chính thức.
