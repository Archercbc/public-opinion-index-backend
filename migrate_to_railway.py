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
from dotenv import load_dotenv

# 載入 .env 檔案中的環境變數
load_dotenv()

# 獲取 Railway MongoDB 連接資訊
RAILWAY_URI = os.environ.get('RAILWAY_URI')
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
            print("❌ 未找到 mongodump 工具。請安裝 MongoDB Database Tools。")
            print("下載網址: https://www.mongodb.com/try/download/database-tools")
            return False

        # 檢查 mongorestore
        result = subprocess.run(['mongorestore', '--version'],
                               stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE,
                               text=True)
        if result.returncode != 0:
            print("❌ 未找到 mongorestore 工具。請安裝 MongoDB Database Tools。")
            print("下載網址: https://www.mongodb.com/try/download/database-tools")
            return False

        print("✅ 已找到 MongoDB 工具。")
        return True
    except FileNotFoundError:
        print("❌ MongoDB 工具未安裝。請安裝 MongoDB Database Tools。")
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
            print(f"❌ 匯出本地資料失敗: {result.stderr}")
            return False
        
        print("✅ 本地資料匯出成功。")
        print(f"📁 暫存目錄: {TEMP_DIR}")
        return True
    except Exception as e:
        print(f"❌ 匯出過程中發生錯誤: {str(e)}")
        return False

def restore_to_railway():
    """將資料匯入到 Railway MongoDB"""
    if not RAILWAY_URI:
        print("❌ 未設定 RAILWAY_URI 環境變數。請在 .env 檔案中設定。")
        return False
    
    print(f"\n正在將資料匯入到 Railway MongoDB ({RAILWAY_DBNAME})...")
    
    # 構建 mongorestore 命令
    cmd = [
        'mongorestore',
        '--uri', RAILWAY_URI,
        '--nsFrom', f'{LOCAL_DBNAME}.*',
        '--nsTo', f'{RAILWAY_DBNAME}.*',
        '--drop',  # 清空目標集合後再匯入
        os.path.join(TEMP_DIR, LOCAL_DBNAME)
    ]
    
    # 執行命令
    try:
        result = subprocess.run(cmd, 
                               stdout=subprocess.PIPE, 
                               stderr=subprocess.PIPE,
                               text=True)
        
        if result.returncode != 0:
            print(f"❌ 匯入 Railway 失敗: {result.stderr}")
            return False
        
        print("✅ 資料成功匯入 Railway MongoDB！")
        return True
    except Exception as e:
        print(f"❌ 匯入過程中發生錯誤: {str(e)}")
        return False

def cleanup():
    """清理臨時檔案"""
    try:
        if os.path.exists(TEMP_DIR):
            shutil.rmtree(TEMP_DIR)
            print(f"✅ 已清理暫存目錄: {TEMP_DIR}")
    except Exception as e:
        print(f"⚠️ 清理暫存目錄時發生錯誤: {str(e)}")

def verify_migration():
    """驗證遷移是否成功"""
    print("\n正在驗證遷移結果...")
    
    try:
        # 使用 python 檢查遷移後的 Railway MongoDB
        verify_script = f"""
import pymongo
from pymongo import MongoClient

# 連接 Railway MongoDB
client = MongoClient('{RAILWAY_URI}')
db = client['{RAILWAY_DBNAME}']

# 列出所有集合
collections = db.list_collection_names()
print(f'找到 {{len(collections)}} 個集合:')
for i, coll in enumerate(collections, 1):
    count = db[coll].count_documents({{}})
    print(f'  {{i}}. {{coll}} ({{count}} 個文檔)')

# 顯示第一個集合的樣本文檔
if collections:
    sample = db[collections[0]].find_one()
    if sample:
        print(f'\\n集合 {{collections[0]}} 的樣本文檔:')
        import json
        print(json.dumps({{k: str(v) for k, v in sample.items()}}, indent=2, ensure_ascii=False))
    else:
        print(f'\\n集合 {{collections[0]}} 中沒有文檔')
"""
        
        result = subprocess.run([sys.executable, '-c', verify_script],
                               stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE,
                               text=True)
        
        if result.returncode != 0:
            print(f"❌ 驗證失敗: {result.stderr}")
            return False
        
        print("\n驗證結果:")
        print(result.stdout)
        
        # 再次確認可以連接 Railway
        check_script = f"""
import pymongo
from pymongo import MongoClient

# 連接 Railway MongoDB
client = MongoClient('{RAILWAY_URI}')

# 嘗試 ping
client.admin.command('ping')
print('✅ 成功連接到 Railway MongoDB!')
"""
        
        result = subprocess.run([sys.executable, '-c', check_script],
                               stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE,
                               text=True)
        
        if result.returncode != 0:
            print(f"❌ 連接測試失敗: {result.stderr}")
            return False
        
        print(result.stdout)
        return True
    except Exception as e:
        print(f"❌ 驗證過程中發生錯誤: {str(e)}")
        return False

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
    
    print(f"\n✅ 已生成遷移批次檔: {script_path}")
    print("您可以直接執行該批次檔進行資料遷移。")

def main():
    """主函數"""
    print("=" * 60)
    print("本地 MongoDB 遷移到 Railway 工具")
    print("=" * 60)
    
    # 檢查環境變數
    if not RAILWAY_URI:
        print("❌ 未設定 RAILWAY_URI 環境變數。請在 .env 檔案中設定。")
        return False
    
    # 顯示遷移資訊
    print(f"本地 MongoDB: {LOCAL_URI}/{LOCAL_DBNAME}")
    print(f"Railway MongoDB: {RAILWAY_URI}/{RAILWAY_DBNAME}")
    
    # 確認是否繼續
    print("\n⚠️ 此操作將覆蓋 Railway MongoDB 中的現有資料！")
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
        if not restore_to_railway():
            return False
        
        # 步驟 3: 驗證遷移結果
        if not verify_migration():
            print("\n⚠️ 遷移可能未完全成功，請手動檢查資料。")
        
        # 步驟 4: 自動建立索引
        print("\n是否要自動建立索引? (y/n)")
        choice = input().strip().lower()
        if choice == 'y':
            print("\n正在建立索引...")
            # 臨時切換環境變數
            os.environ['FLASK_CONFIG'] = 'railway'
            try:
                import ensure_indexes
                ensure_indexes.ensure_indexes()
            except ImportError:
                print("❌ 無法導入 ensure_indexes 模組")
            except Exception as e:
                print(f"❌ 建立索引時發生錯誤: {str(e)}")
        
        print("\n✅ 遷移程序完成！")
        return True
    
    finally:
        # 清理臨時檔案
        cleanup()

if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
