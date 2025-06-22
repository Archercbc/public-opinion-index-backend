"""
直接連接 Railway MongoDB 並重建 legislators 集合的腳本
不使用 mongodump 和 mongorestore，直接使用 PyMongo 進行操作
這個腳本專門用於刪除並重建 legislators 集合
"""

import os
import sys
import time
import json
import datetime
from dotenv import load_dotenv
import pymongo
from bson import ObjectId, json_util

# 載入 .env 檔案中的環境變數
load_dotenv()

# 獲取 Railway MongoDB 連接資訊
RAILWAY_URI = os.environ.get('RAILWAY_URI', os.environ.get('RAILWAY_MONGODB_URI'))
RAILWAY_DBNAME = os.environ.get('RAILWAY_DBNAME', 'legislator_recall')

# 本地 MongoDB 資訊
LOCAL_URI = 'mongodb://localhost:27017'
LOCAL_DBNAME = 'legislator_recall'

# 批量處理大小
BATCH_SIZE = 20  # 每次處理的文檔數量

# 連接超時參數 - 用於增強連接穩定性
CONNECTION_OPTIONS = {
    'connectTimeoutMS': 30000,
    'socketTimeoutMS': 45000,
    'serverSelectionTimeoutMS': 30000,
    'waitQueueTimeoutMS': 30000,
    'retryWrites': True,
    'retryReads': True,
    'w': 1,
    'journal': True,
    'maxPoolSize': 10,
    'maxIdleTimeMS': 50000,
    'appName': 'legislators_rebuilder',
    'heartbeatFrequencyMS': 10000
}

def connect_mongodb(uri, db_name, options=None):
    """連接到 MongoDB 並返回客戶端和資料庫物件"""
    try:
        print(f"正在連接到 MongoDB: {uri}")
        if options is None:
            options = CONNECTION_OPTIONS
        client = pymongo.MongoClient(uri, **options)
        db = client[db_name]
        return client, db
    except Exception as e:
        print(f"❌ 連接 MongoDB 失敗: {str(e)}")
        return None, None

def validate_connection(uri, dbname):
    """驗證連接是否有寫入權限"""
    try:
        print("\n🔍 驗證 MongoDB 連接和權限...")
        client = pymongo.MongoClient(uri, **CONNECTION_OPTIONS)
        db = client[dbname]
        
        # 創建臨時集合
        test_collection_name = f"connection_test_{int(time.time())}"
        test_collection = db[test_collection_name]
        
        # 嘗試寫入一條記錄
        result = test_collection.insert_one({"test": "connection", "timestamp": datetime.datetime.now()})
        
        # 驗證寫入
        if result.inserted_id:
            print(f"✅ 成功寫入測試數據 (ID: {result.inserted_id})")
            
            # 清理測試集合
            test_collection.drop()
            print(f"✅ 已刪除測試集合 {test_collection_name}")
            
            return True
        else:
            print("❌ 無法寫入測試數據")
            return False
    except Exception as e:
        print(f"❌ 連接驗證失敗: {str(e)}")
        return False
    finally:
        if 'client' in locals():
            client.close()

def rebuild_legislators(local_db, railway_db):
    """刪除 Railway 上的 legislators 集合並重新上傳"""
    collection_name = 'legislators'
    try:
        print(f"🛠️ 正在重建集合 {collection_name}...")
        
        # 檢查本地集合是否存在
        if collection_name not in local_db.list_collection_names():
            print(f"❌ 本地資料庫中不存在集合 {collection_name}，無法重建")
            return 0, 0, 0
        
        # 刪除 Railway 上的集合
        if collection_name in railway_db.list_collection_names():
            railway_db[collection_name].drop()
            print(f"✅ 已刪除 Railway 上的集合 {collection_name}")
        
        # 獲取本地集合
        local_collection = local_db[collection_name]
        railway_collection = railway_db[collection_name]
        
        # 計算文檔數量
        doc_count = local_collection.count_documents({})
        print(f"📊 從本地上傳 {doc_count} 個文檔到 {collection_name}")
        
        if doc_count == 0:
            print(f"⚠️ 本地集合 {collection_name} 中沒有文檔，跳過")
            return 0, 0, 0
        
        # 批量上傳 - 一次讀取所有文檔避免游標問題
        processed = 0
        uploaded = 0
        errors = 0
        
        # 獲取所有文檔
        all_docs = list(local_collection.find({}))
        total_docs = len(all_docs)
        
        # 分批處理
        for i in range(0, total_docs, BATCH_SIZE):
            batch = all_docs[i:i+BATCH_SIZE]
            if batch:
                try:
                    # 直接插入
                    result = railway_collection.insert_many(batch)
                    processed += len(batch)
                    uploaded += len(result.inserted_ids)
                    
                    # 顯示進度
                    progress = min(100, processed / total_docs * 100)
                    print(f"\r📤 上傳進度: {progress:.1f}% ({processed}/{total_docs})", end="")
                except Exception as e:
                    errors += len(batch)
                    print(f"\n❌ 批量上傳失敗: {str(e)}")
        
        print(f"\n✅ 集合 {collection_name} 重建完成")
        return processed, uploaded, errors
    except Exception as e:
        print(f"❌ 重建集合 {collection_name} 時發生錯誤: {str(e)}")
        return 0, 0, 0

def create_legislators_index(railway_db):
    """為 legislators 集合檢查索引"""
    try:
        print("\n檢查 legislators 索引...")
        
        # 檢查現有索引
        existing_indexes = list(railway_db.legislators.list_indexes())
        name_index_exists = False
        
        for idx in existing_indexes:
            if 'name_1' in idx['name']:
                # 檢查是否和我們要創建的索引有衝突
                if 'unique' not in idx or not idx['unique']:
                    print(f"⚠️ 發現非唯一的 legislators.name 索引，先刪除它")
                    railway_db.legislators.drop_index('name_1')
                else:
                    name_index_exists = True
                    print("✅ legislators.name 唯一索引已存在")
        
        # 如果不存在，則創建
        if not name_index_exists:
            railway_db.legislators.create_index([("name", pymongo.ASCENDING)], unique=True)
            print("✅ 建立 legislators.name 索引 (唯一)")
            
        return True
    except Exception as e:
        print(f"⚠️ 創建索引時發生錯誤: {str(e)}")
        return False

def main():
    """主函數 - 僅重建 legislators 集合"""
    print("=" * 80)
    print("重建 Legislators 集合上傳到 Railway MongoDB".center(80))
    print("=" * 80)
    
    print(f"本地資料庫: {LOCAL_URI}/{LOCAL_DBNAME}")
    print(f"Railway資料庫: {RAILWAY_URI.split('@')[1] if '@' in RAILWAY_URI else RAILWAY_URI}/{RAILWAY_DBNAME}")
    print("=" * 80)
    
    # 驗證環境變數
    if not RAILWAY_URI:
        print("❌ 未設定 RAILWAY_URI 環境變數。請在 .env 檔案中設定。")
        sys.exit(1)
    
    # 驗證連接和權限
    if not validate_connection(RAILWAY_URI, RAILWAY_DBNAME):
        print("\n❌ 無法連接到 Railway MongoDB 或沒有寫入權限，請檢查連接字串和憑證。")
        sys.exit(1)
    
    # 連接本地資料庫
    local_client, local_db = connect_mongodb(LOCAL_URI, LOCAL_DBNAME)
    if local_client is None or local_db is None:
        print("❌ 無法連接到本地 MongoDB，請確保本地 MongoDB 服務已啟動。")
        sys.exit(1)
    
    # 連接 Railway 資料庫
    railway_client, railway_db = connect_mongodb(RAILWAY_URI, RAILWAY_DBNAME)
    if railway_client is None or railway_db is None:
        print("❌ 無法連接到 Railway MongoDB，請檢查連接字串。")
        if local_client:
            local_client.close()
        sys.exit(1)
    
    try:
        # 確認是否繼續
        print("\n⚠️ 此操作將刪除 Railway 上的 legislators 集合並重新上傳。是否繼續？")
        confirm = input("輸入 'yes' 確認重建: ").strip().lower()
        if confirm != 'yes':
            print("❌ 操作已取消。")
            return
        
        # 開始上傳
        print("\n🚀 開始重建 legislators 集合...")
        start_time = time.time()
        
        # 重建 legislators 集合
        processed, uploaded, errors = rebuild_legislators(local_db, railway_db)
        
        # 創建索引
        create_legislators_index(railway_db)
        
        end_time = time.time()
        duration = end_time - start_time
        
        print("\n" + "=" * 80)
        print(f"重建 legislators 集合完成! 處理 {processed} 文檔，成功上傳 {uploaded} 文檔，錯誤 {errors} 項")
        print(f"耗時: {duration:.2f} 秒")
        print("=" * 80)
        
    except Exception as e:
        print(f"\n❌ 操作過程中發生錯誤: {str(e)}")
    finally:
        # 關閉連接
        print("\n關閉所有資料庫連接")
        if local_client:
            local_client.close()
        if railway_client:
            railway_client.close()

if __name__ == "__main__":
    main()
