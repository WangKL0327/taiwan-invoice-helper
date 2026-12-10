import os
import json
import pandas as pd
import streamlit as st
from PIL import Image
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

# 1. 頁面基本設定
st.set_page_config(page_title="企業發票 AI 報帳小幫手", layout="wide")
st.title("🧾 企業發票 AI 報帳辨識小幫手")
st.markdown("上傳發票照片（支援單張照片包含多張發票），系統將自動萃取報帳欄位並分類。")

# 初始化 Session State（用來在頁面重新整理時保留辨識結果）
if "df_result" not in st.session_state:
    st.session_state.df_result = None

# 2. 側邊欄：API Key 設定
with st.sidebar:
    st.header("⚙️ 系統設定")
    secret_key = ""
    if "GEMINI_API_KEY" in st.secrets:
        secret_key = st.secrets["GEMINI_API_KEY"]
    elif os.environ.get("GEMINI_API_KEY"):
        secret_key = os.environ.get("GEMINI_API_KEY")

    if secret_key:
        api_key = secret_key
        st.success("✅ 已成功載入企業專屬 API 金鑰")
    else:
        api_key = st.text_input("請輸入 Gemini API Key", type="password")

# 3. 定義 Pydantic 資料結構
class InvoiceItem(BaseModel):
    name: str = Field(description="商品或服務名稱")
    quantity: float = Field(description="數量")
    unit_price: float = Field(description="單價")
    subtotal: float = Field(description="小計金額")

class TaiwanInvoice(BaseModel):
    invoice_type: str = Field(description="發票類型")
    invoice_number: str | None = Field(description="發票字軌號碼，格式 XX-12345678")
    invoice_period: str | None = Field(description="所屬期別，例如 115年11-12月")
    issue_date: str | None = Field(description="開立日期 YYYY-MM-DD")
    seller_name: str | None = Field(description="賣方營業人名稱")
    seller_tax_id: str | None = Field(description="賣方統一編號（8碼）")
    buyer_tax_id: str | None = Field(description="買方統一編號（8碼），無則填 null")
    tax_type: str = Field(description="課稅別：應稅、零稅率、免稅、未知")
    sales_amount: int | None = Field(description="銷售額（未稅金額）")
    tax_amount: int | None = Field(description="營業稅額")
    total_amount: int | None = Field(description="總計金額（含稅）")
    expense_category: str = Field(description="預判的企業會計報帳科目")
    items: list[InvoiceItem] = Field(default_factory=list, description="消費商品明細")
    accounting_alert: str | None = Field(description="會計異常提醒，正常則填 null")

SYSTEM_PROMPT = """
你是一個專業的「台灣企業會計與電子發票 OCR 辨識專家」。請辨識照片中的「所有」台灣發票並以 JSON 陣列輸出。
規則：
1. 支援單張照片多張發票，由左至右、由上至下逐一辨識。
2. 民國年轉換為西元年 YYYY-MM-DD；期別保留原格式（如 115年11-12月）。
3. 買方統編若未打，buyer_tax_id 填 null 並在 accounting_alert 註明「無買方統編」。
4. 若有打統編但僅印出含稅總計，請依 5% 營業稅回推未稅銷售額與稅額。
5. 會計科目請從以下選擇：["交通費", "油資與停車費", "交際費", "誤餐費", "文具與辦公用品", "郵電費", "修繕費", "雜項購置", "其他"]。
6. 無法辨識的欄位填 null，嚴禁猜測。
"""

# 4. 主畫面：檔案上傳區
uploaded_files = st.file_uploader(
    "請選擇發票圖片檔案（支援 JPG / PNG，可一次多選）", 
    type=["jpg", "jpeg", "png"], 
    accept_multiple_files=True
)

if uploaded_files:
    if not api_key:
        st.warning("⚠️ 請先在左側邊欄輸入 Gemini API Key 才能開始辨識。")
    else:
        if st.button("🚀 開始辨識所有發票", type="primary"):
            client = genai.Client(api_key=api_key)
            all_invoices = []

            progress_bar = st.progress(0)
            for idx, uploaded_file in enumerate(uploaded_files):
                with st.spinner(f"正在辨識：{uploaded_file.name} ..."):
                    image_bytes = uploaded_file.getvalue()
                    
                    response = client.models.generate_content(
                        model="gemini-2.5-flash",
                        contents=[
                            types.Part.from_bytes(data=image_bytes, mime_type=uploaded_file.type),
                            "請辨識這張照片中的所有發票並整理為報帳資料。"
                        ],
                        config=types.GenerateContentConfig(
                            system_instruction=SYSTEM_PROMPT,
                            response_mime_type="application/json",
                            response_schema=list[TaiwanInvoice],
                            temperature=0.1,
                        ),
                    )
                    
                    parsed_list = json.loads(response.text)
                    for inv in parsed_list:
                        inv["source_file"] = uploaded_file.name
                        all_invoices.append(inv)
                
                progress_bar.progress((idx + 1) / len(uploaded_files))

            if all_invoices:
                df = pd.DataFrame(all_invoices)
                df["items_summary"] = df["items"].apply(
                    lambda x: " / ".join([f"{i['name']}x{i['quantity']} (${i['subtotal']})" for i in x]) if x else "無明細"
                )
                
                display_cols = [
                    "source_file", "invoice_number", "issue_date", "seller_name", 
                    "seller_tax_id", "buyer_tax_id", "sales_amount", "tax_amount", 
                    "total_amount", "expense_category", "accounting_alert", "items_summary"
                ]
                df_display = df[display_cols].rename(columns={
                    "source_file": "來源圖片",
                    "invoice_number": "發票號碼",
                    "issue_date": "開立日期",
                    "seller_name": "賣方名稱",
                    "seller_tax_id": "賣方統編",
                    "buyer_tax_id": "買方統編",
                    "sales_amount": "未稅金額",
                    "tax_amount": "稅額",
                    "total_amount": "總計(含稅)",
                    "expense_category": "會計科目",
                    "accounting_alert": "異常提醒",
                    "items_summary": "消費明細"
                })
                # 【關鍵修正】將整理好的表格存入 session_state 記憶起來
                st.session_state.df_result = df_display
            else:
                st.session_state.df_result = pd.DataFrame()
                st.warning("未在圖片中偵測到任何發票。")

# 5. 畫面呈現：獨立於按鈕之外，只要 session_state 有資料就會持續顯示
if st.session_state.df_result is not None and not st.session_state.df_result.empty and uploaded_files:
    st.success(f"✅ 目前共有 {len(st.session_state.df_result)} 筆發票報帳資料（可直接雙擊表格修改內容）。")
    st.divider()
    col1, col2 = st.columns([1, 2])

    with col1:
        st.subheader("🖼️ 上傳圖片預覽")
        for f in uploaded_files:
            st.image(Image.open(f), caption=f.name, use_container_width=True)

    with col2:
        st.subheader("📊 辨識結果明細（可直接點擊修改）")
        # 編輯後的最新表格會存進 edited_df，且畫面不會再重置
        edited_df = st.data_editor(
            st.session_state.df_result, 
            num_rows="dynamic", 
            use_container_width=True,
            key="invoice_editor"
        )

        # 6. 提供 CSV 下載（直接匯出使用者修改後的 edited_df）
        csv_data = edited_df.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            label="📥 匯出報帳明細 (CSV / Excel 可開)",
            data=csv_data,
            file_name="企業發票報帳明細.csv",
            mime="text/csv"
        )
