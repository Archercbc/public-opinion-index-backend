#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
檢查 MongoDB 中的重複用戶和 target 資料
"""

import os
import sys
from pymongo import MongoClient
from collections import defaultdict, Counter
import json

def check_duplicates():
    """檢查 MongoDB 中的重複資料"""
    try:
        # 連接 MongoDB
        client = MongoClient('mongodb://localhost:27017/')
        db = client['legislator_recall']
        collection = db['crawler_data']
        
        print("🔍 開始檢查 MongoDB 重複資料...")
        
        # 1. 檢查總記錄數
        total_records = collection.count_documents({})
        print(f"📊 總記錄數: {total_records}")
        
        # 2. 檢查 target 分佈
        print("\n📋 Target 分佈:")
        target_pipeline = [
            {"$group": {"_id": "$target", "count": {"$sum": 1}}},
            {"$sort": {"count": -1}}
        ]
        target_stats = list(collection.aggregate(target_pipeline))
        for stat in target_stats:
            print(f"  - {stat['_id']}: {stat['count']} 條記錄")
        
        # 3. 檢查 target_type 分佈
        print("\n📋 Target Type 分佈:")
        target_type_pipeline = [
            {"$group": {"_id": "$target_type", "count": {"$sum": 1}}},
            {"$sort": {"count": -1}}
        ]
        target_type_stats = list(collection.aggregate(target_type_pipeline))
        for stat in target_type_stats:
            print(f"  - {stat['_id']}: {stat['count']} 條記錄")
        
        # 4. 檢查平台分佈
        print("\n📋 Platform 分佈:")
        platform_pipeline = [
            {"$group": {"_id": "$platform", "count": {"$sum": 1}}},
            {"$sort": {"count": -1}}
        ]
        platform_stats = list(collection.aggregate(platform_pipeline))
        for stat in platform_stats:
            print(f"  - {stat['_id']}: {stat['count']} 條記錄")
        
        # 5. 檢查重複用戶（同一 target + user_name + platform）
        print("\n🔍 檢查重複用戶...")
        duplicate_pipeline = [
            {
                "$group": {
                    "_id": {
                        "target": "$target",
                        "user_name": "$user_name", 
                        "platform": "$platform"
                    },
                    "count": {"$sum": 1}
                }
            },
            {"$match": {"count": {"$gt": 1}}},
            {"$sort": {"count": -1}}
        ]
        duplicates = list(collection.aggregate(duplicate_pipeline))
        
        if duplicates:
            print(f"❌ 發現 {len(duplicates)} 組重複用戶:")
            for dup in duplicates[:10]:  # 只顯示前10組
                print(f"  - {dup['_id']['target']} | {dup['_id']['user_name']} | {dup['_id']['platform']}: {dup['count']} 條")
            if len(duplicates) > 10:
                print(f"  ... 還有 {len(duplicates) - 10} 組重複")
        else:
            print("✅ 沒有發現重複用戶！")
        
        # 6. 檢查每個 target 的用戶數
        print("\n📊 每個 Target 的用戶數:")
        user_count_pipeline = [
            {
                "$group": {
                    "_id": "$target",
                    "unique_users": {"$addToSet": "$user_name"},
                    "total_records": {"$sum": 1}
                }
            },
            {
                "$project": {
                    "target": "$_id",
                    "unique_user_count": {"$size": "$unique_users"},
                    "total_records": 1
                }
            },
            {"$sort": {"unique_user_count": -1}}
        ]
        user_counts = list(collection.aggregate(user_count_pipeline))
        for stat in user_counts:
            print(f"  - {stat['target']}: {stat['unique_user_count']} 位用戶, {stat['total_records']} 條記錄")
        
        # 7. 檢查情感分析狀態
        print("\n📊 情感分析狀態:")
        sentiment_pipeline = [
            {
                "$group": {
                    "_id": {
                        "has_sentiment": {
                            "$cond": [
                                {"$and": [
                                    {"$ne": ["$情感標籤", ""]},
                                    {"$ne": ["$情感標籤", None]},
                                    {"$ne": ["$情感標籤", "null"]}
                                ]},
                                "已分析",
                                "未分析"
                            ]
                        }
                    },
                    "count": {"$sum": 1}
                }
            }
        ]
        sentiment_stats = list(collection.aggregate(sentiment_pipeline))
        for stat in sentiment_stats:
            print(f"  - {stat['_id']['has_sentiment']}: {stat['count']} 條記錄")
        
        # 8. 檢查 need_reRun 狀態
        print("\n📊 Need ReRun 狀態:")
        rerun_pipeline = [
            {
                "$group": {
                    "_id": "$need_reRun",
                    "count": {"$sum": 1}
                }
            }
        ]
        rerun_stats = list(collection.aggregate(rerun_pipeline))
        for stat in rerun_stats:
            status = "需要重新分析" if stat['_id'] else "已完成分析"
            print(f"  - {status}: {stat['count']} 條記錄")
        
        client.close()
        
        print("\n🎉 檢查完成！")
        
    except Exception as e:
        print(f"❌ 檢查失敗: {e}")

if __name__ == "__main__":
    check_duplicates()
