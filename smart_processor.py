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
from concurrent.futures import ThreadPoolExecutor, as_completed

# 設置日誌（多執行緒安全）
import threading

# 創建執行緒安全的日誌格式
class ThreadSafeFormatter(logging.Formatter):
    def format(self, record):
        record.thread_id = threading.get_ident()
        return super().format(record)

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] [Thread-%(thread_id)d] %(message)s',
    handlers=[
        logging.FileHandler('smart_processor.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)

# 設置執行緒安全的格式化器
for handler in logging.getLogger().handlers:
    handler.setFormatter(ThreadSafeFormatter('%(asctime)s [%(levelname)s] [Thread-%(thread_id)d] %(message)s'))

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
        """初始化MongoDB連接 - 強制使用本地MongoDB"""
        try:
            # 強制使用本地MongoDB，不使用Atlas
            mongo_uri = 'mongodb://localhost:27017/'
            db_name = 'legislator_recall'
            
            logger.info(f"🔗 SmartProcessor連接本地MongoDB: {mongo_uri}")
            
            self.mongo_client = MongoClient(mongo_uri)
            self.db = self.mongo_client[db_name]
            self.crawler_data_collection = self.db['crawler_data']
            
            logger.info(f"✅ MongoDB連接成功: {db_name}")
            
        except Exception as e:
            logger.error(f"❌ MongoDB連接失敗: {e}")
            self.mongo_client = None
    
    def update_mongodb_crawler_data_smart(self, targets: List[str] = None, base_dir: str = ".", target_type: str = "legislator") -> bool:
        """
        智能更新MongoDB crawler_data（並行版本：多目標並行處理）
        
        Args:
            targets: 要更新的目標列表（立委或事件）
            base_dir: 基礎目錄
            target_type: 目標類型
            
        Returns:
            bool: 更新是否成功
        """
        if not self.mongo_client:
            logger.error("❌ MongoDB未連接，無法更新")
            return False
        
        # 🔥 修正 base_dir 路徑：如果 base_dir 是 scripts 目錄，自動調整為上一層（backend 目錄）
        base_dir = os.path.abspath(base_dir)
        if os.path.basename(base_dir) == "scripts":
            # 如果 base_dir 是 scripts 目錄，調整為上一層
            base_dir = os.path.dirname(base_dir)
            logger.info(f"🔧 檢測到 base_dir 是 scripts 目錄，自動調整為: {base_dir}")
        
        # 驗證 crawler 目錄是否存在
        crawler_path = os.path.join(base_dir, "crawler")
        if not os.path.exists(crawler_path):
            logger.error(f"❌ 找不到 crawler 目錄: {crawler_path}")
            logger.error(f"💡 請確認 base_dir 設置正確（應該是 backend 目錄）")
            return False
        
        # 更新base_dir以使用傳入的參數
        self.base_dir = base_dir
        
        if targets is None:
            targets = self.load_legislators()
        
        logger.info(f"🗄️ 開始智能更新MongoDB crawler_data（並行版本）...")
        logger.info(f"  - 目標數量: {len(targets)}")
        logger.info(f"  - 目標類型: {target_type}")
        logger.info(f"  - 基礎目錄: {self.base_dir}")
        
        # 使用並行處理多個目標（優化資源管理）
        max_workers = min(len(targets), 4)  # 最多4個並行處理
        success_count = 0
        total_users = 0
        failed_targets = []
        
        try:
            with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="MongoDBUpdate") as executor:
                # 提交所有任務
                future_to_target = {
                    executor.submit(self._process_single_target, target, target_type): target 
                    for target in targets
                }
                
                # 收集結果（添加超時處理）
                for future in as_completed(future_to_target, timeout=300):  # 5分鐘超時
                    target = future_to_target[future]
                    try:
                        user_count = future.result()
                        if user_count > 0:
                            success_count += 1
                            total_users += user_count
                            logger.info(f"  ✅ {target}: 處理完成，更新 {user_count} 位用戶")
                        else:
                            logger.warning(f"  ⚠️ {target}: 無數據或處理失敗")
                            failed_targets.append(target)
                    except Exception as e:
                        logger.error(f"❌ {target} 處理失敗: {e}")
                        failed_targets.append(target)
                        
        except Exception as e:
            logger.error(f"❌ 執行緒池執行失敗: {e}")
            # 如果執行緒池失敗，嘗試單執行緒處理剩餘目標
            logger.info("🔄 嘗試單執行緒處理剩餘目標...")
            for target in targets:
                if target not in failed_targets:
                    try:
                        user_count = self._process_single_target(target, target_type)
                        if user_count > 0:
                            success_count += 1
                            total_users += user_count
                            logger.info(f"  ✅ {target}: 單執行緒處理完成，更新 {user_count} 位用戶")
                    except Exception as e:
                        logger.error(f"❌ {target} 單執行緒處理失敗: {e}")
                        failed_targets.append(target)
        
        # 輸出處理結果
        logger.info(f"🎉 MongoDB crawler_data智能更新完成！")
        logger.info(f"  ✅ 成功處理: {success_count}/{len(targets)} 個目標")
        logger.info(f"  📊 總用戶數: {total_users} 位用戶")
        if failed_targets:
            logger.warning(f"  ❌ 失敗目標: {failed_targets}")
        
        return success_count > 0
    
    def _process_single_target(self, target: str, target_type: str) -> int:
        """
        處理單一目標的數據更新（多執行緒安全版本）
        
        Args:
            target: 目標名稱
            target_type: 目標類型
            
        Returns:
            int: 更新的用戶數量
        """
        # 為每個執行緒創建獨立的 MongoDB 連接
        thread_mongo_client = None
        thread_collection = None
        
        try:
            # 創建執行緒專用的 MongoDB 連接
            thread_mongo_client = MongoClient('mongodb://localhost:27017/')
            thread_db = thread_mongo_client['legislator_recall']
            thread_collection = thread_db['crawler_data']
            
            logger.info(f"🔄 處理 {target} 的數據...")
            
            # 讀取gemini格式數據（支援新的資料夾結構）
            gemini_file = os.path.join(self.base_dir, "crawler", "processed", "user_data", target_type, f"{target}_gemini_format.json")
            if not os.path.exists(gemini_file):
                logger.warning(f"  ⚠️ {target}: 無gemini格式數據文件")
                return 0
            
            with open(gemini_file, 'r', encoding='utf-8') as f:
                gemini_data = json.load(f)
            
            # 優化：預先載入該目標的所有現有數據到記憶體
            logger.info(f"  📊 預先載入 {target} 的現有數據...")
            existing_data = self._load_existing_target_data_thread_safe(target, thread_collection)
            logger.info(f"  📊 載入完成，共 {len(existing_data)} 條現有記錄")
            
            # 處理每個用戶
            user_count = 0
            for user_name, user_data in gemini_data.items():
                try:
                    # 構建用戶數據
                    user_record = self.build_user_record(target, user_name, user_data)
                    # 使用記憶體中的數據進行比對，避免重複查詢
                    if self._smart_update_user_record_thread_safe(user_record, existing_data, thread_collection):
                        user_count += 1
                    
                except Exception as e:
                    logger.error(f"  ❌ 處理用戶 {user_name} 失敗: {e}")
            
            return user_count
            
        except Exception as e:
            logger.error(f"❌ {target} 處理失敗: {e}")
            return 0
        finally:
            # 確保關閉執行緒專用的 MongoDB 連接
            if thread_mongo_client:
                try:
                    thread_mongo_client.close()
                except Exception as e:
                    logger.error(f"❌ 關閉 {target} 的 MongoDB 連接失敗: {e}")
    
    def _load_existing_target_data_thread_safe(self, target: str, collection) -> Dict[str, Dict]:
        """
        預先載入該目標的所有現有數據到記憶體（多執行緒安全版本）
        
        Args:
            target: 目標名稱
            collection: 執行緒專用的 MongoDB collection
            
        Returns:
            Dict: 以 "user_name:platform" 為鍵的現有數據字典
        """
        try:
            # 只查詢該目標的數據，大幅減少查詢範圍
            cursor = collection.find(
                {"target": target},
                {
                    "user_name": 1,
                    "platform": 1,
                    "情感標籤": 1,
                    "情緒": 1,
                    "_id": 0
                }
            )
            
            existing_data = {}
            for record in cursor:
                key = f"{record['user_name']}:{record['platform']}"
                existing_data[key] = record
            
            return existing_data
            
        except Exception as e:
            logger.error(f"❌ 載入 {target} 現有數據失敗: {e}")
            return {}
    
    def _find_parent_comment_id(self, target: str, parent_user: str, parent_content: str, collection) -> Optional[str]:
        """
        查找父留言的 comment_id（跨用戶情況）
        
        Args:
            target: 目標名稱
            parent_user: 父留言的用戶名
            parent_content: 父留言的內容（用於匹配）
            collection: MongoDB collection
            
        Returns:
            Optional[str]: 父留言的 comment_id，如果找不到則返回 None
        """
        try:
            # 查詢父用戶的文檔
            parent_doc = collection.find_one({
                "target": target,
                "user_name": parent_user
            })
            
            if not parent_doc:
                return None
            
            # 在父用戶的 comments_history 中查找匹配的留言
            comments_history = parent_doc.get("comments_history", [])
            for comment in comments_history:
                comment_content = comment.get("content", "").strip()
                # 使用內容匹配（前 100 字元，因為 parent_content 可能被截斷）
                if comment_content and parent_content:
                    if comment_content.startswith(parent_content[:100]) or parent_content[:100] in comment_content:
                        return comment.get("comment_id")
            
            return None
        except Exception as e:
            logger.debug(f"  ⚠️ 查找父留言 comment_id 失敗: {e}")
            return None
    
    def _smart_update_user_record_thread_safe(self, user_record: Dict, existing_data: Dict[str, Dict], collection) -> bool:
        """
        多執行緒安全的智能更新用戶記錄（使用記憶體中的數據比對）
        
        Args:
            user_record: 用戶記錄
            existing_data: 現有數據字典
            collection: 執行緒專用的 MongoDB collection
            
        Returns:
            bool: 更新是否成功
        """
        try:
            # 使用記憶體中的數據進行比對，避免重複查詢
            key = f"{user_record['user_name']}:{user_record['platform']}"
            existing_record = existing_data.get(key)
            
            # 檢查現有記錄的情感標籤和情緒狀態
            existing_sentiment = existing_record.get("情感標籤", "") if existing_record else ""
            existing_emotion = existing_record.get("情緒", "") if existing_record else ""
            has_sentiment = existing_sentiment and existing_sentiment.strip() and existing_sentiment not in ["", "null", None]
            has_emotion = existing_emotion and existing_emotion.strip() and existing_emotion not in ["", "null", None]
            
            # 🔥 查找現有記錄：使用更寬鬆的查詢條件（不包含 platform）
            existing_record = collection.find_one({
                "target": user_record["target"],
                "user_name": user_record["user_name"]
            })
            
            # 如果找不到，再嘗試包含 platform 的查詢（向後兼容）
            if not existing_record:
                existing_record = collection.find_one({
                    "target": user_record["target"],
                    "user_name": user_record["user_name"],
                    "platform": user_record.get("platform", "")
                })
            
            # 🔥 填充 comments_history 中 reply_path 的 comment_id（跨用戶情況）
            comments_history = user_record.get("comments_history", [])
            for comment in comments_history:
                reply_path = comment.get("reply_path", [])
                if reply_path:
                    for path_item in reply_path:
                        # 如果 reply_path 中缺少 comment_id，嘗試查找
                        if "comment_id" not in path_item or not path_item.get("comment_id"):
                            parent_user = path_item.get("user_name", "")
                            if parent_user and parent_user != user_record["user_name"]:
                                # 跨用戶情況：查詢 MongoDB 獲取父留言的 comment_id
                                # 注意：這裡我們無法獲取 parent_content，所以只能查詢第一個匹配的留言
                                # 這是一個限制，但可以通過後續的遷移腳本來完善
                                parent_doc = collection.find_one({
                                    "target": user_record["target"],
                                    "user_name": parent_user
                                })
                                if parent_doc:
                                    parent_comments = parent_doc.get("comments_history", [])
                                    if parent_comments:
                                        # 使用第一個留言的 comment_id（這是一個簡化處理）
                                        path_item["comment_id"] = parent_comments[0].get("comment_id")
            
            # 準備更新資料，包含 recall_group（如果有）
            update_data = {
                        "comments_history": comments_history,  # 🔥 使用填充後的 comments_history
                        "日期": user_record.get("日期", ""),
                        "情感標籤": user_record.get("情感標籤", ""),
                        "情緒": user_record.get("情緒", ""),
                        "target_type": user_record.get("target_type", "legislator"),
                        "platform": user_record.get("platform", ""),
                        "last_updated": datetime.now(),
                        "need_reRun": not (has_sentiment and has_emotion)
                    }
            
            # 如果有 recall_group，添加到更新資料中
            if user_record.get("recall_group"):
                update_data["recall_group"] = user_record.get("recall_group")
            
            # 🔥 如果找到現有記錄，使用 _id 更新（避免創建新文檔）
            if existing_record and existing_record.get("_id"):
                result = collection.update_one(
                    {"_id": existing_record["_id"]},
                    {
                        "$set": update_data,
                        "$unset": {"留言內容": ""}  # 🔥 移除舊欄位（如果存在）
                    }
                )
            else:
                # 沒有找到現有記錄，使用 upsert 創建新文檔（但查詢條件不包含 platform）
                result = collection.update_one(
                    {
                        "target": user_record["target"],
                        "user_name": user_record["user_name"]
                        # 🔥 不包含 platform，避免因 platform 不同而創建重複文檔
                    },
                    {
                        "$set": update_data
                    },
                    upsert=True
                )
            
            if result.upserted_id or result.modified_count > 0:
                return True
            else:
                return False
                    
        except Exception as e:
            logger.error(f"  ❌ 智能更新用戶記錄失敗: {e}")
            return False
    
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
        # 🔥 支援多層回覆結構：分開儲存各層留言
        all_comments = []  # 保留向後兼容的合併留言
        platforms = set()  # 使用 set 避免重複
        latest_date = None
        
        # 分層留言結構
        layered_comments = {
            '主留言': [],
            '第一層回覆': [],
            '第二層回覆': [],
            '第三層回覆': [],
            '第四層回覆': [],
            '第五層回覆': [],
        }
        
        # 使用用戶層級的 platform 欄位作為主要平台
        user_platform = user_data.get('platform', 'unknown')
        if user_platform and user_platform != 'unknown':
            platforms.add(user_platform)
        
        # 調試日誌
        logger.debug(f"🔍 用戶 {user_name} 的初始平台信息: user_platform={user_platform}")
        
        # 處理分層留言結構
        for layer_key in ['主留言', '第一層回覆', '第二層回覆', '第三層回覆', '第四層回覆', '第五層回覆']:
            layer_comments = user_data.get(layer_key, [])
            if layer_comments:
                for comment in layer_comments:
                    # 從 comment 中提取平台信息
                    comment_platform = comment.get('platform', '')
                    if comment_platform and comment_platform != 'unknown':
                        platforms.add(comment_platform)
                    
                    # 提取留言內容（確保內容乾淨，不包含元數據）
                    comment_text = comment.get('留言內容', '').strip()
                    if comment_text:
                        # 🔥 清理留言內容：移除可能的元數據標記（如 "平台：youtube、時間：2025-07-06"）
                        comment_text = self._clean_comment_text(comment_text)
                        
                        # 添加到對應層級
                        layered_comment_item = {
                            '內容': comment_text,
                            '日期': comment.get('日期', ''),
                            '父留言': comment.get('父留言'),  # 保留父留言信息
                            '層級': comment.get('層級', 1)
                        }
                        
                        # 🔥 如果留言中有 '用戶' 欄位（表示這是回覆鏈路中其他用戶的留言），也保留
                        if '用戶' in comment:
                            layered_comment_item['用戶'] = comment.get('用戶')
                        
                        layered_comments[layer_key].append(layered_comment_item)
                        
                        # 同時添加到合併列表（向後兼容）
                        all_comments.append(comment_text)
                        
                        # 記錄最新的日期
                        comment_date = comment.get('日期', '')
                        if comment_date and (not latest_date or comment_date > latest_date):
                            latest_date = comment_date
        
        # 處理舊格式的 comments（向後兼容）
        for comment in user_data.get('comments', []):
            # 從 comment 中提取平台信息（用於多平台用戶）
            comment_platform = comment.get('platform', '')
            if comment_platform and comment_platform != 'unknown':
                platforms.add(comment_platform)
            
            # 提取留言內容（確保內容乾淨，不包含元數據）
            comment_text = comment.get('留言內容', '').strip()
            if comment_text:
                # 🔥 清理留言內容：移除可能的元數據標記
                comment_text = self._clean_comment_text(comment_text)
                if comment_text and comment_text not in all_comments:  # 避免重複
                    all_comments.append(comment_text)
                
                # 記錄最新的日期
                comment_date = comment.get('日期', '')
                if comment_date and (not latest_date or comment_date > latest_date):
                    latest_date = comment_date
        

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
        final_platform = ",".join(sorted(platforms)) if platforms else 'unknown'
        logger.debug(f"🔍 用戶 {user_name} 的最終平台信息: platforms={sorted(platforms)}, final_platform={final_platform}")
        
        # 從 user_data 頂層或留言中提取 recall_group（如果有的話）
        recall_group = user_data.get('recall_group', '')  # 先檢查頂層
        if not recall_group:  # 如果頂層沒有，再從 comments 中提取
            for comment in user_data.get('comments', []):
                if comment.get('recall_group'):
                    recall_group = comment.get('recall_group')
                    break
        
        # 🔥 優化：只在有分層結構時才儲存分層留言，避免數據冗餘
        # 檢查是否有分層留言（至少有一層有內容）
        has_layered_structure = any(
            layered_comments[layer_key] 
            for layer_key in ['主留言', '第一層回覆', '第二層回覆', '第三層回覆', '第四層回覆', '第五層回覆']
        )
        
        # 🔥 新格式：構建 comments_history 陣列
        comments_history = []
        
        # 🔥 第一步：為所有留言生成 comment_id 並建立映射表
        # 映射表：content -> comment_id（用於查找同一用戶內的父留言 comment_id）
        content_to_comment_id = {}
        
        # 第一次遍歷：為所有留言預先生成 comment_id
        for layer_key in ['主留言', '第一層回覆', '第二層回覆', '第三層回覆', '第四層回覆', '第五層回覆']:
            layer_comments = layered_comments.get(layer_key, [])
            for comment in layer_comments:
                comment_text = comment.get('內容', '').strip()
                if comment_text:
                    comment_id = str(uuid.uuid4())
                    content_to_comment_id[comment_text] = comment_id
        
        # 🔥 第二步：構建 comments_history 和 reply_path（填充 comment_id）
        for layer_key in ['主留言', '第一層回覆', '第二層回覆', '第三層回覆', '第四層回覆', '第五層回覆']:
            layer_comments = layered_comments.get(layer_key, [])
            for comment in layer_comments:
                comment_text = comment.get('內容', '').strip()
                if not comment_text:
                    continue
                
                comment_id = content_to_comment_id.get(comment_text)
                
                # 構建回覆路徑（只儲存直接父留言的關聯，不遞迴）
                reply_path = []
                parent_comment = comment.get('父留言')
                if parent_comment:
                    parent_user = parent_comment.get('用戶', '')
                    parent_content = parent_comment.get('內容', '')
                    
                    # 🔥 嘗試查找父留言的 comment_id
                    parent_comment_id = None
                    if parent_content:
                        # 如果父留言屬於同一用戶，從映射表中查找
                        parent_comment_id = content_to_comment_id.get(parent_content)
                    
                    # 構建 reply_path（包含 comment_id，如果找到的話）
                    reply_path_item = {
                        "user_name": parent_user,
                        "layer": comment.get('層級', 1) - 1  # 父留言的層級
                    }
                    if parent_comment_id:
                        reply_path_item["comment_id"] = parent_comment_id
                    
                    reply_path.append(reply_path_item)
                
                # 🔥 只在有有效值時才添加 platform 和 date
                comment_obj = {
                    "comment_id": comment_id,  # 使用預先生成的 ID
                    "content": comment_text,  # 乾淨的留言內容
                    "reply_path": reply_path  # 回覆路徑（包含 comment_id，如果找到的話）
                }
                
                # 只在有有效值時才添加 platform
                comment_platform = comment.get('platform', final_platform)
                if comment_platform and comment_platform != 'unknown' and comment_platform.strip():
                    comment_obj["platform"] = comment_platform
                elif final_platform and final_platform != 'unknown' and final_platform.strip():
                    comment_obj["platform"] = final_platform
                
                # 只在有有效值時才添加 date
                comment_date = comment.get('日期', processed_date)
                if comment_date and comment_date.strip():
                    comment_obj["date"] = comment_date
                elif processed_date and processed_date.strip():
                    comment_obj["date"] = processed_date
                
                comments_history.append(comment_obj)
        
        # 處理舊格式的 comments（向後兼容）
        for comment in user_data.get('comments', []):
            comment_text = comment.get('留言內容', '').strip()
            if comment_text:
                comment_text = self._clean_comment_text(comment_text)
                if comment_text and comment_text not in [c.get('content', '') for c in comments_history]:
                    comment_obj = {
                        "comment_id": str(uuid.uuid4()),
                        "content": comment_text,
                        "reply_path": []
                    }
                    
                    # 只在有有效值時才添加 platform
                    comment_platform = comment.get('platform', final_platform)
                    if comment_platform and comment_platform != 'unknown' and comment_platform.strip():
                        comment_obj["platform"] = comment_platform
                    elif final_platform and final_platform != 'unknown' and final_platform.strip():
                        comment_obj["platform"] = final_platform
                    
                    # 只在有有效值時才添加 date
                    comment_date = comment.get('日期', processed_date)
                    if comment_date and comment_date.strip():
                        comment_obj["date"] = comment_date
                    elif processed_date and processed_date.strip():
                        comment_obj["date"] = processed_date
                    
                    comments_history.append(comment_obj)
        
        record = {
            "target": target,  # 使用 target 欄位
            "user_name": user_name,
            # 🔥 新格式：使用 comments_history 陣列（唯一格式）
            "comments_history": comments_history,
            "情感標籤": "",
            "情緒": "",
            "日期": processed_date or datetime.now().strftime("%Y-%m-%d"),  # 使用處理後的日期
            "platform": final_platform,
            "target_type": target_type,  # 添加目標類型
            "last_updated": datetime.utcnow(),
            "need_reRun": not (has_sentiment and has_emotion),  # 如果已有情感標籤和情緒就設為false
            "recall_group": recall_group if recall_group else None,  # 罷團名稱（如果有，用來識別罷團資料）
        }
        
        return record
    
    def _clean_comment_text(self, comment_text: str) -> str:
        """
        清理留言內容，移除元數據標記和影片標題前綴
        
        移除：
        1. 元數據標記（如 "平台：youtube、時間：2025-07-06"）
        2. YouTube 影片標題前綴（如 "來源：[新聞] 標題 :"）
        
        Args:
            comment_text: 原始留言內容
            
        Returns:
            str: 清理後的留言內容
        """
        if not comment_text:
            return comment_text
        
        cleaned_text = comment_text
        
        # 🔥 移除 YouTube 影片標題前綴
        # 匹配模式：來源：[類型] 標題 : 或 來源：標題 : 或 [類型] 標題 :
        # 範例："來源：[新聞] 廖偉翔氣爆直播遭青鳥出征 義消逆風澄清 : 青鳥出張嘴而已"
        # 應該只保留："青鳥出張嘴而已"
        video_title_patterns = [
            r'^來源[：:]\s*\[[^\]]+\]\s*[^：:]+[：:]\s*',  # 來源：[類型] 標題 :
            r'^來源[：:]\s*[^：:]+[：:]\s*',  # 來源：標題 :
            r'^\[[^\]]+\]\s*[^：:]+[：:]\s*',  # [類型] 標題 :
            r'^來源[：:]\s*',  # 來源：
        ]
        
        for pattern in video_title_patterns:
            cleaned_text = re.sub(pattern, '', cleaned_text, flags=re.IGNORECASE)
        
        # 移除常見的元數據模式
        patterns_to_remove = [
            r'平台[：:]\s*\w+',  # 平台：youtube
            r'時間[：:]\s*\d{4}-\d{2}-\d{2}',  # 時間：2025-07-06
            r'日期[：:]\s*\d{4}-\d{2}-\d{2}',  # 日期：2025-07-06
            r'platform[：:]\s*\w+',  # platform: youtube
            r'time[：:]\s*\d{4}-\d{2}-\d{2}',  # time: 2025-07-06
            r'date[：:]\s*\d{4}-\d{2}-\d{2}',  # date: 2025-07-06
        ]
        
        for pattern in patterns_to_remove:
            cleaned_text = re.sub(pattern, '', cleaned_text, flags=re.IGNORECASE)
        
        # 移除多餘的空白字符和標點符號
        cleaned_text = re.sub(r'[、，,]\s*[、，,]+', '，', cleaned_text)  # 移除重複的標點
        cleaned_text = re.sub(r'\s+', ' ', cleaned_text)  # 多個空白字符合併為一個
        cleaned_text = cleaned_text.strip()
        
        return cleaned_text
    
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
            # 🔥 查找現有記錄：使用更寬鬆的查詢條件（不包含 platform，避免因 platform 不同而創建新文檔）
            # 優先查找：target + user_name（不包含 platform）
            existing_record = self.crawler_data_collection.find_one({
                "target": user_record["target"],
                "user_name": user_record["user_name"]
            })
            
            # 如果找不到，再嘗試包含 platform 的查詢（向後兼容）
            if not existing_record:
                existing_record = self.crawler_data_collection.find_one({
                    "target": user_record["target"],
                    "user_name": user_record["user_name"],
                    "platform": user_record.get("platform", "")
                })
            
            # 檢查現有記錄的情感標籤和情緒狀態
            existing_sentiment = existing_record.get("情感標籤", "") if existing_record else ""
            existing_emotion = existing_record.get("情緒", "") if existing_record else ""
            has_sentiment = existing_sentiment and existing_sentiment.strip() and existing_sentiment not in ["", "null", None]
            has_emotion = existing_emotion and existing_emotion.strip() and existing_emotion not in ["", "null", None]
            
            # 🔥 如果找到現有記錄，使用 _id 更新（避免創建新文檔）
            if existing_record and existing_record.get("_id"):
                # 使用 _id 更新現有文檔
                result = self.crawler_data_collection.update_one(
                    {"_id": existing_record["_id"]},
                    {
                        "$set": {
                            "comments_history": user_record.get("comments_history", []),
                            "日期": user_record.get("日期", ""),
                            "情感標籤": user_record.get("情感標籤", ""),
                            "情緒": user_record.get("情緒", ""),
                            "target_type": user_record.get("target_type", "legislator"),
                            "platform": user_record.get("platform", ""),  # 更新 platform
                            "last_updated": datetime.now(),
                            "need_reRun": not (has_sentiment and has_emotion)
                        },
                        "$unset": {"留言內容": ""}  # 🔥 移除舊欄位（如果存在）
                    }
                )
            else:
                # 沒有找到現有記錄，使用 upsert 創建新文檔（但查詢條件不包含 platform，避免重複）
                result = self.crawler_data_collection.update_one(
                    {
                        "target": user_record["target"],
                        "user_name": user_record["user_name"]
                        # 🔥 不包含 platform，避免因 platform 不同而創建重複文檔
                    },
                    {
                        "$set": {
                            "comments_history": user_record.get("comments_history", []),
                            "日期": user_record.get("日期", ""),
                            "情感標籤": user_record.get("情感標籤", ""),
                            "情緒": user_record.get("情緒", ""),
                            "target_type": user_record.get("target_type", "legislator"),
                            "platform": user_record.get("platform", ""),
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