# 網路指標（Network Metrics）計算流程說明

## 📋 整體流程

```
邊列表 CSV → 建立有向圖 → 計算指標 → 輸出 Excel/CSV
```

---

## 🔄 詳細流程步驟

### 步驟 1：讀取邊列表 CSV

**輸入文件**：`outputs/edge_lists/{platform}_edge_list.csv`

**格式**：
```csv
legislator,source_user,target_user,sentiment,weight
丁學忠,user1,丁學忠,POSITIVE,1.0
丁學忠,user2,user1,NEGATIVE,1.0
丁學忠,user3,丁學忠,NEUTRAL,1.0
```

**說明**：
- `legislator`：立委名稱
- `source_user`：來源用戶（回覆者或主留言者）
- `target_user`：目標用戶（被回覆者或立委）
- `sentiment`：情感標籤（POSITIVE/NEGATIVE/NEUTRAL/unknown）
- `weight`：邊權重（固定為 1.0，表示互動次數）

---

### 步驟 2：建立有向圖（DiGraph）

**使用 NetworkX 建立有向圖**

**處理邏輯**：
1. 遍歷所有邊，累積權重（如果同一對節點有多條邊，權重會累加）
2. 添加邊到圖中：`G.add_edge(source_user, target_user, weight=累積權重)`

**範例**：
```
邊列表：
  user1 → 丁學忠 (weight=1.0)
  user2 → user1 (weight=1.0)
  user1 → 丁學忠 (weight=1.0)  # 重複邊

建立圖後：
  user1 → 丁學忠 (weight=2.0)  # 權重累加
  user2 → user1 (weight=1.0)
```

---

### 步驟 3：計算各項指標

#### 3.1 未加權入度（in_degree）

**計算方式**：
```python
in_degree = G.in_degree(node)
```

**意義**：有多少「個不同的人」回覆你

**範例**：
- 如果 `user1` 被 `user2`、`user3`、`user4` 回覆
- 則 `user1` 的 `in_degree = 3`

**實際數據範例**（丁學忠）：
```
丁學忠: in_degree = 11080
```
表示有 11,080 個不同的用戶回覆了丁學忠。

---

#### 3.2 未加權出度（out_degree）

**計算方式**：
```python
out_degree = G.out_degree(node)
```

**意義**：你回覆了多少「個不同的人」

**範例**：
- 如果 `user1` 回覆了 `user2`、`user3`、`丁學忠`
- 則 `user1` 的 `out_degree = 3`

**實際數據範例**（丁學忠）：
```
丁學忠: out_degree = 0
```
表示丁學忠沒有回覆任何人（因為他是被回覆的對象）。

---

#### 3.3 加權入度（in_degree_weighted）

**計算方式**：
```python
in_degree_weighted = sum(data.get('weight', 1.0) 
                         for _, _, data in G.in_edges(node, data=True))
```

**意義**：你被回覆的「總次數」（考慮權重）

**範例**：
- `user1` 被 `user2` 回覆 1 次（weight=1.0）
- `user1` 被 `user3` 回覆 2 次（weight=2.0）
- 則 `user1` 的 `in_degree_weighted = 1.0 + 2.0 = 3.0`

**實際數據範例**（丁學忠）：
```
丁學忠: in_degree_weighted = 18936.0
```
表示丁學忠總共被回覆了 18,936 次（有些用戶可能回覆多次）。

**與未加權入度的關係**：
- `in_degree = 11080`：有 11,080 個不同的用戶回覆
- `in_degree_weighted = 18936.0`：總共被回覆 18,936 次
- 平均每個用戶回覆了 `18936 / 11080 ≈ 1.71` 次

---

#### 3.4 加權出度（out_degree_weighted）

**計算方式**：
```python
out_degree_weighted = sum(data.get('weight', 1.0) 
                          for _, _, data in G.out_edges(node, data=True))
```

**意義**：你回覆別人的「總次數」（考慮權重）

**範例**：
- `user1` 回覆了 `user2` 3 次（weight=3.0）
- `user1` 回覆了 `user3` 2 次（weight=2.0）
- 則 `user1` 的 `out_degree_weighted = 3.0 + 2.0 = 5.0`

**實際數據範例**（丁學忠）：
```
丁學忠: out_degree_weighted = 0.0
```
表示丁學忠沒有回覆任何人。

---

#### 3.5 其他中心性指標

**Eigenvector Centrality（特徵向量中心性）**：
- `eigenvector_in`：入向特徵向量中心性（如果「重要的人」指向你，你更重要）
- `eigenvector_out`：出向特徵向量中心性（如果你指向「重要的人」，你更重要）

**PageRank**：
- 整體重要性指標（類似 Google 的網頁排名）

**Betweenness Centrality（中介中心性）**：
- 衡量節點作為「橋樑」的重要性（有多少最短路徑經過你）

---

### 步驟 4：按立委分組處理

**處理邏輯**：
1. 從邊列表 DataFrame 中按 `legislator` 欄位分組
2. 對每個立委：
   - 篩選該立委的邊
   - 建立該立委的獨立圖
   - 計算該立委網路中所有節點的指標
   - 保存為個別 CSV：`{立委}_network_metrics.csv`

**範例**：
```
邊列表包含：
  - 丁學忠的邊：user1→丁學忠, user2→user1, ...
  - 徐巧芯的邊：user3→徐巧芯, user4→user3, ...

處理後：
  - 丁學忠_network_metrics.csv：只包含丁學忠網路中的節點
  - 徐巧芯_network_metrics.csv：只包含徐巧芯網路中的節點
```

---

### 步驟 5：輸出文件

#### 5.1 個別立委 CSV

**路徑**：`outputs/network_metrics/network_metrics_output/{立委}_network_metrics.csv`

**格式**：
```csv
node,in_degree,out_degree,in_degree_weighted,out_degree_weighted,eigenvector_in,eigenvector_out,pagerank,betweenness,legislator
丁學忠,11080,0,18936.0,0.0,0.9042,6.28e-11,0.4286,0.0,丁學忠
@user1,2,3,2.0,3.0,6.34e-06,9.12e-08,9.76e-05,1.10e-07,丁學忠
```

**說明**：
- 每個立委一個 CSV 文件
- 包含該立委網路中所有節點的指標

---

#### 5.2 合併 CSV

**路徑**：`outputs/network_metrics/network_metrics_output/all_legislators_network_metrics.csv`

**格式**：與個別 CSV 相同，但包含所有立委的數據

**說明**：
- 所有立委的數據合併在一個文件中
- 可以通過 `legislator` 欄位篩選特定立委

---

#### 5.3 Excel 文件（多工作表）

**路徑**：`outputs/network_metrics/{platform}_network_metrics_output.xlsx`

**結構**：
- **總覽**工作表：所有立委的統計摘要
  ```
  立委,節點數,邊數,總權重
  丁學忠,12087,18936,18936.0
  徐巧芯,8523,12456,12456.0
  ```

- **各立委**工作表：每個立委的詳細指標
  - 工作表名稱：立委名稱（如「丁學忠」、「徐巧芯」）
  - 內容：與個別 CSV 相同

---

## 📊 實際計算範例

### 範例：丁學忠的網路指標

**邊列表範例**：
```csv
legislator,source_user,target_user,sentiment,weight
丁學忠,user1,丁學忠,POSITIVE,1.0
丁學忠,user2,丁學忠,NEGATIVE,1.0
丁學忠,user3,user1,POSITIVE,1.0
丁學忠,user4,user1,NEGATIVE,1.0
丁學忠,user1,丁學忠,POSITIVE,1.0  # 重複邊（user1 又回覆了一次）
```

**建立圖後**：
```
節點：丁學忠, user1, user2, user3, user4
邊：
  user1 → 丁學忠 (weight=2.0)  # 權重累加
  user2 → 丁學忠 (weight=1.0)
  user3 → user1 (weight=1.0)
  user4 → user1 (weight=1.0)
```

**計算結果**：

| node | in_degree | out_degree | in_degree_weighted | out_degree_weighted |
|------|-----------|------------|-------------------|---------------------|
| 丁學忠 | 2 | 0 | 3.0 | 0.0 |
| user1 | 2 | 1 | 2.0 | 2.0 |
| user2 | 0 | 1 | 0.0 | 1.0 |
| user3 | 0 | 1 | 0.0 | 1.0 |
| user4 | 0 | 1 | 0.0 | 1.0 |

**解釋**：
- **丁學忠**：
  - `in_degree = 2`：有 2 個不同的用戶（user1, user2）回覆他
  - `in_degree_weighted = 3.0`：總共被回覆 3 次（user1 回覆 2 次，user2 回覆 1 次）
  
- **user1**：
  - `in_degree = 2`：有 2 個不同的用戶（user3, user4）回覆他
  - `out_degree = 1`：回覆了 1 個人（丁學忠）
  - `out_degree_weighted = 2.0`：總共回覆了 2 次（都是回覆丁學忠）

---

## 🔍 指標對比說明

### 未加權 vs 加權

| 指標 | 未加權 | 加權 |
|------|--------|------|
| **入度** | 有多少「個不同的人」回覆你 | 你被回覆的「總次數」 |
| **出度** | 你回覆了多少「個不同的人」 | 你回覆別人的「總次數」 |

**範例**：
- 如果 `user1` 被 `user2` 回覆了 5 次
- `in_degree = 1`（只有 1 個人回覆）
- `in_degree_weighted = 5.0`（總共被回覆 5 次）

---

## 📁 輸出文件結構

```
outputs/network_metrics/
├── {platform}_network_metrics_output.xlsx  # Excel（多工作表）
└── network_metrics_output/
    ├── all_legislators_network_metrics.csv   # 所有立委合併
    ├── 丁學忠_network_metrics.csv
    ├── 徐巧芯_network_metrics.csv
    └── ...（其他立委）
```

---

## 🚀 使用方式

```bash
# 從項目根目錄執行

# YouTube 網路指標
python backend/analytics/scripts/network_metrics_calculator.py --platform youtube --mode by_legislator

# Threads 網路指標
python backend/analytics/scripts/network_metrics_calculator.py --platform threads --mode by_legislator
```

**前置條件**：
- 需要先有邊列表 CSV 文件（由 `edge_list_generator.py` 生成）

---

## ⚙️ 技術細節

### 圖的建立

1. **累積權重**：如果同一對節點有多條邊，權重會累加
2. **有向圖**：邊有方向（`source_user → target_user`）
3. **節點**：所有出現在邊列表中的用戶和立委

### 指標計算

1. **基本指標**（in/out degree）：直接從圖的結構計算
2. **中心性指標**（eigenvector, pagerank, betweenness）：使用 NetworkX 的算法
3. **情感標籤**：從邊列表中提取（取第一個出現的情感標籤）

---

## 📝 注意事項

1. **邊列表格式**：必須包含 `legislator, source_user, target_user, sentiment, weight` 欄位
2. **權重累積**：同一對節點的多條邊會自動累積權重
3. **按立委分組**：每個立委的網路是獨立的，不會跨立委計算
4. **中心性計算**：對於大型網路可能需要較長時間

---

**最後更新**：2025-01-23

