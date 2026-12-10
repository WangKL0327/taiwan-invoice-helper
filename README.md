# 🧾 台灣企業發票 AI 報帳辨識小幫手 (Taiwan Invoice AI Helper)

這是一個基於 **Python + Streamlit + Google Gemini API** 開發的企業會計報帳輔助網頁工具。使用者只需上傳發票照片（支援單張照片包含多張發票），系統即可自動辨識發票資訊、轉換民國年、檢核買方統編、自動拆算 5% 營業稅並預判會計科目，最後提供網頁端人工微調與 Excel (CSV) 匯出功能。

---

## ✨ 核心功能特色
1. **多圖與多發票支援**：可一次上傳多張照片，且單張照片內若包含多張發票，AI 會自動由左至右、由上至下逐一拆解辨識。
2. **台灣稅務邏輯處理**：
   - 自動將民國年（如 `115/12/09`）轉換為西元年（`2026-12-09`）。
   - 自動檢核是否有打買方統一編號，若無則在異常提醒欄標註。
   - 若有打統編但僅印出含稅總計，自動依 5% 營業稅公式回推未稅銷售額與稅額。
3. **會計科目自動分類**：根據賣方名稱與商品明細，自動歸類為交通費、油資與停車費、交際費、誤餐費、文具與辦公用品等科目。
4. **左圖右表互動核對**：利用 `st.session_state` 保留辨識狀態，支援直接在網頁表格雙擊修改數字或文字，不會因為頁面重新整理而遺失資料。
5. **無痛匯出報表**：匯出採用 `utf-8-sig` 編碼的 CSV 檔案，直接使用 Microsoft Excel 開啟不會產生中文亂碼。

---

## 📁 專案檔案結構
在專案資料夾中，只需準備以下三個檔案即可運行與部署：

```text
taiwan-invoice-helper/
├── app.py              # 主程式（包含網頁介面、Gemini API 串接與資料處理邏輯）
├── requirements.txt    # 雲端伺服器所需的 Python 套件清單
└── README.md           # 本專案的完整開發與部署說明文件
```

---

## 🛠️ 第一階段：本機端開發與測試環境建置

### 1. 建立獨立虛擬環境（避開 Windows 系統權限衝突）
在 Windows 電腦開發時，建議在專案資料夾內建立獨立的 `.venv` 虛擬環境，避免直接安裝在全域 `C:\Python311` 導致檔案佔用或權限錯誤（如 `WinError 2`）。

打開終端機（CMD 或 PowerShell），切換至專案資料夾後依序執行：

```bash
# 1. 建立名為 .venv 的虛擬環境
python -m venv .venv

# 2. 啟動虛擬環境 (Windows 指令)
.venv\Scripts\activate
# (啟動成功後，指令列最前方會出現 (.venv) 字樣)

# 3. 安裝所有必要套件 (注意：需使用新版 google-genai 套件，而非舊版 google-generativeai)
pip install -U google-genai pydantic streamlit pandas pillow
```

### 2. 準備 `requirements.txt`
在專案資料夾中建立 `requirements.txt` 檔案，貼上以下內容，供未來雲端部署時自動安裝環境使用：

```text
streamlit
google-genai
pydantic
pandas
pillow
```

### 3. 準備主程式 `app.py`
建立 `app.py` 並貼入完整程式碼（核心設計重點包含：使用 Pydantic 鎖定 `response_schema` 確保輸出 100% 為合法 JSON，並使用 `st.session_state` 防止修改表格時畫面重置）：

```python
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

# 初始化 Session State（確保修改表格或下載檔案時，畫面資料不會重置消失）
if "df_result" not in st.session_state:
    st.session_state.df_result = None

# 2. 側邊欄：API Key 設定（優先讀取雲端 Secrets，本機測試則讀取環境變數或手動輸入）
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

# 3. 定義 Pydantic 資料結構（Structured Outputs 規範）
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
                st.session_state.df_result = df_display
            else:
                st.session_state.df_result = pd.DataFrame()
                st.warning("未在圖片中偵測到任何發票。")

# 5. 畫面呈現：獨立於按鈕之外，確保互動編輯時不會閃退重置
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
        edited_df = st.data_editor(
            st.session_state.df_result, 
            num_rows="dynamic", 
            use_container_width=True,
            key="invoice_editor"
        )

        # 6. 提供 CSV 下載
        csv_data = edited_df.to_csv(index=False).encode("utf-8-sig")
        st.download_button(
            label="📥 匯出報帳明細 (CSV / Excel 可開)",
            data=csv_data,
            file_name="企業發票報帳明細.csv",
            mime="text/csv"
        )
```

### 4. 本機啟動測試
在虛擬環境中執行以下指令，瀏覽器會自動開啟測試網頁：
```bash
streamlit run app.py
```

---

## ☁️ 第二階段：免費部署至 Streamlit Cloud（產生永久分享網址）

### 1. 上傳程式碼至 GitHub
1. 登入 [GitHub](https://github.com)，點擊右上角 `+` ➔ `New repository`。
2. 輸入專案名稱（例如 `taiwan-invoice-helper`）。
   - 💡 **權限設定小撇步**：建議選擇 **`Public`（公開）**，可避免初次使用 Streamlit 串接時因未安裝 GitHub App 權限而找不到專案的問題（由於 API Key 並未寫在程式碼中，設為 Public 依然安全無虞）。
3. 點擊頁面上的 `uploading an existing file`，將 `app.py` 與 `requirements.txt` 拖曳上傳，點擊綠色 **`Commit changes`**。

### 2. 串接 Streamlit Community Cloud 與隱藏金鑰
1. 前往 [Streamlit Community Cloud](https://streamlit.io)，使用 GitHub 帳號登入。
2. 點擊右上角 **`Create app`** ➔ 選擇 **`Yup, I have an app`**。
3. 填寫專案資訊：
   - **Repository**：選擇 `您的帳號/taiwan-invoice-helper`
   - **Branch**：`main`
   - **Main file path**：`app.py`
4. **設定隱藏的 API Key（重要）**：
   - 點擊最下方的 **`Advanced settings...`**。
   - 在 **`Secrets`** 欄位中貼上真實金鑰（務必保留雙引號）：
     ```toml
     GEMINI_API_KEY = "AIzaSy您的真實金鑰貼在這裡"
     ```
   - 點擊 **`Save`**。
5. 點擊 **`Deploy!`**，等待約 1～2 分鐘完成建置，即可取得永久網址（`https://streamlit.app`）分享給同事使用。

---

## 🔄 日後如何更新與維護？
若未來需要修改提示詞（例如新增會計科目）或調整介面：
1. 直接在 GitHub 網頁版點開 `app.py`，點擊右上角的 **鉛筆圖示 (Edit this file)**。
2. 修改完成後按下 **`Commit changes`**。
3. Streamlit Cloud 會在 **30 秒內自動偵測更新並重啟網頁**，無需重新執行部署流程。

---

## ⚠️ 常見問題排除 (Troubleshooting)
- **Q1：`ImportError: cannot import name 'genai' from 'google'`**
  - **原因**：安裝了舊版套件或未在虛擬環境中安裝。
  - **解法**：執行 `pip uninstall -y google-generativeai` 後，重新安裝 `pip install -U google-genai`。
- **Q2：部署時在下拉選單找不到 GitHub 專案**
