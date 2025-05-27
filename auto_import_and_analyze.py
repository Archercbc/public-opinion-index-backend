import json
from backend.asseccerios import db, get_legislator_data

# 1. 讀取立委基本資料
with open('./data/now_legislator_info.json', 'r', encoding='utf-8') as f:
    legislator_info_list = json.load(f)

# 2. 讀取罷免資料
with open('./data/recall_data_selenium.json', 'r', encoding='utf-8') as f:
    recall_list = json.load(f)

# 3. 建立 recall 資料的查詢字典（用姓名對應）
recall_dict = {item['姓名']: item for item in recall_list if '姓名' in item}

# 4. 情感/情緒分析 function
EMOTION_LABELS = ["快樂", "生氣", "悲傷", "驚訝", "厭惡", "恐懼", "信任", "期待"]

def analyze_sentiment_and_emotion(data):
    sentiment_stat = {
        "支持罷免人數": sum(1 for item in data if item.get('情感標籤') == '支持'),
        "反對罷免人數": sum(1 for item in data if item.get('情感標籤') == '反對')
    }
    emotion_stat = {label: 0 for label in EMOTION_LABELS}
    for item in data:
        emo = item.get('情緒')
        if emo in emotion_stat:
            emotion_stat[emo] += 1
    return sentiment_stat, emotion_stat

# 5. 合併並寫入 MongoDB
for info in legislator_info_list:
    name = info['name']
    # 取得該立委所有留言/新聞
    data = get_legislator_data(name)
    # 分析情感/情緒
    sentiment_stat, emotion_stat = analyze_sentiment_and_emotion(data)
    # 取得罷免資料
    recall_data = recall_dict.get(name, {})
    # 合併所有欄位
    merged = dict(info)  # 立委基本資料
    merged['情感分析'] = sentiment_stat
    merged['情緒分析'] = emotion_stat
    merged['recall_data'] = recall_data
    # 寫入 MongoDB
    db['legislators'].update_one(
        {'name': name},
        {'$set': merged},
        upsert=True
    )
    print(f"已寫入/更新 {name}")

print("所有立委資料已合併並寫入 MongoDB。") 