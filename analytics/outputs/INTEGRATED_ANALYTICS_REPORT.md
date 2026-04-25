# 分析輸出整合說明

本文件整合以下輸出，建議先看總結，再分平台細看：

- `backend/analytics/outputs/modularity/fb_modularity_results.xlsx`
- `backend/analytics/outputs/modularity/ptt_modularity_results.xlsx`
- `backend/analytics/outputs/modularity/yt_modularity_results.xlsx`
- `backend/analytics/outputs/modularity/README_FB_Modularity.md`
- `backend/analytics/outputs/modularity/README_PTT_Modularity.md`
- `backend/analytics/outputs/modularity/README_YT_Modularity.md`
- `backend/analytics/outputs/legislator_monthly_charts/`
- `backend/analytics/outputs/ptt_district_report/`

## 一、整體總結（先看）

- 這批輸出分三層：**結構分群（modularity）**、**月度趨勢（monthly charts）**、**地理分布（ptt district）**。
- 閱讀順序建議：先看 `modularity` 的 Q 值與群組結構，再看 `monthly charts` 的時間軸，最後用 `ptt_district_report` 對照地理分布。
- 若同一立委在 modularity 顯示高分化，但 monthly 走勢平緩，通常代表「互動圈層對立」大於「短期事件波動」。

## 二、Modularity（跨平台對照）

### 1) PTT

- 說明檔：`backend/analytics/outputs/modularity/README_PTT_Modularity.md`
- 執行時間：2026-04-04 16:53:53
- 分析立委：36 位
- 原始留言筆數：159,704
- 有效節點（用戶）數：66,968
- 有效邊（互動對）數：131,806
- 結果表（摘要表）列數：36（每立委一列）

### 2) YT

- 說明檔：`backend/analytics/outputs/modularity/README_YT_Modularity.md`
- 執行時間：2026-04-13 12:00:26
- 分析立委：38 位
- 有效節點（用戶）數：470,515
- 有效邊（互動對）數：793,433
- 無回覆主留言串（未建邊）：957,047
- 結果表（摘要表）列數：38（每立委一列）

### 3) FB

- 說明檔：`backend/analytics/outputs/modularity/README_FB_Modularity.md`
- 執行時間：2026-04-11 16:06:42
- 分析立委：33 位
- 原始留言筆數：1,344,931
- 有效節點（用戶）數：435,914
- 有效邊（互動對）數：469,336
- 結果表（摘要表）列數：33（每立委一列）

### 4) 跨平台解讀重點

- PTT：互動密度較集中、帳號互動圖較明確，適合看陣營對立與群內碎裂。
- YT：節點量與邊量最大，常見大量主留言未形成回覆網，需搭配 README 的建邊規則解讀。
- FB：含立委節點互動，對「直接回覆立委」行為敏感，適合看候選人/立委帳號中心性。

## 三、月度趨勢圖（`legislator_monthly_charts`）

- 目錄：`backend/analytics/outputs/legislator_monthly_charts/`
- 每位立委輸出一張 `*_platform_monthly_v2.png`
- X 軸已統一為月點（每月一點）；若使用預設參數，固定為 `2025-01` 到 `2025-08` 共 8 點。
- 事件線來源：`backend/legislators_info/2025大罷免.xlsx`
  - `共同事件` 分頁：共同事件
  - 立委姓名分頁：該立委個人事件
- 建議對照方式：
  - 先看三平台支持占比是否同向；
  - 再對照事件線（共同/個人）是否造成轉折；
  - 最後回頭用 modularity 判斷該轉折是否伴隨社群重組。

## 四、PTT 地理分布（`ptt_district_report`）

- 目錄：`backend/analytics/outputs/ptt_district_report/`
- 主要輸出：
  - `*_選區情感報告.png`
  - `*_ptt_users_map.png`（單一 PNG 左右雙圖）
  - `*_指標.json`

### 地圖輸出規格（目前版）

- 左圖：台灣縣市黑白邊界、全縣市名稱，並標示縣市留言人數。
- 右圖：本命縣市所有行政區邊界，正式選區行政區以不同顏色/線條高亮。
- 右圖標註：
  - 行政區名稱（全顯示）
  - 有資料行政區的人數標記（疊加）
- 行政區座標來源：
  - 優先：`backend/legislators_info/台灣行政區列表.json`
  - fallback：`backend/legislators_info/tw_town_centroids.json`
- 立委正式選區來源：`backend/legislators_info/legislators_district.json`

## 五、如何做「先總結再分平台」

1. **先總結**  
   先列每位立委在三平台的整體對立度 Q、月度趨勢是否有同步轉折、地理分布是否集中本命選區。

2. **再分平台細說**  
   - PTT：重視同溫層與跨陣營互動結構（modularity）+ 本命選區行政區細分布。  
   - YT：重視高流量下的分群碎裂與事件月轉折。  
   - FB：重視直接回覆立委的互動強度與社群對立差異。

3. **最後交叉驗證**  
   以 `monthly charts` 的事件月份為時間主軸，回查 `modularity` 的群組結構與 `ptt_district_report` 的地理集中度，形成「時間 × 結構 × 地理」三向證據。

## 六、維護建議

- 每次重跑前固定時間區間（例如 `2025-01~2025-08`），確保跨批次可比。
- 事件 Excel 維持分頁命名規則（`共同事件` + 立委姓名）。
- 若新增立委或行政區，優先更新 `legislators_district.json` 與 `台灣行政區列表.json`。
