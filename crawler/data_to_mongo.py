#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
資料庫存儲模組

負責將處理後的資料存儲到 MongoDB
"""

import os
import json
import sys
from datetime import datetime
from pymongo import MongoClient

# 添加父目錄到路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(current_dir)
sys.path.append(parent_dir)

class DataToMongo:
    """資料庫存儲管理器"""
    
    def __init__(self, mongodb_uri=None, database_name=None):
        # 使用預設的本地 MongoDB 設定
        self.mongodb_uri = mongodb_uri or "mongodb://localhost:27017/"
        self.database_name = database_name or "social_media_analysis"
        
        try:
            self.client = MongoClient(self.mongodb_uri)
            self.db = self.client[self.database_name]
            # 測試連接
            self.client.admin.command('ping')
        except Exception as e:
            print(f"⚠️ MongoDB 連接失敗: {e}")
            print("使用模擬模式（不實際存儲資料）")
            self.client = None
            self.db = None
        
    def store_legislator_data(self, politician_name, platform_data, analysis_data=None):
        """
        存儲立委資料到 MongoDB
        
        Args:
            politician_name: 立委姓名
            platform_data: 平台資料 (dict)
            analysis_data: 分析資料 (可選)
        
        Returns:
            bool: 是否成功存儲
        """
        try:
            # 如果沒有 MongoDB 連接，使用模擬模式
            if not self.client or not self.db:
                print(f"🔄 模擬模式：{politician_name} 的資料已處理（未實際存儲到 MongoDB）")
                return True
                
            collection = self.db.legislators_data
            
            # 準備文檔
            document = {
                'politician_name': politician_name,
                'updated_at': datetime.now(),
                'platform_data': platform_data,
                'analysis_data': analysis_data or {},
                'data_source': 'social_media_crawler'
            }
            
            # 更新或插入資料
            filter_query = {'politician_name': politician_name}
            collection.replace_one(filter_query, document, upsert=True)
            
            print(f"✅ {politician_name} 的資料已存儲到 MongoDB")
            return True
            
        except Exception as e:
            print(f"❌ 存儲 {politician_name} 資料到 MongoDB 時出錯: {e}")
            return False
    
    def get_legislator_data(self, politician_name):
        """
        從 MongoDB 獲取立委資料
        
        Args:
            politician_name: 立委姓名
        
        Returns:
            dict or None: 立委資料
        """
        try:
            collection = self.db.legislators_data
            return collection.find_one({'politician_name': politician_name})
        except Exception as e:
            print(f"❌ 從 MongoDB 獲取 {politician_name} 資料時出錯: {e}")
            return None
    
    def backup_database(self, backup_dir):
        """
        備份資料庫
        
        Args:
            backup_dir: 備份目錄
        
        Returns:
            bool: 是否成功備份
        """
        try:
            os.makedirs(backup_dir, exist_ok=True)
            
            # 導出所有立委資料
            collection = self.db.legislators_data
            all_data = list(collection.find())
            
            # 將 ObjectId 轉換為字符串
            for item in all_data:
                if '_id' in item:
                    item['_id'] = str(item['_id'])
                if 'updated_at' in item and isinstance(item['updated_at'], datetime):
                    item['updated_at'] = item['updated_at'].isoformat()
            
            # 保存到檔案
            backup_file = os.path.join(backup_dir, f'mongodb_backup_{datetime.now().strftime("%Y%m%d_%H%M%S")}.json')
            with open(backup_file, 'w', encoding='utf-8') as f:
                json.dump(all_data, f, ensure_ascii=False, indent=2)
            
            print(f"✅ 資料庫已備份到: {backup_file}")
            return True
            
        except Exception as e:
            print(f"❌ 備份資料庫時出錯: {e}")
            return False
    
    def close(self):
        """關閉資料庫連接"""
        if self.client:
            self.client.close()

if __name__ == '__main__':
    # 測試用
    db_manager = DataToMongo()
    
    # 測試存儲資料
    test_data = {
        'youtube': {'videos': [], 'comments': []},
        'ptt': {'posts': [], 'comments': []},
        'threads': {'posts': [], 'comments': []}
    }
    
    success = db_manager.store_legislator_data('測試立委', test_data)
    print(f"存儲測試: {'成功' if success else '失敗'}")
    
    # 關閉連接
    db_manager.close()
