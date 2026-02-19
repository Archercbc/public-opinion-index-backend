#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
重新分析 data/legislators_json 中的資料
使用現有的提示詞 (knowledge_r5_acc_0.8400.txt)

邏輯：以「用戶」為單位，每位用戶一次 API 呼叫。
- 輸入：按 用戶 分組，每組包含該用戶所有留言
- 處理：將該用戶所有留言合併成一個 prompt，呼叫 Gemini 得到一個 Label
- 輸出：每位用戶一筆結果 (使用者, 情感標籤, 判斷依據, ...)
"""

import os
import json
import glob
import time
import random
import google.generativeai as genai
from dotenv import load_dotenv
from prompt_builder import build_enhanced_prompt

def format_comments_for_analysis(records):
    """
    將資料庫記錄格式化為分析格式
    
    Args:
        records: 資料庫記錄列表
    
    Returns:
        格式化後的留言內容
    """
    formatted_comments = []
    
    for record in records:
        comment_text = f"【{record.get('日期', 'N/A')}】{record.get('留言內容', '')}"
        
        # 加入上文留言
        context = record.get('上文留言', '')
        if context and context.strip():
            comment_text = f"上文：{context[:200]}...\n{comment_text}"
        
        formatted_comments.append(comment_text)
    
    return "\n\n".join(formatted_comments)

def reanalyze_legislator(legislator_name, model='gemini-2.0-flash', batch_size=50, max_users=None):
    """
    重新分析單一立委的資料
    
    Args:
        legislator_name: 立委姓名
        model: Gemini 模型名稱
        batch_size: 批次大小
        max_users: 最大用戶數(測試用)
    """
    
    script_dir = os.path.dirname(os.path.abspath(__file__))
    for cand in [
        os.path.normpath(os.path.join(script_dir, "..", "..", ".env")),
        os.path.normpath(os.path.join(script_dir, "..", ".env")),
        os.path.join(os.getcwd(), ".env"),
    ]:
        if os.path.isfile(cand):
            load_dotenv(cand)
            break
    else:
        load_dotenv()

    raw = os.getenv('GEMINI_API_KEY') or os.getenv('GEMINI_API_KEYS', '')
    api_key = (raw.split(',')[0] if raw else '').strip().strip('"\'')
    if not api_key:
        print("[FAIL] 找不到 GEMINI_API_KEY 或 GEMINI_API_KEYS")
        return
    if len(api_key) != 39:
        print(f"[WARN] API key 長度異常 ({len(api_key)} 字元)，正常應為 39 字元，請檢查 .env 是否有多餘字元或多個 key 未正確分隔")
    print(f"[INFO] API key 已載入 ({len(api_key)} 字元)")
    
    # 設定 API
    genai.configure(api_key=api_key)
    client = genai.GenerativeModel(model)
    
    base_dir = os.path.join(script_dir, "..")
    input_file = os.path.join(base_dir, "data", "legislators_json", f"{legislator_name}.json")
    output_dir = os.path.join(base_dir, "data")  # 輸出到 fbb gemunu aba/data
    progress_dir = os.path.join(base_dir, "processed", "reanalysis_progress", legislator_name)  # 中間紀錄到 fbb gemunu aba/processed
    
    
    # 標準化路徑
    input_file = os.path.normpath(input_file)
    output_dir = os.path.normpath(output_dir)
    progress_dir = os.path.normpath(progress_dir)
    os.makedirs(output_dir, exist_ok=True)
    os.makedirs(progress_dir, exist_ok=True)
    
    print("=" * 60)
    print(f"重新分析: {legislator_name}")
    print("=" * 60)
    print(f"模型: {model}")
    print(f"批次大小: {batch_size}")
    print(f"使用提示詞: knowledge_r5_acc_0.8400.txt")
    print(f"中間紀錄: {progress_dir}")
    
    if not os.path.exists(input_file):
        print(f"[FAIL] 找不到檔案: {input_file}")
        return
    
    # 讀取資料
    with open(input_file, 'r', encoding='utf-8') as f:
        all_records = json.load(f)
    
    print(f"總記錄數: {len(all_records):,}")
    
    # 按用戶分組
    user_records = {}
    for record in all_records:
        user_name = record.get('用戶', record.get('使用者', ''))
        if not user_name:
            continue
        
        if user_name not in user_records:
            user_records[user_name] = []
        user_records[user_name].append(record)
    
    total_users = len(user_records)
    if max_users:
        total_users = min(total_users, max_users)
    
    print(f"總用戶數: {total_users:,}")
    
    # 檢查已處理的用戶
    processed_users = set()
    progress_files = glob.glob(os.path.join(progress_dir, "batch_*.json"))
    for pf in progress_files:
        with open(pf, 'r', encoding='utf-8') as f:
            batch_data = json.load(f)
            processed_users.update([r['使用者'] for r in batch_data])
    
    if processed_users:
        print(f"已處理用戶數: {len(processed_users):,}")
        print(f"剩餘用戶數: {total_users - len(processed_users):,}")
    
    print("=" * 60)
    
    # 處理用戶
    results = []
    success_count = 0
    fail_count = 0
    batch_num = len(progress_files) + 1
    save_interval = 100  # 每 10 位用戶儲存一次
    
    for idx, (user_name, records) in enumerate(list(user_records.items())[:total_users], 1):
        # 跳過已處理的用戶
        if user_name in processed_users:
            print(f"\n[{idx}/{total_users}] 跳過: {user_name} (已處理)")
            continue
        
        # 安全處理用戶名
        safe_name = user_name.encode('cp950', 'replace').decode('cp950')
        print(f"\n[{idx}/{total_users}] 分析: {safe_name} ({len(records)} 筆記錄)")
        
        try:
            # 格式化留言
            combined_content = format_comments_for_analysis(records)
            
            # 建立提示詞
            prompt = build_enhanced_prompt(
                combined_content,
                user_name,
                legislator_name,
                positive_party="國民黨",
                negative_party="民進黨"
            )
            
            # 等待避免 rate limit
            time.sleep(random.uniform(2, 4))
            
            # 呼叫 API
            response = client.generate_content(prompt)
            text = response.text.strip()
            
            # 解析結果
            import re
            label_match = re.search(r'"Label"\s*:\s*"(POSITIVE|NEGATIVE)"', text)
            rationale_match = re.search(r'"Rationale"\s*:\s*"([^"]*)"', text)
            
            if label_match:
                # 計算總按讚數和總留言數
                total_likes = sum(r.get('按讚數', 0) for r in records)
                total_comments = len(records)
                
                result = {
                    "使用者": user_name,
                    "情感標籤": label_match.group(1),
                    "判斷依據": rationale_match.group(1) if rationale_match else "無判斷依據",
                    "整合留言內容": combined_content,
                    "平台": records[0].get('平台', 'Facebook'),
                    "日期": records[0].get('日期', ''),
                    "立委": legislator_name,
                    "總留言數": total_comments,
                    "總按讚數": total_likes
                }
                results.append(result)
                success_count += 1
                print(f"  [OK] {label_match.group(1)}")
            else:
                print("  [FAIL] 無法解析")
                fail_count += 1
        
        except Exception as e:
            print(f"  [ERROR] {str(e)[:100]}")
            fail_count += 1
        
        # 每 save_interval 位用戶儲存一次
        if len(results) >= save_interval:
            progress_file = os.path.join(progress_dir, f"batch_{batch_num:04d}.json")
            with open(progress_file, 'w', encoding='utf-8') as f:
                json.dump(results, f, ensure_ascii=False, indent=2)
            print(f"\n[PROGRESS] 已儲存批次 {batch_num}: {len(results)} 筆 -> {progress_file}")
            results = []
            batch_num += 1
    
    # 儲存剩餘結果
    if results:
        progress_file = os.path.join(progress_dir, f"batch_{batch_num:04d}.json")
        with open(progress_file, 'w', encoding='utf-8') as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        print(f"\n[PROGRESS] 已儲存批次 {batch_num}: {len(results)} 筆 -> {progress_file}")
    
    # 合併所有批次結果
    print("\n" + "=" * 60)
    print("合併所有批次結果...")
    all_results = []
    progress_files = sorted(glob.glob(os.path.join(progress_dir, "batch_*.json")))
    for pf in progress_files:
        with open(pf, 'r', encoding='utf-8') as f:
            batch_data = json.load(f)
            all_results.extend(batch_data)
    
    # 儲存最終結果
    output_file = os.path.join(output_dir, f"{legislator_name}.json")
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(all_results, f, ensure_ascii=False, indent=2)
    print(f"[SAVE] 已儲存最終結果: {len(all_results)} 筆 -> {output_file}")
    
    # 統計
    print("\n" + "=" * 60)
    print("分析完成!")
    print("=" * 60)
    print(f"成功: {success_count}")
    print(f"失敗: {fail_count}")
    if success_count + fail_count > 0:
        print(f"成功率: {success_count/(success_count+fail_count)*100:.1f}%")
    else:
        print("成功率: N/A (所有用戶已處理)")
    print(f"輸出位置: {output_dir}")
    print("=" * 60)

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description='重新分析立委資料')
    parser.add_argument('--legislator', type=str, required=True, help='立委姓名')
    parser.add_argument('--model', type=str, default='gemini-2.0-flash', help='Gemini 模型')
    parser.add_argument('--batch-size', type=int, default=50, help='批次大小')
    parser.add_argument('--max-users', type=int, default=None, help='最大用戶數(測試用)')
    
    args = parser.parse_args()
    
    reanalyze_legislator(
        legislator_name=args.legislator,
        model=args.model,
        batch_size=args.batch_size,
        max_users=args.max_users
    )
