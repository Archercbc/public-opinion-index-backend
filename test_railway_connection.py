"""
測試 Railway MongoDB 連接的腳本
用於確認連接是否正常並自動建立索引
"""

import os
import sys
import pymongo
from pymongo import MongoClient
from pymongo.errors import ConnectionFailure, ServerSelectionTimeoutError
from dotenv import load_dotenv
from config import get_mongo_config

# 載入環境變數
load_dotenv()

def test_railway_connection():
    """測試 Railway MongoDB 連接"""
    print("測試 Railway MongoDB 連接...")
    
    # 獲取 MongoDB 連接配置
    mongo_config = get_mongo_config()
    mongodb_uri = mongo_config['MONGODB_URI']
    mongodb_dbname = mongo_config['MONGODB_DBNAME']
    mongodb_options = mongo_config['MONGODB_OPTIONS']
    
    try:
        # 連接到 MongoDB
        print(f"正在連接到 Railway MongoDB: {mongodb_uri}")
        client = MongoClient(mongodb_uri, **mongodb_options)
        
        # 測試連接
        client.admin.command('ping')
        print(f"✅ Railway MongoDB 連接成功!")
        
        # 顯示數據庫信息
        db = client[mongodb_dbname]
        collections = db.list_collection_names()
        print(f"資料庫 '{mongodb_dbname}' 中有 {len(collections)} 個集合")
        
        if collections:
            print("集合列表:")
            for i, coll in enumerate(collections, 1):
                count = db[coll].count_documents({})
                print(f"  {i}. {coll} ({count} 個文檔)")
        
        # 顯示索引信息
        print("\n索引信息:")
        for coll in collections:
            indexes = list(db[coll].list_indexes())
            print(f"集合 '{coll}' 有 {len(indexes)} 個索引")
        
        # 確認是否自動建立索引
        print("\n是否需要建立索引? (y/n)")
        choice = input().strip().lower()
        if choice == 'y':
            print("正在導入 ensure_indexes 模組...")
            try:
                import ensure_indexes
                ensure_indexes.ensure_indexes()
            except ImportError:
                print("❌ 無法導入 ensure_indexes 模組，請確保 ensure_indexes.py 存在")
            except Exception as e:
                print(f"❌ 建立索引時發生錯誤: {str(e)}")
        
        client.close()
        print("MongoDB 連接已關閉")
        return True
    
    except ConnectionFailure as e:
        print(f"❌ Railway MongoDB 連接失敗: {str(e)}")
    except ServerSelectionTimeoutError as e:
        print(f"❌ Railway MongoDB 連接超時: {str(e)}")
    except Exception as e:
        print(f"❌ 發生未知錯誤: {str(e)}")
    
    print("MongoDB 連接已關閉")
    return False

if __name__ == "__main__":
    # 確保 FLASK_CONFIG 設定為 railway
    if os.environ.get('FLASK_CONFIG', '').lower() != 'railway':
        print("⚠️ 環境變數 FLASK_CONFIG 不是 'railway'")
        print("當前 FLASK_CONFIG =", os.environ.get('FLASK_CONFIG', '未設定'))
        print("是否要臨時將 FLASK_CONFIG 設定為 'railway'? (y/n)")
        choice = input().strip().lower()
        if choice == 'y':
            os.environ['FLASK_CONFIG'] = 'railway'
            print("已將 FLASK_CONFIG 臨時設定為 'railway'")
        else:
            print("請在 .env 檔案中設定 FLASK_CONFIG=railway 後再運行此腳本")
            sys.exit(1)
    
    success = test_railway_connection()
    sys.exit(0 if success else 1)
