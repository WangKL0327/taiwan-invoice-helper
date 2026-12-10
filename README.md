# 🧾 台灣企業發票 AI 報帳辨識小幫手

這是一個基於 **Python + Streamlit + Google Gemini API** 開發的企業會計報帳輔助工具。員工登入專屬密碼並上傳發票照片（支援單張照片包含多張發票）後，系統會自動辨識發票資訊、轉換民國年、核對公司統編、拆算 5% 營業稅並預判會計科目，最後提供網頁端微調與 Excel (CSV) 匯出。

---

## ✨ 核心功能特色

* **企業級資安防護**：內建員工登入密碼鎖（`APP_PASSWORD`），API 金鑰、密碼與公司統編皆加密存放於雲端後台 `Secrets`，不暴露於程式碼中。
* **多圖與多發票辨識**：可一次上傳多張照片，單張照片內若有多張發票，AI 會由左至右、由上至下逐一拆解。
* **台灣稅務與統編自動核對**：
  * **買方統編比對**：自動與後台設定的 `COMPANY_TAX_ID` 核對，標示「✅ 統編正常」、「⚠️ 未打買方統編」或「❌ 買方統編不符」。
  * **賣方統編邏輯驗證**：內建財政部 8 碼統編檢查碼（Checksum）公式，防止熱感應紙模糊導致數字誤判。
  * **日期與稅額換算**：自動將民國年轉為西元年（`YYYY-MM-DD`）；若僅印出含稅總計，自動依 5% 營業稅回推未稅銷售額與稅額。
* **互動式核對與匯出**：利用 `st.session_state` 保留辨識狀態，支援在網頁表格雙擊修改內容，並匯出 `utf-8-sig` 編碼的 CSV 檔（Excel 開啟不亂碼）。

---

## 📁 專案檔案結構

```text
taiwan-invoice-helper/
├── app.py              # 主程式（密碼驗證、統編檢查、Gemini API 串接與網頁介面）
├── requirements.txt    # 雲端伺服器所需的 Python 套件清單
└── README.md           # 專案建置與部署說明文件
```

---

## 🛠️ 第一階段：本機端環境建置與測試

### 1. 建立獨立虛擬環境（Windows 建議步驟）
在專案資料夾內建立獨立的 `.venv` 虛擬環境，可避開全域 `C:\Python311` 的系統權限與檔案佔用錯誤（`WinError 2`）：

```bash
# 建立虛擬環境
python -m venv .venv

# 啟動虛擬環境 (Windows)
.venv\Scripts\activate

# 安裝必要套件（務必使用新版 google-genai）
pip install -U google-genai pydantic streamlit pandas pillow
```

### 2. 建立套件清單 (`requirements.txt`)
在專案資料夾新增 `requirements.txt`，內容如下：

```text
streamlit
google-genai
pydantic
pandas
pillow
```

### 3. 本機啟動測試
確認 `app.py` 已放置於專案資料夾後，執行以下指令啟動網頁（本機若未設定密碼環境變數，會自動跳過登入畫面直接進入測試）：

```bash
streamlit run app.py
```

---

## ☁️ 第二階段：部署至 Streamlit Cloud（產生永久網址）

### 1. 上傳程式碼至 GitHub
1. 登入 GitHub，點擊右上角 `+` ➔ `New repository` 建立新專案（建議設為 **`Public`**，可避免初次使用 Streamlit 串接時因未安裝 GitHub App 權限而找不到專案；所有機密參數皆存放在 Streamlit 後台，公開程式碼依然安全）。
2. 點擊 `uploading an existing file`，將 `app.py`、`requirements.txt` 與 `README.md` 上傳並按下 **`Commit changes`**。

### 2. 串接部署與設定機密參數 (`Secrets`)
1. 前往 [Streamlit Community Cloud](https://streamlit.io) 並使用 GitHub 帳號登入。
2. 點擊右上角 **`Create app`** ➔ **`Yup, I have an app`**，選擇對應的 Repository、`main` 分支與 `app.py`。
3. 點擊最下方的 **`Advanced settings...`**（若已部署過，則從 App 列表右側 `⋮` ➔ `Settings` ➔ `Secrets` 進入），貼上以下三組設定（請保留雙引號）：

```toml
GEMINI_API_KEY = "AIzaSy您的真實金鑰貼在這裡"
APP_PASSWORD = "設定您的公司專屬登入密碼"
COMPANY_TAX_ID = "12345678"
```

4. 點擊 **`Save`** 後按下 **`Deploy!`**，等待約 1～2 分鐘即可取得永久分享網址。

---

## 🔄 日後維護與更新方式

* **修改程式邏輯或會計科目**：直接在 GitHub 網頁版打開 `app.py` ➔ 點擊右上角鉛筆圖示編輯 ➔ 按下 **`Commit changes`**，Streamlit Cloud 會在 **30 秒內自動更新**。
* **更換登入密碼、統編或 API Key**：直接進入 Streamlit Cloud 後台的 `Settings` ➔ `Secrets` 修改並儲存即可立即生效，無需更動程式碼。

---

## ⚠️ 常見問題排除

* **Q1：`ImportError: cannot import name 'genai' from 'google'`**
  * **解法**：執行 `pip uninstall -y google-generativeai` 移除舊套件，再執行 `pip install -U google-genai`。
* **Q2：部署時在下拉選單找不到 GitHub 專案**
  * **解法**：進入 GitHub 專案的 `Settings` ➔ 最下方 `Danger Zone` ➔ 將專案權限改為 `Public` 即可立刻抓到。
* **Q3：修改表格內容時，畫面重置回到「開始辨識」狀態**
  * **解法**：確保 `app.py` 中使用 `st.session_state.df_result` 儲存辨識結果，並將顯示表格的區塊放在 `if st.button(...)` 判斷式之外。
