# 簡化文字雲分析系統

## 功能概述
只進行文字雲計算、動態時間統計、MongoDB更新，跳過URL抓取、資料爬蟲、資料合併分析。

## 使用方法

### 分析所有立委
```bash
python main.py --wordcloud-only
```

### 分析指定立委
```bash
python main.py --wordcloud-only --legislators 高虹安 牛煦庭
```

### 檢測數據差距（獨立工具）
```bash
python check_gaps.py
```

## 動態時間窗口統計

### 時間窗口配置
- **前4個月**：每月一次統計
- **接下來3個月**：每3週一次統計  
- **接下來3個月**：每2週一次統計
- **接下來1個月**：每週一次統計
- **最後7天**：每天一次統計

### MongoDB更新 - 兩個Collection

#### 1. crawler_data Collection
增量更新用戶分析數據：
- `legislator_name`: 立委姓名
- `user`: 用戶名稱
- `emotion_label`: 情感標籤 (POSITIVE/NEGATIVE)
- `emotion`: 情緒類型 (joy, anger, sadness等)
- `platform`: 平台來源
- `comment_count`: 評論數量
- `content`: 留言內容
- `analysis_date`: 分析日期

**增量更新邏輯**：
- 只插入新用戶，不覆蓋現有數據
- 檢查已存在的用戶，避免重複插入

#### 2. legislators Collection
增量更新立委分析數據：
- `legislator_name`: 立委姓名
- `word_cloud`: 文字雲數據 (50個關鍵詞)
- `time_emotion_stats`: 時間情感統計 (原monthly_stats)
- `recent_7_days`: 最近7天數據
- `total_stats`: 總數量統計
- `emotion_analysis`: 情感分析結果
- `recall_support`: 罷免支持度（從final數據讀取）
  - `support_count`: 支持罷免人數
  - `oppose_count`: 反對罷免人數
  - `support_ratio`: 支持比例

**增量更新邏輯**：
- 使用upsert操作，只更新變化的字段
- 新立委：插入完整數據
- 現有立委：更新變化部分

## 罷免支持度計算

### 數據來源
- 直接從 `crawler/processed/final_data/{立委}_使用者分析.json` 讀取
- 使用Gemini已分析好的情感標籤 (POSITIVE/NEGATIVE)
- 不重新計算，避免重複工作

### 計算邏輯
1. 讀取final數據中的情感標籤
2. POSITIVE = 支持罷免
3. NEGATIVE = 反對罷免
4. 計算支持比例 = 支持人數 / (支持人數 + 反對人數)

## 輸出格式

### 有日期信息的數據
```json
{
  "monthly_stats": {
    "2025-07": {...},
    "2025-06-28_to_2025-07-19": {...},
    "2025-07-19": {...}
  }
}
```

### 無日期信息的數據
```json
{
  "monthly_stats": {
    "total": {
      "total_comments": 3215,
      "positive": 1670,
      "negative": 1544,
      "emotion_ratio": {...}
    }
  }
}
```

## 保留文件
- `asseccerios.py`
- `get_government.info.py`
- `simple_wordcloud_analyzer.py`
- `main.py` (已修改)
- `check_gaps.py` (獨立檢測工具)

## MongoDB配置

### 環境變數
```bash
# MongoDB Atlas
MONGODB_ATLAS_URI=mongodb+srv://username:password@cluster.mongodb.net/database
MONGODB_ATLAS_DBNAME=legislator_recall

# 或本地MongoDB
MONGODB_URI=mongodb://localhost:27017
MONGODB_DATABASE=legislator_recall
```

### 自動配置
系統會根據環境變數自動選擇：
- 本地開發環境：使用本地MongoDB
- 雲端環境：使用MongoDB Atlas 