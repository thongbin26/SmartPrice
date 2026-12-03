# 01. Tổng quan dự án

## Bài toán
SmartPrice ước lượng **giá chào bán công khai (VNĐ) của smartphone mới tại nhà bán lẻ ở Việt Nam**, dựa trên cấu hình và thông tin thị trường tại thời điểm thu thập. Đây là hồi quy có giám sát, không phải dự báo giá trong tương lai hoặc định giá điện thoại cũ. Giá trả góp, ưu đãi có điều kiện, thu cũ đổi mới và hàng tân trang nằm ngoài phạm vi. Kết quả mang tính tham khảo, không bảo đảm là giá bán thực tế tại mọi thời điểm.

## Mục tiêu
- Tự thu thập tối thiểu 1.000 quan sát hợp lệ, ít nhất 5 đặc trưng nghiệp vụ. Mục tiêu phấn đấu 1.500–3.000 nếu nguồn cho phép. Không tăng mẫu giả tạo bằng màu/URL/giá lặp.
- Tối thiểu 5 biểu đồ EDA và 3 insights có liên hệ với mô hình.
- Làm sạch, xử lý missing/outliers, encoding, scaling và tạo đặc trưng mới.
- DummyRegressor (median) làm baseline; Ridge, Random Forest, XGBoost là 3 thuật toán chính. So sánh trên cùng split; chọn mô hình bằng CV, tuning và so sánh trước/sau; kiểm thử trên dòng máy chưa thấy.
- SHAP global/local, residual plot; khoảng dự đoán được hiệu chỉnh nếu đủ dữ liệu (không bịa confidence).
- FastAPI + Streamlit tách biệt, `/health`, `/predict`, Pydantic; dự đoán, khoảng dự đoán và top features; phản hồi ≤ 10 giây.
- Báo cáo cuối kỳ PDF 6–8 trang: Abstract, Introduction, Related Work (≥3 tài liệu học thuật), Methodology, Experiments & Results, Conclusion & Limitations. Demo bảo vệ 15 phút.

## Phạm vi sản phẩm
1. Nhập cấu hình điện thoại, trả giá ước lượng và giải thích.
2. Dashboard phân tích thị trường từ dữ liệu đã thu thập.
3. Trang so sánh mô hình, sai số và SHAP. So sánh hai cấu hình là tùy chọn, không ưu tiên trước các yêu cầu chính.

## Nguồn tham khảo
- Project Module 3.pdf của DUT AI, Bài 18 (trang 1–8): yêu cầu kỹ thuật và rubric.
- Đề cương tổng quan SmartPrice đã thống nhất; tiến độ 50% ngày 10/12/2026, hoàn tất ngày 13/01/2027.
- Báo cáo nhóm 3 khóa trước về dự đoán giá laptop chỉ dùng tham khảo phương pháp, không lấy lại dữ liệu.

Không có kết quả thực nghiệm tại thời điểm tạo starter kit. Mọi mục tiêu số lượng và chất lượng phải được kiểm chứng bằng dữ liệu thực.
