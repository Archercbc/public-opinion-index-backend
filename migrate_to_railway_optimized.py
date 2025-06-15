#!/usr/bin/env python3
"""
優化版 Railway MongoDB 遷移腳本
解決 Railway 空間限制和連接問題的優化版遷移腳本
"""

from pymongo import MongoClient
from pymongo.errors import BulkWriteError
from dotenv import load_dotenv
import os
import sys
import time
from datetime import datetime, timedelta
import json

load_dotenv()

# 本地 MongoDB 配置
LOCAL_URI = "mongodb://localhost:27017"
LOCAL_DB = "legislator_recall"

# Railway MongoDB 配置
RAILWAY_URI = os.getenv('RAILWAY_URI', "")
RAILWAY_DB = os.getenv('RAILWAY_DBNAME', os.getenv('MONGODB_DBNAME', 'legislator_recall'))

# 全局配置參數
# 可以在命令行參數中修改這些參數
BATCH_SIZE = 500  # 每批次插入的文檔數量
PAUSE_BETWEEN_BATCHES = 0.5  # 批次之間的暫停時間（秒）
RETRY_COUNT = 3  # 插入失敗時的重試次數
RETRY_DELAY = 5  # 重試前的等待時間（秒）

def format_size(size_bytes):
    """格式化字節大小為人類可讀格式"""
    if size_bytes == 0:
        return "0 B"
    
    size_names = ("B", "KB", "MB", "GB", "TB")
    i = 0
    while size_bytes >= 1024 and i < len(size_names) - 1:
        size_bytes /= 1024.0
        i += 1
    
    return f"{size_bytes:.2f} {size_names[i]}"

def create_single_index(collection, index_fields, index_name=None, background=True):
    """創建單個索引，帶有重試和錯誤處理"""
    max_retries = 3
    
    for attempt in range(max_retries):
        try:
            # 構建索引選項
            index_options = {"background": background}
            if index_name:
                index_options["name"] = index_name
                
            # 創建索引
            result = collection.create_index(index_fields, **index_options)
            print(f"   ✅ 成功創建索引: {result}")
            return True
        except Exception as e:
            print(f"   ⚠️ 第 {attempt+1}/{max_retries} 次嘗試創建索引失敗: {e}")
            if attempt < max_retries - 1:
                wait_time = 5 * (attempt + 1)  # 漸進式等待
                print(f"   等待 {wait_time} 秒後重試...")
                time.sleep(wait_time)
            else:
                print(f"   ❌ 在 {max_retries} 次嘗試後放棄創建索引")
                return False
    
    return False

def create_indexes(railway_client, db_name):
    """
    在 Railway 數據庫中創建必要的索引，使用優化的方法分批創建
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

        # 首先創建最重要的索引
        print("\n1. 首先創建 legislators 集合的索引（較小的集合）...")
        create_single_index(legislators_col, [("name", 1)], "name_1")
        
        # 在創建 Crawler_data 的索引前先睡眠一下讓數據庫有喘息的機會
        print("\n   暫停 5 秒鐘，讓數據庫有時間恢復...")
        time.sleep(5)
        
        print("\n2. 接著創建 Crawler_data 集合的最重要索引...")
        
        # 最優先的索引 - 按重要性順序創建
        priority_indexes = [
            # 1. 名稱+日期複合索引 - 最常用的查詢
            {"fields": [("name", 1), ("日期", 1)], "name": "name_date_1"},
            # 2. 日期索引 - 時間範圍查詢
            {"fields": [("日期", 1)], "name": "date_1"},
            # 3. 名稱索引
            {"fields": [("name", 1)], "name": "name_1"}
        ]
        
        # 逐個創建優先索引，中間有足夠的暫停時間
        for idx, index_info in enumerate(priority_indexes):
            print(f"\n   創建優先索引 {idx+1}/{len(priority_indexes)}: {index_info['name']}...")
            if create_single_index(crawler_col, index_info["fields"], index_info["name"]):
                print("   索引創建成功，暫停 10 秒讓數據庫恢復...")
                time.sleep(10)
            else:
                print("   無法創建此索引，暫停嘗試後續索引")
                break
                
        # 檢查最終索引狀態
        crawler_indexes = crawler_col.index_information()
        legislators_indexes = legislators_col.index_information()

        print(f"\n✅ 索引創建階段完成")
        print(f"   Crawler_data 現有 {len(crawler_indexes)} 個索引")
        print(f"   legislators 現有 {len(legislators_indexes)} 個索引")

        return True
    except Exception as e:
        print(f"   ❌ 創建索引過程中發生錯誤: {e}")
        return False

def get_collection_stats(client, db_name, collection_name):
    """獲取集合的統計信息"""
    try:
        db = client[db_name]
        stats = db.command("collStats", collection_name)
        return {
            "count": stats.get("count", 0),
            "size": stats.get("size", 0),
            "avgObjSize": stats.get("avgObjSize", 0),
            "storageSize": stats.get("storageSize", 0),
            "indexSize": stats.get("totalIndexSize", 0)
        }
    except Exception as e:
        print(f"   ⚠️ 無法獲取集合 {collection_name} 的統計信息: {e}")
        return None

def migrate_data():
    """優化版的數據遷移功能，從本地遷移到 Railway MongoDB"""

    print("🚀 開始數據遷移...")
    start_time = datetime.now()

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

        # 先遷移小集合，再遷移大集合
        if 'legislators' in collections and 'Crawler_data' in collections:
            collections.remove('legislators')
            collections.remove('Crawler_data')
            collections = ['legislators', 'Crawler_data'] + collections

        # 記錄總體遷移統計
        total_docs_local = 0
        total_docs_migrated = 0
        
        for collection_name in collections:
            print(f"\n📦 遷移集合: {collection_name}")

            local_collection = local_db[collection_name]
            railway_collection = railway_db[collection_name]

            # 從本地數據庫獲取文檔數量
            local_count = local_collection.count_documents({})
            total_docs_local += local_count
            
            if local_count == 0:
                print(f"    ⚠️  集合 {collection_name} 沒有文檔可遷移")
                continue

            print(f"    📊 找到 {local_count} 個文檔準備遷移")
            
            # 特殊處理大集合（legislators 集合是小集合，直接全部遷移）
            if collection_name == 'Crawler_data' and local_count > 100000:
                print(f"    🔍 檢測到大型集合，採用分批遷移策略")
                
                # 已遷移計數器
                migrated_count = 0
                
                # 計算批次數量
                batch_count = (local_count + BATCH_SIZE - 1) // BATCH_SIZE
                
                # 使用批次處理遷移數據
                print(f"    ⏳ 開始分批遷移，總共 {batch_count} 個批次，每批 {BATCH_SIZE} 個文檔")
                
                # 使用分頁查詢方式批量獲取文檔
                for batch_num in range(batch_count):
                    # 計算跳過的文檔數
                    skip_count = batch_num * BATCH_SIZE
                    
                    try:
                        # 獲取一批數據
                        batch_docs = list(local_collection.find({}).skip(skip_count).limit(BATCH_SIZE))
                        
                        # 忽略 _id 字段，讓 MongoDB 自動生成新的 _id
                        for doc in batch_docs:
                            if '_id' in doc:
                                del doc['_id']
                        
                        # 記錄批次開始時間
                        batch_start = datetime.now()
                        
                        # 嘗試插入文檔，帶重試機制
                        for retry in range(RETRY_COUNT):
                            try:
                                if batch_docs:  # 確保有文檔可插入
                                    result = railway_collection.insert_many(batch_docs, ordered=False)
                                    migrated_count += len(result.inserted_ids)
                                    
                                    # 計算批次處理時間
                                    batch_time = (datetime.now() - batch_start).total_seconds()
                                    
                                    # 計算完成百分比和估計剩餘時間
                                    percent_complete = migrated_count / local_count * 100
                                    
                                    # 如果不是第一個批次，可以估計剩餘時間
                                    if batch_num > 0:
                                        elapsed_time = (datetime.now() - start_time).total_seconds()
                                        docs_per_sec = migrated_count / elapsed_time if elapsed_time > 0 else 0
                                        remaining_docs = local_count - migrated_count
                                        est_remaining_time = remaining_docs / docs_per_sec if docs_per_sec > 0 else 0
                                        
                                        print(f"    ✅ 批次 {batch_num+1}/{batch_count}: 插入 {len(result.inserted_ids)} 個文檔 "
                                              f"({percent_complete:.1f}% 完成, 剩餘約 {est_remaining_time/60:.1f} 分鐘)")
                                    else:
                                        print(f"    ✅ 批次 {batch_num+1}/{batch_count}: 插入 {len(result.inserted_ids)} 個文檔 "
                                              f"({percent_complete:.1f}% 完成)")
                                
                                # 成功插入後退出重試循環
                                break
                            
                            except Exception as e:
                                if retry < RETRY_COUNT - 1:
                                    print(f"    ⚠️ 批次 {batch_num+1} 插入失敗 (嘗試 {retry+1}/{RETRY_COUNT}): {e}")
                                    print(f"    等待 {RETRY_DELAY} 秒後重試...")
                                    time.sleep(RETRY_DELAY)
                                else:
                                    print(f"    ❌ 批次 {batch_num+1} 插入最終失敗: {e}")
                                    raise  # 重新拋出最後一次嘗試的異常
                        
                        # 每批次之間的暫停，避免 Railway 負載過高
                        if batch_num < batch_count - 1:  # 如果不是最後一批
                            time.sleep(PAUSE_BETWEEN_BATCHES)
                    
                    except Exception as batch_error:
                        print(f"    ❌ 處理批次 {batch_num+1} 時出錯: {batch_error}")
                        print(f"    繼續嘗試下一批次...")
                        continue
                
                # 更新總計
                total_docs_migrated += migrated_count
                
                print(f"    📊 {collection_name} 遷移結果: {migrated_count}/{local_count} 個文檔成功遷移")
                
            else:
                # 處理小集合，一次性遷移全部數據
                try:
                    # 獲取所有文檔
                    documents = list(local_collection.find({}))
                    
                    # 移除 _id 以避免衝突
                    for doc in documents:
                        if '_id' in doc:
                            del doc['_id']
                    
                    # 一次性插入所有文檔
                    result = railway_collection.insert_many(documents, ordered=False)
                    inserted_count = len(result.inserted_ids)
                    total_docs_migrated += inserted_count
                    
                    print(f"    ✅ 成功插入 {inserted_count}/{local_count} 個文檔")
                except Exception as e:
                    print(f"    ❌ 插入文檔失敗: {e}")
                    print(f"    繼續嘗試其他集合...")

        # 計算總遷移時間
        total_time = (datetime.now() - start_time).total_seconds()
        
        print("\n🎉 數據遷移階段完成！")
        print(f"   總共耗時: {total_time/60:.1f} 分鐘")
        print(f"   總文檔數: 本地 {total_docs_local} -> Railway {total_docs_migrated}")
        
        if total_docs_local != total_docs_migrated:
            print(f"   ⚠️ 警告: 部分文檔遷移未完成，遷移率: {total_docs_migrated/total_docs_local*100:.1f}%")

        # 驗證遷移結果
        print("\n📊 驗證遷移結果:")
        for collection_name in collections:
            local_count = local_db[collection_name].count_documents({})
            railway_count = railway_db[collection_name].count_documents({})
            print(f"    {collection_name}: 本地 {local_count} -> Railway {railway_count}")
            if local_count != railway_count:
                percent = railway_count / local_count * 100 if local_count > 0 else 0
                print(f"    ⚠️ 警告: {collection_name} 集合遷移不完整 ({percent:.1f}% 完成)")
                
                # 獲取集合統計信息
                local_stats = get_collection_stats(local_client, LOCAL_DB, collection_name)
                railway_stats = get_collection_stats(railway_client, RAILWAY_DB, collection_name)
                
                if local_stats and railway_stats:
                    print(f"       本地存儲大小: {format_size(local_stats['storageSize'])}, "
                          f"Railway存儲大小: {format_size(railway_stats['storageSize'])}")

        # 遷移完成後創建索引
        print("\n📑 開始創建索引...")
        if create_indexes(railway_client, RAILWAY_DB):
            print("   ✅ 索引創建成功！")
        else:
            print("   ⚠️ 索引創建過程中出現問題，已創建部分必要索引。")

    except Exception as e:
        print(f"❌ 遷移過程中發生錯誤: {e}")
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
    """如果未設置 RAILWAY_URI，手動輸入"""
    global RAILWAY_URI
    
    if RAILWAY_URI:
        return True
        
    # 檢查命令行參數
    if len(sys.argv) > 1:
        RAILWAY_URI = sys.argv[1]
        return True
        
    print("\n未找到 Railway URI 配置，請手動輸入:")
    railway_uri = input("請輸入 Railway MongoDB 連接字串: ")
    
    if not railway_uri:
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

def parse_command_line_args():
    """解析命令行參數"""
    global BATCH_SIZE, PAUSE_BETWEEN_BATCHES, RETRY_COUNT, RETRY_DELAY
    
    # 簡單的命令行參數解析
    i = 1
    while i < len(sys.argv):
        arg = sys.argv[i]
        
        if arg == "--batch-size" and i + 1 < len(sys.argv):
            try:
                BATCH_SIZE = int(sys.argv[i + 1])
                print(f"設置批次大小為: {BATCH_SIZE}")
                i += 2
            except ValueError:
                print(f"錯誤: --batch-size 必須是整數")
                i += 2
        elif arg == "--pause" and i + 1 < len(sys.argv):
            try:
                PAUSE_BETWEEN_BATCHES = float(sys.argv[i + 1])
                print(f"設置批次間暫停時間為: {PAUSE_BETWEEN_BATCHES} 秒")
                i += 2
            except ValueError:
                print(f"錯誤: --pause 必須是數字")
                i += 2
        elif arg == "--retry-count" and i + 1 < len(sys.argv):
            try:
                RETRY_COUNT = int(sys.argv[i + 1])
                print(f"設置重試次數為: {RETRY_COUNT}")
                i += 2
            except ValueError:
                print(f"錯誤: --retry-count 必須是整數")
                i += 2
        elif arg == "--retry-delay" and i + 1 < len(sys.argv):
            try:
                RETRY_DELAY = int(sys.argv[i + 1])
                print(f"設置重試延遲為: {RETRY_DELAY} 秒")
                i += 2
            except ValueError:
                print(f"錯誤: --retry-delay 必須是整數")
                i += 2
        else:
            # 跳過未知參數
            i += 1

if __name__ == "__main__":
    print("🔄 Railway MongoDB 優化遷移工具")
    print("=" * 60)
    print(f"運行時間: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    
    # 解析命令行參數
    parse_command_line_args()
    
    # 設置 Railway URI
    if not setup_railway_uri():
        print("❌ 無法設置 Railway URI")
        sys.exit(1)
        
    print(f"本地: {LOCAL_URI}/{LOCAL_DB}")
    print(f"Railway: {RAILWAY_URI}")
    print(f"目標數據庫: {RAILWAY_DB}")
    print(f"批次大小: {BATCH_SIZE} 文檔")
    print(f"批次間暫停: {PAUSE_BETWEEN_BATCHES} 秒")
    print(f"重試次數: {RETRY_COUNT}")
    print(f"重試延遲: {RETRY_DELAY} 秒")

    # 測試連接
    if not test_connections():
        print("❌ 連接測試失敗，請檢查配置")
        sys.exit(1)

    # 確認遷移
    confirm = input("\n⚠️  這將先完全清除 Railway 目標數據庫中的所有數據，然後再進行遷移。繼續嗎？ (y/N): ")
    if confirm.lower() != 'y':
        print("❌ 遷移已取消")
        sys.exit(0)

    # 執行遷移
    if migrate_data():
        print("\n🎉 遷移成功完成！")
    else:
        print("\n❌ 遷移過程中遇到問題")
        sys.exit(1)
