# Event_Stats.xlsx 驗證報告

執行時間：2026-05-04

## 執行摘要

成功將寬格式資料表轉換成長格式（Long Format），適合用於回歸分析。

## 資料結構

### EventComparison Sheet（主資料表）

- **總列數**：172 列
- **總欄位數**：15 欄
- **資料結構**：每列 = 立委 × 月份 × 平台

#### 欄位清單

1. `event_id` - 事件ID（E001-E086）
2. `legislator` - 立委姓名
3. `month` - 月份（YYYY-MM）
4. `event_type` - 事件類型（個人事件/共同事件/個人+共同）
5. `event_name` - 事件名稱
6. `platform` - 平台（PTT/YT）
7. `total_comments` - 總留言數
8. `support` - 正面留言數
9. `oppose` - 負面留言數
10. `negative_ratio` - 負面比例
11. `positive_ratio` - 正面比例
12. `total_users` - 參與用戶數
13. `focus_ratio` - 新聞比例（僅 PTT）
14. `threads` - 討論串數（僅 PTT）
15. `videos` - 影片數（僅 YT）

#### 平台分布

- PTT：86 列
- YT：86 列
- **總計**：172 列（每個事件月有 PTT + YT 兩列）

### Data Quality Report Sheet（資料品質檢查）

| 檢查項目 | 通過率 | 問題數 | 說明 |
|---------|--------|--------|------|
| 平台完整性 | 100.0% | 0 | 所有立委×月份都有完整的 PTT 和 YT 資料 |
| negative_ratio 範圍檢查 [0,1] | 100.0% | 0 | 所有 negative_ratio 都在正常範圍內 |
| total_comments > 0 | 70.9% | 50 | 有 50 筆資料沒有留言（正常，某些月份無討論） |
| total_users > 0 | 70.9% | 50 | 有 50 筆資料沒有參與用戶 |
| 平台負面率差異 | — | 35 | 平均差異：0.377；35 個月份差異 > 0.15（立場分裂） |
| 月份連續性 | 0.0% | 38 | 38 位立委月份不完整（正常，並非所有立委都有 8 個月資料） |

## 統計摘要

- **立委總數**：38 位
- **事件月總數**：86 個（立委×月份組合）
- **有資料列數**：122 列（total_comments > 0）
- **無資料列數**：50 列（某些立委在某些月份無討論）

## 範例資料（丁學忠）

| event_id | legislator | month | event_name | platform | total_comments | negative_ratio |
|----------|-----------|-------|-----------|----------|----------------|----------------|
| E001 | 丁學忠 | 2025-01 | Black-clad intimidation controversy | PTT | 0 | — |
| E001 | 丁學忠 | 2025-01 | Black-clad intimidation controversy | YT | 139 | 0.633 |
| E002 | 丁學忠 | 2025-05 | Supplemental signatures approved | PTT | 0 | — |
| E002 | 丁學忠 | 2025-05 | Supplemental signatures approved | YT | 1478 | 0.629 |

## 關鍵發現

1. **平台完整性**：所有事件月都有 PTT 和 YT 兩筆資料，資料結構完整
2. **平台差異顯著**：平均負面率差異達 0.377，35 個月份（40.7%）差異超過 0.15，顯示 PTT 和 YT 的情緒表現有明顯差異
3. **資料覆蓋率**：70.9% 的資料有實際留言，29.1% 的資料為零留言（主要是 PTT 平台）
4. **適合回歸分析**：資料格式符合統計分析需求，每列代表一個觀測值

## 下一步建議

1. 使用 `platform` 作為虛擬變數（PTT=0, YT=1）
2. 使用 `negative_ratio` 作為依變數
3. 考慮加入立委固定效應（legislator fixed effects）
4. 可以過濾掉 `total_comments = 0` 的資料列，專注於有實際討論的月份

## 檔案位置

```
backend/analytics/outputs/Event_Stats.xlsx
```

## 執行命令

```bash
cd backend
python -m analytics.event_stats_workbook --since 2025-01 --until 2025-08
```
