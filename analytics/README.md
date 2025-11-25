# backend/analytics 目錄說明

本目錄包含社交媒體網路分析相關的腳本、輸出文件和文檔。

## 📁 目錄結構

```
backend/analytics/
├── scripts/                    # Python 腳本目錄
│   ├── yt_modularity_full.py              # YouTube Modularity 計算
│   ├── threads_modularity_full.py         # Threads Modularity 計算
│   ├── edge_list_generator.py             # 邊列表生成器
│   ├── explain_network_metrics.py         # 網路指標說明腳本
│   └── test_similarity_detection.py      # 文本相似度檢測測試
│
├── outputs/                    # 輸出文件目錄
│   ├── modularity/            # Modularity 分析結果
│   │   ├── youtube_modularity_full_results_new.xlsx
│   │   └── threads_modularity_full_results_new.xlsx
│   │
│   ├── network_metrics/        # 網路指標結果
│   │   ├── youtube_network_metrics_output.xlsx
│   │   └── threads_network_metrics_output.xlsx
│   │
│   └── edge_lists/            # 邊列表文件
│       └── youtube_edge_list.csv
│
├── docs/                       # 文檔目錄
│   ├── README_文件說明.md      # 完整文件說明
│   └── network_metrics_欄位說明.md  # 網路指標欄位說明
│
└── archive/                   # 歷史文件
    └── first_result/          # 早期分析結果
```

## 🚀 快速開始

### 1. 計算 YouTube Modularity

```bash
# 從項目根目錄執行
python backend/analytics/scripts/yt_modularity_full.py --targets 徐巧芯 羅智強

# 結果會輸出到：outputs/modularity/youtube_modularity_full_results_new.xlsx
```

### 2. 計算 Threads Modularity

```bash
# 從項目根目錄執行
python backend/analytics/scripts/threads_modularity_full.py

# 結果會輸出到：outputs/modularity/threads_modularity_full_results_new.xlsx
```

### 3. 生成邊列表

```bash
# YouTube 邊列表（從項目根目錄執行）
python backend/analytics/scripts/edge_list_generator.py --platform youtube --targets 徐巧芯 羅智強

# Threads 邊列表（從項目根目錄執行）
python backend/analytics/scripts/edge_list_generator.py --platform threads --targets 徐巧芯 羅智強

# 結果會輸出到：
# - YouTube: outputs/edge_lists/youtube_edge_list.csv
# - Threads: outputs/edge_lists/threads_edge_list.csv
```

### 4. 計算網路指標（in/out degree 等）

```bash
# YouTube 網路指標（從項目根目錄執行）
python backend/analytics/scripts/network_metrics_calculator.py --platform youtube

# Threads 網路指標（從項目根目錄執行）
python backend/analytics/scripts/network_metrics_calculator.py --platform threads

# 結果會輸出到：
# - YouTube: outputs/network_metrics/youtube_network_metrics_output.xlsx（Excel，多工作表）
# - Threads: outputs/network_metrics/threads_network_metrics_output.xlsx（Excel，多工作表）
```

### 4. 查看網路指標說明

```bash
# 從項目根目錄執行
python backend/analytics/scripts/explain_network_metrics.py

# 會讀取：outputs/network_metrics/network_metrics_output.xlsx
```

## 📝 詳細說明

詳細的文件說明請參考：`docs/README_文件說明.md`

## ⚠️ 注意事項

1. **執行路徑**：所有腳本應從**項目根目錄**執行，使用相對路徑 `backend/analytics/scripts/...`

2. **輸出路徑**：所有輸出文件會自動保存到 `backend/analytics/outputs/` 對應的子目錄

3. **數據依賴**：
   - YouTube 數據：`backend/backups/data/youtube/legislator/*.json`
   - Threads 數據：`backend/backups/data/threads/legislator/*.json`
   - MongoDB：需要運行 MongoDB 並包含 `crawler_data` 集合

4. **套件依賴**：
   ```bash
   pip install sentence-transformers networkx pandas openpyxl scikit-learn
   ```

---

**最後更新**：2025-01-23

