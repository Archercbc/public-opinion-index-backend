# PTT 立委選區情感分析報告

對 36 位立委的 PTT 留言做地理分布 + 情感分析，產出視覺化地圖與報告。

---

## 1. 資料流總覽

```
[輸入]
  analytics/ptt/{立委}.json                          ← 已標情感的 PTT 留言（巢狀格式）

[參考檔（由 3 個生成腳本產出）]
  legislators_info/legislators_district.json        ← 立委 → 縣市 → 選區 → 鄉鎮
  legislators_info/台灣行政區列表.json                ← 鄉鎮質心 lat/lon
  legislators_info/admin_zh_en.json                 ← 中英對照（縣市 + 鄉鎮）
  legislators_info/twTown1982.geo.json              ← 鄉鎮 GeoJSON（自動下載）
  legislators_info/twCounty2010.geo.json            ← 縣市 GeoJSON（自動下載）

[輸出]
  analytics/outputs/ptt_district_report/
    ├── EN/                    （英文 + 標準字級）
    │   ├── {立委}_全台縣市分布.png
    │   └── {立委}_本命選區詳細.png
    ├── EN_LG/                 （英文 + 大字級 1.4×）
    ├── CN/                    （中文 + 標準字級）
    ├── CN_LG/                 （中文 + 大字級 1.4×）
    ├── {立委}_選區情感報告.png  （三合一：Top10 / Pie / Monthly）
    └── {立委}_指標.json         （JSON 指標）
```

---

## 2. 腳本一覽

| 腳本 | 用途 | 產物 |
|---|---|---|
| `gen_tw_admin_list.py` | 從 GeoJSON 算各鄉鎮質心 | `台灣行政區列表.json` |
| `gen_legislators_district.py` | 爬維基百科取得立委選區範圍 | `legislators_district.json` |
| `gen_admin_zh_en.py` | 解析交通部 PDF + pypinyin 產中英對照 | `admin_zh_en.json` |
| `ptt_district_sentiment_report.py` | **主程式**：產出地圖、報告、指標 | 同上輸出區 |

---

## 3. 使用方式

### 首次設定（依序跑 3 個 gen 腳本）

```powershell
cd C:\Users\User\Desktop\github\Legislative-recall-backend

# 1) 鄉鎮質心（會自動下載 g0v GeoJSON）
python -m analytics.modularit_eigenvactor.gen_tw_admin_list

# 2) 立委選區（爬維基百科，需網路；含 4 位手工 override）
python -m analytics.modularit_eigenvactor.gen_legislators_district

# 3) 中英對照表（需 pypinyin：pip install pypinyin）
python -m analytics.modularit_eigenvactor.gen_admin_zh_en
```

### 產出報告

```powershell
# 全部 36 位
python -m analytics.modularit_eigenvactor.ptt_district_sentiment_report --all

# 單一立委
python -m analytics.modularit_eigenvactor.ptt_district_sentiment_report --legislator 丁學忠

# 不畫地圖（只出三合一報告 + JSON）
python -m analytics.modularit_eigenvactor.ptt_district_sentiment_report --all --no-html-map
```

---

## 4. 視覺化設計

### 全台縣市分布圖（左半邊）
- **Layer-based**：縣市 polygon heatmap fill (`OrRd` cmap, gamma 0.55) → 邊界 → 標籤
- **本命縣市**：紅框紅字粗體 15pt，留在地理原位（醒目）
- **北部擠在一起的縣市**（臺北 / 新北 / 基隆 / 桃園 / 新竹市 / 新竹縣 / 嘉義市 / 連江縣 / 金門縣）：用 **leader line + offset** 拉開
- **Colorbar**：右側縱向色條
- **Metadata 副標**：`Total Commenters / Home County / 顏色說明`

### 本命選區詳細圖
- 同樣 Layer-based heatmap
- **本命選區內的鄉鎮**：紅邊 2.6pt + 紅字粗體
- 標籤從多行 `"行政區\n人數"` 改單行 `"行政區 人數"`，避免框互疊
- figsize 17×15 → 加大為 20×18

### 三合一報告
1. **Top 10 Districts by Discussion Volume**：橫條圖 + 紅黃漸層 + 數字標籤
2. **Home District vs Outside**：圓餅 + 綠灰配色 + 白邊楔形
3. **News-driven Discussion: Support vs Oppose by Month**：折線 + 填色面積

---

## 5. i18n 與字級

| 版本 | 語言 | 字級 |
|---|---|---|
| EN | 英文標題 + 英文行政區名 | 標準 |
| EN_LG | 英文 | 1.4× 大字 |
| CN | 中文標題 + 中文行政區名 | 標準 |
| CN_LG | 中文 | 1.4× 大字 |

**英文行政區名來源優先序**：
1. `_TOWN_EN_OVERRIDE`（hardcode 特殊字）：`Da'an District`、`Tamsui District` 等
2. 交通部高速公路局 PDF 對照表（259 個鄉鎮）
3. `pypinyin` 自動拼音（107 個 fallback）

---

## 6. 36 位立委選區處理

| 來源 | 數量 | 備註 |
|---|---|---|
| 維基百科爬蟲 | 32 位 | infobox.constituency → 選區頁面「選區範圍」 |
| 手工 override | 4 位 | `_MANUAL_OVERRIDES` in `gen_legislators_district.py` |

**手工 override：**
- 林德福：新北市第九選舉區（永和區）— 簡化只放永和，未含中和部分里
- 林思銘：新竹縣選舉區（全縣）
- 陳建仁：不分區（空 dict）— **無本命地圖產出**
- 高虹安：新竹市選舉區（全市）

---

## 7. 指標定義（`{立委}_指標.json`）

| 欄位 | 說明 |
|---|---|
| 留言者總人數 | 去重 PTT 留言者 |
| 選區內人數 | IP 行政區屬本命選區的留言者 |
| 選區外人數 | 其餘 |
| 選區集中度 | 選區內 / 總人數 |
| 選區內支持率 | 選區內 POSITIVE / (POS+NEG) |
| 選區外支持率 | 同上但選區外 |

**月度歸屬**：優先取「整合留言內容」開頭的 `[YYYY-MM-DD]`；fallback 對齊 raw legislator timestamp（labeled-only 模式不依賴）。

---

## 8. 已知問題 / 後續精修

| 問題 | 原因 | 影響 |
|---|---|---|
| 雲林縣第一選舉區多出「虎尾鎮」 | 維基資料本身錯誤 | 丁學忠選區內人數略高估 |
| 部分選區只能整區處理 | 維基沒寫清「中和區（部分里）」 | 林德福、桃園區某幾里精度不足 |
| 鄉鎮英譯 fallback 部分用 pypinyin | PDF 沒收錄某些較新行政區 | 與政府慣用譯名可能有差（如 Sanmin/Sanmin） |
| 部分鄉鎮 1982 年舊名 | g0v GeoJSON 是歷史版 | 質心位置仍對，但鄉鎮名稱用當前對照 |

---

## 9. labeled-only 模式

主腳本可從 `analytics/ptt/` 的 labeled JSON 直接合成 raw legislator records（不依賴 `backups/data/ptt/legislator/`）。

關鍵函式：`_synth_leg_records_from_labeled()` —— 從 `留言情感` 列拼出 raw 風格的 record（保留 `comment_author`、`post_id`、`ip城市`、`ip行政區`）。

```python
# run() 內邏輯
lab_rows = 載入留言情感列(lab_path)
if leg_path.is_file():
    leg_records = load_json(leg_path)        # 雙來源模式（如有 raw 檔）
else:
    leg_records = _synth_leg_records_from_labeled(lab_rows)  # labeled-only
```

---

## 10. 依賴

```
matplotlib
pdfplumber       # PDF 解析（gen_admin_zh_en）
pypinyin         # 中文 → 拼音 fallback
```

均已在 requirements 內或可 pip install。

---

## 11. 檔案位置

```
analytics/modularit_eigenvactor/
├── ptt_district_sentiment_report.py    # 主程式
├── gen_tw_admin_list.py                # 鄉鎮質心
├── gen_legislators_district.py         # 立委選區爬蟲
├── gen_admin_zh_en.py                  # 中英對照
└── PTT_DISTRICT_REPORT.md              # 本文檔

legislators_info/
├── legislators_district.json           # 立委選區（36 位）
├── 台灣行政區列表.json                  # 鄉鎮質心（377 個）
├── admin_zh_en.json                    # 中英對照
├── admin_zh_en.pdf                     # 交通部官方對照表（98.6.1 版）
├── twTown1982.geo.json                 # 鄉鎮 GeoJSON
└── twCounty2010.geo.json               # 縣市 GeoJSON
```

---

## 12. 變更歷程（本次 session）

1. **改主腳本為 labeled-only 模式**：原本同時要 `backups/data/ptt/legislator/{立委}.json` + `labeled/ptt/{立委}.json`，現在只需 `analytics/ptt/{立委}.json`
2. **新增 3 個生成腳本**：質心、選區、中英對照
3. **三合一報告改英文**：title / xlabel / legend 全英文 (Home District / Discussion Volume / Support / Oppose / News-driven Discussion)
4. **地圖 Layer-based + Heatmap**：背景 fill + 邊界 + 標籤分層
5. **拆兩張獨立 PNG**：原本左右並排，改成全台 + 本命選區各一張
6. **加 colorbar + metadata 副標**
7. **本命選區詳細圖加大 figsize**（13×12 → 20×18）+ 標籤縮 padding
8. **4 個資料夾分裝**：CN / CN_LG / EN / EN_LG
9. **行政區英譯**：採用交通部高速公路局 PDF 官方對照表（259 個 + 107 個 pypinyin fallback）
10. **北部縣市 leader line 偏移**：臺北 / 新北 / 基隆 / 桃園 / 新竹市 / 新竹縣 / 嘉義市 / 連江 / 金門 不再擠在一起
11. **本命縣市留原位**（紅框醒目，不偏移）

---

## 13. 抽查結果（截至 2026-05-02）

| 立委 | 留言者 | 選區內 | 內支持率 | 外支持率 |
|---|---:|---:|---:|---:|
| 丁學忠 | 38 | 1 | n/a | 26.3% |
| 傅崐萁 | 8,663 | 53 | 33.9% | 27.1% |
| 徐巧芯 | 8,818 | 24 | n/a | 32.1% |
| 高虹安 | 7,080 | 363 | 34.2% | 33.9% |
| 林沛祥 | 423 | 0 | n/a | 32.6% |

完整檔：`analytics/outputs/ptt_district_report/{立委}_指標.json`
