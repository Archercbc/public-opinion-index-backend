# 政治立場分析架構 v3 精修版

**文件日期**：2026-02-09  
**對應程式**：`backend/analytics/scripts/ai_model_benchmark_test.py`（Agentic Pipeline）

---

## 1. 核心設計理念

### 1.1 知識獲取與判定解耦 (Decoupling Knowledge & Judgment)

傳統架構中，單一模型同時負擔「識人」（誰是敵方、誰是我方）與「判斷」（留言對目標的立場），容易過載且易受知識截止點影響。

本架構將職責拆分：

- **Agent A / B / Search**：專注於「將不認識的詞對齊到陣營」——只負責產出「誰是誰、屬於哪一方」的事實清單。
- **Agent C**：專注於「執行政治利害運算」——僅依據 B 給出的事實與留言語意，產出 POSITIVE / NEGATIVE / NEUTRAL，不做開放式常識推論。

因此，模型不再同時猜「火星人是誰」與「這句話算支持還是攻擊」；先由 RAG + 搜尋補齊知識，再由 C 做純粹的利害分析。

### 1.2 動態知識邊界 (Dynamic Knowledge Frontier)

解決 LLM 知識截止點與領域黑話問題。面對突發政治事件（如 NET 案、火星人、新綽號），系統具備透過 **Search Agent（Gemini 聯網）** 自主擴充 RAG 的能力：當 B 查無資料且 A 有提取實體時，自動進入搜尋分支，並可選擇將結果寫回 Golden RAG，供後續留言使用。

### 1.3 多層次糾錯閉環 (Multi-layer Feedback Loop)

- **Agent D（技術審核）**：確保 C 的判定與 B 的事實「自我一致」；若事實說「某人是敵方」但 C 判「支持某人 = POSITIVE」，則標記低信心並觸發 E。
- **Agent E（語義審核）**：確保語境正確——反串、同情語氣（辛苦了/加油）是否被誤判。低信心時由 E 介入，並將修正意見回傳給 C 重跑一輪。

兩道關卡目標是將正確率由約 54% 提升至 85% 以上。

---

## 2. Agent 分工與邏輯流程

| Agent | 角色名稱 | 功能摘要 |
|-------|----------|----------|
| **A** | The Spotter（實體與事件提取器） | 只提取「高資訊密度」詞彙（黑話、代號、數字編號、事件名）；基礎簡單留言（如「徐巧芯下台」）不提取。 |
| **B** | The Hybrid Retriever（知識檢索與路由） | 以 A 的清單查 Golden RAG；有定義 → 直接給 C；查無資料且 A 有實體 → 觸發 Search Agent 聯網補齊。 |
| **Search** | （Gemini 聯網） | 對未知詞呼叫 Gemini 內建 google_search_retrieval，提煉為【字典】條目，可寫回 RAG。 |
| **C** | The Strategist（影響力分析大腦） | 政治利害分析：留言貶損/支持誰？該對象是目標的盟友還是敵人？削弱敵人 = POSITIVE，削弱我方 = NEGATIVE。 |
| **D** | The Auditor（邏輯一致性稽核） | 三項 1–5 分：事實對標、語氣正確度、邏輯合理性；confidence = 總分/15；&lt; 0.7 觸發 E。 |
| **E** | The Red Teamer（反對黨質檢員） | 低信心時介入：檢查反串、同情語氣是否誤判，回傳 has_error 與 feedback，由 C 重跑。 |

---

## 3. 路由邏輯 (LangGraph)

```
extractor → retriever → [Router]
                           ├─ (有 facts) → judge
                           └─ (查無資料 且 有 entities) → search_agent → judge
judge → evaluator(D) → [Router]
                         ├─ confidence ≥ 0.7 → END
                         └─ confidence < 0.7 → critic(E) → [Router]
                                                  ├─ has_error → judge（閉環）
                                                  └─ 否 → END
```

- **Retriever 後**：若 `state["entities"]` 非空且（`local_rag_empty` 或 facts 含「查無」「查無資料」「無背景」）→ `search_agent`，否則 → `judge`。
- **Evaluator 後**：若 `confidence < CONFIDENCE_THRESHOLD`（預設 0.7）→ `critic`，否則 → END。
- **Critic 後**：若 `has_error` → `judge`（帶 critic_feedback），否則 → END。

---

## 4. 信心度動態化（Agent D 評分制）

原先信心度常固定為 0.5，因模型缺乏明確評價指標。Agent D 改為**評分制**：

| 指標 | 說明 | 分數 |
|------|------|------|
| 事實對標 | C 是否正確使用 B 提供的陣營資訊？ | 1–5 |
| 語氣正確度 | 是否識別出辛苦了/加油等同情詞或反諷？ | 1–5 |
| 邏輯合理性 | 政治利害結論是否符合常理？ | 1–5 |

**計算方式**：`confidence = (score_fact + score_tone + score_logic) / 15`，產出 0.2、0.53、0.86 等動態值。若 D 發現嚴重矛盾（如 B 說敵方、C 判支持為 POSITIVE），可給出接近 0.1 的信心度，強制觸發 E 修正。

---

## 5. 實作要點（對應程式）

- **Agent A**：Prompt 明確定義「只提取高資訊密度詞」「基礎簡單留言 entities 留空」；輸出含 `entities`、`detect_vibe`、可選 `is_simple`。
- **Agent C**：Prompt 改為「政治利害分析」三步驟（貶損誰、盟友/敵人、結論），不再強調 1×(-1) 數學式；輸出含 `identified_target`、`ally_or_foe`、`sentiment`、`reasoning`。
- **Agent D**：新增節點 `evaluator`；Prompt 要求三項 1–5 分與 `confidence = 總分/15`；解析 `score_fact` / `score_tone` / `score_logic` 或直接解析 `confidence`。
- **門檻**：`CONFIDENCE_THRESHOLD = 0.7`（可調），低於則進入 E。
- **Retriever 路由**：facts 字串含「查無資料」時與「查無」「無背景」同等處理，觸發 Search Agent。
- **SimpleKeywordRetriever**：在向量搜尋前，以 Golden RAG 的關鍵字清單對「留言 + 實體」做 string.contains 掃描；任一關鍵字出現在內文即帶入該條定義。可彌補 Agent A 未抽出黑話（如「萊爾」）時仍能對應到賴清德（敵方）。
- **RAG 關鍵字與萊爾**：`seed_golden_rag_knowledge.py` 已定義 `keywords=["賴皮","賴皮寮","賴皮獸","清德宗","賴功德","萊爾校長","賴皮卡丘","萊爾"]` → 賴清德(敵方)。ChromaDB 以 `metadata.keyword` 精確匹配；加上 SimpleKeywordRetriever 後，只要留言或實體字串**包含**「萊爾」即會帶入該條，無需依賴 A 精準抽出「萊爾」。
- **Agent C 語境優先權**：層級一（反語偵測：好同志、真德政、天才 → 動作取反）→ 層級二（對象是誰）→ 層級三（損益）。輸出前「標籤轉換器」自省：這句話雖髒，但若在幫我方罵對手 → 必判 POSITIVE。

---

## 6. 從代數法到損益法的演進 (V1 → V2)

- **V1 (Algebraic Logic)**：以數學式模擬政治（陣營值 × 動作值 = 立場），要求模型輸出 `math: "-1*-1=1"` 等。實務上模型易受「NEGATIVE」「罵」等情緒詞干擾，在算術步驟出錯或輸出被截斷。
- **V2 (Strategic Impact)**：改問「這句話如果擴散，對【目標】是好事還是壞事？」——純政治損益分析，不出現 1/-1/math。  
  - 語言本能優先：LLM 擅長語意與利害推理，不擅長符號運算。  
  - 同情語境更自然：直接敘述「同情我方受害者 = 對我方有利 = POSITIVE」，無需「若語氣為同情則動作值反轉」的規則。  
  - 減輕「罵人即負向」的直覺：模型聚焦「對誰有利」而非「是否在罵人」，有利於「罵敵方 → 削弱對手 → POSITIVE」的穩定判定。  

重跑錯誤案例時可使用 `error_rerun.py`（損益法流程），與主線 `ai_model_benchmark_test.py` 的 Agent C 提示詞可逐步對齊為同一套損益表述。

---

## 7. 預期效果與下一步

- **正確率**：藉由知識與判定解耦、動態知識邊界、D/E 雙重稽核，從約 54% 提升至 85% 以上（依測試集與閾值而定）。
- **可解釋性**：thought_parts 記錄 [A]Spotter、[B]RAG、[B]Search、[C]標籤、[D]conf、[E]Err，便於追蹤與除錯。
- **建議**：可針對 D 的評分項做 A/B 測試或權重調整（例如事實對標權重提高），並將 Search Agent 寫回 RAG 的條目做版本管理或人工抽檢。
- **錯誤重跑**：`error_rerun.py`（損益法、高強度立場鎖定；支援 --full、--merge、--clean）。
