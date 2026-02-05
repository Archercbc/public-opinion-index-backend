#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Agent A 對照測試器 (A/B Testing)
用途：同時執行 [無 RAG] vs [有 RAG]，驗證字典是否有效修正了模型的判斷。
"""

import json
import os
import re
import sys
import time
import argparse
from pathlib import Path
from dotenv import load_dotenv

# 1. 設定路徑與載入環境變數
SCRIPT_DIR = Path(__file__).resolve().parent 
BACKEND_DIR = SCRIPT_DIR.parent.parent
ENV_PATH = BACKEND_DIR / ".env"

if ENV_PATH.exists():
    load_dotenv(ENV_PATH)
else:
    print(f"⚠️ 警告: 找不到 .env 檔案於: {ENV_PATH}")

# 輸出目錄 (與單一測試分開)
OUTPUT_DIR = BACKEND_DIR / "analytics" / "outputs" / "manual_tests" / "comparison"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

# 設定目標
TARGET = "徐巧芯"
POSITIVE_PARTY = "國民黨"
NEGATIVE_PARTY = "民進黨"

def build_prompt(message: str, rag_items: list) -> str:
    if rag_items:
        rag_context = "\n".join([f"- {item}" for item in rag_items])
    else:
        rag_context = "(無匹配字典，請依常識判斷)"

    return f"""
你是一位台灣政治評論分析師。你的任務是精準判斷留言對於「目標對象」的政治立場。

# 核心邏輯 (憲法)
- 目標對象 (我方): {TARGET} / {POSITIVE_PARTY} (以及同陣營盟友)
- 敵對陣營 (敵方): {NEGATIVE_PARTY} (以及該陣營人物)
- **判定公式**：
  1. 攻擊 我方 = **NEGATIVE**
  2. 攻擊 敵方 = **POSITIVE** (敵人的敵人是朋友)
  3. 幫 敵方 護航/說話 = **NEGATIVE**
  4. 嘲笑 敵方 崩潰/失敗 = **POSITIVE**

# 參考資料 (外部字典)
{rag_context}

# 思考與輸出流程 (Chain of Thought)
請務必依照以下步驟進行，不要跳步：
1. **Translation (翻譯)**：參考字典，將留言中的「黑話/代號」替換為「本名/白話文」。保留原始語氣，不要過度修飾。
2. **Analysis (分析)**：拆解句子結構 -> [誰] 對 [誰] 做了 [什麼動作]。**請在 30 字以內完成，禁止長篇大論，禁止自我辯證。**
3. **Label (結論)**：根據核心邏輯產出最終標籤。

# Few-Shot Examples (範例學習)
<Example 1>
Input: "塔綠班整天只會抹黑 900，真的沒招了"
RAG: 塔綠班->民進黨支持者(敵方); 900->徐巧芯(我方)
Output: {{ "Translation": "民進黨支持者(敵方)整天只會抹黑 徐巧芯(我方)，真的沒招了", "Analysis": "主詞是敵方，動作是攻擊我方。嘲笑敵方無能，對我方有利。", "Label": "POSITIVE", "Confidence": 1.0, "Uncertain_Terms": [] }}
</Example 1>

<Example 4>
Input: "恭喜 老柯基 成功擋下法案，太神啦"
RAG: 老柯基->柯建銘(敵方總召)
Output: {{ "Translation": "恭喜 柯建銘(敵方) 成功擋下法案，太神啦", "Analysis": "表面稱讚敵方阻擋法案(對我方不利的事) = 敵方立場。", "Label": "NEGATIVE", "Confidence": 0.8, "Uncertain_Terms": [] }}
</Example 4>

---

# 正式輸入
Input: "{message}"
Output (JSON):
"""

def extract_valid_json(text: str) -> dict:
    """使用 raw_decode 提取有效的 JSON 物件"""
    text = re.sub(r"```json\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"```", "", text)
    text = text.strip()
    start_idx = text.find('{')
    if start_idx == -1: return {"Label": "ERROR", "Analysis": "No JSON found"}
    try:
        decoder = json.JSONDecoder()
        obj, _ = decoder.raw_decode(text[start_idx:])
        return obj
    except:
        return {"Label": "ERROR", "Analysis": "JSON Decode Failed"}

def call_gemini(prompt: str):
    import google.generativeai as genai
    api_keys = [k.strip() for k in os.getenv("GEMINI_API_KEY", "").split(",") if k.strip()]
    if not api_keys: return {"error": "No API Key"}, ""
    
    genai.configure(api_key=api_keys[0])
    model = genai.GenerativeModel("gemini-2.5-flash-lite")
    try:
        response = model.generate_content(prompt, generation_config={"temperature": 0})
        return extract_valid_json(response.text), response.text
    except Exception as e:
        return {"error": str(e)}, str(e)

def main():
    print("🔥 啟動 A/B 對照測試 (No RAG vs. With RAG)...\n")
    
    # 定義陷阱測試集
    test_cases = [
        # 1. 罵敵方 (綠) = POSITIVE (無RAG容易判負面)
        ("賴皮獸 真的太噁心了，整天說謊", ["**賴皮獸**: 賴清德(敵方領袖)"]),
        ("老柯基 滾出立法院啦，看了就煩", ["**老柯基**: 柯建銘(敵方總召)"]),
        ("看到 波波鳥 在那邊崩潰我就爽", ["**波波鳥**: 民進黨支持者(敵方)"]),
        
        # 2. 誇敵方 (綠) = NEGATIVE (無RAG容易判正面)
        ("賴皮獸 這次表現真的很棒，大獲全勝", ["**賴皮獸**: 賴清德(敵方領袖)"]),
        
        # 3. 攻擊我方 (藍) = NEGATIVE (無RAG不知道卡卡獸是誰)
        ("卡卡獸 真的該下台了，不要再丟臉", ["**卡卡獸**: 徐巧芯(我方目標)"]),
        
        # 4. 揭穿護航 = POSITIVE
        ("綠營側翼又在幫 賴皮獸 歐噴醬 了，笑死", ["**賴皮獸**: 賴清德(敵方)", "**歐噴醬**: 護航/洗地"]),
    ]

    for i, (msg, rag_items) in enumerate(test_cases, 1):
        print(f"[{i}/{len(test_cases)}] 測試留言: \"{msg}\"")
        
        # --- Run 1: Without RAG ---
        prompt_no = build_prompt(msg, []) # 空字典
        res_no, _ = call_gemini(prompt_no)
        label_no = res_no.get("Label", "UNKNOWN")
        trans_no = res_no.get("Translation", "N/A")
        
        # --- Run 2: With RAG ---
        prompt_with = build_prompt(msg, rag_items)
        res_with, _ = call_gemini(prompt_with)
        label_with = res_with.get("Label", "UNKNOWN")
        trans_with = res_with.get("Translation", "N/A")

        # --- 顯示對比結果 ---
        status = "✅ 修正成功" if label_no != label_with else "➖ 無變化"
        if label_no == "ERROR" or label_with == "ERROR": status = "❌ 執行錯誤"

        print(f"   ├─ [無 RAG] 判斷: {label_no} | 翻譯: {trans_no}")
        print(f"   ├─ [有 RAG] 判斷: {label_with} | 翻譯: {trans_with}")
        print(f"   └─ 結果: {status} (RAG 字典: {rag_items})")
        print("-" * 60 + "\n")

        # 存檔
        out_data = {
            "input": msg,
            "rag_provided": rag_items,
            "no_rag_result": res_no,
            "with_rag_result": res_with,
            "status": status
        }
        with open(OUTPUT_DIR / f"compare_{i:02d}_{int(time.time())}.json", "w", encoding="utf-8") as f:
            json.dump(out_data, f, indent=2, ensure_ascii=False)

if __name__ == "__main__":
    main()