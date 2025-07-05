# 🎯 社交媒體爬蟲系統 v2.0 - 流水線並行處理

[![Python 3.8+](https://img.shields.io/badge/python-3.8+-blue.svg)](https://www.python.org/downloads/)
[![Status: Production Ready](https://img.shields.io/badge/Status-Production%20Ready-brightgreen.svg)]()
[![MongoDB](https://img.shields.io/badge/MongoDB-Compatible-green.svg)]()
[![Gemini AI](https://img.shields.io/badge/Gemini%20AI-Integrated-orange.svg)]()

> 🚀 **2024 最新版**: 全新流水線並行處理架構，效能提升 50%+，MongoDB 精簡存儲，完整流程自動化！

## 🌟 系統特色

### ✨ 核心功能
- **🔍 多平台爬蟲**: YouTube、PTT、Threads、Facebook 自動資料收集
- **⚡ 流水線處理**: 爬取與分析並行執行，零空檔時間
- **🤖 智能分析**: Gemini AI 情感分析與情緒判斷
- **📊 精簡存儲**: MongoDB 只存統計結果，節省 90% 空間
- **🔄 中斷恢復**: 支援流程中斷恢復，確保資料完整性

### 🎯 優化亮點
- **並行處理**: 多立委同時處理不同階段
- **WebDriver池**: 智能管理瀏覽器資源
- **即時寫入**: URL 和進度即時保存
- **錯誤容忍**: 單一平台失敗不影響其他平台

## 🚀 快速開始

### 📋 環境需求
```bash
Python 3.8+
MongoDB 4.0+ (可選，無則使用模擬模式)
Chrome/Chromium 瀏覽器
足夠磁碟空間 (建議 5GB+)
```

### ⚙️ 一鍵安裝
```bash
# 1. 進入專案目錄
cd social-media-analize/backend

# 2. 安裝套件
pip install -r requirements.txt

# 3. 配置 Gemini API
mkdir -p gemini_emo_ana
echo '{"api_keys": ["your_gemini_api_key"]}' > gemini_emo_ana/api.json

# 4. 驗證安裝
python main.py --validate-only
```

### 🎯 第一次執行
```bash
# 🔥 推薦：流水線模式（新功能）
python main.py --legislators 葉元之 --days 7 --pipeline-mode optimized

# 📊 傳統模式（逐個處理）
python main.py --legislators 葉元之 --days 7 --pipeline-mode sequential

# 🎮 除錯模式（顯示瀏覽器）
python main.py --legislators 葉元之 --days 3 --debug-browser
```

## 🔄 流水線處理流程

### 新版並行架構
```
立委A: 🔍爬取中... → ⏳等待處理
立委B:     ⏳等待爬取 → 📊處理中(合併→統計→分析→存儲)
立委C:         ⏳等待爬取 → ⏳等待處理

時間軸: ═══╪═══╪═══╪═══╪═══╪═══╪═══╪═══╪═══
     T1  T2  T3  T4  T5  T6  T7  T8  T9
     
⚡ 總耗時: ~60% 的傳統方式
🎯 零空檔: 爬取與處理同時進行
```

### 資料流向圖
```
📥 原始資料 (各平台)
     ↓
🔗 資料合併 (alldata/)
     ↓  
👥 用戶統計 (user_data/)
     ↓
🤖 情感分析 (final_data/)
     ↓
💾 MongoDB 存儲
    ├── crawler_data (用戶明細)
    └── legislators (立委統計)
```

## 📁 檔案結構

```
backend/
├── main.py                      # 🎮 主控制程式（流水線調度）
├── crawler/
│   ├── multi_platform_crawler.py   # 🔍 多平台爬蟲管理器
│   ├── yt_crawler.py               # 📺 YouTube 爬蟲
│   ├── ptt_crawler.py              # 💬 PTT 爬蟲  
│   ├── thread_crawler.py           # 🧵 Threads 爬蟲
│   ├── fb_crawler.py               # 📘 Facebook 爬蟲
│   ├── user_data_processor.py      # 👥 用戶資料統計
│   ├── gemini_emo_user.py          # 🤖 Gemini 情感分析
│   ├── data_to_mongo.py            # 💾 MongoDB 存儲管理
│   ├── webdriver_pool.py           # 🏊 瀏覽器池管理
│   └── organize_directories.py     # 📁 目錄結構標準化
└── processed/
    ├── alldata/          # 合併後原始資料
    ├── user_data/        # 用戶統計資料
    └── final_data/       # 情感分析結果
```

## 🎯 常用指令

### 基本操作
```bash
# 🏃 快速測試
python main.py --legislators 葉元之 --days 1 --platforms youtube

# 📊 完整分析（一週資料）
python main.py --legislators 葉元之 --days 7

# 🚀 多立委並行（流水線）
python main.py --legislators 葉元之 游顥 高虹安 --days 3 --pipeline-mode optimized

# 🔍 除錯模式
python main.py --legislators 葉元之 --days 1 --debug-browser --quiet
```

### 進階功能
```bash
# 🎯 只爬取特定平台
python main.py --platforms youtube ptt --days 7

# ⚡ 跳過爬蟲，只處理資料
python main.py --skip-crawler --legislators 葉元之

# 🤖 跳過情感分析
python main.py --skip-analysis --legislators 葉元之

# 💾 啟用備份模式
python main.py --enable-backup --days 7
```

## 🛠️ MongoDB 資料結構

### crawler_data Collection
```javascript
{
  "用戶名": "user123",
  "情感分析": "POSITIVE",      // POSITIVE/NEGATIVE
  "情緒分析": "joy",           // joy/anger/sadness/fear/surprise/disgust/trust/anticipation
  "最後留言時間": "2024-07-05",
  "留言立委": "葉元之",
  "來源平台": "youtube"
}
```

### legislators Collection
```javascript
{
  "name": "葉元之",
  "情感分析": {
    "支持罷免人數": 891,         // NEGATIVE 用戶數
    "反對罷免人數": 265          // POSITIVE 用戶數
  },
  "情緒分析": {
    "positive": { "joy": 13, "anger": 104, ... },
    "negative": { "joy": 35, "anger": 477, ... }
  },
  "用戶數": 1158,
  "留言數": 5432,
  "updated_at": "2024-07-05T10:30:00Z"
}
```

## 🎛️ 核心模組說明

### 🎮 main.py - 主控制程式
**功能**: 流水線調度、參數解析、流程控制
```python
# 流水線模式（預設）
python main.py --pipeline-mode optimized

# 傳統模式
python main.py --pipeline-mode sequential
```

### 🔍 multi_platform_crawler.py - 多平台爬蟲
**功能**: 協調各平台爬蟲、WebDriver 池管理、並行控制
```python
crawler = MultiPlatformCrawler(max_webdrivers=3)
result = crawler.crawl_politician_all_platforms(
    politician_name="葉元之",
    cutoff_date_str="2024-07-01",
    platforms=['youtube', 'ptt', 'threads'],
    headless=True
)
```

### 👥 user_data_processor.py - 用戶資料統計
**功能**: 合併平台資料、用戶統計、格式標準化
```python
# 處理特定立委
process_legislators_data(specific_legislators=["葉元之"])

# 處理所有立委
process_legislators_data()
```

### 🤖 gemini_emo_user.py - 情感分析
**功能**: Gemini AI 情感分析、批次處理、多 API 金鑰
```python
analyze_legislators_emotions(
    legislators=["葉元之"],
    batch_size=500,
    quiet=False
)
```

### 💾 data_to_mongo.py - 資料庫管理
**功能**: MongoDB 精簡存儲、統計資料更新
```python
storage = DataToMongo()
storage.store_crawler_data("葉元之")  # 存儲到兩個 collection
data = storage.get_crawler_data("葉元之")  # 讀取用戶資料
```

## 🔧 故障排除

### 常見問題

**❓ Q: 爬蟲執行失敗**
```bash
# 檢查瀏覽器
python -c "from selenium import webdriver; webdriver.Chrome()"

# 除錯模式
python main.py --debug-browser --legislators 葉元之 --days 1
```

**❓ Q: MongoDB 連接失敗**  
A: 系統會自動切換到模擬模式，資料仍會保存在本地檔案

**❓ Q: Gemini API 配額用完**  
A: 系統支援多 API 金鑰輪替，在 `api.json` 中添加更多金鑰

**❓ Q: 記憶體不足**  
A: 降低 `max_webdrivers` 數量或使用 `--batch-size` 減少批次大小

### 效能調校
```bash
# 減少 WebDriver 數量
export MAX_WEBDRIVERS=2

# 調整批次大小
python main.py --batch-size 100 --legislators 葉元之

# 啟用安靜模式
python main.py --quiet --legislators 葉元之
```

## 🎯 實戰範例

### 🏃 日常更新作業
```bash
#!/bin/bash
# daily_update.sh - 每日自動更新腳本

# 1. 更新昨日資料
python main.py --days 1 --quiet --enable-backup

# 2. 週報資料（每週日）
if [ $(date +%u) -eq 7 ]; then
    python main.py --days 7 --save-report
fi

# 3. 月報資料（每月1日）
if [ $(date +%d) -eq 01 ]; then
    python main.py --days 30 --save-report --enable-backup
fi
```

### 📊 批次分析作業
```bash
# 分析特定立委群組
python main.py --legislators 葉元之 游顥 高虹安 --days 14 --pipeline-mode optimized

# 只分析 YouTube 平台
python main.py --platforms youtube --days 30 --quiet

# 重新分析現有資料
python main.py --skip-crawler --legislators 葉元之 --force-reprocess
```

## 🔄 版本更新記錄

### v2.0 (2024-07) - 流水線優化版
- ✨ 新增流水線並行處理架構
- 🚀 效能提升 50%+
- 📊 MongoDB 精簡存儲方案
- 🔧 WebDriver 池管理
- 🛡️ 強化錯誤容忍機制

### v1.5 (2024-06) - 穩定版
- 🐛 修復 Threads 爬蟲問題
- 📈 優化 Gemini API 使用
- 💾 改進資料存儲格式

## 📞 技術支援

**📧 問題回報**: [GitHub Issues](https://github.com/your-repo/issues)  
**📚 技術文件**: 查看各模組的 docstring  
**🤝 貢獻代碼**: 歡迎提交 Pull Request  

---
<center>

**🎉 感謝使用社交媒體爬蟲系統！**  
*讓數據分析變得更簡單 🚀*

</center>
