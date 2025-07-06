#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
資料庫存儲模組（重構版）

功能：
1. 增量更新 crawler_data collection (用戶詳細資料)
2. 重新計算 legislators collection (立委統計資料)
3. 支援每日增量更新流程
4. 動態時間統計功能

MongoDB 結構：
- crawler_data: 每筆 = 一個用戶對一個立委的資料
- legislators: 每筆 = 一個立委的完整統計（自動重新計算）
"""

import os
import json
import sys
import traceback
from datetime import datetime
from pymongo import MongoClient

# 添加父目錄到路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(current_dir)
sys.path.append(parent_dir)

# 導入統計模組
try:
    from .legislator_stats import LegislatorStatsUpdater
except ImportError:
    # 如果相對導入失敗，嘗試直接導入
    from legislator_stats import LegislatorStatsUpdater

class DataToMongo:
    """增量更新資料庫存儲管理器"""
    
    def __init__(self, mongodb_uri=None, database_name=None):
        # 使用預設值，配合用戶的實際資料庫名稱
        self.mongodb_uri = mongodb_uri or "mongodb://localhost:27017/"
        self.database_name = database_name or "legislator_recall"
        
        try:
            # 直接使用基本URI，不要在URI中包含資料庫名
            if self.mongodb_uri.endswith('/'):
                base_uri = self.mongodb_uri.rstrip('/')
            else:
                base_uri = self.mongodb_uri
            
            # 建立連接
            self.client = MongoClient(base_uri, serverSelectionTimeoutMS=5000)
            
            # 測試連接
            self.client.admin.command('ping')
            
            # 獲取資料庫實例
            self.db = self.client[self.database_name]
            self.crawler_data = self.db.crawler_data
            self.legislators = self.db.legislators
            
            # 初始化統計更新器 - 傳遞database而不是client
            try:
                self.stats_updater = LegislatorStatsUpdater(self.db)
            except Exception as stats_e:
                print(f"⚠️ 統計更新器初始化失敗: {stats_e}")
                self.stats_updater = None
            
            print(f"✅ MongoDB 連接成功")
            print(f"   URI: {base_uri}")
            print(f"   資料庫: {self.database_name}")
            print(f"   可用 Collections: {self.db.list_collection_names()}")
        except Exception as e:
            print(f"⚠️ MongoDB 連接失敗: {e}")
            print("使用模擬模式（不實際存儲資料）")
            self.client = None
            self.db = None
            self.crawler_data = None
            self.legislators = None
            self.stats_updater = None
        
    def store_crawler_data(self, politician_name, is_incremental=True):
        """
        從檔案系統讀取並存儲立委的爬蟲資料到 MongoDB
        支援增量處理：只處理新的或更新的用戶資料
        
        Args:
            politician_name: 立委姓名
            is_incremental: 是否為增量更新（True=增量，False=完整重建）
        
        Returns:
            bool: 是否成功存儲
        """
        try:
            # 如果沒有 MongoDB 連接，使用模擬模式
            if self.client is None or self.db is None:
                print(f"🔄 模擬模式：{politician_name} 的資料已處理（未實際存儲到 MongoDB）")
                return True
            
            # 使用增量更新器處理
            from incremental_updater import IncrementalUpdater
            updater = IncrementalUpdater(self.mongodb_uri, self.database_name)
            
            result = updater.process_legislator_incremental(
                politician_name, 
                is_first_run=not is_incremental
            )
            
            # 如果資料處理成功，更新統計數據
            if result.get('success', False) and self.stats_updater:
                print(f"📊 更新 {politician_name} 的動態時間統計...")
                stats_success = self.stats_updater.update_legislator_stats(
                    politician_name, 
                    force_recalculate=not is_incremental
                )
                
                if stats_success:
                    print(f"✅ {politician_name} 統計數據更新完成")
                else:
                    print(f"⚠️  {politician_name} 統計數據更新失敗")
            
            updater.close()
            return result.get('success', False)
            
        except Exception as e:
            print(f"❌ 存儲 {politician_name} 資料到 MongoDB 時出錯: {e}")
            print(traceback.format_exc())
            return False
    
    def store_legislator_data(self, politician_name, platform_data, analysis_data=None):
        """
        存儲立委資料到 MongoDB（舊版方法，保留兼容性）
        
        Args:
            politician_name: 立委姓名
            platform_data: 平台資料 (dict)
            analysis_data: 分析資料 (可選)
        
        Returns:
            bool: 是否成功存儲
        """
        # 重定向到新的增量更新方法
        return self.store_crawler_data(politician_name, is_incremental=False)
    
    def get_crawler_data(self, politician_name=None, user_name=None):
        """
        從 MongoDB 獲取爬蟲資料
        
        Args:
            politician_name: 立委姓名 (可選)
            user_name: 用戶名稱 (可選)
        
        Returns:
            list: 符合條件的資料
        """
        try:
            if not self.crawler_data:
                return []
            
            query = {}
            if politician_name:
                query['留言立委'] = politician_name
            if user_name:
                query['用戶名'] = user_name
            
            return list(self.crawler_data.find(query))
            
        except Exception as e:
            print(f"❌ 獲取資料時出錯: {e}")
            return []
    
    def get_legislator_statistics(self, politician_name):
        """
        從 MongoDB 獲取立委統計資料
        
        Args:
            politician_name: 立委姓名
        
        Returns:
            dict or None: 立委統計資料
        """
        try:
            if not self.legislators:
                return None
            
            return self.legislators.find_one({'name': politician_name})
            
        except Exception as e:
            print(f"❌ 獲取立委統計資料時出錯: {e}")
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
            if not self.client:
                print("MongoDB 未連接，無法備份")
                return False
                
            os.makedirs(backup_dir, exist_ok=True)
            
            # 導出 crawler_data
            crawler_data = list(self.crawler_data.find())
            legislators_data = list(self.legislators.find())
            
            # 處理 ObjectId 和日期
            for item in crawler_data + legislators_data:
                if '_id' in item:
                    item['_id'] = str(item['_id'])
                for key, value in item.items():
                    if isinstance(value, datetime):
                        item[key] = value.isoformat()
            
            # 保存到檔案
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            
            crawler_backup = os.path.join(backup_dir, f'crawler_data_{timestamp}.json')
            with open(crawler_backup, 'w', encoding='utf-8') as f:
                json.dump(crawler_data, f, ensure_ascii=False, indent=2)
            
            legislators_backup = os.path.join(backup_dir, f'legislators_{timestamp}.json')
            with open(legislators_backup, 'w', encoding='utf-8') as f:
                json.dump(legislators_data, f, ensure_ascii=False, indent=2)
            
            print(f"✅ 資料庫已備份到: {backup_dir}")
            print(f"   📄 crawler_data: {len(crawler_data)} 筆")
            print(f"   📄 legislators: {len(legislators_data)} 筆")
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
    
    # 測試增量更新
    success = db_manager.store_crawler_data('葉元之', is_incremental=True)
    print(f"增量更新測試: {'成功' if success else '失敗'}")
    
    # 測試資料查詢
    data = db_manager.get_crawler_data('葉元之')
    print(f"查詢測試: 找到 {len(data)} 筆資料")
    
    # 關閉連接
    db_manager.close()
