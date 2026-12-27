# Đối chiếu đóng góp trước khi tích hợp

Các liên kết dẫn tới mã nguồn của từng thành viên tại ngày 20/12/2026. PR #7 tập hợp và điều chỉnh các phần việc dưới đây. Commit tích hợp không phản ánh đầy đủ tác giả của từng phần.

| PR | Người mở PR | Phiên bản gốc | Phạm vi và cách xử lý |
|---|---|---|---|
| [#1](https://github.com/thongbin26/SmartPrice/pull/1) | hmngoc476 | [b51e4b6](https://github.com/thongbin26/SmartPrice/tree/b51e4b62be70d80c767b3d2870d504040d6a8cb8) | FPT Shop và Di Động Việt. Đã sửa bộ đọc giá và bộ nhớ. |
| [#2](https://github.com/thongbin26/SmartPrice/pull/2) | hmngoc476 | [4277032](https://github.com/thongbin26/SmartPrice/tree/42770323a7d24ce0d46b23a4e8e3bc162ab9d1c6) | XGBoost, thời gian huấn luyện và chênh lệch MAE. Dùng pipeline chung thay cho nhánh dự phòng. |
| [#3](https://github.com/thongbin26/SmartPrice/pull/3) | Seven777-gh | [30ed1f8](https://github.com/thongbin26/SmartPrice/tree/30ed1f854af2f045cbe9750f0ef8c81377430665) | Crawler và hợp nhất dữ liệu. Đã bổ sung kiểm tra trùng và chuẩn hóa tên. |
| [#4](https://github.com/thongbin26/SmartPrice/pull/4) | Seven777-gh | [f24a077](https://github.com/thongbin26/SmartPrice/tree/f24a07779f1acb6ab8a0234077e802b7c1a20dda) | Tiền xử lý và kiểm thử. Notebook hiện dùng cùng tập train với các mô hình. |
| [#5](https://github.com/thongbin26/SmartPrice/pull/5) | Seven777-gh | [ecfa68d](https://github.com/thongbin26/SmartPrice/tree/ecfa68d661b040c89c1dbb438b559883c6f9ce58) | Lưới 9 cấu hình Random Forest. Bảng pilot 431 dòng được giữ tại PR gốc. |
| [#6](https://github.com/thongbin26/SmartPrice/pull/6) | ngolananh54321-lab | [c3590ee](https://github.com/thongbin26/SmartPrice/tree/c3590ee498f8f42f6c17b6af6ee6e0f22b5f5b3a) | EDA, đặc trưng, kiểm thử và thu thập. Pilot 468 dòng và script MobileCity được giữ ở PR gốc. Chưa dùng MobileCity do cần xác minh quyền sử dụng. |

[PR #7](https://github.com/thongbin26/SmartPrice/pull/7) do thongbin26 mở, gồm quy trình đánh giá chung, baseline, đối chiếu kết quả và kiểm thử. Khi đánh giá đóng góp, xem cả mục Commits và Files changed của từng PR. Các kết quả thử nghiệm dùng dữ liệu khác nhau cần được giữ riêng.

## Chạy lại sau rà soát

Dữ liệu ngày 15/12 và các notebook báo cáo gắn với [d0590c0](https://github.com/thongbin26/SmartPrice/tree/d0590c04fa946ad6080de4615d5134810213af7d). Dùng phiên bản đó nếu cần dựng lại đúng dữ liệu cũ từ CSV nguồn. Với phiên bản mới, chuẩn bị đúng 8 CSV theo inputs.sha256, dùng thư mục trống và chạy từ gốc repo.

```sh
uv run python data/collection/merge_sources.py --interim data/interim/checkpoint --out data/processed/review/pilot.csv
uv run python -m smartprice.split data/processed/review/pilot.csv --pilot --out-dir data/processed/review/split
uv run python -m smartprice.checkpoint --dataset data/processed/review/pilot.csv --split-dir data/processed/review/split --out data/processed/review/results
uv run python -m experiments.grouped_diagnostics --dataset data/processed/review/pilot.csv --split-dir data/processed/review/split
```

Thêm `--rf-grid` vào lệnh cuối để thử lưới của PR #5. Kết quả tìm kiếm là điểm chọn cấu hình trên train. Chỉ mở test khi đã chốt mô hình.

[Đợt kiểm tra mới](../results/metrics/review_943/model_comparison.csv) thay đổi 12 giá trị thương hiệu, vẫn dùng đúng 943 quan sát và cùng nhóm kiểm định. MAE Random Forest tăng từ 3,550 lên 3,569 triệu đồng. Chưa đủ 1.000 mẫu. Mã lần chạy có thêm dấu vân tay SHA-256 của mã nguồn smartprice, phiên bản thư viện chính và chế độ chạy.
