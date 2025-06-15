#!/usr/bin/env python3
"""
數據遷移腳本：從本地 MongoDB 遷移到 MongoDB Atlas
此版本在遷移前會先完全清除遠端目標數據庫中的所有集合。
移轉後將自動建立必要的索引。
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

def create_indexes(atlas_client, db_name):
    """
    在 Atlas 數據庫中創建必要的索引
    
    注意：免費版 Atlas 集合最多只能有 3 個自定義索引加上 _id 索引
    """
    print("\n🔍 開始創建必要的索引...")
    
    try:
        atlas_db = atlas_client[db_name]
        
        # 獲取集合
        crawler_col = atlas_db['Crawler_data']
        legislators_col = atlas_db['legislators']
        
        # 檢查集合是否存在
        if 'Crawler_data' not in atlas_db.list_collection_names():
            print("❌ Crawler_data 集合不存在，無法創建索引")
            return False
            
        if 'legislators' not in atlas_db.list_collection_names():
            print("❌ legislators 集合不存在，無法創建索引")
            return False
            
        # 檢查現有索引
        crawler_indexes = crawler_col.index_information()
        legislators_indexes = legislators_col.index_information()
        
        print(f"   目前 Crawler_data 集合有 {len(crawler_indexes)} 個索引")
        print(f"   目前 legislators 集合有 {len(legislators_indexes)} 個索引")
        
        # 清理多餘的索引，確保不超過 Atlas 限制
        custom_crawler_indexes = [idx for idx in crawler_indexes if idx != '_id_']
        if custom_crawler_indexes:
            print("   正在刪除所有非 _id 索引，然後重新創建最重要的三個...")
            for idx_name in custom_crawler_indexes:
                try:
                    crawler_col.drop_index(idx_name)
                    print(f"   已刪除索引: {idx_name}")
                except Exception as e:
                    print(f"   ⚠️ 刪除索引 {idx_name} 失敗: {e}")
        
        # 為 legislators 集合清理非 _id 索引
        custom_legislators_indexes = [idx for idx in legislators_indexes if idx != '_id_']
        if custom_legislators_indexes:
            print("   正在刪除 legislators 集合中的非 _id 索引...")
            for idx_name in custom_legislators_indexes:
                try:
                    legislators_col.drop_index(idx_name)
                    print(f"   已刪除索引: {idx_name}")
                except Exception as e:
                    print(f"   ⚠️ 刪除索引 {idx_name} 失敗: {e}")
        
        # Crawler_data 集合 - 創建最重要的三個索引
        try:
            # 1. 日期索引 - 支持時間範圍查詢
            print("   創建日期索引...")
            crawler_col.create_index([("日期", 1)], background=True)
            
            # 2. 名稱+日期複合索引 - 支持最常用的查詢：特定立委在特定時間範圍內的數據
            print("   創建名稱+日期複合索引...")
            crawler_col.create_index([("name", 1), ("日期", 1)], background=True)
            
            # 3. 名稱+情感標籤複合索引 - 支持情感分析查詢
            print("   創建名稱+情感標籤複合索引...")
            crawler_col.create_index([("name", 1), ("情感標籤", 1)], background=True)
        except Exception as e:
            print(f"   ❌ 創建 Crawler_data 索引失敗: {e}")
            return False
            
        # 為 legislators 集合創建索引
        try:
            print("   創建 legislators 名稱索引...")
            legislators_col.create_index([("name", 1)], background=True)
        except Exception as e:
            print(f"   ❌ 創建 legislators 名稱索引失敗: {e}")
            return False
            
        # 檢查最終索引狀態
        crawler_indexes = crawler_col.index_information()
        legislators_indexes = legislators_col.index_information()
        
        print(f"   ✅ 索引創建完成，Crawler_data 現有 {len(crawler_indexes)} 個索引")
        print(f"   ✅ 索引創建完成，legislators 現有 {len(legislators_indexes)} 個索引")
        
        return True
    except Exception as e:
        print(f"   ❌ 創建索引過程中發生錯誤: {e}")
        return False

def migrate_data():
    """遷移數據從本地到 Atlas"""
    
    print("🚀 開始數據遷移...")
    
    try:
        # 連接本地 MongoDB
        print("📡 連接本地 MongoDB...")
        local_client = MongoClient(LOCAL_URI)
        local_db = local_client[LOCAL_DB]
        
        # 連接 Atlas
        print("☁️  連接 MongoDB Atlas...")
        atlas_client = MongoClient(ATLAS_URI)
        atlas_db = atlas_client[ATLAS_DB]
        
        # --- 新增：完全清空遠端數據庫 ---
        print("\n🗑️  正在清空遠端 MongoDB Atlas 數據庫中的所有現有集合...")
        atlas_collections = atlas_db.list_collection_names()
        if atlas_collections:
            for coll_name in atlas_collections:
                if coll_name != 'system.views': # 避免刪除系統視圖，通常不必要
                    print(f"    刪除集合: {coll_name}")
                    atlas_db.drop_collection(coll_name)
            print("   ✅ 遠端集合清空完成。")
        else:
            print("   ℹ️  遠端數據庫中沒有現有集合。")
        # --- 結束清空遠端數據庫 ---
        
        # 獲取本地集合列表
        collections = local_db.list_collection_names()
        print(f"\n📋 找到本地集合: {collections}")
        
        for collection_name in collections:
            print(f"\n📦 遷移集合: {collection_name}")
            
            local_collection = local_db[collection_name]
            atlas_collection = atlas_db[collection_name] # 即使被刪除，重新插入也會自動創建
            
            # 從本地數據庫獲取文檔
            # 由於我們已經確定總大小在配額內，現在直接獲取所有文檔
            documents_to_migrate = list(local_collection.find()) 
            
            if not documents_to_migrate:
                print(f"   ⚠️  集合 {collection_name} 沒有文檔可遷移")
                continue
                
            print(f"   📊 找到 {len(documents_to_migrate)} 個文檔準備插入")
            
            # 批量插入到 Atlas
            try:
                # insert_many 會自動創建集合如果它不存在
                result = atlas_collection.insert_many(documents_to_migrate, ordered=False) 
                print(f"   ✅ 成功插入 {len(result.inserted_ids)} 個文檔")
            except Exception as insert_e:
                print(f"   ❌ 插入文檔失敗: {insert_e}")
                print("   提示：這可能是由於 Atlas 空間配額不足，儘管我們已清空。")
                return False 
                
        print("\n🎉 數據遷移完成！")
        
        # 驗證遷移結果
        print("\n📊 驗證遷移結果:")
        for collection_name in collections:
            local_count = local_db[collection_name].count_documents({})
            atlas_count = atlas_db[collection_name].count_documents({})
            print(f"   {collection_name}: 本地 {local_count} -> Atlas {atlas_count}")
        
        # 遷移完成後創建索引
        print("\n📑 開始創建索引...")
        if create_indexes(atlas_client, ATLAS_DB):
            print("   ✅ 索引創建成功！")
        else:
            print("   ⚠️ 索引創建過程中出現問題，請檢查日誌並手動創建所需索引。")
            
    except Exception as e:
        print(f"❌ 遷移失敗: {e}")
        return False
        
    finally:
        # 關閉連接
        if 'local_client' in locals():
            local_client.close()
        if 'local_client' in locals() and local_client: # 確保 local_client 存在且已連接
            local_client.close()
        if 'atlas_client' in locals() and atlas_client: # 確保 atlas_client 存在且已連接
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
        
    # 確認遷移 (語氣已改成先清除再遷移)
    confirm = input("\n⚠️  這將先完全清除 Atlas 目標數據庫中的所有數據，然後再進行遷移。繼續嗎？ (y/N): ")
    if confirm.lower() != 'y':
        print("❌ 遷移已取消")
        exit(0)
        
    # 執行遷移
    if migrate_data():
        print("\n🎉 遷移成功完成！")
    else:
        print("\n❌ 遷移失敗")
        exit(1)