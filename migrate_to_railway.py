"""
將本地 MongoDB 資料遷移到 Railway MongoDB 的腳本
使用 mongodump 和 mongorestore 工具進行遷移
"""

import os
import sys
import subprocess
import datetime
import tempfile
import shutil
import time
import json
from dotenv import load_dotenv
import pymongo
from bson import ObjectId  # 添加 ObjectId 導入

# 載入 .env 檔案中的環境變數
load_dotenv()

# 獲取 Railway MongoDB 連接資訊
RAILWAY_URI = os.environ.get('RAILWAY_URI', os.environ.get('RAILWAY_MONGODB_URI'))
RAILWAY_DBNAME = os.environ.get('RAILWAY_DBNAME', 'legislator_recall')

# 本地 MongoDB 資訊
LOCAL_URI = 'mongodb://localhost:27017'
LOCAL_DBNAME = 'legislator_recall'

# 臨時目錄，用於存放 dump 檔案
TEMP_DIR = os.path.join(tempfile.gettempdir(), f'mongodb_dump_{datetime.datetime.now().strftime("%Y%m%d_%H%M%S")}')

def check_mongodb_tools():
    """檢查 MongoDB 工具是否已安裝"""
    try:
        # 檢查 mongodump
        result = subprocess.run(['mongodump', '--version'], 
                               stdout=subprocess.PIPE, 
                               stderr=subprocess.PIPE,
                               text=True)
        if result.returncode != 0:
            print("X 未找到 mongodump 工具。請安裝 MongoDB Database Tools。")
            print("下載網址: https://www.mongodb.com/try/download/database-tools")
            return False
            
        # 檢查版本
        version_info = result.stdout
        print(f"MongoDB Tools 版本: {version_info.strip()}")
        
        # 檢查 mongorestore
        result = subprocess.run(['mongorestore', '--version'],
                               stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE,
                               text=True)
        if result.returncode != 0:
            print("X 未找到 mongorestore 工具。請安裝 MongoDB Database Tools。")
            print("下載網址: https://www.mongodb.com/try/download/database-tools")
            return False

        print("V 已找到 MongoDB 工具。")
        return True
    except FileNotFoundError:
        print("X MongoDB 工具未安裝。請安裝 MongoDB Database Tools。")
        print("下載網址: https://www.mongodb.com/try/download/database-tools")
        return False

def dump_local_mongodb():
    """從本地 MongoDB 匯出資料"""
    print(f"\n正在從本地 MongoDB 匯出資料 ({LOCAL_DBNAME})...")
    
    # 創建臨時目錄
    os.makedirs(TEMP_DIR, exist_ok=True)
    
    # 構建 mongodump 命令
    cmd = [
        'mongodump',
        '--uri', LOCAL_URI,
        '--db', LOCAL_DBNAME,
        '--out', TEMP_DIR
    ]
    
    # 執行命令
    try:
        result = subprocess.run(cmd, 
                               stdout=subprocess.PIPE, 
                               stderr=subprocess.PIPE,
                               text=True)
        
        if result.returncode != 0:
            print(f"X 匯出本地資料失敗: {result.stderr}")
            return False
        
        print("V 本地資料匯出成功。")
        print(f"- 暫存目錄: {TEMP_DIR}")
        return True
    except Exception as e:
        print(f"X 匯出過程中發生錯誤: {str(e)}")
        return False

def test_railway_connection():
    """直接測試與 Railway MongoDB 的連接"""
    print("\n直接測試與 Railway MongoDB 的連接...")
    
    try:
        # 使用 pymongo 直接連接
        print(f"正在連接到: {RAILWAY_URI}")
        client = pymongo.MongoClient(RAILWAY_URI, serverSelectionTimeoutMS=5000)
        # 先ping一下測試連接
        client.admin.command('ping')
        
        # 列出資料庫
        db_names = client.list_database_names()
        print(f"可用資料庫: {', '.join(db_names)}")
        
        # 獲取目標資料庫
        db = client[RAILWAY_DBNAME]
        
        # 列出集合
        collections = db.list_collection_names()
        print(f"資料庫 {RAILWAY_DBNAME} 中的集合: {', '.join(collections) if collections else '無'}")
        
        print("V 成功連接到 Railway MongoDB！")
        return True
    except pymongo.errors.ConfigurationError as e:
        print(f"X 連接配置錯誤: {str(e)}")
        print("請檢查連接字串格式是否正確")
        return False
    except pymongo.errors.OperationFailure as e:
        print(f"X 操作失敗: {str(e)}")
        if "Authentication failed" in str(e):
            print("認證失敗，請檢查用戶名和密碼是否正確")
        return False
    except Exception as e:
        print(f"X 連接測試失敗: {str(e)}")
        return False
    finally:
        if 'client' in locals():
            client.close()

def restore_to_railway():
    """將資料匯入到 Railway MongoDB"""
    if not RAILWAY_URI:
        print("X 未設定 RAILWAY_URI 環境變數。請在 .env 檔案中設定。")
        return False
    
    print(f"\n正在將資料匯入到 Railway MongoDB ({RAILWAY_DBNAME})...")
    
    # 檢查 dump 目錄是否存在
    dump_path = os.path.join(TEMP_DIR, LOCAL_DBNAME)
    if not os.path.exists(dump_path):
        print(f"X 匯出目錄不存在: {dump_path}")
        return False
    
    # 列出將要匯入的文件
    print("將匯入以下集合:")
    for file in os.listdir(dump_path):
        if file.endswith('.bson'):
            collection = file.replace('.bson', '')
            print(f"  - {collection}")
    
    # 先測試連接
    if not test_railway_connection():
        print("! 無法連接到 Railway MongoDB，但仍會嘗試執行 mongorestore 命令...")
    
    # 構建 mongorestore 命令
    # 將 URI 分解，以避免身份驗證問題
    if '@' in RAILWAY_URI:
        # 解析 URI 組件
        uri_parts = RAILWAY_URI.split('@')
        auth_part = uri_parts[0].replace('mongodb://', '')
        host_part = uri_parts[1]
        
        # 分離用戶名和密碼
        auth_parts = auth_part.split(':')
        username = auth_parts[0]
        password = auth_parts[1]
        
        # 使用單獨的身份驗證參數
        cmd = [
            'mongorestore',
            '--host', host_part,
            '--username', username,
            '--password', password,
            '--authenticationDatabase', 'admin',  # 通常使用 admin 資料庫進行身份驗證
            '--db', RAILWAY_DBNAME,
            '--drop',
            dump_path
        ]
    else:
        # 如果 URI 不包含 @，則使用標準格式
        cmd = [
            'mongorestore',
            '--uri', RAILWAY_URI,
            '--db', RAILWAY_DBNAME,
            '--drop',
            dump_path
        ]
    
    # 將命令打印出來，但隱藏密碼
    safe_cmd = cmd.copy()
    if '@' in RAILWAY_URI:
        # 如果使用分解的 URI
        password_index = cmd.index('--password') + 1
        if password_index < len(safe_cmd):
            safe_cmd[password_index] = '******'
    elif RAILWAY_URI and 'password' in RAILWAY_URI:
        # 如果使用完整 URI
        safe_uri = RAILWAY_URI.replace(RAILWAY_URI.split('@')[0], 'mongodb://***:***')
        uri_index = cmd.index('--uri') + 1
        if uri_index < len(safe_cmd):
            safe_cmd[uri_index] = safe_uri
            
    print(f"執行命令: {' '.join(safe_cmd)}")
    
    # 執行命令
    try:
        result = subprocess.run(cmd, 
                               stdout=subprocess.PIPE, 
                               stderr=subprocess.PIPE,
                               text=True)
        
        if result.returncode != 0:
            print(f"X 匯入 Railway 失敗，錯誤訊息:")
            print(result.stderr)
            
            # 特殊診斷：當 PyMongo 可以連接但 mongorestore 無法連接時
            if "Authentication failed" in result.stderr and test_railway_connection():
                print("\n! 特殊情況：PyMongo 可以連接但 mongorestore 無法連接")
                print("可能的解決方案:")
                print("1. 檢查 MongoDB 工具版本 - 嘗試更新到最新版本")
                print("2. 使用手動方法 - 先匯出到文件，然後手動上傳到 Railway")
                print("3. 嘗試使用不同的連接格式:")
                print("   - 使用 SRV 格式的連接字串")
                print("   - 移除連接字串中的資料庫名稱")
                print("   - 嘗試使用環境變數傳遞密碼")
            
            return False
        
        # 檢查輸出中是否包含成功匯入的訊息
        if "successfully" in result.stdout or "成功" in result.stdout:
            print("V 資料成功匯入 Railway MongoDB！")
            print("詳細輸出:")
            print(result.stdout)
            return True
        else:
            print("! 匯入可能未完全成功，詳細輸出:")
            print(result.stdout)
            if result.stderr:
                print("錯誤輸出:")
                print(result.stderr)
            
            # 嘗試直接連接並檢查
            print("\n正在直接檢查 Railway MongoDB...")
            return test_railway_connection()
    except Exception as e:
        print(f"X 匯入過程中發生錯誤: {str(e)}")
        return False

def cleanup():
    """清理臨時檔案"""
    try:
        if os.path.exists(TEMP_DIR):
            shutil.rmtree(TEMP_DIR)
            print(f"V 已清理暫存目錄: {TEMP_DIR}")
    except Exception as e:
        print(f"! 清理暫存目錄時發生錯誤: {str(e)}")

def verify_migration():
    """驗證遷移是否成功"""
    print("\n正在驗證遷移結果...")
    
    try:
        # 直接使用 pymongo 檢查 Railway MongoDB
        client = pymongo.MongoClient(RAILWAY_URI, serverSelectionTimeoutMS=5000)
        db = client[RAILWAY_DBNAME]
        
        # 列出所有集合
        collections = db.list_collection_names()
        
        print("\n驗證結果:")
        print(f"找到 {len(collections)} 個集合:")
        
        if not collections:
            print("! 未在 Railway MongoDB 中找到任何集合！")
            print("可能原因:")
            print("1. 匯入過程未成功完成")
            print("2. 匯入時使用了不同的資料庫名稱")
            print("3. 連接資訊不正確")
            
            # 檢查所有資料庫
            try:
                all_dbs = client.list_database_names()
                print(f"\n所有可用的資料庫: {', '.join(all_dbs)}")
                
                # 檢查每個資料庫
                for db_name in all_dbs:
                    if db_name not in ['admin', 'local', 'config']:
                        temp_db = client[db_name]
                        temp_collections = temp_db.list_collection_names()
                        if temp_collections:
                            print(f"資料庫 '{db_name}' 中的集合: {', '.join(temp_collections)}")
            except Exception as db_err:
                print(f"列出所有資料庫時出錯: {str(db_err)}")
            
            return False
        
        # 顯示每個集合的文檔數量
        for i, collection_name in enumerate(collections, 1):
            doc_count = db[collection_name].count_documents({})
            print(f"  {i}. {collection_name} ({doc_count} 個文檔)")
        
        # 顯示樣本文檔
        if 'legislators' in collections:
            sample = db['legislators'].find_one()
            if sample:
                print("\n集合 legislators 的樣本文檔:")
                # 將 ObjectId 轉換為字符串以便顯示
                sample_dict = {k: str(v) if isinstance(v, ObjectId) else v for k, v in sample.items()}
                # 只顯示部分欄位，避免輸出過長
                display_sample = {k: sample_dict[k] for k in list(sample_dict.keys())[:5]}
                display_sample["..."] = "省略其他欄位"
                print(json.dumps(display_sample, ensure_ascii=False, indent=2))
        
        if 'crawler_data' in collections:
            sample = db['crawler_data'].find_one()
            if sample:
                print("\n集合 crawler_data 的樣本文檔:")
                # 將 ObjectId 轉換為字符串以便顯示
                sample_dict = {k: str(v) if isinstance(v, ObjectId) else v for k, v in sample.items()}
                # 只顯示部分欄位，避免輸出過長
                display_sample = {k: sample_dict[k] for k in list(sample_dict.keys())[:5]}
                display_sample["..."] = "省略其他欄位"
                print(json.dumps(display_sample, ensure_ascii=False, indent=2))
        
        print("\n驗證通過: 資料已成功遷移到 Railway MongoDB！")
        return True
    except Exception as e:
        print(f"X 驗證過程中發生錯誤: {str(e)}")
        return False
    finally:
        if 'client' in locals():
            client.close()

def generate_manual_restore_script():
    """生成手動還原的腳本檔案"""
    script_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'manual_restore.bat')
    
    # 獲取連接組件
    if '@' in RAILWAY_URI:
        uri_parts = RAILWAY_URI.split('@')
        auth_part = uri_parts[0].replace('mongodb://', '')
        host_part = uri_parts[1]
        
        auth_parts = auth_part.split(':')
        username = auth_parts[0]
        password = auth_parts[1]
        
        script_content = f"""@echo off
echo 手動還原 MongoDB 資料

set MONGO_USERNAME={username}
set MONGO_PASSWORD={password}
set MONGO_HOST={host_part}
set MONGO_DB={RAILWAY_DBNAME}

echo 正在連接到 Railway MongoDB...
echo 主機: %MONGO_HOST%
echo 使用者: %MONGO_USERNAME%
echo 資料庫: %MONGO_DB%

REM 建立臨時目錄
mkdir temp_dump
cd temp_dump

REM 從本地匯出
echo 正在從本地匯出...
mongodump --uri=mongodb://localhost:27017/{LOCAL_DBNAME} --out=.

REM 嘗試多種方式匯入
echo 正在嘗試方式 1...
mongorestore --host %MONGO_HOST% --username %MONGO_USERNAME% --password %MONGO_PASSWORD% --authenticationDatabase admin --db %MONGO_DB% --drop {LOCAL_DBNAME}

echo 如果方式 1 失敗，嘗試方式 2...
mongorestore --uri="mongodb://%MONGO_USERNAME%:%MONGO_PASSWORD%@%MONGO_HOST%/%MONGO_DB%" --drop {LOCAL_DBNAME}

echo 如果方式 2 失敗，嘗試方式 3...
mongorestore --uri="mongodb+srv://%MONGO_USERNAME%:%MONGO_PASSWORD%@%MONGO_HOST%/%MONGO_DB%" --drop {LOCAL_DBNAME}

cd ..
echo 清理臨時檔案...
rmdir /s /q temp_dump

echo 操作完成，請登入 Railway 控制台檢查資料是否已成功匯入。
pause
"""
    else:
        script_content = f"""@echo off
echo 手動還原 MongoDB 資料

echo 正在連接到 Railway MongoDB...
echo URI: {RAILWAY_URI}
echo 資料庫: {RAILWAY_DBNAME}

REM 建立臨時目錄
mkdir temp_dump
cd temp_dump

REM 從本地匯出
echo 正在從本地匯出...
mongodump --uri=mongodb://localhost:27017/{LOCAL_DBNAME} --out=.

REM 嘗試匯入
echo 正在嘗試匯入...
mongorestore --uri="{RAILWAY_URI}" --db {RAILWAY_DBNAME} --drop {LOCAL_DBNAME}

cd ..
echo 清理臨時檔案...
rmdir /s /q temp_dump

echo 操作完成，請登入 Railway 控制台檢查資料是否已成功匯入。
pause
"""
    
    with open(script_path, 'w') as f:
        f.write(script_content)
    
    print(f"\nV 已生成手動還原腳本: {script_path}")
    print("如果自動遷移失敗，您可以嘗試執行此腳本進行手動操作。")

def build_migration_script():
    """生成可執行的遷移批次檔"""
    script_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'migrate_to_railway.bat')
    
    script_content = f"""@echo off
echo 正在將本地 MongoDB 資料遷移到 Railway...

REM 從本地 MongoDB 匯出
echo 正在從本地 MongoDB 匯出資料 ({LOCAL_DBNAME})...
mongodump --uri={LOCAL_URI} --db={LOCAL_DBNAME} --out=temp_dump

REM 匯入到 Railway MongoDB
echo 正在將資料匯入到 Railway MongoDB ({RAILWAY_DBNAME})...
mongorestore --uri="{RAILWAY_URI}" --nsFrom={LOCAL_DBNAME}.* --nsTo={RAILWAY_DBNAME}.* --drop temp_dump\\{LOCAL_DBNAME}

REM 清理臨時檔案
echo 正在清理臨時檔案...
rmdir /s /q temp_dump

echo 遷移完成！請執行 test_railway_connection.py 檢查結果

pause
"""
    
    with open(script_path, 'w') as f:
        f.write(script_content)
    
    print(f"\nV 已生成遷移批次檔: {script_path}")
    print("您可以直接執行該批次檔進行資料遷移。")

def main():
    """主函數"""
    print("=" * 60)
    print("本地 MongoDB 遷移到 Railway 工具")
    print("=" * 60)
    
    # 檢查環境變數
    if not RAILWAY_URI:
        print("X 未設定 RAILWAY_URI 環境變數。請在 .env 檔案中設定。")
        return False

    # 顯示遷移資訊
    print(f"本地 MongoDB: {LOCAL_URI}/{LOCAL_DBNAME}")

    # 隱藏密碼顯示
    safe_uri = RAILWAY_URI
    if '@' in RAILWAY_URI:
        user_part = RAILWAY_URI.split('@')[0]
        rest_part = RAILWAY_URI.split('@')[1]
        safe_uri = "mongodb://***:***@" + rest_part
    print(f"Railway MongoDB: {safe_uri}/{RAILWAY_DBNAME}")
    
    # 預先測試 Railway 連接
    print("\n正在預先測試 Railway MongoDB 連接...")
    if not test_railway_connection():
        print("\nX Railway MongoDB 連接失敗！")
        print("可能的原因:")
        print("1. Railway 密碼已更改 - 請登入 Railway 控制台獲取最新連接字串")
        print("2. 網絡問題 - 請檢查您的網絡連接")
        print("3. Railway 服務暫時不可用 - 請稍後再試")
        print("\n是否仍要繼續嘗試遷移? (y/n)")
        force_choice = input().strip().lower()
        if force_choice != 'y':
            print("已取消操作。")
            return False
    
    # 確認是否繼續
    print("\n! 此操作將覆蓋 Railway MongoDB 中的現有資料！")
    print("是否繼續? (y/n)")
    choice = input().strip().lower()
    if choice != 'y':
        print("已取消操作。")
        return False
    
    # 檢查工具
    if not check_mongodb_tools():
        # 生成批次檔作為替代方案
        print("\n由於未找到 MongoDB 工具，將為您生成遷移批次檔。")
        print("請先安裝 MongoDB Database Tools 後再執行該批次檔。")
        build_migration_script()
        return False
    
    try:
        # 步驟 1: 從本地 MongoDB 匯出
        if not dump_local_mongodb():
            return False
        
        # 步驟 2: 匯入到 Railway MongoDB
        restore_success = restore_to_railway()
        if not restore_success:
            print("\n由於使用 mongorestore 匯入失敗，將為您生成手動還原腳本。")
            generate_manual_restore_script()
            
            print("\n是否仍要繼續進行後續步驟? (y/n)")
            continue_choice = input().strip().lower()
            if continue_choice != 'y':
                print("已中止操作。")
                return False
        
        # 步驟 3: 驗證遷移結果
        verification_success = verify_migration()
        if not verification_success:            
            print("\n! 遷移可能未完全成功，請手動檢查資料。")
            
        # 步驟 4: 自動建立索引
        print("\n是否要自動建立索引? (y/n)")
        choice = input().strip().lower()
        if choice == 'y':
            print("\n正在建立索引...")
            try:
                # 連接到 Railway MongoDB
                client = pymongo.MongoClient(RAILWAY_URI)
                db = client[RAILWAY_DBNAME]
                
                print("正在為 Railway MongoDB 建立索引...")
                
                # crawler_data 集合的索引
                print("正在為 crawler_data 集合建立索引...")
                crawler_col = db['crawler_data']
                
                # 取得現有索引
                existing_indexes = crawler_col.index_information()
                existing_keys = []
                for idx_info in existing_indexes.values():
                    existing_keys.append(tuple((field, direction) for field, direction in idx_info['key']))
                
                # 檢查索引是否存在再創建
                def create_index_if_not_exists(collection, keys, **kwargs):
                    key_tuple = tuple(keys)
                    if key_tuple not in existing_keys:
                        try:
                            collection.create_index(keys, **kwargs)
                            print(f"  - 成功建立索引: {keys}")
                        except Exception as e:
                            print(f"  - 建立索引失敗: {keys}, 錯誤: {str(e)}")
                    else:
                        print(f"  - 索引已存在: {keys}")
                
                # 1. 名稱索引
                print("  - 建立 name 索引...")
                create_index_if_not_exists(crawler_col, [("name", 1)], background=True)
                
                # 2. 日期索引
                print("  - 建立 日期 索引...")
                create_index_if_not_exists(crawler_col, [("日期", 1)], background=True)
                
                # 3. 名稱+日期複合索引
                print("  - 建立 name+日期 複合索引...")
                create_index_if_not_exists(crawler_col, [("name", 1), ("日期", 1)], background=True)
                
                # 4. 情感標籤索引
                print("  - 建立 情感標籤 索引...")
                create_index_if_not_exists(crawler_col, [("情感標籤", 1)], background=True)
                
                # 5. 名稱+情感標籤複合索引
                print("  - 建立 name+情感標籤 複合索引...")
                create_index_if_not_exists(crawler_col, [("name", 1), ("情感標籤", 1)], background=True)
                
                # legislators 集合的索引
                print("\n正在為 legislators 集合建立索引...")
                legislators_col = db['legislators']
                
                # 更新現有索引列表
                existing_indexes = legislators_col.index_information()
                existing_keys = []
                for idx_info in existing_indexes.values():
                    existing_keys.append(tuple((field, direction) for field, direction in idx_info['key']))
                
                # 1. 名稱索引
                print("  - 建立 legislators.name 索引...")
                create_index_if_not_exists(legislators_col, [("name", 1)], background=True)
                
                print("\nV 索引建立完成!")
                
                # 顯示所有索引
                crawler_indexes = crawler_col.index_information()
                legislators_indexes = legislators_col.index_information()
                
                print(f"\ncrawler_data 集合共有 {len(crawler_indexes)} 個索引:")
                for name, info in crawler_indexes.items():
                    keys = ", ".join([f"{field}: {direction}" for field, direction in info['key']])
                    print(f"  - {name}: {{ {keys} }}")
                    
                print(f"\nlegislators 集合共有 {len(legislators_indexes)} 個索引:")
                for name, info in legislators_indexes.items():
                    keys = ", ".join([f"{field}: {direction}" for field, direction in info['key']])
                    print(f"  - {name}: {{ {keys} }}")
                
            except ImportError:
                print("X 無法導入必要的模組")
            except Exception as e:
                print(f"X 建立索引時發生錯誤: {str(e)}")
        
        print("\nV 遷移程序完成！")
        return True
    
    finally:
        # 清理臨時檔案
        cleanup()

if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
