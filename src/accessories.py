#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
輔助函數模組
提供立委數據查詢和數據庫連接功能
"""

import os
from pymongo import MongoClient
import sys
import os

# 添加父目錄到路徑，以便導入 config
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import CurrentConfig

# 獲取配置
config = CurrentConfig()  # 實例化配置類

# 初始化數據庫連接
try:
    client = MongoClient(config.MONGODB_URI)
    db = client[config.MONGODB_DBNAME]
except Exception as e:
    print(f"❌ MongoDB 連接失敗: {e}")
    db = None

def get_legislator_by_name(name):
    """
    根據立委姓名獲取基本資料
    
    Args:
        name: 立委姓名
        
    Returns:
        dict: 立委基本資料，如果不存在則返回 None
    """
    if db is None:
        return None
    
    try:
        # 優先從 legislators 集合中查找完整數據
        collection = db['legislators']
        legislator = collection.find_one({"name": name})
        
        if legislator:
            print(f"✅ 從 legislators 集合獲取到立委數據: {name}")
            return legislator
        
        # 如果沒有找到，從立委統計數據中查找
        collection = db['legislators_statistics']
        legislator = collection.find_one({"name": name})
        
        if legislator:
            print(f"⚠️ 從 legislators_statistics 集合獲取到立委數據: {name}")
            return legislator
        
        # 如果都沒有找到，返回基本資料
        print(f"⚠️ 未找到立委數據，返回基本資料: {name}")
        return {
            "name": name,
            "photo": "",
            "party": "",
            "constituency": ""
        }
        
    except Exception as e:
        print(f"❌ 查詢立委資料失敗: {e}")
        return None

def get_crawler_data(identifier, start_date=None, end_date=None, limit=None):
    """
    獲取爬蟲數據
    
    Args:
        identifier: 立委姓名或ID
        start_date: 開始日期
        end_date: 結束日期
        limit: 限制數量
        
    Returns:
        list: 爬蟲數據列表
    """
    if db is None:
        return []
    
    try:
        collection = db['crawler_data']
        
        # 構建查詢條件
        query = {"name": identifier}
        
        if start_date and end_date:
            query["日期"] = {
                "$gte": start_date,
                "$lte": end_date
            }
        
        # 執行查詢
        if limit:
            cursor = collection.find(query).limit(limit)
        else:
            cursor = collection.find(query)
        
        return list(cursor)
        
    except Exception as e:
        print(f"❌ 查詢爬蟲數據失敗: {e}")
        return []
