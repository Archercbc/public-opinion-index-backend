# 批次遞進評估法詳細技術文檔

## 目錄
1. [第一部分：核心邏輯與執行流程詳解](#第一部分核心邏輯與執行流程詳解)
2. [第二部分：程式碼函數詳細解析](#第二部分程式碼函數詳細解析)

---

# 第一部分：核心邏輯與執行流程詳解

## 1. 系統設計理念

### 1.1 核心目標
批次遞進評估法旨在證明 AI 系統具備**從失敗中學習並持續改進**的能力。通過三個階段的實驗設計，系統性地展現：
- **基準線建立**：證明系統在無知識狀態下的表現
- **學習曲線**：展現累積學習過程中的改進軌跡
- **泛化能力**：驗證學習後的系統在未見過數據上的表現

### 1.2 設計哲學
1. **累積學習**：每個批次的知識都會累積到下一個批次，不會重置
2. **失敗驅動**：只針對失敗案例（錯誤或信心度=0）進行學習
3. **知識去重**：避免重複研究已存在的關鍵字，節省成本
4. **避免重複執行**：學習階段直接使用已有的結果 CSV，不重複分類

## 2. 三階段實驗設計詳解

### 2.1 第一階段：基準線建立（Baseline）

#### 2.1.1 目的與意義
建立「無知識」基準線，證明系統在**完全沒有 RAG 知識庫**時的表現。這是後續所有改進的對照基準。

#### 2.1.2 執行流程
```
1. 數據準備
   ├─ 取前 N 筆測試案例（預設 200 筆）
   ├─ 創建批次 CSV 文件（baseline_batch_0.csv）
   └─ 確保數據格式正確

2. 執行測試（Zero-shot）
   ├─ 關閉 RAG 檢索（use_rag=False, use_golden_rag=False）
   ├─ 僅使用模型本身知識進行分類
   ├─ 調用 Gemini API 進行判斷
   └─ 生成結果 CSV（detailed_results_no_rag_*.csv）

3. 結果分析
   ├─ 計算準確率、F1-Score
   ├─ 統計平均信心度
   ├─ 計算信心度=0的比例
   └─ 記錄答對案例（用於回歸測試）

4. 觸發首次學習
   ├─ 從結果 CSV 提取失敗案例（錯誤 OR 信心度=0）
   ├─ Agent B 診斷知識斷點
   ├─ Agent C 研究並合成 RAG 條目
   ├─ 匯入 RAG 知識庫
   └─ 建立帶時間戳的 collection（例如：learning_from_scratch_20260124_144535_bge_m3）
```

#### 2.1.3 關鍵細節
- **Collection 名稱生成**：Batch 0 會自動生成帶時間戳的 collection 名稱，格式為 `learning_from_scratch_YYYYMMDD_HHMMSS_bge_m3`
- **知識庫初始化**：使用 `start_from_scratch=True`，觸發 `MultiAgentOrchestrator` 自動創建新 collection
- **失敗案例提取**：條件為 `not is_correct OR confidence == 0`，確保捕捉所有需要學習的案例
- **跳過重複分類**：學習階段直接使用結果 CSV，不重新執行分類（優化後的行為）

### 2.2 第二階段：學習曲線（Learning Curve）

#### 2.2.1 目的與意義
展現系統在**累積學習過程中的改進軌跡**。每個批次都使用之前所有批次累積的知識，證明知識的累積效應。

#### 2.2.2 執行流程（單個批次）
```
1. 批次準備
   ├─ 從剩餘案例中取 N 筆（預設 200 筆）
   ├─ 創建批次 CSV 文件（learning_batch_N.csv）
   └─ 顯示當前 RAG 知識庫規模

2. 執行測試（使用累積 RAG）
   ├─ 使用 Batch 0 創建的 collection 名稱
   ├─ 開啟 Golden RAG（use_golden_rag=True）
   ├─ 使用累積的 RAG 知識庫進行檢索
   ├─ 調用 Gemini API 進行判斷（帶 RAG 上下文）
   └─ 生成結果 CSV（detailed_results_golden_only_*.csv）

3. 結果分析
   ├─ 計算準確率、F1-Score
   ├─ 統計平均信心度
   ├─ 計算信心度=0的比例
   ├─ 分析不確定詞彙重複率
   ├─ 記錄答對案例
   └─ 記錄處理耗時

4. 觸發學習（針對失敗案例）
   ├─ 從結果 CSV 提取失敗案例（錯誤 OR 信心度=0）
   ├─ Agent B 診斷知識斷點
   ├─ 知識去重：過濾掉已存在的關鍵字
   ├─ Agent C 研究並合成 RAG 條目（最多 10 個）
   ├─ 匯入 RAG 知識庫（累積到現有 collection）
   └─ 更新知識分佈分析

5. 更新指標
   ├─ 顯示更新後的 RAG 規模
   ├─ 計算新增的 RAG 條目數
   └─ 更新知識分佈熱點
```

#### 2.2.3 關鍵細節
- **累積學習機制**：所有批次使用同一個 collection，確保知識累積
- **Collection 名稱管理**：Batch 0 創建 collection 後，後續批次使用 `self.collection_name` 保存的名稱
- **ChromaDB 客戶端重新初始化**：後續批次需要重新初始化 `chroma_client`，確保指向正確的 collection 路徑
- **知識去重**：`KnowledgeDeduplicator` 會掃描現有 RAG 知識庫，提取已存在的關鍵字，過濾掉重複的研究任務
- **跳過重複分類**：學習階段直接使用結果 CSV，不重新執行分類（優化後的行為）

#### 2.2.4 批次間關係
```
Batch 0: 建立 RAG（31 條）
    ↓
Batch 1: 使用 Batch 0 的 RAG（31 條）→ 學習 → 更新 RAG（31+28=59 條）
    ↓
Batch 2: 使用 Batch 0+1 的 RAG（59 條）→ 學習 → 更新 RAG（59+25=84 條）
    ↓
Batch 3: 使用 Batch 0+1+2 的 RAG（84 條）→ 學習 → 更新 RAG（84+20=104 條）
    ↓
...（依此類推）
```

### 2.3 第三階段：泛化能力測試（Generalization）

#### 2.3.1 目的與意義
驗證學習後的系統在**未見過數據上的表現**。通過對比三種配置，證明動態學習的優勢。

#### 2.3.2 執行流程
```
1. 數據準備
   ├─ 使用保留的盲測集（預設 300 筆）
   ├─ 創建批次 CSV 文件（holdout_test.csv）
   └─ 確保數據未被用於訓練

2. 對比三種配置
   
   配置 1：純模型（No RAG）
   ├─ use_rag=False, use_golden_rag=False
   ├─ 僅使用模型本身知識
   └─ 作為對照基準
   
   配置 2：靜態 RAG
   ├─ use_rag=False, use_golden_rag=True
   ├─ 使用預先建立的知識庫（political_stance_golden_knowledge_bge_m3）
   └─ 代表傳統 RAG 方法
   
   配置 3：動態 RAG（經過學習）
   ├─ use_rag=False, use_golden_rag=True
   ├─ 使用經過學習累積的知識庫（self.collection_name）
   └─ 代表動態學習方法

3. 計算增益值
   ├─ 靜態 RAG vs 純模型：((static_acc - no_rag_acc) / no_rag_acc) * 100
   ├─ 動態 RAG vs 純模型：((dynamic_acc - no_rag_acc) / no_rag_acc) * 100
   └─ 動態 RAG vs 靜態 RAG：((dynamic_acc - static_acc) / static_acc) * 100
```

#### 2.3.3 關鍵細節
- **盲測集**：必須是未被用於訓練的數據，確保測試的公平性
- **三種配置對比**：通過對比證明動態學習的優勢
- **增益值計算**：使用相對增益（百分比），更直觀地展現改進幅度

## 3. 關鍵機制詳解

### 3.1 知識去重機制（Knowledge Deduplication）

#### 3.1.1 目的
避免重複研究已存在的關鍵字，節省 API 調用成本。

#### 3.1.2 實現原理
1. **載入現有關鍵字**：
   - 從 ChromaDB collection 中提取所有文檔
   - 使用正則表達式解析三種格式：
     - `【術語】關鍵字1、關鍵字2 |【對象】...`
     - `【邏輯分支】關鍵字1、關鍵字2 |【規則】...`
     - `[CAMP] 名稱 | 別名1, 別名2`
   - 將所有關鍵字存入 `known_terms` 集合

2. **過濾研究任務**：
   - 對每個研究任務，檢查其 `term` 是否在 `known_terms` 中
   - 如果已存在，跳過該任務
   - 如果不存在，加入過濾後的任務列表，並更新 `known_terms`

#### 3.1.3 效果
- **節省成本**：避免重複研究已存在的關鍵字
- **提高效率**：減少不必要的 API 調用
- **保證質量**：確保每個關鍵字只研究一次

### 3.2 結果快取機制（Result Cache）

#### 3.2.1 目的
避免重複 API 調用相同輸入，節省成本和時間。

#### 3.2.2 實現原理
1. **快取鍵生成**：
   - 組合：`message + use_rag + rag_config`
   - 使用 MD5 哈希生成唯一鍵

2. **快取存儲**：
   - 保存到 JSON 文件：`backend/analytics/outputs/cache/result_cache.json`
   - 每次設置快取時自動保存

3. **快取查詢**：
   - 在調用 API 前，先查詢快取
   - 如果存在，直接返回快取結果
   - 如果不存在，調用 API 並保存結果

#### 3.2.3 效果
- **節省成本**：避免重複 API 調用
- **提高速度**：快取查詢比 API 調用快得多
- **保證一致性**：相同輸入總是返回相同結果

### 3.3 回歸測試機制（Regression Testing）

#### 3.3.1 目的
追蹤已答對案例的穩定性，確保學習不會導致性能退化。

#### 3.3.2 實現原理
1. **記錄答對案例**：
   - 每個批次執行後，記錄所有答對的案例
   - 保存到 `correct_cases_history` 列表

2. **抽樣測試**：
   - 從歷史答對案例中隨機抽樣（預設 20 個）
   - 在後續批次中重新測試這些案例

3. **分析結果**：
   - 計算回歸測試的準確率
   - 如果準確率下降，表示可能出現性能退化

#### 3.3.3 效果
- **保證穩定性**：確保學習不會導致性能退化
- **早期發現問題**：如果出現回歸，可以及時發現並處理

### 3.4 成本增益分析（Cost Gain Analysis）

#### 3.4.1 目的
評估準確率提升與 Token 成本增加的比值，幫助判斷學習的經濟效益。

#### 3.4.2 計算公式
```
準確率提升 = current_accuracy - baseline_accuracy
Token 增加比例 = ((current_tokens - baseline_tokens) / baseline_tokens) * 100
成本增益比 = 準確率提升 / Token 增加比例
```

#### 3.4.3 解讀
- **成本增益比 > 1**：學習效益高，值得投入
- **成本增益比 < 1**：學習效益低，需要優化
- **成本增益比 = 1**：學習效益剛好平衡

### 3.5 知識分佈分析（Knowledge Distribution）

#### 3.5.1 目的
分析 RAG 知識庫中的關鍵字熱點，了解系統學習的重點。

#### 3.5.2 實現原理
1. **提取關鍵字**：
   - 從 ChromaDB collection 中提取所有文檔
   - 使用正則表達式解析關鍵字
   - 統計每個關鍵字的出現頻率

2. **生成熱點**：
   - 找出 Top 20 熱門關鍵字
   - 按頻率排序

#### 3.5.3 效果
- **了解學習重點**：知道系統學習了哪些關鍵字
- **發現知識盲點**：如果某些關鍵字頻繁出現但不確定，可能需要加強學習

## 4. 關鍵優化與問題修復

### 4.1 雙重判定循環問題（已修復）

**問題描述**：
- 原始設計中，`_trigger_learning` 調用了 `orchestrator.run_multi_agent_loop()`
- `run_multi_agent_loop()` 內部會再次執行 Agent A 分類
- 導致同一批數據被判定兩次，浪費 Token 成本

**修復方案**：
- ✅ 修改 `_trigger_learning` 為「靜默學習模式」
- ✅ 直接從結果 CSV 提取失敗案例，跳過分類步驟
- ✅ 手動觸發 Agent B 和 C，不調用 `run_multi_agent_loop()`

**效果**：
- 每個批次節省一次完整分類的時間（約數分鐘）
- 節省 Token 成本（避免重複 API 調用）

### 4.2 ChromaDB 鎖定問題（已修復）

**問題描述**：
- ModelTester 正在讀取 Collection 時，Orchestrator 同時嘗試寫入
- 導致 SQLite 鎖定錯誤（Windows 上更常見）

**修復方案**：
- ✅ 在 ModelTester 完成後，顯式釋放資源（`del tester`, `gc.collect()`）
- ✅ 添加 `time.sleep(1)` 等待文件系統和資料庫 IO 完成
- ✅ 在 RAG 匯入後，添加 `time.sleep(2)` 確保 ChromaDB 持久化完成

**效果**：
- 避免 ChromaDB 鎖定錯誤
- 確保數據正確寫入和讀取

### 4.3 Collection 名稱傳遞問題（已修復）

**問題描述**：
- Batch 0 創建的 collection 名稱可能沒有正確傳遞給後續的 ModelTester
- 導致後續批次使用預設的 `political_stance_golden_knowledge_bge_m3`，看不到新學到的知識

**修復方案**：
- ✅ Batch 0 創建 collection 後，保存名稱到 `self.collection_name`
- ✅ 後續批次顯式傳遞 `golden_rag_collection_name=self.collection_name` 給 ModelTester
- ✅ 後續批次重新初始化 `chroma_client`，確保指向正確的路徑

**效果**：
- 確保所有批次使用同一個 collection，實現累積學習
- 後續批次能看到之前學到的知識

### 4.4 CSV 文件定位問題（已優化）

**問題描述**：
- `_get_latest_results_csv()` 依賴「最新檔案」的修改時間
- 如果測試跑得很快，或者有舊的檔案殘留，可能讀到錯誤的 CSV

**修復方案**：
- ✅ 添加文件存在性檢查
- ✅ 記錄文件修改時間，確保是最新的
- ✅ 添加更詳細的錯誤處理和日誌

**效果**：
- 更準確地定位結果 CSV 文件
- 更好的錯誤提示

### 4.5 RAG 檢索門檻問題（待優化）

**問題描述**：
- 如果學習了新詞（如「900」），但 RAG 檢索相似度門檻設為 0.8
- 留言裡是「徐巧芯(900)」，相似度可能只有 0.7，導致學了也搜不到

**建議優化**：
- 在測試階段，將 golden_rag 的檢索門檻稍微放寬（例如：0.7）
- 或者使用模糊匹配，提高召回率

### 4.6 Token 成本控制（已優化）

**問題描述**：
- 如果 200 筆 Baseline 失敗了 100 筆，Agent B 可能會產出 100 個搜尋任務
- 導致 Token 成本爆炸

**修復方案**：
- ✅ 在 `_trigger_learning` 中限制每一輪 Agent C 的最大研究數量（`max_research_per_batch=10`）
- ✅ 優先處理最常出現的黑話（通過知識去重機制）

**效果**：
- 控制 Token 成本
- 優先學習最重要的知識

## 5. 執行流程總覽

### 5.1 完整執行流程
```
啟動
  ↓
載入測試案例
  ↓
檢查數據量是否足夠
  ↓
【第一階段：基準線建立】
  ├─ 取前 200 筆案例
  ├─ 執行測試（無 RAG）
  ├─ 分析結果
  ├─ 提取失敗案例
  ├─ Agent B 診斷知識斷點
  ├─ Agent C 研究並合成 RAG 條目
  └─ 建立 RAG 知識庫（Batch 0）
  ↓
【第二階段：學習曲線】
  ├─ Batch 1
  │   ├─ 取 200 筆案例
  │   ├─ 執行測試（使用 Batch 0 的 RAG）
  │   ├─ 分析結果
  │   ├─ 提取失敗案例
  │   ├─ Agent B 診斷知識斷點
  │   ├─ Agent C 研究並合成 RAG 條目
  │   └─ 更新 RAG 知識庫（Batch 0+1）
  ├─ Batch 2
  │   ├─ 取 200 筆案例
  │   ├─ 執行測試（使用 Batch 0+1 的 RAG）
  │   ├─ 分析結果
  │   ├─ 提取失敗案例
  │   ├─ Agent B 診斷知識斷點
  │   ├─ Agent C 研究並合成 RAG 條目
  │   └─ 更新 RAG 知識庫（Batch 0+1+2）
  └─ ...（依此類推，共 5 個批次）
  ↓
【第三階段：泛化能力測試】
  ├─ 取 300 筆盲測集
  ├─ 測試配置 1：純模型
  ├─ 測試配置 2：靜態 RAG
  ├─ 測試配置 3：動態 RAG
  └─ 計算增益值
  ↓
生成評估報告
  ↓
完成
```

### 5.2 關鍵優化點總結

#### 5.2.1 解耦設計
- **原則**：把「判定 (Tester)」與「學習 (Orchestrator)」徹底分開
- **實現**：`_trigger_learning` 不調用 `run_multi_agent_loop()`，直接手動觸發 Agent B 和 C
- **效果**：避免雙重判定循環，節省時間和成本

#### 5.2.2 單向數據流
- **原則**：Tester 產出 CSV -> Evaluator 讀取 CSV -> Orchestrator 根據 CSV 更新 RAG
- **實現**：學習階段直接使用結果 CSV，不重新執行分類
- **效果**：數據流清晰，避免重複執行

#### 5.2.3 顯式傳遞
- **原則**：不要依賴自動命名，Batch 0 拿到名字後，Batch 1-5 必須顯式地把 collection_name 傳遞給 ModelTester
- **實現**：
  - Batch 0 創建 collection 後，保存名稱到 `self.collection_name`
  - 後續批次使用 `golden_rag_collection_name=self.collection_name`
- **效果**：確保所有批次使用同一個 collection，實現累積學習

#### 5.2.4 資源管理
- **原則**：確保 ModelTester 完成後再進行寫入，避免 ChromaDB 鎖定
- **實現**：
  - ModelTester 完成後，顯式釋放資源
  - 添加延遲等待，確保 IO 完成
- **效果**：避免 ChromaDB 鎖定錯誤，確保數據正確寫入

## 5. 數據流與狀態管理

### 5.1 數據流
```
CSV 文件（測試案例）
  ↓
load_all_cases() → List[Dict]（所有案例）
  ↓
create_batch_csv() → CSV 文件（批次 CSV）
  ↓
ModelTester.run_benchmark() → CSV 文件（結果 CSV）
  ↓
_analyze_results() → Dict（分析結果）
  ↓
_trigger_learning() → 提取失敗案例 → Agent B → Agent C → RAG 條目
  ↓
_import_rag_entries() → ChromaDB（更新知識庫）
```

### 5.2 狀態管理
- **self.collection_name**：保存 Batch 0 創建的 collection 名稱
- **self.results**：保存所有階段的評估結果
- **self.checkpoints**：保存執行過程中的檢查點數據
- **self.correct_cases_history**：保存答對案例歷史（用於回歸測試）

---

# 第二部分：程式碼函數詳細解析

## 1. 工具類函數

### 1.1 `setup_logging(log_dir: Path = None) -> Tuple[logging.Logger, Path]`

**功能**：設置日誌配置，同時輸出到控制台和文件

**參數**：
- `log_dir`：日誌文件目錄，如果為 None 則使用預設路徑

**返回值**：
- `(logger, log_file_path)`：配置好的 logger 實例和日誌文件路徑

**實現細節**：
1. 創建日誌目錄（如果不存在）
2. 生成帶時間戳的日誌文件名
3. 配置根 logger，捕獲所有模組的日誌
4. 添加文件 handler（DEBUG 級別）和控制台 handler（INFO 級別）
5. 返回 logger 和日誌文件路徑

**關鍵點**：
- 使用根 logger，確保所有模組的日誌都被捕獲
- 文件 handler 記錄所有級別，控制台 handler 只顯示 INFO 及以上級別

---

## 2. ResultCache 類

### 2.1 `__init__(cache_file: Optional[Path] = None)`

**功能**：初始化結果快取

**參數**：
- `cache_file`：快取文件路徑，如果為 None 則使用預設路徑

**實現細節**：
1. 設置快取文件路徑（預設：`backend/analytics/outputs/cache/result_cache.json`）
2. 創建快取目錄（如果不存在）
3. 載入現有快取

### 2.2 `_load_cache() -> Dict[str, Any]`

**功能**：載入快取

**返回值**：
- `Dict[str, Any]`：快取字典

**實現細節**：
1. 檢查快取文件是否存在
2. 如果存在，讀取 JSON 文件
3. 如果讀取失敗，返回空字典

### 2.3 `_save_cache()`

**功能**：保存快取

**實現細節**：
1. 將快取字典寫入 JSON 文件
2. 如果保存失敗，記錄警告日誌

### 2.4 `_get_cache_key(message: str, use_rag: bool, rag_config: str) -> str`

**功能**：生成快取鍵

**參數**：
- `message`：留言內容
- `use_rag`：是否使用 RAG
- `rag_config`：RAG 配置

**返回值**：
- `str`：MD5 哈希值

**實現細節**：
1. 組合參數：`f"{message}|{use_rag}|{rag_config}"`
2. 使用 MD5 哈希生成唯一鍵

### 2.5 `get(message: str, use_rag: bool, rag_config: str) -> Optional[Dict[str, Any]]`

**功能**：獲取快取結果

**參數**：
- `message`：留言內容
- `use_rag`：是否使用 RAG
- `rag_config`：RAG 配置

**返回值**：
- `Optional[Dict[str, Any]]`：快取結果，如果不存在則返回 None

### 2.6 `set(message: str, use_rag: bool, rag_config: str, result: Dict[str, Any])`

**功能**：設置快取結果

**參數**：
- `message`：留言內容
- `use_rag`：是否使用 RAG
- `rag_config`：RAG 配置
- `result`：結果字典

**實現細節**：
1. 生成快取鍵
2. 將結果存入快取字典
3. 自動保存快取

---

## 3. KnowledgeDeduplicator 類

### 3.1 `__init__(orchestrator: MultiAgentOrchestrator)`

**功能**：初始化知識去重器

**參數**：
- `orchestrator`：MultiAgentOrchestrator 實例

**實現細節**：
1. 保存 orchestrator 引用
2. 初始化 `known_terms` 集合
3. 載入現有關鍵字

### 3.2 `_load_existing_terms()`

**功能**：載入現有的 RAG 關鍵字

**實現細節**：
1. 從 ChromaDB collection 中獲取所有文檔
2. 使用正則表達式解析三種格式：
   - `【術語】關鍵字1、關鍵字2 |【對象】...`
   - `【邏輯分支】關鍵字1、關鍵字2 |【規則】...`
   - `[CAMP] 名稱 | 別名1, 別名2`
3. 將所有關鍵字存入 `known_terms` 集合
4. 記錄載入的關鍵字數量

**關鍵點**：
- 使用正則表達式解析多種格式
- 處理分隔符（、和,）
- 錯誤處理：如果載入失敗，記錄警告日誌

### 3.3 `filter_known_terms(research_tasks: List[Dict[str, Any]]) -> List[Dict[str, Any]]`

**功能**：過濾掉已存在的關鍵字

**參數**：
- `research_tasks`：研究任務列表

**返回值**：
- `List[Dict[str, Any]]`：過濾後的研究任務列表

**實現細節**：
1. 遍歷每個研究任務
2. 檢查 `term` 是否在 `known_terms` 中
3. 如果不存在，加入過濾後的任務列表，並更新 `known_terms`
4. 如果存在，跳過該任務
5. 記錄跳過的任務數量

**關鍵點**：
- 使用集合進行快速查找
- 動態更新 `known_terms`，避免重複檢查

---

## 4. ProgressiveBatchEvaluator 類

### 4.1 `__init__(test_csv: str, target: str = "徐巧芯", ...)`

**功能**：初始化批次遞進評估器

**參數**：
- `test_csv`：測試 CSV 文件路徑
- `target`：目標對象名稱（預設："徐巧芯"）
- `positive_party`：友方陣營（預設："國民黨"）
- `negative_party`：敵方陣營（預設："民進黨"）
- `baseline_size`：基準線批次大小（預設：200）
- `batch_size`：學習批次大小（預設：200）
- `holdout_size`：盲測集大小（預設：300）
- `num_batches`：學習批次數量（預設：5）

**實現細節**：
1. 保存所有參數
2. 初始化 `collection_name`（初始值為 "progressive_learning_bge_m3"）
3. 初始化快取（`ResultCache`）
4. 初始化回歸測試歷史（`correct_cases_history`）
5. 初始化檢查點（`checkpoints`）
6. 初始化評估結果（`results`）

**關鍵點**：
- `collection_name` 會在 Batch 0 執行後更新為實際創建的名稱
- `checkpoints` 用於記錄執行過程中的各種指標

### 4.2 `load_all_cases() -> List[Dict[str, Any]]`

**功能**：載入所有測試案例

**返回值**：
- `List[Dict[str, Any]]`：測試案例列表

**實現細節**：
1. 讀取 CSV 文件
2. 遍歷每一行，提取必要欄位：
   - 留言欄位：`原始留言`、`留言內容`、`current_message`、`message`
   - 標籤欄位：`預期標籤`、`正確標籤`、`人工修正後情感標籤`、`expected_label`、`ground_truth`
   - 可選欄位：`用戶名稱`、`user_name`、`上下文`、`context`
3. 過濾掉缺少必要欄位的行
4. 返回測試案例列表

**關鍵點**：
- 支援多種欄位名稱，提高兼容性
- 自動過濾無效數據

### 4.3 `create_batch_csv(cases: List[Dict[str, Any]], batch_name: str) -> str`

**功能**：創建批次 CSV 文件

**參數**：
- `cases`：測試案例列表
- `batch_name`：批次名稱

**返回值**：
- `str`：批次 CSV 文件路徑

**實現細節**：
1. 創建輸出目錄（`backend/analytics/outputs/test_data/progressive_batches`）
2. 生成批次 CSV 文件路徑
3. 寫入 CSV 文件，包含欄位：`用戶名稱`、`留言內容`、`上下文`、`人工修正後情感標籤`
4. 返回文件路徑

### 4.4 `run_baseline(cases: List[Dict[str, Any]]) -> Dict[str, Any]`

**功能**：第一階段：建立「無知識」基準線

**參數**：
- `cases`：所有測試案例

**返回值**：
- `Dict[str, Any]`：基準線結果

**實現細節**：
1. 取前 `baseline_size` 筆案例
2. 創建批次 CSV 文件
3. 執行測試（無 RAG）：
   - 創建 `ModelTester`（`use_rag=False, use_golden_rag=False`）
   - 調用 `run_benchmark()`
4. 分析結果：
   - 獲取最新結果 CSV
   - 調用 `_analyze_results()`
5. 記錄答對案例（`_record_correct_cases()`）
6. 觸發首次學習（`_trigger_learning()`）：
   - 使用結果 CSV（不是原始 CSV）
   - Batch 0 會創建帶時間戳的 collection
7. 保存 collection 名稱到 `self.collection_name`
8. 返回基準線結果

**關鍵點**：
- Batch 0 會自動生成帶時間戳的 collection 名稱
- 學習階段使用結果 CSV，不重複分類

### 4.5 `run_learning_curve(remaining_cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]`

**功能**：第二階段：展現學習曲線

**參數**：
- `remaining_cases`：剩餘測試案例

**返回值**：
- `List[Dict[str, Any]]`：學習曲線結果列表

**實現細節**：
1. 將剩餘案例分成 `num_batches` 個批次
2. 對每個批次：
   - 顯示當前 RAG 知識庫規模
   - 創建批次 CSV 文件
   - 執行測試（使用累積 RAG）：
     - 創建 `ModelTester`（`use_golden_rag=True, golden_rag_collection_name=self.collection_name`）
     - 調用 `run_benchmark()`
   - 分析結果
   - 記錄答對案例
   - 記錄處理耗時
   - 分析不確定詞彙重複率
   - 觸發學習（`_trigger_learning()`）：
     - 使用結果 CSV（不是原始 CSV）
     - 使用 Batch 0 創建的 collection
   - 顯示更新後的 RAG 規模
   - 更新知識分佈分析
3. 返回學習曲線結果列表

**關鍵點**：
- 每個批次都使用累積的 RAG 知識庫
- 學習階段使用結果 CSV，不重複分類
- 動態顯示 RAG 規模變化

### 4.6 `run_generalization_test(holdout_cases: List[Dict[str, Any]]) -> Dict[str, Any]`

**功能**：第三階段：泛化能力測試

**參數**：
- `holdout_cases`：盲測集案例

**返回值**：
- `Dict[str, Any]`：泛化測試結果

**實現細節**：
1. 創建批次 CSV 文件
2. 定義三種配置：
   - 配置 1：純模型（`use_rag=False, use_golden_rag=False`）
   - 配置 2：靜態 RAG（`use_golden_rag=True, golden_collection='political_stance_golden_knowledge_bge_m3'`）
   - 配置 3：動態 RAG（`use_golden_rag=True, golden_collection=self.collection_name`）
3. 對每種配置：
   - 創建 `ModelTester`
   - 調用 `run_benchmark()`
   - 分析結果
4. 計算增益值：
   - 靜態 RAG vs 純模型
   - 動態 RAG vs 純模型
   - 動態 RAG vs 靜態 RAG
5. 返回泛化測試結果

**關鍵點**：
- 使用相對增益（百分比）計算
- 三種配置對比，證明動態學習的優勢

### 4.7 `_trigger_learning(csv_path: str, batch_id: int) -> Optional[str]`

**功能**：觸發學習（使用知識去重）- 靜默學習模式

**參數**：
- `csv_path`：結果 CSV 文件路徑（不是原始 CSV）
- `batch_id`：批次 ID

**返回值**：
- `Optional[str]`：創建的 collection 名稱（僅 Batch 0 返回）

**核心設計**：
這是一個「純知識注入器」，不執行分類，只負責：
1. 讀取 ModelTester 產出的 CSV（results_csv）
2. 提取失敗案例（錯誤 OR 信心度=0）
3. Agent B 診斷知識斷點
4. Agent C 研究並合成 RAG 條目
5. 匯入 RAG 知識庫

**關鍵優化**：
- ❌ 不調用 `run_multi_agent_loop()`（避免雙重判定循環）
- ✅ 直接手動觸發 Agent B 和 C
- ✅ 確保 collection 名稱正確傳遞
- ✅ 避免 ChromaDB 鎖定問題

**實現細節**：
1. **Batch 0**：
   - 創建 `MultiAgentOrchestrator`（`start_from_scratch=True`）
   - 獲取自動生成的 collection 名稱
   - 返回 collection 名稱

2. **後續批次**：
   - 創建 `MultiAgentOrchestrator`（`start_from_scratch=False`）
   - 手動設置 `collection_name` 為 `self.collection_name`
   - 重新初始化 `chroma_client`，確保指向正確的 collection 路徑
   - 重新初始化 `tester` 和 `agent_a`
   - 返回 None

3. **學習流程**（所有批次）：
   - 初始化知識去重器
   - 從結果 CSV 提取失敗案例（`orchestrator._extract_failure_cases()`）
   - 如果沒有失敗案例，直接返回
   - Agent B 診斷知識斷點（`orchestrator.agent_b.extract_knowledge_gaps()`）
   - 知識去重：過濾掉已存在的關鍵字
   - Agent C 研究並合成 RAG 條目（最多 10 個）
   - 匯入 RAG（`orchestrator._import_rag_entries()`）
   - 釋放資源並等待 ChromaDB 持久化完成

**關鍵點**：
- Batch 0 會創建帶時間戳的 collection
- 後續批次需要重新初始化 `chroma_client`，確保指向正確的路徑
- 學習階段直接使用結果 CSV，不重複分類（靜默學習模式）
- 知識去重避免重複研究
- 資源管理：確保 ModelTester 完成後再進行寫入，避免 ChromaDB 鎖定

### 4.8 `_record_correct_cases(results_csv: str, batch_id: int)`

**功能**：記錄已答對的案例（用於回歸測試）

**參數**：
- `results_csv`：結果 CSV 文件路徑
- `batch_id`：批次 ID

**實現細節**：
1. 讀取結果 CSV
2. 遍歷每一行，找出答對的案例（`predicted == expected`）
3. 將答對案例存入 `correct_cases_history`

### 4.9 `_sample_regression_cases(count: int = 20) -> List[Dict[str, Any]]`

**功能**：隨機抽樣之前已答對的題目（用於回歸測試）

**參數**：
- `count`：抽樣數量（預設：20）

**返回值**：
- `List[Dict[str, Any]]`：抽樣的案例列表

**實現細節**：
1. 如果沒有歷史答對案例，返回空列表
2. 隨機抽樣 `count` 個案例
3. 返回抽樣的案例列表

### 4.10 `_analyze_regression_test(results_csv: str, regression_cases: List[Dict[str, Any]]) -> Dict[str, Any]`

**功能**：分析回歸測試結果

**參數**：
- `results_csv`：結果 CSV 文件路徑
- `regression_cases`：回歸測試案例列表

**返回值**：
- `Dict[str, Any]`：回歸測試結果

**實現細節**：
1. 讀取結果 CSV
2. 找出回歸測試案例的預測結果
3. 計算準確率
4. 返回結果字典

### 4.11 `_analyze_uncertain_terms_repetition(results_csv: str) -> float`

**功能**：分析 Uncertain_Terms 的重複率

**參數**：
- `results_csv`：結果 CSV 文件路徑

**返回值**：
- `float`：重複率（百分比）

**實現細節**：
1. 讀取結果 CSV
2. 提取所有 `不確定詞彙` 欄位
3. 解析 JSON 或逗號分隔的字符串
4. 統計每個詞彙的出現頻率
5. 計算重複率：`(重複詞彙數 / 總詞彙數) * 100`

**關鍵點**：
- 支援 JSON 和逗號分隔兩種格式
- 重複率反映系統對某些詞彙的持續不確定性

### 4.12 `_get_rag_count() -> int`

**功能**：獲取當前 RAG 知識庫的條目數量

**返回值**：
- `int`：RAG 條目數量

**實現細節**：
1. 檢查 `collection_name` 是否存在
2. 構建 collection 路徑
3. 檢查路徑是否存在
4. 連接 ChromaDB，獲取 collection
5. 返回 `collection.count()`

**關鍵點**：
- 錯誤處理：如果獲取失敗，返回 0

### 4.13 `_analyze_knowledge_distribution() -> Dict[str, Any]`

**功能**：分析知識分佈熱點（關鍵詞雲）

**返回值**：
- `Dict[str, Any]`：知識分佈結果

**實現細節**：
1. 連接 ChromaDB，獲取 collection
2. 提取所有文檔
3. 使用正則表達式解析關鍵字：
   - `【術語】關鍵字1、關鍵字2 |【對象】...`
   - `【邏輯分支】關鍵字1、關鍵字2 |【規則】...`
4. 統計每個關鍵字的出現頻率
5. 找出 Top 20 熱門關鍵字
6. 返回結果字典

**關鍵點**：
- 支援兩種格式的關鍵字解析
- Top 20 熱門關鍵字反映系統學習的重點

### 4.14 `_calculate_cost_gain(baseline_accuracy: float, current_accuracy: float, baseline_tokens: int, current_tokens: int) -> Dict[str, Any]`

**功能**：計算單位成本增益

**參數**：
- `baseline_accuracy`：基準線準確率
- `current_accuracy`：當前準確率
- `baseline_tokens`：基準線 Token 數量
- `current_tokens`：當前 Token 數量

**返回值**：
- `Dict[str, Any]`：成本增益結果

**實現細節**：
1. 計算準確率提升：`current_accuracy - baseline_accuracy`
2. 計算 Token 增加：`current_tokens - baseline_tokens`
3. 計算 Token 增加比例：`(token_increase / baseline_tokens) * 100`
4. 計算成本增益比：`accuracy_gain / token_increase_ratio`
5. 生成解釋文字
6. 返回結果字典

**關鍵點**：
- 成本增益比反映學習的經濟效益
- 比值 > 1 表示學習效益高

### 4.15 `_get_latest_results_csv() -> str`

**功能**：獲取最新的結果 CSV（優化版）

**返回值**：
- `str`：結果 CSV 文件路徑

**實現細節**：
1. 構建輸出目錄路徑
2. 檢查目錄是否存在
3. 查找所有 `detailed_results_*.csv` 文件
4. 按修改時間排序，返回最新的文件
5. 驗證文件確實存在且可讀
6. 記錄文件修改時間（用於除錯）
7. 如果找不到，返回空字符串

**關鍵點**：
- 支援所有類型的結果 CSV 文件（no_rag, golden_only, rag_only 等）
- 使用文件修改時間判斷最新文件
- 添加文件存在性檢查，避免讀取錯誤的文件
- 記錄文件修改時間，方便除錯

### 4.16 `_analyze_results(csv_path: str, batch_name: str) -> Dict[str, Any]`

**功能**：分析結果 CSV

**參數**：
- `csv_path`：結果 CSV 文件路徑
- `batch_name`：批次名稱

**返回值**：
- `Dict[str, Any]`：分析結果

**實現細節**：
1. 讀取結果 CSV
2. 統計：
   - 總案例數
   - 正確案例數
   - 所有信心度值
   - 信心度=0的案例數
3. 計算：
   - 準確率：`(correct / total_cases) * 100`
   - 平均信心度：`sum(confidences) / len(confidences)`
   - 信心度=0的比例：`(zero_confidence_count / total_cases) * 100`
   - F1-Score：`accuracy / 100.0`（簡化計算）
4. 返回結果字典

**關鍵點**：
- 錯誤處理：如果分析失敗，返回默認值
- F1-Score 使用簡化計算（實際應使用精確率和召回率）

### 4.17 `generate_report() -> str`

**功能**：生成增強版評估報告

**返回值**：
- `str`：報告文件路徑

**實現細節**：
1. 創建輸出目錄
2. 生成帶時間戳的報告文件名
3. 構建報告字典：
   - `metadata`：元數據（測試文件、目標對象、參數等）
   - `results`：評估結果（基準線、學習曲線、泛化測試等）
   - `regression_summary`：回歸測試摘要
   - `knowledge_heatmap`：知識分佈熱點
   - `cost_gain`：成本增益分析（如果有 Token 成本數據）
4. 寫入 JSON 文件
5. 輸出學習曲線摘要
6. 返回報告文件路徑

**關鍵點**：
- 報告包含所有階段的評估結果
- 支援成本增益分析（如果有 Token 成本數據）

### 4.18 `_print_learning_curve_summary()`

**功能**：輸出學習曲線摘要

**實現細節**：
1. 輸出基準線準確率
2. 輸出每個批次的準確率和改善幅度
3. 輸出成本增益（如果有）
4. 輸出泛化測試結果

---

## 5. main 函數

### 5.1 `main()`

**功能**：主函數，解析命令行參數並執行評估

**實現細節**：
1. 解析命令行參數：
   - `--test-csv`：測試 CSV 文件路徑
   - `--target`：目標對象名稱
   - `--baseline-size`：基準線批次大小
   - `--batch-size`：學習批次大小
   - `--holdout-size`：盲測集大小
   - `--num-batches`：學習批次數量
2. 顯示啟動信息和流程說明
3. 創建 `ProgressiveBatchEvaluator` 實例
4. 載入所有測試案例
5. 檢查數據量是否足夠
6. 執行三個階段：
   - 第一階段：基準線建立
   - 第二階段：學習曲線
   - 第三階段：泛化能力測試
7. 生成評估報告
8. 顯示完成信息和日誌文件路徑

**關鍵點**：
- 數據量檢查：確保有足夠的案例進行評估
- 流程說明：啟動時顯示詳細的執行流程

---

## 6. 依賴函數說明

### 6.1 MultiAgentOrchestrator 相關函數

#### 6.1.1 `_extract_failure_cases(csv_path: str) -> List[Dict[str, Any]]`
- **功能**：從結果 CSV 提取失敗案例
- **條件**：`not is_correct OR confidence == 0`
- **返回**：失敗案例列表，包含留言、思考、信心度、不確定詞彙等

#### 6.1.2 `_import_rag_entries(entries: List[Dict[str, Any]]) -> int`
- **功能**：匯入 RAG 條目到 ChromaDB
- **參數**：RAG 條目列表
- **返回**：匯入的條目數量

### 6.2 Agent B 相關函數

#### 6.2.1 `extract_knowledge_gaps(failure_cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]`
- **功能**：分析失敗案例，找出知識斷點
- **參數**：失敗案例列表
- **返回**：研究任務列表，包含詞彙、新聞搜尋查詢、社群搜尋查詢等

### 6.3 Agent C 相關函數

#### 6.3.1 `research_and_synthesize_with_logging(task: Dict[str, Any], target: str, positive_party: str, negative_party: str) -> Tuple[Optional[Dict[str, Any]], str, str]`
- **功能**：研究並合成 RAG 條目（帶日誌記錄）
- **參數**：
  - `task`：研究任務
  - `target`：目標對象
  - `positive_party`：友方陣營
  - `negative_party`：敵方陣營
- **返回**：`(RAG 條目, prompt, research_content)`

### 6.4 ModelTester 相關函數

#### 6.4.1 `run_benchmark(csv_path: str, use_gemini: bool = True, output_csv: bool = True) -> str`
- **功能**：執行基準測試
- **參數**：
  - `csv_path`：測試 CSV 文件路徑
  - `use_gemini`：是否使用 Gemini API
  - `output_csv`：是否輸出結果 CSV
- **返回**：結果 CSV 文件路徑

---

## 7. 總結

### 7.1 核心設計特點
1. **累積學習**：所有批次使用同一個 collection，知識會累積
2. **失敗驅動**：只針對失敗案例進行學習
3. **知識去重**：避免重複研究已存在的關鍵字
4. **靜默學習模式**：學習階段直接使用結果 CSV，不重複分類（避免雙重判定循環）
5. **解耦設計**：把「判定 (Tester)」與「學習 (Orchestrator)」徹底分開
6. **資源管理**：確保 ModelTester 完成後再進行寫入，避免 ChromaDB 鎖定

### 7.2 關鍵優化
1. **靜默學習模式**：學習階段直接使用結果 CSV，不調用 `run_multi_agent_loop()`，避免雙重判定循環
2. **Collection 名稱管理**：Batch 0 創建 collection 後，後續批次使用保存的名稱，顯式傳遞給 ModelTester
3. **ChromaDB 客戶端重新初始化**：後續批次需要重新初始化，確保指向正確的路徑
4. **資源管理**：ModelTester 完成後顯式釋放資源，添加延遲等待，避免 ChromaDB 鎖定
5. **CSV 文件定位優化**：添加文件存在性檢查，記錄文件修改時間，確保讀取正確的文件
6. **Token 成本控制**：限制每輪 Agent C 的最大研究數量（10 個），優先處理最重要的知識

### 7.3 數據流
```
CSV 文件 → load_all_cases() → 案例列表 → create_batch_csv() → 批次 CSV → 
ModelTester.run_benchmark() → 結果 CSV → _analyze_results() → 分析結果 → 
_trigger_learning() → 提取失敗案例 → Agent B → Agent C → RAG 條目 → 
_import_rag_entries() → ChromaDB
```

### 7.4 狀態管理
- `self.collection_name`：保存 Batch 0 創建的 collection 名稱
- `self.results`：保存所有階段的評估結果
- `self.checkpoints`：保存執行過程中的檢查點數據
- `self.correct_cases_history`：保存答對案例歷史

---

## 8. 注意事項

1. **數據量要求**：確保測試 CSV 文件包含足夠的案例（預設最少 1500 筆）
2. **Collection 名稱**：Batch 0 會自動生成帶時間戳的名稱，後續批次使用保存的名稱
3. **ChromaDB 路徑**：確保 `backend/rag_memory/` 目錄可寫入
4. **日誌文件**：所有輸出都會寫入日誌文件，方便除錯
5. **API 成本**：學習階段會調用 Gemini API 和搜尋 API，注意成本控制

---

**文檔版本**：v1.0  
**最後更新**：2026-01-24  
**作者**：AI Assistant
