# YouTube Modularity 計算邏輯完整文檔

## 📋 目錄

1. [整體架構與流程](#整體架構與流程)
2. [核心計算邏輯](#核心計算邏輯)
3. [過濾機制詳解](#過濾機制詳解)
4. [Modularity 計算公式](#modularity-計算公式)
5. [Excel 輸出欄位說明](#excel-輸出欄位說明)
6. [邏輯驗證與潛在問題](#邏輯驗證與潛在問題)

---

## 整體架構與流程

### 階段 1：資料載入與準備

1. **讀取 YouTube JSON 檔案**
   - 路徑：`backend/backups/data/youtube/legislator/*.json`
   - 包含：影片資料、留言資料、回覆資料
   - 按立委分組處理

2. **載入用戶情感標籤**
   - 來源：MongoDB `crawler_data` 集合
   - 查詢條件：`platform = "youtube"`
   - 標籤類型：`POSITIVE`（反對罷免）、`NEGATIVE`（支持罷免）、`NEUTRAL`（中立）
   - 儲存於：`self.user_sentiments` 字典

### 階段 2：過濾機器人與重複發言

#### 2.1 機器人用戶過濾（統計方法）

**邏輯：**
```python
# 1. 統計每個用戶的發言次數（主留言 + 回覆）
user_comment_count[user] = 主留言數 + 回覆數

# 2. 計算統計量
mean_comments = 平均值(user_comment_count.values())
std_comments = 標準差(user_comment_count.values())

# 3. 計算閾值
threshold = mean_comments + 3 * std_comments

# 4. 過濾
spam_users = {user for user, count in user_comment_count.items() if count > threshold}
```

**問題檢查：**
- ✅ 使用 3 標準差（99.7% 置信區間）是合理的統計方法
- ✅ 同時統計主留言和回覆是正確的
- ⚠️ **潛在問題 1**：如果只有一個用戶，標準差會被設為 0（代碼已處理：`if len(comment_counts) > 1 else 0.0`）
- ⚠️ **潛在問題 2**：如果所有用戶的發言次數相同（例如都是 1 次），標準差也會為 0，導致閾值等於平均值，可能過濾掉正常用戶

**建議改進：**
```python
# 如果標準差為 0，使用固定倍數（例如 5 倍平均值）
if std_comments == 0:
    threshold = mean_comments * 5
    logger.warning(f"標準差為 0，使用固定倍數閾值: {threshold:.2f}")
else:
    threshold = mean_comments + 3 * std_comments
```

#### 2.2 語義相似留言過濾（Hugging Face 文本相似度）

**邏輯：**
```python
# 1. 使用 sentence-transformers 模型計算語義向量
model = SentenceTransformer('paraphrase-multilingual-MiniLM-L12-v2')
embeddings = model.encode(comment_texts)

# 2. 計算餘弦相似度
similarity = cosine_similarity(embedding_i, embedding_j)

# 3. 相似度 ≥ 0.85 視為相似留言
if similarity >= 0.85:
    # 檢查是否為相反立場
    if not has_opposite_sentiment(text1, text2):
        # 保留最早的留言，過濾其他相似留言
        filtered_comments.add((video_url, comment_idx))
```

**問題檢查：**
- ✅ 使用批次計算避免記憶體不足（BATCH_SIZE = 1000）
- ✅ 檢查相反立場關鍵詞（避免過濾對立留言）
- ⚠️ **潛在問題**：相似度閾值 0.85 可能過於嚴格或寬鬆，需要根據實際數據調整
- ⚠️ **潛在問題**：批次計算時，如果留言數量非常大（> 100,000），計算時間可能很長

**相反立場關鍵詞對：**
```python
opposite_keywords = [
    ("支持", "反對"), ("贊成", "反對"), ("同意", "不同意"),
    ("贊同", "反對"), ("擁護", "反對"), ("挺", "反"),
    ("支持罷免", "反對罷免"), ("贊成罷免", "反對罷免"),
]
```

### 階段 3：建立互動網路圖

**建圖規則：**

1. **節點（Nodes）**
   - 所有用戶（POSITIVE/NEGATIVE/NEUTRAL）都加入圖中
   - 立委也作為節點（標記為 POSITIVE）

2. **邊（Edges）**
   - **規則 1**：所有主留言者都與立委建立邊
     ```python
     graph.add_edge(main_user, legislator_name, weight=1)
     # 如果邊已存在，權重累加
     ```
   - **規則 2**：所有回覆都建立邊（回覆者 ←→ 主留言者）
     ```python
     if reply_user != main_user:  # 避免自回覆
         graph.add_edge(reply_user, main_user, weight=1)
     ```

3. **邊權重**
   - 如果兩個節點之間有多條邊，權重會累加
   - 例如：用戶 A 回覆用戶 B 3 次，則邊 (A, B) 的權重為 3

**問題檢查：**
- ✅ 避免自回覆是正確的
- ✅ 權重累加邏輯正確
- ⚠️ **潛在問題**：如果用戶回覆自己的留言，會被跳過，但這可能是有意義的互動（例如補充說明）

### 階段 4：計算雙社群 Modularity（Q 值）

**公式：**
```
Q = (1/2m) × Σ [A_uv - (k_u × k_v)/(2m)] × δ(c_u, c_v)
```

**參數說明：**
- `m`：總邊權重（所有邊的權重總和）
- `A_uv`：邊 (u, v) 的實際權重（實際互動次數）
- `k_u, k_v`：節點 u 和 v 的度數（連接的邊權重總和）
- `δ(c_u, c_v)`：Kronecker Delta 函數
  - `= 1` 當 u 和 v 屬於同一社群（都是 POSITIVE 或都是 NEGATIVE）
  - `= 0` 當 u 和 v 屬於不同社群或包含 NEUTRAL/找不到標籤

**計算步驟：**

```python
# 步驟 1：計算所有節點的度數
node_degrees = {}
for node in graph.nodes():
    degree = sum(邊的權重 for 所有連接的邊)
    node_degrees[node] = degree

# 步驟 2：遍歷所有邊，計算每條邊對 Q 值的貢獻
q_sum = 0.0
for u, v, data in graph.edges(data=True):
    weight = data.get('weight', 1)  # 實際權重 A_uv
    
    # 計算 δ(c_u, c_v)
    if u 和 v 都是 POSITIVE 或都是 NEGATIVE:
        delta = 1.0
    else:
        delta = 0.0
    
    # 計算期望值
    k_u = node_degrees[u]
    k_v = node_degrees[v]
    expected = (k_u * k_v) / (2 * m)
    
    # 累加貢獻
    contribution = (weight - expected) * delta
    q_sum += contribution

# 步驟 3：正規化得到最終 Q 值
Q = q_sum / (2 * m)
```

**Q 值意義：**
- `Q > 0`：同立場用戶傾向彼此互動（分群明顯，同溫層效應）
- `Q ≈ 0`：互動接近隨機分布（沒有明顯分群）
- `Q < 0`：對立陣營反而常互嗆（POSITIVE 常與 NEGATIVE 互動）

**問題檢查：**
- ✅ 公式實現正確
- ✅ 只計算同社群邊的貢獻（δ = 1）是正確的
- ✅ NEUTRAL 和找不到標籤的用戶不參與計算（δ = 0）是合理的
- ⚠️ **潛在問題**：如果只有一個社群（例如只有 POSITIVE），Q 值會被設為 0，這是正確的處理
- ⚠️ **潛在問題**：如果 m = 0（沒有邊），Q 值會被設為 0，這是正確的處理

### 階段 5：統計分析與輸出

**統計指標：**

1. **社群分佈**
   - POSITIVE 節點數和佔比
   - NEGATIVE 節點數和佔比
   - NEUTRAL 節點數和佔比

2. **邊分佈**
   - POSITIVE 內部邊數和佔比
   - NEGATIVE 內部邊數和佔比
   - 跨社群邊數和佔比（POSITIVE ↔ NEGATIVE）
   - 含 NEUTRAL 的邊數和佔比

3. **矩陣密度**
   ```python
   matrix_density = 實際邊數 / 最大可能邊數
   max_possible_edges = n_nodes * (n_nodes - 1) / 2  # 完全圖的邊數
   ```

4. **過濾統計**
   - 總留言數、有效留言數
   - 總回覆數、有效回覆數
   - 總用戶數、有效用戶數
   - 過濾用戶數、過濾相似留言數
   - 平均發言數、標準差、過濾閾值

---

## Excel 輸出欄位說明

### 總覽分頁（所有立委的對比統計）

| 欄位名稱 | 計算方式 | 涵義 |
|---------|---------|------|
| **立委** | `result["legislator_name"]` | 立委名稱 |
| **Q值** | `result['modularity']` | Modularity 值（6位小數） |
| **總留言數** | `spam_stats["total_comments"]` | 過濾前的總留言數 |
| **有效留言數** | `spam_stats["valid_comments"]` | 過濾後的有效留言數 |
| **留言過濾率** | `(1 - valid_comments / total_comments) * 100%` | 被過濾的留言比例 |
| **總回覆數** | `spam_stats["total_replies"]` | 過濾前的總回覆數 |
| **有效回覆數** | `spam_stats["valid_replies"]` | 過濾後的有效回覆數 |
| **總用戶數** | `spam_stats["total_users"]` | 過濾前的總用戶數 |
| **有效用戶數** | `spam_stats["valid_users"]` | 過濾後的有效用戶數 |
| **過濾用戶數** | `spam_stats["filtered_users"]` | 被過濾的用戶數（機器人） |
| **過濾相似留言數** | `spam_stats["filtered_similar_comments"]` | 被過濾的相似留言數 |
| **平均發言數** | `spam_stats["mean_comments"]` | 用戶平均發言次數 |
| **標準差** | `spam_stats["std_comments"]` | 發言次數的標準差 |
| **過濾閾值** | `spam_stats["threshold"]` | 過濾閾值（平均值+3標準差） |
| **正面社群用戶數** | `result["positive_nodes"]` | POSITIVE 社群節點數 |
| **負面社群用戶數** | `result["negative_nodes"]` | NEGATIVE 社群節點數 |
| **總邊數m** | `result["total_weight_m"]` | 總邊權重（所有邊的權重總和） |

### 每個立委的分頁（詳細過濾資訊）

#### 1. 過濾前後對比

| 欄位名稱 | 計算方式 | 涵義 |
|---------|---------|------|
| **項目** | 固定值 | "總留言數"、"總回覆數"、"總用戶數"、"過濾用戶數"、"過濾相似留言數" |
| **過濾前** | `spam_stats[對應項目]` | 過濾前的數值 |
| **過濾後** | `spam_stats[對應項目]` 或 `0` | 過濾後的數值 |
| **差異** | `過濾前 - 過濾後` | 被過濾的數量 |

#### 2. 被過濾用戶列表

| 欄位名稱 | 計算方式 | 涵義 |
|---------|---------|------|
| **用戶名** | `filtered_users_details[i]["用戶名"]` | 被過濾的用戶名稱 |
| **發言次數** | `filtered_users_details[i]["發言次數"]` | 該用戶的發言次數 |
| **過濾原因** | `filtered_users_details[i]["過濾原因"]` | 過濾原因（例如："發言次數超過閾值（XX.XX）"） |
| **平均值** | `filtered_users_details[i]["平均值"]` | 所有用戶的平均發言數 |
| **標準差** | `filtered_users_details[i]["標準差"]` | 發言次數的標準差 |

#### 3. 被過濾留言列表

| 欄位名稱 | 計算方式 | 涵義 |
|---------|---------|------|
| **用戶名** | `filtered_comments_details[i]["用戶名"]` | 被過濾留言的用戶名稱 |
| **留言內容** | `filtered_comments_details[i]["留言內容"]` | 被過濾的留言內容 |
| **過濾原因** | `filtered_comments_details[i]["過濾原因"]` | 過濾原因（"機器人用戶" 或 "語義相似留言"） |
| **相似度** | `filtered_comments_details[i]["相似度"]` | 相似度分數（僅限相似留言，格式："0.XXX"） |
| **代表留言用戶** | `filtered_comments_details[i]["代表留言用戶"]` | 相似留言群組中保留的代表留言用戶 |
| **代表留言內容** | `filtered_comments_details[i]["代表留言內容"]` | 代表留言的內容（前100字） |
| **影片網址** | `filtered_comments_details[i]["影片網址"]` | 該留言所屬的影片網址 |

### CSV 輸出欄位（完整結果）

| 欄位名稱 | 計算方式 | 涵義 |
|---------|---------|------|
| **立委** | `result["legislator_name"]` | 立委名稱 |
| **Q值** | `result['modularity']` | Modularity 值（6位小數） |
| **總留言數** | `result["total_comments"]` | 過濾前的總留言數 |
| **有效留言數** | `result["valid_comments"]` | 過濾後的有效留言數 |
| **總回覆數** | `result["total_replies"]` | 過濾前的總回覆數 |
| **有效回覆數** | `result["valid_replies"]` | 過濾後的有效回覆數 |
| **總用戶數** | `result["total_users"]` | 過濾前的總用戶數 |
| **有效用戶數** | `result["valid_users"]` | 過濾後的有效用戶數 |
| **過濾用戶數** | `result["filtered_users"]` | 被過濾的用戶數 |
| **過濾相似留言數** | `result["filtered_similar_comments"]` | 被過濾的相似留言數 |
| **平均發言數** | `result["mean_comments"]` | 用戶平均發言次數（2位小數） |
| **標準差** | `result["std_comments"]` | 發言次數的標準差（2位小數） |
| **過濾閾值** | `result["threshold"]` | 過濾閾值（2位小數） |
| **正面社群用戶數** | `result["positive_nodes"]` | POSITIVE 社群節點數 |
| **負面社群用戶數** | `result["negative_nodes"]` | NEGATIVE 社群節點數 |
| **正面社群佔比** | `result["positive_ratio"]` | POSITIVE 節點佔比（百分比，1位小數） |
| **負面社群佔比** | `result["negative_ratio"]` | NEGATIVE 節點佔比（百分比，1位小數） |
| **總邊數m** | `result["total_weight_m"]` | 總邊權重（1位小數） |
| **POSITIVE內部邊數** | `edge_dist["positive_internal"]` | POSITIVE 社群內部邊的權重總和 |
| **NEGATIVE內部邊數** | `edge_dist["negative_internal"]` | NEGATIVE 社群內部邊的權重總和 |
| **跨社群邊數** | `edge_dist["cross_community"]` | POSITIVE ↔ NEGATIVE 跨社群邊的權重總和 |
| **POSITIVE內部邊佔比** | `result["positive_edge_ratio"]` | POSITIVE 內部邊佔比（百分比，1位小數） |
| **NEGATIVE內部邊佔比** | `result["negative_edge_ratio"]` | NEGATIVE 內部邊佔比（百分比，1位小數） |
| **跨社群邊佔比** | `result["cross_edge_ratio"]` | 跨社群邊佔比（百分比，1位小數） |
| **矩陣密度** | `result["matrix_density"]` | 矩陣密度（10位小數） |
| **情感分布** | `result["sentiment_distribution"]` | 情感分布字典（JSON 格式字串） |
| **影片數量** | `result["num_videos"]` | 分析的影片數量 |

---

## 邏輯驗證與潛在問題

### ✅ 正確的邏輯

1. **Modularity 計算公式**
   - 公式實現正確
   - 只計算同社群邊的貢獻（δ = 1）
   - 正規化處理正確

2. **過濾機制**
   - 機器人過濾使用統計方法（3 標準差）是合理的
   - 相似留言過濾使用語義相似度是合理的
   - 檢查相反立場關鍵詞避免過濾對立留言是正確的

3. **建圖邏輯**
   - 避免自回覆是正確的
   - 權重累加邏輯正確
   - 所有用戶都加入圖中是正確的

### ⚠️ 潛在問題與建議

#### 問題 1：標準差為 0 的情況

**問題描述：**
1. 如果只有一個用戶，標準差會被設為 0（代碼已正確處理）
2. 如果所有用戶的發言次數相同（例如都是 1 次），標準差也會為 0，導致閾值等於平均值，可能過濾掉正常用戶

**當前代碼處理：**
```python
std_comments = statistics.stdev(comment_counts) if len(comment_counts) > 1 else 0.0
threshold = mean_comments + 3 * std_comments
```
- ✅ 正確處理了只有一個用戶的情況
- ⚠️ 但沒有處理所有用戶發言次數相同的情況

**影響：**
- 小樣本數據可能被過度過濾
- 正常用戶可能被誤判為機器人
- 如果所有用戶都發言 1 次，閾值 = 1，不會過濾任何用戶（這是合理的）
- 但如果所有用戶都發言 2 次，閾值 = 2，也不會過濾任何用戶（這也是合理的）

**建議改進：**
```python
# 在 _detect_and_filter_spam 方法中
if std_comments == 0:
    # 如果標準差為 0，使用固定倍數（例如 5 倍平均值）
    # 但只有在平均值 > 0 時才應用
    if mean_comments > 0:
        threshold = mean_comments * 5
        logger.warning(f"標準差為 0，使用固定倍數閾值: {threshold:.2f}")
    else:
        threshold = 0  # 如果平均值為 0，不設置閾值
else:
    threshold = mean_comments + 3 * std_comments
```

#### 問題 2：相似度閾值固定為 0.85

**問題描述：**
相似度閾值 0.85 是固定的，可能不適用於所有情況。

**影響：**
- 可能過於嚴格（過濾掉太多正常留言）
- 可能過於寬鬆（保留太多相似留言）

**建議改進：**
```python
# 可以根據留言長度動態調整閾值
def get_similarity_threshold(comment_length: int) -> float:
    if comment_length < 10:
        return 0.90  # 短留言使用較高閾值
    elif comment_length < 50:
        return 0.85  # 中等長度使用標準閾值
    else:
        return 0.80  # 長留言使用較低閾值
```

#### 問題 3：批次計算相似度時記憶體使用

**問題描述：**
如果留言數量非常大（> 100,000），即使使用批次計算，記憶體使用仍然可能很高。

**影響：**
- 可能導致記憶體不足錯誤
- 計算時間可能很長

**建議改進：**
```python
# 可以進一步優化批次大小
BATCH_SIZE = min(1000, max(100, len(comments_with_info) // 100))
```

#### 問題 4：自回覆被跳過

**問題描述：**
如果用戶回覆自己的留言，會被跳過，但這可能是有意義的互動（例如補充說明）。

**影響：**
- 可能遺漏有意義的互動
- 但通常自回覆確實應該被過濾

**建議：**
- 當前邏輯是合理的，但可以考慮記錄自回覆的數量作為統計資訊

#### 問題 5：只有一個社群時 Q 值為 0

**問題描述：**
如果只有一個社群（例如只有 POSITIVE），Q 值會被設為 0，這是正確的處理，但可能無法反映社群的凝聚力。

**影響：**
- 無法區分「只有一個社群」和「沒有明顯分群」的情況
- 但這是 Modularity 公式的限制，不是實現問題

**建議：**
- 當前邏輯是正確的，但可以在輸出中明確標註「只有一個社群」

#### 問題 6：Excel 分頁名稱長度限制

**問題描述：**
Excel 分頁名稱限制為 31 字元，如果立委名稱過長會被截斷。

**影響：**
- 可能導致分頁名稱重複或難以識別

**建議改進：**
```python
# 當前代碼已經處理了這個問題
sheet_name = legislator_name[:31] if len(legislator_name) <= 31 else legislator_name[:28] + "..."
```

---

## 總結

### 邏輯正確性評估

**整體評估：✅ 邏輯正確**

1. **Modularity 計算**：✅ 公式實現正確，計算步驟清晰
2. **過濾機制**：✅ 統計方法和語義相似度檢測都是合理的
3. **建圖邏輯**：✅ 邊的建立和權重累加邏輯正確
4. **統計分析**：✅ 所有統計指標計算正確

### 建議改進

1. **處理標準差為 0 的情況**：使用固定倍數閾值
2. **動態調整相似度閾值**：根據留言長度調整
3. **優化批次計算**：根據數據量動態調整批次大小
4. **增加統計資訊**：記錄自回覆數量等額外資訊

### 文檔維護

此文檔應與代碼同步更新，當邏輯發生變化時，應及時更新文檔。

---

**文檔版本：** 1.0  
**最後更新：** 2025-01-XX  
**對應代碼版本：** `yt_modularity_full.py` (1784 行)

