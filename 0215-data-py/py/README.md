# 重新分析工具使用說明

## 📁 檔案說明

此資料夾包含使用 Gemini API 重新分析立委資料所需的所有檔案:

### 核心檔案

1. **`reanalyze_legislators.py`** - 主要分析腳本
2. **`prompt_builder.py`** - 提示詞建構器
3. **`knowledge_r5_acc_0.8400.txt`** - 提示詞模板(準確率 84%)

---

## 🚀 快速開始

### 1. 環境需求

確保已安裝必要的套件:

```bash
pip install google-generativeai python-dotenv
```

### 2. 設定 API Key

在專案根目錄的 `.env` 檔案中設定:

```
GEMINI_API_KEY=your_api_key_here
```

### 3. 執行分析

```bash
# 測試 10 位用戶
python py/reanalyze_legislators.py --legislator 徐巧芯 --max-users 10

# 完整分析
python py/reanalyze_legislators.py --legislator 徐巧芯
```

---

## 📊 輸出格式

分析結果會儲存到 `data/立委姓名.json`,格式如下:

```json
[
  {
    "使用者": "用戶名稱",
    "情感標籤": "POSITIVE",
    "判斷依據": "AI 的判斷理由...",
    "整合留言內容": "完整的留言內容...",
    "平台": "Facebook",
    "日期": "2025-03-28",
    "立委": "徐巧芯",
    "總留言數": 12,
    "總按讚數": 72
  }
]
```

---

## 🔧 參數說明

```bash
python py/reanalyze_legislators.py \
  --legislator 徐巧芯 \        # 立委姓名 (必填)
  --model gemini-2.0-flash \   # Gemini 模型 (預設)
  --batch-size 50 \            # 批次大小 (預設 50)
  --max-users 100              # 最大用戶數 (測試用,可選)
```

---

## 📝 注意事項

1. **資料來源**: 從 `data/legislators_json/立委姓名.json` 讀取
2. **輸出位置**: 儲存到 `data/立委姓名.json` (會覆蓋舊檔案)
3. **中間紀錄**: 每 10 位用戶自動儲存到 `processed/reanalysis_progress/立委姓名/batch_XXXX.json`
4. **進度恢復**: 如果中斷,重新執行會自動跳過已處理的用戶
5. **API 限制**: 每位用戶約 4 秒,大規模分析需要數小時
6. **提示詞**: 自動載入 `knowledge_r5_acc_0.8400.txt`

**注意**: 所有路徑都是相對於 `fbb gemunu aba/` 資料夾

---

## 💾 中間紀錄說明

### 自動儲存機制

- **儲存頻率**: 每處理 10 位用戶自動儲存一次
- **儲存位置**: `processed/reanalysis_progress/立委姓名/batch_XXXX.json`
- **檔案格式**: 與最終輸出格式相同

### 進度恢復

如果分析中斷(例如 API 錯誤、網路中斷):

1. 重新執行相同的命令
2. 腳本會自動檢查 `processed/reanalysis_progress/` 中的批次檔案
3. 跳過已處理的用戶,從中斷處繼續
4. 最後合併所有批次結果到 `data/立委姓名.json`

### 清除進度

如果要重新開始分析:

```bash
# 刪除進度資料夾
Remove-Item -Recurse -Force "processed/reanalysis_progress/徐巧芯"
```

---

## 📂 資料夾結構

```
fbb gemunu aba/
├── py/
│   ├── reanalyze_legislators.py  # 主腳本
│   ├── prompt_builder.py         # 提示詞建構器
│   ├── knowledge_r5_acc_0.8400.txt  # 提示詞模板
│   └── README.md                 # 使用說明
├── data/
│   ├── legislators_json/  # 輸入資料
│   │   ├── 徐巧芯.json
│   │   └── 王鴻薇.json
│   └── 徐巧芯.json  # 輸出結果
└── processed/
    └── reanalysis_progress/  # 中間紀錄
        └── 徐巧芯/
            ├── batch_0001.json
            └── batch_0002.json
```

---

## 🎯 使用範例

### 測試單一立委

```bash
# 先測試 10 位用戶確認運作正常
cd "C:/Users/User/Desktop/Tool"
python "fbb gemunu aba/py/reanalyze_legislators.py" --legislator 徐巧芯 --max-users 10
```

### 完整分析

```bash
# 分析所有用戶
python "fbb gemunu aba/py/reanalyze_legislators.py" --legislator 徐巧芯
```

### 批次分析所有立委

```bash
# 可以建立批次腳本
for legislator in 徐巧芯 王鴻薇; do
    python "fbb gemunu aba/py/reanalyze_legislators.py" --legislator $legislator
done
```

---

**最後更新**: 2026-02-17 15:13
