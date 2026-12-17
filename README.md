# 社交媒體分析系統 - 後端

![Backend CI](https://github.com/Archercbc/public-opinion-index-backend/actions/workflows/ci.yml/badge.svg?branch=main)
![專案狀態](https://img.shields.io/badge/狀態-活躍開發-green)
![Python版本](https://img.shields.io/badge/Python-3.12-blue)
![Flask版本](https://img.shields.io/badge/Flask-3.1.1-green)
![授權](https://img.shields.io/badge/授權-MIT-green)

> 基於 Flask 的 RESTful API 服務，整合多平台社交媒體爬蟲、MongoDB 資料庫、Gemini AI 情感分析，提供完整的政治輿情分析後端服務。

## 📋 目錄

- [專案概述](#專案概述)
- [技術架構](#技術架構)
- [系統架構](#系統架構)
- [核心功能](#核心功能)
- [爬蟲系統](#爬蟲系統)
- [API 文件](#api-文件)
- [安裝指南](#安裝指南)
- [開發指南](#開發指南)
- [CI 與分支規則](#ci-與分支規則)
- [部署說明](#部署說明)

## 🎯 專案概述

本後端系統是一個完整的社交媒體分析平台，提供立委、政治人物、政策議題與選舉相關的輿情分析服務。系統整合了 YouTube、PTT、Threads、Facebook 四大平台的爬蟲功能，並透過 Gemini AI 進行情感分析，最終將數據儲存至 MongoDB 資料庫。

### 核心特色

- **🕷️ 多平台爬蟲**: 支援 YouTube、PTT、Threads、Facebook 四大平台
- **🤖 AI 情感分析**: 整合 Gemini AI 進行自動化情感標籤
- **📊 數據分析**: 時間序列分析、文字雲生成、統計計算
- **🔄 智能更新**: 自動化數據整合與 MongoDB 更新機制
- **⚡ 高效能**: WebDriver 池化、多線程處理、批次管理
- **🛡️ 穩定可靠**: 錯誤處理、中斷恢復、備份機制

## 🛠️ 技術架構

### 核心技術棧

| 類別 | 技術 | 版本 | 用途 |
|------|------|------|------|
| **Web 框架** | Flask | 3.1.1 | RESTful API 服務 |
| **資料庫** | MongoDB | 4.4+ | 主要資料儲存 |
| | PyMongo | 4.13.0 | MongoDB 驅動 |
| **爬蟲** | Selenium | 4.32.0 | 網頁自動化 |
| | BeautifulSoup4 | 4.13.4 | HTML 解析 |
| **AI/ML** | google-generativeai | 0.8.4 | Gemini AI 整合 |
| | jieba | 0.42.1 | 中文分詞 |
| **數據處理** | pandas | 2.3.2 | 數據分析 |
| | numpy | 2.3.0 | 數值計算 |
| **其他** | APScheduler | 3.10.4 | 任務排程 |
| | flask-cors | 5.0.1 | CORS 處理 |

### 專案結構

```
backend/
├── app.py                          # Flask 應用主文件
├── config.py                       # 配置管理
├── crawler/main.py                 # 爬蟲主程式
├── requirements.txt                # Python 依賴
│
├── src/                            # API 源代碼
│   ├── legislator.py               # 立委 API 藍圖
│   ├── politicians.py              # 政治人物 API
│   ├── events.py                   # 事件 API
│   ├── election.py                 # 選舉分析 API
│   ├── recall_status.py            # 罷免狀態 API
│   ├── visitor_counter.py         # 訪問計數器
│   ├── ai_chat_assistant.py       # AI 聊天助手
│   ├── accessories.py             # 輔助工具函數
│   └── models/                     # 數據模型
│
├── crawler/                        # 爬蟲模組
│   ├── simple_crawler_manager.py  # 爬蟲管理器
│   ├── yt/yt_crawler.py           # YouTube 爬蟲
│   ├── ptt/ptt_crawler.py         # PTT 爬蟲
│   ├── threads/thread_crawler.py  # Threads 爬蟲
│   ├── pipeline/url_collector.py  # URL 收集器
│   ├── pipeline/webdriver_pool.py # WebDriver 池
│   ├── data/                      # 爬取原始資料
│   ├── href/                      # URL 收集資料
│   └── processed/                 # 處理後資料
│
../research/analytics/              # 研究分析模組
│   └── scripts/                    # 分析腳本
│
├── scripts/                        # 工具腳本
│   ├── optimize_indexes_atlas.py  # 索引優化
│   ├── migrate_to_atlas.py        # 資料遷移
│   └── ...
│
├── data/                           # 資料檔案
│   ├── now_legislator_info.json   # 立委資訊
│   └── ...
│
└── logs/                           # 日誌檔案
```

## 🏗️ 系統架構

### 整體架構圖

```
┌─────────────────────────────────────────────────────────┐
│                     前端應用 (Angular)                     │
└──────────────────────┬────────────────────────────────────┘
                       │ HTTP/REST
┌──────────────────────▼────────────────────────────────────┐
│              Flask RESTful API 服務層                       │
│  ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐    │
│  │立委 API  │ │政治人物  │ │事件 API  │ │選舉分析  │    │
│  │          │ │   API    │ │          │ │   API    │    │
│  └──────────┘ └──────────┘ └──────────┘ └──────────┘    │
│  ┌──────────┐ ┌──────────┐ ┌──────────┐                 │
│  │訪問統計  │ │AI 聊天   │ │其他服務  │                 │
│  └──────────┘ └──────────┘ └──────────┘                 │
└──────────────────────┬────────────────────────────────────┘
                       │
        ┌──────────────┼──────────────┐
        │              │              │
┌───────▼──────┐ ┌────▼─────┐ ┌─────▼──────┐
│   MongoDB    │ │ 爬蟲系統  │ │ Gemini AI  │
│   Atlas      │ │          │ │            │
│              │ │ YouTube  │ │ 情感分析    │
│  - legislators│ │ PTT      │ │ 文字理解    │
│  - politicians│ │ Threads  │ │            │
│  - events    │ │ Facebook │ │            │
└──────────────┘ └──────────┘ └────────────┘
```

### 資料流程

```
1. 爬蟲執行
   ↓
2. 資料收集 (YouTube/PTT/Threads/Facebook)
   ↓
3. 資料清理與標準化
   ↓
4. 用戶分流處理
   ↓
5. Gemini AI 情感分析
   ↓
6. 時間序列分析
   ↓
7. MongoDB 儲存
   ↓
8. API 提供資料查詢
```

## 🚀 核心功能

### 1. RESTful API 服務

#### 立委 API (`/api/legislators`)

**端點列表**:

| 端點 | 方法 | 說明 | 參數 |
|------|------|------|------|
| `/` | GET | 獲取立委列表 | `county`, `party` |
| `/<identifier>` | GET | 獲取立委詳情 | `time_range` (7/14/30/90/180/365/all) |
| `/<identifier>/data` | GET | 獲取立委完整數據 | `time_range` |
| `/recall` | GET | 獲取罷免列表 | - |

**功能特性**:
- 支援縣市與黨派篩選
- 時間範圍選擇（7/14/30/90/180/365 天、全部）
- 時間序列統計數據
- 情感分析結果
- 文字雲數據
- 平台分布統計

**回應格式**:
```json
{
  "name": "葉元之",
  "time_series_stats": {
    "recent_7_days": {
      "total_posts": 150,
      "positive": 80,
      "negative": 50,
      "neutral": 20
    }
  },
  "platform_distribution": {
    "youtube": 60,
    "ptt": 50,
    "threads": 30,
    "facebook": 10
  },
  "wordcloud_data": [...],
  "emotion_analysis": {...}
}
```

#### 政治人物 API (`/api/politicians`)

**端點列表**:

| 端點 | 方法 | 說明 | 參數 |
|------|------|------|------|
| `/` | GET | 獲取政治人物列表 | - |
| `/<identifier>` | GET | 獲取政治人物詳情 | `time_range` |
| `/<identifier>/data` | GET | 獲取完整數據 | `time_range` |

**功能特性**:
- 與立委 API 類似的數據結構
- 支援時間範圍篩選
- 完整的統計與分析數據

#### 事件 API (`/api/events`)

**端點列表**:

| 端點 | 方法 | 說明 | 參數 |
|------|------|------|------|
| `/` | GET | 獲取事件列表 | - |
| `/<event_name>` | GET | 獲取事件詳情 | `time_range` |
| `/<event_name>/timeline` | GET | 獲取事件時間軸 | - |
| `/<event_name>/data` | GET | 獲取事件完整數據 | `time_range` |

**功能特性**:
- 事件列表排序（依更新時間）
- 事件詳細統計
- 時間軸展示
- 情感分析結果

#### 選舉分析 API (`/api/election`)

**端點列表**:

| 端點 | 方法 | 說明 | 參數 |
|------|------|------|------|
| `/analysis` | GET | 獲取選舉分析數據 | `candidates`, `days` |

**功能特性**:
- 多候選人對比分析
- 時間序列對比
- 平台分布對比
- 情感分析對比

#### 訪問統計 API (`/api/visitor`)

**端點列表**:

| 端點 | 方法 | 說明 |
|------|------|------|
| `/record` | POST | 記錄訪問 |
| `/stats` | GET | 獲取統計數據 |
| `/init` | POST | 初始化統計 |

#### AI 聊天助手 API (`/api/ai`)

**端點列表**:

| 端點 | 方法 | 說明 | 參數 |
|------|------|------|------|
| `/chat` | POST | AI 對話 | `message`, `user_id` |
| `/explain-word` | POST | 解釋詞彙 | `word`, `legislator_name` |

**功能特性**:
- 使用 Gemini 2.5 API
- 網站知識庫整合
- 立委資料整合
- 限流機制（每分鐘 100 請求）

### 2. 爬蟲系統

#### 多平台爬蟲架構

**支援平台**:
- **YouTube**: 影片搜尋與評論爬取
- **PTT**: 看板搜尋與推文爬取
- **Threads**: 貼文搜尋與回覆爬取
- **Facebook**: 個人頁面與留言爬取

**爬蟲流程**:

```
1. URL 收集階段
   ├── YouTube: 關鍵字搜尋 → 日期篩選 → 影片 URL 收集
   ├── PTT: 多看板搜尋 → 時間範圍篩選 → 文章 URL 收集
   ├── Threads: 關鍵字搜尋 → 滾動載入 → 貼文 URL 收集
   └── Facebook: 個人頁面爬取 → 貼文 URL 收集

2. 留言爬取階段
   ├── WebDriver 池化管理
   ├── 多線程並行處理
   ├── 智能展開機制（展開更多留言/回覆）
   └── 錯誤處理與重試

3. 資料處理階段
   ├── 資料清理與標準化
   ├── 用戶分流處理
   ├── 重複內容過濾
   └── 資料格式轉換

4. 分析階段
   ├── Gemini AI 情感分析
   ├── 時間序列分析
   ├── 文字雲生成
   └── 統計計算

5. 儲存階段
   └── MongoDB 智能更新
```

#### WebDriver 池化機制

**功能特性**:
- 瀏覽器實例重複使用
- 自動生命週期管理
- 記憶體優化
- 錯誤自動恢復

**實作方式**:
```python
from crawler.webdriver_pool import WebDriverPool

pool = WebDriverPool(max_size=5, headless=True)
driver = pool.get_driver()
# 使用 driver 進行爬取
pool.release_driver(driver)
```

#### 爬蟲管理器

**主要功能**:
- 批次任務管理
- 狀態追蹤（pending/crawling/crawled/completed/failed）
- 錯誤處理與恢復
- 進度報告

**使用方式**:
```python
from crawler.simple_crawler_manager import SimpleCrawlerManager

manager = SimpleCrawlerManager()
manager.crawl_legislators(
    names=['葉元之', '江啟臣'],
    days=7,
    platforms=['youtube', 'ptt', 'threads']
)
```

### 3. 資料處理系統

#### 資料整合器 (`crawler/pipeline/data_integrator.py`)

**功能**:
- 整合多平台爬取資料
- 資料格式標準化
- 時間序列數據生成
- 統計數據計算

#### 智能處理器 (`smart_processor.py`)

**功能**:
- MongoDB 智能更新（增量更新、衝突解決）
- Gemini 情感標籤更新
- 統計數據生成
- 時間序列分析

#### 時間序列分析器 (`time_series_analyzer.py`)

**功能**:
- 多時間範圍統計（7/14/30/90/180/365 天）
- 情感趨勢分析
- 平台分布變化
- 關鍵事件標記

### 4. AI 情感分析

#### Gemini AI 整合

**功能特性**:
- 自動情感標籤（正面/負面/中性）
- 批次處理優化
- API 限流管理
- 錯誤重試機制

**使用方式**:
```python
from gemini_analyzer import GeminiAnalyzer

analyzer = GeminiAnalyzer()
result = analyzer.analyze_sentiment(text="留言內容")
# 返回: {"emotion": "正面", "confidence": 0.85}
```

### 5. MongoDB 資料庫

#### 集合結構

**legislators 集合**:
```json
{
  "_id": ObjectId("..."),
  "name": "葉元之",
  "id": "legislator_001",
  "constituency": ["新北市第十選舉區"],
  "party": "國民黨",
  "image_url": "...",
  "time_series_stats": {
    "recent_7_days": {...},
    "recent_14_days": {...},
    ...
  },
  "platform_distribution": {...},
  "wordcloud_data": [...],
  "emotion_analysis": {...},
  "last_updated": ISODate("...")
}
```

**politicians 集合**: 類似結構

**events 集合**:
```json
{
  "_id": ObjectId("..."),
  "name": "事件名稱",
  "total_posts": 1000,
  "time_series_stats": {...},
  "emotion_analysis": {...},
  "timeline": [...],
  "last_updated": ISODate("...")
}
```

#### 索引優化

**主要索引**:
- `name`: 單一索引（立委/政治人物/事件名稱）
- `last_updated`: 降序索引（排序查詢）
- `constituency`: 文字索引（搜尋）

## 🕷️ 爬蟲系統詳解

### YouTube 爬蟲 (`crawler/yt/yt_crawler.py`)

**功能**:
- 關鍵字搜尋影片
- 日期範圍篩選
- 評論與回覆爬取
- 無限滾動載入

**特色**:
- 自動過濾 Shorts 影片
- 智能展開回覆
- 多線程並行處理

### PTT 爬蟲 (`crawler/ptt/ptt_crawler.py`)

**功能**:
- 多看板搜尋（Gossiping、HatePolitics 等）
- 時間範圍篩選
- 推文與噓文爬取
- 批次處理優化

**特色**:
- 推文數量篩選
- 自動處理分頁
- 錯誤恢復機制

### Threads 爬蟲 (`crawler/threads/thread_crawler.py`)

**功能**:
- 關鍵字搜尋貼文
- 自動滾動載入
- 回覆留言爬取
- 展開更多功能

**特色**:
- 智能等待機制
- 動態內容載入
- 反爬蟲處理

### Facebook 爬蟲

**功能**:
- 個人頁面爬取
- 貼文與留言收集
- 登入管理
- 反爬蟲處理

**特色**:
- Cookie 管理
- 會話維持
- 限流控制

## 📖 API 文件

### 請求格式

**標準請求**:
```http
GET /api/legislators/?county=新北市&party=國民黨
Content-Type: application/json
```

**帶參數請求**:
```http
GET /api/legislators/葉元之?time_range=30
```

### 回應格式

**成功回應**:
```json
{
  "name": "葉元之",
  "data": {...}
}
```

**錯誤回應**:
```json
{
  "error": "錯誤訊息",
  "code": "ERROR_CODE"
}
```

### 狀態碼

- `200`: 成功
- `400`: 請求錯誤
- `404`: 資源不存在
- `500`: 伺服器錯誤

## 📦 安裝指南

### 系統需求

- **Python**: 3.12（部署版本以 `.python-version` 為準；CI 使用 runner 上最新的 3.12）
- **MongoDB**: 4.4+ 或 MongoDB Atlas
- **Chrome**: 瀏覽器（用於 Selenium）
- **記憶體**: 建議 8GB 以上

### 快速安裝

```bash
# 1. 進入後端目錄
cd backend

# 2. 創建虛擬環境
python -m venv venv

# 3. 啟動虛擬環境
# Windows:
venv\Scripts\activate
# Linux/macOS:
source venv/bin/activate

# 4. 安裝依賴套件
pip install -r requirements.txt

# 5. 配置環境變數
# 創建 .env 檔案
cp .env.example .env
# 編輯 .env 設定 MongoDB URI、Gemini API Key 等

# 6. 啟動 Flask 應用
python app.py
# 或使用 gunicorn (生產環境)
gunicorn -w 4 -b 0.0.0.0:5001 app:app
```

### 環境變數配置

創建 `.env` 檔案:

```bash
# MongoDB 配置
MONGODB_ATLAS_URI=mongodb+srv://username:password@cluster.mongodb.net/?retryWrites=true&w=majority
MONGODB_ATLAS_DBNAME=legislator_recall

# 本地開發環境（可選）
MONGODB_URI=mongodb://localhost:27017
MONGODB_DBNAME=legislator_recall

# Gemini API Key
GEMINI_API_KEY=your_gemini_api_key_here

# Flask 配置
FLASK_CONFIG=development  # 或 production
SECRET_KEY=your_secret_key_here

# 應用 URL（用於自我 ping）
APP_URL=https://your-app-url.onrender.com

# 爬蟲用（僅本機執行爬蟲時需要；未設定時對應爬蟲會停止並提示）
THREADS_EMAIL=your_threads_login_email
THREADS_PASSWORD=your_threads_password
YOUTUBE_API_KEY=your_youtube_data_api_key
```

> 帳號、密碼、API key 一律放 `.env` 或部署平台的環境變數，**不得寫死在程式碼**（repo 為 public）。

### 資料庫初始化

```bash
# 連接 MongoDB 並建立索引
python scripts/optimize_indexes_atlas.py

# 匯入初始資料（如有）
python scripts/import_data.py
```

## 🔧 開發指南

### 新增 API 端點

1. **創建藍圖**:
```python
# src/new_module.py
from flask import Blueprint, jsonify

new_bp = Blueprint('new_module', __name__, url_prefix='/api/new')

@new_bp.route('/', methods=['GET'])
def get_data():
    return jsonify({"message": "Hello"})
```

2. **註冊藍圖**:
```python
# app.py
from src.new_module import new_bp
app.register_blueprint(new_bp)
```

### 新增爬蟲平台

1. **創建爬蟲模組**:
```python
# crawler/new_platform_crawler.py
def crawl_new_platform(name, days=7, headless=True):
    # 實作爬蟲邏輯
    pass
```

2. **整合到爬蟲管理器**:
```python
# crawler/pipeline/simple_crawler_manager.py
from crawler.new_platform_crawler import crawl_new_platform

PLATFORM_CRAWLERS = {
    'new_platform': crawl_new_platform
}
```

### 資料處理流程

```python
# 1. 資料整合
from data_integrator import integrate_legislator_data
integrate_legislator_data('葉元之')

# 2. 智能更新 MongoDB
from smart_processor import update_mongodb_crawler_data_smart
update_mongodb_crawler_data_smart('葉元之')

# 3. Gemini 情感分析
from smart_processor import update_sentiment_labels_from_gemini
update_sentiment_labels_from_gemini('葉元之')

# 4. 生成統計數據
from smart_processor import generate_legislators_statistics
generate_legislators_statistics('葉元之')
```

### 執行爬蟲

```bash
# 基本使用
python crawler/main.py --legislators 葉元之 --days 7

# 指定平台
python crawler/main.py --legislators 葉元之 --platforms youtube ptt --days 14

# 多立委批次處理
python crawler/main.py --legislators 葉元之 江啟臣 徐欣瑩 --days 7

# 除錯模式
python crawler/main.py --legislators 葉元之 --debug-browser
```

## 🚀 部署說明

### Render 部署

1. **建立 render.yaml**:
```yaml
services:
  - type: web
    name: social-media-backend
    env: python
    buildCommand: pip install -r requirements.txt
    startCommand: gunicorn -w 4 -b 0.0.0.0:$PORT app:app
    envVars:
      - key: MONGODB_ATLAS_URI
        sync: false
      - key: GEMINI_API_KEY
        sync: false
```

2. **設定環境變數**:
- 在 Render 後台設定所有必要的環境變數

3. **部署**:
- 連接 GitHub 倉庫
- Render 會自動建置與部署

### 本地生產環境

```bash
# 使用 gunicorn
gunicorn -w 4 -b 0.0.0.0:5001 app:app

# 使用 systemd (Linux)
# 創建 /etc/systemd/system/social-media-backend.service
```

### Docker 部署

```dockerfile
FROM python:3.9-slim

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

CMD ["gunicorn", "-w", "4", "-b", "0.0.0.0:5001", "app:app"]
```

## 📝 開發注意事項

### 程式碼規範

- 遵循 PEP 8 風格指南
- 使用類型提示（Type Hints）
- 函數與類別添加文檔字串
- 錯誤處理使用 try-except

### 效能優化

- MongoDB 查詢使用索引
- 使用連接池管理資料庫連接
- 實作快取機制（如需要）
- 批次處理大量數據

### 日誌記錄

```python
import logging

logger = logging.getLogger(__name__)
logger.info("訊息")
logger.error("錯誤", exc_info=True)
```

### 測試與 Lint（本機）

與 CI 跑的指令完全相同，push 前建議先在本機跑過：

```bash
cd backend
pip install -r requirements-ci.txt   # = requirements.txt + pytest + ruff + mongomock

ruff check .                          # lint（規則見 ruff.toml）
python -W error -m compileall -q app.py config.py src crawler tests   # 語法檢查（警告也算錯）
pytest -v                             # 測試（tests/），不會連任何資料庫
python scripts/ci_guard.py            # 機密、5MB 上限、AI 署名
```

## 🔁 CI 與分支規則

### 分支規則（GitHub Ruleset：`main-protect`）

- **禁止直接 push 到 `main`**，包含 repo 擁有者，一律開分支 → 發 Pull Request → 合併。
- 禁止 force push 與刪除 `main`。
- PR 必須通過 `guard`、`lint`、`test` 三個檢查才能合併。
- 不要求他人 approve（單人開發，避免自己卡住自己）。

建議流程：

```bash
git switch -c feature/xxx
# ...修改...
git push -u origin feature/xxx
gh pr create --base main
```

### GitHub Actions（`.github/workflows/ci.yml`）

觸發時機：**任何分支 push** 與 **對 `main` 的 PR**。

| Job | 做什麼 | 失敗代表 |
|------|------|------|
| `guard` | `scripts/ci_guard.py` | 檔案含 API key、帳號、寫死密碼、MongoDB 帳密 URI、私鑰；單檔超過 5MB；commit 有 Cursor / Grok 署名 |
| `lint` | `ruff check .` + `compileall` | 語法錯誤、語法警告、使用未定義的變數/函式 |
| `test` | 安裝 `requirements-ci.txt` 後跑 `pytest` | API 無法啟動、`/health` 異常、前端依賴的路由被改名或移除 |

設計原則：

- **CI 不連 MongoDB、不呼叫 Gemini、不跑爬蟲**，也不提供任何 secret。測試只驗證 Flask app 能載入與路由契約。
- `tests/conftest.py` 在 import app 前把 `pymongo.MongoClient` 換成 `mongomock`（記憶體資料庫）。因為 `src/visitor_counter.py` 在 import 時就會建立索引，沒有替換會去連真實 MongoDB；本機有 `.env` 時甚至會連到 Atlas。
- 只安裝 `requirements.txt`（與 Render 部署相同），不裝爬蟲 / ML 套件，所以 CI 只 import API 層。
- `crawler/` 只做 lint 與語法檢查，不執行。
- `guard` 會擋下 Google / OpenAI / GitHub / AWS 金鑰、Gmail 帳號、寫死的密碼、帶帳密的 MongoDB URI、私鑰，以及單檔超過 5MB。帳密只放 `.env`（已被 gitignore）。notebook 讀 `GEMINI_API_KEY`、`NEWSAPI_KEY`。

### Lint 規則說明（`ruff.toml`）

只擋「執行時一定會壞」的問題：`E9`（語法）、`F63`（錯誤比較）、`F7`（語法層級錯誤）、`F82`（未定義名稱），範圍涵蓋 API 與 `crawler/` 全部程式，無例外豁免。
未使用 import、bare except 等風格問題暫不擋。`ipynb/` 與 `*.ipynb` 屬實驗用途，不納入 lint。

### 新增測試

- 測試放在 `tests/`，檔名 `test_*.py`。
- 新增或修改 API 路徑時，同步更新 `tests/test_app_smoke.py` 的 `EXPECTED_ROUTES`，並檢查前端 `src/app/services/`。
- 需要資料庫的測試直接操作 mongomock（`conftest.py` 已自動替換），不可在 CI 連真實 MongoDB。

## 🔗 相關資源

- [Flask 官方文件](https://flask.palletsprojects.com/)
- [MongoDB 文件](https://docs.mongodb.com/)
- [Selenium 文件](https://www.selenium.dev/documentation/)
- [Gemini API 文件](https://ai.google.dev/docs)

## 📄 授權

MIT License

