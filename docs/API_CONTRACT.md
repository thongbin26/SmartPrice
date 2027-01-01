# 06. Hợp đồng Backend – Frontend

**Phiên bản** v0.2. Kiểm tra `/health` để xác định mô hình đã sẵn sàng. Thiếu bản phát hành hợp lệ thì `/predict` với đầu vào hợp lệ trả 503. Hai endpoint phân tích có thể hoạt động độc lập khi có đủ dữ liệu.

Mọi số trong các ví dụ JSON là số minh họa, không phải kết quả thực nghiệm.

## Kiểm tra giá trước khi phát hành

`backend.make_release` kiểm tra dự đoán trên toàn bộ TRAIN trước khi ghi tệp. Sai kích thước hoặc giá không hữu hạn sẽ dừng tạo bản phát hành. Nếu có giá làm tròn ≤ 0, chỉ tạo được bản `candidate` để kiểm tra. Lệnh với `--stage final` dừng và giữ nguyên tệp cũ. Vẫn cần kiểm tra dự đoán ngoài fold và các điều kiện chốt mô hình trong ML_PROTOCOL. Xem [đối chiếu TV4](TV4_PRICE_AUDIT.md).

## Nguyên tắc

- Backend nạp pipeline từ `backend/model/best_model.joblib` một lần lúc khởi động. Streamlit chỉ gọi HTTP, không nạp model và không đọc tệp dữ liệu.
- Không trả số không có thật. Thiếu khoảng giá, thiếu giải thích hay thiếu kết quả thì trả `null`, không trả giá trị thay thế.
- Giá luôn tính bằng VNĐ, là số nguyên. Dung lượng 1 TB ghi là 1024. Ngày theo ISO `YYYY-MM-DD`.
- Tên cột đầu vào lấy từ `MODEL_INPUT` trong `smartprice/config.py`.

| Endpoint | Việc | Cần model | Cần gói TRAIN |
|---|---|---|---|
| `GET /health` | Model đã sẵn sàng chưa, nếu chưa thì vì sao | | |
| `GET /metadata` | Danh mục và miền giá trị để dựng form | chỉ cần tệp phát hành | |
| `POST /predict` | Giá ước tính, cảnh báo, giải thích | có | |
| `GET /analytics/market` | Thống kê thị trường từ TRAIN | | có |
| `GET /analytics/models` | Kết quả đánh giá đã công bố | | |

Hai endpoint `/analytics` chạy độc lập với model: model hỏng thì hai trang phân tích vẫn dùng được.

## Phát hành và kiểm tra model

`joblib` có thể chạy mã tùy ý khi nạp, nên phải kiểm mã băm trước khi nạp. Tệp mô tả đặt cạnh model không đủ tin cậy, vì ai thay được model cũng thay được nó. Mã băm vì vậy nằm trong `backend/model_release.json`, được Git theo dõi và chỉ đổi qua PR. `best_model.joblib` vẫn chia sẻ qua Drive nhóm, không commit.

```json
{
  "model_version": "v1.0",
  "stage": "candidate",
  "estimator": "ridge_selected",
  "artifact": {"file": "best_model.joblib", "sha256": "<64 ký tự hex>"},
  "run_id": "<mã lần chạy>",
  "training": {
    "partition": "train",
    "dataset_version": "v1.2",
    "train_sha256": "<hex>",
    "folds_sha256": "<hex>",
    "offers": 650,
    "families": 139
  },
  "data_as_of": "2026-12-24",
  "input_columns": ["<MODEL_INPUT đúng thứ tự>"],
  "libraries": {"python": "3.12", "scikit-learn": "1.9.1", "numpy": "2.5.5", "pandas": "2.3.3"},
  "domain": "<xem ngay dưới>",
  "explanation_groups": "<xem GET /metadata>",
  "feature_means": "<trung bình TRAIN của từng cột sau biến đổi, hoặc null>",
  "interval": null,
  "smoke_test": {"input": "<một cấu hình hợp lệ>", "expected_prediction_vnd": 10500000}
}
```

- `stage` là `candidate` hoặc `final`. Chỉ ghi `final` sau khi hoàn thành tuning và quy trình chốt model trong [ML_PROTOCOL](ML_PROTOCOL.md).
- `train_sha256` và `folds_sha256` là mã của `train.csv` và `folds.csv` trong gói TRAIN đã khóa.
- `domain` tính trên TRAIN, không dùng Calibration hay Test. Mỗi cột trong `MODEL_INPUT` có đúng một mục, theo bốn dạng dưới đây.
- `explanation_groups` chứa mỗi feature nghiệp vụ đúng một lần.
- `feature_means` cần cho model tuyến tính, để tính giá trị gốc và đóng góp. Model cây để `null`.
- `data_as_of` phải bằng `train_max` của `collected_at`.
- `interval` là `null` cho tới khi có hiệu chỉnh; hiện tại giá trị khác làm tệp không hợp lệ.
- `libraries` ghi mọi thư viện mà pipeline cần; thêm `xgboost` nếu model dùng nó.

Ví dụ bốn dạng mục trong `domain`:

```json
{
  "brand": {"type": "category", "options": [{"value": "Samsung", "label": "Samsung"}], "rare_values": ["<hãng có dưới 3 tin>"]},
  "ram_gb": {"type": "number", "train_min": 3, "train_max": 16},
  "has_ois": {"type": "binary", "train_values": [1]},
  "collected_at": {"type": "date", "train_min": "2026-12-04", "train_max": "2026-12-24"}
}
```

`domain` chỉ ghi điều rút ra từ TRAIN. Trường nào bắt buộc và giới hạn vật lý nằm trong `backend/schemas.py`, không chép sang tệp phát hành.

Backend kiểm theo thứ tự sau. Bước nào hỏng thì dừng, server vẫn chạy và `/health` trả lý do tương ứng.

| Bước | Kiểm tra | `reason` khi hỏng |
|---|---|---|
| 1 | Tệp phát hành tồn tại và đúng cấu trúc | `release_missing`, `release_invalid` |
| 2 | `input_columns` khớp `MODEL_INPUT` | `schema_mismatch` |
| 3 | Phiên bản thư viện khớp chính xác; Python khớp major.minor | `library_mismatch` |
| 4 | Tệp model tồn tại | `artifact_missing` |
| 5 | SHA-256 khớp, kiểm trước khi gọi `joblib.load` | `checksum_mismatch` |
| 6 | Nạp được pipeline | `load_failed` |
| 7 | Nhãn `ridge_selected_log` khớp với Ridge dùng log/exp, alpha 10 | `release_invalid` |
| 8 | Giá mẫu `smoke_test` dương sau làm tròn và lệch không quá 1 đồng | `smoke_test_failed` |

Ridge Log yêu cầu `training.max_price_vnd` dương để phát cảnh báo ngoại suy. Bước 8 bắt trường hợp mã trong `smartprice/` đã đổi nhưng tệp model thì chưa.

## Định dạng lỗi

Mọi lỗi do API trả về dùng chung một dạng:

```json
{
  "error": {
    "code": "validation_error",
    "message": "Dữ liệu nhập chưa hợp lệ.",
    "fields": [{"field": "ram_gb", "code": "greater_than", "message": "Phải lớn hơn 0."}],
    "request_id": "5f0c1e7a"
  }
}
```

| HTTP | `code` | Khi nào |
|---|---|---|
| 422 | `validation_error` | Sai kiểu, sai miền vật lý, thiếu trường, có trường lạ, JSON hỏng, `NaN`, `Infinity` |
| 404 | `not_found` | Sai địa chỉ endpoint |
| 405 | `method_not_allowed` | Gọi sai phương thức, ví dụ `GET /predict` |
| 503 | `model_not_ready` | Model chưa qua đủ bước kiểm tra |
| 503 | `analytics_unavailable` | Thiếu gói TRAIN hoặc tệp kết quả, hoặc sai mã băm |
| 500 | `invalid_prediction` | Model ra giá ≤ 0, `NaN` hoặc vô hạn |
| 500 | `inference_error` | Lỗi khác trong lúc dự đoán |
| 500 | `internal_error` | Lỗi ngoài dự kiến ở phần còn lại của server |

- `fields` chỉ có ở lỗi 422. Lỗi không gắn với một ô cụ thể dùng `field: null`.
- Lỗi 422 không chép lại giá trị người dùng gửi. Từ chối `NaN` và `Infinity` với mã 422.
- Giá không hợp lệ thì báo lỗi, không tự nâng lên 0 hay một mức tối thiểu.
- Log chỉ ghi `request_id`, endpoint, mã trạng thái và thời gian xử lý. Khi có lỗi ngoài dự kiến, log ghi thêm tên loại lỗi, không ghi nội dung lỗi vì có thể chứa giá trị người dùng gửi. Chi tiết lỗi nội bộ không trả ra ngoài.

## GET /health

200 khi model đã qua đủ các bước kiểm tra:

```json
{"status": "ok", "model_loaded": true, "model_version": "v1.0", "stage": "candidate", "reason": null}
```

503 khi chưa sẵn sàng. Đây là endpoint duy nhất không dùng dạng lỗi chung khi trả 503:

```json
{"status": "not_ready", "model_loaded": false, "model_version": null, "stage": null, "reason": "release_missing"}
```

Không tuyên bố sẵn sàng chỉ vì tệp model tồn tại.

## GET /metadata

Frontend dựng form từ đây, không tự ghi cứng danh mục. Trả 200 khi tệp phát hành hợp lệ, kể cả lúc chưa nạp được model (`ready` là `false`). Không có tệp phát hành hợp lệ, hoặc tệp đó lệch cột với server (`schema_mismatch`), thì trả 503 `model_not_ready`.

```json
{
  "model": {"ready": true, "model_version": "v1.0", "stage": "candidate", "estimator": "ridge_selected"},
  "data": {"dataset_version": "v1.2", "partition": "train", "date_from": "2026-12-04", "date_to": "2026-12-24"},
  "fields": {
    "retailer": {"type": "category", "required": true, "options": [{"value": "cellphones", "label": "CellphoneS"}]},
    "ram_gb": {"type": "number", "required": false, "unit": "GB", "train_min": 3, "train_max": 16, "min_allowed": null, "max_allowed": 64},
    "has_ois": {"type": "binary", "required": false, "train_values": [1]},
    "collected_at": {"type": "date", "required": true, "train_min": "2026-12-04", "train_max": "2026-12-24"}
  },
  "min_business_features": 5,
  "explanation_groups": [{"key": "camera", "label": "Camera", "fields": ["rear_camera_mp", "front_camera_mp"]}]
}
```

- `options` chỉ liệt kê giá trị có từ 3 tin trở lên trong TRAIN, đúng ngưỡng `MIN_CATEGORY_COUNT` của preprocessing. Giá trị ít hơn bị gộp chung khi huấn luyện, nên model không học riêng từng giá trị đó.
- `min_allowed` và `max_allowed` là giới hạn vật lý, lấy từ `backend/schemas.py`. `min_allowed` là `null` nghĩa là chỉ cần lớn hơn 0. `max_allowed` của `release_year` là `null` vì phụ thuộc năm của `collected_at`.
- Giá trị hiếm (`rare_values`) không trả ra ở đây; Backend chỉ dùng để cảnh báo.
- `value` là giá trị gửi lại cho `/predict`, `label` là chữ hiện cho người dùng. Cần tách hai thứ vì dữ liệu ghi nơi bán bằng slug: gửi `the-gioi-di-dong` thì model nhận ra, gửi `Thế Giới Di Động` thì không.
- Chipset cho phép nhập tự do: TRAIN có 207 cách ghi sau chuẩn hóa, chỉ 77 cách có từ 3 tin.

## POST /predict

### Đầu vào

```json
{"brand": "Samsung", "retailer": "cellphones", "chipset": "Exynos 1580", "ram_gb": 8, "storage_gb": 256, "screen_size": 6.7, "screen_type": "AMOLED", "refresh_rate": 120, "battery_mah": 5000, "has_5g": 1, "release_year": 2025, "collected_at": "2026-12-24"}
```

- Bắt buộc: `brand`, `retailer`, `storage_gb`, `collected_at`. Tổng cộng cần ít nhất 5 feature nghiệp vụ có giá trị, tính cả `brand`, `retailer` và `storage_gb`.
- `ram_gb` không bắt buộc: 47 trên 104 tin Apple trong TRAIN không có RAM.
- Trường không biết thì để `null` hoặc bỏ qua. Không gửi 0 hay chuỗi rỗng thay cho giá trị thiếu.
- Các trường số và cờ 0/1 không nhận boolean JSON.
- `collected_at` là ngày tham chiếu dạng `YYYY-MM-DD`, không nhận dấu thời gian. Frontend gửi `date_to` của `/metadata`, để không gợi ý rằng đây là giá hôm nay.
- `release_year` không được sau năm của `collected_at`.

Có hai mức chặn. Vượt giới hạn vật lý thì trả 422. Nằm trong giới hạn vật lý nhưng ngoài miền TRAIN thì vẫn dự đoán, kèm cảnh báo.

| Trường | Miền TRAIN | Giới hạn vật lý, ngoài khoảng này trả 422 |
|---|---|---|
| `ram_gb` | 3 đến 16 | lớn hơn 0, tối đa 64 |
| `storage_gb` | 64 đến 2048 | lớn hơn 0, tối đa 8192 |
| `screen_size` | 6,1 đến 8,12 | 3 đến 15 |
| `resolution_width` | 720 đến 2256 | lớn hơn 0, tối đa 10000 |
| `resolution_height` | 1520 đến 3186 | lớn hơn 0, tối đa 10000 |
| `refresh_rate` | 60 đến 185 | lớn hơn 0, tối đa 500 |
| `rear_camera_mp` | 8 đến 200 | lớn hơn 0, tối đa 500 |
| `front_camera_mp` | 5 đến 50 | lớn hơn 0, tối đa 200 |
| `battery_mah` | 3149 đến 10000 | lớn hơn 0, tối đa 30000 |
| `charging_watt` | 5 đến 120 | lớn hơn 0, tối đa 500 |
| `release_year` | 2023 đến 2026 | từ 1990 đến năm của `collected_at` |

Miền TRAIN lấy từ TRAIN v1.2. Khi chạy, Backend đọc miền này từ tệp phát hành, không ghi cứng trong mã. Giới hạn vật lý nằm trong `backend/schemas.py`.

### Phản hồi 200

```json
{
  "prediction_vnd": 10500000,
  "prediction_interval": null,
  "warnings": [
    {"code": "out_of_range", "field": "storage_gb", "message": "4096 GB nằm ngoài miền đã học, từ 64 đến 2048 GB."}
  ],
  "explanation": {
    "method": "linear_shap",
    "unit": "vnd",
    "base_value": 12000000,
    "contributions": [
      {"group": "brand", "contribution": -2100000},
      {"group": "chipset", "contribution": 1500000},
      {"group": "camera", "contribution": -900000}
    ]
  },
  "model_version": "v1.0",
  "stage": "candidate",
  "data_as_of": "2026-12-24"
}
```

**`warnings`** là danh sách, rỗng nếu không có gì. Frontend dựa vào `code`, không dò chữ trong `message`.

| `code` | Nghĩa |
|---|---|
| `out_of_range` | Giá trị số hoặc ngày nằm ngoài miền TRAIN |
| `rare_category` | Có trong TRAIN nhưng dưới 3 tin, bị gộp chung khi huấn luyện |
| `unseen_category` | Chưa từng có trong TRAIN, model bỏ qua thông tin này |
| `unseen_value` | Giá trị nhị phân chưa có trong TRAIN. TRAIN chỉ có `has_ois` bằng 1 hoặc thiếu, nên khi gửi 0 model tính như máy có OIS |
| `minimal_input` | Ridge Log chỉ nhận đủ số trường tối thiểu. Nên bổ sung thông số |
| `above_train_max` | Ridge Log dự đoán cao hơn training.max_price_vnd của TRAIN. Giữ nguyên giá |
| `explanation_unavailable` | Có giá nhưng không tính được giải thích; `explanation` là `null` |

Cảnh báo xét từng trường. Một cấu hình có thể không bị cảnh báo mà vẫn lạ ở cách kết hợp các thông số.

**`prediction_interval`** là `null` cho tới khi có hiệu chỉnh trên Calibration. Sau đó có dạng:

```json
{"lower_vnd": 9200000, "upper_vnd": 11800000, "nominal_coverage": 0.9, "method": "split_conformal"}
```

Mức phủ do quy trình hiệu chỉnh quyết định, không tự đặt. Không trả "độ tin cậy" cho từng dự đoán. Nếu chưa đủ dữ liệu Calibration thì nhóm thống nhất với giảng viên.

**`explanation`** tính từ đúng model và đúng đầu vào của lần gọi đó.

- Đóng góp của cột one-hot, cột báo thiếu và đặc trưng phái sinh được cộng về nhóm của trường gốc. Ví dụ `pixel_count` và `ppi` thuộc nhóm màn hình.
- `method` là `linear_shap` cho model tuyến tính, `tree_shap` cho XGBoost và random forest. Ridge Log dùng `log_ridge_group_shap` với mốc là giá dự đoán ở vector trung bình TRAIN sau biến đổi. Giá trị Shapley tính trực tiếp theo nhóm trên thang VNĐ. Xem [quyết định chọn mô hình](DEPLOYMENT_SELECTION.md).
- Trả đủ mọi nhóm; ví dụ trên chỉ ghi ba nhóm cho gọn. `base_value` cộng tất cả đóng góp phải bằng `prediction_vnd`, chênh không quá 100 đồng do làm tròn. Mức này đủ cho sai số `float32` bên trong XGBoost, đo được tối đa 35 đồng trên 650 cấu hình TRAIN. Không thỏa thì trả `null` kèm cảnh báo `explanation_unavailable`.
- Nếu model cuối dùng `storage_ram_ratio`, RAM và bộ nhớ phải gộp thành một nhóm trong `explanation_groups`, vì đặc trưng này thuộc cả hai. Để tách riêng thì `explanation` là `null`.
- `unit` hiện chỉ có `vnd`. Nếu model cuối dự đoán log giá, đóng góp không còn cộng trực tiếp bằng tiền và phải sửa hợp đồng.
- Đây là cách model tính, không phải quan hệ nhân quả.

## GET /analytics/market

Thống kê trên TRAIN đã kiểm mã băm. Chỉ trả số tổng hợp, không trả từng tin, ID hay URL.

Tham số, tất cả tùy chọn và lặp lại được: `brand`, `retailer`, `ram_gb`, `storage_gb`. Ví dụ `?brand=Apple&brand=Samsung&ram_gb=12`. Bộ lọc cùng tên là "hoặc", khác tên là "và".

```json
{
  "source": {"dataset_version": "v1.2", "partition": "train", "date_from": "2026-12-04", "date_to": "2026-12-24"},
  "filters": {"brand": ["Samsung"], "retailer": [], "ram_gb": [], "storage_gb": []},
  "counts": {"offers": 40, "variants": 12, "families": 6, "retailers": 8},
  "price": {"median_vnd": 9900000, "q1_vnd": 6100000, "q3_vnd": 15000000},
  "histogram": {"bin_width_vnd": 4000000, "bins": [{"from_vnd": 0, "to_vnd": 4000000, "offers": 7}]},
  "by_brand": [{"key": "Samsung", "label": "Samsung", "offers": 40, "variants": 12, "families": 6, "median_vnd": 9900000, "q1_vnd": 6100000, "q3_vnd": 15000000}],
  "by_retailer": [{"key": "cellphones", "label": "CellphoneS", "offers": 9, "variants": 8, "families": 5, "median_vnd": 9900000, "q1_vnd": 6100000, "q3_vnd": 15000000}],
  "by_ram_storage": [{"ram_gb": 8, "storage_gb": 256, "offers": 3, "variants": 2, "families": 2, "median_vnd": null, "q1_vnd": null, "q3_vnd": null}],
  "by_release_year": {"missing_offers": 21, "items": [{"release_year": 2025, "offers": 19, "variants": 7, "families": 4, "median_vnd": 9900000, "q1_vnd": 6100000, "q3_vnd": 15000000}]}
}
```

- Mỗi mục trong `by_brand` và `by_retailer` có `key` và `label`. `key` là giá trị gửi lại vào bộ lọc, `label` là chữ hiện cho người dùng, giống `value` và `label` ở `/metadata`. Nhờ vậy trang Thị trường có tên nơi bán ngay cả khi `/metadata` trả 503 vì chưa có model.
- Tính lại trên server theo từng bộ lọc, vì không suy ra được trung vị chung từ các trung vị đã gộp.
- Nhóm dưới 5 tin vẫn trả số đếm nhưng trung vị và tứ phân vị là `null`. Tổng sau lọc dưới 5 tin thì `price` và `histogram` cũng là `null`.
- Bộ lọc không khớp tin nào trả 200 với số đếm bằng 0. Giá trị lọc sai kiểu trả 422.
- Tên bộ lọc lạ, ví dụ `?brands=Apple`, cũng trả 422. Nếu bỏ qua thì người gọi nhận số liệu chưa lọc mà không biết.
- Tin thiếu RAM vẫn nằm trong `by_ram_storage`, ở nhóm có `ram_gb` là `null`. Tin thiếu năm ra mắt chỉ đếm ở `missing_offers`.
- Luôn trả cả số tin, số cấu hình và số dòng máy, vì các tin của cùng một máy không độc lập.
- Số tin theo nơi bán phản ánh phần nhóm thu thập được, không phải thị phần. Giá là giá niêm yết lúc thu thập, không phải giá hiện tại.

Backend đọc gói TRAIN từ thư mục trong biến môi trường `SMARTPRICE_TRAIN_DIR`, mặc định `data/splits`.

## GET /analytics/models

Đọc các tệp đã công bố trong `results/metrics/` và kiểm tính khớp trước khi trả. Không huấn luyện lại khi có yêu cầu.

```json
{
  "run_id": "<mã lần chạy>",
  "partition": "train",
  "candidate": "ridge_selected",
  "offers": 650,
  "families": 139,
  "baseline": "dummy_median",
  "models": [
    {"model": "ridge_selected", "mae_vnd_mean": 4000000, "mae_vnd_std": 800000, "rmse_vnd_mean": 5200000, "r2_mean": 0.8, "mape_pct_mean": 38.0, "train_mae_vnd_mean": 2100000, "mae_gain_pct": 60.0, "fold_mae_vnd": [4000000, 5000000, 4000000, 3000000, 4000000]}
  ],
  "tuning": null,
  "error_analysis": null,
  "global_importance": null,
  "interval_evaluation": null,
  "test": null
}
```

`offers` và `families` là số tin và số dòng máy đã dùng để kiểm tra chéo, lấy từ `tv1_run.json`.

Năm khóa cuối là `null` cho tới khi có tệp kết quả hợp lệ. Frontend hiện "chưa có kết quả", không hiện số thay thế. Cấu trúc bên trong từng khóa sẽ chốt cùng người bàn giao, trong PR đưa kết quả đó vào repo.

## Thời gian chờ và đo hiệu năng

- Frontend đặt thời gian chờ: 5 giây cho `/health`, 10 giây cho các endpoint còn lại. Backend không ngắt giữa chừng một lần dự đoán đang chạy, nên giới hạn này phải nằm ở phía gọi.
- Yêu cầu: từ lúc bấm nút tới lúc hiện kết quả không quá 10 giây. Đo riêng lần gọi đầu sau khi khởi động và ít nhất 30 lần gọi sau đó; ghi trung vị, p95, lớn nhất và cấu hình máy đo.

## TV4 bàn giao

1. `best_model.joblib`: cả pipeline, nhận DataFrame có đủ cột `MODEL_INPUT`. Transformer tự viết phải nằm trong `smartprice/`.
2. `handoff.json` theo mẫu dưới đây. Có thể thêm khóa khác, ví dụ tham số của model.
3. Bảng so sánh trước và sau tuning trên đúng 5 fold đã khóa trong `folds.csv`, ví dụ dùng `PredefinedSplit`. Không gọi lại `GroupKFold` để chia: với phiên bản thư viện đã khóa, kết quả chia khác `folds.csv`.

```json
{
  "estimator": "<tên model>",
  "run_id": "<mã lần chạy>",
  "train_sha256": "<chép từ SHA256SUMS.txt>",
  "folds_sha256": "<chép từ SHA256SUMS.txt>",
  "artifact_sha256": "<SHA-256 của best_model.joblib>",
  "libraries": {"python": "3.12", "scikit-learn": "1.9.1", "numpy": "2.5.5", "pandas": "2.3.3"},
  "smoke_test": {
    "input": {"brand": "Samsung", "retailer": "cellphones", "ram_gb": 8, "storage_gb": 256, "battery_mah": 5000, "collected_at": "2026-12-24"},
    "expected_prediction_vnd": 10500000
  }
}
```

- `libraries` thêm `xgboost` nếu model dùng nó.
- `smoke_test.input` là cấu hình tự đặt, không chép nguyên một tin thật, vì tệp phát hành nằm trên GitHub công khai.
- `expected_prediction_vnd` là giá model dự đoán trên máy TV4, làm tròn tới đồng.

TV1 chạy `python -m backend.make_release` để tạo tệp phát hành rồi mở PR. Script kiểm mã băm và phiên bản thư viện trước khi nạp model, và chỉ ghi tệp khi qua đủ các bước kiểm tra ở trên.

## Test cần có

- 422: thiếu trường, sai kiểu, vượt giới hạn vật lý, trường lạ, JSON hỏng, `NaN`, `Infinity`.
- 503: từng `reason` trong bảng kiểm tra model; sai mã băm thì `joblib.load` không được gọi.
- 500: model giả trong test trả giá âm, 0, `NaN`, vô hạn, hoặc ném lỗi.
- 200: từng loại cảnh báo; đóng góp cộng lại đúng giá; `prediction_interval` là `null` khi chưa hiệu chỉnh.
- `/analytics`: thiếu gói TRAIN, sai mã băm, lọc rỗng, tên bộ lọc lạ, nhóm dưới 5 tin, tin thiếu RAM; vẫn chạy khi model hỏng.
- Frontend: hết thời gian chờ, mất kết nối, phản hồi không phải JSON.

## Thay đổi so với v0.1

| v0.1 | v0.2 |
|---|---|
| `top_features` | Đổi thành `explanation`, trả đủ nhóm và giá trị gốc |
| Bắt buộc `brand`, `retailer`, `collected_at` | Thêm `storage_gb` |
| Không có giới hạn trên cho số | Có giới hạn vật lý và cảnh báo ngoài miền |
| Lỗi theo mặc định của FastAPI (`detail`) | Dạng `error` chung |
| `/health` có `artifact_exists` (trong starter) | Thay bằng `reason` |
| Hai endpoint | Thêm `/metadata`, `/analytics/market`, `/analytics/models` |
