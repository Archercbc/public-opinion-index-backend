# 立委罷免數據爬蟲系統 - 優化版本

## 🚀 系統優化

### 主要改進
1. **執行緒數量優化**：
   - URL收集執行緒：8 → 4
   - WebDriver實例：6 → 4  
   - YouTube爬蟲執行緒：16 → 8
   - PTT爬蟲執行緒：5 → 3

2. **資源管理優化**：
   - 批次處理（每批5個立委）
   - 執行緒間暫停機制
   - 30分鐘超時保護
   - 跨平台兼容的超時實現

3. **穩定性提升**：
   - 增強錯誤處理
   - 重試機制
   - 進度追蹤日誌
   - 資源清理機制

## 📋 運作流程

### 完整流程
```bash
python main.py --days 400  # 預設 youtube,ptt 400天
```

**執行階段：**
1. **階段1A**: 並行收集URL（4個執行緒）
2. **階段1B**: 批次處理評論（每批5個立委）
3. **階段2**: 整合數據到alldata
4. **階段3**: 處理用戶數據  
5. **階段4**: Gemini情感分析
6. **階段5**: 存儲到MongoDB
7. **階段6**: 合併分析結果

### 批次處理邏輯
- 立委分批處理：每批5個立委
- 批次間暫停：5秒釋放資源
- 立委間暫停：2秒避免過載

## 🧪 測試建議

### 首次使用
```bash
# 建議先測試
python test_crawler.py
```

**測試選項：**
1. 單一立委測試（1個立委，3天，僅YouTube）
2. 小批次測試（3個立委，7天，YouTube+PTT）
3. 數據處理測試（跳過爬蟲，僅處理現有數據）

### 逐步擴展
```bash
# 第一步：測試3個立委，7天
python main.py --legislators 高虹安 牛煦庭 王鴻薇 --days 7

# 第二步：測試完整立委列表，30天
python main.py --days 30

# 第三步：完整400天爬取
python main.py --days 400
```

## 🔧 配置參數

### 執行緒配置
```python
# 在 SimpleCrawlerManager 中可調整
self.max_url_workers = 4          # URL收集執行緒數
self.max_webdriver_instances = 4  # WebDriver實例數
self.max_youtube_threads = 8      # YouTube爬蟲執行緒數
self.max_ptt_threads = 3          # PTT爬蟲執行緒數
```

### 超時配置
```python
self.legislator_timeout = 1800    # 30分鐘立委超時
```

### 批次配置
```python
batch_size = 5                    # 每批處理5個立委
```

## 📊 命令列參數

```bash
# 基本用法
python main.py --days 400                           # 400天資料
python main.py --platforms youtube,ptt              # 指定平台
python main.py --legislators 高虹安 牛煦庭          # 指定立委
python main.py --process-only                       # 僅數據處理

# 組合用法
python main.py --days 30 --platforms youtube --legislators 高虹安
```

## 🗂️ 檔案結構

### 核心檔案
```
backend/
├── main.py                      # 主程式
├── test_crawler.py              # 測試工具
└── crawler/
    ├── simple_crawler_manager.py # 爬蟲管理器（優化版）
    ├── yt_crawler.py            # YouTube爬蟲
    ├── ptt_crawler.py           # PTT爬蟲
    ├── thread_crawler.py        # Threads爬蟲
    ├── webdriver_pool.py        # WebDriver池管理
    ├── user_data_processor.py   # 用戶數據處理
    ├── gemini_emo_user.py       # 情感分析
    ├── data_to_mongo_v2.py      # MongoDB存儲
    ├── enhanced_data_processor.py # 增強數據處理
    ├── json_utils.py            # JSON工具
    └── legislator_stats.py      # 統計功能
```

### 已刪除檔案
- `fb_crawler_t.ipynb` - Facebook爬蟲筆記本
- `賴士葆.json` - 測試資料
- `萬美玲.json` - 測試資料
- `youtube_crawler_config.json` - 配置檔案

## 🛠️ 系統需求

### 必要軟體
- Python 3.8+
- MongoDB
- Chrome瀏覽器
- ChromeDriver（自動管理）

### 環境變數
```bash
# 必要：Gemini API Key
export GEMINI_API_KEY="your_api_key_here"

# 或使用 api.json 檔案
```

## 🚨 故障排除

### 常見問題

1. **系統卡住**
   - 檢查記憶體使用量
   - 降低執行緒數量
   - 檢查WebDriver進程

2. **爬蟲超時**
   - 調整 `ㄏ` 設定
   - 檢查網路連線
   - 減少批次大小

3. **資源不足**
   - 減少 `max_webdriver_instances`
   - 增加批次間暫停時間
   - 檢查磁碟空間

### 日誌檢查
```bash
# 查看主日誌
tail -f crawler.log

# 查看測試日誌
tail -f test_crawler.log
```

## 💡 最佳實踐

### 資源管理
1. 監控系統資源使用
2. 定期重啟避免記憶體洩漏
3. 使用 `--process-only` 分離爬蟲和處理

### 穩定性
1. 先小批次測試
2. 監控日誌輸出
3. 定期檢查資料完整性

### 效能調優
1. 根據硬體規格調整執行緒數
2. 適當增加暫停時間
3. 使用SSD提升I/O效能

## 📈 監控指標

### 即時監控
- 記憶體使用量
- CPU使用率
- 網路連線數
- WebDriver進程數

### 進度追蹤
- 已處理立委數
- 成功/失敗比率
- 平均處理時間
- 資料收集量

## 🎯 使用建議

1. **首次使用**：執行 `python test_crawler.py` 確認系統正常
2. **小量測試**：先用7-30天測試，確認穩定性
3. **逐步擴展**：成功後再執行400天完整爬取
4. **監控運行**：關注日誌輸出和系統資源
5. **定期檢查**：驗證資料完整性和品質

## 🔄 更新說明

### v2.0 優化版本
- 降低執行緒數量避免系統過載
- 增加超時機制防止卡住
- 改善批次處理和資源管理
- 增強錯誤處理和日誌輸出
- 提供測試工具和詳細文檔 