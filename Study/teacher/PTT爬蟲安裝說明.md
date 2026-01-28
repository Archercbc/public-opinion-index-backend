# PTT 爬蟲安裝說明

### 步驟 3: 安裝 Python 套件
開啟命令提示字元（Windows）或終端機（macOS/Linux），執行以下命令：

# 安裝必要套件
pip install selenium
pip install beautifulsoup4
pip install requests
pip install webdriver-manager
pip install lxml
```

### 步驟 4: 驗證安裝
```bash
# 檢查 Python 版本
python --version

# 檢查套件是否安裝成功
python -c "import selenium; print('Selenium 安裝成功')"
python -c "import bs4; print('BeautifulSoup 安裝成功')"
python -c "import requests; print('Requests 安裝成功')"
python -c "import webdriver_manager; print('WebDriver Manager 安裝成功')"
```

## 📁 檔案準備

### 只需要一個檔案
- **`ptt_crawler.py`** - 完整的 PTT 爬蟲程式

### 檔案結構
```
你的目錄/
├── ptt_crawler.py      # 主程式檔案
└── (執行後會自動建立)
    ├── href/ptt/       # URL 收集結果
    └── data/ptt/legislator/ # 爬取資料結果
```

## 🚀 執行方式

### 基本執行
```bash
python ptt_crawler.py
```

### 執行後會自動：
1. **搜尋「鄭麗文」** - 在 PTT 各版搜尋相關文章
2. **收集文章 URL** - 提取所有相關文章連結
3. **爬取文章內容** - 使用多執行緒爬取文章內容和留言
4. **儲存完整資料** - 自動建立目錄並儲存資料
5. **顯示統計結果** - 爬取文章數、留言數等資訊

## ⚙️ 自訂設定

### 修改搜尋目標
編輯 `ptt_crawler.py` 檔案，找到以下部分：
```python
# 測試參數
test_name = "鄭麗文"        # 改為你要搜尋的目標
test_threads = 1            # 執行緒數 (1-8)
test_headless = True        # 無頭模式 (True/False)
```

### 執行緒設定建議
- **1-2 執行緒**: 穩定但較慢，適合初次使用
- **3-5 執行緒**: 平衡效能和穩定性，推薦設定
- **6-8 執行緒**: 最快但可能觸發反爬蟲機制

### 無頭模式設定
- **headless=True**: 背景執行，較快，推薦設定
- **headless=False**: 可視化執行，較慢但便於除錯

## 📊 輸出結果

### 執行成功後會得到：
1. **URL 收集結果**: `href/ptt/目標.json`
2. **完整爬取資料**: `data/ptt/legislator/目標.json`
3. **統計資訊**: 爬取文章數、留言數等

### 資料格式範例
```json
[
  {
    "url": "https://www.ptt.cc/bbs/Gossiping/M.1753676158.A.FC6.html",
    "title": "文章標題",
    "content": "文章內容",
    "author": "作者",
    "date": "2025-10-24",
    "comments": [
      {
        "author": "留言者",
        "content": "留言內容",
        "date": "2025-10-24"
      }
    ]
  }
]
```
