# TV4 · Kiểm tra giá trên TRAIN v1.2

## Phạm vi và quyết định

Giữ nguyên bảng tuning của TV4 và ứng viên ridge_selected (alpha 1). Chưa phê duyệt model cuối. Kiểm tra bổ sung trên 650 offer, 139 family, 5 fold cố định. Chỉ dùng TRAIN. Mỗi dự đoán ngoài fold (OOF) đến từ pipeline fit trên 4 fold còn lại. OOF ở đây cũng là dữ liệu so sánh cấu hình, nên vẫn cần đánh giá độc lập sau khi chốt.

| Cấu hình | Giá bị từ chối khi fit đủ TRAIN | Giá OOF bị từ chối | MAE CV (đồng) | MAPE CV |
|---|---:|---:|---:|---:|
| Ridge chọn lọc, alpha 1 | 8 | 15 | 3.966.554 | 38,71% |
| XGBoost FE | 0 | 0 | 3.978.216 | 25,96% |
| Ridge chọn lọc trên log giá, alpha 10, thử nghiệm bổ sung | 0 | 0 | 3.740.336 | 24,91% |

Giá bị từ chối khi làm tròn đến đồng mà kết quả ≤ 0. Giữ cả các dự đoán này trong MAE và MAPE. Không thay đổi nhãn hoặc loại mẫu. Mỗi fold có 130 offer nên MAPE gộp bằng trung bình MAPE từng fold.

## Vì sao Ridge cho giá âm?

Cả 8 offer đều có nhãn dương từ 1,59 đến 4,29 triệu đồng, RAM 3–4 GB và bộ nhớ 64–128 GB. Giá ước lượng từ −2.512.166 đến −237.408 đồng. Đã tái hiện khi dự đoán đơn lẻ lẫn theo lô. Khi phân rã tuyến tính so với trung bình TRAIN, nhóm thương hiệu, camera, RAM và bộ nhớ cùng đóng góp âm lớn ở cả 8 mẫu. Tổng đóng góp kéo kết quả xuống dưới 0 vì Ridge tuyến tính không ràng buộc dấu. Đây là liên hệ trong mô hình. Không có căn cứ sửa giá gốc chỉ từ sai số này.

OOF theo thứ tự fold có 3, 3, 1, 0, 8 trường hợp. Có 7 offer trùng với nhóm 8 khi fit đầy đủ. Backend loại giá sai bằng invalid_prediction, không ép về 0. Script tạo release chặn nhãn final nếu kiểm tra trên TRAIN phát hiện giá sai. Kiểm tra này không bảo đảm mọi đầu vào mới đều được định giá.

## Ứng viên bổ sung

Thử 11 alpha như TV4 với log tự nhiên của giá, dùng exp để trả về đồng trước khi tính sai số. Alpha 10 cho MAE thấp nhất trong lưới mới. MAE giảm khoảng 5,70% nhưng độ lệch chuẩn MAE giữa fold tăng từ 0,78 lên 1,40 triệu và dự đoán OOF tối đa tới 102,43 triệu trong khi giá cao nhất TRAIN là 67,99 triệu. Cần xem sai số phân khúc cao và độ ổn định trước khi thay đổi ứng viên. Nếu dùng mô hình log, cần thống nhất lại giải thích, không lấy exp riêng từng đóng góp SHAP để diễn giải theo đồng. Chưa dùng mô hình này trong API.

## Tái lập

Đặt gói TRAIN ở data/splits, dùng môi trường uv.lock. Chọn thư mục đầu ra mới, giữ riêng ngoài cây mã nguồn.

```bash
uv run --frozen python -m experiments.tv4_price_audit
uv run --frozen python -m experiments.tv4_handoff --model-version review --output-root ../tv4-review
```

Đối chiếu với [bảng tổng hợp](../results/metrics/tv4_price_audit.csv). Dùng đúng bộ joblib, handoff và release sinh cùng lần chạy. Handoff ở gốc repo mô tả artifact của TV4. Một lần dựng khác có thể khác mã lần chạy và checksum. Không sửa checksum thủ công hoặc trộn các bộ tệp. Không commit model, dữ liệu hoặc dự đoán từng offer.
