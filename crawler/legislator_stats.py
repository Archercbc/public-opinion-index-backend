#!/usr/bin/env python3
"""
立委統計模組 - 簡化版本
"""

import os
import json
import logging
from datetime import datetime, timedelta
from collections import defaultdict
from typing import Dict, List, Tuple, Optional
import math
from pymongo import MongoClient

class LegislatorStatsCalculator:
    """立委統計計算器"""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        
    def calculate_basic_stats(self, comments_data: List[Dict]) -> Dict:
        """計算基本統計"""
        total_comments = len(comments_data)
        
        # 計算平台分布
        platform_stats = defaultdict(int)
        for comment in comments_data:
            platform = comment.get('platform', 'unknown')
            platform_stats[platform] += 1
            
        # 計算時間分布
        time_stats = defaultdict(int)
        for comment in comments_data:
            date_str = comment.get('date', '')
            if date_str:
                try:
                    date_obj = datetime.strptime(date_str[:10], '%Y-%m-%d')
                    month_key = date_obj.strftime('%Y-%m')
                    time_stats[month_key] += 1
                except:
                    pass
        
        return {
            'total_comments': total_comments,
            'platform_distribution': dict(platform_stats),
            'time_distribution': dict(time_stats),
            'last_updated': datetime.now().isoformat()
        }

class LegislatorStatsUpdater:
    """立委統計更新器"""
    
    def __init__(self, database):
        self.db = database
        self.legislators_collection = database.legislators
        self.crawler_data_collection = database.crawler_data
        self.calculator = LegislatorStatsCalculator()
        self.logger = logging.getLogger(__name__)
        
    def update_legislator_stats(self, legislator_name: str, force_recalculate: bool = False) -> bool:
        """更新單一立委統計"""
        try:
            # 獲取立委的所有留言資料
            comments_cursor = self.crawler_data_collection.find({
                'legislator_name': legislator_name
            })
            
            comments_data = list(comments_cursor)
            
            if not comments_data:
                self.logger.warning(f"找不到 {legislator_name} 的資料")
                return False
                
            # 計算統計
            stats = self.calculator.calculate_basic_stats(comments_data)
            
            # 更新到 legislators collection
            update_doc = {
                'legislator_name': legislator_name,
                'stats': stats,
                'last_updated': datetime.now()
            }
            
            result = self.legislators_collection.update_one(
                {'legislator_name': legislator_name},
                {'$set': update_doc},
                upsert=True
            )
            
            self.logger.info(f"✅ {legislator_name} 統計更新成功: {stats['total_comments']} 筆留言")
            return True
            
        except Exception as e:
            self.logger.error(f"❌ {legislator_name} 統計更新失敗: {e}")
            return False
    
    def update_all_legislators_stats(self, force_recalculate: bool = False) -> Dict[str, bool]:
        """更新所有立委統計"""
        # 獲取所有有資料的立委
        legislators = self.crawler_data_collection.distinct('legislator_name')
        results = {}
        
        for legislator in legislators:
            if legislator:  # 過濾空值
                results[legislator] = self.update_legislator_stats(
                    legislator, force_recalculate
                )
                
        return results
    
    def get_legislator_stats(self, legislator_name: str) -> Optional[Dict]:
        """獲取立委統計"""
        doc = self.legislators_collection.find_one({
            'legislator_name': legislator_name
        })
        
        if doc:
            return doc.get('stats', {})
        return None
    
    def get_all_legislators_summary(self) -> List[Dict]:
        """獲取所有立委摘要"""
        docs = self.legislators_collection.find({}, {
            'legislator_name': 1,
            'stats.total_comments': 1,
            'last_updated': 1
        })
        
        results = []
        for doc in docs:
            stats = doc.get('stats', {})
            results.append({
                'legislator_name': doc.get('legislator_name'),
                'total_comments': stats.get('total_comments', 0),
                'last_updated': doc.get('last_updated')
            })
        
        # 按留言數量排序
        results.sort(key=lambda x: x['total_comments'], reverse=True)
        return results

# MongoDB 連接函數
def get_mongo_database():
    """獲取 MongoDB 資料庫連接"""
    try:
        from pymongo import MongoClient
        
        client = MongoClient("mongodb://localhost:27017/")
        database = client["legislator_recall"]
        return database
    except Exception as e:
        logging.getLogger(__name__).error(f"MongoDB 連接失敗: {e}")
        return None

def update_legislator_stats(force_recalc: bool = False) -> bool:
    """
    更新所有立委統計資料的便捷函數
    
    Args:
        force_recalc: 是否強制重新計算
        
    Returns:
        bool: 是否成功
    """
    try:
        database = get_mongo_database()
        if database is None:
            return False
            
        stats_manager = LegislatorStatsUpdater(database)
        results = stats_manager.update_all_legislators_stats(force_recalculate=force_recalc)
        
        # 統計結果
        successful = sum(1 for success in results.values() if success)
        total = len(results)
        
        logger = logging.getLogger(__name__)
        logger.info(f"統計更新完成: {successful}/{total} 位立委")
        
        if successful == total:
            logger.info("✅ 所有立委統計更新成功")
            return True
        else:
            logger.warning(f"⚠️  部分立委統計更新失敗: {total - successful} 位")
            return False
            
    except Exception as e:
        logging.getLogger(__name__).error(f"統計更新失敗: {e}")
        return False

def update_single_legislator_stats(legislator_name: str, force_recalc: bool = False) -> bool:
    """
    更新單一立委統計資料的便捷函數
    
    Args:
        legislator_name: 立委姓名
        force_recalc: 是否強制重新計算
        
    Returns:
        bool: 是否成功
    """
    try:
        database = get_mongo_database()
        if database is None:
            return False
            
        stats_manager = LegislatorStatsUpdater(database)
        result = stats_manager.update_legislator_stats(legislator_name, force_recalculate=force_recalc)
        
        logger = logging.getLogger(__name__)
        if result:
            logger.info(f"✅ {legislator_name} 統計更新成功")
        else:
            logger.error(f"❌ {legislator_name} 統計更新失敗")
            
        return result
        
    except Exception as e:
        logging.getLogger(__name__).error(f"{legislator_name} 統計更新失敗: {e}")
        return False

if __name__ == "__main__":
    # 測試功能
    logging.basicConfig(level=logging.INFO)
    result = update_legislator_stats()
    print(f"統計更新結果: {result}")
