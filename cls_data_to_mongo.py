import os
import json
from backend.asseccerios import db

CLS_DATA_DIR = os.path.join(os.path.dirname(__file__), 'crawler', 'cls_data')
EMOTION_LABELS = ["anger", "joy", "sadness", "surprise", "disgust", "fear", "trust", "anticipation"]

def analyze_cls_data(data):
    # 1. 用戶立場統計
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
        # 平手不計入

    sentiment_stat = {
        "支持罷免人數": support_count,
        "反對罷免人數": oppose_count
    }

    # 2. 情緒統計（仍以留言為單位）
    emotion_stat = {label: 0 for label in EMOTION_LABELS}
    for item in data:
        emo = item.get('情緒')
        if emo in emotion_stat:
            emotion_stat[emo] += 1

    # 3. 用戶數（同 sentiment_stat）
    user_count = support_count + oppose_count

    return sentiment_stat, emotion_stat, user_count

def main():
    for filename in os.listdir(CLS_DATA_DIR):
        if filename.endswith('.json'):
            name = filename.replace('.json', '')
            with open(os.path.join(CLS_DATA_DIR, filename), 'r', encoding='utf-8') as f:
                data = json.load(f)
            sentiment_stat, emotion_stat, user_count = analyze_cls_data(data)
            db['legislators'].update_one(
                {'name': name},
                {'$set': {
                    '情感分析': sentiment_stat,
                    '情緒分析': emotion_stat,
                    '留言數': len(data),
                    '用戶數': user_count
                }},
                upsert=True
            )
            print(f"{name} 已更新，留言數: {len(data)}，用戶數: {user_count}，情感: {sentiment_stat}，情緒: {emotion_stat}")

if __name__ == '__main__':
    main()