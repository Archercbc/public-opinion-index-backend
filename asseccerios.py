import os
from pymongo import MongoClient
from backend.config import get_mongo_config
from datetime import datetime

mongo_conf = get_mongo_config()
client = MongoClient(mongo_conf['MONGODB_URI'])
db = client[mongo_conf['MONGODB_DBNAME']]

# 1. 查詢某立委所有留言/新聞

def get_legislator_data(legislator_name):
    crawler_col = db['Crawler_data']
    return list(crawler_col.find({'name': legislator_name}))

# 2. 寫入分析結果到 legislators

def update_legislator_analysis(legislator_name, sentiment_stat, emotion_stat):
    legislators_col = db['legislators']
    legislators_col.update_one(
        {"name": legislator_name},
        {"$set": {
            "情感分析": sentiment_stat,
            "情緒分析": emotion_stat,
            "last_updated": datetime.now()
        }}
    )

# 3. 查詢立委基本資料

def get_legislator_by_name(legislator_name):
    legislators_col = db['legislators']
    return legislators_col.find_one({'name': legislator_name})

# 4. 取得所有立委名稱清單

def get_legislator_names():
    legislators_col = db['legislators']
    return [doc['name'] for doc in legislators_col.find({}, {'name': 1, '_id': 0})]

# 5. 取得某立委的情感/情緒分析統計

def get_legislator_sentiment_stats(legislator_name):
    legislators_col = db['legislators']
    doc = legislators_col.find_one({'name': legislator_name}, {'情感分析': 1, '情緒分析': 1, '_id': 0})
    if doc:
        return {
            '情感分析': doc.get('情感分析', {}),
            '情緒分析': doc.get('情緒分析', {})
        }
    return None 