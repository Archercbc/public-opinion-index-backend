#!/usr/bin/env python3
"""
測試訪問統計功能
"""

import requests
import json
from datetime import datetime

def test_visitor_counter():
    """測試訪問統計功能"""
    base_url = "http://localhost:5001"
    
    print("🧪 開始測試訪問統計功能...")
    
    # 1. 測試初始化
    print("\n1. 測試初始化訪問統計...")
    try:
        response = requests.get(f"{base_url}/api/visitor/init")
        if response.status_code == 200:
            data = response.json()
            print(f"✅ 初始化成功: {data}")
        else:
            print(f"❌ 初始化失敗: {response.status_code}")
    except Exception as e:
        print(f"❌ 初始化錯誤: {e}")
    
    # 2. 測試記錄訪問
    print("\n2. 測試記錄訪問...")
    try:
        response = requests.post(f"{base_url}/api/visitor/record", 
                               json={"page": "/test"}, 
                               headers={"User-Agent": "TestBot/1.0"})
        if response.status_code == 200:
            data = response.json()
            print(f"✅ 記錄訪問成功: {data}")
        else:
            print(f"❌ 記錄訪問失敗: {response.status_code}")
    except Exception as e:
        print(f"❌ 記錄訪問錯誤: {e}")
    
    # 3. 測試獲取統計
    print("\n3. 測試獲取訪問統計...")
    try:
        response = requests.get(f"{base_url}/api/visitor/stats")
        if response.status_code == 200:
            data = response.json()
            print(f"✅ 獲取統計成功: {data}")
        else:
            print(f"❌ 獲取統計失敗: {response.status_code}")
    except Exception as e:
        print(f"❌ 獲取統計錯誤: {e}")
    
    # 4. 測試多次訪問記錄
    print("\n4. 測試多次訪問記錄...")
    for i in range(3):
        try:
            response = requests.post(f"{base_url}/api/visitor/record", 
                                   json={"page": f"/test-{i}"}, 
                                   headers={"User-Agent": f"TestBot/{i+1}.0"})
            if response.status_code == 200:
                data = response.json()
                print(f"✅ 第{i+1}次訪問記錄成功: 總訪問={data.get('total_visits', 0)}, 今日訪客={data.get('today_visitors', 0)}")
            else:
                print(f"❌ 第{i+1}次訪問記錄失敗: {response.status_code}")
        except Exception as e:
            print(f"❌ 第{i+1}次訪問記錄錯誤: {e}")
    
    print("\n🎉 測試完成！")

if __name__ == "__main__":
    test_visitor_counter() 