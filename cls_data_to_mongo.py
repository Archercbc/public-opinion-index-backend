import os
import json
from asseccerios import db
from bson.objectid import ObjectId
from pymongo import UpdateOne
from datetime import datetime, timedelta # 新增導入 timedelta
from collections import Counter
import re # 新增導入 re for regex

# 定義一個通用的日期清理函數，用於處理單個文檔中的日期欄位
def clean_document_dates(document):
    """
    清理單個文檔中的日期欄位，將它們轉換為 datetime 對象。
    會檢查常見的日期欄位名稱和多種相對時間描述。
    """
    date_fields_to_check = ['日期', 'date', 'created_at'] # 根據你的數據可能存在的日期欄位

    for field in date_fields_to_check:
        if field in document and isinstance(document[field], str):
            original_date_str = document[field]
            cleaned_date_str = original_date_str

            # 移除 "(已編輯)"，包括多個空格的情況
            cleaned_date_str = re.sub(r' \(已\s*編輯\)', '', cleaned_date_str).strip()

            new_date = None
            try:
                now = datetime.now() # 以當前時間作為基準

                match_years = re.match(r'(\d+)\s*年前', cleaned_date_str)
                match_months = re.match(r'(\d+)\s*個月前', cleaned_date_str)
                match_weeks = re.match(r'(\d+)\s*週前', cleaned_date_str)
                match_days = re.match(r'(\d+)\s*天前', cleaned_date_str)
                match_hours = re.match(r'(\d+)\s*小時前', cleaned_date_str)
                match_minutes = re.match(r'(\d+)\s*分鐘前', cleaned_date_str)
                match_seconds = re.match(r'(\d+)\s*秒前', cleaned_date_str)
                # 新增不帶「前」字的匹配
                match_days2 = re.match(r'(\d+)\s*天', cleaned_date_str)
                match_hours2 = re.match(r'(\d+)\s*小時', cleaned_date_str)
                match_minutes2 = re.match(r'(\d+)\s*分鐘', cleaned_date_str)
                match_seconds2 = re.match(r'(\d+)\s*秒', cleaned_date_str)
                
                if match_years:
                    years_ago = int(match_years.group(1))
                    new_date = now - timedelta(days=years_ago * 365) # 簡化處理，不考慮閏年
                elif match_months:
                    months_ago = int(match_months.group(1))
                    new_date = now - timedelta(days=months_ago * 30) # 簡化處理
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
                elif match_days2: # 優先於天數處理，因為週數是天數的倍數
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
                    # 如果不是相對時間描述，嘗試直接解析為標準日期格式
                    try:
                        # 嘗試 ISO 8601 格式，例如 "2023-01-15T12:30:00Z" 或 "2023-01-15 12:30:00"
                        if 'T' in cleaned_date_str or ':' in cleaned_date_str:
                             new_date = datetime.fromisoformat(cleaned_date_str.replace('Z', '+00:00'))
                        # 嘗試 "YYYY-MM-DD"
                        elif cleaned_date_str.count('-') == 2 and len(cleaned_date_str) == 10:
                            new_date = datetime.strptime(cleaned_date_str, '%Y-%m-%d')
                        # 其他格式可以繼續添加...
                    except ValueError:
                        new_date = None # 確實無法解析
                        
            except Exception as e:
                print(f"警告: 無法解析相對時間 '{cleaned_date_str}' (源: '{original_date_str}') - {e}")
                new_date = None
            
            # 將處理後的 datetime 對象存回 document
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
    if '_id' in comment_data:
        if isinstance(comment_data['_id'], str):
            try:
                comment_data['_id'] = ObjectId(comment_data['_id'])
            except Exception:
                del comment_data['_id']
        elif not isinstance(comment_data['_id'], ObjectId):
            del comment_data['_id']

    if 'legislator_id' in comment_data:
        del comment_data['legislator_id']

    query_filter = {
        '用戶': comment_data.get('用戶'),
        '留言內容': comment_data.get('留言內容'),
        '日期': comment_data.get('日期'),
        '標題': comment_data.get('標題'),
        'source': comment_data.get('source'),
        'name': comment_data.get('name')
    }
    query_filter = {k: v for k, v in query_filter.items() if v is not None}

    return UpdateOne(
        query_filter,
        {'$set': comment_data},
        upsert=True
    )

def main():
    if db is None:
        print("錯誤: 無法連接到 MongoDB。請檢查 asseccerios.py。")
        return

    json_files = sorted([f for f in os.listdir(CLS_DATA_DIR) if f.endswith('.json')])

    legislators_col = db['legislators']

    processed_count = 0
    skipped_count = 0
    total_files = len(json_files)

    print(f"--- 開始處理 {total_files} 個立委資料檔案 ---")
    reprocess_threshold_days = 3

    for filename in json_files:
        legislator_name = filename.replace('.json', '')
        file_path = os.path.join(CLS_DATA_DIR, filename)

        legislator_doc = legislators_col.find_one({'name': legislator_name})
        
        # --- 修改跳過檔案的邏輯 ---
        needs_reprocessing = False
        if legislator_doc and 'processed_date' in legislator_doc and \
           isinstance(legislator_doc['processed_date'], datetime):
            
            # 將 processed_date 的時分秒歸零，只比較日期部分
            processed_date_only = legislator_doc['processed_date'].replace(hour=0, minute=0, second=0, microsecond=0)
            
            # 計算從處理日期到現在經過的天數
            days_since_last_process = (datetime.now().replace(hour=0, minute=0, second=0, microsecond=0) - processed_date_only).days

            if days_since_last_process < reprocess_threshold_days:
                print(f"跳過檔案: {filename} (立委 '{legislator_name}' 的資料已於 {legislator_doc['processed_date'].strftime('%Y-%m-%d %H:%M:%S')} 處理過，距離上次處理 {days_since_last_process} 天，在重新處理閾值 {reprocess_threshold_days} 天內)")
                skipped_count += 1
                continue
            else:
                needs_reprocessing = True
                print(f"重新處理檔案: {filename} (立委 '{legislator_name}' 的資料已於 {legislator_doc['processed_date'].strftime('%Y-%m-%d %H:%M:%S')} 處理過，距離上次處理 {days_since_last_process} 天，已超過重新處理閾值 {reprocess_threshold_days} 天)")
        else:
            print(f"處理新檔案: {filename}")
        # ------------------------

        bulk_operations = []

        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            print(f"\n--- 處理檔案: {filename}，包含 {len(data)} 條留言 ---")

            for item in data:
                # --- 正確調用 clean_document_dates 函數 ---
                # 使用定義在當前文件中的 clean_document_dates 函數
                item = clean_document_dates(item) 
                # ----------------------------------------
                if 'name' not in item:
                    item['name'] = legislator_name
                bulk_operations.append(prepare_comment_bulk_operation(item))

            if bulk_operations:
                try:
                    result = db['Crawler_data'].bulk_write(bulk_operations, ordered=False)
                    print(f"批量處理結果：插入 {result.upserted_count} 條，更新 {result.modified_count} 條到 Crawler_data。")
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
                    'processed_date': datetime.now() # 更新處理時間為現在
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

    print(f"\n--- 處理完成！總計 {total_files} 個檔案，處理了 {processed_count} 個，跳過了 {skipped_count} 個 ---")


if __name__ == '__main__':
    main()