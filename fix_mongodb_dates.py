#!/usr/bin/env python3
"""
修復 MongoDB crawler_data 集合中的相對日期格式
將相對時間（如"1 個月前"、"2 週前"）轉換為標準日期格式
"""

import os
import sys
import re
import logging
from datetime import datetime, timedelta
from typing import List, Dict, Any, Optional
from pymongo import MongoClient
from pymongo.errors import PyMongoError

# 添加 backend 目錄到 Python 路徑
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from config import Config

# 設置日誌（移除 emoji 避免 Windows 編碼問題）
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('fix_dates.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

class MongoDBDateFixer:
    """MongoDB 日期修復器"""
    
    def __init__(self):
        """初始化 MongoDB 連接"""
        self.mongo_client = None
        self.db = None
        self.crawler_data_collection = None
        self._connect_mongodb()
    
    def _connect_mongodb(self):
        """連接 MongoDB"""
        try:
            # 使用 config.py 中的連接字符串
            connection_string = Config.MONGODB_URI
            self.mongo_client = MongoClient(connection_string)
            self.db = self.mongo_client[Config.MONGODB_DBNAME]
            self.crawler_data_collection = self.db['crawler_data']
            logger.info("MongoDB連接成功")
        except Exception as e:
            logger.error(f"MongoDB連接失敗: {e}")
            raise
    
    def close(self):
        """關閉MongoDB連接"""
        if self.mongo_client:
            self.mongo_client.close()
            logger.info("MongoDB連接已關閉")
    
    def _convert_relative_date_to_absolute(self, relative_date: str) -> str:
        """
        將相對日期轉換為絕對日期
        
        Args:
            relative_date: 相對日期字符串，如"1 個月前"、"2 週前"等
            
        Returns:
            str: 絕對日期字符串，格式為"YYYY-MM-DD"
        """
        try:
            # 移除可能的編輯標記和空格
            clean_date = re.sub(r'\s*\(已編輯\)', '', relative_date.strip())
            
            # 獲取當前日期
            now = datetime.now()
            
            # 處理不同的相對時間格式
            if '小時前' in clean_date or '小時' in clean_date:
                hours = int(re.search(r'(\d+)', clean_date).group(1))
                target_date = now - timedelta(hours=hours)
            elif '天前' in clean_date or '天' in clean_date:
                days = int(re.search(r'(\d+)', clean_date).group(1))
                target_date = now - timedelta(days=days)
            elif '週前' in clean_date or '週' in clean_date:
                weeks = int(re.search(r'(\d+)', clean_date).group(1))
                target_date = now - timedelta(weeks=weeks)
            elif '個月前' in clean_date or '個月' in clean_date:
                months = int(re.search(r'(\d+)', clean_date).group(1))
                # 簡化處理：1個月約等於30天
                target_date = now - timedelta(days=months * 30)
            elif '年前' in clean_date or '年' in clean_date:
                years = int(re.search(r'(\d+)', clean_date).group(1))
                target_date = now - timedelta(days=years * 365)
            elif ' 小時前' in clean_date or '小時' in clean_date:
                hours = int(re.search(r'(\d+)', clean_date).group(1))
                target_date = now - timedelta(hours=hours)
            elif ' 天前' in clean_date or '天' in clean_date:
                days = int(re.search(r'(\d+)', clean_date).group(1))
                target_date = now - timedelta(days=days)
            elif ' 週前' in clean_date or '週' in clean_date:
                weeks = int(re.search(r'(\d+)', clean_date).group(1))
                target_date = now - timedelta(weeks=weeks)
            elif ' 個月前' in clean_date or '個月' in clean_date:
                months = int(re.search(r'(\d+)', clean_date).group(1))
                # 簡化處理：1個月約等於30天
                target_date = now - timedelta(days=months * 30)
            elif ' 年前' in clean_date or '年' in clean_date:
                years = int(re.search(r'(\d+)', clean_date).group(1))
                target_date = now - timedelta(days=years * 365)
            else:
                # 如果無法解析，使用當前日期
                logger.warning(f"無法解析日期格式: {relative_date}，使用當前日期")
                target_date = now
            
            return target_date.strftime('%Y-%m-%d')
            
        except Exception as e:
            logger.warning(f"日期轉換失敗: {relative_date}，錯誤: {e}，使用當前日期")
            return datetime.now().strftime('%Y-%m-%d')
    
    def _is_relative_date(self, date_str: str) -> bool:
        """
        檢查是否為相對日期格式
        
        Args:
            date_str: 日期字符串
            
        Returns:
            bool: 是否為相對日期格式
        """
        if not date_str or not isinstance(date_str, str):
            return False
        
        # 檢查是否包含相對時間關鍵詞
        relative_keywords = ['前', '小時', '天', '週', '個月', '年']
        return any(keyword in date_str for keyword in relative_keywords)
    
    def fix_dates_in_collection(self, batch_size: int = 1000) -> Dict[str, int]:
        """
        修復集合中的相對日期
        
        Args:
            batch_size: 批次處理大小
            
        Returns:
            Dict[str, int]: 修復統計
        """
        stats = {
            'total_processed': 0,
            'dates_fixed': 0,
            'errors': 0,
            'skipped': 0
        }
        
        try:
            # 查找所有包含相對日期的文檔
            query = {
                "日期": {
                    "$regex": "前|小時|天|週|個月|年",
                    "$options": "i"
                }
            }
            
            total_docs = self.crawler_data_collection.count_documents(query)
            logger.info(f"找到 {total_docs} 個包含相對日期的文檔")
            
            if total_docs == 0:
                logger.info("沒有需要修復的相對日期")
                return stats
            
            # 分批處理
            skip = 0
            while skip < total_docs:
                logger.info(f"處理第 {skip + 1}-{min(skip + batch_size, total_docs)} 個文檔...")
                
                # 獲取一批文檔
                docs = list(self.crawler_data_collection.find(query).skip(skip).limit(batch_size))
                
                if not docs:
                    break
                
                # 處理每個文檔
                for doc in docs:
                    try:
                        stats['total_processed'] += 1
                        
                        current_date = doc.get('日期', '')
                        
                        # 檢查是否為相對日期
                        if not self._is_relative_date(current_date):
                            stats['skipped'] += 1
                            continue
                        
                        # 轉換相對日期為絕對日期
                        new_date = self._convert_relative_date_to_absolute(current_date)
                        
                        # 更新文檔
                        result = self.crawler_data_collection.update_one(
                            {"_id": doc["_id"]},
                            {"$set": {"日期": new_date}}
                        )
                        
                        if result.modified_count > 0:
                            stats['dates_fixed'] += 1
                            logger.info(f"  修復文檔 {doc['_id']}: '{current_date}' -> '{new_date}'")
                        else:
                            logger.warning(f"  文檔 {doc['_id']} 更新失敗")
                            
                    except Exception as e:
                        stats['errors'] += 1
                        logger.error(f"  處理文檔 {doc.get('_id', 'unknown')} 時發生錯誤: {e}")
                
                skip += batch_size
                
                # 顯示進度
                progress = min(skip, total_docs)
                logger.info(f"進度: {progress}/{total_docs} ({progress/total_docs*100:.1f}%)")
            
            logger.info(f"日期修復完成！")
            logger.info(f"統計: 總處理 {stats['total_processed']} 個文檔")
            logger.info(f"修復 {stats['dates_fixed']} 個日期")
            logger.info(f"跳過 {stats['skipped']} 個文檔")
            logger.info(f"錯誤 {stats['errors']} 個")
            
            return stats
            
        except Exception as e:
            logger.error(f"修復過程中發生錯誤: {e}")
            raise
    
    def verify_fix(self, sample_size: int = 100) -> Dict[str, int]:
        """
        驗證修復結果
        
        Args:
            sample_size: 抽樣大小
            
        Returns:
            Dict[str, int]: 驗證統計
        """
        stats = {
            'total_checked': 0,
            'relative_dates_remaining': 0,
            'standard_dates': 0
        }
        
        try:
            # 隨機抽樣檢查
            pipeline = [{"$sample": {"size": sample_size}}]
            sample_docs = list(self.crawler_data_collection.aggregate(pipeline))
            
            for doc in sample_docs:
                stats['total_checked'] += 1
                date_str = doc.get('日期', '')
                
                if self._is_relative_date(date_str):
                    stats['relative_dates_remaining'] += 1
                    logger.warning(f"  仍存在相對日期: {date_str}")
                else:
                    stats['standard_dates'] += 1
            
            logger.info(f"驗證結果:")
            logger.info(f"  檢查了 {stats['total_checked']} 個文檔")
            logger.info(f"  標準日期: {stats['standard_dates']} 個")
            logger.info(f"  相對日期: {stats['relative_dates_remaining']} 個")
            
            return stats
            
        except Exception as e:
            logger.error(f"驗證過程中發生錯誤: {e}")
            raise

def main():
    """主函數"""
    logger.info("開始修復 MongoDB crawler_data 集合中的相對日期...")
    
    fixer = None
    try:
        # 創建修復器
        fixer = MongoDBDateFixer()
        
        # 修復日期
        logger.info("開始修復相對日期...")
        fix_stats = fixer.fix_dates_in_collection(batch_size=500)
        
        # 驗證修復結果
        logger.info("驗證修復結果...")
        verify_stats = fixer.verify_fix(sample_size=200)
        
        # 顯示最終統計
        logger.info("最終統計:")
        logger.info(f"  修復了 {fix_stats['dates_fixed']} 個相對日期")
        logger.info(f"  驗證通過 {verify_stats['standard_dates']} 個標準日期")
        logger.info(f"  仍有 {verify_stats['relative_dates_remaining']} 個相對日期")
        
        if verify_stats['relative_dates_remaining'] == 0:
            logger.info("所有相對日期已成功修復！")
        else:
            logger.warning("仍有部分相對日期未修復，可能需要手動檢查")
            
    except Exception as e:
        logger.error(f"執行失敗: {e}")
        return 1
    finally:
        if fixer:
            fixer.close()
    
    return 0

if __name__ == "__main__":
    exit_code = main()
    sys.exit(exit_code)
