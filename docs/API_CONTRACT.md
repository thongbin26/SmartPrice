# 06. Hợp đồng Backend – Frontend (dự kiến)

FastAPI nạp pipeline đáng tin cậy đã serialize từ `backend/model/best_model.joblib` một lần lúc khởi động. Streamlit chỉ gọi HTTP, không nạp model trực tiếp. `backend/schemas.py` là Pydantic schema đầu vào. TV1/TV4 thống nhất phiên bản model và thứ tự/kiểu cột trước khi tích hợp.

## GET /health
Khi model sẵn sàng: 200 với `status: "ok"`, `model_loaded: true`, `model_version`. Khi chưa có model hoặc không nạp được: 503. Starter luôn trả 503 vì chưa hoàn thiện loader. Không tuyên bố sẵn sàng chỉ vì file tồn tại.

## POST /predict
Ví dụ payload minh họa (không phải dữ liệu huấn luyện):
```json
{"brand":"Samsung","retailer":"CellphoneS","chipset":"Exynos 1580","ram_gb":8,"storage_gb":256,"screen_size":6.7,"screen_type":"AMOLED","refresh_rate":120,"battery_mah":5000,"has_5g":1,"release_year":2025,"collected_at":"2026-12-03"}
```
`collected_at` là ngày tham chiếu định giá/tuổi sản phẩm; mặc định UI lấy ngày của snapshot train để tránh quảng cáo dự báo giá hiện tại chưa được kiểm chứng. Trường không có để `null` hoặc bỏ qua; brand, retailer và ngày tham chiếu bắt buộc. Yêu cầu đủ 5 feature nghiệp vụ có giá trị, giá trị số dương và nhị phân hợp lệ.

Định dạng phản hồi dự kiến (giá trị minh họa, không phải kết quả thực nghiệm):
```json
{
  "prediction_vnd": 10500000,
  "prediction_interval": {"lower_vnd": 9200000, "upper_vnd": 11800000, "nominal_coverage": 0.9},
  "top_features": [{"feature":"chipset", "contribution_vnd":1500000}],
  "model_version":"v1.0",
  "data_as_of":"2026-12-03"
}
```
Giải thích theo SHAP của đúng input/mô hình. Khoảng dự đoán và coverage chỉ trả khi đã hiệu chỉnh/đánh giá, không tự đặt giá trị hoặc % độ tin cậy; thống nhất với giảng viên nếu chưa đủ dữ liệu calibration. 422 cho input không hợp lệ, 503 nếu model chưa sẵn sàng. Đo end-to-end ≤10 giây. Không log thông tin nhạy cảm. Starter chưa thực hiện suy luận.
