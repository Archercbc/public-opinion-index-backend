import os
import json
from asseccerios import db
from bson.objectid import ObjectId
from pymongo import UpdateOne
from datetime import datetime
from clean_mongo_datetime import clean_mongodb_date_fields

CLS_DATA_DIR = os.path.join(os.path.dirname(__file__), 'crawler', 'cls_data')
EMOTION_LABELS = ["anger", "joy", "sadness", "surprise", "disgust", "fear", "trust", "anticipation"]

def analyze_cls_data(data):
    # 此函數保持不變
    user_sentiment = {}
    for item in data:
        user = item.get('用戶')
        if not user:
            continue
        sentiment = item.get('情感標籤')
        if user not in user_sentiment:
            user_sentiment[user] = {'POSITIVE': 0, 'NEGATIVE': 0}
        if sentiment == 'POSITIVE':
            user_sentiment[user]['POSITIVE'] += 1
        elif sentiment == 'NEGATIVE':
            user_sentiment[user]['NEGATIVE'] += 1

    support_count = 0
    oppose_count = 0
    for stat in user_sentiment.values():
        if stat['POSITIVE'] > stat['NEGATIVE']:
            support_count += 1
        elif stat['NEGATIVE'] > stat['POSITIVE']:
            oppose_count += 1

    sentiment_stat = {
        "支持罷免人數": support_count,
        "反對罷免人數": oppose_count
    }

    emotion_stat = {label: 0 for label in EMOTION_LABELS}
    for item in data:
        emo = item.get('情緒')
        if emo in emotion_stat:
            emotion_stat[emo] += 1

    user_count = support_count + oppose_count

    return sentiment_stat, emotion_stat, user_count

def prepare_comment_bulk_operation(comment_data):
    """
    準備單條留言的 MongoDB 批量更新/插入操作。
    以 '用戶', '留言內容', '日期', '標題', 'source', 'name' 作為唯一識別。
    返回一個 pymongo.UpdateOne 對象。
    並確保 'legislator_id' 欄位被移除。
    """
    if '_id' in comment_data:
        if isinstance(comment_data['_id'], str):
            try:
                comment_data['_id'] = ObjectId(comment_data['_id'])
            except Exception:
                del comment_data['_id']
        elif not isinstance(comment_data['_id'], ObjectId):
            del comment_data['_id']

    # --- 新增的邏輯：移除 'legislator_id' 欄位 ---
    if 'legislator_id' in comment_data:
        del comment_data['legislator_id']
    # -----------------------------------------------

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

    for filename in json_files:
        legislator_name = filename.replace('.json', '')
        file_path = os.path.join(CLS_DATA_DIR, filename)

        legislator_doc = legislators_col.find_one({'name': legislator_name})
        if legislator_doc and 'processed_date' in legislator_doc:
            print(f"跳過檔案: {filename} (立委 '{legislator_name}' 的資料已於 {legislator_doc['processed_date'].strftime('%Y-%m-%d %H:%M:%S')} 處理過)")
            skipped_count += 1
            continue

        bulk_operations = []

        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            print(f"\n--- 處理檔案: {filename}，包含 {len(data)} 條留言 ---")

            for item in data:
                if 'name' not in item:
                    item['name'] = legislator_name
                bulk_operations.append(prepare_comment_bulk_operation(item))

            if bulk_operations:
                try:
                    result = db['Crawler_data'].bulk_write(bulk_operations, ordered=False)
                    print(f"批量處理結果：插入 {result.upserted_count} 條，更新 {result.modified_count} 條到 Crawler_data。")
                except Exception as bulk_e:
                    print(f"執行批量操作時發生錯誤 for {filename}: {bulk_e}")

            sentiment_stat, emotion_stat, user_count = analyze_cls_data(data)

            legislators_col.update_one(
                {'name': legislator_name},
                {'$set': {
                    '情感分析': sentiment_stat,
                    '情緒分析': emotion_stat,
                    '留言數': len(data),
                    '用戶數': user_count,
                    'processed_date': datetime.now()
                }},
                upsert=True
            )
            print(f"{legislator_name} 的統計數據和處理時間已更新到 legislators 集合。")
            print(f"留言數: {len(data)}，用戶數: {user_count}，情感: {sentiment_stat}，情緒: {emotion_stat}")
            processed_count += 1

        except json.JSONDecodeError as e:
            print(f"錯誤: 無法解析 JSON 檔案 {filename}: {e}")
        except Exception as e:
            print(f"處理檔案 {filename} 時發生未預期的錯誤: {e}")

    print(f"\n--- 處理完成！總計 {total_files} 個檔案，處理了 {processed_count} 個，跳過了 {skipped_count} 個 ---")


if __name__ == '__main__':
    main()