import os
import json
import argparse
from asseccerios import db
from bson.objectid import ObjectId
from pymongo import UpdateOne
from datetime import datetime, timedelta
from collections import Counter
import re

# 命令列參數支援
def parse_arguments():
    """解析命令列參數"""
    parser = argparse.ArgumentParser(description='MongoDB 資料存儲工具')
    parser.add_argument('--legislators', nargs='+', 
                       help='指定處理特定立委 (預設: 處理所有立委)')
    parser.add_argument('--force-reprocess', action='store_true',
                       help='強制重新處理所有資料')
    parser.add_argument('--quiet', action='store_true',
                       help='減少輸出訊息')
    return parser.parse_args()

# --- Configuration: Max allowed future days for dates (to filter obviously wrong future dates) ---
# Example: If set to 1, today and tomorrow are considered valid. Any date beyond tomorrow will be considered invalid.
ALLOW_FUTURE_DAYS = 1
# --- END Configuration ---

# Define a general date cleaning function to process date fields in a single document
def clean_document_dates(document):
    """
    Cleans date fields in a single document, converting them to datetime objects.
    Checks common date field names and various relative time descriptions.
    """
    # Date fields that might exist in your data. Ensure these fields contain date info.
    date_fields_to_check = ['日期', 'date', 'created_at']

    for field in date_fields_to_check:
        if field in document and isinstance(document[field], str):
            original_date_str = document[field]
            cleaned_date_str = original_date_str

            # Remove "(已編輯)" including multiple spaces
            cleaned_date_str = re.sub(r'\s*\(已\s*編輯\)\s*', '', cleaned_date_str).strip()

            new_date = None
            now = datetime.now() # Base current time
            
            # Define max allowed date based on configuration
            max_allowed_date = now + timedelta(days=ALLOW_FUTURE_DAYS)

            # Prioritize relative time descriptions with "前" (more precise)
            match_years = re.match(r'(\d+)\s*年前', cleaned_date_str)
            match_months = re.match(r'(\d+)\s*個月前', cleaned_date_str)
            match_weeks = re.match(r'(\d+)\s*週前', cleaned_date_str)
            match_days = re.match(r'(\d+)\s*天前', cleaned_date_str)
            match_hours = re.match(r'(\d+)\s*小時前', cleaned_date_str)
            match_minutes = re.match(r'(\d+)\s*分鐘前', cleaned_date_str)
            match_seconds = re.match(r'(\d+)\s*秒前', cleaned_date_str)
            
            # Then handle relative time descriptions without "前" (e.g., Facebook's "1 小時")
            match_days2 = re.match(r'(\d+)\s*天', cleaned_date_str)
            match_hours2 = re.match(r'(\d+)\s*小時', cleaned_date_str)
            match_minutes2 = re.match(r'(\d+)\s*分鐘', cleaned_date_str)
            match_seconds2 = re.match(r'(\d+)\s*秒', cleaned_date_str)
            
            try:
                if cleaned_date_str == "剛剛":
                    new_date = now
                elif cleaned_date_str == "昨天":
                    new_date = now - timedelta(days=1)
                elif match_years:
                    years_ago = int(match_years.group(1))
                    new_date = now - timedelta(days=years_ago * 365) 
                elif match_months:
                    months_ago = int(match_months.group(1))
                    new_date = now - timedelta(days=months_ago * 30) 
                elif match_weeks:
                    weeks_ago = int(match_weeks.group(1))
                    new_date = now - timedelta(weeks=weeks_ago)
                elif match_days:
                    days_ago = int(match_days.group(1))
                    new_date = now - timedelta(days=days_ago)
                elif match_hours:
                    hours_ago = int(match_hours.group(1))
                    new_date = now - timedelta(hours=hours_ago)
                elif match_minutes:
                    minutes_ago = int(match_minutes.group(1))
                    new_date = now - timedelta(minutes=minutes_ago)
                elif match_seconds:
                    seconds_ago = int(match_seconds.group(1))
                    new_date = now - timedelta(seconds=seconds_ago)
                elif match_days2: 
                    days_ago = int(match_days2.group(1))
                    new_date = now - timedelta(days=days_ago)
                elif match_hours2:
                    hours_ago = int(match_hours2.group(1))
                    new_date = now - timedelta(hours=hours_ago)
                elif match_minutes2:
                    minutes_ago = int(match_minutes2.group(1))
                    new_date = now - timedelta(minutes=minutes_ago)
                elif match_seconds2:
                    seconds_ago = int(match_seconds2.group(1))
                    new_date = now - timedelta(seconds=seconds_ago)
                else:
                    # Attempt to parse absolute date formats
                    date_formats = [
                        '%Y-%m-%dT%H:%M:%S.%fZ',  
                        '%Y-%m-%dT%H:%M:%SZ',     
                        '%Y-%m-%d %H:%M:%S',      
                        '%Y/%m/%d %H:%M:%S',      
                        '%Y-%m-%d %H:%M',         
                        '%Y/%m/%d %H:%M',         
                        '%Y-%m-%d',               
                        '%Y/%m/%d',               
                        '%m/%d/%Y %H:%M:%S',      
                        '%m/%d/%Y',               
                    ]
                    
                    for fmt in date_formats:
                        try:
                            new_date = datetime.strptime(cleaned_date_str, fmt)
                            break 
                        except ValueError:
                            continue 
                    
                    if new_date is None: 
                        # Try ISO 8601 with timezone info
                        try:
                            new_date = datetime.fromisoformat(cleaned_date_str.replace('Z', '+00:00'))
                        except ValueError:
                            pass 
                        
            except Exception as e:
                # Catch all parsing exceptions
                new_date = None
            
            # --- Future date check ---
            if new_date is not None and new_date > max_allowed_date:
                print(f"警告: 發現明顯未來日期 '{original_date_str}' ({new_date.strftime('%Y-%m-%d %H:%M:%S')})，已將其設為 None。")
                new_date = None
            # --- End future date check ---

            if new_date is None:
                print(f"警告: 無法解析日期 '{original_date_str}'，已將其設為 None。")
            
            document[field] = new_date

    return document

CLS_DATA_DIR = os.path.join(os.path.dirname(__file__), 'crawler', 'cls_data')
EMOTION_LABELS = ["anger", "joy", "sadness", "surprise", "disgust", "fear", "trust", "anticipation", "neutral"]

def analyze_cls_data(data):
    user_sentiment = {}
    for item in data:
        user = item.get('用戶')
        if not user:
            continue
        sentiment = item.get('情感標籤')
        if not sentiment:
            sentiment = item.get('sentiment')

        if user not in user_sentiment:
            user_sentiment[user] = {'POSITIVE': 0, 'NEGATIVE': 0}
        
        if isinstance(sentiment, str):
            sentiment_upper = sentiment.upper()
            if sentiment_upper in ['POSITIVE', '正面', '1', '反對罷免', '反對']:
                user_sentiment[user]['POSITIVE'] += 1
            elif sentiment_upper in ['NEGATIVE', '負面', '0', '支持罷免', '支持']:
                user_sentiment[user]['NEGATIVE'] += 1

    support_count = 0
    oppose_count = 0
    for stat in user_sentiment.values():
        if stat['POSITIVE'] > stat['NEGATIVE']:
            oppose_count += 1
        elif stat['NEGATIVE'] > stat['POSITIVE']:
            support_count += 1

    sentiment_stat = {
        "支持罷免人數": support_count,
        "反對罷免人數": oppose_count
    }

    overall_emotion_stat = {label: 0 for label in EMOTION_LABELS}
    positive_emotions = {label: 0 for label in EMOTION_LABELS}
    negative_emotions = {label: 0 for label in EMOTION_LABELS}

    for item in data:
        emo = item.get('情緒')
        if not emo:
            emo = item.get('emotion')
        
        sentiment = item.get('情感標籤')
        if not sentiment:
            sentiment = item.get('sentiment')

        if emo:
            if isinstance(emo, str):
                emotion_key = emo.lower()
                if emotion_key in overall_emotion_stat:
                    overall_emotion_stat[emotion_key] += 1
                
                if isinstance(sentiment, str):
                    sentiment_upper = sentiment.upper()
                    if sentiment_upper in ['POSITIVE', '正面', '1', '反對罷免', '反對']:
                        if emotion_key in positive_emotions:
                            positive_emotions[emotion_key] += 1
                    elif sentiment_upper in ['NEGATIVE', '負面', '0', '支持罷免', '支持']:
                        if emotion_key in negative_emotions:
                            if emotion_key in negative_emotions:
                                negative_emotions[emotion_key] += 1
            
            elif isinstance(emo, dict):
                for emotion_key, score in emo.items():
                    emotion_key_lower = emotion_key.lower()
                    if emotion_key_lower in overall_emotion_stat:
                        overall_emotion_stat[emotion_key_lower] += score
                    
                    if isinstance(sentiment, str):
                        sentiment_upper = sentiment.upper()
                        if sentiment_upper in ['POSITIVE', '正面', '1', '反對罷免', '反對']:
                            if emotion_key_lower in positive_emotions:
                                positive_emotions[emotion_key_lower] += score
                        elif sentiment_upper in ['NEGATIVE', '負面', '0', '支持罷免', '支持']:
                            if emotion_key_lower in negative_emotions:
                                negative_emotions[emotion_key_lower] += score

    user_count = support_count + oppose_count

    return sentiment_stat, {
        "overall": overall_emotion_stat,
        "positive": positive_emotions,
        "negative": negative_emotions
    }, user_count

def prepare_comment_bulk_operation(comment_data):
    # Ensure _id is handled if it exists and is valid, otherwise remove it to avoid
    # trying to upsert with a non-existent _id or creating a new one incorrectly.
    if '_id' in comment_data:
        if isinstance(comment_data['_id'], str):
            try:
                comment_data['_id'] = ObjectId(comment_data['_id'])
            except Exception:
                # If it's a string but not a valid ObjectId, delete it
                del comment_data['_id']
        elif not isinstance(comment_data['_id'], ObjectId):
            # If it's not a string or ObjectId, delete it
            del comment_data['_id']

    # Remove legislator_id as it's not used for matching and might not exist in source
    if 'legislator_id' in comment_data:
        del comment_data['legislator_id']

    # --- MODIFIED: Use specific fields for matching ---
    query_filter = {
        '標題': comment_data.get('標題'),
        '留言內容': comment_data.get('留言內容'),
        '日期': comment_data.get('日期'),
        '用戶': comment_data.get('用戶')
    }
    # --- END MODIFIED ---

    # Remove any None values from the query filter to avoid matching on null
    # For example, if '日期' becomes None after clean_document_dates.
    query_filter = {k: v for k, v in query_filter.items() if v is not None}

    # If the _id field is still present (meaning it was a valid ObjectId from source),
    # prioritize matching by _id for existing documents.
    # This prevents creating duplicates if _id is truly unique across all records.
    if '_id' in comment_data:
        return UpdateOne(
            {'_id': comment_data['_id']}, # Match by _id if available
            {'$set': comment_data},
            upsert=True
        )
    else:
        # Otherwise, use the composite key defined in query_filter
        return UpdateOne(
            query_filter,
            {'$set': comment_data},
            upsert=True
        )


def main():
    args = parse_arguments()  # 解析命令列參數

    if db is None:
        print("錯誤: 無法連接到 MongoDB。請檢查 asseccerios.py。")
        return

    json_files = sorted([f for f in os.listdir(CLS_DATA_DIR) if f.endswith('.json')])

    # 根據命令列參數篩選立委檔案
    if args.legislators:
        filtered_files = []
        for filename in json_files:
            legislator_name = filename.replace('.json', '')
            if legislator_name in args.legislators:
                filtered_files.append(filename)
        json_files = filtered_files
        if not args.quiet:
            print(f"已篩選立委: {', '.join(args.legislators)}")

    legislators_col = db['legislators']

    processed_count = 0
    # skipped_count = 0 # 移除跳過計數器
    total_files = len(json_files)

    if not args.quiet:
        print(f"--- 開始處理 {total_files} 個立委資料檔案 ---")
    # reprocess_threshold_days = 3 # 移除閾值設定

    for filename in json_files:
        legislator_name = filename.replace('.json', '')
        file_path = os.path.join(CLS_DATA_DIR, filename)

        # legislator_doc = legislators_col.find_one({'name': legislator_name}) # 移除此行，因為不再檢查處理時間
        
        # --- 移除跳過檔案的邏輯 ---
        # 整個 if/else 區塊都被移除，現在每個檔案都會被處理
        print(f"正在處理檔案: {filename}")
        # ------------------------

        bulk_operations = []

        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            print(f"\n--- 處理檔案: {filename}，包含 {len(data)} 條留言 ---")

            for item in data:
                item = clean_document_dates(item) 
                if 'name' not in item:
                    item['name'] = legislator_name
                bulk_operations.append(prepare_comment_bulk_operation(item))

            if bulk_operations:
                try:
                    result = db['crawler_data'].bulk_write(bulk_operations, ordered=False)
                    print(f"批量處理結果：插入 {result.upserted_count} 條，更新 {result.modified_count} 條到 crawler_data。")
                except Exception as bulk_e:
                    print(f"執行批量操作時發生錯誤 for {filename}: {bulk_e}")

            sentiment_stat, emotion_analysis_results, user_count = analyze_cls_data(data)

            legislators_col.update_one(
                {'name': legislator_name},
                {'$set': {
                    '情感分析': sentiment_stat,
                    '情緒分析': emotion_analysis_results,
                    '留言數': len(data),
                    '用戶數': user_count,
                    'processed_date': datetime.now() # 仍會更新處理時間，但不再用它來跳過檔案
                }},
                upsert=True
            )
            print(f"{legislator_name} 的統計數據和處理時間已更新到 legislators 集合。")
            print(f"留言數: {len(data)}，用戶數: {user_count}")
            print(f"情感分析: {sentiment_stat}")
            print(f"情緒分析 (總體): {emotion_analysis_results['overall']}")
            print(f"情緒分析 (正面): {emotion_analysis_results['positive']}")
            print(f"情緒分析 (負面): {emotion_analysis_results['negative']}")
            processed_count += 1

        except json.JSONDecodeError as e:
            print(f"錯誤: 無法解析 JSON 檔案 {filename}: {e}")
        except Exception as e:
            print(f"處理檔案 {filename} 時發生未預期的錯誤: {e}")

    # print(f"\n--- 處理完成！總計 {total_files} 個檔案，處理了 {processed_count} 個，跳過了 {skipped_count} 個 ---") # 移除跳過計數器的顯示
    print(f"\n--- 處理完成！總計 {total_files} 個檔案，處理了 {processed_count} 個 ---") # 更新總結信息


if __name__ == '__main__':
    main()