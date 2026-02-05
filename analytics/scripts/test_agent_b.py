#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Agent B 獨立測試器
用途：輸入一個失敗案例，測試 Agent B 是否能正確抓出「未知詞彙 (Knowledge Gap)」。
重點驗證：確保它不會產出 "Logic Patch"。
"""

import json
import os
import re
import argparse
from pathlib import Path
from dotenv import load_dotenv

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent.parent
load_dotenv(PROJECT_ROOT / ".env")

def build_prompt(message: str, uncertain_terms: list) -> str:
    # 模擬失敗案例結構
    case_summary = [{
        "原始留言": message,
        "困惑詞彙": uncertain_terms,
        "預期標籤": "POSITIVE" # 假設這是正確答案
    }]
    
    return f"""
# Role: 政治輿情診斷專家 (Agent B)
# Task: 分析 AI 判定錯誤的原因，產出「搜尋指令」。

# Input:
失敗案例：
{json.dumps(case_summary, ensure_ascii=False, indent=2)}

目標對象：徐巧芯罷免案 (友方: 國民黨, 敵方: 民進黨)

# 診斷邏輯：
1. **黑名單過濾**：禁止提取「國民黨、民進黨、賴清德、徐巧芯」等通用詞。
2. **只抓黑話**：只提取「數字代號 (900)」、「動植物 (青鳥)」、「特殊名詞 (歐噴醬)」。
3. **邏輯問題忽略**：如果沒有不懂的詞，請回傳空陣列，**不要**嘗試修復邏輯。

# Output (JSON):
{{
  "research_tasks": [
    {{
      "term": "詞彙名稱",
      "research_focus": "該詞彙的具體指代對象與立場",
      "news_queries": ["搜尋關鍵字1"],
      "slang_queries": ["搜尋關鍵字2"]
    }}
  ]
}}
"""

def call_gemini(prompt):
    # (同上，略過重複代碼，實作時請複製 Agent A 的 call_gemini)
    import google.generativeai as genai
    api_key = os.getenv("GEMINI_API_KEY", "").split(",")[0]
    genai.configure(api_key=api_key)
    model = genai.GenerativeModel("gemini-2.5-flash-lite")
    res = model.generate_content(prompt)
    clean = re.sub(r"```json\s*|\s*```", "", res.text).strip()
    try: return json.loads(clean)
    except: return {"raw": res.text}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("message", help="留言內容")
    parser.add_argument("--terms", nargs="*", help="模擬 Agent A 標記的不確定詞", default=[])
    args = parser.parse_args()

    prompt = build_prompt(args.message, args.terms)
    print(f"\n🔬 [Agent B] 診斷中...\n留言: {args.message}\n疑似未知詞: {args.terms}")
    
    result = call_gemini(prompt)
    print("\n✅ 診斷結果 (Research Tasks):")
    print(json.dumps(result, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    main()