#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
自定義更新處理器 - 專門處理特定格式的final_data
實現update-only的所有邏輯，但資料格式和比對邏輯自定義
"""

import os
import sys
import json
import logging
from datetime import datetime
from typing import List, Dict, Any, Optional
from pymongo import MongoClient
from pymongo.errors import PyMongoError

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('custom_update_processor.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

class CustomUpdateProcessor:
    """自定義更新處理器"""
    
    def __init__(self, base_dir: str = ".", mongo_uri: str = "mongodb://localhost:27017/"):
        self.base_dir = base_dir
        self.mongo_uri = mongo_uri
        self.mongo_client = None
        self.db = None
        self.crawler_data_collection = None
        
        # 立委列表
        self.legislators = [
            "林思銘", "陳超明", "邱鎮軍", "顏寬恒", "高虹安",
            "楊瓊瓔", "廖偉翔", "黃健豪", "羅廷瑋", "江啟臣", "馬文君", "游顥", "謝衣鳳", "丁學忠", "傅崐萁", "黃建賓",
            "洪孟楷", "葉元之", "張智倫", "林德福", "羅明才", "廖先翔", "王鴻薇", "李彥秀", "羅智強", 
            "徐巧芯", "賴士葆", "林沛祥", "牛煦庭", "涂權吉", "魯明哲", "萬美玲", "呂玉玲", "邱若華", "鄭正鈐", "徐欣瑩"
        ]
        
        self._connect_mongodb()
    
    def _find_final_data_file(self, legislator: str) -> tuple[str, str]:
        """
        根據資料夾位置自動判斷target_type並找到對應的檔案
        
        Args:
            legislator: 立委姓名
            
        Returns:
            tuple: (target_type, file_path) 或 (None, None)
        """
        # 檢查各個target_type資料夾
        target_types = ['politician', 'event', 'legislator']
        
        for target_type in target_types:
            if target_type == 'legislator':
                # 預設資料夾（根目錄）
                final_file = f"{self.base_dir}/crawler/fb_data/{legislator}_使用者分析.json"
            else:
                # 特定target_type資料夾
                final_file = f"{self.base_dir}/crawler/fb_data/{target_type}/{legislator}_使用者分析.json"
            
            if os.path.exists(final_file):
                logger.debug(f"  📁 找到 {target_type} 資料: {final_file}")
                return target_type, final_file
        
        # 如果都沒找到，返回None
        return None, None
    
    def _connect_mongodb(self):
        """連接MongoDB"""
        try:
            self.mongo_client = MongoClient(self.mongo_uri)
            self.db = self.mongo_client['legislator_recall']
            self.crawler_data_collection = self.db['crawler_data']
            logger.info("✅ MongoDB連接成功")
        except Exception as e:
            logger.error(f"❌ MongoDB連接失敗: {e}")
            raise
    
    def close(self):
        """關閉MongoDB連接"""
        if self.mongo_client:
            self.mongo_client.close()
            logger.info("🔌 MongoDB連接已關閉")
    
    
    def process_legislator_final_data(self, legislator: str) -> bool:
        """
        處理單個立委的最終資料（根據資料夾位置自動判斷target_type）
        
        Args:
            legislator: 立委姓名
            
        Returns:
            bool: 處理是否成功
        """
        try:
            # 根據資料夾位置自動判斷target_type
            target_type, final_file = self._find_final_data_file(legislator)
            
            if not final_file:
                logger.warning(f"  ⚠️ {legislator}: 找不到最終分析結果文件")
                return False
            
            logger.info(f"🔄 開始處理 {legislator} 的最終資料 ({target_type})...")
            logger.info(f"  📁 資料來源: {final_file}")
            
            if not os.path.exists(final_file):
                logger.warning(f"  ⚠️ {legislator}: 無最終分析結果文件 ({final_file})")
                return False
            
            with open(final_file, 'r', encoding='utf-8') as f:
                final_data = json.load(f)
            
            # 處理資料
            success_count = self._process_final_data(legislator, final_data, target_type)
            
            logger.info(f"  ✅ {legislator}: 處理完成，成功處理 {success_count} 筆資料")
            return True
            
        except Exception as e:
            logger.error(f"❌ {legislator} 處理失敗: {e}")
            return False
    
    def _process_final_data(self, legislator: str, final_data: List[Dict], target_type: str = "legislator") -> int:
        """
        處理最終資料並更新MongoDB
        
        Args:
            legislator: 立委姓名
            final_data: 最終分析資料列表
            target_type: 目標類型 (legislator/politician)
            
        Returns:
            int: 成功處理的資料數量
        """
        success_count = 0
        
        for user_data in final_data:
            try:
                # 提取資料
                user_name = user_data.get('使用者', '')
                sentiment_label = user_data.get('情感標籤', '')
                emotion = user_data.get('情緒', '')
                content = user_data.get('整合留言內容', '')
                platform = 'facebook'
                raw_date = user_data.get('日期', '')
                
                # 直接使用原始日期（已經是標準格式）
                date = raw_date
                
                if not user_name:
                    logger.warning(f"  ⚠️ 跳過無用戶名的資料")
                    continue
                
                # 檢查是否已存在相同資料
                existing_doc = self._find_existing_document(legislator, user_name, platform, target_type)
                
                if existing_doc:
                    # 更新現有資料
                    self._update_existing_document(existing_doc['_id'], sentiment_label, emotion)
                    logger.debug(f"  ✅ 更新現有資料: {user_name}")
                else:
                    # 插入新資料（已分析完成，不需要重新判斷）
                    self._insert_new_document(legislator, user_name, sentiment_label, emotion, content, platform, date, target_type)
                    logger.debug(f"  ✅ 插入新資料: {user_name}")
                
                success_count += 1
                
            except Exception as e:
                logger.error(f"  ❌ 處理用戶資料失敗: {e}")
                continue
        
        return success_count
    
    def _find_existing_document(self, legislator: str, user_name: str, platform: str, target_type: str = "legislator") -> Optional[Dict]:
        """
        查找已存在的文檔
        
        Args:
            legislator: 立委姓名
            user_name: 用戶名
            platform: 平台
            target_type: 目標類型 (legislator/politician)
            
        Returns:
            Optional[Dict]: 找到的文檔或None
        """
        try:
            # 構建查詢條件：立委名稱、用戶名、平台、target_type都相同
            query = {
                "target": legislator,
                "user_name": user_name,
                "platform": {"$regex": platform, "$options": "i"},  # 不區分大小寫
                "target_type": target_type
            }
            
            existing_doc = self.crawler_data_collection.find_one(query)
            return existing_doc
            
        except Exception as e:
            logger.error(f"  ❌ 查找現有文檔失敗: {e}")
            return None
    
    def _update_existing_document(self, doc_id: str, sentiment_label: str, emotion: str):
        """
        更新現有文檔
        
        Args:
            doc_id: 文檔ID
            sentiment_label: 情感標籤
            emotion: 情緒
        """
        try:
            update_data = {
                "$set": {
                    "情感標籤": sentiment_label,
                    "情緒": emotion,
                    "need_reRun": False,  # 分析完成，不需要重新運行
                    "last_updated": datetime.utcnow()
                }
            }
            
            result = self.crawler_data_collection.update_one(
                {"_id": doc_id},
                update_data
            )
            
            if result.modified_count > 0:
                logger.debug(f"  ✅ 文檔更新成功: {doc_id}")
            else:
                logger.debug(f"  ℹ️ 文檔無需更新: {doc_id}")
                
        except Exception as e:
            logger.error(f"  ❌ 更新文檔失敗: {e}")
    
    def _insert_new_document(self, legislator: str, user_name: str, sentiment_label: str, 
                            emotion: str, content: str, platform: str, date: str, target_type: str = "legislator"):
        """
        插入新文檔
        
        Args:
            legislator: 立委姓名
            user_name: 用戶名
            sentiment_label: 情感標籤
            emotion: 情緒
            content: 留言內容
            platform: 平台
            date: 日期
            target_type: 目標類型 (legislator/politician)
        """
        try:
            new_doc = {
                "target": legislator,
                "user_name": user_name,
                "留言內容": content,
                "情感標籤": sentiment_label,
                "情緒": emotion,
                "日期": date,
                "platform": platform,
                "target_type": target_type,
                "last_updated": datetime.utcnow(),
                "need_reRun": False
            }
            
            result = self.crawler_data_collection.insert_one(new_doc)
            
            if result.inserted_id:
                logger.debug(f"  ✅ 新文檔插入成功: {result.inserted_id}")
            else:
                logger.warning(f"  ⚠️ 新文檔插入失敗")
                
        except Exception as e:
            logger.error(f"  ❌ 插入新文檔失敗: {e}")
    
    def generate_time_series_statistics(self, legislators: List[str] = None) -> bool:
        """
        生成時間序列統計數據（使用您寫好的TimeSeriesAnalyzer）
        
        Args:
            legislators: 要統計的立委列表
            
        Returns:
            bool: 統計是否成功
        """
        if legislators is None:
            legislators = self.legislators
        
        logger.info(f"📊 開始生成時間序列統計數據...")
        logger.info(f"  - 立委數量: {len(legislators)}")
        
        try:
            # 使用您寫好的TimeSeriesAnalyzer
            from crawler.pipeline.time_series_analyzer import TimeSeriesAnalyzer
            
            # 初始化時間序列分析器
            time_series_analyzer = TimeSeriesAnalyzer(self.base_dir)
            
            # 更新所有立委的統計數據
            success = time_series_analyzer.update_all_legislators(legislators)
            
            if success:
                logger.info(f"🎉 時間序列統計生成完成！")
                logger.info(f"  - 成功更新 {len(legislators)} 位立委的統計數據")
                logger.info(f"  - 包含時間序列統計和總體統計")
            else:
                logger.warning(f"⚠️ 部分立委統計更新失敗")
            
            # 關閉分析器
            time_series_analyzer.close()
            
            return success
            
        except Exception as e:
            logger.error(f"❌ 時間序列統計生成失敗: {e}")
            return False
    
    def run_custom_update_pipeline(self, legislators: List[str] = None) -> bool:
        """
        執行自定義更新流程
        
        Args:
            legislators: 要更新的立委列表
            
        Returns:
            bool: 更新是否成功
        """
        if legislators is None:
            legislators = self.legislators
        
        logger.info(f"🚀 開始執行Facebook資料更新流程...")
        logger.info(f"  - 流程：讀取fb_data → 更新MongoDB → 生成統計數據")
        logger.info(f"  - 立委數量: {len(legislators)}")
        logger.info(f"  - 所有資料已分析完成，直接更新到MongoDB")
        
        try:
            # 1. 處理final_data並更新MongoDB（根據資料夾位置自動判斷target_type）
            logger.info("📝 開始處理final_data並更新MongoDB...")
            logger.info("  🔍 將根據資料夾位置自動判斷target_type:")
            logger.info("    - crawler/fb_data/politician/ → target_type: 'politician'")
            logger.info("    - crawler/fb_data/event/ → target_type: 'event'")
            logger.info("    - crawler/fb_data/ → target_type: 'legislator' (預設)")
            
            for legislator in legislators:
                self.process_legislator_final_data(legislator)
            
            # 2. 生成時間序列統計數據（使用您寫好的TimeSeriesAnalyzer）
            logger.info("📊 開始生成時間序列統計數據...")
            if not self.generate_time_series_statistics(legislators):
                logger.warning("⚠️ 時間序列統計生成部分失敗")
            
            # 3. 同步到Atlas（如果配置了的話）
            logger.info("☁️ 同步到Atlas MongoDB...")
            try:
                from crawler.pipeline.sync_atlas import sync_legislators_to_atlas
                sync_success = sync_legislators_to_atlas(legislators)
                if sync_success:
                    logger.info("✅ Atlas同步完成！")
                else:
                    logger.warning("⚠️ Atlas同步部分失敗")
            except ImportError:
                logger.info("ℹ️ Atlas同步模組未找到，跳過同步")
            except Exception as e:
                logger.error(f"❌ Atlas同步失敗: {e}")
            
            logger.info(f"🎉 自定義更新流程完成！")
            return True
            
        except Exception as e:
            logger.error(f"❌ 自定義更新流程執行失敗: {e}")
            return False

def main():
    """主函數"""
    import argparse
    
    parser = argparse.ArgumentParser(description='自定義更新處理器')
    parser.add_argument('--base-dir', default='.', help='基礎目錄（預設：當前目錄）')
    parser.add_argument('--mongo-uri', default='mongodb://localhost:27017/', help='MongoDB連接URI')
    parser.add_argument('--legislators', nargs='+', help='要處理的立委列表（預設：所有立委）')
    
    args = parser.parse_args()
    
    try:
        # 初始化處理器
        processor = CustomUpdateProcessor(args.base_dir, args.mongo_uri)
        
        # 執行更新流程
        success = processor.run_custom_update_pipeline(args.legislators)
        
        if success:
            logger.info("✅ 自定義更新流程執行成功！")
            return 0
        else:
            logger.error("❌ 自定義更新流程執行失敗！")
            return 1
            
    except KeyboardInterrupt:
        logger.info("⏹️ 用戶中斷操作")
        return 1
    except Exception as e:
        logger.error(f"❌ 系統錯誤: {e}")
        return 1
    finally:
        if 'processor' in locals():
            processor.close()

if __name__ == "__main__":
    sys.exit(main())
