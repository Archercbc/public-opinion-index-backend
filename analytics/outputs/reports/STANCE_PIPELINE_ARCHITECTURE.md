# 台灣政治立場分析實驗室：基於 LangGraph 之自主進化代理人架構說明書
## 1. 核心問題背景 (Problem Statement)
在台灣政治語境下，傳統的情感分析 (Sentiment Analysis) 往往失效（本研究先前測試正確率約為 59%），主因有二：
政治黑話與諧音詞 (Slang & Nicknames)：如「900」、「吳需要」、「賴皮獸」，模型若不具備即時背景知識，會將其視為普通名詞或數字。
立場與情緒的悖論 (The Logic Flip)：傳統模型看到「垃圾」、「討厭」會判定為負向，但在政治攻防中，「辱罵敵方」應視為對「我方」的正面支持（敵人的敵人就是朋友）。
## 2. 系統架構圖 (System Architecture)

https://mermaid.live/edit#pako:eNpVkltrGkEYhv_KMFctmNRDXDd7UfCE9KpQe1X1YslOVNBd2e5CW1fQNCEWbdZSlNpKjIkm1sZoYg5SbP0zzh6u-he6ByXJXAwzw_O-3zvfTB5ucQyCFEzydC4FXofiLDDGCzYnCjF80MZnFbXe1PrFBFhbew78MX8SsQLwU0AbHCq7siLXsNzAXzsJW-i3sEDexgIUUNs9bfhNGRyr18e42S_YmD0HTFhSWue4NQav_BGAv_xZTIcSCC7LBCmg78jabITLXaVxh7tn2t5p4pG43VN3O9pkX2k0JRCNRRHNb6WAJTcylkbq7ZVSa-FxJfGwctQSR1A2zaZXlFxT9z5JZo7YkwiXYRBrZdL2B7hS105a-KL6dGlinpv3DD70DFpHoWX0EAUW8w6ef8S_T7Wf9cVsvNSGLCy8xMJGhyZ_9epImwyMJt030p7DVk5culGm57g8tpth0oMueAaw_Hkxvfo3q-LZHS7f4h-Heq-ymF8owxNplc120Ivf9dKBctTRG5cSeCkK5vMqraJ6s6P-quCja6XfVC-7Rm3oML5CmoGUwIvIAbOIz9LmFuZNvzgUUiiL4pAylgzapsWMEIdxtmDIcjT7huOyKyXPickUpLbpzFtjJ-YYWkChNG38s3sEsQzig5zICpByO0nLA1J5-A5SLqdrnXBtbDpJkvAQxKbP44DvDYpc9xJur9u14SFJr89LFBzwg1XVuU76vIX_x9At8w
graph TD
    Input[原始留言] --> A[Agent A: 語意提取員]
    A --> B{Agent B: 知識檢索器}
    
    B -->|本地 RAG 命中| C[Agent C: 邏輯判斷大腦]
    B -->|查無資料| S[Search Agent: 聯網搜尋]
    
    S -->|Gemini 聯網提煉| RAG[(Golden RAG 自動補完)]
    RAG --> C
    
    C --> D[Agent D: 信心度評估]
    D --> E[Agent E: 糾錯質檢員]
    
    E -->|偵測到邏輯錯誤 / 反串，強制回饋修正| C
    E -->|通過校閱| Output[最終立場標籤]

## 3. 代理人 (Agents) 詳細分工
### A. Extractor (語意提取員)
功能：執行精準的文本切分。
關鍵技術：不進行預先轉譯，保留「黑話原詞」，同時偵測語境（如：慰勞語氣、反諷標記）。
目的：解決 Agent A 自作聰明導致資訊縮減的問題。
### B. Retriever & Search Agent (檢索與自主進化)
功能：將代號映射至陣營。
混合檢索：結合「關鍵字強匹配」與「向量語義搜尋」。
自主進化邏輯：當本地 RAG 查無此詞（如：新爆發的 NET 案、火星人）時，自動觸發 Gemini 1.5 聯網搜尋，提煉定義後自動寫回 RAG 資料庫，達成知識自我補完。
### C. Judge (代數運算核心)
邏輯公式：執行 [目標陣營 (-1/1)] x [動作極性 (-1/1)] = 最終立場。
防偏誤機制：強制剝離侮辱性詞彙，只計算「政治利害關係」。明確規定「攻擊敵方 = 我方 POSITIVE」。
### D. Evaluator (信心度評估)
功能：分析 C 的推導邏輯是否斷裂，並修復 JSON 解析 Bug，確保信心分數正確產出。
### E. Critic (紅軍糾錯閉環)
功能：以對抗思維檢查 C 的結論。
閉環修正：若 C 因感性直覺誤判（例如看到罵人就判負），E 會強制攔截並帶回饋意見將流程導回 C 節點進行二次判定。
## 4. 技術創新與優化亮點
代數化判定提示詞 (Algebraic Prompting)：
將模糊的情緒判斷轉化為嚴謹的數學邏輯，徹底解決「罵敵方被判為負向」的系統性錯誤。
### LangGraph 閉環糾錯：
不同於傳統線性 Pipeline，本系統具備「回頭看」的能力，模擬人類專家在發現錯誤後重新推論的過程。
動態知識補丁 (Dynamic Knowledge Patching)：
利用 Gemini 內建的搜尋能力處理時效性極強的政治事件，解決 LLM 訓練數據滯後（Training Cutoff）的問題。
### JSON 健壯性優化：
針對 Ollama 等本地模型輸出不穩的問題，開發了「末端大括號匹配算法」，將 ERROR 率降至最低。
## 5. 預期效果 (Expected Outcomes)
指標	優化前 (Baseline)	優化後 (Agentic RAG)
平均正確率	~59%	預期 >85%
黑話識別率	極低 (依賴模型通識)	極高 (動態補齊)
邏輯反轉誤判	頻繁發生	大幅改善 (代數憲法約束)
系統維護成本	需人工手動更新字典	低 (系統自主學習補完)
## 6. 結論與未來方向
本架構將 LLM 從單純的「分類器」提升為「具有決策鏈的分析師」。透過 LangGraph 的靈活調度，我們成功將「知識獲取」與「邏輯運算」解耦，確保系統能在瞬息萬變的台灣政治輿論環境中，始終保持客觀且精準的立場分析。