#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Agent C 獨立測試器
用途：輸入一段雜亂的搜尋文本，測試 Agent C 的「字典合成能力」。
重點驗證：確保輸出格式為 {"keyword":..., "value":...} 且無邏輯規則。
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

def build_prompt(term: str, raw_text: str) -> str:
    return f"""
你是一位台灣政治語言學家。根據以下搜尋資料，為詞彙「{term}」編寫一條【政治黑話字典條目】。

上下文：徐巧芯 (國民黨) vs 民進黨

**研究資料**：
{raw_text}

#### 【任務要求：編寫字典定義】
請將此詞彙翻譯為「白話文含義」。
**只存字典 (Key->Value)，不存規則 (If...Then...)**。

**❌ 錯誤**：`IF 攻擊 900 THEN NEGATIVE`
**✅ 正確**：`詞彙: "900" -> 定義: "徐巧芯 (國民黨立委)"`

#### 【輸出格式 (JSON)】
{{
  "keyword": "{term}",
  "value": "白話文定義 (包含：是誰、是什麼、屬於哪個陣營)",
  "importance": "high"
}}
"""

def call_gemini(prompt):
    # (同上，複製 Agent A 的 call_gemini)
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
    parser.add_argument("term", help="要研究的詞彙")
    parser.add_argument("text", help="模擬的搜尋結果文本 (或是 txt 檔案路徑)")
    args = parser.parse_args()

    # 支援讀取檔案
    content = args.text
    if os.path.exists(args.text):
        with open(args.text, "r", encoding="utf-8") as f:
            content = f.read()

    prompt = build_prompt(args.term, content)
    print(f"\n🌐 [Agent C] 正在合成: {args.term} ...")
    
    result = call_gemini(prompt)
    print("\n✅ 合成結果 (Dictionary Entry):")
    print(json.dumps(result, indent=2, ensure_ascii=False))

if __name__ == "__main__":
    main()