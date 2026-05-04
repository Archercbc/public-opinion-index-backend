# 社群媒體民意推論的方法論批判

> 原文：`MethodologicalCritique_of_SocialMediaPublicOpinionInference.docx`
> 譯註：技術名詞首次出現時保留英文對照，方便對應原版投稿用詞。

---

## 摘要（頂級期刊版本）

**版本風格**：Political Communication / Journal of Communication

社群媒體平台已逐漸成為政治傳播研究、新聞工作與選戰分析中**民意推論（public opinion inference）**的核心場域。然而，目前許多既有研究都隱含一個未被檢驗的假設：**從線上言論中萃取出的政治情感（political sentiment），可以代表更廣大選民的偏好**。這個假設在「不同參與結構、不同演算法架構、不同受眾組成」的平台之間，至今仍缺乏跨平台的系統性檢驗。

本研究檢驗政治情感是否會在社群媒體平台之間出現系統性的分歧（systematic divergence），並評估「將數位足跡資料（digital trace data）作為民意代理變數」的方法論意涵。本研究使用台灣 2025 年罷免運動中的 86 筆「立委—事件—月份」觀察值，比較 PTT（高度政治化的匿名論壇）與 YouTube（演算法策展的廣泛影音平台）之間的情感分布。資料集包含 286,661 則加權後的 PTT 留言與 177,517 則加權後的 YouTube 留言，皆與罷免相關政治事件有關。

研究發現顯示出**顯著且持續的跨平台分歧**。在幾乎所有事件類別中，PTT 的負面情感都顯著高於 YouTube，平均敵意差距為 28.9 個百分點。此分歧在「個人化的政治爭議」與「低知名度立委」案例中更加明顯；YouTube 反而在某些「在地化政策爭議」中呈現更高敵意。結果亦顯示 PTT 的討論高度由新聞事件驅動，意味著對主流媒體議題設定（agenda-setting）的高度依賴。

我們主張：**社群媒體平台並非被動反映民意，而是透過「不平等的參與強度、演算法過濾、受眾分眾與地理代表性偏差」，主動建構出「平台特定的政治現實（platform-specific political realities）」**。這些發現挑戰了「將單一平台的社群媒體情感視為選民層級民意代理」此一做法的方法論正當性。從更廣的角度看，本研究對計算社會科學（computational social science）中關於代表性、數位足跡推論、平台化政治傳播（platformed political communication）等持續中的學術辯論做出貢獻。

---

## 引言（頂級期刊結構）

### 第一段 — 全球性問題（Global Problem）

過去十年，大量政治傳播研究開始將社群媒體資料視為**民意代理變數（public opinion proxy）**。

研究者使用：
- X / Twitter
- Reddit
- Facebook
- YouTube
- TikTok

來推估：
- 選民態度
- 議題支持度
- 情緒極化
- 選舉趨勢

**這一段應強調**：數位足跡資料（digital trace data）已成為計算政治傳播研究（computational political communication）的核心資料來源。

### 第二段 — 方法論張力（Methodological Tension）

這段要提出，目前研究**隱含一個假設**：

> 線上情感 ≈ 民意（online sentiment ≈ public opinion）

但此假設可能存在根本問題：
- 參與不平等（participation inequality）
- 演算法過濾（algorithmic filtering）
- 投入程度不對稱（engagement asymmetry）
- 地理錯位（geographic mismatch）
- 平台特定的受眾選擇（platform-specific audience selection）

**重點句**：

> 從平台特定的數位足跡推論選民情感，其方法論正當性在理論上仍未獲充分檢驗。
> *(The methodological validity of inferring electorate sentiment from platform-specific digital traces remains theoretically underexamined.)*

### 第三段 — 文獻缺口（Literature Gap）

指出既有研究的限制：

多數研究：
- 只看單一平台
- 集中在美國政治
- 以選舉週期（election-cycle）為主
- 缺少代表性批判（representativeness critique）

**幾乎沒有人**做到：
- 比較不同平台對同一事件的情緒分布
- 檢驗平台是否會生產出不同的政治現實（political realities）

### 第四段 — 台灣作為自然實驗（Taiwan as Natural Experiment）

這裡才引出台灣。**不是**作為「地方政治故事」，**而是**作為一個**方法論測試案例（methodological test case）**。

要寫成：

2025 年台灣罷免運動提供了難得的自然實驗（rare natural experiment）：
- 同一批政治人物
- 同一批政治事件
- 同時在不同平台上被大量討論

因此可以直接測試：**平台特定的情感分歧（platform-specific sentiment divergence）**。

### 第五段 — 研究問題（Research Questions）

**RQ1**：不同社群媒體平台是否會生成系統性不同的政治情感再現？
*(Do different social media platforms generate systematically different representations of political sentiment?)*

**RQ2**：哪些結構性機制造成了跨平台分歧？
*(What structural mechanisms produce cross-platform divergence?)*

**RQ3**：跨平台分歧對於「數位民意推論」的方法論意涵為何？
*(What are the methodological implications of cross-platform divergence for digital public opinion inference?)*

### 第六段 — 研究貢獻（Contributions）

**Contribution 1**：提出「**平台化政治現實（Platformed Political Reality）**」概念框架

**Contribution 2**：提出「**數位足跡代表性問題（Digital Trace Representativeness Problem）**」

**Contribution 3**：提供跨平台實證證據，挑戰「單一平台民意推論」的做法

---

## 文獻探討（四大 section）

### 4.1 社群媒體作為民意代理變數（Social Media as Public Opinion Proxy）

**核心任務**：回顧

- 選舉預測（election prediction）
- 情感探勘（sentiment mining）
- 計算式民意研究（computational public opinion）
- 大數據政治分析（big-data political analytics）

**重點**：既有研究大多預設「社群媒體情感可以代理民意」，但**代表性（representativeness）很少被直接檢驗**。

### 4.2 參與不平等與投入不對稱（Participation Inequality and Engagement Asymmetry）

**這節要做的事**：將「為什麼平台會產生不同情緒」**理論化**。

**重點文獻**：
- 政治超級參與者（political superparticipants）
- 憤怒投入（outrage engagement）
- 重度用戶主導（heavy-user dominance）
- 匿名效應（anonymity effects）

**核心論點**：線上言論被「高度投入的少數人」過度形塑。
*(Online discourse is disproportionately shaped by highly engaged minorities.)*

### 4.3 演算法公眾與平台可供性（Algorithmic Publics and Platform Affordances）

**重點**：不同平台具有不同的：

- 推薦系統（recommendation systems）
- 趨勢機制（trending systems）
- 創作者生態（creator ecosystems）
- 介面可供性（interface affordances）

會創造出不同的：
- 曝光環境（exposure environments）
- 受眾組成（audience compositions）
- 政治氣候（political climates）

**核心句**：平台「結構化」政治可見性，而不只是「容納」政治討論。
*(Platforms structure political visibility rather than merely hosting political discussion.)*

### 4.4 數位足跡資料的代表性危機（Representativeness Crisis in Digital Trace Data）

**這是全文核心**。

提出：**數位足跡代表性危機（digital trace representativeness crisis）**

包括：
- 地理錯位（geography mismatch）
- 參與偏誤（participation bias）
- 情緒過度再現（emotional overrepresentation）
- 演算法受眾過濾（algorithmic audience filtering）

**核心句**：社群媒體用戶既不是隨機樣本，也不是地理上有界的選民群體。
*(Social media users are neither random samples nor geographically bounded electorates.)*

---

## 理論章節（Theory Section）

### 平台化政治現實框架（Platformed Political Reality Framework）

#### Layer 1 — 參與結構（Participation Structure）

不同平台具有不同的：
- 參與成本（participation cost）
- 匿名程度（anonymity）
- 發文規範（posting norm）
- 投入強度（engagement intensity）

**PTT**：
- 高政治強度
- 匿名參與
- 重度用戶集中

**YouTube**：
- 受眾廣泛
- 參與強度較低
- 演算法分眾曝光

#### Layer 2 — 演算法曝光（Algorithmic Exposure）

平台透過：
- 推薦系統（recommendation systems）
- 排名系統（ranking systems）
- 趨勢可見性（trending visibility）

決定：
- 誰看到什麼（who sees what）
- 哪些情緒被放大（which emotions amplify）
- 哪些用戶主導討論（which users dominate discourse）

#### Layer 3 — 政治現實的建構（Political Reality Construction）

**結果**：不同平台會產生

- 不同的敵意基線（different hostility baselines）
- 不同的「多數共識感知」（different perceived majorities）
- 不同的情緒氣候（different emotional climates）

**因此**：

> 平台情感 ≠ 選民情感（platform sentiment ≠ electorate sentiment）

---

## 假設（Hypotheses）

**H1**：在政治事件中，PTT 的負面情感會顯著高於 YouTube。
*(PTT will exhibit significantly higher negative sentiment than YouTube across political events.)*

**H2**：在「個人化的政治爭議」下，跨平台分歧會擴大。
*(Cross-platform divergence will increase under personalized political controversies.)*

**H3**：低知名度立委會出現更大的情感分歧（因 YouTube 演算法的受眾選擇效應）。
*(Lower-visibility politicians will exhibit greater sentiment divergence due to algorithmic audience selection.)*

**H4**：新聞驅動的討論集中度會放大 PTT 上的負面情緒。
*(News-driven discussion concentration will amplify negativity on PTT.)*

**H5**：在控制事件類型、討論量、立委知名度後，跨平台分歧仍會顯著存在。
*(Cross-platform divergence will remain significant after controlling for event type, discussion volume, and politician visibility.)*

---

## 方法（Methods，重寫方向）

### 6.1 資料建構（Data Construction）

定義：
- 觀察單位（observation unit）
- 事件編碼（event coding）
- 平台抽樣（platform sampling）
- 加權方案（weighting scheme）

**避免敘事化**（avoid narrative）。

### 6.2 情感分析流程（Sentiment Analysis Pipeline）

**一定要加入**：
- 分類器設計（classifier design）
- 訓練語料（training corpus）
- 中文政治黑話處理（Chinese political slang handling）
- 反諷處理（sarcasm handling）
- 驗證流程（validation process）

### 6.3 驗證（Validation）

**至少**要做：
- 人工編碼子集（human-coded subset）
- Cohen's κ
- 精確率（precision）
- 召回率（recall）
- F1 分數

**這對頂級期刊非常重要。**

---

## 迴歸 / 多層次模型設計（Regression / Multilevel Model）

### Model 1 — 基線分歧（Baseline Divergence）

- **依變項（DV）**：負面情感率（negative sentiment rate）
- **自變項（IV）**：
  - 平台（platform）
  - 事件類型（event type）
  - 留言量（comment volume）
  - 立委知名度（politician visibility）
- **目的**：檢驗平台是否系統性影響情緒。

### Model 2 — 分歧驅力（Drivers of Divergence）

- **依變項（DV）**：平台分歧分數（platform divergence score）
- **自變項（IV）**：
  - 個人化爭議（personalized controversy）
  - 在地議題（local issue）
  - 全國議題（national issue）
  - 焦點比例（focus ratio）
  - 媒體顯著度（media salience）
- **目的**：解釋分歧機制（divergence mechanism）。

### Model 3 — 多層次模型（Multilevel Model）

因資料具有巢狀結構（nested structure）：

```
留言（comments）
   └ 巢狀於 → 事件（events）
        └ 巢狀於 → 立委（politicians）
             └ 跨於 → 平台（platforms）
```

**建議**：使用階層混合效應模型（hierarchical mixed-effects model）

例如，加入隨機截距（random intercepts）：
- 立委（politician）
- 月份（month）
- 事件類型（event type）

---

## 結果（Results，理論檢驗結構）

### 8.1 基線平台分歧（Baseline Platform Divergence）

**先證明**：平台差異存在。

工具：
- 迴歸係數（regression coefficients）
- 邊際效應（marginal effects）
- 密度圖（density plots）

### 8.2 結構性驅力（Structural Drivers）

分析：
- 個人化事件（personalized events）
- 在地政策議題（local policy issues）
- 知名度效應（visibility effects）
- 媒體顯著度（media salience）

### 8.3 參與不對稱（Participation Asymmetry）

分析：
- 重度用戶主導（heavy-user dominance）
- 參與集中度（participation concentration）
- 投入不平等（engagement inequality）

### 8.4 穩健性檢驗（Robustness Checks）

加入：
- 排除低留言量案例（excluding low-volume cases）
- 加權 vs 不加權（weighted vs unweighted）
- 替代閾值（alternative thresholds）
- 排除離群值（excluding outliers）

---

## 討論（Discussion，如何升級成數位方法論批判）

### 9.1 平台建構政治現實（Platforms Construct Political Reality）

**重點**：平台**不是反映**現實，而是**主動生產政治氣候**。

### 9.2 社群媒體情感不具選舉中立性（Social Media Sentiment Is Not Electorally Neutral）

高度參與的少數人可能壟斷可見性。

**因此**：

> 可見性 ≠ 代表性（visibility ≠ representativeness）

### 9.3 數位足跡資料中的代表性偏誤（Representational Bias in Digital Trace Data）

**這是最大的方法論貢獻**。

重點：
- 參與偏誤（participation bias）
- 地理錯位（geographic mismatch）
- 情緒放大（emotional amplification）

### 9.4 單一平台推論在方法上不穩定（Single-Platform Inference Is Methodologically Unstable）

**這句是全文核心**。可以直接寫成：

> 單一平台的政治情感推論，可能將「平台條件下的情緒氣候」誤認為「選民層級的民意」。
> *(Single-platform political sentiment inference risks conflating platform-conditioned emotional climates with electorate-level public opinion.)*

---

## 結論（Conclusion，方法論意涵版本）

### 第一層

本研究發現：**跨平台分歧是系統性的，而非偶發的**。
*(Cross-platform divergence is systematic rather than incidental.)*

### 第二層

**因此**：社群媒體情感不能被假設為選民意見的代表。
*(Social media sentiment cannot be assumed to represent electorate opinion.)*

### 第三層

平台本身的特性 —— 包括：
- 參與結構（participation structure）
- 演算法過濾（algorithmic filtering）
- 投入不對稱（engagement asymmetry）

—— 會**主動塑造**政治情緒。

### 第四層（最重要）

未來的計算式政治傳播研究：

> 應避免在未考慮「平台特定的代表性扭曲」的情況下，進行單一平台的民意推論。
> *(...should avoid single-platform public opinion inference without accounting for platform-specific representational distortion.)*

### 最後一句（建議）

> 與其將社群媒體視為通往民意的「透明窗口」，未來研究應將平台概念化為「主動建構政治後果版本之現實」的不同社會技術系統。
>
> *Rather than treating social media as transparent windows into public opinion, future research should conceptualize platforms as distinct socio-technical systems that actively construct politically consequential versions of reality.*

---

## 譯註：核心名詞中英對照

| 英文 | 中文 |
|---|---|
| Public opinion inference | 民意推論 |
| Public opinion proxy | 民意代理變數 |
| Digital trace data | 數位足跡資料 |
| Platformed political communication | 平台化政治傳播 |
| Platformed Political Reality | 平台化政治現實 |
| Computational social science | 計算社會科學 |
| Platform affordance | 平台可供性 |
| Algorithmic publics | 演算法公眾 |
| Networked publics | 網絡公眾 |
| Affective polarization | 情感極化 |
| Outrage engagement | 憤怒投入 |
| Heavy-user dominance | 重度用戶主導 |
| Anonymity effects | 匿名效應 |
| Recommendation system | 推薦系統 |
| Audience segmentation | 受眾分眾 |
| Participation inequality | 參與不平等 |
| Engagement asymmetry | 投入不對稱 |
| Geographic mismatch | 地理錯位 |
| Representativeness | 代表性 |
| Selection bias | 選擇性偏誤 |
| Hostility baseline | 敵意基線 |
| Perceived majorities | 多數共識感知 |
| Emotional climate | 情緒氣候 |
| Natural experiment | 自然實驗 |
| Cross-platform divergence | 跨平台分歧 |
| Sentiment divergence | 情感分歧 |
| Random intercepts | 隨機截距 |
| Hierarchical mixed-effects model | 階層混合效應模型 |
| Nested structure | 巢狀結構 |
| Marginal effects | 邊際效應 |
| Robustness checks | 穩健性檢驗 |
| Cohen's kappa | Kappa 一致性係數 |
| Agenda-setting | 議題設定 |
