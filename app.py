import os
import json
import pandas as pd
import streamlit as st
from PIL import Image
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

# 1. 頁面基本設定（預設收合側邊欄）
st.set_page_config(page_title="企業發票 AI 報帳小幫手", layout="wide", initial_sidebar_state="collapsed")

# ==========================================
# 🔐 企業專屬密碼驗證機制
# ==========================================
def check_password():
    correct_password = st.secrets.get("APP_PASSWORD", os.environ.get("APP_PASSWORD", ""))
    if not correct_password:
        return True

    if st.session_state.get("password_correct", False):
        return True

    st.title("🔒 企業發票 AI 報帳系統 - 員工驗證")
    st.markdown("請輸入公司內部專用密碼以啟用發票辨識功能：")
    
    col1, _ = st.columns([1, 2])
    with col1:
        pwd_input = st.text_input("存取密碼", type="password", placeholder="請輸入密碼...")
        if st.button("登入系統", type="primary"):
            if pwd_input == correct_password:
                st.session_state["password_correct"] = True
                st.rerun()
            else:
                st.error("❌ 密碼錯誤，請重新輸入或洽詢管理員。")
    return False

if not check_password():
    st.stop()

# ==========================================
# 🏢 台灣統一編號邏輯驗證函式
# ==========================================
def is_valid_tw_tax_id(tax_id: str | None) -> bool:
    """驗證 8 碼台灣統一編號是否符合財政部邏輯檢查碼規則"""
    if not tax_id or not tax_id.isdigit() or len(tax_id) != 8:
        return False
    weights = [1, 2, 1, 2, 1, 2, 4, 1]
    total = 0
    for i in range(8):
        product = int(tax_id[i]) * weights[i]
        total += (product // 10) + (product % 10)
    # 財政部新規：可被 5 整除即為合法（若第7碼為7，total+1 可被 5 整除亦合法）
    if total % 5 == 0:
        return True
    if tax_id[6] == '7' and (total + 1) % 5 == 0:
        return True
    return False

# ==========================================
# 🧾 主應用程式畫面
# ==========================================
st.title("🧾 企業發票 AI 報帳辨識小幫手")
st.markdown("上傳發票照片（支援單張照片包含多張發票），系統將自動萃取報帳欄位、核對公司統編並分類。")

if "df_result" not in st.session_state:
    st.session_state.df_result = None

# 背景靜默讀取 API Key 與 公司統編
api_key = st.secrets.get("GEMINI_API_KEY", os.environ.get("GEMINI_API_KEY", ""))
company_tax_id = str(st.secrets.get("COMPANY_TAX_ID", os.environ.get("COMPANY_TAX_ID", ""))).strip()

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
    accounting_alert: str | None = Field(description="OCR 辨識狀況或異常提醒，正常則填 null")

SYSTEM_PROMPT = """
你是一個專業的「台灣企業會計與電子發票 OCR 辨識專家」。請辨識照片中的「所有」台灣發票並以 JSON 陣列輸出。
規則：
1. 支援單張照片多張發票，由左至右、由上至下逐一辨識。
2. 民國年轉換為西元年 YYYY-MM-DD；期別保留原格式（如 115年11-12月）。
3. 請仔細辨識買方統編（8碼數字），若未打統編請填 null。
4. 若有打統編但僅印出含稅總計，請依 5% 營業稅回推未稅銷售額與稅額。
5. 會計科目請從以下選擇：["交通費", "油資與停車費", "交際費", "誤餐費", "文具與辦公用品", "郵電費", "修繕費", "雜項購置", "其他"]。
6. 若發票有反光、模糊或無法辨識的欄位請填 null，並將異常原因寫入 accounting_alert。
"""

uploaded_files = st.file_uploader(
    "請選擇發票圖片檔案（支援 JPG / PNG，可一次多選）", 
    type=["jpg", "jpeg", "png"], 
    accept_multiple_files=True
)

if uploaded_files:
    if not api_key:
        st.error("⚠️ 系統尚未設定 GEMINI_API_KEY，請聯繫管理員於後台 Secrets 補齊。")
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
                        
                        # ==========================================
                        # 🔍 後端自動化統編核對與邏輯驗證
                        # ==========================================
                        alerts = []
                        # 保留 AI 原本偵測到的畫面模糊等提醒
                        if inv.get("accounting_alert") and "無買方統編" not in inv["accounting_alert"]:
                            alerts.append(inv["accounting_alert"])
                        
                        b_tax = str(inv.get("buyer_tax_id") or "").strip()
                        s_tax = str(inv.get("seller_tax_id") or "").strip()

                        # 1. 核對買方統編是否符合公司統編
                        if not b_tax:
                            alerts.append("⚠️ 未打買方統編")
                        elif company_tax_id and b_tax != company_tax_id:
                            alerts.append(f"❌ 買方統編不符 (辨識為 {b_tax}，非本公司 {company_tax_id})")
                        
                        # 2. 驗證賣方統編檢查碼（防止熱感應紙模糊看錯數字）
                        if s_tax and not is_valid_tw_tax_id(s_tax):
                            alerts.append(f"⚠️ 賣方統編({s_tax})疑似辨識有誤，請人工核對")

                        inv["accounting_alert"] = " | ".join(alerts) if alerts else "✅ 統編與格式正常"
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
                    "accounting_alert": "統編與異常檢核",
                    "items_summary": "消費明細"
                })
                st.session_state.df_result = df_display
            else:
                st.session_state.df_result = pd.DataFrame()
                st.warning("未在圖片中偵測到任何發票。")

# 畫面呈現
if st.session_state.df_result is not None and not st.session_state.df_result.empty and uploaded_files:
    # 統計是否有異常發票並給予醒目提示
    error_count = st.session_state.df_result["統編與異常檢核"].str.contains("❌|⚠️").sum()
    if error_count > 0:
        st.error(f"🚨 注意：共有 {error_count} 筆發票存在「統編不符、未打統編或辨識異常」，請查看下方表格中的【統編與異常檢核】欄位！")
    else:
        st.success(f"✅ 完美！共 {len(st.session_state.df_result)} 筆發票皆通過公司統編核對（可直接雙擊表格微調內容）。")
        
    st.divider()
    col1, col2 = st.columns([1, 2])

    with col1:
        st.subheader("🖼️ 上傳圖片預覽")
        for f in uploaded_files:
            st.image(Image.open(f), caption=f.name, use_container_width=True)

    with col2:
        st.subheader("📊 辨識結果明細（可直接點擊修改）")
        edited_df = st.data_editor(
            st.session_state.df_result, 
            num_rows="dynamic", 
            use_container_width=True,
            key="invoice_editor"
        )

        # 提供 CSV 下載
        csv_data = edited_df.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            label="📥 匯出報帳明細 (CSV / Excel 可開)",
            data=csv_data,
            file_name="企業發票報帳明細.csv",
            mime="text/csv"
        )
