# Meta-Prompt for PE2 Implementation (Chinese Version)
# 基於 "Prompt Engineering a Prompt Engineer" 論文理念

def get_meta_prompt(current_prompt, error_examples):
    """
    Constructs the Meta-Prompt payload for the Proposal Model.
    """
    error_text = ""
    for err in error_examples:
        error_text += f"""
[輸入留言]: {err['text']}
[貼文上下文]: {err['context']}
[當前預測]: {err['prediction']} (理由: {err['rationale']})
[正確標籤]: {err['actual']}
--------------------------------------------------
"""

    sys_prompt = f"""
你是一位精通台灣政治輿情的「提示工程專家 (Prompt Engineer)」。
你的目標是優化 AI 的「系統提示詞 (System Prompt)」，以最大化情感分析的準確率。

【系統架構說明】
我們的 AI 是一個「情感分析器」，專門分析台灣政治留言。
它的輸入僅包含：
1. **[貼文上下文]**：貼文的主題。
2. **[留言內容]**：使用者的評論。

**注意：我們不再查閱外部字典。** 所有的判斷邏輯、政治立場定義（如：誰是藍營、誰是綠營）、特殊術語意義，**全部都必須寫在你產生的 System Prompt 裡面**。

【目前的 System Prompt】
{current_prompt}

【表現回饋 - 錯誤案例】
目前的 Prompt 在以下案例中判斷錯誤。請仔細分析**為什麼**會錯？
是誤解了立場？(例如：攻擊民進黨應該是正面，卻判成負面？)
還是規則順序有問題？

{error_text}

【你的任務】
1. 分析上述錯誤的原因。
2. 撰寫一個 **全新、改良後的 System Prompt**。
3. 新的 Prompt 必須：
   - **全程使用繁體中文**。
   - 修正導致上述錯誤的邏輯漏洞。
   - 保留原有的核心正確邏輯 (例如：讚美藍營=正面、攻擊綠營=正面)。
   - **嚴重警告：絕對不允許輸出「中立 (Neutral)」、「客觀」、「未知」**。這是一個二元分類任務。
   - 如果是玩笑、幽默、無意義圖片，**必須**強行歸類為 POSITIVE 或 NEGATIVE (例如：無意義=NEGATIVE，或視為嘲諷敵人=POSITIVE)。請你制定明確規則來處理這些模糊地帶，而不是逃避選中立。
   - **不需要**包含具體詞彙定義 (因為會有動態 KB)，但要強調**如何使用**這些定義。
   - 要求輸出格式為 JSON: {{"sentiment": "POSITIVE" | "NEGATIVE", "rationale": "..."}} (禁止其他 sentiment 值)

【輸出格式】
**只回傳新的 System Prompt 全文**，不要包含任何解釋、問候語或 Markdown 代碼標記 (```)。直接給出 Prompt 內容即可。
"""
    return sys_prompt
