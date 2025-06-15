import os
from pymongo import MongoClient
from config import get_mongo_config
from datetime import datetime

# 初始化 MongoDB 連接
client = None
db = None

def init_mongodb():
    """初始化 MongoDB 連接"""
    global client, db
    try:
        # 獲取配置
        mongo_conf = get_mongo_config()
        # 驗證配置
        if not mongo_conf['MONGODB_URI']:
            raise ValueError("MONGODB_URI is not configured")
        if not mongo_conf['MONGODB_DBNAME']:
            raise ValueError("MONGODB_DBNAME is not configured")
        
        # 建立連接 (使用優化參數)
        client = MongoClient(
            mongo_conf['MONGODB_URI'], 
            **mongo_conf.get('MONGODB_OPTIONS', {})
        )
        db = client[mongo_conf['MONGODB_DBNAME']]
        
        # 測試連接
        client.admin.command('ping')
        print(f"✅ 成功連接到 MongoDB: {mongo_conf['MONGODB_URI']}")
        return True
    except Exception as e:
        print(f"❌ MongoDB 連接錯誤: {e}")
        # 只有在開發環境才使用 fallback
        env = os.getenv('FLASK_ENV', 'development')
        if env == 'development':
            try:
                fallback_uri = 'mongodb://localhost:27017'
                fallback_db = 'legislator_recall'
                # 使用基礎連線參數
                fallback_options = {
                    'connectTimeoutMS': 30000,
                    'socketTimeoutMS': 45000,
                    'serverSelectionTimeoutMS': 30000,
                    'retryWrites': True
                }
                client = MongoClient(fallback_uri, **fallback_options)
                db = client[fallback_db]
                client.admin.command('ping')
                print(f"✅ 成功連接到本地 MongoDB: {fallback_uri}")
                return True
            except Exception as fallback_error:
                print(f"❌ 本地 MongoDB 也無法連接: {fallback_error}")
                print("💡 請確保本地 MongoDB 服務正在運行")
        else:
            print("❌ 生產環境：必須設置正確的 MONGODB_URI")

        # 連接失敗
        client = None
        db = None
        return False

# 初始化連接
init_mongodb()

# 1. 查詢某立委所有留言/新聞

def get_Crawler_data(legislator_name):
    if db is None:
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
        return None
    try:
        legislators_col = db['legislators']
        return legislators_col.find_one({'name': name})
    except Exception as e:
        print(f"Error getting legislator by name {name}: {e}")
        return None