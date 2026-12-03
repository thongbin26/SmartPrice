# 04. Phối hợp và bàn giao công việc

Phân công dưới đây là **phương án dự kiến**, dùng TV1–TV4 để trưởng nhóm điền tên và xác nhận khi giao việc. TV1 sở hữu Frontend, Backend, báo cáo và slide. Mỗi thành viên vẫn tham gia nhiều giai đoạn.

| Vai trò | Trước checkpoint | Sau checkpoint | Sản phẩm sở hữu |
|---|---|---|---|
| TV1 — Team Lead & ML Evaluation | Repo, schema, thiết kế split, baseline, Ridge, tổng hợp CV | Chốt mô hình, kiểm thử test cuối, FastAPI/Streamlit, tích hợp, báo cáo/slide | docs, split/metrics chung, Ridge, 04_Modeling, backend, frontend, report, presentation |
| TV2 — Data Processing & ML | Crawl nguồn được giao, hợp nhất, preprocessing, Random Forest sơ bộ | Cải thiện pipeline, chất lượng dữ liệu và RF, kiểm thử dữ liệu | script nguồn riêng, 02_Preprocessing, preprocessing.py, RF notebook |
| TV3 — Data Analysis & XAI | Crawl nguồn được giao, EDA (≥5 biểu đồ, ≥3 insights), feature engineering | Ablation, SHAP global/local, error analysis | script nguồn riêng, 01_EDA, 03_Feature_Engineering, feature_engineering.py, 05_Explainability |
| TV4 — ML Training & Optimization | Crawl nguồn được giao, XGBoost sơ bộ | Tuning ứng viên tốt nhất, khoảng dự đoán, đóng gói pipeline | script nguồn riêng, XGBoost notebook, tuning/interval, best_model.joblib + metadata |

Nguồn sơ bộ để khảo sát (không mặc định được phép crawl): TV2 CellphoneS/Hoàng Hà Mobile; TV3 Thế Giới Di Động/Viettel Store; TV4 FPT Shop/Di Động Việt. Ưu tiên 1 nguồn khả thi mỗi người trước, mở rộng nguồn thứ hai theo số mẫu và thời gian. TV1 hỗ trợ nếu thiếu dữ liệu. Kiểm tra điều khoản, robots.txt, quyền truy cập; không vượt hạn chế kỹ thuật. Xem `data/collection/README.md`.

## Bàn giao để làm song song
| Ai → Ai | Đầu ra | Điều kiện nghiệm thu |
|---|---|---|
| TV1 → cả nhóm | schema, ML protocol, file demo, git structure | đọc và xác nhận tên cột, ID, metric, nhánh |
| TV2/3/4 → TV2 | script, raw + interim CSV theo nguồn, log | đúng header, URL/ngày, mô tả missing, nguồn được phép |
| TV2 → cả nhóm | dataset chuẩn hóa, mapping ID, thống kê chất lượng | validate thành công, ≥1.000 quan sát thực để nghiệm thu cuối; khóa SHA-256 |
| TV1 → TV2/3/4 | split manifest, split IDs, helper CV | không giao thoa family, cùng checksum/seed; test khóa |
| TV2 & TV3 → TV1/TV4 | preprocessing/feature engineering dạng module | import được, fit trong fold, không dùng target trong X |
| TV1/2/4 → cả nhóm | notebook và CV metrics | cùng tập/splits, metric/đơn vị chuẩn, kết quả tái lập |
| TV4 → TV1/TV3 | pipeline joblib + metadata + 1 input/output mẫu thực | predict trên schema gốc, tương thích môi trường, chỉ file tin cậy |
| TV3 → TV1 | EDA, ablation, SHAP, residual, nhận xét | đủ hình, có diễn giải, phân biệt giả thuyết/kết quả |

### Làm việc không cần chờ nhau
- Dùng fixture nhỏ trong `tests/fixtures` để thử code/contract, **không dùng để huấn luyện hay báo cáo chính thức**. Khi có dữ liệu thực 50–100 dòng, tạo v0.1 dùng thử; 300–500 dòng v0.2 EDA/train sơ bộ; ≥1.000 dòng v1.0 mục tiêu chính thức.
- Mỗi notebook tách riêng. Chuẩn bị hàm/biểu đồ bằng tập thử trước; sau khi có snapshot dữ liệu thật, chạy lại theo cùng protocol. TV1 làm khung API/UI song song, không cần đợi mô hình.
- Chia sẻ dữ liệu thật và joblib qua Drive nhóm nếu được phép (Git mặc định ignore file sinh ra). Công bố đường dẫn nội bộ, phiên bản, SHA-256, schema, số dòng và nhóm. Không commit dữ liệu trái điều khoản; vẫn phải cung cấp dữ liệu và script cho giảng viên theo quyền sử dụng/đề bài. Có thể kiểm tra checksum bằng `Get-FileHash data/processed/dataset.csv -Algorithm SHA256` (PowerShell).

## Git workflow
- `main`: phiên bản ổn định; `develop`: tích hợp; không commit trực tiếp lên main.
- Mỗi người mở nhánh từ develop theo nhiệm vụ: `feat/tv1-evaluation`, `feat/tv2-preprocessing`, `feat/tv2-random-forest`, `feat/tv3-eda-features`, `feat/tv3-explainability`, `feat/tv4-xgboost`, `feat/tv4-tuning`, `feat/backend`, `feat/frontend`. Crawler có thể dùng `feat/crawl-cellphones`... Mỗi nhánh/PR có phạm vi rõ ràng.
- Trước khi tạo nhánh: `git switch develop`, `git pull origin develop`, `git switch -c feat/<task>`.
- Commit file đã làm (`git add <path>`, `git commit -m "feat: ..."`), push `git push -u origin feat/<task>`, mở PR base develop. TV1 review và merge. Không force-push nhánh dùng chung, không chỉnh đồng thời notebook của người khác. Đồng bộ develop thường xuyên.
- PR ghi: làm gì, cách chạy, phiên bản dữ liệu, kết quả thực tế, test, vấn đề chưa giải quyết. Người sở hữu task viết giải thích ngắn và bàn giao kết quả; TV1 viết báo cáo/slide.
- Khi TV1 phát hiện schema/API phải đổi, mở PR trao đổi cả nhóm trước khi thay đổi hợp đồng. Không sửa lặng lẽ.

## Definition of Done
Code chạy được từ môi trường chung; tên file/schema đúng; có nguồn và kết quả tái lập; không leakage hoặc số liệu giả; ghi rõ giới hạn; test liên quan qua; PR được review. Thành viên chịu trách nhiệm giải thích công việc khi phản biện.
