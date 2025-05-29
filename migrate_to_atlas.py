#!/usr/bin/env python3
"""
數據遷移腳本：從本地 MongoDB 遷移到 MongoDB Atlas
"""

from pymongo import MongoClient
from dotenv import load_dotenv
import os

load_dotenv()

# 本地 MongoDB 配置
LOCAL_URI = "mongodb://localhost:27017"
LOCAL_DB = "legislator_recall"

# Atlas 配置
ATLAS_URI = os.getenv('MONGODB_URI')
ATLAS_DB = os.getenv('MONGODB_DBNAME', 'legislator_recall')

def migrate_data():
    """遷移數據從本地到 Atlas"""
    
    print("🚀 開始數據遷移...")
    
    try:
        # 連接本地 MongoDB
        print("📡 連接本地 MongoDB...")
        local_client = MongoClient(LOCAL_URI)
        local_db = local_client[LOCAL_DB]
        
        # 連接 Atlas
        print("☁️  連接 MongoDB Atlas...")
        atlas_client = MongoClient(ATLAS_URI)
        atlas_db = atlas_client[ATLAS_DB]
        
        # 獲取本地集合列表
        collections = local_db.list_collection_names()
        print(f"📋 找到集合: {collections}")
        
        for collection_name in collections:
            print(f"\n📦 遷移集合: {collection_name}")
            
            # 獲取本地數據
            local_collection = local_db[collection_name]
            documents = list(local_collection.find())
            
            if not documents:
                print(f"   ⚠️  集合 {collection_name} 是空的")
                continue
                
            print(f"   📊 找到 {len(documents)} 個文檔")
            
            # 插入到 Atlas
            atlas_collection = atlas_db[collection_name]
            
            # 清空目標集合（可選）
            atlas_collection.delete_many({})
            print(f"   🗑️  清空目標集合")
            
            # 批量插入
            if documents:
                result = atlas_collection.insert_many(documents)
                print(f"   ✅ 成功插入 {len(result.inserted_ids)} 個文檔")
            
        print("\n🎉 數據遷移完成！")
        
        # 驗證遷移結果
        print("\n📊 驗證遷移結果:")
        for collection_name in collections:
            local_count = local_db[collection_name].count_documents({})
            atlas_count = atlas_db[collection_name].count_documents({})
            print(f"   {collection_name}: 本地 {local_count} -> Atlas {atlas_count}")
            
    except Exception as e:
        print(f"❌ 遷移失敗: {e}")
        return False
        
    finally:
        # 關閉連接
        if 'local_client' in locals():
            local_client.close()
        if 'atlas_client' in locals():
            atlas_client.close()
            
    return True

def test_connections():
    """測試連接"""
    print("🔍 測試連接...")
    
    # 測試本地連接
    try:
        local_client = MongoClient(LOCAL_URI)
        local_client.admin.command('ping')
        print("✅ 本地 MongoDB 連接成功")
        local_client.close()
    except Exception as e:
        print(f"❌ 本地 MongoDB 連接失敗: {e}")
        return False
        
    # 測試 Atlas 連接
    try:
        atlas_client = MongoClient(ATLAS_URI)
        atlas_client.admin.command('ping')
        print("✅ MongoDB Atlas 連接成功")
        atlas_client.close()
    except Exception as e:
        print(f"❌ MongoDB Atlas 連接失敗: {e}")
        return False
        
    return True

if __name__ == "__main__":
    print("🔄 MongoDB 數據遷移工具")
    print("=" * 50)
    
    # 檢查配置
    if not ATLAS_URI:
        print("❌ 請設置 MONGODB_URI 環境變數")
        exit(1)
        
    print(f"本地: {LOCAL_URI}/{LOCAL_DB}")
    print(f"Atlas: {ATLAS_URI}")
    print(f"目標數據庫: {ATLAS_DB}")
    
    # 測試連接
    if not test_connections():
        print("❌ 連接測試失敗，請檢查配置")
        exit(1)
        
    # 確認遷移
    confirm = input("\n⚠️  這將覆蓋 Atlas 中的現有數據。繼續嗎？ (y/N): ")
    if confirm.lower() != 'y':
        print("❌ 遷移已取消")
        exit(0)
        
    # 執行遷移
    if migrate_data():
        print("\n🎉 遷移成功完成！")
    else:
        print("\n❌ 遷移失敗")
        exit(1)
