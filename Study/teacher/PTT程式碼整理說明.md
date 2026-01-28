# PTT 爬蟲程式碼整理說明





### 輸出目錄結構
```
執行目錄/
├── href/ptt/           # URL 收集結果
│   └── 鄭麗文.json     # 收集到的 PTT 文章 URL
├── data/ptt/legislator/ # 爬取資料結果
│   └── 鄭麗文.json     # 完整的文章和留言資料
└── ptt_crawler.py      # 主程式檔案
```

## 🚀 直接執行方式

### 🚀 直接執行（推薦）
```bash
python ptt_crawler.py
```

**執行後會做什麼：**
1. **自動搜尋「鄭麗文」** - 在 PTT 各版搜尋相關文章
2. **收集文章 URL** - 提取所有相關文章連結
3. **儲存 URL 檔案** - 儲存到 `href/ptt/鄭麗文.json`
4. **並行爬取資料** - 使用多執行緒爬取文章內容和留言
5. **儲存完整資料** - 儲存到 `data/ptt/legislator/鄭麗文.json`
6. **顯示統計結果** - 爬取文章數、留言數等資訊


## ⚙️ 程式碼邏輯分析

### if __name__ == "__main__": 區塊
```python
if __name__ == "__main__":
    # 測試 PTT 爬蟲功能
    print("🚀 開始測試 PTT 爬蟲...")
    
    # 測試參數
    test_name = "鄭麗文"
    test_threads = 1
    test_headless = True
    
    print(f"📊 測試參數:")
    print(f"   目標: {test_name}")
    print(f"   執行緒數: {test_threads}")
    print(f"   無頭模式: {test_headless}")
    
    try:
        # 執行爬蟲
        result = crawl_ptt(
            name=test_name,
            num_threads=test_threads,
            headless=test_headless,
            skip_url_collection=False,
            target_type="legislator"
        )
        
        print(f"✅ PTT 爬蟲測試完成")
        print(f"📄 結果: {result}")
        
    except Exception as e:
        print(f"❌ PTT 爬蟲測試失敗: {e}")
        import traceback
        traceback.print_exc()
```

## 📊 執行流程

### 第一階段：URL 收集
1. **搜尋關鍵字**：在 PTT 各版搜尋「鄭麗文」
2. **收集文章 URL**：提取所有相關文章的連結
3. **儲存 URL 檔案**：儲存到 `href/ptt/鄭麗文.json`

### 第二階段：資料爬取
1. **讀取 URL 檔案**：從 `href/ptt/鄭麗文.json` 讀取文章連結
2. **並行爬取**：使用多執行緒同時爬取多篇文章
3. **資料處理**：提取文章標題、內容、作者、時間、留言等
4. **儲存資料**：儲存到 `data/ptt/legislator/鄭麗文.json`

## 📄 輸出檔案格式

### URL 檔案 (href/ptt/鄭麗文.json)
```json
[
  {
    "url": "https://www.ptt.cc/bbs/Gossiping/M.1753676158.A.FC6.html",
    "title": "鄭麗文相關文章標題",
    "date": "2025-10-24"
  }
]
```

### 資料檔案 (data/ptt/legislator/鄭麗文.json)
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

## 🛠️ 自訂參數

### 修改測試參數
在 `if __name__ == "__main__":` 區塊中修改：

```python
# 測試參數
test_name = "你的目標"           # 搜尋目標
test_threads = 5                # 執行緒數 (1-8)
test_headless = True           # 無頭模式 (True/False)
```

### 進階參數
```python
result = crawl_ptt(
    name="鄭麗文",                    # 搜尋關鍵字
    num_threads=5,                   # 執行緒數
    headless=True,                   # 無頭模式
    skip_url_collection=False,       # 是否跳過 URL 收集
    target_type="legislator"         # 目標類型
)
```


### 🚀 使用方式
```bash
# 只需要這一個命令
python ptt_crawler.py
```
