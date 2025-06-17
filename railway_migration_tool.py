"""
互動式 MongoDB 遷移工具
提供命令列介面，引導使用者完成本地 MongoDB 到 Railway 的遷移
"""

import os
import sys
import subprocess
import webbrowser
import time
from dotenv import load_dotenv

# 載入環境變數
load_dotenv()

def clear_screen():
    """清空命令列螢幕"""
    os.system('cls' if os.name == 'nt' else 'clear')

def print_header(title):
    """印出標題"""
    clear_screen()
    print("=" * 60)
    print(title.center(60))
    print("=" * 60)
    print()

def check_mongodb_tools():
    """檢查 MongoDB 工具是否已安裝"""
    print("檢查 MongoDB 工具...")
    
    tools = ['mongodump', 'mongorestore']
    missing_tools = []
    
    for tool in tools:
        try:
            result = subprocess.run([tool, '--version'], 
                                   stdout=subprocess.PIPE, 
                                   stderr=subprocess.PIPE)
            if result.returncode == 0:
                print(f"✅ {tool} 已安裝")
            else:
                print(f"❌ {tool} 未正確安裝")
                missing_tools.append(tool)
        except FileNotFoundError:
            print(f"❌ {tool} 未安裝")
            missing_tools.append(tool)
    
    if missing_tools:
        print("\n⚠️ 以下工具尚未安裝:")
        for tool in missing_tools:
            print(f"  - {tool}")
        
        print("\n您需要安裝 MongoDB Database Tools 才能繼續。")
        print("是否要開啟下載頁面? (y/n)")
        choice = input().strip().lower()
        
        if choice == 'y':
            webbrowser.open('https://www.mongodb.com/try/download/database-tools')
            print("\n已開啟下載頁面。請安裝後再執行此工具。")
        
        return False
    
    return True

def check_mongodb_connections():
    """檢查 MongoDB 連線"""
    print("檢查 MongoDB 連線...")
    
    # 檢查本地 MongoDB
    try:
        result = subprocess.run(['python', '-c', 'from pymongo import MongoClient; client = MongoClient("mongodb://localhost:27017"); client.admin.command("ping")'], 
                               stdout=subprocess.PIPE, 
                               stderr=subprocess.PIPE,
                               text=True)
        
        if result.returncode == 0:
            print("✅ 本地 MongoDB 連線正常")
            local_ok = True
        else:
            print(f"❌ 本地 MongoDB 連線失敗: {result.stderr}")
            local_ok = False
    except Exception as e:
        print(f"❌ 本地 MongoDB 連線檢查時發生錯誤: {str(e)}")
        local_ok = False
    
    # 檢查 Railway MongoDB
    railway_uri = os.environ.get('RAILWAY_URI')
    if not railway_uri:
        print("❌ 未設定 RAILWAY_URI 環境變數")
        railway_ok = False
    else:
        try:
            # 隱藏連接字串中的密碼
            display_uri = railway_uri
            if '@' in railway_uri:
                parts = railway_uri.split('@')
                auth_part = parts[0].split(':')
                if len(auth_part) > 2:
                    display_uri = f"{auth_part[0]}:******@{parts[1]}"
            
            print(f"正在檢查 Railway MongoDB 連線: {display_uri}")
            
            check_script = f"""
from pymongo import MongoClient
client = MongoClient('{railway_uri}', serverSelectionTimeoutMS=5000)
client.admin.command('ping')
"""
            
            result = subprocess.run([sys.executable, '-c', check_script], 
                                   stdout=subprocess.PIPE, 
                                   stderr=subprocess.PIPE,
                                   text=True)
            
            if result.returncode == 0:
                print("✅ Railway MongoDB 連線正常")
                railway_ok = True
            else:
                print(f"❌ Railway MongoDB 連線失敗: {result.stderr}")
                railway_ok = False
        except Exception as e:
            print(f"❌ Railway MongoDB 連線檢查時發生錯誤: {str(e)}")
            railway_ok = False
    
    return local_ok, railway_ok

def run_migration():
    """執行遷移程序"""
    print("\n正在啟動遷移程序...")
    
    try:
        result = subprocess.run(['python', 'migrate_to_railway.py'], 
                               text=True)
        
        if result.returncode == 0:
            print("\n✅ 遷移成功完成！")
            return True
        else:
            print("\n❌ 遷移過程發生錯誤。")
            return False
    except Exception as e:
        print(f"\n❌ 執行遷移腳本時發生錯誤: {str(e)}")
        return False

def create_indexes():
    """建立索引"""
    print("\n正在建立索引...")
    
    # 臨時設定環境變數
    os.environ['FLASK_CONFIG'] = 'railway'
    
    try:
        result = subprocess.run(['python', 'ensure_indexes.py'], 
                               text=True)
        
        if result.returncode == 0:
            print("\n✅ 索引建立成功！")
            return True
        else:
            print("\n❌ 索引建立過程發生錯誤。")
            return False
    except Exception as e:
        print(f"\n❌ 執行索引建立腳本時發生錯誤: {str(e)}")
        return False

def update_env_file():
    """更新 .env 檔案設定"""
    print("\n更新 .env 檔案...")
    
    try:
        with open('.env', 'r', encoding='utf-8') as f:
            lines = f.readlines()
        
        updated = False
        for i, line in enumerate(lines):
            if line.startswith('FLASK_CONFIG='):
                if 'railway' not in line:
                    lines[i] = 'FLASK_CONFIG=railway\n'
                    updated = True
        
        if updated:
            with open('.env', 'w', encoding='utf-8') as f:
                f.writelines(lines)
            print("✅ 已將 FLASK_CONFIG 設定為 railway")
        else:
            print("✓ FLASK_CONFIG 已經設定為 railway")
        
        return True
    except Exception as e:
        print(f"❌ 更新 .env 檔案時發生錯誤: {str(e)}")
        return False

def test_connection():
    """測試 Railway 連線"""
    print("\n測試 Railway 連線...")
    
    try:
        result = subprocess.run(['python', 'test_railway_connection.py'], 
                               text=True)
        
        if result.returncode == 0:
            print("\n✅ Railway 連線測試成功！")
            return True
        else:
            print("\n❌ Railway 連線測試失敗。")
            return False
    except Exception as e:
        print(f"\n❌ 執行連線測試腳本時發生錯誤: {str(e)}")
        return False

def main_menu():
    """主選單"""
    while True:
        print_header("MongoDB 遷移工具")
        
        print("選項:")
        print("1. 檢查 MongoDB 工具")
        print("2. 檢查 MongoDB 連線")
        print("3. 執行資料遷移")
        print("4. 建立索引")
        print("5. 測試 Railway 連線")
        print("6. 更新 .env 設定")
        print("7. 執行完整遷移流程 (包含以上所有步驟)")
        print("8. 退出")
        
        choice = input("\n請選擇操作 (1-8): ").strip()
        
        if choice == '1':
            print_header("檢查 MongoDB 工具")
            check_mongodb_tools()
            input("\n按 Enter 返回主選單...")
        
        elif choice == '2':
            print_header("檢查 MongoDB 連線")
            check_mongodb_connections()
            input("\n按 Enter 返回主選單...")
        
        elif choice == '3':
            print_header("執行資料遷移")
            run_migration()
            input("\n按 Enter 返回主選單...")
        
        elif choice == '4':
            print_header("建立索引")
            create_indexes()
            input("\n按 Enter 返回主選單...")
        
        elif choice == '5':
            print_header("測試 Railway 連線")
            test_connection()
            input("\n按 Enter 返回主選單...")
        
        elif choice == '6':
            print_header("更新 .env 設定")
            update_env_file()
            input("\n按 Enter 返回主選單...")
        
        elif choice == '7':
            print_header("執行完整遷移流程")
            
            print("步驟 1/6: 檢查 MongoDB 工具")
            if not check_mongodb_tools():
                input("\n請安裝必要工具後再繼續。按 Enter 返回主選單...")
                continue
            
            print("\n步驟 2/6: 檢查 MongoDB 連線")
            local_ok, railway_ok = check_mongodb_connections()
            if not local_ok:
                input("\n本地 MongoDB 連線失敗。按 Enter 返回主選單...")
                continue
            if not railway_ok:
                input("\nRailway MongoDB 連線失敗。請檢查 .env 中的設定。按 Enter 返回主選單...")
                continue
            
            print("\n步驟 3/6: 執行資料遷移")
            if not run_migration():
                input("\n遷移失敗。按 Enter 返回主選單...")
                continue
            
            print("\n步驟 4/6: 更新 .env 設定")
            update_env_file()
            
            print("\n步驟 5/6: 建立索引")
            create_indexes()
            
            print("\n步驟 6/6: 測試 Railway 連線")
            test_connection()
            
            print("\n✅ 完整遷移流程已完成！")
            input("\n按 Enter 返回主選單...")
        
        elif choice == '8':
            print("\n感謝使用 MongoDB 遷移工具！")
            break
        
        else:
            print("\n❌ 無效選項，請重新選擇。")
            time.sleep(1)

if __name__ == "__main__":
    main_menu()
