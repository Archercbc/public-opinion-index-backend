#!/usr/bin/env python3
"""
數據遷移腳本：從本地 MongoDB 遷移到 Railway MongoDB
此版本在遷移前會先完全清除遠端目標數據庫中的所有集合。
移轉後將自動建立所有必要的索引，Railway沒有Atlas那樣的索引限制。
"""

from pymongo import MongoClient
from dotenv import load_dotenv
import os
import sys
from datetime import datetime

load_dotenv()

# 本地 MongoDB 配置
LOCAL_URI = "mongodb://localhost:27017"
LOCAL_DB = "legislator_recall" # 確保這是你本地的資料庫名稱

# Railway MongoDB 配置
# 由於Railway可能會定期更新連接字串，所以我們從.env或環境變數中獲取它
RAILWAY_URI = os.getenv('RAILWAY_URI', "")
RAILWAY_DB = os.getenv('RAILWAY_DBNAME', "legislator_recall") # 假設你在 Railway 上也使用這個資料庫名稱

def create_indexes(railway_client, db_name):
    """
    在 Railway 數據庫中創建所有必要的索引
    Railway 沒有 Atlas 那樣的索引限制，我們可以創建更多有用的索引
    """
    print("\n🔍 開始創建必要的索引...")

    try:
        railway_db = railway_client[db_name]

        # 獲取集合
        crawler_col = railway_db['Crawler_data']
        legislators_col = railway_db['legislators']

        # 檢查集合是否存在
        collections = railway_db.list_collection_names()
        if 'Crawler_data' not in collections:
            print("❌ Crawler_data 集合不存在，無法創建索引")
            return False
            
        if 'legislators' not in collections:
            print("❌ legislators 集合不存在，無法創建索引")
            return False

        # 創建所有有用的索引，不用擔心 Railway 的限制
        print("   正在為 Crawler_data 集合創建索引...")
        
        # 主要索引
        try:
            # 1. 日期索引 - 時間範圍查詢
            print("   創建日期索引...")
            crawler_col.create_index([("日期", 1)], background=True, name="date_1")
            
            # 2. 名稱索引 - 根據政治人物名稱查詢
            print("   創建名稱索引...")
            crawler_col.create_index([("name", 1)], background=True, name="name_1")
            
            # 3. 名稱+日期複合索引
            print("   創建名稱+日期複合索引...")
            crawler_col.create_index([("name", 1), ("日期", 1)], background=True, name="name_date_1")
            
            # 4. 名稱+情感標籤複合索引
            print("   創建名稱+情感標籤複合索引...")
            crawler_col.create_index([("name", 1), ("情感標籤", 1)], background=True, name="name_sentiment_1")
            
            # 5. 情感標籤索引
            print("   創建情感標籤索引...")
            crawler_col.create_index([("情感標籤", 1)], background=True, name="sentiment_1")
            
            # 6. 日期+情感標籤複合索引
            print("   創建日期+情感標籤複合索引...")
            crawler_col.create_index([("日期", 1), ("情感標籤", 1)], background=True, name="date_sentiment_1")
            
            # 7. 來源索引（如果有此欄位）
            if crawler_col.find_one({"來源": {"$exists": True}}):
                print("   創建來源索引...")
                crawler_col.create_index([("來源", 1)], background=True, name="source_1")
            
            # 8. 文字內容索引（如果有此欄位）- 支持全文搜索
            content_fields = ["留言內容", "貼文內容", "內容", "content"]
            for field in content_fields:
                if crawler_col.find_one({field: {"$exists": True}}):
                    print(f"   創建{field}文字索引...")
                    crawler_col.create_index([(field, "text")], background=True, name=f"{field}_text")
                    break

        except Exception as e:
            print(f"   ❌ 創建 Crawler_data 索引失敗: {e}")
            return False

        # 為 legislators 集合創建索引
        print("   正在為 legislators 集合創建索引...")
        try:
            # 1. 名稱索引
            print("   創建 legislators 名稱索引...")
            legislators_col.create_index([("name", 1)], background=True, name="name_1")
            
            # 2. 黨派索引（如果有此欄位）
            if legislators_col.find_one({"黨派": {"$exists": True}}):
                print("   創建黨派索引...")
                legislators_col.create_index([("黨派", 1)], background=True, name="party_1")
            
            # 3. 地區索引（如果有此欄位）
            if legislators_col.find_one({"地區": {"$exists": True}}):
                print("   創建地區索引...")
                legislators_col.create_index([("地區", 1)], background=True, name="region_1")
        except Exception as e:
            print(f"   ❌ 創建 legislators 索引失敗: {e}")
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
    """遷移數據從本地到 Railway MongoDB"""

    print("🚀 開始數據遷移...")

    try:
        # 連接本地 MongoDB
        print("📡 連接本地 MongoDB...")
        local_client = MongoClient(LOCAL_URI)
        local_db = local_client[LOCAL_DB]

        # 連接 Railway MongoDB
        print("☁️  連接 Railway MongoDB...")
        railway_client = MongoClient(RAILWAY_URI)
        railway_db = railway_client[RAILWAY_DB]

        # --- 新增：完全清空遠端數據庫 ---
        print("\n🗑️  正在清空遠端 Railway MongoDB 數據庫中的所有現有集合...")
        railway_collections = railway_db.list_collection_names()
        if railway_collections:
            for coll_name in railway_collections:
                # 避免刪除系統集合和視圖
                if not coll_name.startswith('system.') and not coll_name.startswith('fs.'):
                    print(f"    刪除集合: {coll_name}")
                    railway_db.drop_collection(coll_name)
            print("    ✅ 遠端集合清空完成。")
        else:
            print("    ℹ️  遠端數據庫中沒有現有集合。")
        # --- 結束清空遠端數據庫 ---

        # 獲取本地集合列表
        collections = local_db.list_collection_names()
        print(f"\n📋 找到本地集合: {collections}")

        for collection_name in collections:
            print(f"\n📦 遷移集合: {collection_name}")

            local_collection = local_db[collection_name]
            railway_collection = railway_db[collection_name] # 即使被刪除，重新插入也會自動創建

            # 從本地數據庫獲取文檔
            documents_to_migrate = list(local_collection.find({})) # 獲取所有文檔

            if not documents_to_migrate:
                print(f"    ⚠️  集合 {collection_name} 沒有文檔可遷移")
                continue

            print(f"    📊 找到 {len(documents_to_migrate)} 個文檔準備插入")

            # 批量插入到 Railway
            try:
                # 分批插入，每批最多 1000 個文檔
                batch_size = 1000
                total_docs = len(documents_to_migrate)
                inserted_count = 0
                
                for i in range(0, total_docs, batch_size):
                    batch = documents_to_migrate[i:i+batch_size]
                    result = railway_collection.insert_many(batch, ordered=False)
                    inserted_count += len(result.inserted_ids)
                    print(f"    ✅ 批次 {i//batch_size + 1}/{(total_docs+batch_size-1)//batch_size}: 插入 {len(result.inserted_ids)} 個文檔")
                    
                print(f"    ✅ 總共成功插入 {inserted_count}/{total_docs} 個文檔")
                
            except Exception as insert_e:
                print(f"    ❌ 插入文檔失敗: {insert_e}")
                print("    繼續嘗試其他集合...")

        print("\n🎉 數據遷移完成！")

        # 驗證遷移結果
        print("\n📊 驗證遷移結果:")
        for collection_name in collections:
            local_count = local_db[collection_name].count_documents({})
            railway_count = railway_db[collection_name].count_documents({})
            print(f"    {collection_name}: 本地 {local_count} -> Railway {railway_count}")
            if local_count != railway_count:
                print(f"    ⚠️ 警告：{collection_name} 集合遷移可能不完整！")

        # 遷移完成後創建索引
        print("\n📑 開始創建索引...")
        if create_indexes(railway_client, RAILWAY_DB):
            print("   ✅ 索引創建成功！")
        else:
            print("   ⚠️ 索引創建過程中出現問題，請檢查日誌並手動創建所需索引。")

    except Exception as e:
        print(f"❌ 遷移失敗: {e}")
        return False

    finally:
        # 關閉連接
        if 'local_client' in locals() and local_client:
            local_client.close()
            print("本地 MongoDB 連線已關閉。")
        if 'railway_client' in locals() and railway_client:
            railway_client.close()
            print("Railway MongoDB 連線已關閉。")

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

    # 測試 Railway 連接
    try:
        railway_client = MongoClient(RAILWAY_URI)
        railway_client.admin.command('ping')
        print("✅ Railway MongoDB 連接成功")
        railway_client.close()
    except Exception as e:
        print(f"❌ Railway MongoDB 連接失敗: {e}")
        return False

    return True

def setup_railway_uri():
    """手動設置 Railway URI"""
    global RAILWAY_URI
    
    if RAILWAY_URI:
        return True
        
    print("\n未找到 Railway URI 配置，請手動輸入:")
    railway_uri = input("請輸入 Railway MongoDB 連接字串: ")
    
    if not railway_uri:
        print("❌ 未提供連接字串")
        return False
        
    RAILWAY_URI = railway_uri
    
    # 詢問是否保存到 .env 文件
    save_to_env = input("是否保存到 .env 文件？ (y/N): ")
    if save_to_env.lower() == 'y':
        try:
            # 檢查 .env 文件是否存在
            if os.path.exists('.env'):
                with open('.env', 'r', encoding='utf-8') as f:
                    env_content = f.read()
                    
                # 檢查是否已有 RAILWAY_URI
                if 'RAILWAY_URI=' in env_content:
                    # 替換現有的 RAILWAY_URI
                    lines = env_content.split('\n')
                    for i, line in enumerate(lines):
                        if line.startswith('RAILWAY_URI='):
                            lines[i] = f'RAILWAY_URI={railway_uri}'
                            break
                    new_content = '\n'.join(lines)
                else:
                    # 添加新的 RAILWAY_URI
                    new_content = env_content + f'\nRAILWAY_URI={railway_uri}'
            else:
                # 創建新的 .env 文件
                new_content = f'RAILWAY_URI={railway_uri}'
                
            # 寫入 .env 文件
            with open('.env', 'w', encoding='utf-8') as f:
                f.write(new_content)
                
            print("✅ 已保存 RAILWAY_URI 到 .env 文件")
        except Exception as e:
            print(f"❌ 保存到 .env 文件失敗: {e}")
            
    return True

if __name__ == "__main__":
    print("🔄 MongoDB 數據遷移工具 (本地到 Railway)")
    print("=" * 50)
    print(f"運行時間: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    
    # 設置 Railway URI
    if not setup_railway_uri():
        print("❌ 無法設置 Railway URI")
        exit(1)
        
    print(f"本地: {LOCAL_URI}/{LOCAL_DB}")
    print(f"Railway: {RAILWAY_URI}")
    print(f"目標數據庫: {RAILWAY_DB}")

    # 測試連接
    if not test_connections():
        print("❌ 連接測試失敗，請檢查配置")
        exit(1)

    # 確認遷移
    confirm = input("\n⚠️  這將先完全清除 Railway 目標數據庫中的所有數據，然後再進行遷移。繼續嗎？ (y/N): ")
    if confirm.lower() != 'y':
        print("❌ 遷移已取消")
        exit(0)

    # 執行遷移
    if migrate_data():
        print("\n🎉 遷移成功完成！")
    else:
        print("\n❌ 遷移失敗")
        exit(1)