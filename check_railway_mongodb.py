#!/usr/bin/env python3
"""
Railway MongoDB 數據庫使用情況檢查腳本
檢查連接性、索引狀態和存儲使用情況
"""

from pymongo import MongoClient
from dotenv import load_dotenv
import os
import sys
from datetime import datetime
import json

load_dotenv()

# 獲取 Railway MongoDB 連接信息
RAILWAY_URI = os.getenv('RAILWAY_URI', "")
DB_NAME = os.getenv('RAILWAY_DBNAME', os.getenv('MONGODB_DBNAME', 'legislator_recall'))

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

def check_railway_db():
    """檢查 Railway MongoDB 狀態"""
    if not RAILWAY_URI:
        print("❌ 錯誤: 未設置 RAILWAY_URI 環境變數")
        print("請在 .env 文件中添加 RAILWAY_URI 變數，或通過命令行參數提供")
        return False
    
    try:
        print(f"🔍 連接到 Railway MongoDB...")
        client = MongoClient(RAILWAY_URI)
        
        # 測試連接
        client.admin.command('ping')
        print("✅ Railway MongoDB 連接成功")
        
        # 獲取數據庫
        db = client[DB_NAME]
        print(f"📊 數據庫: {DB_NAME}")
        
        # 獲取集合列表
        collections = db.list_collection_names()
        print(f"找到 {len(collections)} 個集合:")
        
        # 計算總存儲大小
        total_size = 0
        total_index_size = 0
        total_docs = 0
        
        print("\n集合詳情:")
        print("=" * 80)
        print(f"{'集合名稱':<30} {'文檔數':<10} {'存儲大小':<15} {'索引數':<10} {'索引大小':<15}")
        print("-" * 80)
        
        for coll_name in collections:
            try:
                # 獲取集合統計信息
                stats = db.command("collStats", coll_name)
                
                # 獲取存儲大小
                size = stats.get('size', 0)
                total_size += size
                
                # 獲取索引大小
                index_size = stats.get('totalIndexSize', 0)
                total_index_size += index_size
                
                # 獲取文檔數
                count = stats.get('count', 0)
                total_docs += count
                
                # 獲取索引信息
                collection = db[coll_name]
                indexes = collection.index_information()
                
                print(f"{coll_name:<30} {count:<10} {format_size(size):<15} {len(indexes):<10} {format_size(index_size):<15}")
                
                # 顯示索引詳情
                if len(indexes) > 0:
                    print(f"  索引:")
                    for idx_name, idx_info in indexes.items():
                        idx_keys = ", ".join([f"{k[0]}:{k[1]}" for k in idx_info.get('key', [])])
                        print(f"    - {idx_name}: {idx_keys}")
            except Exception as e:
                print(f"  ⚠️  獲取集合 {coll_name} 信息時出錯: {e}")
            
            print("-" * 80)
        
        # 顯示總存儲信息
        print("\n總體存儲信息:")
        print(f"總文檔數: {total_docs}")
        print(f"總存儲大小: {format_size(total_size)}")
        print(f"總索引大小: {format_size(total_index_size)}")
        print(f"總佔用空間: {format_size(total_size + total_index_size)}")
        
        return True
    except Exception as e:
        print(f"❌ 檢查 Railway MongoDB 失敗: {e}")
        return False
    finally:
        if 'client' in locals():
            client.close()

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

if __name__ == "__main__":
    print("🔍 Railway MongoDB 使用情況檢查工具")
    print("=" * 50)
    print(f"運行時間: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    
    if not setup_railway_uri():
        print("❌ 無法設置 Railway URI")
        sys.exit(1)
        
    if not check_railway_db():
        print("❌ 檢查失敗")
        sys.exit(1)
        
    print("\n✅ 檢查完成")
