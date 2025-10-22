# Windows 電腦教室安裝指南

## 🖥️ 為什麼選擇 Windows 電腦教室？

### 1. AI 模型與資料處理效能
- **CUDA 支援完善**: Windows 可完整使用 NVIDIA GPU 加速，能加快 AI 模型推論與資料分析
  - **原因**: Mac 不支援 NVIDIA GPU，模型與資料運算僅能用 CPU，處理速度明顯較慢
- **記憶體使用穩定**: Windows 在大型資料集下執行 pandas、numpy、jieba 等套件較穩定，能減少記憶體溢出問題
  - **原因**: Windows 的記憶體管理機制與 Python 套件相容性更好，減少記憶體洩漏問題

### 2. 爬蟲與自動化任務穩定性
- **Selenium + ChromeDriver**: Windows 下可自動管理驅動版本與路徑，執行穩定
  - **原因**: Windows 的 ChromeDriver 自動下載和路徑管理機制最完善，Mac 需要手動設定環境變數和權限
- **多執行緒效率**: Windows 對 I/O 密集型任務（如多網站爬蟲）效能較佳，網路請求切換流暢
  - **原因**: Windows 的執行緒調度機制更適合 I/O 密集型任務，爬蟲需要大量網路請求和等待回應，Windows 的執行緒切換效率更高

### 3. 資料分析與視覺化呈現
- **matplotlib / seaborn**: Windows 顯示比例正確，圖表排版穩定
  - **原因**: Windows 的 DPI 設定和字體渲染機制與 matplotlib 相容性最好，Mac 的 Retina 顯示器會導致圖表比例計算錯誤
- **中文處理支援**: Windows 的中文字體與編碼環境較完整，jieba、pandas 在處理中文資料時不易出現亂碼或分詞誤差
  - **原因**: Windows 的中文編碼處理機制更標準，jieba 的詞典載入和分詞算法在 Windows 下執行更穩定

### 4. 系統監控與開發工具
- **psutil**: Windows 下直接安裝，Mac 需要額外編譯工具
  - **原因**: psutil 需要編譯 C 擴展來存取系統 API，Windows 提供預編譯的 wheel 套件，Mac 需要安裝 Xcode 和編譯工具鏈
- **Visual Studio Code**: Windows 版本功能最完整，擴展支援最好
  - **原因**: VS Code 是微軟開發的，在 Windows 上整合度最高，擴展市場的套件主要針對 Windows 環境測試

## ⚠️ Mac vs Windows 套件實際差異比較

| 套件類型                          | Windows                    | Mac 問題                       |
|----------------------------------------|----------------------|--------------------------------|
| **selenium / webdriver-manager**       | ✅ 自動安裝與運行穩定 | ❌ 需手動設定路徑與權限         |
| **beautifulsoup4**                     | ✅ 正常解析 HTML     | ⚠️ 個別編碼情況下解析異常       |
| **google-generativeai / transformers** | ✅ 模型執行穩定       | ⚠️ 無 GPU 加速、速度慢        |
| **pandas / numpy**                     | ✅ 運算效率高、穩定   | ⚠️ 大型數據集處理較慢          |
| **matplotlib / seaborn**               | ✅ 顯示比例正確       | ❌ 圖表比例錯亂、字體異常     |
| **psutil**                             | ✅ 直接安裝可用       | ❌ 需額外安裝編譯工具         |
| **requests**                           | ✅ 網路請求穩定       | ⚠️ SSL 憑證與代理設定較複雜   |

## 🚀 Windows 環境準備



### 2. 必要軟體安裝順序
```bash
# 1. 安裝 Python 3.11 (必須)
# 2. 安裝 Node.js 18 (前端需要)
# 3. 安裝 MongoDB (資料庫)
# 4. 安裝 Chrome 瀏覽器 (爬蟲需要)
```

## 📦 套件安裝詳細步驟

### 1. Python 環境設定
```bash
# 下載 Python 3.11.9
# 網址: https://www.python.org/downloads/windows/

# 安裝時注意事項:
# ✅ 勾選 "Add Python to PATH"
# ✅ 勾選 "Install for all users"
# ✅ 勾選 "Create shortcuts for installed applications"

# 驗證安裝
python --version
pip --version
```

### 2. 虛擬環境建立
```bash
# 建立專案目錄
mkdir social-media-analyze
cd social-media-analyze

# 建立虛擬環境
python -m venv venv

# 啟動虛擬環境
venv\Scripts\activate

# 升級 pip
python -m pip install --upgrade pip
```

### 3. 後端套件安裝
```bash
# 核心套件 (必須按順序安裝)
pip install wheel
pip install setuptools
pip install pymongo==4.13.0
pip install flask==3.1.1
pip install flask-cors==5.0.1

# 爬蟲套件
pip install selenium==4.32.0
pip install webdriver-manager==4.0.2
pip install beautifulsoup4==4.13.4
pip install requests==2.32.3

# 數據處理套件
pip install pandas==2.1.3
pip install numpy==2.3.0
pip install jieba==0.42.1

# AI 套件
pip install google-generativeai==0.8.4

# 系統監控套件
pip install psutil>=5.9.0

# 其他必要套件
pip install python-dotenv==1.1.0
pip install pytz==2025.2
pip install click==8.2.0
pip install colorama==0.4.6
```

### 4. 前端環境設定
```bash
# 下載 Node.js 18.19.0 LTS
# 網址: https://nodejs.org/en/download/

# 驗證安裝
node --version
npm --version

# 安裝 Angular CLI
npm install -g @angular/cli@19.2.13

# 驗證 Angular CLI
ng version
```

### 5. 資料庫安裝
```bash
# 下載 MongoDB Community Server
# 網址: https://www.mongodb.com/try/download/community

# 安裝注意事項:
# ✅ 選擇 "Complete" 安裝
# ✅ 勾選 "Install MongoDB as a Service"
# ✅ 勾選 "Run service as Network Service user"
# ✅ 勾選 "Install MongoDB Compass"

# 啟動 MongoDB 服務
net start MongoDB

# 驗證安裝
mongo --version
```

### 6. Chrome 瀏覽器安裝
```bash
# 下載 Chrome 瀏覽器
# 網址: https://www.google.com/chrome/

# 安裝注意事項:
# ✅ 選擇 "為所有使用者安裝"
# ✅ 勾選 "將 Chrome 設為預設瀏覽器"
# ✅ 勾選 "傳送使用統計資料和當機報告"

# 驗證安裝
chrome --version
```

## 🔧 環境配置

### 1. 環境變數設定
```bash
MONGODB_URI=mongodb://localhost:27017/
MONGODB_DBNAME=legislator_recall
```

**最後更新**: 2025-01-22  
**版本**: 2.0.0  
**適用環境**: Windows 10/11 電腦教室  
**維護者**: 社會媒體分析專案團隊
