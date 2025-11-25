# backend/analytics 目錄文件說明

本目錄包含社交媒體網路分析相關的腳本、輸出文件和文檔。

---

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
│   ├── README_文件說明.md      # 完整文件說明（本文件）
│   └── network_metrics_欄位說明.md  # 網路指標欄位說明
│
└── archive/                   # 歷史文件
    └── first_result/          # 早期分析結果
```

---

## 🔧 核心腳本（Python）

### 1. `yt_modularity_full.py`
**用途**：計算 YouTube 平台的 Modularity（Q 值）和網路分析

**功能**：
- 從 `backend/backups/data/youtube/legislator/*.json` 讀取留言資料
- 從 MongoDB 載入用戶情感標籤（POSITIVE/NEGATIVE/NEUTRAL）
- 過濾機器人用戶（統計方法：平均值 + 3標準差）
- 過濾語義相似留言（使用 Hugging Face sentence-transformers）
- 建立互動網路圖（用戶 ↔ 立委、回覆者 ↔ 主留言者）
- 計算雙社群 Modularity（Q 值）
- 輸出統計分析和 Excel 報告

**輸出**：
- `youtube_modularity_full_results_new.xlsx`：包含 Q 值、社群分佈、過濾統計等

**使用方式**：
```bash
# 從項目根目錄執行
python backend/analytics/scripts/yt_modularity_full.py --targets 徐巧芯 羅智強
```

**輸出**：
- `outputs/modularity/youtube_modularity_full_results_new.xlsx`：包含 Q 值、社群分佈、過濾統計等

---

### 2. `threads_modularity_full.py`
**用途**：計算 Threads 平台的 Modularity（Q 值）和網路分析

**功能**：
- 從 `backend/backups/data/threads/legislator/*.json` 讀取貼文和回覆資料
- 從 MongoDB 載入用戶情感標籤
- 過濾機器人用戶和語義相似留言
- 建立互動網路圖（用戶 ↔ 立委、回覆者 ↔ 主貼文者）
- 計算雙社群 Modularity（Q 值）
- 輸出統計分析和 Excel 報告

**輸出**：
- `threads_modularity_full_results_new.xlsx`：包含 Q 值、社群分佈、過濾統計等

**使用方式**：
```bash
# 從項目根目錄執行
python backend/analytics/scripts/threads_modularity_full.py
# 直接執行，處理所有立委，輸出固定檔名
```

**輸出**：
- `outputs/modularity/threads_modularity_full_results_new.xlsx`：包含 Q 值、社群分佈、過濾統計等

---

### 3. `edge_list_generator.py`
**用途**：將 YouTube 或 Threads 留言關係轉換為標準邊列表（Edge List）CSV 格式

**功能**：
- 支援 YouTube 和 Threads 兩種平台
- 從 JSON 和 MongoDB 載入資料
- 生成標準邊列表格式：`legislator, source_user, target_user, sentiment, weight`
- 不包含過濾邏輯（直接從原始數據生成）
- 主留言/主貼文視為回覆立委的關係
- 支援輸出單一 CSV 或 Excel（多工作表）

**輸出格式**：
```csv
legislator,source_user,target_user,sentiment,weight
徐巧芯,user1,徐巧芯,POSITIVE,1.0
徐巧芯,user2,user1,NEGATIVE,1.0
```

**使用方式**：
```bash
# YouTube 邊列表（從項目根目錄執行）
python backend/analytics/scripts/edge_list_generator.py --platform youtube --targets 徐巧芯 羅智強

# Threads 邊列表（從項目根目錄執行）
python backend/analytics/scripts/edge_list_generator.py --platform threads --targets 徐巧芯 羅智強
```

**輸出**：
- YouTube: `outputs/edge_lists/youtube_edge_list.csv`
- Threads: `outputs/edge_lists/threads_edge_list.csv`

---

### 4. `network_metrics_calculator.py`
**用途**：從邊列表 CSV 計算網路指標（in/out degree, centrality 等）

**功能**：
- 從邊列表 CSV 讀取數據
- 建立有向圖（DiGraph）
- 計算各項網路指標：
  - `in_degree` / `out_degree`：未加權入度/出度
  - `in_degree_weighted` / `out_degree_weighted`：加權入度/出度
  - `eigenvector_in` / `eigenvector_out`：入向/出向特徵向量中心性
  - `pagerank`：PageRank 分數
  - `betweenness`：中介中心性
- 按立委分組計算，只輸出 Excel（多工作表）

**使用方式**：
```bash
# YouTube 網路指標（從項目根目錄執行）
python backend/analytics/scripts/network_metrics_calculator.py --platform youtube

# Threads 網路指標（從項目根目錄執行）
python backend/analytics/scripts/network_metrics_calculator.py --platform threads
```

**輸出**：
- YouTube: `outputs/network_metrics/youtube_network_metrics_output.xlsx`（Excel，包含總覽和各立委工作表）
- Threads: `outputs/network_metrics/threads_network_metrics_output.xlsx`（Excel，包含總覽和各立委工作表）

---

### 5. `test_similarity_detection.py`
**用途**：測試 Hugging Face 文本相似度檢測功能

**功能**：
- 測試 `sentence-transformers` 模型載入
- 測試語義向量計算
- 測試相似度計算（餘弦相似度）
- 測試相似留言檢測邏輯
- 測試相反立場關鍵詞過濾

**使用方式**：
```bash
# 從項目根目錄執行
python backend/analytics/scripts/test_similarity_detection.py
```

---

## 📊 輸出文件

### 1. `outputs/network_metrics/{platform}_network_metrics_output.xlsx`
**用途**：各平台的網路指標 Excel 文件

**文件**：
- `youtube_network_metrics_output.xlsx`：YouTube 平台
- `threads_network_metrics_output.xlsx`：Threads 平台

**內容**：
- **總覽**工作表：所有立委的統計摘要
- **各立委**工作表：每個立委的詳細網路指標

**欄位說明**：詳見 `network_metrics_欄位說明.md`

**包含指標**：
- `node`：節點名稱（用戶或立委）
- `in_degree`：入度（接收的連接數）
- `out_degree`：出度（發出的連接數）
- `in_degree_weighted`：加權入度
- `out_degree_weighted`：加權出度
- `eigenvector_in`：入向特徵向量中心性
- `eigenvector_out`：出向特徵向量中心性
- `pagerank`：PageRank 分數
- `betweenness`：中介中心性
- `sentiment`：情感標籤（POSITIVE/NEGATIVE/NEUTRAL）

---

### 2. `outputs/network_metrics/network_metrics_output/` 目錄
**用途**：存放各立委的網路指標 CSV 文件

**文件**：
- `all_legislators_network_metrics.csv`：所有立委的合併數據
- `{立委名稱}_network_metrics.csv`：各立委的個別數據

**格式**：與 `network_metrics_output.xlsx` 相同，但以 CSV 格式儲存

---

### 3. `outputs/modularity/youtube_modularity_full_results_new.xlsx`
**用途**：YouTube 平台的 Modularity 分析結果

**內容**：
- 各立委的 Q 值（Modularity）
- 社群分佈（POSITIVE/NEGATIVE/NEUTRAL 節點數和佔比）
- 邊分佈（內部互動、跨社群互動）
- 過濾統計（總留言數、有效留言數、過濾用戶數、過濾相似留言數）
- Q 值排名（前 20 名和後 20 名）

---

### 4. `outputs/modularity/threads_modularity_full_results_new.xlsx`
**用途**：Threads 平台的 Modularity 分析結果

**內容**：與 `youtube_modularity_full_results_new.xlsx` 相同，但針對 Threads 平台

---

### 5. `outputs/edge_lists/` 目錄
**用途**：存放邊列表 CSV 文件

**文件**：
- `youtube_edge_list.csv`：YouTube 邊列表
- `threads_edge_list.csv`：Threads 邊列表

**格式**：
```csv
legislator,source_user,target_user,sentiment,weight
徐巧芯,user1,徐巧芯,POSITIVE,1.0
徐巧芯,user2,user1,NEGATIVE,1.0
```

**用途**：
- 用於後續網路分析（如計算網路指標）
- 可匯入其他網路分析工具（如 Gephi、Cytoscape）

---

## 📚 文檔文件

### 1. `docs/network_metrics_欄位說明.md`
**用途**：詳細說明 `network_metrics_output.xlsx` 每個欄位的意義

**內容**：
- 每個欄位的定義和計算方式
- 數學公式說明
- 實際數據範例
- 至少三個立委的詳細解釋

**重要指標說明**：
- **Modularity (Q 值)**：衡量社群分離程度
- **Eigenvector Centrality**：衡量節點影響力
- **PageRank**：衡量節點重要性
- **Betweenness Centrality**：衡量節點橋接作用

---

## 📁 歷史目錄

### `archive/first_result/` 目錄
**用途**：存放早期分析結果和歷史文件

**內容**：
- `youtube_modularity_full_results.csv`：早期 Modularity 結果
- `youtube_modularity_results.csv`：早期結果
- `youtube_modularity過濾後.xlsx`：過濾後的結果
- `yt_modularity.py`：早期版本腳本
- 各種說明文檔（已整合到主腳本中）

**注意**：此目錄為歷史文件，建議參考但不直接使用

---

## 🔄 工作流程

### 完整分析流程：

1. **生成邊列表**（可選）
   ```bash
   # YouTube 邊列表（從項目根目錄執行）
   python backend/analytics/scripts/edge_list_generator.py --platform youtube --targets 徐巧芯 羅智強
   
   # Threads 邊列表（從項目根目錄執行）
   python backend/analytics/scripts/edge_list_generator.py --platform threads --targets 徐巧芯 羅智強
   ```

2. **計算 Modularity**
   ```bash
   # YouTube（從項目根目錄執行）
   python backend/analytics/scripts/yt_modularity_full.py --targets 徐巧芯 羅智強
   
   # Threads（從項目根目錄執行）
   python backend/analytics/scripts/threads_modularity_full.py
   ```

3. **計算網路指標**（需要先有邊列表）
   ```bash
   # YouTube 網路指標（從項目根目錄執行）
   python backend/analytics/scripts/network_metrics_calculator.py --platform youtube --mode by_legislator
   
   # Threads 網路指標（從項目根目錄執行）
   python backend/analytics/scripts/network_metrics_calculator.py --platform threads
   ```

4. **查看結果**
   - 打開 `outputs/modularity/*_modularity_full_results_new.xlsx` 查看 Modularity 分析
   - 打開 `outputs/network_metrics/{platform}_network_metrics_output.xlsx` 查看網路指標
   - 閱讀 `docs/network_metrics_欄位說明.md` 了解欄位意義

---

## 📝 注意事項

1. **數據依賴**：
   - YouTube 數據：`backend/backups/data/youtube/legislator/*.json`
   - Threads 數據：`backend/backups/data/threads/legislator/*.json`
   - MongoDB：需要運行 MongoDB 並包含 `crawler_data` 集合

2. **套件依賴**：
   - `sentence-transformers`：用於文本相似度檢測
   - `networkx`：用於網路分析
   - `pandas`：用於數據處理
   - `openpyxl`：用於 Excel 讀寫

3. **輸出文件**：
   - 所有輸出文件會保存到 `backend/analytics/outputs/` 對應的子目錄
   - Excel 文件會覆蓋同名文件
   - CSV 文件會追加數據（如果已存在）

3. **執行路徑**：
   - 所有腳本應從**項目根目錄**執行
   - 使用相對路徑：`backend/analytics/scripts/...`

4. **性能考量**：
   - 文本相似度檢測需要較長時間（特別是大量留言）
   - 建議分批處理或使用多核心

---

## 🔗 相關文件

- **數據備份**：`backend/backups/data/`
- **爬蟲腳本**：`backend/crawler/`
- **數據整合**：`backend/data_integrator.py`

---

**最後更新**：2025-01-23

