#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
智能數據處理模組
處理MongoDB智能更新、need_reRun邏輯、情感標籤更新等
"""

import os
import sys
import json
import logging
import re
from typing import List, Dict, Any, Optional
from datetime import datetime, timedelta
import pymongo
from pymongo import MongoClient

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler('smart_processor.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

class SmartDataProcessor:
    """智能數據處理器"""
    
    def __init__(self, base_dir: str = "."):
        self.base_dir = base_dir
        self.mongo_client = None
        self.db = None
        self.crawler_data_collection = None
        
        # 初始化MongoDB連接
        self.init_mongodb()
    
    def init_mongodb(self):
        """初始化MongoDB連接"""
        try:
            # 從配置文件讀取MongoDB連接信息
            config_file = os.path.join(self.base_dir, "config.py")
            if os.path.exists(config_file):
                import importlib.util
                spec = importlib.util.spec_from_file_location("config", config_file)
                config = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(config)
                
                # 使用DevelopmentConfig
                mongo_uri = getattr(config.DevelopmentConfig, 'MONGODB_URI', 'mongodb://localhost:27017/')
                db_name = getattr(config.DevelopmentConfig, 'MONGODB_DBNAME', 'legislator_recall')
            else:
                mongo_uri = 'mongodb://localhost:27017/'
                db_name = 'legislator_recall'
            
            self.mongo_client = MongoClient(mongo_uri)
            self.db = self.mongo_client[db_name]
            self.crawler_data_collection = self.db['crawler_data']
            
            logger.info(f"✅ MongoDB連接成功: {db_name}")
            
        except Exception as e:
            logger.error(f"❌ MongoDB連接失敗: {e}")
            self.mongo_client = None
    
    def update_mongodb_crawler_data_smart(self, targets: List[str] = None, base_dir: str = ".", target_type: str = "legislator") -> bool:
        """
        智能更新MongoDB crawler_data（新邏輯：使用 upsert 避免重複）
        
        Args:
            targets: 要更新的目標列表（立委或事件）
            base_dir: 基礎目錄
            
        Returns:
            bool: 更新是否成功
        """
        if not self.mongo_client:
            logger.error("❌ MongoDB未連接，無法更新")
            return False
        
        # 更新base_dir以使用傳入的參數
        self.base_dir = base_dir
        
        if targets is None:
            targets = self.load_legislators()  # 修正：直接使用load_legislators()，它現在返回字符串列表
        
        logger.info(f"🗄️ 開始智能更新MongoDB crawler_data...")
        logger.info(f"  - 目標數量: {len(targets)}")
        logger.info(f"  - 基礎目錄: {self.base_dir}")
        
        success_count = 0
        
        for target in targets:
            try:
                logger.info(f"🔄 處理 {target} 的數據...")
                
                # 讀取gemini格式數據（支援新的資料夾結構）
                gemini_file = os.path.join(self.base_dir, "crawler", "processed", "user_data", target_type, f"{target}_gemini_format.json")
                if not os.path.exists(gemini_file):
                    logger.warning(f"  ⚠️ {target}: 無gemini格式數據文件")
                    continue
                
                with open(gemini_file, 'r', encoding='utf-8') as f:
                    gemini_data = json.load(f)
                
                # 處理每個用戶 - 修正：直接使用gemini_data，不需要.users包裝
                user_count = 0
                for user_name, user_data in gemini_data.items():
                    try:
                        # 構建用戶數據
                        user_record = self.build_user_record(target, user_name, user_data)
                        # 智能更新MongoDB
                        if self.smart_update_user_record(user_record):
                            user_count += 1
                        
                    except Exception as e:
                        logger.error(f"  ❌ 處理用戶 {user_name} 失敗: {e}")
                
                logger.info(f"  ✅ {target}: 處理完成，更新 {user_count} 位用戶")
                success_count += 1
                
            except Exception as e:
                logger.error(f"❌ {target} 處理失敗: {e}")
        
        logger.info(f"🎉 MongoDB crawler_data智能更新完成！成功處理 {success_count}/{len(targets)} 個目標")
        return success_count > 0
    
    def build_user_record(self, target: str, user_name: str, user_data: Dict) -> Dict:
        """
        構建用戶記錄
        
        Args:
            target: 目標名稱（立委或事件）
            user_name: 用戶名稱
            user_data: 用戶數據
            
        Returns:
            Dict: 用戶記錄
        """
        # 合併所有平台的留言內容
        all_comments = []
        platforms = []
        latest_date = None
        
        # 使用用戶層級的 platform 欄位
        user_platform = user_data.get('platform', 'unknown')
        platforms = [user_platform] if user_platform and user_platform != 'unknown' else []
        
        # 調試日誌
        logger.debug(f"🔍 用戶 {user_name} 的初始平台信息: user_platform={user_platform}, platforms={platforms}")
        
        for comment in user_data.get('comments', []):
            # 優先使用 comment 中的 platform 欄位，如果沒有則使用用戶層級的 platform
            platform = comment.get('platform', user_platform)
            
            # 將平台添加到 platforms 列表中
            if platform and platform != 'unknown' and platform not in platforms:
                platforms.append(platform)
                logger.debug(f"🔍 添加平台 {platform} 到用戶 {user_name} 的平台列表")
            
            comment_text = f"平台：{platform}\n"
            if comment.get('標題'):
                comment_text += f"來源：{comment['標題']}\n"
            if comment.get('留言內容'):
                comment_text += f"留言內容：{comment['留言內容']}\n"
            if comment.get('日期'):
                comment_text += f"時間：{comment['日期']}\n"
                # 記錄最新的日期
                comment_date = comment.get('日期', '')
                if comment_date and (not latest_date or comment_date > latest_date):
                    latest_date = comment_date
            
            all_comments.append(comment_text)
        

        # 從 user_data 頂層或留言中提取 target_type（如果有的話）
        target_type = user_data.get('target_type', 'legislator')  # 先檢查頂層，預設為 legislator
        if target_type == 'legislator':  # 如果頂層沒有，再從 comments 中提取
            for comment in user_data.get('comments', []):
                if comment.get('target_type'):
                    target_type = comment.get('target_type')
                    break
        
        # 檢查是否已有情感標籤和情緒
        has_sentiment = False
        has_emotion = False
        
        # 從現有記錄中檢查情感標籤和情緒
        existing_record = self.crawler_data_collection.find_one({
            "target": target,
            "user_name": user_name,
            "platform": ",".join(list(set(platforms)))
        })
        
        if existing_record:
            sentiment = existing_record.get("情感標籤", "")
            emotion = existing_record.get("情緒", "")
            has_sentiment = sentiment and sentiment.strip() and sentiment not in ["", "null", None]
            has_emotion = emotion and emotion.strip() and emotion not in ["", "null", None]
        
        # 處理日期：如果是相對時間格式，轉換為標準日期
        processed_date = latest_date
        if latest_date and self._is_relative_date(latest_date):
            processed_date = self._convert_relative_date_to_absolute(latest_date)

        # 構建記錄
        final_platform = ",".join(list(set(platforms))) if platforms else 'unknown'
        logger.debug(f"🔍 用戶 {user_name} 的最終平台信息: platforms={platforms}, final_platform={final_platform}")
        
        record = {
            "target": target,  # 使用 target 欄位
            "user_name": user_name,
            "留言內容": "\n---\n".join(all_comments),
            "情感標籤": "",
            "情緒": "",
            "日期": processed_date or datetime.now().strftime("%Y-%m-%d"),  # 使用處理後的日期
            "platform": final_platform,
            "target_type": target_type,  # 添加目標類型
            "last_updated": datetime.utcnow(),
            "need_reRun": not (has_sentiment and has_emotion)  # 如果已有情感標籤和情緒就設為false
        }
        
        return record
    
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
    
    def smart_update_user_record(self, user_record: Dict) -> bool:
        """
        智能更新用戶記錄
        
        Args:
            user_record: 用戶記錄
            
        Returns:
            bool: 更新是否成功
        """
        try:
            # 查找現有記錄
            existing_record = self.crawler_data_collection.find_one({
                "target": user_record["target"],  # 使用 target 欄位
                "user_name": user_record["user_name"],
                "platform": user_record["platform"]
            })
            
            # 檢查現有記錄的情感標籤和情緒狀態
            existing_sentiment = existing_record.get("情感標籤", "") if existing_record else ""
            existing_emotion = existing_record.get("情緒", "") if existing_record else ""
            has_sentiment = existing_sentiment and existing_sentiment.strip() and existing_sentiment not in ["", "null", None]
            has_emotion = existing_emotion and existing_emotion.strip() and existing_emotion not in ["", "null", None]
            
            # 使用 upsert 操作，避免重複資料
            result = self.crawler_data_collection.update_one(
                {
                    "target": user_record["target"],
                    "user_name": user_record["user_name"],
                    "platform": user_record["platform"]
                },
                {
                    "$set": {
                        "留言內容": user_record["留言內容"],
                        "日期": user_record.get("日期", ""),
                        "情感標籤": user_record.get("情感標籤", ""),
                        "情緒": user_record.get("情緒", ""),
                        "target_type": user_record.get("target_type", "legislator"),
                        "last_updated": datetime.now(),
                        "need_reRun": not (has_sentiment and has_emotion)
                    }
                },
                upsert=True
            )
            
            if result.upserted_id or result.modified_count > 0:
                action = "插入" if result.upserted_id else "更新"
                return True
            else:
                return False
                    
        except Exception as e:
            logger.error(f"  ❌ 智能更新用戶記錄失敗: {e}")
            return False
    
    def update_sentiment_labels_from_gemini(self, targets: List[str] = None) -> bool:
        """
        從Gemini分析結果更新情感標籤（新邏輯：只處理新用戶）
        
        Args:
            targets: 要更新的目標列表（立委或事件）
            
        Returns:
            bool: 更新是否成功
        """
        if not self.mongo_client:
            logger.error("❌ MongoDB未連接，無法更新")
            return False
        
        if targets is None:
            targets = self.load_legislators()
        
        logger.info(f"🏷️ 開始從Gemini分析結果更新情感標籤...")
        logger.info(f"  - 目標數量: {len(targets)}")
        
        success_count = 0
        
        for target in targets:
            try:
                # 只在處理少數目標時顯示詳細日誌
                if len(targets) <= 5:
                    logger.info(f"🔄 更新 {target} 的情感標籤...")
                
                # 檢查是否有 final_data 文件（用於完整流程）
                final_file = f"{self.base_dir}/crawler/processed/final_data/{target}_使用者分析.json"
                
                if os.path.exists(final_file):
                    # 完整流程：從 final_data 文件讀取
                    with open(final_file, 'r', encoding='utf-8') as f:
                        final_data = json.load(f)
                    
                    # 更新MongoDB中的情感標籤
                    updated_count = self.update_sentiment_labels_for_legislator(target, final_data)
                    logger.info(f"  ✅ {target}: 從文件更新完成，更新 {updated_count} 位用戶")
                else:
                    # gemini-only 模式：直接檢查 MongoDB 中已更新的記錄
                    # 只在處理少數目標時顯示詳細日誌
                    if len(targets) <= 5:
                        logger.info(f"  📊 {target}: 檢查 MongoDB 中已更新的情感標籤...")
                    
                    # 查詢該目標下已更新的記錄
                    updated_count = self.crawler_data_collection.count_documents({
                        "target": target,
                        "情感標籤": {"$exists": True, "$ne": ""},
                        "情緒": {"$exists": True, "$ne": ""},
                        "need_reRun": False
                    })
                    
                    # 查詢該目標下需要更新的記錄
                    need_update_count = self.crawler_data_collection.count_documents({
                        "target": target,
                        "$or": [
                            {"情感標籤": {"$exists": False}},
                            {"情感標籤": ""},
                            {"情緒": {"$exists": False}},
                            {"情緒": ""},
                            {"need_reRun": True}
                        ]
                    })
                    
                    # 只在處理少數目標時顯示詳細日誌
                    if len(targets) <= 5:
                        logger.info(f"  ✅ {target}: MongoDB 中已有 {updated_count} 條記錄完成情感分析，{need_update_count} 條記錄需要更新")
                
                success_count += 1
                
            except Exception as e:
                logger.error(f"❌ {target} 情感標籤更新失敗: {e}")
        
        logger.info(f"🎉 情感標籤更新完成！成功處理 {success_count}/{len(targets)} 個目標")
        return success_count > 0
    
    def update_sentiment_labels_for_legislator(self, target: str, final_data: Dict) -> int:
        """
        更新指定目標的情感標籤
        
        Args:
            target: 目標名稱（立委或事件）
            final_data: 最終分析數據
            
        Returns:
            int: 更新的用戶數量
        """
        updated_count = 0
        
        try:
            users_data = final_data.get('users', [])
            
            # 確保 users_data 是列表
            if not isinstance(users_data, list):
                logger.warning(f"  ⚠️ {target}: users 數據格式不正確，跳過")
                return 0
            
            for user_info in users_data:
                user_name = user_info.get('user_name', '')
                if not user_name:
                    continue
                emotion_analysis = user_info.get('emotion_analysis', {})
                
                if emotion_analysis:
                    # 提取情感標籤和情緒（支援多種欄位名稱格式）
                    sentiment_label = (
                        emotion_analysis.get('sentiment_label', '') or 
                        emotion_analysis.get('Label', '') or 
                        emotion_analysis.get('label', '')
                    )
                    emotion = (
                        emotion_analysis.get('emotion', '') or 
                        emotion_analysis.get('Emotion', '') or 
                        emotion_analysis.get('emotion_label', '')
                    )
                    
                    # 更新MongoDB
                    update_data = {
                        "$set": {
                            "情感標籤": sentiment_label,
                            "情緒": emotion,
                            "need_reRun": False,  # 分析完成，不需要重新運行
                            "last_updated": datetime.utcnow()
                        }
                    }
                    
                    result = self.crawler_data_collection.update_one(
                        {
                            "target": target,
                            "user_name": user_name
                        },
                        update_data
                    )
                    
                    if result.modified_count > 0:
                        updated_count += 1
                        logger.debug(f"  ✅ 更新情感標籤: {user_name} - {sentiment_label} - {emotion}")
            
        except Exception as e:
            logger.error(f"  ❌ 更新目標 {target} 情感標籤失敗: {e}")
        
        return updated_count
    
    def generate_legislators_statistics(self, targets: List[str] = None) -> bool:
        """
        生成目標統計報告
        
        Args:
            targets: 要統計的目標列表（立委或事件）
            
        Returns:
            bool: 統計是否成功
        """
        if not self.mongo_client:
            logger.error("❌ MongoDB未連接，無法生成統計")
            return False
        
        if targets is None:
            targets = self.load_legislators()
        
        logger.info(f"📊 開始生成目標統計報告...")
        logger.info(f"  - 目標數量: {len(targets)}")
        
        try:
            statistics = {}
            
            for target in targets:
                try:
                    logger.info(f"🔄 統計 {target} 的數據...")
                    
                    # 統計該目標的用戶數量
                    user_count = self.crawler_data_collection.count_documents({"target": target})
                    
                    # 統計need_reRun狀態
                    need_rerun_count = self.crawler_data_collection.count_documents({
                        "target": target, 
                        "need_reRun": True
                    })
                    
                    # 統計情感標籤分布
                    sentiment_stats = self.crawler_data_collection.aggregate([
                        {"$match": {"target": target}},
                        {"$group": {
                            "_id": "$情感標籤",
                            "count": {"$sum": 1}
                        }}
                    ])
                    
                    sentiment_distribution = {}
                    for stat in sentiment_stats:
                        sentiment_distribution[stat["_id"] or "未標記"] = stat["count"]
                    
                    # 構建目標統計
                    statistics[target] = {
                        "total_users": user_count,
                        "need_rerun_count": need_rerun_count,
                        "sentiment_distribution": sentiment_distribution,
                        "last_updated": datetime.utcnow()
                    }
                    
                    logger.info(f"  ✅ {target}: 統計完成，共 {user_count} 位用戶")
                    
                except Exception as e:
                    logger.error(f"❌ {target} 統計失敗: {e}")
                    continue
            
            # 保存本地統計報告
            stats_file = f"{self.base_dir}/legislators_statistics.json"
            with open(stats_file, 'w', encoding='utf-8') as f:
                json.dump(statistics, f, ensure_ascii=False, indent=2, default=str)
            
            # 更新遠端統計
            self.update_remote_statistics(statistics)
            
            logger.info(f"🎉 統計報告生成完成！")
            return True
            
        except Exception as e:
            logger.error(f"❌ 統計報告生成失敗: {e}")
            return False
    
    def update_remote_statistics(self, statistics: Dict):
        """
        更新遠端統計數據
        
        Args:
            statistics: 統計數據
        """
        try:
            # 更新或插入統計數據到MongoDB
            for target, stats in statistics.items():
                self.db.legislators_statistics.update_one(
                    {"name": target},
                    {"$set": {
                        **stats,
                        "last_updated": datetime.utcnow()
                    }},
                    upsert=True
                )
            
            logger.info(f"✅ 遠端統計更新完成")
            
        except Exception as e:
            logger.error(f"❌ 遠端統計更新失敗: {e}")
       
    def load_legislators(self) -> List[str]:
        """載入立委配置 - 返回完整的立委名稱列表"""
        return [
            "林思銘", "陳超明", "邱鎮軍", "顏寬恒", "高虹安",
            "楊瓊瓔", "廖偉翔", "黃健豪", "羅廷瑋", "江啟臣", "馬文君", "游顥", "謝衣鳳", "丁學忠", "傅崐萁", "黃建賓",
            "洪孟楷", "葉元之", "張智倫", "林德福", "羅明才", "廖先翔", "王鴻薇", "李彥秀", "羅智強", 
            "徐巧芯", "賴士葆", "林沛祥", "牛煦庭", "涂權吉", "魯明哲", "萬美玲", "呂玉玲", "邱若華", "鄭正鈐", "徐欣瑩"
        ]
    
    def load_legislators_with_party_info(self) -> List[Dict]:
        """載入立委配置（包含政黨信息）"""
        return [
            {"name": "丁學忠", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "傅崐萁", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "廖偉翔", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "楊瓊瓔", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "江啟臣", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "游顥", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "呂玉玲", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "廖先翔", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "張智倫", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "邱若華", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "魯明哲", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "萬美玲", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "羅明才", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "林思銘", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "林德福", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "鄭正鈐", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "賴士葆", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "涂權吉", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "徐欣瑩", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "李彥秀", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "林沛祥", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "洪孟楷", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "牛煦庭", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "王鴻薇", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "高虹安", "positive_party": "民眾黨", "negative_party": "民進黨"},
            {"name": "顏寬恒", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "羅智強", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "徐巧芯", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "陳超明", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "邱鎮軍", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "黃健豪", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "羅廷瑋", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "馬文君", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "謝衣鳳", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "黃建賓", "positive_party": "國民黨", "negative_party": "民進黨"},
            {"name": "葉元之", "positive_party": "國民黨", "negative_party": "民進黨"}
        ]
    
    def close(self):
        """關閉MongoDB連接"""
        if self.mongo_client:
            self.mongo_client.close()
            logger.info("🔌 MongoDB連接已關閉")

# 導出函數
def update_mongodb_crawler_data_smart(targets: List[str] = None, base_dir: str = ".", target_type: str = "legislator") -> bool:
    """智能更新MongoDB crawler_data"""
    processor = SmartDataProcessor(base_dir)
    try:
        return processor.update_mongodb_crawler_data_smart(targets, base_dir, target_type)
    finally:
        processor.close()

def update_sentiment_labels_from_gemini(targets: List[str] = None, base_dir: str = ".") -> bool:
    """從Gemini分析結果更新情感標籤"""
    processor = SmartDataProcessor(base_dir)
    try:
        return processor.update_sentiment_labels_from_gemini(targets)
    finally:
        processor.close()

def generate_legislators_statistics(targets: List[str] = None, base_dir: str = ".") -> bool:
    """生成目標統計報告"""
    processor = SmartDataProcessor(base_dir)
    try:
        return processor.generate_legislators_statistics(targets)
    finally:
        processor.close()
