# SmartPrice | Module 3 — Data Science & Machine Learning

**Đề tài:** Xây dựng hệ thống dự đoán giá bán điện thoại thông minh tại Việt Nam bằng Machine Learning.

**Nhóm:** 4 thành viên (TV1 trưởng nhóm; TV2–TV4 thành viên).  
**Checkpoint 50% · 15/12/2026** — Đã chạy baseline và so sánh mô hình trên 943 quan sát thật. Hạn cuối dự án 13/01/2027. Đây là pilot, còn thiếu ít nhất 57 quan sát để đạt mốc 1.000.

## Xem nhanh kết quả

[Đối chiếu PR thành viên và kết quả rà soát 20/12](docs/PR_REVIEW.md)

- [Baseline trung vị và Ridge](notebooks/experiments/01_baseline_ridge.ipynb) · [EDA](notebooks/01_EDA.ipynb) · [So sánh mô hình](notebooks/04_Modeling.ipynb)
- [Bảng tổng hợp](results/metrics/checkpoint_pilot/model_comparison.csv) · [35 kết quả theo fold](results/metrics/checkpoint_pilot/cv_folds.csv) · [Thông tin phiên bản](results/metrics/checkpoint_pilot/manifest.json)
- [Hướng dẫn tái lập, hạn chế và việc tiếp theo](docs/CHECKPOINT.md)

Sai số tuyệt đối trung bình của Dummy Median là 10,474 triệu đồng. Ridge đạt 4,024 triệu, giảm 61,6%. Random Forest đạt 3,550 triệu. Tất cả kết quả dùng cùng 5 fold trên train. Chưa đánh giá trên test.

## 1. Bắt đầu từ đây

- [Hướng dẫn tạo GitHub và mời thành viên](docs/SETUP_GITHUB.md)
- [Tổng quan và phạm vi](docs/PROJECT_OVERVIEW.md)
- [Quy chuẩn dữ liệu bắt buộc](docs/DATA_SCHEMA.md)
- [Quy trình thực nghiệm ML](docs/ML_PROTOCOL.md)
- [Phối hợp nhóm, phân công dự kiến và bàn giao](docs/TEAM_WORKFLOW.md)
- [Checkpoint, tiến độ và tiêu chuẩn hoàn thành](docs/MILESTONES.md)
- [Hợp đồng API](docs/API_CONTRACT.md)
- [Hướng dẫn thu thập dữ liệu](data/collection/README.md)

## 2. Cài đặt (Windows PowerShell)

Yêu cầu Git và uv (Python 3.12). Mở terminal tại thư mục chứa file `pyproject.toml`.

```powershell
uv sync --python 3.12
uv run python -m pytest -q
uv run jupyter lab
```

Trưởng nhóm chạy `uv sync` và commit `uv.lock` trước khi các thành viên clone. Các thành viên sau đó dùng `uv sync --locked`. Không chia sẻ `.venv`. Nếu chưa có uv, xem https://docs.astral.sh/uv/getting-started/installation/.

Kiểm tra dữ liệu minh họa (chỉ dùng thử công cụ, tuyệt đối không dùng cho báo cáo):

```powershell
uv run python -m smartprice.validate tests/fixtures/demo_offers.csv --demo
uv run python -m smartprice.split tests/fixtures/demo_offers.csv --demo --out-dir tests/_demo_splits
```

Với tập thử **dữ liệu thực** chưa đủ 1.000 dòng (không dùng `--demo`):

```powershell
uv run python -m smartprice.validate data/processed/pilot.csv --pilot
uv run python -m smartprice.split data/processed/pilot.csv --pilot --out-dir data/splits/pilot
```

Pilot chỉ dùng phát triển sơ bộ; nếu gọi `load_partition` cần `allow_pilot=True`. Không dùng pilot để báo cáo kết quả nghiệm thu cuối.

Sau khi có dữ liệu thật đã chuẩn hóa:

```powershell
uv run python -m smartprice.validate data/processed/dataset.csv
uv run python -m smartprice.split data/processed/dataset.csv --out-dir data/splits
```

Chỉ TV1 tạo split chính thức. Không tự tạo lại split hoặc thay dữ liệu sau khi đã khóa phiên bản mà chưa thống nhất.

## 3. Cấu trúc repository

```text
SmartPrice/
├── docs/                         # Quy chuẩn, nhiệm vụ và kế hoạch
├── data/
│   ├── collection/               # Script tự thu thập, hướng dẫn nguồn
│   ├── raw/                      # Dữ liệu gốc, giữ nguyên
│   ├── interim/                  # CSV từng nguồn theo schema chung
│   ├── processed/                # Dataset đã làm sạch, chưa fit encoding/scaling
│   ├── splits/                   # Chỉ số phân chia theo nhóm và manifest
│   └── schema_template.csv       # Header chuẩn
├── notebooks/
│   ├── 01_EDA.ipynb
│   ├── 02_Preprocessing.ipynb
│   ├── 03_Feature_Engineering.ipynb
│   ├── 04_Modeling.ipynb          # Tổng hợp thí nghiệm
│   ├── 05_Explainability.ipynb
│   └── experiments/             # Notebook riêng của Ridge, RF và XGBoost
├── smartprice/                   # Mã Python dùng chung, validation/split/metrics
├── backend/                      # FastAPI, schemas.py, model/best_model.joblib
├── frontend/                     # Streamlit
├── results/                      # Bảng kết quả, biểu đồ thực nghiệm
├── report/                       # Final_Report.pdf (sẽ bổ sung)
├── presentation/                 # Demo_Slides.pdf (sẽ bổ sung)
├── tests/                        # Test hợp đồng dữ liệu và mã dùng chung
├── pyproject.toml
└── .gitignore
```

## 4. Quy tắc làm việc

Không đưa dataset tải sẵn từ Kaggle/UCI/Hugging Face, dữ liệu giả lập, thông tin bí mật hoặc file mô hình chưa kiểm tra lên phiên bản chính thức. File mẫu trong `tests/fixtures/` chỉ phục vụ kiểm thử, không phải dữ liệu dự án. Dữ liệu và mô hình sinh ra được bỏ qua bởi Git mặc định: trưởng nhóm lưu bản có kiểm soát quyền truy cập trên Drive, công bố checksum/phiên bản và chỉ đưa vào gói nộp hoặc repo khi quyền sử dụng nguồn cho phép. Giữ script thu thập, notebook, kết quả thực và manifest trong Git. Xem `docs/TEAM_WORKFLOW.md`.

## 5. Chạy khung ứng dụng (chưa có mô hình)

Terminal 1:

```powershell
uv run uvicorn backend.main:app --reload --port 8000
```

Terminal 2:

```powershell
uv run streamlit run frontend/app.py
```

FastAPI tại http://127.0.0.1:8000/docs; Streamlit mặc định http://localhost:8501. Khung `/health` và `/predict` báo chưa sẵn sàng, không tạo giá dự đoán giả. TV1 sẽ hoàn thiện sau khi nhận pipeline đã huấn luyện.
