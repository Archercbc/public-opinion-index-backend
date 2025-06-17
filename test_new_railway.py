"""
測試 Railway MongoDB 連接的簡單腳本
"""

import os
import sys
import time
import socket
from pymongo import MongoClient
from pymongo.errors import ConnectionFailure, ServerSelectionTimeoutError
from dotenv import load_dotenv

# 載入環境變數
load_dotenv()

def test_tcp_connection(host, port, timeout=5):
    """測試基本 TCP 連接"""
    print(f"測試 TCP 連接到 {host}:{port}...")
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        result = sock.connect_ex((host, port))
        sock.close()
        
        if result == 0:
            print(f"✅ TCP 連接成功: 可以連接到 {host}:{port}")
            return True
        else:
            print(f"❌ TCP 連接失敗: 無法連接到 {host}:{port}，錯誤碼：{result}")
            return False
    except Exception as e:
        print(f"❌ TCP 連接測試錯誤: {str(e)}")
        return False

def test_railway_connection():
    """測試 Railway MongoDB 連接"""
    railway_uri = os.environ.get('RAILWAY_URI')
    railway_dbname = os.environ.get('RAILWAY_DBNAME', 'legislator_recall')
    
    if not railway_uri:
        print("❌ 未設定 RAILWAY_URI 環境變數")
        return False
    
    # 從 URI 解析主機和端口
    if '@' in railway_uri:
        host_part = railway_uri.split('@')[1].split('/')[0]
        if ':' in host_part:
            host, port_str = host_part.split(':')
            port = int(port_str)
        else:
            host = host_part
            port = 27017
    else:
        print("❌ 無法從 URI 解析主機和端口")
        return False
    
    # 先測試 TCP 連接
    if not test_tcp_connection(host, port):
        print("由於 TCP 連接失敗，跳過 MongoDB 連接測試")
        return False
    
    # 顯示連接資訊 (隱藏密碼)
    masked_uri = railway_uri.replace(railway_uri.split(':')[2].split('@')[0], '********')
    print(f"正在連接到 Railway MongoDB: {masked_uri}")
    
    try:
        # 設定較短的超時時間
        client = MongoClient(
            railway_uri,
            serverSelectionTimeoutMS=10000,  # 10秒
            connectTimeoutMS=10000,
            socketTimeoutMS=15000,
            retryWrites=True,
            retryReads=True
        )
        
        # 測試連接
        print("嘗試 ping MongoDB 伺服器...")
        client.admin.command('ping')
        print(f"✅ Railway MongoDB 連接成功!")
        
        # 顯示數據庫信息
        db = client[railway_dbname]
        print(f"嘗試列出 '{railway_dbname}' 資料庫中的集合...")
        collections = db.list_collection_names()
        print(f"資料庫 '{railway_dbname}' 中有 {len(collections)} 個集合")
        
        if collections:
            print("集合列表:")
            for i, coll in enumerate(collections, 1):
                print(f"  {i}. {coll}")
                # 不在這裡計算文檔數量，避免超時
        
        client.close()
        print("MongoDB 連接已關閉")
        return True
    
    except ConnectionFailure as e:
        print(f"❌ Railway MongoDB 連接失敗: {str(e)}")
    except ServerSelectionTimeoutError as e:
        print(f"❌ Railway MongoDB 連接超時: {str(e)}")
    except Exception as e:
        print(f"❌ 發生未知錯誤: {str(e)}")
    
    print("嘗試使用替代方法連接...")
    try:
        # 嘗試使用 direct 連接
        print("嘗試使用直接連接方式...")
        client = MongoClient(
            railway_uri,
            directConnection=True,
            serverSelectionTimeoutMS=10000,
            connectTimeoutMS=10000,
            socketTimeoutMS=15000,
            retryWrites=True,
            retryReads=True
        )
        
        # 測試連接
        client.admin.command('ping')
        print(f"✅ 使用直接連接方式成功!")
        client.close()
        return True
    except Exception as e:
        print(f"❌ 直接連接方式也失敗: {str(e)}")
    
    print("MongoDB 連接已關閉")
    
    # 提供建議
    print("\n可能的問題:")
    print("1. Railway MongoDB 可能沒有對外開放連接")
    print("2. 您的 IP 可能不在允許連接的白名單中")
    print("3. 連接字串中的帳號或密碼可能不正確")
    print("4. Railway 可能限制了連接來源")
    
    print("\n建議的解決方案:")
    print("1. 檢查 Railway 控制台中的 MongoDB 設定")
    print("2. 確認 MongoDB 服務是否已啟動")
    print("3. 使用 Railway CLI 連接: railway connect MongoDB")
    print("4. 在 Railway 控制台建立專用的環境變數")
    
    return False

if __name__ == "__main__":
    print("=" * 60)
    print("Railway MongoDB 連接測試".center(60))
    print("=" * 60)
    print(f"執行時間: {time.strftime('%Y-%m-%d %H:%M:%S')}")
    print()
    
    success = test_railway_connection()
    
    print("\n" + "=" * 60)
    print(f"測試結果: {'成功' if success else '失敗'}")
    print("=" * 60)
    
    sys.exit(0 if success else 1)
