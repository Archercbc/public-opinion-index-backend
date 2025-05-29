import os
from pymongo import MongoClient
from config import get_mongo_config
from datetime import datetime

# 獲取 MongoDB 配置並添加錯誤處理
try:
    mongo_conf = get_mongo_config()

    # 驗證配置
    if not mongo_conf['MONGODB_URI']:
        raise ValueError("MONGODB_URI is not configured")

    if not mongo_conf['MONGODB_DBNAME']:
        raise ValueError("MONGODB_DBNAME is not configured")

    print(f"Connecting to MongoDB: {mongo_conf['MONGODB_URI']}")
    print(f"Database name: {mongo_conf['MONGODB_DBNAME']}")

    client = MongoClient(mongo_conf['MONGODB_URI'])
    db = client[mongo_conf['MONGODB_DBNAME']]

    # 測試連接
    client.admin.command('ping')
    print("MongoDB connection successful!")

except Exception as e:
    print(f"MongoDB connection error: {e}")
    print("Using fallback configuration...")

    # 使用備用配置
    fallback_uri = 'mongodb://localhost:27017'
    fallback_db = 'social_media_analyze'

    try:
        client = MongoClient(fallback_uri)
        db = client[fallback_db]
        print(f"Fallback connection successful: {fallback_uri}/{fallback_db}")
    except Exception as fallback_error:
        print(f"Fallback connection also failed: {fallback_error}")
        # 創建一個空的客戶端，讓應用可以啟動但會在實際使用時報錯
        client = None
        db = None

# 1. 查詢某立委所有留言/新聞

def get_legislator_data(legislator_name):
    if db is None:
        print("Database connection not available")
        return []

    try:
        crawler_col = db['Crawler_data']
        return list(crawler_col.find({'name': legislator_name}))
    except Exception as e:
        print(f"Error getting legislator data for {legislator_name}: {e}")
        return []

# 2. 寫入分析結果到 legislators

def update_legislator_analysis(legislator_name, analysis_results):
    if db is None:
        print("Database connection not available")
        return False

    try:
        legislators_col = db['legislators']
        result = legislators_col.update_one(
            {"name": legislator_name},
            {"$set": analysis_results},
            upsert=True
        )
        return result.acknowledged
    except Exception as e:
        print(f"Error updating legislator analysis for {legislator_name}: {e}")
        return False

# 3. 查詢立委基本資料

def get_legislator_by_name(name):
    if db is None:
        print("Database connection not available")
        return None

    try:
        legislators_col = db['legislators']
        return legislators_col.find_one({'name': name})
    except Exception as e:
        print(f"Error getting legislator by name {name}: {e}")
        return None