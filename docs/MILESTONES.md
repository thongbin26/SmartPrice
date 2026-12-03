# 05. Tiến độ & checkpoint

Ngày lập bộ khung: 03/12/2026. Đề cương tổng quan có hạn 01/12/2026 (mốc đã qua; không giả định đã nộp). Hạn checkpoint 50%: 10/12/2026; hạn toàn bộ: 13/01/2027. Tiêu chí checkpoint dưới đây là đề xuất nội bộ, cần xác nhận yêu cầu cụ thể của người hướng dẫn.

| Mốc | Mục tiêu / sản phẩm | Người chính |
|---|---|---|
| 03/12 | Repo, schema, phân công, khảo sát nguồn, thử 50–100 quan sát thực | TV1 + TV2/3/4 |
| 04–05/12 | Crawler từng nguồn, snapshot thử, kiểm tra missing và ước lượng số quan sát hợp lệ; nếu rủi ro thiếu mẫu, trao đổi ngay với người hướng dẫn | TV2/3/4 |
| 06–07/12 | Hợp nhất, chuẩn hóa, EDA sơ bộ, test preprocessing/feature engineering; khóa phiên bản thử và split | TV2/3, TV1 |
| 08–09/12 | Hướng tới ≥1.000 quan sát hợp lệ; hoàn thành EDA ≥5 biểu đồ/≥3 insights, feature engineering sơ bộ; baseline + Ridge/RF/XGB CV sơ bộ | cả nhóm |
| **10/12** | Demo checkpoint: repo, script dữ liệu, dataset, notebook, bảng CV đầu tiên, minh chứng tiến độ và rủi ro | cả nhóm |
| 11–23/12 | Hoàn thiện dataset và pipeline, ablation, CV, tuning, SHAP, error analysis, khoảng dự đoán, khóa model và đánh giá test cuối | cả nhóm |
| 24/12–03/01 | FastAPI + Streamlit, tích hợp model, kiểm thử, giải thích và kết quả thực | TV1, TV2/3/4 hỗ trợ kiểm thử kỹ thuật |
| 04–10/01 | Báo cáo PDF, slide, README, kiểm thử tổng thể, rehearsal | TV1 chủ trì |
| 11–13/01 | Dự phòng lỗi, chạy demo, rà soát toàn bộ, bàn giao trước hạn **13/01/2027** | cả nhóm |

## Checklist checkpoint 10/12 (đề xuất)
- [ ] Repo và môi trường chung chạy được, schema thống nhất.
- [ ] Script thu thập có nguồn, dữ liệu thật, báo cáo số dòng/family/variant và missing; mục tiêu ≥1.000 quan sát hợp lệ (nếu chưa đạt phải báo cáo trung thực và phương án xử lý).
- [ ] EDA ≥5 biểu đồ và ≥3 insights thực tế.
- [ ] Notebook preprocessing + feature engineering sơ bộ; kiểm tra leakage.
- [ ] Split theo family; Dummy baseline và 3 model thử nghiệm cùng CV hoặc ghi rõ phần còn thiếu.
- [ ] Bảng MAE/RMSE/R²/MAPE trên CV, ghi rõ phiên bản data; test chưa mở.
- [ ] Khung FastAPI/Streamlit, danh sách blocker và kế hoạch phần còn lại.

## Checklist hoàn tất 13/01
- [ ] ≥1.000 quan sát tự thu thập, ≥5 feature nghiệp vụ, script/data raw và processed có nguồn.
- [ ] EDA, cleaning, missing/outlier/encoding/scaling, feature engineering có biện luận.
- [ ] Baseline + ≥3 thuật toán, phương pháp đánh giá ≥3 câu, metric phù hợp, bảng trước/sau tuning, đối sánh baseline và test độc lập.
- [ ] SHAP global/local, residual và nhận xét sai số.
- [ ] `best_model.joblib`, `/health`, `/predict` có Pydantic, giá/độ tin cậy phù hợp và top features.
- [ ] Frontend gọi HTTP backend, thử nghiệm phản hồi ≤10 giây, kiểm thử lỗi đầu vào.
- [ ] `report/Final_Report.pdf` 6–8 trang, 6 phần, ≥3 nguồn học thuật; `presentation/Demo_Slides.pdf`, README, demo 15 phút và cả nhóm sẵn sàng phản biện.
