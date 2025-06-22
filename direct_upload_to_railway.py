"""
直接連接 Railway MongoDB 並上傳資料的腳本
不使用 mongodump 和 mongorestore，直接使用 PyMongo 進行操作
這個腳本會更快速地將本地資料上傳到 Railway，並包含更好的錯誤處理和進度顯示
"""

import os
import sys
import time
import json
import datetime
import argparse  # 添加參數解析支持
from dotenv import load_dotenv
import pymongo
from bson import ObjectId, json_util
import concurrent.futures

# 載入 .env 檔案中的環境變數
load_dotenv()

# 解析命令行參數
parser = argparse.ArgumentParser(description='智能上傳資料到 Railway MongoDB')
parser.add_argument('--rebuild', type=str, help='指定要刪除後重建的集合名稱，例如 legislators')
args = parser.parse_args()

# 獲取 Railway MongoDB 連接資訊
RAILWAY_URI = os.environ.get('RAILWAY_URI', os.environ.get('RAILWAY_MONGODB_URI'))
RAILWAY_DBNAME = os.environ.get('RAILWAY_DBNAME', 'legislator_recall')

# 本地 MongoDB 資訊
LOCAL_URI = 'mongodb://localhost:27017'
LOCAL_DBNAME = 'legislator_recall'

# 批量處理大小
BATCH_SIZE = 100  # 每次處理的文檔數量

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
    'appName': 'direct_railway_uploader',
    'heartbeatFrequencyMS': 10000
}

def connect_mongodb(uri, db_name, options=None):
    """連接到 MongoDB 並返回客戶端和資料庫物件"""
    try:
        print(f"正在連接到 MongoDB: {uri}")
        if options is None:
            options = CONNECTION_OPTIONS

        client = pymongo.MongoClient(uri, **options)
        client.admin.command('ping')  # 測試連接
        db = client[db_name]
        print(f"✅ 成功連接到 MongoDB 資料庫: {db_name}")
        return client, db
    except Exception as e:
        print(f"❌ 連接到 MongoDB 失敗: {str(e)}")
        return None, None

def get_collection_stats(db, collection_name):
    """獲取集合的文檔數量和大小"""
    try:
        stats = db.command("collStats", collection_name)
        return {
            "count": stats.get("count", 0),
            "size": stats.get("size", 0),
            "avgObjSize": stats.get("avgObjSize", 0)
        }
    except Exception as e:
        print(f"⚠️ 無法獲取集合 {collection_name} 的統計資訊: {str(e)}")
        # 嘗試直接計數
        try:
            count = db[collection_name].count_documents({})
            return {"count": count, "size": "未知", "avgObjSize": "未知"}
        except:
            return {"count": "未知", "size": "未知", "avgObjSize": "未知"}

def format_size(size_bytes):
    """將位元組格式化為人類可讀的大小"""
    if not isinstance(size_bytes, (int, float)):
        return str(size_bytes)
    
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if size_bytes < 1024 or unit == 'TB':
            return f"{size_bytes:.2f} {unit}"
        size_bytes /= 1024

def upload_collection(local_db, railway_db, collection_name, batch_size=BATCH_SIZE):
    """智能上傳一個集合的資料到 Railway，只上傳新的或變更的文檔"""
    try:
        local_collection = local_db[collection_name]
        railway_collection = railway_db[collection_name]
        
        # 獲取集合統計資訊
        local_stats = get_collection_stats(local_db, collection_name)
        railway_stats = get_collection_stats(railway_db, collection_name)
        
        total_local_docs = local_stats["count"]
        total_railway_docs = railway_stats["count"]
        
        print(f"📊 集合 {collection_name}: 本地 {total_local_docs} 個文檔, Railway {total_railway_docs} 個文檔")
        
        if not isinstance(total_local_docs, int):
            print(f"⚠️ 無法獲取本地 {collection_name} 的文檔數量，使用完整上傳模式")
            return upload_collection_full(local_db, railway_db, collection_name, batch_size)
        
        if total_local_docs == 0:
            print(f"⚠️ 本地集合 {collection_name} 中沒有文檔，跳過")
            return 0, 0, 0
        
        # 執行增量上傳
        return upload_collection_incremental(local_db, railway_db, collection_name, batch_size)
    
    except Exception as e:
        print(f"❌ 上傳集合 {collection_name} 時發生錯誤: {str(e)}")
        return 0, 0, 0

def upload_collection_incremental(local_db, railway_db, collection_name, batch_size=BATCH_SIZE):
    """增量上傳方法，只上傳新的或變更的文檔"""
    try:
        local_collection = local_db[collection_name]
        railway_collection = railway_db[collection_name]
        
        print(f"🔍 正在分析集合 {collection_name} 的差異...")
        
        # 獲取本地文檔ID列表
        local_ids = set()
        local_id_to_doc = {}
        
        # 創建本地文檔索引
        print(f"正在索引本地文檔...")
        for doc in local_collection.find({}, {"_id": 1, "updated_at": 1, "created_at": 1}):
            doc_id = str(doc["_id"])
            local_ids.add(doc_id)
            local_id_to_doc[doc_id] = doc
        
        # 獲取Railway文檔ID列表
        railway_ids = set()
        railway_id_to_updated_at = {}
        
        # 創建Railway文檔索引
        print(f"正在索引Railway文檔...")
        for doc in railway_collection.find({}, {"_id": 1, "updated_at": 1, "created_at": 1}):
            doc_id = str(doc["_id"])
            railway_ids.add(doc_id)
            
            # 記錄更新時間，用於比較
            if "updated_at" in doc:
                railway_id_to_updated_at[doc_id] = doc["updated_at"]
            elif "created_at" in doc:
                railway_id_to_updated_at[doc_id] = doc["created_at"]
        
        # 計算需要新增和更新的文檔
        new_ids = local_ids - railway_ids
        common_ids = local_ids.intersection(railway_ids)
        
        # 計算需要更新的文檔 (有updated_at且本地版本較新)
        update_ids = set()
        for doc_id in common_ids:
            local_doc = local_id_to_doc[doc_id]
            
            # 有updated_at欄位，判斷是否需要更新
            if "updated_at" in local_doc and doc_id in railway_id_to_updated_at:
                if local_doc["updated_at"] > railway_id_to_updated_at[doc_id]:
                    update_ids.add(doc_id)
        
        # 顯示分析結果
        print(f"📊 分析結果:")
        print(f"  - 本地文檔: {len(local_ids)} 個")
        print(f"  - Railway文檔: {len(railway_ids)} 個")
        print(f"  - 新增文檔: {len(new_ids)} 個")
        print(f"  - 更新文檔: {len(update_ids)} 個")
        
        if len(new_ids) == 0 and len(update_ids) == 0:
            print(f"✅ 集合 {collection_name} 已同步，無需更新")
            return 0, 0, 0
        
        # 開始處理新增文檔
        processed = 0
        uploaded = 0
        errors = 0
        
        if new_ids:
            print(f"\n📤 正在上傳 {len(new_ids)} 個新文檔...")
            new_ids_list = list(new_ids)
            
            # 分批處理新增文檔
            for i in range(0, len(new_ids_list), batch_size):
                batch_ids = new_ids_list[i:i+batch_size]
                batch_docs = list(local_collection.find({"_id": {"$in": [ObjectId(id_str) for id_str in batch_ids]}}))
                
                if batch_docs:
                    try:
                        result = railway_collection.insert_many(batch_docs, ordered=False)
                        processed += len(batch_docs)
                        uploaded += len(result.inserted_ids)
                    except pymongo.errors.BulkWriteError as bwe:
                        processed += len(batch_docs)
                        uploaded += bwe.details.get('nInserted', 0)
                        errors += len(bwe.details.get('writeErrors', []))
                        print(f"\n⚠️ 批量插入部分失敗: 成功 {bwe.details.get('nInserted', 0)}, 失敗 {len(bwe.details.get('writeErrors', []))}")
                    except Exception as e:
                        errors += len(batch_docs)
                        print(f"\n❌ 上傳批次失敗: {str(e)}")
                
                # 顯示進度
                progress = min(100, (i + len(batch_ids)) / len(new_ids_list) * 100)
                print(f"\r📤 新文檔上傳進度: {progress:.1f}% ({i + len(batch_ids)}/{len(new_ids_list)})", end="")
            
            print()  # 換行
        
        # 處理更新文檔
        if update_ids:
            print(f"\n🔄 正在更新 {len(update_ids)} 個已變更文檔...")
            update_ids_list = list(update_ids)
            
            for i in range(0, len(update_ids_list), batch_size):
                batch_ids = update_ids_list[i:i+batch_size]
                batch_docs = list(local_collection.find({"_id": {"$in": [ObjectId(id_str) for id_str in batch_ids]}}))
                
                for doc in batch_docs:
                    try:
                        result = railway_collection.replace_one({"_id": doc["_id"]}, doc)
                        processed += 1
                        if result.modified_count > 0:
                            uploaded += 1
                        elif result.matched_count == 0:
                            errors += 1
                    except Exception as e:
                        errors += 1
                        print(f"\n❌ 更新文檔失敗 (_id: {doc['_id']}): {str(e)}")
                
                # 顯示進度
                progress = min(100, (i + len(batch_ids)) / len(update_ids_list) * 100)
                print(f"\r🔄 更新文檔進度: {progress:.1f}% ({i + len(batch_ids)}/{len(update_ids_list)})", end="")
            
            print()  # 換行
        
        return processed, uploaded, errors
    
    except Exception as e:
        print(f"❌ 增量上傳過程中發生錯誤: {str(e)}")
        return 0, 0, 0

def upload_collection_full(local_db, railway_db, collection_name, batch_size=BATCH_SIZE):
    """完整上傳方法，用於首次上傳或無法進行增量上傳時"""
    try:
        local_collection = local_db[collection_name]
        railway_collection = railway_db[collection_name]
        
        # 獲取集合統計資訊
        stats = get_collection_stats(local_db, collection_name)
        total_docs = stats["count"]
        
        if not isinstance(total_docs, int):
            print(f"⚠️ 無法獲取 {collection_name} 的文檔數量，改用遍歷方式")
            # 使用計數器來計算文檔數量
            cursor = local_collection.find()
            docs = list(cursor)
            total_docs = len(docs)
            
            if total_docs == 0:
                print(f"⚠️ 集合 {collection_name} 中沒有文檔，跳過")
                return 0, 0, 0

            print(f"📊 集合 {collection_name}: {total_docs} 個文檔")
            
            # 不清空目標集合，改用替換策略
            print(f"正在使用完整替換策略...")
            
            # 批量上傳
            processed = 0
            uploaded = 0
            errors = 0
            
            if total_docs > 0:
                for i in range(0, total_docs, batch_size):
                    batch = docs[i:i+batch_size]
                    if batch:
                        try:
                            # 創建一個帶有_id的批量寫入操作
                            bulk_operations = []
                            for doc in batch:
                                bulk_operations.append(
                                    pymongo.ReplaceOne(
                                        {"_id": doc["_id"]}, 
                                        doc, 
                                        upsert=True
                                    )
                                )
                            
                            result = railway_collection.bulk_write(bulk_operations)
                            processed += len(batch)
                            uploaded += result.upserted_count + result.modified_count
                        except Exception as e:
                            errors += len(batch)
                            print(f"\n❌ 批量替換失敗: {str(e)}")
                    
                    progress = min(100, (i + len(batch)) / total_docs * 100)
                    print(f"\r📤 上傳進度: {progress:.1f}% ({i + len(batch)}/{total_docs})", end="")
            
            print()  # 換行
            return processed, uploaded, errors
        
        # 如果能獲取到文檔數量
        print(f"📊 集合 {collection_name}: {total_docs} 個文檔, 大小: {format_size(stats['size'])}")
        
        if total_docs == 0:
            print(f"⚠️ 集合 {collection_name} 中沒有文檔，跳過")
            return 0, 0, 0
        
        # 分批處理
        processed = 0
        uploaded = 0
        errors = 0
        
        cursor = local_collection.find({}).batch_size(batch_size)
        
        # 分批上傳
        current_batch = []
        
        for doc in cursor:
            current_batch.append(doc)
            processed += 1
            
            # 當批次達到指定大小時上傳
            if len(current_batch) >= batch_size:
                try:
                    # 使用批量替換操作
                    bulk_operations = []
                    for doc in current_batch:
                        bulk_operations.append(
                            pymongo.ReplaceOne(
                                {"_id": doc["_id"]}, 
                                doc, 
                                upsert=True
                            )
                        )
                    
                    result = railway_collection.bulk_write(bulk_operations)
                    uploaded += result.upserted_count + result.modified_count
                except Exception as e:
                    errors += len(current_batch)
                    print(f"\n❌ 上傳批次失敗: {str(e)}")
                
                # 清空當前批次
                current_batch = []
                
                # 顯示進度
                progress = min(100, processed / total_docs * 100)
                print(f"\r📤 上傳進度: {progress:.1f}% ({processed}/{total_docs})", end="")
        
        # 處理最後一批
        if current_batch:
            try:
                bulk_operations = []
                for doc in current_batch:
                    bulk_operations.append(
                        pymongo.ReplaceOne(
                            {"_id": doc["_id"]}, 
                            doc, 
                            upsert=True
                        )
                    )
                
                result = railway_collection.bulk_write(bulk_operations)
                uploaded += result.upserted_count + result.modified_count
            except Exception as e:
                errors += len(current_batch)
                print(f"\n❌ 上傳最後批次失敗: {str(e)}")
        
        print()  # 換行
        return processed, uploaded, errors
    except Exception as e:
        print(f"❌ 上傳集合 {collection_name} 時發生錯誤: {str(e)}")
        return 0, 0, 0

def create_indexes(railway_db):
    """在 Railway 上創建必要的索引"""
    print("\n正在創建索引...")
    try:
        # 先檢查現有的索引，並根據需要刪除或跳過
        
        # 確保 legislators 集合的索引
        try:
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
        except Exception as e:
            print(f"⚠️ 處理 legislators 索引時發生錯誤: {str(e)}")
        
        # 確保 crawler_data 集合的索引
        try:
            railway_db.crawler_data.create_index([("name", pymongo.ASCENDING)])
            print("✅ 建立 crawler_data.name 索引")
        except Exception as e:
            print(f"⚠️ crawler_data.name 索引錯誤: {str(e)}")
            
        try:
            railway_db.crawler_data.create_index([("date", pymongo.ASCENDING)])
            print("✅ 建立 crawler_data.date 索引")
        except Exception as e:
            print(f"⚠️ crawler_data.date 索引錯誤: {str(e)}")
            
        try:
            railway_db.crawler_data.create_index([("name", pymongo.ASCENDING), ("date", pymongo.ASCENDING)])
            print("✅ 建立 crawler_data.name_date 複合索引")
        except Exception as e:
            print(f"⚠️ crawler_data.name_date 索引錯誤: {str(e)}")
        
        # 確保 all_data 集合的索引
        if "all_data" in railway_db.list_collection_names():
            try:
                railway_db.all_data.create_index([("name", pymongo.ASCENDING)])
                print("✅ 建立 all_data.name 索引")
            except Exception as e:
                print(f"⚠️ all_data.name 索引錯誤: {str(e)}")
                
            try:
                railway_db.all_data.create_index([("date", pymongo.ASCENDING)])
                print("✅ 建立 all_data.date 索引")
            except Exception as e:
                print(f"⚠️ all_data.date 索引錯誤: {str(e)}")
                
            try:
                railway_db.all_data.create_index([("name", pymongo.ASCENDING), ("date", pymongo.ASCENDING)])
                print("✅ 建立 all_data.name_date 複合索引")
            except Exception as e:
                print(f"⚠️ all_data.name_date 索引錯誤: {str(e)}")
        
        print("✅ 索引創建完成")
    except Exception as e:
        print(f"❌ 創建索引時發生錯誤: {str(e)}")
        return True
    except Exception as e:
        print(f"❌ 創建索引時發生錯誤: {str(e)}")
        return False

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

def rebuild_collection(local_db, railway_db, collection_name):
    """刪除 Railway 上的集合並重新上傳"""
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
        
        # 批量上傳 - 重寫邏輯避免游標問題
        processed = 0
        uploaded = 0
        errors = 0
        batch_size = min(BATCH_SIZE, max(10, doc_count // 20))  # 根據總數調整批次大小
        
        # 獲取所有文檔一次性讀入內存
        all_docs = list(local_collection.find({}))
        total_docs = len(all_docs)
        
        # 分批處理
        for i in range(0, total_docs, batch_size):
            batch = all_docs[i:i+batch_size]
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

def main():
    """主函數"""
    print("=" * 80)
    print("智能上傳資料到 Railway MongoDB".center(80))
    print("=" * 80)
    
    # 顯示重建模式的信息
    if args.rebuild:
        print(f"📢 重建模式: 將刪除並重新上傳集合 '{args.rebuild}'")
        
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
        # 獲取本地集合列表
        local_collections = local_db.list_collection_names()
        railway_collections = railway_db.list_collection_names()
        
        if not local_collections:
            print("⚠️ 本地資料庫中沒有集合，無需上傳。")
            return
        
        print(f"\n📂 找到 {len(local_collections)} 個本地集合, {len(railway_collections)} 個 Railway 集合")
        
        # 顯示本地與Railway集合比較
        print("\n集合比較:")
        all_collections = sorted(set(local_collections) | set(railway_collections))
        
        for coll in all_collections:
            local_exists = coll in local_collections
            railway_exists = coll in railway_collections
            
            local_stats = get_collection_stats(local_db, coll) if local_exists else {"count": 0, "size": 0}
            railway_stats = get_collection_stats(railway_db, coll) if railway_exists else {"count": 0, "size": 0}
            
            status = ""
            if local_exists and railway_exists:
                if local_stats["count"] > railway_stats["count"]:
                    status = "➕ 需要上傳新文檔"
                elif local_stats["count"] < railway_stats["count"]:
                    status = "⚠️ Railway 文檔較多"
                else:
                    status = "✓ 文檔數量相同"
            elif local_exists:
                status = "🆕 本地集合，需要完整上傳"
            else:
                status = "⚠️ 僅存在於 Railway"
            
            print(f"  - {coll}: 本地 {local_stats['count']} 文檔，Railway {railway_stats['count']} 文檔 ({status})")
        
        # 確認是否繼續
        print("\n⚠️ 此操作將智能上傳變更的資料。是否繼續？")
        confirm = input("輸入 'yes' 確認上傳: ").strip().lower()
        if confirm != 'yes':
            print("❌ 操作已取消。")
            return
        
        # 開始上傳
        print("\n🚀 開始智能上傳資料...")
        start_time = time.time()
        
        total_processed = 0
        total_uploaded = 0
        total_errors = 0
        
        # 優先處理關鍵集合
        priority_collections = ['legislators', 'crawler_data', 'all_data']
        other_collections = [c for c in local_collections if c not in priority_collections]
        
        # 按優先順序排序集合
        ordered_collections = []
        for coll in priority_collections:
            if coll in local_collections:
                ordered_collections.append(coll)
        ordered_collections.extend(other_collections)
          # 上傳每個集合
        for collection_name in ordered_collections:
            print(f"\n正在處理集合: {collection_name}")
            
            # 檢查是否需要重建集合
            if args.rebuild and collection_name == args.rebuild:
                processed, uploaded, errors = rebuild_collection(local_db, railway_db, collection_name)
                total_processed += processed
                total_uploaded += uploaded
                total_errors += errors
                continue
                print(f"🛠️ 正在重建集合 {collection_name}...")
                try:
                    # 刪除現有集合
                    railway_db[collection_name].drop()
                    print(f"✅ 集合 {collection_name} 已刪除")
                except Exception as e:
                    print(f"❌ 刪除集合 {collection_name} 時發生錯誤: {str(e)}")
                    continue  # 跳過到下一個集合
            
            processed, uploaded, errors = upload_collection(local_db, railway_db, collection_name)
            
            total_processed += processed
            total_uploaded += uploaded
            total_errors += errors
            
            if processed > 0:
                print(f"✅ 集合 {collection_name} 處理完成: 處理 {processed} 文檔，上傳 {uploaded} 文檔，錯誤 {errors} 項")
            else:
                print(f"ℹ️ 集合 {collection_name} 無需更新")
        
        # 創建索引
        create_indexes(railway_db)
        
        # 顯示結果
        elapsed_time = time.time() - start_time
        print("\n" + "=" * 80)
        print(f"智能上傳完成! 處理 {total_processed} 文檔，成功上傳 {total_uploaded} 文檔，錯誤 {total_errors} 項")
        print(f"耗時: {elapsed_time:.2f} 秒")
        print("=" * 80)
        
    except Exception as e:
        print(f"❌ 上傳過程中發生錯誤: {str(e)}")
    finally:
        # 關閉連接
        if 'local_client' in locals() and local_client:
            local_client.close()
        if 'railway_client' in locals() and railway_client:
            railway_client.close()
        print("\n已關閉所有資料庫連接")

if __name__ == "__main__":
    main()
    print("\n使用說明:")
    print("- 一般使用: python direct_upload_to_railway.py")
    print("- 重建集合: python direct_upload_to_railway.py --rebuild legislators")
    print("           這會刪除遠端資料庫的指定集合並重新上傳本地資料")
