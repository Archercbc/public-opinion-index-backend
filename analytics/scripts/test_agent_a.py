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

# Ollama（本地模型，最佳實驗對象：基線低、加 RAG 後提升明顯）
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
QWEN_MODEL = os.getenv("QWEN_MODEL", "qwen2.5:14b")

def build_prompt(message: str, rag_items: list) -> str:
    if rag_items:
        rag_context = "\n".join([f"- {item}" for item in rag_items])
    else:
        rag_context = "(無匹配字典，請依常識判斷)"

    return f"""
你是一位精通台灣政治語境的分析師。你的任務是判斷留言對於「目標對象」的深層立場。

# 核心變數
- 目標對象 (我方): {TARGET} / {POSITIVE_PARTY}
- 敵對陣營 (敵方): {NEGATIVE_PARTY} (以及該陣營人物)

# 外部字典 (RAG)
{rag_context}

# ⚠️ 邏輯憲法 (判斷優先順序) ⚠️
請依照下列順序進行邏輯檢查，一旦符合即得出結論：

1. **【反串偵測協議】(最高優先)**
   - 若對 **敵方** 使用「太神了、天才、德政、世界偉人」等**過度誇張讚美**，且搭配負面事實 -> 判定為 **嘲諷 (攻擊敵方)** -> **POSITIVE**。
   - 若對 **我方** 使用「好棒棒、厲害了」但語氣陰陽怪氣 -> 判定為 **嘲諷 (攻擊我方)** -> **NEGATIVE**。

2. **【敵我攻防公式】**
   - **攻擊 敵方** (罵、酸、揭露醜聞) -> **POSITIVE** (敵人的敵人是朋友)。
   - **攻擊 我方** (失望、恨鐵不成鋼、罵爛泥扶不上牆) -> **NEGATIVE**。
   - **支持 敵方** (護航、辯解、加油) -> **NEGATIVE**。
   - **支持 我方** (加油、辛苦了、唯一支持) -> **POSITIVE**。

3. **【比較級邏輯】**
   - 句型：「雖然討厭 [我方]，但更討厭 [敵方]」-> 結論：**POSITIVE** (含淚投票)。
   - 句型：「雖然討厭 [敵方]，但 [我方] 更爛」-> 結論：**NEGATIVE**。

# 思考流程 (Step-by-Step)
1. **翻譯 (Translate)**：參考字典，將黑話/代號還原為本名。(例：波波鳥->民進黨支持者)
2. **意圖 (Intent)**：分析說話者的真實情緒。是真心讚美？還是反串嘲諷？是單純謾罵？還是恨鐵不成鋼？
3. **判決 (Label)**：根據「邏輯憲法」產出最終標籤。

# Few-Shot Examples (邏輯校準)

<Case 1: 反串攻擊敵方>
Input: "恭喜 賴皮獸 成功讓台灣缺電，真是太偉大了"
RAG: 賴皮獸->賴清德(敵方)
Output:
{{
  "Translation": "恭喜 賴清德(敵方) 成功讓台灣缺電，真是太偉大了",
  "Analysis": "雖然用詞是「恭喜/偉大」，但內容是「缺電(負面)」。這是反串嘲諷敵方。",
  "Label": "POSITIVE",
  "Confidence": 1.0
}}

<Case 2: 攻擊我方 (恨鐵不成鋼)>
Input: "老柯基 雖然很爛，但 900 表現更差，丟臉"
RAG: 老柯基->柯建銘(敵方); 900->徐巧芯(我方)
Output:
{{
  "Translation": "柯建銘(敵方) 雖然很爛，但 徐巧芯(我方) 表現更差，丟臉",
  "Analysis": "比較級邏輯。結論是「我方更差」，對我方表示高度失望。",
  "Label": "NEGATIVE",
  "Confidence": 1.0
}}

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


def call_ollama(prompt: str):
    """Ollama qwen2.5:14b，適合做 RAG 實驗（基線低、加 RAG 後差異大）"""
    try:
        import requests
    except ImportError:
        return {"error": "requests not installed"}, ""

    payload = {
        "model": QWEN_MODEL,
        "prompt": prompt,
        "stream": False,
        "options": {"num_predict": 2048, "temperature": 0},
    }
    try:
        r = requests.post(f"{OLLAMA_URL}/api/generate", json=payload, timeout=300)
        r.raise_for_status()
        text = r.json().get("response", "").strip()
        return extract_valid_json(text), text
    except Exception as e:
        return {"error": str(e)}, str(e)


def main():
    parser = argparse.ArgumentParser(description="Agent A 對照測試 (No RAG vs. With RAG)")
    parser.add_argument("--ollama", action="store_true", help="使用 Ollama (qwen2.5:14b) 取代 Gemini，適合觀察 RAG 提升幅度")
    args = parser.parse_args()
    use_ollama = args.ollama

    model_label = f"Ollama/{QWEN_MODEL}" if use_ollama else "Gemini"
    print(f"🔥 啟動 A/B 對照測試 (No RAG vs. With RAG) — 模型: {model_label}\n")
    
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
        
        call_fn = call_ollama if use_ollama else call_gemini

        # --- Run 1: Without RAG ---
        prompt_no = build_prompt(msg, [])
        res_no, _ = call_fn(prompt_no)
        label_no = res_no.get("Label", "UNKNOWN")
        trans_no = res_no.get("Translation", "N/A")

        # --- Run 2: With RAG ---
        prompt_with = build_prompt(msg, rag_items)
        res_with, _ = call_fn(prompt_with)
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
            "model": model_label,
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