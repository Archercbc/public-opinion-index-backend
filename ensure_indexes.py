import pymongo
import os
import sys
from dotenv import load_dotenv
from config import get_mongo_config

# 載入環境變數
load_dotenv()

def ensure_indexes():
    """確保所有必要的索引都在 MongoDB 上建立"""
    print("開始建立 MongoDB 索引...")
    
    # 獲取 MongoDB 連接配置
    mongo_config = get_mongo_config()
    mongodb_uri = mongo_config['MONGODB_URI']
    mongodb_dbname = mongo_config['MONGODB_DBNAME']
    mongodb_options = mongo_config['MONGODB_OPTIONS']
    
    try:
        # 連接到 MongoDB
        client = pymongo.MongoClient(mongodb_uri, **mongodb_options)
        db = client[mongodb_dbname]
        
        # 顯示連接信息
        print(f"已連接到 MongoDB: {mongodb_uri}")
        print(f"使用資料庫: {mongodb_dbname}")
        
        # 列出所有集合
        collections = db.list_collection_names()
        print(f"找到 {len(collections)} 個集合")
        
        # 為每個集合建立適當的索引
        for collection_name in collections:
            create_collection_indexes(db, collection_name)
        
        # 顯示所有索引
        print("\n當前索引概況：")
        for collection_name in collections:
            indexes = list(db[collection_name].list_indexes())
            print(f"集合 '{collection_name}' 有 {len(indexes)} 個索引")
            for idx in indexes:
                print(f"  - {idx['name']}: {idx['key']}")
        
        print("\n索引建立完成！")
        return True
    
    except Exception as e:
        print(f"建立索引時發生錯誤: {str(e)}")
        return False
    
    finally:
        if 'client' in locals():
            client.close()
            print("MongoDB 連接已關閉")

def create_collection_indexes(db, collection_name):
    """為指定集合建立索引"""
    collection = db[collection_name]
    print(f"\n為集合 '{collection_name}' 建立索引...")
    
    # 獲取集合文檔數量
    doc_count = collection.count_documents({})
    print(f"集合 '{collection_name}' 包含 {doc_count} 個文檔")
    
    # 如果集合為空，跳過索引建立
    if doc_count == 0:
        print(f"集合 '{collection_name}' 為空，跳過索引建立")
        return
    
    # 獲取樣本文檔
    sample_doc = collection.find_one()
    
    # 根據集合名稱和樣本文檔內容決定建立哪些索引
    if collection_name == 'legislators' or 'legislator' in collection_name:
        # 立法委員集合
        create_index_if_field_exists(collection, 'legislator_id', sample_doc)
        create_index_if_field_exists(collection, 'name', sample_doc)
        create_index_if_field_exists(collection, 'party', sample_doc)
        create_index_if_field_exists(collection, 'constituency', sample_doc)
    
    elif collection_name == 'posts' or 'post' in collection_name:
        # 貼文集合
        create_index_if_field_exists(collection, 'post_id', sample_doc)
        create_index_if_field_exists(collection, 'legislator_id', sample_doc)
        create_index_if_field_exists(collection, 'post_time', sample_doc)
        
        # 建立降序時間索引
        if 'post_time' in sample_doc:
            try:
                collection.create_index([('post_time', pymongo.DESCENDING)], background=True)
                print(f"  - 已建立 'post_time' 降序索引")
            except Exception as e:
                print(f"  - 建立 'post_time' 降序索引失敗: {str(e)}")
    
    elif collection_name == 'comments' or 'comment' in collection_name:
        # 評論集合
        create_index_if_field_exists(collection, 'comment_id', sample_doc)
        create_index_if_field_exists(collection, 'post_id', sample_doc)
        create_index_if_field_exists(collection, 'comment_time', sample_doc)
        
        # 建立降序時間索引
        if 'comment_time' in sample_doc:
            try:
                collection.create_index([('comment_time', pymongo.DESCENDING)], background=True)
                print(f"  - 已建立 'comment_time' 降序索引")
            except Exception as e:
                print(f"  - 建立 'comment_time' 降序索引失敗: {str(e)}")
    
    elif collection_name == 'crawler_data':
        # 爬蟲資料集合
        create_index_if_field_exists(collection, '用戶', sample_doc)
        create_index_if_field_exists(collection, 'name', sample_doc)
        create_index_if_field_exists(collection, 'source', sample_doc)
        create_index_if_field_exists(collection, '日期', sample_doc)
        create_index_if_field_exists(collection, '情感標籤', sample_doc)
        create_index_if_field_exists(collection, '情緒', sample_doc)
        create_index_if_field_exists(collection, 'reply_count', sample_doc)
        
        # 建立複合索引
        try:
            collection.create_index([('用戶', pymongo.ASCENDING), ('name', pymongo.ASCENDING), ('source', pymongo.ASCENDING)], background=True)
            print(f"  - 已建立 '用戶_name_source' 複合索引")
        except Exception as e:
            print(f"  - 建立 '用戶_name_source' 複合索引失敗: {str(e)}")
            
        # 建立 reply_count 降序索引
        try:
            collection.create_index([('reply_count', pymongo.DESCENDING)], background=True)
            print(f"  - 已建立 'reply_count' 降序索引")
        except Exception as e:
            print(f"  - 建立 'reply_count' 降序索引失敗: {str(e)}")
    
    elif collection_name == 'stats' or 'stat' in collection_name:
        # 統計集合
        create_index_if_field_exists(collection, 'legislator_id', sample_doc)
        create_index_if_field_exists(collection, 'date', sample_doc)
        create_index_if_field_exists(collection, 'platform', sample_doc)
    
    # 一般索引：為常用搜尋欄位建立索引
    for field in ['id', 'name', 'title', 'date', 'timestamp', 'created_at', 'updated_at', 'category', 'type']:
        create_index_if_field_exists(collection, field, sample_doc)

def create_index_if_field_exists(collection, field, sample_doc):
    """如果欄位存在於樣本文檔中，則為其建立索引"""
    if field in sample_doc and field != '_id':
        try:
            collection.create_index(field, background=True)
            print(f"  - 已建立 '{field}' 索引")
        except Exception as e:
            print(f"  - 建立 '{field}' 索引失敗: {str(e)}")

if __name__ == "__main__":
    success = ensure_indexes()
    sys.exit(0 if success else 1)
