#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
重新分析 data/legislators_json 或 MongoDB crawler_data
使用現有的提示詞 (knowledge_r5_acc_0.8400.txt)

邏輯：以「用戶」為單位，每位用戶一次 API 呼叫。
- 輸入：按 用戶 分組，每組包含該用戶所有留言
- 處理：將該用戶所有留言合併成一個 prompt，呼叫 Gemini 得到一個 Label
- 輸出：每位用戶一筆結果 (使用者, 情感標籤, 判斷依據, ...)
"""

import os
import re
import json
import glob
import time
import random
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed
from threading import Lock, Event
import google.generativeai as genai
from dotenv import load_dotenv
from prompt_builder import build_enhanced_prompt

PLACEHOLDER_PHRASES = (
    "簡潔說明判斷依據，包含語氣和修辭分析",
    "請依實際分析填寫",
    "請根據留言內容",
    "請依留言內容撰寫",
)


def _sanitize_rationale(s):
    if not s or not isinstance(s, str):
        return ""
    s = s.strip()
    for p in PLACEHOLDER_PHRASES:
        if p in s:
            return ""
    return s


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


def _fetch_parent_content(coll, target, parent_comment_id=None, parent_user=None):
    """
    從 MongoDB 查詢父留言內容。reply_path 不含 content，需透過 comment_id 查詢。
    若有 parent_comment_id 則精確匹配；否則 fallback 以 user_name 查該用戶最新留言。
    """
    if coll is None or (not parent_comment_id and not parent_user):
        return None
    try:
        if parent_comment_id:
            parent_doc = coll.find_one(
                {"target": target, "comments_history.comment_id": parent_comment_id},
                {"comments_history": 1}
            )
            if parent_doc:
                for cmt in parent_doc.get("comments_history", []):
                    if isinstance(cmt, dict) and cmt.get("comment_id") == parent_comment_id:
                        cnt = cmt.get("content", cmt.get("留言內容", "") or "").strip()
                        if cnt:
                            return cnt
                        break
        if parent_user:
            parent_doc = coll.find_one(
                {"target": target, "user_name": parent_user, "comments_history": {"$exists": True, "$ne": []}},
                {"comments_history": 1}
            )
            if parent_doc and parent_doc.get("comments_history"):
                last_c = parent_doc["comments_history"][-1]
                if isinstance(last_c, dict):
                    return (last_c.get("content", last_c.get("留言內容", "")) or "").strip()
    except Exception:
        pass
    return None


def format_comments_from_mongo_doc(doc, coll=None, platform_filter='youtube'):
    """
    從 MongoDB crawler_data 文件提取留言內容。
    先過濾：最外層 platform 非 youtube 者整份略過；通過後再取底下 platform 符合的留言。
    若 coll 有傳入且留言有 reply_path，會查詢父留言內容並以「上文：...」形式併入。
    不加入日期，AI 判斷時不需要。
    """
    if platform_filter:
        doc_platform = (doc.get('platform') or '').strip().lower()
        if doc_platform != platform_filter.lower():
            return ""
    parts = []
    target = doc.get('target', '')
    for c in doc.get('comments_history', []):
        if not isinstance(c, dict):
            continue
        cmt_platform = (c.get('platform') or '').strip().lower()
        if platform_filter and cmt_platform != platform_filter.lower():
            continue
        content = (c.get('content', c.get('留言內容', '')) or '').strip()
        if not content:
            continue
        reply_path = c.get('reply_path') or []
        if coll is not None and reply_path and isinstance(reply_path[0], dict):
            parent_info = reply_path[0]
            parent_id = parent_info.get('comment_id')
            parent_user = parent_info.get('user_name')
            parent_content = _fetch_parent_content(coll, target, parent_id, parent_user)
            if parent_content:
                content = f"上文：{parent_content[:300]}{'...' if len(parent_content) > 300 else ''}\n{content}"
        parts.append(content)
    if not parts:
        return ""
    return "\n\n".join(parts)


def reanalyze_from_mongodb(mongo_uri=None, date_from='2025-01-01', date_to='2025-08-31', platform='youtube',
                           api_concurrent=4, max_docs=None):
    """
    從 MongoDB crawler_data 讀取並重新分析
    一次處理一個立委，該立委下 5 個 API 並發分析
    rate limit: A→B→C→重試A→停止並保存
    """
    try:
        from pymongo import MongoClient
    except ImportError:
        print("[FAIL] 需安裝 pymongo: pip install pymongo")
        return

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

    mongo_uri = mongo_uri or os.getenv('MONGO_URI', 'mongodb://localhost:27017/')
    uri_display = mongo_uri[:30] + '...' if len(mongo_uri) > 35 else mongo_uri
    print(f"[INFO] MongoDB URI: {uri_display}")
    raw = os.getenv('GEMINI_API_KEY') or os.getenv('GEMINI_API_KEYS', '')
    api_key = (raw.split(',')[0] if raw else '').strip().strip('"\'')
    if not api_key:
        print("[FAIL] 找不到 GEMINI_API_KEY")
        return

    genai.configure(api_key=api_key)
    models = ['gemini-2.5-flash', 'gemini-2.0-flash', 'gemini-2.0-flash-lite']
    model_idx = [0]
    a_retried = [False]
    model_lock = Lock()
    stop_event = Event()

    print("[INFO] 連線 MongoDB...")
    try:
        client = MongoClient(mongo_uri, serverSelectionTimeoutMS=10000)
        client.admin.command('ping')
        print("[OK] MongoDB 連線成功")
    except Exception as e:
        print(f"[FAIL] MongoDB 連線失敗: {e}")
        return

    db_name = os.getenv('MONGODB_DBNAME', os.getenv('MONGODB_ATLAS_DBNAME', 'legislator_recall'))
    db = client[db_name]
    coll_names = db.list_collection_names()
    print(f"[INFO] 資料庫 {db_name} 的集合: {coll_names[:10]}{'...' if len(coll_names) > 10 else ''}")
    if 'crawler_data' not in coll_names:
        print("[WARN] 此資料庫無 crawler_data。若資料在本地，請用 --mongo-uri mongodb://localhost:27017/")
    coll = db['crawler_data']
    total_in_coll = coll.count_documents({})
    print(f"[INFO] crawler_data 總筆數: {total_in_coll:,}")

    query = {
        'target_type': 'legislator',
        'platform': {'$regex': f'^{re.escape(platform)}$', '$options': 'i'},
        '日期': {'$gte': date_from, '$lte': date_to}
    }
    cursor = coll.find(query)
    if max_docs:
        cursor = cursor.limit(max_docs)
    docs = list(cursor)
    print(f"[INFO] 篩選後筆數 (target_type=legislator, platform={platform}, 日期 {date_from}~{date_to}): {len(docs):,}")

    if len(docs) == 0:
        sample = coll.find_one({})
        if sample:
            print("[DEBUG] 集合範例欄位:", list(sample.keys())[:15])
            print("[DEBUG] platform:", sample.get('platform'), "| target_type:", sample.get('target_type'), "| 日期:", sample.get('日期'))
            for tt in coll.distinct('target_type', {'target_type': {'$exists': True}})[:5]:
                print(f"  target_type: {tt}")
            for p in coll.distinct('platform', {'platform': {'$exists': True}})[:5]:
                print(f"  platform: {p}")
        else:
            print("[DEBUG] crawler_data 為空。嘗試其他集合...")
            for cn in coll_names[:5]:
                c = db[cn]
                n = c.count_documents({})
                if n > 0:
                    s = c.find_one({})
                    print(f"  {cn}: {n} 筆, 範例欄位: {list(s.keys())[:8] if s else []}")
        client.close()
        print("[EXIT] 無符合條件資料，結束")
        return

    client.close()

    groups = {}
    for doc in docs:
        user_name = doc.get('user_name', doc.get('用戶', doc.get('使用者', '')))
        target = doc.get('target', '')
        if not user_name or not target:
            continue
        key = (user_name, target)
        if key not in groups:
            groups[key] = []
        groups[key].append(doc)

    by_target = {}
    for (user_name, target), group_docs in groups.items():
        if target not in by_target:
            by_target[target] = []
        by_target[target].append((user_name, group_docs))

    print(f"[INFO] 有效分組: {len(groups):,} 組 (user,target), 共 {len(by_target)} 位立委")
    if not by_target:
        print("[EXIT] 無有效 user_name/target，結束")
        return

    base_dir = os.path.normpath(os.path.join(script_dir, ".."))
    output_dir = os.path.join(base_dir, "data", "yt")
    progress_dir = os.path.join(base_dir, "processed", "reanalysis_progress", "yt")
    os.makedirs(output_dir, exist_ok=True)
    os.makedirs(progress_dir, exist_ok=True)

    def is_rate_limit(e):
        s = str(e).lower()
        return '429' in s or 'rate' in s or 'quota' in s or 'resource' in s

    def on_rate_limit():
        with model_lock:
            idx = model_idx[0]
            if idx < 2:
                model_idx[0] += 1
                print(f"\n[RATE LIMIT] 切換至 {models[model_idx[0]]}")
                return False
            if not a_retried[0]:
                model_idx[0] = 0
                a_retried[0] = True
                print("\n[RATE LIMIT] C 觸限，回 A 重試")
                return False
            print("\n[RATE LIMIT] A 重試仍觸限，停止執行並保存")
            stop_event.set()
            return True

    def process_one(user_name, target, group_docs):
        if stop_event.is_set():
            return None
        combined_parts = []
        total_comments = 0
        total_likes = 0
        for d in group_docs:
            formatted = format_comments_from_mongo_doc(d, coll, platform_filter=platform)
            if formatted:
                combined_parts.append(formatted)
            for c in d.get('comments_history', []):
                total_comments += 1
                total_likes += c.get('like_count', c.get('按讚數', 0)) or 0
        combined_content = "\n\n".join(combined_parts)
        if not combined_content.strip():
            return None
        first_date = group_docs[0].get('日期', '')
        platform_val = group_docs[0].get('platform', 'youtube')

        for _ in range(4):
            if stop_event.is_set():
                return None
            with model_lock:
                m = models[model_idx[0]]
            try:
                gm = genai.GenerativeModel(m)
                prompt = build_enhanced_prompt(
                    combined_content, user_name, target,
                    positive_party="國民黨", negative_party="民進黨"
                )
                time.sleep(random.uniform(3, 5))
                response = gm.generate_content(prompt)
                text = response.text.strip()
                label_match = re.search(r'"Label"\s*:\s*"(POSITIVE|NEGATIVE)"', text)
                rationale_match = re.search(r'"Rationale"\s*:\s*"([^"]*)"', text)
                rationale_raw = _sanitize_rationale(rationale_match.group(1) if rationale_match else "")
                if label_match:
                    return {
                        "使用者": user_name,
                        "情感標籤": label_match.group(1),
                        "判斷依據": rationale_raw,
                        "整合留言內容": combined_content,
                        "平台": platform_val,
                        "日期": first_date,
                        "立委": target,
                        "總留言數": total_comments,
                        "總按讚數": total_likes
                    }
            except Exception as e:
                if is_rate_limit(e):
                    if on_rate_limit():
                        return None
                else:
                    return None
        return None

    def save_results(results_by_target):
        for target, arr in results_by_target.items():
            out_path = os.path.join(output_dir, f"{target}.json")
            prog_path = os.path.join(progress_dir, f"{target}.json")
            with open(out_path, 'w', encoding='utf-8') as f:
                json.dump(arr, f, ensure_ascii=False, indent=2)
            with open(prog_path, 'w', encoding='utf-8') as f:
                json.dump(arr, f, ensure_ascii=False, indent=2)
            print(f"[SAVE] {target}: {len(arr)} 筆 -> {out_path}")

    total_success = 0
    total_fail = 0
    results_by_target = {}

    for target, tasks in by_target.items():
        if stop_event.is_set():
            break
        print(f"\n{'='*50}\n立委: {target} ({len(tasks)} 組用戶, {api_concurrent} 並發)\n{'='*50}")
        target_results = []
        target_lock = Lock()
        done = [0]
        fail = [0]

        def run_one(t):
            u, g = t
            if stop_event.is_set():
                return
            r = process_one(u, g[0].get('target', target), g)
            if r:
                with target_lock:
                    target_results.append(r)
                    done[0] += 1
                    if len(target_results) % 5 == 0:
                        save_results({target: target_results})
                        print(f"  [PROGRESS] 已暫存 {len(target_results)} 筆 -> {os.path.join(progress_dir, target + '.json')}")
                safe = u.encode('cp950', 'replace').decode('cp950')
                print(f"  [OK] {safe} -> {r['情感標籤']}")
            else:
                with target_lock:
                    fail[0] += 1
                if not stop_event.is_set():
                    safe = u.encode('cp950', 'replace').decode('cp950')
                    print(f"  [FAIL] {safe}")

        with ThreadPoolExecutor(max_workers=api_concurrent) as ex:
            fs = [ex.submit(run_one, t) for t in tasks]
            for f in as_completed(fs):
                try:
                    f.result()
                except Exception as e:
                    print(f"[ERROR] {e}")
                if stop_event.is_set():
                    for x in fs:
                        x.cancel()
                    break

        if target_results:
            results_by_target[target] = target_results
            save_results({target: target_results})
        total_success += done[0]
        total_fail += fail[0]

        if stop_event.is_set():
            print("\n[STOP] 因 rate limit 停止，已保存既有結果")
            break

    save_results(results_by_target)
    print("\n" + "=" * 60)
    print(f"完成。成功: {total_success}, 失敗: {total_fail}")
    print("=" * 60)


def reanalyze_legislator(legislator_name, model='gemini-2.5-flash', batch_size=50, max_users=None):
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
    labeled_dir = os.path.join(base_dir, "..", "labeled")
    input_file = os.path.join(labeled_dir, "legislators_json", f"{legislator_name}.json")
    output_dir = os.path.join(labeled_dir)
    progress_dir = os.path.join(base_dir, "processed", "reanalysis_progress", legislator_name)
    
    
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
            label_match = re.search(r'"Label"\s*:\s*"(POSITIVE|NEGATIVE)"', text)
            rationale_match = re.search(r'"Rationale"\s*:\s*"([^"]*)"', text)
            
            if label_match:
                total_likes = sum(r.get('按讚數', 0) for r in records)
                total_comments = len(records)
                rationale_raw = _sanitize_rationale(rationale_match.group(1) if rationale_match else "")
                result = {
                    "使用者": user_name,
                    "情感標籤": label_match.group(1),
                    "判斷依據": rationale_raw or "無判斷依據",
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
    parser.add_argument('--source', type=str, choices=['json', 'mongodb'], default='json',
                        help='資料來源: json=backend/labeled/legislators_json, mongodb=crawler_data')
    parser.add_argument('--legislator', type=str, help='立委姓名 (json 模式必填)')
    parser.add_argument('--model', type=str, default='gemini-2.5-flash', help='Gemini 模型 (json 模式)')
    parser.add_argument('--batch-size', type=int, default=50, help='批次大小')
    parser.add_argument('--max-users', type=int, default=None, help='最大用戶數(測試用)')
    parser.add_argument('--mongo-uri', type=str, default=None, help='MongoDB URI (mongodb 模式)')
    parser.add_argument('--date-from', type=str, default='2025-01-01', help='日期起 (mongodb)')
    parser.add_argument('--date-to', type=str, default='2025-08-31', help='日期迄 (mongodb)')
    parser.add_argument('--platform', type=str, default='youtube', help='平台篩選 (mongodb)')
    parser.add_argument('--api-concurrent', type=int, default=4, help='每立委同時 API 數 (mongodb)')
    parser.add_argument('--max-docs', type=int, default=None, help='最大文件數 (mongodb 測試用)')

    args = parser.parse_args()

    if args.source == 'mongodb':
        reanalyze_from_mongodb(
            mongo_uri=args.mongo_uri,
            date_from=args.date_from,
            date_to=args.date_to,
            platform=args.platform,
            api_concurrent=args.api_concurrent,
            max_docs=args.max_docs
        )
    else:
        if not args.legislator:
            parser.error('--legislator 必填 (json 模式)')
        reanalyze_legislator(
            legislator_name=args.legislator,
            model=args.model,
            batch_size=args.batch_size,
            max_users=args.max_users
        )
