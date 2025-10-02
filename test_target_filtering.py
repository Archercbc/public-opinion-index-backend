#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
測試目標過濾邏輯
"""

import os
import sys
from pymongo import MongoClient

# 添加當前目錄到路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)

def test_target_filtering():
    """測試目標過濾邏輯"""
    print("🔍 測試目標過濾邏輯...")
    print("=" * 50)
    
    # 1. 檢查crawler/data中的所有檔案
    data_dir = os.path.join(current_dir, "crawler", "data")
    available_targets = set()
    
    platforms = ['youtube', 'ptt', 'threads', 'facebook']
    for platform in platforms:
        platform_dir = os.path.join(data_dir, platform)
        if os.path.exists(platform_dir):
            for filename in os.listdir(platform_dir):
                if filename.endswith('.json'):
                    target_name = filename.replace('.json', '')
                    available_targets.add(target_name)
    
    print(f"📁 crawler/data中找到 {len(available_targets)} 個目標")
    print(f"📋 目標列表: {sorted(list(available_targets))}")
    
    # 2. 檢查MongoDB中的target_type分佈
    try:
        client = MongoClient('mongodb://localhost:27017/')
        db = client['social_media_analysis']
        collection = db['crawler_data']
        
        # 查詢各類型的目標
        legislator_targets = collection.distinct('target', {'target_type': 'legislator'})
        politician_targets = collection.distinct('target', {'target_type': 'politician'})
        event_targets = collection.distinct('target', {'target_type': 'event'})
        
        print(f"\n📊 MongoDB中的target_type分佈:")
        print(f"  - legislator: {len(legislator_targets)} 個")
        print(f"  - politician: {len(politician_targets)} 個")
        print(f"  - event: {len(event_targets)} 個")
        
        # 3. 測試過濾邏輯
        print(f"\n🔍 測試過濾邏輯:")
        
        # 測試legislator過濾
        legislator_filtered = available_targets.intersection(set(legislator_targets))
        print(f"  - legislator過濾後: {len(legislator_filtered)} 個")
        print(f"    目標: {sorted(list(legislator_filtered))}")
        
        # 測試politician過濾
        politician_filtered = available_targets.intersection(set(politician_targets))
        print(f"  - politician過濾後: {len(politician_filtered)} 個")
        print(f"    目標: {sorted(list(politician_filtered))}")
        
        # 測試event過濾
        event_filtered = available_targets.intersection(set(event_targets))
        print(f"  - event過濾後: {len(event_filtered)} 個")
        print(f"    目標: {sorted(list(event_filtered))}")
        
        # 4. 檢查是否有重複分類的目標
        all_mongodb_targets = set(legislator_targets + politician_targets + event_targets)
        duplicate_targets = []
        
        for target in all_mongodb_targets:
            types = []
            if target in legislator_targets:
                types.append('legislator')
            if target in politician_targets:
                types.append('politician')
            if target in event_targets:
                types.append('event')
            
            if len(types) > 1:
                duplicate_targets.append((target, types))
        
        if duplicate_targets:
            print(f"\n⚠️ 發現重複分類的目標:")
            for target, types in duplicate_targets:
                print(f"  - {target}: {types}")
        else:
            print(f"\n✅ 沒有發現重複分類的目標")
        
        client.close()
        
    except Exception as e:
        print(f"❌ 檢查MongoDB失敗: {e}")

if __name__ == "__main__":
    test_target_filtering()
