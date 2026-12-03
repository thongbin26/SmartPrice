"""TV1 starter UI; final prediction and charts are still TODO."""
import os
import requests
import streamlit as st

st.set_page_config(page_title="SmartPrice", page_icon="📱", layout="wide")
st.title("SmartPrice")
st.caption("Module 3 · Smartphone Price Prediction · Starter")
st.info("Chưa kết nối mô hình thực nghiệm. Không hiển thị giá dự đoán giả.")
api_url = os.environ.get("SMARTPRICE_API_URL", "http://127.0.0.1:8000").rstrip("/")
if st.button("Kiểm tra Backend"):
    try:
        r = requests.get(f"{api_url}/health", timeout=5)
        if r.ok:
            st.success("Backend sẵn sàng")
        else:
            st.warning(f"Backend chưa sẵn sàng (HTTP {r.status_code})")
        st.json(r.json())
    except (requests.RequestException, ValueError) as exc:
        st.error(f"Không thể kiểm tra API: {exc}")
st.markdown("**TODO TV1:** Form cấu hình, gọi POST /predict, hiển thị giá/khoảng dự đoán/SHAP, dashboard thị trường và đánh giá model.")
