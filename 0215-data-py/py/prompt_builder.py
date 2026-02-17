#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
提示詞整合器
從 knowledge_r5_acc_0.8400.txt 載入提示詞模板,並整合上文留言資訊
"""

import os

# 設定路徑
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
KNOWLEDGE_FILE = os.path.join(CURRENT_DIR, 'knowledge_r5_acc_0.8400.txt')

def load_knowledge_prompt():
    """載入知識庫提示詞"""
    if not os.path.exists(KNOWLEDGE_FILE):
        raise FileNotFoundError(f"找不到知識庫檔案: {KNOWLEDGE_FILE}")
    
    with open(KNOWLEDGE_FILE, 'r', encoding='utf-8') as f:
        knowledge_content = f.read()
    
    return knowledge_content

def build_enhanced_prompt(combined_content, user_name, person_name, positive_party="國民黨", negative_party="民進黨"):
    """
    建立增強版提示詞
    
    Args:
        combined_content: 整合的留言內容(包含上文留言)
        user_name: 用戶名稱
        person_name: 立委姓名
        positive_party: 立委所屬政黨
        negative_party: 對立政黨
    
    Returns:
        完整的提示詞字串
    """
    
    # 載入知識庫提示詞
    try:
        knowledge_prompt = load_knowledge_prompt()
    except FileNotFoundError:
        # 如果找不到知識庫,使用備用提示詞
        print("[警告] 找不到知識庫檔案,使用備用提示詞")
        knowledge_prompt = """你是一位專業的政治立場分析師，專門解析留言對特定立委罷免案的態度。

**態度分類：**

*   **反對罷免 (POSITIVE)：** 留言意在維持現狀，反對罷免該立委。
*   **支持罷免 (NEGATIVE)：** 留言意在推動罷免，贊成罷免該立委。

**分析流程：**

請根據下列使用者的所有留言內容，判斷：
1. 該使用者的整體立場（Label）：是否支持罷免{person_name}（{positive_party}立委）？
2. 說明判斷依據（Rationale）：簡潔說明判斷依據，包含語氣和修辭分析。若判斷為諷刺或反語，請務必說明判斷依據。

**立場分類規則：**
- NEGATIVE：留言表達支持罷免{person_name}，或批評{positive_party}、{person_name}本人，支持{negative_party}或其立場。
- POSITIVE：留言反對罷免{person_name}，或批評{negative_party}、支持{positive_party}、或{person_name}本人。
- 若留言內容模糊或無法判斷，請以語氣傾向與上下文意圖推論最可能立場。

請務必以以下 JSON Schema 格式回傳：
{{
  "Label": "POSITIVE" | "NEGATIVE",
  "Rationale": "簡潔說明判斷依據，包含語氣和修辭分析。若判斷為諷刺或反語，請務必說明判斷依據。"
}}

JSON Response:
整合留言內容：{combined_content}
"""
    
    # 替換提示詞中的變數
    prompt = knowledge_prompt.replace("{person_name}", person_name)
    prompt = prompt.replace("{positive_party}", positive_party)
    prompt = prompt.replace("{negative_party}", negative_party)
    prompt = prompt.replace("{combined_content}", combined_content)
    prompt = prompt.replace("{user_name}", user_name)
    
    # 確保提示詞要求輸出 Rationale
    if "Rationale" not in prompt:
        prompt += "\n\n請務必在 JSON 回應中包含 Rationale 欄位，說明判斷依據。"
    
    return prompt

def format_comments_with_context(comments):
    """
    格式化留言內容,整合上文留言資訊
    
    Args:
        comments: 留言列表,每個留言包含標題、內容、上文留言等欄位
    
    Returns:
        整合後的留言字串
    """
    combined_text = ""
    
    for idx, comment in enumerate(comments, 1):
        # 添加留言編號
        combined_text += f"【留言 {idx}】\n"
        
        # 如果有上文留言,先顯示上文
        if comment.get('上文留言') and comment.get('上文留言').strip():
            combined_text += f"[上文留言 (by {comment.get('上文用戶', '未知')}): {comment['上文留言']}]\n"
        
        # 顯示貼文標題
        if comment.get('標題'):
            combined_text += f"貼文標題: {comment['標題']}\n"
        
        # 顯示留言內容
        combined_text += f"留言內容: {comment.get('留言內容', '')}\n"
        
        # 顯示按讚數
        combined_text += f"按讚數: {comment.get('讚數', 0)}\n"
        
        # 顯示日期
        if comment.get('日期'):
            combined_text += f"日期: {comment['日期']}\n"
        
        combined_text += "\n"
    
    return combined_text.strip()

if __name__ == "__main__":
    # 測試提示詞建立
    test_comments = [
        {
            "標題": "測試貼文",
            "留言內容": "這位立委做得很好,不應該罷免",
            "上文留言": "我覺得應該罷免他",
            "上文用戶": "張三",
            "讚數": 10,
            "日期": "2025-08-15"
        }
    ]
    
    combined = format_comments_with_context(test_comments)
    prompt = build_enhanced_prompt(combined, "李四", "徐巧芯", "國民黨", "民進黨")
    
    print("=" * 60)
    print("測試提示詞:")
    print("=" * 60)
    print(prompt[:500])
    print("...")
    print("=" * 60)
