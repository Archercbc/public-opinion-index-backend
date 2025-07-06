#!/usr/bin/env python3
"""
MongoDB 資料結構定義和連接管理
"""

import os
from datetime import datetime
from pymongo import MongoClient
from typing import Dict, Any, Optional

class MongoDBManager:
    """統一的MongoDB管理器"""
    
    def __init__(self, uri: str = None, database: str = None):
        # 使用預設值或從環境變數獲取
        self.uri = uri or os.getenv('MONGODB_URI', 'mongodb://localhost:27017')
        self.database_name = database or os.getenv('MONGODB_DBNAME', 'legislator_recall')
        
        self.client = None
        self.db = None
        self._connect()
    
    def _connect(self):
        """建立MongoDB連接"""
        try:
            # 使用基本URI，不在URI中包含資料庫名
            if self.uri.endswith('/'):
                base_uri = self.uri.rstrip('/')
            else:
                base_uri = self.uri
                
            print(f"嘗試連接 MongoDB: {base_uri}")
            self.client = MongoClient(base_uri, serverSelectionTimeoutMS=5000)
            
            # 測試連接
            self.client.admin.command('ping')
            self.db = self.client[self.database_name]
            
            print(f"✅ MongoDB 連接成功")
            print(f"   資料庫: {self.database_name}")
            print(f"   Collections: {self.db.list_collection_names()}")
            
        except Exception as e:
            print(f"❌ MongoDB 連接失敗: {e}")
            print("使用模擬模式運行")
            self.client = None
            self.db = None
    
    def get_database(self):
        """獲取資料庫實例"""
        return self.db
    
    def get_collection(self, collection_name: str):
        """獲取集合實例"""
        if self.db:
            return self.db[collection_name]
        return None
    
    def close(self):
        """關閉連接"""
        if self.client:
            self.client.close()

# MongoDB 資料結構定義
MONGODB_SCHEMAS = {
    "crawler_data": {
        "description": "爬蟲收集的用戶資料",
        "structure": {
            "_id": "ObjectId (自動生成)",
            "legislator_name": "str - 立委姓名",
            "user_name": "str - 用戶名稱",
            "latest_comment_time": "datetime - 最新留言時間",
            "total_comments": "int - 總留言數",
            "platforms": "dict - 各平台留言統計",
            "sentiment_summary": "dict - 情感分析摘要",
            "emotion_summary": "dict - 情緒分析摘要",
            "crawler_data": "list - 完整爬蟲資料",
            "last_updated": "datetime - 最後更新時間",
            "data_source": "str - 資料來源標識"
        },
        "indexes": [
            {"legislator_name": 1},
            {"user_name": 1},
            {"legislator_name": 1, "user_name": 1},
            {"last_updated": -1}
        ]
    },
    
    "legislators": {
        "description": "立委統計資料（預計算的時間序列數據）",
        "structure": {
            "_id": "ObjectId (自動生成)",
            "legislator_name": "str - 立委姓名",
            "last_updated": "datetime - 最後更新時間",
            "total_comments": "int - 總留言數",
            "total_users": "int - 總用戶數",
            "date_range": {
                "start": "datetime - 資料開始時間",
                "end": "datetime - 資料結束時間"
            },
            "time_periods": {
                "1y": {
                    "period_name": "str - 期間名稱",
                    "total_points": "int - 數據點總數",
                    "data_points": [
                        {
                            "date": "datetime - 時間點",
                            "timestamp": "float - 時間戳",
                            "cumulative_comments": "int - 累積留言數",
                            "cumulative_users": "int - 累積用戶數",
                            "platform_breakdown": {
                                "youtube": "int",
                                "ptt": "int",
                                "threads": "int",
                                "facebook": "int"
                            },
                            "sentiment_breakdown": {
                                "positive": "int",
                                "negative": "int", 
                                "neutral": "int"
                            },
                            "point_index": "int - 點索引",
                            "period_progress": "float - 期間進度 (0-1)"
                        }
                    ],
                    "summary": {
                        "final_comments": "int - 最終留言數",
                        "final_users": "int - 最終用戶數",
                        "growth_rate": "float - 成長率"
                    }
                }
                # "6m", "3m", "1m", "2w", "1w" 結構相同
            }
        },
        "indexes": [
            {"legislator_name": 1},
            {"last_updated": -1}
        ]
    }
}

def create_sample_data():
    """創建示例數據"""
    
    # crawler_data 示例
    crawler_data_sample = {
        "legislator_name": "葉元之",
        "user_name": "user123",
        "latest_comment_time": datetime.now(),
        "total_comments": 15,
        "platforms": {
            "youtube": 8,
            "ptt": 5,
            "threads": 2
        },
        "sentiment_summary": {
            "positive": 6,
            "negative": 4,
            "neutral": 5
        },
        "emotion_summary": {
            "joy": 3,
            "anger": 2,
            "sadness": 1,
            "fear": 1,
            "surprise": 2,
            "neutral": 6
        },
        "crawler_data": [
            {
                "用戶": "user123",
                "留言": "這個政策很好",
                "日期": "2025-07-06 10:30:00",
                "平台": "youtube",
                "sentiment_label": "positive",
                "emotion_label": "joy",
                "timestamp": datetime.now().timestamp()
            }
        ],
        "last_updated": datetime.now(),
        "data_source": "social_media_crawler_v2"
    }
    
    # legislators 示例
    legislators_sample = {
        "legislator_name": "葉元之",
        "last_updated": datetime.now(),
        "total_comments": 1500,
        "total_users": 850,
        "date_range": {
            "start": datetime(2024, 1, 1),
            "end": datetime.now()
        },
        "time_periods": {
            "1m": {
                "period_name": "一個月",
                "total_points": 25,
                "data_points": [
                    {
                        "date": datetime(2025, 6, 6),
                        "timestamp": 1717632000,
                        "cumulative_comments": 100,
                        "cumulative_users": 75,
                        "platform_breakdown": {
                            "youtube": 60,
                            "ptt": 30,
                            "threads": 10
                        },
                        "sentiment_breakdown": {
                            "positive": 40,
                            "negative": 35,
                            "neutral": 25
                        },
                        "point_index": 0,
                        "period_progress": 0.04
                    }
                ],
                "summary": {
                    "final_comments": 450,
                    "final_users": 320,
                    "growth_rate": 15.2
                }
            }
        }
    }
    
    return crawler_data_sample, legislators_sample

def setup_mongodb_indexes(db):
    """設置MongoDB索引"""
    if not db:
        return
    
    try:
        # 為 crawler_data 創建索引
        crawler_collection = db.crawler_data
        crawler_collection.create_index("legislator_name")
        crawler_collection.create_index("user_name")
        crawler_collection.create_index([("legislator_name", 1), ("user_name", 1)], unique=True)
        crawler_collection.create_index([("last_updated", -1)])
        
        # 為 legislators 創建索引
        legislators_collection = db.legislators
        legislators_collection.create_index("legislator_name", unique=True)
        legislators_collection.create_index([("last_updated", -1)])
        
        print("✅ MongoDB 索引設置完成")
        
    except Exception as e:
        print(f"⚠️  設置索引時出錯: {e}")

def test_mongodb_connection():
    """測試MongoDB連接和資料結構"""
    print("=" * 60)
    print("MongoDB 連接測試")
    print("=" * 60)
    
    # 測試連接
    manager = MongoDBManager()
    
    if manager.db:
        print("\n📊 資料結構說明:")
        for collection_name, schema in MONGODB_SCHEMAS.items():
            print(f"\n📁 Collection: {collection_name}")
            print(f"   描述: {schema['description']}")
            print(f"   主要欄位: {list(schema['structure'].keys())}")
        
        # 設置索引
        setup_mongodb_indexes(manager.db)
        
        # 創建示例數據
        crawler_sample, legislators_sample = create_sample_data()
        print(f"\n📝 示例資料:")
        print(f"   crawler_data: {list(crawler_sample.keys())}")
        print(f"   legislators: {list(legislators_sample.keys())}")
        
    else:
        print("\n⚠️  MongoDB 未連接，顯示預期的資料結構:")
        for collection_name, schema in MONGODB_SCHEMAS.items():
            print(f"\n📁 {collection_name}:")
            print(f"   {schema['description']}")
    
    manager.close()
    print("\n" + "=" * 60)

if __name__ == "__main__":
    test_mongodb_connection()
