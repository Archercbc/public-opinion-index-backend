#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
用戶影響力審核與 RAG 主動學習腳本

功能：
1. 從資料庫選出影響力最高的用戶（留言次數多、Eigenvector Centrality 高）
2. 導出這些用戶的留言（包含上下文關係）到 JSON/CSV
3. 人工審核後，用新版 AI 邏輯判斷，誤判的自動存入 RAG

這是一個「主動學習（Active Learning）」流程，透過鎖定高影響力用戶來訓練 RAG 系統。

使用方式：
  # 執行 RAG 訓練（建立所有規模：300、500、1000、全部）
  python user_impact_audit.py
  
  # 指定特定規模（例如：只建立 300 和 500）
  python user_impact_audit.py --rag-sizes 300,500
"""

import json
import csv
import os
import logging
from pathlib import Path
from typing import Dict, List, Any, Optional, Tuple
from collections import defaultdict, Counter
from datetime import datetime

try:
    import pandas as pd
    PANDAS_AVAILABLE = True
except ImportError:
    PANDAS_AVAILABLE = False
    logging.warning("pandas 未安裝，無法創建 Excel 檔案")

try:
    from pymongo import MongoClient
    MONGO_AVAILABLE = True
except ImportError:
    MONGO_AVAILABLE = False
    logging.warning("pymongo 未安裝，無法從 MongoDB 載入資料")

# 獲取專案根目錄
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent.parent  # scripts -> analytics -> backend -> 專案根目錄

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler('user_impact_audit.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# 輸出目錄
OUTPUT_DIR = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "audit"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


class UserImpactAuditor:
    """用戶影響力審核器（主動學習）"""
    
    def __init__(self, mongo_uri: str = None, db_name: str = None):
        """
        初始化審核器
        
        Args:
            mongo_uri: MongoDB 連接 URI（預設從環境變數讀取）
            db_name: 資料庫名稱（預設從環境變數讀取）
        """
        self.mongo_uri = mongo_uri or os.getenv("MONGO_URI", "mongodb://localhost:27017/")
        self.db_name = db_name or os.getenv("MONGO_DB_NAME", "legislator_recall")
        
        self.client = None
        self.db = None
        self.collection = None
        
        if MONGO_AVAILABLE:
            try:
                self.client = MongoClient(self.mongo_uri)
                self.db = self.client[self.db_name]
                self.collection = self.db["crawler_data"]
                logger.info(f"✅ MongoDB 連接成功: {self.db_name}")
            except Exception as e:
                logger.error(f"❌ MongoDB 連接失敗: {e}")
                raise
        else:
            raise ImportError("pymongo 未安裝，無法使用此功能")
    
    
    def get_high_impact_users(
        self, 
        target: Optional[str] = None,
        top_n: int = 100,
        target_type: str = "legislator",
        platform: str = "youtube"
    ) -> List[Dict[str, Any]]:
        """
        從資料庫選出影響力最高的用戶（跨所有立委或指定立委）
        
        排序標準：
        1. Eigenvector Centrality 高（優先）
        2. 留言次數多（次要）
        
        🔥 優化：
        - 如果不指定 target，會自動找出所有立委的高影響力用戶
        - 優先使用 Excel 中的情感標籤（已判斷好的），方便人工快速修正
        
        Args:
            target: 目標立委或事件名稱（可選，如果不指定則查詢所有立委）
            top_n: 選取前 N 名用戶
            target_type: 目標類型（legislator, event, politician）
            platform: 平台名稱（預設：youtube）
        
        Returns:
            高影響力用戶列表，每個用戶包含：
            - user_name: 用戶名稱
            - comment_count: 留言次數
            - eigenvector: Eigenvector Centrality（如果有）
            - current_ai_label: 當前 AI 判斷的情感標籤（優先從 Excel 載入）
            - comments: 所有留言（包含上下文）
        """
        if target:
            logger.info(f"📊 開始提取高影響力用戶（目標：{target}，前 {top_n} 名）...")
            targets = [target]
        else:
            logger.info(f"📊 開始提取高影響力用戶（所有立委，前 {top_n} 名）...")
            targets = self.get_all_legislators()
            if not targets:
                logger.error("❌ 找不到任何立委，請檢查資料庫")
                return []
            logger.info(f"   將查詢 {len(targets)} 個立委的資料")
        
        # 查詢條件（支援多個 target）
        query = {
            "target": {"$in": targets} if len(targets) > 1 else targets[0],
            "target_type": target_type,
            "platform": platform,
            "comments_history": {"$exists": True, "$ne": []}
        }
        
        # 🔥 優化：分兩階段處理
        # 階段 1: 從 Eigenvector Excel 載入所有用戶的 Eigenvector 分數，選取前 100 名
        logger.info(f"🔄 階段 1: 從 Eigenvector Excel 載入分數並選取前 {top_n} 名...")
        
        # 🔥 優先從 Eigenvector Excel 載入所有用戶的 Eigenvector 分數
        eigenvector_scores = self._load_all_eigenvector_scores(target if target else None)
        
        if not eigenvector_scores:
            logger.warning(f"⚠️  找不到 Eigenvector Excel，回退到統計留言次數的方式...")
            # 如果沒有 Excel，使用 MongoDB 聚合查詢統計留言次數
            pipeline = [
                {"$match": query},
                {"$unwind": "$comments_history"},
                {"$group": {
                    "_id": "$user_name",
                    "comment_count": {"$sum": 1}
                }},
                {"$sort": {"comment_count": -1}},
                {"$limit": top_n}
            ]
            
            eigenvector_scores = {}
            for result in self.collection.aggregate(pipeline, allowDiskUse=True):
                user_name = result.get("_id", "").strip()
                if user_name:
                    # 使用留言次數作為排序依據（沒有 Eigenvector 分數）
                    eigenvector_scores[user_name] = result.get("comment_count", 0)
        
        # 按 Eigenvector 分數排序，選取前 top_n 名
        sorted_eigenvector = sorted(
            eigenvector_scores.items(),
            key=lambda x: x[1] if x[1] is not None else 0,
            reverse=True
        )
        
        top_eigenvector_users = sorted_eigenvector[:top_n]
        top_user_names = {user_name for user_name, _ in top_eigenvector_users}
        
        logger.info(f"✅ 根據 Eigenvector 分數選取了前 {len(top_user_names)} 名用戶")
        
        # 階段 2: 只對 Top N 用戶收集詳細留言內容（包含回覆鏈）
        user_stats = {}
        for user_name, eigenvector_score in top_eigenvector_users:
            user_stats[user_name] = {
                "comment_count": 0,  # 後續統計
                "comments": [],
                "sentiment_label": None,
                "emotion": None,
                "eigenvector": eigenvector_score
            }
        
        # 只查詢 Top N 用戶的詳細資料
        query_top_users = {
            **query,
            "user_name": {"$in": list(top_user_names)}
        }
        
        logger.info(f"🔄 階段 2: 收集前 {len(top_user_names)} 名用戶的詳細留言內容...")
        cursor = self.collection.find(query_top_users, {
            "user_name": 1,
            "comments_history": 1,
            "情感標籤": 1,
            "情緒": 1,
            "target": 1
        }).batch_size(1000)
        
        processed_count = 0
        for doc in cursor:
            processed_count += 1
            if processed_count % 1000 == 0:
                logger.info(f"  已處理 {processed_count} 筆記錄...")
            
            user_name = doc.get("user_name", "").strip()
            if not user_name or user_name not in top_user_names:
                continue
            
            comments_history = doc.get("comments_history", [])
            if not comments_history:
                continue
            
            # 收集留言內容（包含上下文關係）
            for comment in comments_history:
                comment_content = comment.get("content", "").strip()
                if comment_content:
                    # 提取回覆關係
                    reply_path = comment.get("reply_path", [])
                    parent_user = None
                    parent_content = None
                    reply_chain = []  # 🔥 完整的回覆鏈（A → B → C）
                    
                    if reply_path:
                        parent_info = reply_path[0]  # 直接父留言
                        parent_user = parent_info.get("user_name", "")
                        parent_comment_id = parent_info.get("comment_id")
                        
                        # 🔥 重要：reply_path 中不包含 content，必須從 MongoDB 查詢
                        # 優先使用 comment_id（精確匹配），如果沒有則使用 user_name（模糊匹配）
                        if parent_user:
                            parent_content = self._fetch_parent_content_from_mongodb(
                                target=doc.get("target", ""),
                                parent_user=parent_user,
                                comment_id=parent_comment_id
                            )
                            
                            # 🔥 遞迴構建完整的回覆鏈（A → B → C）
                            # 如果 B 也有父留言（A），繼續查詢
                            if parent_content:
                                reply_chain = self._build_reply_chain(
                                    target=doc.get("target", ""),
                                    parent_user=parent_user,
                                    parent_comment_id=parent_comment_id,
                                    max_depth=5  # 最多追蹤 5 層
                                )
                                # 將直接父留言加入鏈的開頭
                                reply_chain.insert(0, {
                                    "user": parent_user,
                                    "content": parent_content
                                })
                    
                    user_stats[user_name]["comments"].append({
                        "content": comment_content,
                        "date": comment.get("date", ""),
                        "parent_user": parent_user,
                        "parent_content": parent_content,
                        "reply_chain": reply_chain,  # 🔥 完整的回覆鏈
                        "reply_path_length": len(reply_path)  # 層級深度
                    })
            
            # 記錄情感標籤和情緒（取最後一個非空值）
            sentiment = doc.get("情感標籤", "").strip().upper()
            if sentiment in ["POSITIVE", "NEGATIVE", "NEUTRAL"]:
                user_stats[user_name]["sentiment_label"] = sentiment
                user_stats[user_name]["emotion"] = doc.get("情緒", "").strip().lower()
        
        cursor.close()
        logger.info(f"✅ 階段 2 完成：處理了 {processed_count} 筆記錄，收集了 {len(user_stats)} 個用戶的詳細內容")
        
        # 最終排序：優先按 Eigenvector，其次按留言次數（已經在階段 1 排序過，這裡只是確保）
        sorted_users = sorted(
            user_stats.items(),
            key=lambda x: (
                x[1].get("eigenvector") if x[1].get("eigenvector") is not None else 0,
                x[1]["comment_count"]
            ),
            reverse=True
        )
        
        # 選取前 top_n 名（應該已經是 Top N 了，但確保一下）
        top_users = sorted_users[:top_n]
        
        # 構建輸出格式（v4：區分主動發言與回覆留言）
        result = []
        for user_name, stats in top_users:
            comments = stats["comments"]
            
            # 🔥 v4 優化：區分 PROACTIVE（主動發言）和 REACTIVE（回覆留言）
            proactive_comments = []  # 主動開起的討論（沒有 parent_content）
            reactive_comments = []    # 針對別人的回覆（有 parent_content）
            
            for comment in comments:
                if comment.get("parent_content"):
                    # 有父留言內容 = REACTIVE（回覆型）
                    reactive_comments.append(comment)
                else:
                    # 沒有父留言內容 = PROACTIVE（主動型）
                    proactive_comments.append(comment)
            
            # 格式化主動留言歷史
            proactive_history_parts = []
            for comment in proactive_comments[:-1]:  # 除了最後一條
                content = comment.get("content", "")
                date = comment.get("date", "")
                if content:
                    proactive_history_parts.append(f'"{content}" {date}'.strip())
            proactive_history = "\n".join(proactive_history_parts) if proactive_history_parts else ""
            
            # 格式化回覆互動歷史
            reply_history_parts = []
            for comment in reactive_comments[:-1]:  # 除了最後一條
                parent_user = comment.get("parent_user", "")
                parent_content = comment.get("parent_content", "")
                content = comment.get("content", "")
                date = comment.get("date", "")
                if parent_content and content:
                    reply_history_parts.append(
                        f'[對象 {parent_user} 說：{parent_content}] -> [該用戶回：{content}] {date}'.strip()
                    )
            reply_history = "\n".join(reply_history_parts) if reply_history_parts else ""
            
            # 當前要判斷的目標留言（最後一條）
            if comments:
                last_comment = comments[-1]
                current_message = last_comment.get("content", "")
                current_message_type = "REACTIVE" if last_comment.get("parent_content") else "PROACTIVE"
                
                # 如果是回覆型，包含完整的對話上下文
                if current_message_type == "REACTIVE":
                    parent_user = last_comment.get("parent_user", "")
                    parent_content = last_comment.get("parent_content", "")
                    reply_chain = last_comment.get("reply_chain", [])
                    
                    # 構建完整的回覆鏈上下文
                    chain_context = []
                    for chain_item in reply_chain:
                        chain_user = chain_item.get("user", "")
                        chain_content = chain_item.get("content", "")
                        if chain_user and chain_content:
                            chain_context.append(f"[{chain_user}: {chain_content}]")
                    
                    if parent_content:
                        chain_context.append(f"[{parent_user}: {parent_content}]")
                    
                    if chain_context:
                        current_message_with_context = " → ".join(chain_context) + f" → {current_message}"
                    else:
                        current_message_with_context = f"[{parent_user}: {parent_content}] → {current_message}"
                else:
                    current_message_with_context = current_message
            else:
                current_message = ""
                current_message_with_context = ""
                current_message_type = "UNKNOWN"
            
            # 🔥 優先使用已判斷好的情感標籤（從 Excel 或 MongoDB），預填到 current_ai_label
            pre_filled_label = stats["sentiment_label"] or "UNKNOWN"
            
            result.append({
                "user_name": user_name,
                "comment_count": stats["comment_count"],
                "eigenvector": stats["eigenvector"],
                "current_ai_label": pre_filled_label,  # 🔥 預填已判斷好的情感標籤，人工審核時直接修改此欄位
                "audit_reason": "",  # 🔥 放在 current_ai_label 下方，留空供人工填寫：為什麼判斷這個（僅在修正時填寫）
                "current_message_type": current_message_type,  # 🔥 v4：PROACTIVE 或 REACTIVE
                "proactive_history": proactive_history,  # 🔥 v4：主動留言歷史
                "reply_history": reply_history,  # 🔥 v4：回覆互動歷史
                "current_message": current_message_with_context,  # 🔥 v4：當前目標留言（含上下文）
                "current_emotion": stats["emotion"] or "",
                "all_comments": comments  # 保留所有留言供參考
            })
        
        logger.info(f"✅ 選取了前 {len(result)} 名高影響力用戶")
        return result
    
    def _format_comment_with_reply_chain(self, comment: Dict[str, Any]) -> str:
        """
        格式化留言，包含完整的回覆鏈上下文
        
        範例：
        - 如果 C 回覆 B，B 回覆 A：
          "[A: A的留言] → [B: B的留言] → C的留言"
        
        Args:
            comment: 留言字典，包含 content, parent_user, parent_content, reply_chain
        
        Returns:
            格式化後的留言字串
        """
        content = comment.get("content", "")
        reply_chain = comment.get("reply_chain", [])
        parent_user = comment.get("parent_user")
        parent_content = comment.get("parent_content")
        
        # 🔥 構建完整的回覆鏈上下文
        if reply_chain:
            # 有完整的回覆鏈（A → B → C）
            chain_parts = []
            for chain_item in reply_chain:
                chain_user = chain_item.get("user", "")
                chain_content = chain_item.get("content", "")
                if chain_user and chain_content:
                    chain_parts.append(f"[{chain_user}: {chain_content}]")
            
            # 加入直接父留言（如果有的話）
            if parent_user and parent_content:
                chain_parts.append(f"[{parent_user}: {parent_content}]")
            
            # 組合完整的上下文
            if chain_parts:
                return " → ".join(chain_parts) + f" → {content}"
            else:
                # 如果回覆鏈為空，但還有直接父留言
                if parent_user and parent_content:
                    return f"[{parent_user}: {parent_content}] → {content}"
                elif parent_user:
                    return f"[回覆 {parent_user}] {content}"
                else:
                    return content
        elif parent_user and parent_content:
            # 只有直接父留言，沒有完整回覆鏈
            return f"[{parent_user}: {parent_content}] → {content}"
        elif parent_user:
            # 只有父用戶名，沒有內容
            return f"[回覆 {parent_user}] {content}"
        else:
            # 主留言（沒有回覆對象）
            return content
    
    def _build_reply_chain(
        self,
        target: str,
        parent_user: str,
        parent_comment_id: Optional[str] = None,
        max_depth: int = 5,
        current_depth: int = 0
    ) -> List[Dict[str, str]]:
        """
        遞迴構建完整的回覆鏈（A → B → C）
        
        範例：如果 C 回覆 B，B 回覆 A，則返回：
        [
            {"user": "A", "content": "A的留言"},
            {"user": "B", "content": "B的留言"}
        ]
        
        Args:
            target: 目標立委名稱
            parent_user: 父留言用戶名稱
            parent_comment_id: 父留言的 comment_id
            max_depth: 最大追蹤深度（防止無限遞迴）
            current_depth: 當前深度
        
        Returns:
            回覆鏈列表（從最早的留言到最近的留言）
        """
        if current_depth >= max_depth or not parent_user:
            return []
        
        try:
            # 查詢父留言的文檔
            parent_doc = None
            if parent_comment_id:
                # 方法 1: 使用 comment_id 精確查詢
                parent_doc = self.collection.find_one({
                    "target": target,
                    "comments_history.comment_id": parent_comment_id
                })
            
            if not parent_doc:
                # 方法 2: 使用 user_name 查詢
                parent_doc = self.collection.find_one({
                    "target": target,
                    "user_name": parent_user
                })
            
            if not parent_doc:
                return []
            
            # 找到父留言
            parent_comment = None
            comments_history = parent_doc.get("comments_history", [])
            
            if parent_comment_id:
                # 精確匹配 comment_id
                for comment in comments_history:
                    if comment.get("comment_id") == parent_comment_id:
                        parent_comment = comment
                        break
            else:
                # 使用最新的留言（備選）
                if comments_history:
                    parent_comment = comments_history[-1]
            
            if not parent_comment:
                return []
            
            # 檢查父留言是否也有回覆對象（遞迴）
            parent_reply_path = parent_comment.get("reply_path", [])
            chain = []
            
            if parent_reply_path:
                # 父留言也有回覆對象，繼續遞迴
                grandparent_info = parent_reply_path[0]
                grandparent_user = grandparent_info.get("user_name", "")
                grandparent_comment_id = grandparent_info.get("comment_id")
                
                if grandparent_user:
                    # 遞迴查詢祖父留言
                    chain = self._build_reply_chain(
                        target=target,
                        parent_user=grandparent_user,
                        parent_comment_id=grandparent_comment_id,
                        max_depth=max_depth,
                        current_depth=current_depth + 1
                    )
                    
                    # 將祖父留言加入鏈
                    grandparent_content = self._fetch_parent_content_from_mongodb(
                        target=target,
                        parent_user=grandparent_user,
                        comment_id=grandparent_comment_id
                    )
                    
                    if grandparent_content:
                        chain.append({
                            "user": grandparent_user,
                            "content": grandparent_content
                        })
            
            return chain
            
        except Exception as e:
            logger.debug(f"⚠️  構建回覆鏈失敗（用戶：{parent_user}, depth: {current_depth}）: {e}")
            return []
    
    def _fetch_parent_content_from_mongodb(
        self, 
        target: str, 
        parent_user: str, 
        comment_id: Optional[str] = None
    ) -> Optional[str]:
        """
        從 MongoDB 補抓父留言內容
        
        🔥 MongoDB 設計說明：
        - reply_path 中不包含 content，只包含 user_name、layer、comment_id
        - 必須通過 comment_id 或 user_name 查詢 MongoDB 獲取父留言內容
        
        Args:
            target: 目標立委名稱
            parent_user: 父留言用戶名稱
            comment_id: 父留言的 comment_id（可選，如果有則精確匹配）
        
        Returns:
            父留言內容，如果找不到則返回 None
        """
        if not parent_user:
            return None
        
        try:
            # 方法 1: 如果有 comment_id，精確匹配（推薦）
            if comment_id:
                # 查詢包含該 comment_id 的文檔
                parent_doc = self.collection.find_one({
                    "target": target,
                    "comments_history.comment_id": comment_id
                }, {
                    "comments_history": 1
                })
                
                if parent_doc:
                    comments_history = parent_doc.get("comments_history", [])
                    for comment in comments_history:
                        if comment.get("comment_id") == comment_id:
                            content = comment.get("content", "").strip()
                            if content:
                                return content
            
            # 方法 2: 如果沒有 comment_id 或找不到，使用 user_name 查詢（備選）
            # 注意：這可能不夠精確，因為同一用戶可能有多條留言
            query = {
                "target": target,
                "user_name": parent_user,
                "comments_history": {"$exists": True, "$ne": []}
            }
            
            parent_doc = self.collection.find_one(query, {
                "comments_history": 1
            })
            
            if not parent_doc:
                return None
            
            comments_history = parent_doc.get("comments_history", [])
            if not comments_history:
                return None
            
            # 如果有多條留言，優先返回最新的（最後一條）
            # 這是一個簡化處理，理想情況下應該有 comment_id 來精確匹配
            return comments_history[-1].get("content", "").strip()
            
        except Exception as e:
            logger.debug(f"⚠️  補抓父留言內容失敗（用戶：{parent_user}, comment_id: {comment_id}）: {e}")
            return None
    
    def _load_all_eigenvector_scores(self, target: Optional[str] = None) -> Dict[str, float]:
        """
        從 Eigenvector Excel 載入所有用戶的 Eigenvector 分數
        
        Args:
            target: 目標立委名稱（可選，如果不指定則載入所有用戶）
        
        Returns:
            字典：{user_name: eigenvector_score}
        """
        eigenvector_scores = {}
        
        try:
            # 查找 Eigenvector 結果檔案（正確路徑）
            eigenvector_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "eigenvector"
            if not eigenvector_dir.exists():
                logger.warning(f"⚠️  Eigenvector 目錄不存在：{eigenvector_dir}")
                return eigenvector_scores
            
            # 查找最新的結果檔案
            excel_files = list(eigenvector_dir.glob("youtube_eigenvector_results*.xlsx"))
            if not excel_files:
                logger.warning(f"⚠️  找不到 Eigenvector 結果檔案：{eigenvector_dir}")
                return eigenvector_scores
            
            latest_file = max(excel_files, key=lambda p: p.stat().st_mtime)
            logger.info(f"📂 讀取 Eigenvector 結果檔案：{latest_file.name}")
            
            if PANDAS_AVAILABLE:
                try:
                    # 讀取 Excel 檔案
                    # Sheet 0: 說明
                    # Sheet 1: 全台跨立委討論的核心用戶排行榜（Top 1000）
                    try:
                        df = pd.read_excel(latest_file, sheet_name=1)  # Sheet 1 是數據
                    except:
                        df = pd.read_excel(latest_file, sheet_name=0)
                    
                    # 查找對應的列名（優先使用標準欄位名稱）
                    user_col = None
                    eigenvector_col = None
                    
                    if "user_id" in df.columns:
                        user_col = "user_id"
                    elif "用戶" in df.columns:
                        user_col = "用戶"
                    
                    if "eigenvector_score" in df.columns:
                        eigenvector_col = "eigenvector_score"
                    elif "Eigenvector Centrality" in df.columns:
                        eigenvector_col = "Eigenvector Centrality"
                    
                    # 如果標準欄位不存在，使用模糊匹配
                    if not user_col:
                        for col in df.columns:
                            col_str = str(col).lower()
                            if "用戶" in str(col) or "user" in col_str or "id" in col_str:
                                user_col = col
                                break
                    
                    if not eigenvector_col:
                        for col in df.columns:
                            col_str = str(col).lower()
                            if "eigenvector" in col_str or "中心性" in str(col):
                                eigenvector_col = col
                                break
                    
                    if not user_col or not eigenvector_col:
                        logger.warning(f"⚠️  找不到必要的欄位，可用欄位：{list(df.columns)}")
                        return eigenvector_scores
                    
                    logger.info(f"📋 使用欄位：用戶={user_col}, Eigenvector={eigenvector_col}")
                    
                    # 載入所有用戶的 Eigenvector 分數
                    for _, row in df.iterrows():
                        user_name = str(row[user_col]).strip()
                        if not user_name or user_name == "nan" or user_name.startswith("【"):
                            continue
                        
                        eigenvector_score = row.get(eigenvector_col)
                        if pd.notna(eigenvector_score):
                            try:
                                score_str = str(eigenvector_score).strip()
                                if score_str:
                                    eigenvector_scores[user_name] = float(score_str)
                            except (ValueError, TypeError):
                                pass
                    
                    logger.info(f"✅ 從 {latest_file.name} 載入了 {len(eigenvector_scores)} 個用戶的 Eigenvector 分數")
                    
                except Exception as e:
                    logger.warning(f"⚠️  無法讀取 Eigenvector 檔案: {e}")
                    import traceback
                    logger.debug(traceback.format_exc())
        except Exception as e:
            logger.warning(f"⚠️  載入 Eigenvector 分數失敗: {e}")
        
        return eigenvector_scores
    
    def _load_eigenvector_scores(self, user_stats: Dict, target: Optional[str] = None):
        """
        從 Eigenvector 結果檔案中載入中心性分數和情感標籤
        
        Excel 檔案結構：
        - Sheet 0: 說明
        - Sheet 1: 全台跨立委討論的核心用戶排行榜（Top 1000）
        
        欄位包含：
        - 用戶名稱（可能是「用戶」或「user_name」等）
        - Eigenvector Centrality（可能是「Eigenvector Centrality」或「中心性」等）
        - 情感標籤（可能是「情感標籤」或「sentiment」等）
        """
        try:
            # 查找 Eigenvector 結果檔案（正確路徑）
            eigenvector_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "eigenvector"
            if not eigenvector_dir.exists():
                logger.warning(f"⚠️  Eigenvector 目錄不存在：{eigenvector_dir}")
                return
            
            # 查找最新的結果檔案
            excel_files = list(eigenvector_dir.glob("youtube_eigenvector_results*.xlsx"))
            if not excel_files:
                logger.warning(f"⚠️  找不到 Eigenvector 結果檔案：{eigenvector_dir}")
                return
            
            latest_file = max(excel_files, key=lambda p: p.stat().st_mtime)
            logger.info(f"📂 讀取 Eigenvector 結果檔案：{latest_file.name}")
            
            if PANDAS_AVAILABLE:
                try:
                    # 讀取 Excel 檔案
                    # Sheet 0: 說明
                    # Sheet 1: 全台跨立委討論的核心用戶排行榜（Top 1000）
                    # Sheet 2: 每位立委的核心用戶（Top 20）
                    # 我們需要讀取 Sheet 1（全台核心用戶）
                    try:
                        df = pd.read_excel(latest_file, sheet_name=1)  # Sheet 1 是數據
                    except:
                        # 如果 Sheet 1 不存在，嘗試 Sheet 0（可能是舊格式）
                        df = pd.read_excel(latest_file, sheet_name=0)
                    
                    logger.debug(f"Excel 欄位：{list(df.columns)}")
                    
                    # 查找對應的列名（優先使用標準欄位名稱，然後才用模糊匹配）
                    user_col = None
                    eigenvector_col = None
                    sentiment_col = None
                    
                    # 優先查找標準欄位名稱（根據 yt_eigenvector.py 的輸出格式）
                    if "user_id" in df.columns:
                        user_col = "user_id"
                    elif "用戶" in df.columns or "用戶名稱" in df.columns:
                        user_col = "用戶" if "用戶" in df.columns else "用戶名稱"
                    
                    if "eigenvector_score" in df.columns:
                        eigenvector_col = "eigenvector_score"
                    elif "Eigenvector Centrality" in df.columns:
                        eigenvector_col = "Eigenvector Centrality"
                    
                    if "pos_neg" in df.columns:
                        sentiment_col = "pos_neg"
                    elif "情感標籤" in df.columns:
                        sentiment_col = "情感標籤"
                    
                    # 如果標準欄位不存在，使用模糊匹配
                    if not user_col:
                        for col in df.columns:
                            col_str = str(col).lower()
                            if "用戶" in str(col) or "user" in col_str or "名稱" in str(col) or "id" in col_str:
                                user_col = col
                                break
                    
                    if not eigenvector_col:
                        for col in df.columns:
                            col_str = str(col).lower()
                            if "eigenvector" in col_str or "中心性" in str(col) or "centrality" in col_str:
                                eigenvector_col = col
                                break
                    
                    if not sentiment_col:
                        for col in df.columns:
                            col_str = str(col).lower()
                            if "情感" in str(col) or "sentiment" in col_str or "pos_neg" in col_str or "標籤" in str(col):
                                sentiment_col = col
                                break
                    
                    if not user_col:
                        logger.warning(f"⚠️  找不到用戶名稱欄位，可用欄位：{list(df.columns)}")
                        return
                    
                    logger.info(f"📋 使用欄位：用戶={user_col}, Eigenvector={eigenvector_col}, 情感標籤={sentiment_col}")
                    
                    loaded_count = 0
                    sentiment_loaded_count = 0
                    
                    for _, row in df.iterrows():
                        user_name = str(row[user_col]).strip()
                        if not user_name or user_name == "nan" or user_name.startswith("【"):
                            # 跳過說明行
                            continue
                        
                        # 載入 Eigenvector 分數
                        if eigenvector_col and user_name in user_stats:
                            eigenvector_score = row.get(eigenvector_col)
                            if pd.notna(eigenvector_score):
                                try:
                                    # 處理格式化字串（如 "0.001234"）
                                    score_str = str(eigenvector_score).strip()
                                    if score_str:
                                        user_stats[user_name]["eigenvector"] = float(score_str)
                                        loaded_count += 1
                                except (ValueError, TypeError):
                                    pass
                        
                        # 🔥 載入情感標籤（優先使用 Excel 中的，因為它已經過判斷）
                        if sentiment_col and user_name in user_stats:
                            sentiment = str(row.get(sentiment_col, "")).strip().upper()
                            # 處理可能的變體（如 "未知"、"POSITIVE"、"NEGATIVE"、"NEUTRAL"）
                            if sentiment in ["POSITIVE", "NEGATIVE", "NEUTRAL"]:
                                # Excel 中的情感標籤優先（因為已經過判斷）
                                user_stats[user_name]["sentiment_label"] = sentiment
                                sentiment_loaded_count += 1
                            elif sentiment and sentiment != "未知" and sentiment != "NAN":
                                # 嘗試轉換其他格式
                                if "正面" in sentiment or "positive" in sentiment.lower():
                                    user_stats[user_name]["sentiment_label"] = "POSITIVE"
                                    sentiment_loaded_count += 1
                                elif "負面" in sentiment or "negative" in sentiment.lower():
                                    user_stats[user_name]["sentiment_label"] = "NEGATIVE"
                                    sentiment_loaded_count += 1
                    
                    logger.info(f"✅ 從 {latest_file.name} 載入了 {loaded_count} 個 Eigenvector 分數")
                    if sentiment_loaded_count > 0:
                        logger.info(f"✅ 同時載入了 {sentiment_loaded_count} 個情感標籤（從 Excel）")
                    
                except Exception as e:
                    logger.warning(f"⚠️  無法讀取 Eigenvector 檔案: {e}")
                    import traceback
                    logger.debug(traceback.format_exc())
        except Exception as e:
            logger.warning(f"⚠️  載入 Eigenvector 分數失敗（非關鍵）: {e}")
    
    def export_for_human_review(
        self, 
        data: List[Dict[str, Any]], 
        target: str,
        format: str = "json"
    ) -> str:
        """
        產生檔案供人工校對
        
        Args:
            data: 用戶資料列表
            target: 目標名稱（用於檔名）
            format: 輸出格式（json, csv, excel）
        
        Returns:
            輸出檔案路徑
        """
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_target = target.replace(" ", "_").replace("/", "_")
        
        if format == "json":
            file_path = OUTPUT_DIR / f"human_audit_{safe_target}_{timestamp}.json"
            with open(file_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            logger.info(f"✅ JSON 審核檔案已產生：{file_path}")
        
        elif format == "csv":
            file_path = OUTPUT_DIR / f"human_audit_{safe_target}_{timestamp}.csv"
            with open(file_path, 'w', newline='', encoding='utf-8-sig') as f:
                if not data:
                    return str(file_path)
                
                writer = csv.DictWriter(f, fieldnames=[
                    "user_name", "comment_count", "eigenvector", "current_ai_label", 
                    "audit_reason", "current_message_type", "proactive_history", 
                    "reply_history", "current_message", "current_emotion"
                ])
                writer.writeheader()
                
                for item in data:
                    writer.writerow({
                        "user_name": item.get("user_name", ""),
                        "comment_count": item.get("comment_count", 0),
                        "eigenvector": item.get("eigenvector", ""),
                        "current_ai_label": item.get("current_ai_label", ""),
                        "audit_reason": item.get("audit_reason", ""),  # 🔥 緊跟在 current_ai_label 後面
                        "current_message_type": item.get("current_message_type", ""),  # 🔥 v4：PROACTIVE 或 REACTIVE
                        "proactive_history": item.get("proactive_history", ""),  # 🔥 v4：主動留言歷史
                        "reply_history": item.get("reply_history", ""),  # 🔥 v4：回覆互動歷史
                        "current_message": item.get("current_message", ""),
                        "current_emotion": item.get("current_emotion", "")
                    })
            logger.info(f"✅ CSV 審核檔案已產生：{file_path}")
        
        elif format == "excel" and PANDAS_AVAILABLE:
            file_path = OUTPUT_DIR / f"human_audit_{safe_target}_{timestamp}.xlsx"
            df = pd.DataFrame(data)
            df.to_excel(file_path, index=False, engine='openpyxl')
            logger.info(f"✅ Excel 審核檔案已產生：{file_path}")
        else:
            raise ValueError(f"不支援的格式：{format}，或 pandas 未安裝")
        
        logger.info(f"\n📋 請打開檔案，檢查並修正以下欄位：")
        logger.info(f"   - current_ai_label: 已預填之前判斷好的情感標籤，請確認或修正為 POSITIVE / NEGATIVE / UNKNOWN")
        logger.info(f"   - audit_reason: 為什麼判斷這個（可選，僅在修正時填寫）")
        logger.info(f"\n💡 提示：如果 current_ai_label 已預填且正確，可以保留不變；如果錯誤，請直接修改 current_ai_label。")
        logger.info(f"\n完成後，執行以下命令進行 RAG 訓練：")
        logger.info(f"   python user_impact_audit.py")
        
        return str(file_path)
    
    def _normalize_csv_row(self, row: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """
        🔥 v11.0：簡化CSV欄位映射，移除舊格式相容代碼

        只支援當前使用的格式：sentiment_rerun_*.csv

        Args:
            row: CSV 原始行資料

        Returns:
            標準化的資料字典
        """
        normalized = {}

        # 用戶名稱
        normalized["user_name"] = row.get("用戶名稱", "").strip()

        # 當前留言
        normalized["current_message"] = row.get("留言內容", "").strip()

        # 回覆互動背景
        normalized["reply_history"] = row.get("上下文", "").strip()

        # 主動留言歷史（設為空）
        normalized["proactive_history"] = ""

        # 正確標籤
        normalized["correct_label"] = (row.get("人工修正後情感標籤", "") or
            row.get("ground_truth", "")).strip().upper()
        
        # 留言類型（如果沒有，根據 reply_history 自動判斷）
        normalized["message_type"] = (
            row.get("留言類型", "") or 
            row.get("message_type", "")
        ).strip()
        if not normalized["message_type"]:
            # 根據 reply_history 自動判斷
            normalized["message_type"] = "REACTIVE" if normalized["reply_history"] else "PROACTIVE"
        
        # 原因（支援多種欄位名稱）
        normalized["audit_reason"] = (
            row.get("原因", "") or 
            row.get("AI判斷原因", "") or
            row.get("audit_reason", "") or
            row.get("reason", "")
        ).strip()
        
        # 如果沒有必要欄位，返回 None
        if not normalized["current_message"] or not normalized["correct_label"]:
            return None
        
        return normalized
    
    def run_rag_training(
        self,
        audit_file_path: str,
        target: Optional[str] = None,
        positive_party: str = "國民黨",
        negative_party: str = "民進黨",
        rag_size_limit: Optional[int] = None,
        rag_collection_suffix: str = "",
        training_data_override: Optional[List[Dict[str, Any]]] = None
    ):
        """
        讀取人工確認後的檔案，與 AI v3 邏輯進行比對
        若 AI 判斷錯，自動寫入 RAG
        
        支援兩種模式：
        1. 單一檔案：指定 CSV/JSON/XLSX 檔案路徑
        2. 目錄掃描：指定目錄路徑，自動掃描所有 CSV 檔案
        
        Args:
            audit_file_path: 人工審核檔案路徑或目錄路徑
            target: 目標名稱（可選，如果不指定則使用預設值）
            positive_party: 正面政黨
            negative_party: 負面政黨
            rag_size_limit: RAG 資料數量限制（None 表示不限制，用於建立不同規模的 RAG）
            rag_collection_suffix: RAG collection 名稱後綴（例如：_200, _600, _1000, _all，用於區分不同規模）
        """
        logger.info(f"🧠 開始執行 AI 校對與 RAG 自動訓練...")

        # 🔥 v10.0：支援直接傳入訓練數據（用於難題專門訓練）
        if training_data_override is not None:
            logger.info(f"📂 使用自定義訓練數據：{len(training_data_override)} 筆")
            all_audited_data = training_data_override
            # 跳過文件讀取，直接進入數據處理
        else:
            # 解析路徑
            input_path = Path(audit_file_path)
        if not input_path.is_absolute():
            # 如果路徑已經包含 backend/analytics/outputs，直接使用
            if "backend" in str(input_path) or "outputs" in str(input_path):
                # 嘗試從專案根目錄解析
                input_path = PROJECT_ROOT / input_path
            else:
                # 否則從 OUTPUT_DIR 解析
                input_path = OUTPUT_DIR / input_path
        
        if not input_path.exists():
            raise FileNotFoundError(f"路徑不存在：{input_path}")
        
        # 🔥 判斷是目錄還是檔案
        csv_files = []
        if input_path.is_dir():
            # 掃描目錄下所有 CSV 檔案
            logger.info(f"📁 掃描目錄：{input_path}")
            csv_files = list(input_path.glob("*.csv"))
            if not csv_files:
                raise FileNotFoundError(f"目錄中沒有找到 CSV 檔案：{input_path}")
            logger.info(f"✅ 找到 {len(csv_files)} 個 CSV 檔案")
        elif input_path.is_file():
            # 單一檔案
            if input_path.suffix == ".csv":
                csv_files = [input_path]
            else:
                # JSON 或 XLSX 檔案，直接處理
                csv_files = []
        
        # 讀取所有 CSV 檔案
        all_audited_data = []
        
        if csv_files:
            # 處理所有 CSV 檔案
            for csv_file in csv_files:
                logger.info(f"📖 讀取檔案：{csv_file.name}")
                with open(csv_file, 'r', encoding='utf-8-sig') as f:
                    reader = csv.DictReader(f)
                    file_data = []
                    for row in reader:
                        # 🔥 統一欄位映射（處理不同格式的 CSV）
                        normalized_row = self._normalize_csv_row(row)
                        if normalized_row:
                            file_data.append(normalized_row)
                    logger.info(f"  ✅ 從 {csv_file.name} 讀取了 {len(file_data)} 筆資料")
                    all_audited_data.extend(file_data)
        else:
            # 處理 JSON 或 XLSX 檔案
            if input_path.suffix == ".json":
                with open(input_path, 'r', encoding='utf-8') as f:
                    all_audited_data = json.load(f)
            elif input_path.suffix == ".xlsx" and PANDAS_AVAILABLE:
                df = pd.read_excel(input_path)
                all_audited_data = df.to_dict('records')
            else:
                raise ValueError(f"不支援的檔案格式：{input_path.suffix}")
        
        logger.info(f"📋 總共讀取了 {len(all_audited_data)} 筆審核資料")

        # 導入 ModelTester（復用 ai_model_benchmark_test.py 的邏輯）
        import sys
        sys.path.insert(0, str(SCRIPT_DIR))
        from ai_model_benchmark_test import ModelTester
        
        # 🔥 創建自定義的 ModelTester，支援指定 RAG collection 名稱
        # 我們需要修改 ModelTester 來支援自定義 collection 名稱
        # 暫時先使用預設的，稍後會修改 ModelTester 來支援
        
        # 🔥 v7.3：根據 rag_collection_suffix 決定 collection 名稱
        # 格式：political_stance_fixes_bge_m3_{size}，其中 size 為 200/600/1000/all
        collection_name = "political_stance_fixes_bge_m3"
        if rag_collection_suffix:
            collection_name = f"political_stance_fixes_bge_m3{rag_collection_suffix}"
        else:
            # 如果沒有後綴，預設為 _all
            collection_name = "political_stance_fixes_bge_m3_all"
        
        # 🔥 v5：不需要指定 target，使用預設值（RAG 存儲不依賴特定立委，所有立委都能檢索）
        # 🔥 v7.3：直接使用 rag_collection_name 參數創建 ModelTester
        # 🔥 傳入 create_if_not_exists=True，允許創建新的 RAG collection
        tester = ModelTester(
            target="徐巧芯",  # 預設值，僅用於提示詞模板，RAG 存儲時不包含 target 欄位
            positive_party=positive_party,
            negative_party=negative_party,
            use_rag=True,  # 🔥 啟用 RAG 功能
            rag_collection_name=collection_name,  # 🔥 v7.3：指定 RAG collection 名稱
            create_if_not_exists=True  # 🔥 允許創建新的 RAG collection（用於建立 RAG）
        )
        
        logger.info(f"✅ 使用 RAG Collection: {collection_name}")
        
        # 🔥 v7.3：驗證 collection 是否正確設置
        if tester.rag_collection is None:
            logger.error(f"❌ RAG collection 設置失敗：{collection_name}")
            # 如果 ModelTester 初始化失敗，嘗試手動創建 collection
            logger.info("🔄 嘗試手動創建 RAG collection...")
            try:
                import chromadb
                from chromadb.utils import embedding_functions
                
                # 🔥 嘗試使用 BGE-M3
                emb_fn = None
                try:
                    from sentence_transformers import SentenceTransformer
                    import os
                    # Path 已在文件開頭導入，無需重複導入
                    
                    # 設置 Hugging Face 環境變數
                    os.environ['HF_HUB_DOWNLOAD_TIMEOUT'] = '300'  # 5分鐘超時
                    
                    # 檢查本地緩存是否存在
                    cache_dir = Path.home() / ".cache" / "huggingface" / "hub"
                    model_cache_path = cache_dir / "models--BAAI--bge-m3"
                    
                    # 如果本地緩存存在，設置離線模式避免遠端檢查
                    if model_cache_path.exists():
                        logger.info(f"✅ 發現本地模型緩存，將使用本地模型（跳過遠端檢查）")
                        os.environ['TRANSFORMERS_OFFLINE'] = '1'
                    else:
                        logger.info(f"📥 未找到本地模型緩存，將從 Hugging Face 下載")
                        os.environ['TRANSFORMERS_OFFLINE'] = '0'
                    
                    model_name = "BAAI/bge-m3"
                    logger.info(f"📥 正在載入模型 {model_name}...")
                    embedding_model = SentenceTransformer(model_name)
                    
                    # 恢復離線模式設置
                    if 'TRANSFORMERS_OFFLINE' in os.environ:
                        del os.environ['TRANSFORMERS_OFFLINE']
                    
                    # 🔥 創建包裝類，讓它符合 ChromaDB 的接口
                    # 使用 __getattr__ 來同時支持 name 作為屬性和方法
                    class BGE_M3_EmbeddingFunction:
                        def __init__(self, model):
                            self.model = model
                            self._name = "BAAI/bge-m3"  # 存儲名稱
                        
                        def __getattr__(self, name):
                            """動態屬性訪問，支持 name 作為屬性和方法"""
                            if name == "name":
                                # 返回一個可調用的對象，同時也可以作為屬性訪問
                                class NameCallable:
                                    def __init__(self, value):
                                        self.value = value
                                    
                                    def __call__(self):
                                        return self.value
                                    
                                    def __str__(self):
                                        return self.value
                                    
                                    def __eq__(self, other):
                                        return str(self) == str(other)
                                
                                return NameCallable(self._name)
                            raise AttributeError(f"'{self.__class__.__name__}' object has no attribute '{name}'")
                        
                        def __call__(self, input):
                            """
                            ChromaDB 0.4.16+ 接口：參數名必須為 'input'
                            注意：在函數作用域內，參數名 'input' 會覆蓋內建的 input() 函數，這是允許的
                            """
                            # ChromaDB 可能會傳入單個字符串或列表
                            if isinstance(input, str):
                                input = [input]
                            embeddings = self.model.encode(
                                input, 
                                normalize_embeddings=True,
                                show_progress_bar=False
                            )
                            return embeddings.tolist() if hasattr(embeddings, 'tolist') else embeddings
                        
                        def embed_query(self, input):
                            """
                            ChromaDB 查詢接口：用於查詢時的 embedding
                            參數名必須為 'input' 以匹配 ChromaDB 的調用方式
                            """
                            # 處理單個字符串或列表
                            if isinstance(input, str):
                                input = [input]
                            embeddings = self.model.encode(
                                input,
                                normalize_embeddings=True,
                                show_progress_bar=False
                            )
                            return embeddings.tolist() if hasattr(embeddings, 'tolist') else embeddings
                    
                    emb_fn = BGE_M3_EmbeddingFunction(embedding_model)
                    logger.info(f"✅ 使用 BGE-M3 Embedding 系統")
                except ImportError:
                    logger.warning("⚠️ sentence-transformers 未安裝，使用預設 MiniLM-L12-v2")
                    emb_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
                        model_name="paraphrase-multilingual-MiniLM-L12-v2"
                    )
                except Exception as e:
                    logger.warning(f"⚠️ BGE-M3 載入失敗，回退至 MiniLM-L12-v2: {e}")
                    emb_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
                        model_name="paraphrase-multilingual-MiniLM-L12-v2"
                    )
                
                # 🔥 v12.6：為每個RAG規模建立獨立資料庫目錄
                # PROJECT_ROOT 已經是專案根目錄，所以直接使用 backend/rag_memory
                rag_base_path = PROJECT_ROOT / "backend" / "rag_memory"
                logger.debug(f"🔍 RAG 基礎路徑: {rag_base_path}")

                # 創建新的 collection（使用後綴）
                # 格式：political_stance_fixes_bge_m3_{size}，其中 size 為 200/600/1000/all
                if rag_collection_suffix:
                    collection_name = f"political_stance_fixes_bge_m3{rag_collection_suffix}"
                else:
                    collection_name = "political_stance_fixes_bge_m3_all"

                # 🔥 v9.10：檢查是否使用 BGE-M3（現在預設都使用 BGE-M3）
                if "bge-m3" in str(type(emb_fn)).lower() or hasattr(emb_fn, '_name'):
                    logger.info(f"💡 使用 BGE-M3，collection 名稱: {collection_name}")

                # 根據collection名稱決定路徑 - 每個collection都使用獨立目錄
                    rag_path = rag_base_path / collection_name
                    rag_path.mkdir(parents=True, exist_ok=True)
                    logger.info(f"📁 RAG 使用獨立資料夾: {collection_name}")

                # 創建 ChromaDB 客戶端
                client = chromadb.PersistentClient(path=str(rag_path))
                
                # 🔥 如果 collection 已存在，直接使用；否則創建新的
                try:
                    existing_collection = client.get_collection(name=collection_name)
                    logger.info(f"✅ Collection {collection_name} 已存在，將使用現有 collection")
                    custom_collection = existing_collection
                except Exception:
                    # Collection 不存在，創建新的
                    logger.info(f"📝 Collection {collection_name} 不存在，將創建新 collection")
                    try:
                        custom_collection = client.create_collection(
                            name=collection_name,
                            embedding_function=emb_fn
                        )
                    except Exception as e:
                        # 如果創建失敗，嘗試使用 get_or_create_collection
                        logger.warning(f"⚠️ 創建 collection 失敗: {e}，嘗試使用 get_or_create_collection")
                custom_collection = client.get_or_create_collection(
                    name=collection_name,
                    embedding_function=emb_fn
                )
                
                # 替換 tester 的 rag_collection
                tester.rag_collection = custom_collection
                tester.use_rag = True  # 🔥 確保 RAG 功能啟用
                logger.info(f"✅ 使用自定義 RAG collection: {collection_name}")
                
                # 🔥 驗證 collection 是否正確設置
                if tester.rag_collection is None:
                    logger.error(f"❌ RAG collection 設置失敗：{collection_name}")
                else:
                    # 嘗試獲取 collection 的數據量
                    try:
                        test_data = tester.rag_collection.get(limit=1)
                        logger.info(f"📊 Collection {collection_name} 當前數據量：{len(test_data.get('ids', []))} 筆")
                    except Exception as e:
                        logger.warning(f"⚠️ 無法獲取 collection 數據量：{e}")
            except Exception as e:
                logger.warning(f"⚠️ 創建自定義 RAG collection 失敗: {e}，使用預設 collection")
        
        # 🔥 v9.9：批次處理優化 - 先批量脫水，再批量存入RAG
        logger.info("🚀 開始批次 AI 脫水處理...")

        # 準備數據進行批次處理
        valid_entries = []
        skipped_unknown = 0
        skipped_empty = 0
        skipped_duplicate = 0

        # 🔥 用於追蹤已處理的留言內容（去重）
        seen_messages = set()

        # 第一階段：數據預處理和過濾
        for entry in all_audited_data:
            # 統一數據提取邏輯 - 使用標準化的欄位名稱
            ground_truth = entry.get("correct_label", "").strip().upper()
            current_message = entry.get("current_message", "").strip()
            reply_history = entry.get("reply_history", "").strip()
            proactive_history = entry.get("proactive_history", "").strip()
            message_type = entry.get("message_type", "").strip()
            audit_reason = entry.get("audit_reason", "").strip()

            # 🔥 過濾條件 1：空內容
            if not current_message:
                skipped_empty += 1
                continue

            # 🔥 過濾條件 2：標籤必須是 POSITIVE 或 NEGATIVE
            if ground_truth not in ["POSITIVE", "NEGATIVE"]:
                skipped_unknown += 1
                continue

            # 數據清理
            import re
            cleaned_message = re.sub(r'[，。！？、\n\t\r]+', ' ', current_message)
            cleaned_message = re.sub(r'\s+', ' ', cleaned_message).strip()
            message_length = len(cleaned_message)

            # 🔥 過濾條件 3：清理後仍為空
            if not cleaned_message:
                skipped_empty += 1
                continue

            # 🔥 過濾條件 4：留言長度過短（少於 5 個字符）
            if message_length < 5:
                skipped_unknown += 1
                continue

            # 🔥 過濾條件 5：重複的留言內容（基於清理後的內容）
            # 使用留言內容的 hash 來判斷重複
            import hashlib
            message_hash = hashlib.md5(cleaned_message.encode('utf-8')).hexdigest()
            if message_hash in seen_messages:
                skipped_duplicate += 1
                continue
            
            # 記錄已處理的留言
            seen_messages.add(message_hash)

            # 保存處理後的數據
            valid_entries.append({
                'entry': entry,
                'ground_truth': ground_truth,
                'current_message': cleaned_message,
                'reply_history': reply_history,
                'proactive_history': proactive_history,
                'message_type': message_type,
                'audit_reason': audit_reason,
                'message_length': message_length,
                'message_hash': message_hash  # 保存 hash 供後續使用
            })

        logger.info(f"📊 數據預處理完成：{len(valid_entries)} 條有效數據")
        logger.info(f"   - 跳過空內容：{skipped_empty} 條")
        logger.info(f"   - 跳過無效標籤：{skipped_unknown} 條")
        logger.info(f"   - 跳過重複內容：{skipped_duplicate} 條")

        # 第二階段：批次 AI 脫水（帶緩存機制）
        dehydrated_messages = []

        if valid_entries:
            batch_messages = [item['current_message'] for item in valid_entries]
            batch_labels = [item['ground_truth'] for item in valid_entries]
            batch_reply_histories = [item['reply_history'] for item in valid_entries]

            # 🔥 添加脫水結果緩存機制，避免重複脫水
            import json
            import os
            import hashlib

            # 🔥 計算數據 hash（用於緩存驗證）
            # 基於 batch_messages 的內容計算 hash
            data_content = json.dumps(batch_messages, sort_keys=True, ensure_ascii=False)
            data_hash = hashlib.md5(data_content.encode('utf-8')).hexdigest()
            
            # 🔥 使用固定的緩存文件名（已存在的緩存文件）
            cache_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "cache"
            cache_dir.mkdir(parents=True, exist_ok=True)
            cache_file = cache_dir / "dehydrated_cache_45836f7dcf9647ba49333de9ae7852e7.json"

            # 檢查是否存在緩存的脫水結果
            if os.path.exists(cache_file):
                try:
                    logger.info(f"📖 讀取緩存文件: {cache_file.name}")
                    with open(cache_file, 'r', encoding='utf-8') as f:
                        cache_data = json.load(f)
                    
                    cached_messages = cache_data.get('dehydrated_messages', [])
                    cached_count = cache_data.get('message_count', 0)
                    
                    logger.info(f"📊 緩存文件資訊: message_count={cached_count}, dehydrated_count={len(cached_messages)}")
                    logger.info(f"📊 當前請求資訊: message_count={len(batch_messages)}")
                    
                    # 🔥 從緩存讀取所有脫水結果（不管數量是否完全匹配，只要緩存有數據就使用）
                    if len(cached_messages) > 0:
                        dehydrated_messages = cached_messages
                            logger.info(f"✅ 從緩存加載脫水結果，獲得 {len(dehydrated_messages)} 條脫水結果")
                        logger.info(f"💡 將根據 rag_size_limit={rag_size_limit} 從緩存中隨機選取指定數量")
                        else:
                        logger.warning(f"⚠️ 緩存文件為空，將重新脫水")
                            dehydrated_messages = []
                except Exception as e:
                    logger.warning(f"⚠️ 讀取緩存失敗: {e}，將重新脫水")
                    import traceback
                    logger.debug(traceback.format_exc())
                    dehydrated_messages = []
            else:
                logger.warning(f"⚠️ 緩存文件不存在: {cache_file.name}，將重新脫水")
                    dehydrated_messages = []

            # 如果沒有緩存或緩存無效，進行脫水
            if not dehydrated_messages:
                logger.info(f"🔄 開始批次脫水 {len(batch_messages)} 條留言...")
                dehydrated_messages = self._batch_extract_political_core(tester, batch_messages, batch_labels, batch_reply_histories, batch_size=10)
                logger.info(f"✅ 批次脫水完成，獲得 {len(dehydrated_messages)} 條脫水結果")

                # 保存脫水結果到緩存
                if len(dehydrated_messages) == len(batch_messages):
                    try:
                        cache_data = {
                            'data_hash': data_hash,
                            'dehydrated_messages': dehydrated_messages,
                            'timestamp': str(datetime.now()),
                            'message_count': len(batch_messages)
                        }
                        with open(cache_file, 'w', encoding='utf-8') as f:
                            json.dump(cache_data, f, ensure_ascii=False, indent=2)
                        logger.info(f"💾 脫水結果已保存到緩存: {cache_file}")
                    except Exception as e:
                        logger.warning(f"⚠️ 保存脫水緩存失敗: {e}")
                else:
                    logger.warning(f"⚠️ 脫水結果數量不匹配 ({len(dehydrated_messages)}/{len(batch_messages)})，不保存緩存")

            # 🔥 v9.9：優化選取邏輯 - 先脫水所有資料，再隨機選取指定數量的RAG資料
            # 🔥 如果從緩存讀取，需要確保 valid_entries 和 dehydrated_messages 數量匹配
            # 如果數量不匹配，只使用前 min(len(valid_entries), len(dehydrated_messages)) 條
            if len(valid_entries) != len(dehydrated_messages):
                min_count = min(len(valid_entries), len(dehydrated_messages))
                logger.warning(f"⚠️ valid_entries ({len(valid_entries)}) 與 dehydrated_messages ({len(dehydrated_messages)}) 數量不匹配，將只使用前 {min_count} 條")
                valid_entries = valid_entries[:min_count]
                dehydrated_messages = dehydrated_messages[:min_count]
            
            # 🔥 根據 rag_size_limit 從緩存中隨機選取指定數量
            if (rag_size_limit is not None and rag_size_limit > 0 and
                len(valid_entries) == len(dehydrated_messages) and
                len(valid_entries) > rag_size_limit):
                logger.info(f"📊 從緩存中的 {len(valid_entries)} 筆資料中隨機選取 {rag_size_limit} 筆用於 RAG")

                # 將脫水結果與原始數據配對
                paired_data = list(zip(valid_entries, dehydrated_messages))

                # 🔥 v12.5：平衡抽樣 - 確保 POSITIVE/NEGATIVE 比例接近1:1，避免標籤偏置
                import random
                random.seed(42)  # 確保可重現的隨機選取

                # 分離 POSITIVE 和 NEGATIVE 資料
                positive_paired = [(entry, msg) for entry, msg in paired_data if entry.get('ground_truth') == 'POSITIVE']
                negative_paired = [(entry, msg) for entry, msg in paired_data if entry.get('ground_truth') == 'NEGATIVE']

                logger.info(f"📊 平衡抽樣統計: POSITIVE {len(positive_paired)} 筆, NEGATIVE {len(negative_paired)} 筆")

                # 調試：檢查前幾個entry的ground_truth值
                if paired_data:
                    sample_entry = paired_data[0][0]
                    logger.info(f"🔍 樣本entry欄位: {list(sample_entry.keys())}")
                    logger.info(f"🔍 樣本ground_truth: '{sample_entry.get('ground_truth', 'NOT_FOUND')}'")
                    logger.info(f"🔍 樣本correct_label: '{sample_entry.get('correct_label', 'NOT_FOUND')}'")

                    # 檢查所有可能的ground_truth值
                    all_ground_truth = [entry.get('ground_truth', '') for entry, msg in paired_data[:10]]
                    logger.info(f"🔍 前10個ground_truth值: {all_ground_truth}")

                    unique_values = set(entry.get('ground_truth', '') for entry, msg in paired_data)
                    logger.info(f"🔍 所有唯一的ground_truth值: {unique_values}")

                # 計算每個類別應選取的數量（強制平衡）
                target_per_class = rag_size_limit // 2

                # 確保至少選取一些資料（如果某個類別為空，則全選另一個類別）
                if not positive_paired and not negative_paired:
                    selected_paired = []
                elif not positive_paired:
                    selected_negative = random.sample(negative_paired, min(rag_size_limit, len(negative_paired)))
                    selected_paired = selected_negative
                elif not negative_paired:
                    selected_positive = random.sample(positive_paired, min(rag_size_limit, len(positive_paired)))
                    selected_paired = selected_positive
                else:
                    # 兩類都有資料，平衡分配
                    pos_count = min(target_per_class, len(positive_paired))
                    neg_count = min(target_per_class, len(negative_paired))

                    # 如果還有剩餘名額，分配給資料較多的類別
                    remaining = rag_size_limit - (pos_count + neg_count)
                    if remaining > 0:
                        if len(positive_paired) > pos_count:
                            pos_count = min(pos_count + remaining, len(positive_paired))
                        elif len(negative_paired) > neg_count:
                            neg_count = min(neg_count + remaining, len(negative_paired))

                    # 隨機選取各類別資料
                    selected_positive = random.sample(positive_paired, pos_count)
                    selected_negative = random.sample(negative_paired, neg_count)
                    selected_paired = selected_positive + selected_negative

                logger.info(f"✅ 平衡抽樣結果: POSITIVE {len([p for p in selected_paired if p[0].get('ground_truth') == 'POSITIVE'])} 筆, NEGATIVE {len([p for p in selected_paired if p[0].get('ground_truth') == 'NEGATIVE'])} 筆")

                # 分離回原始格式
                valid_entries = [item[0] for item in selected_paired]
                dehydrated_messages = [item[1] for item in selected_paired]

                logger.info(f"✅ 已從脫水結果中隨機選取 {len(valid_entries)} 筆資料")

        # 第三階段：批次存入 RAG
        total = len(valid_entries)
        errors = 0
        added_to_rag = 0

        if valid_entries and len(dehydrated_messages) == len(valid_entries):
            logger.info("💾 開始批次存入 RAG...")

            for i, (item, dehydrated_message) in enumerate(zip(valid_entries, dehydrated_messages)):
                try:
                    # 準備存入 RAG 的數據
                    ground_truth = item['ground_truth']
                    reply_history = item['reply_history']
                    proactive_history = item['proactive_history']
                    message_type = item['message_type']
                    audit_reason = item['audit_reason']
                    original_message = item['current_message']  # 🔥 原始留言（清理後）

                    reason = f"人工審核確認標籤：{ground_truth}"
                    if audit_reason:
                        reason += f"。原因：{audit_reason}"

                    # 🔥 生產環境優化方案：混合 Document 構造 + 雙重索引儲存
                    # Document = "[原始留言] 特徵:[脫水結果]"
                    # Metadata = {"label": "...", "logic": "脫水特徵", "reason": "..."}
                    tester.save_correction(
                        proactive_history=proactive_history,
                        reply_history=reply_history,
                        current_message=dehydrated_message,  # 向後兼容
                        correct_label=ground_truth,
                        message_type=message_type,
                        reason=reason,
                        original_message=original_message,  # 🔥 原始留言（用於混合 Document）
                        dehydrated_logic=dehydrated_message  # 🔥 脫水後的邏輯特徵
                    )

                    added_to_rag += 1

                    # 每處理100條顯示進度
                    if (i + 1) % 100 == 0 or (i + 1) == len(valid_entries):
                        logger.info(f"📊 RAG 存入進度: {i + 1}/{len(valid_entries)} ({(i + 1)/len(valid_entries)*100:.1f}%)")

                except Exception as e:
                    logger.error(f"❌ 處理用戶 {item['entry'].get('user_name', 'unknown')} 時發生錯誤：{e}")
                    errors += 1

        logger.info(f"✅ 批次 RAG 存入完成")

        # 輸出統計
        logger.info(f"\n{'='*80}")
        logger.info(f"RAG 訓練完成統計")
        logger.info(f"{'='*80}")
        logger.info(f"總處理數：{total}")
        logger.info(f"跳過空內容：{skipped_empty}（不存入 RAG）")
        logger.info(f"跳過無效標籤：{skipped_unknown}（不存入 RAG）")
        logger.info(f"跳過重複內容：{skipped_duplicate}（不存入 RAG）")
        logger.info(f"處理失敗：{errors}")
        logger.info(f"✅ 已將 {added_to_rag} 個人工確認案例存入 RAG")
        logger.info(f"💡 數據清理說明：")
        logger.info(f"   - 自動過濾空內容和重複留言（基於內容 hash）")
        logger.info(f"   - 過濾無效標籤（只保留 POSITIVE/NEGATIVE）")
        logger.info(f"   - 過濾過短留言（少於 5 個字符）")
        logger.info(f"💡 脫水處理說明：")
        logger.info(f"   - 使用增強版 AI 脫水，提取 [對象]|[行為]|[態度]|[語氣]|[動作]")
        logger.info(f"   - 批次處理優化，大幅提升處理效率")
        logger.info(f"   - 支援上下文合併（考慮回覆歷史）")
        logger.info(f"{'='*80}\n")

        if added_to_rag > 0:
            logger.info(f"🎉 RAG 系統已更新！下次 AI 判斷時會自動參考這些案例。")
    
    def _batch_extract_political_core(self, tester, messages: List[str], labels: List[str],
                                     reply_histories: List[str] = None, batch_size: int = 10) -> List[str]:
        """
        🔥 v11.0：上下文合併批次脫水 - 批量提取核心政治特徵，支援回覆上下文

        批量處理多條留言，減少 API 調用次數和網路延遲。
        支援上下文合併：對於附和類留言，會考慮父留言的對象與行為。

        Args:
            tester: ModelTester 實例
            messages: 留言列表
            labels: 對應的標籤列表
            reply_histories: 回覆上下文列表（可選）
            batch_size: 每批處理的數量

        Returns:
            脫水後的特徵列表
        """
        if reply_histories is None:
            reply_histories = [""] * len(messages)
        results = []

        # 分批處理
        for i in range(0, len(messages), batch_size):
            batch_messages = messages[i:i + batch_size]
            batch_labels = labels[i:i + batch_size]

            logger.info(f"🔄 處理批次 {i//10 + 1}/{(len(messages) + 9)//10} ({len(batch_messages)} 條)")

            # 為這批消息創建綜合的脫水請求
            combined_prompt = self._create_batch_dehydration_prompt(batch_messages, batch_labels)

            # 🔥 添加重試機制
            max_retries = 3
            retry_delay = 5  # 秒

            # 🔥 添加外層異常處理，當批次處理完全失敗時切換到單個處理
            batch_success = False

            for attempt in range(max_retries):
                try:
                    # 調用 Ollama API 進行批次脫水
                    import requests
                    import time

                    if attempt > 0:
                        logger.info(f"🔄 第 {attempt + 1} 次重試批次脫水...")
                        time.sleep(retry_delay)

                    url = f"{tester.ollama_base_url}/api/generate"
                    payload = {
                        "model": "qwen2.5:14b",
                        "prompt": combined_prompt,
                        "stream": False,
                        "options": {
                            "temperature": 0,
                            "num_predict": 200,  # 批次處理需要更多tokens
                            "num_ctx": 2048     # 增加上下文長度
                        }
                    }

                    response = requests.post(url, json=payload, timeout=60)  # 增加到60秒
                    if response.status_code == 200:
                        batch_success = True
                        break  # 成功，跳出重試循環

                except (requests.exceptions.Timeout, requests.exceptions.RequestException) as e:
                    if attempt == max_retries - 1:
                        # 最後一次重試也失敗了，記錄失敗並切換到單個處理
                        logger.warning(f"⚠️ 批次脫水完全失敗，切換到單個處理: {e}")
                        batch_success = False
                        break
                    logger.warning(f"⚠️ 批次脫水第 {attempt + 1} 次嘗試失敗: {e}，將重試...")
                    continue

            if batch_success and response.status_code == 200:
                    result = response.json()
                    batch_extracted = self._parse_batch_dehydration_response(result.get("response", ""), len(batch_messages))

                    # 如果解析失敗，使用單個處理作為備用
                    if len(batch_extracted) != len(batch_messages):
                        logger.warning(f"⚠️ 批次解析失敗 ({len(batch_extracted)}/{len(batch_messages)})，切換到單個處理")
                        batch_extracted = []
                        batch_reply_histories = reply_histories[i:i + batch_size]
                        for msg, lbl, reply_hist in zip(batch_messages, batch_labels, batch_reply_histories):
                            extracted = self._extract_political_core(tester, msg, lbl, reply_hist)
                            batch_extracted.append(extracted)

                    results.extend(batch_extracted)
            else:
                # 批次處理失敗，切換到單個處理
                logger.warning(f"⚠️ 批次處理失敗，切換到單個處理")
                batch_reply_histories = reply_histories[i:i + batch_size]
                for msg, lbl, reply_hist in zip(batch_messages, batch_labels, batch_reply_histories):
                    extracted = self._extract_political_core(tester, msg, lbl, reply_hist)
                    results.append(extracted)

        return results

    def _create_batch_dehydration_prompt(self, messages: List[str], labels: List[str]) -> str:
        """
        創建批次脫水請求的 Prompt
        
        🔥 優化：提示詞更清晰，明確說明輸出格式和要求
        """
        prompt = """你是一位政治留言分析專家。請批量分析以下政治留言，提取每條留言的結構化邏輯特徵。

【輸出格式要求】
- 每行對應一條留言的分析結果
- 每行用 | 分隔四個部分：[對象]|[行為]|[態度]|[語氣]
- 嚴禁輸出任何解釋、標點符號、前綴、編號（如1.、2.）、標記或其他文字
- 只輸出特徵值，不要有任何額外說明

【四個部分的定義】
1. 對象：政治人物/政黨名稱
   - 範例：徐巧芯、國民黨、民進黨、賴清德、朱立倫、趙少康
   - 如果沒有明確對象，填寫「無對象」或「政治」

2. 行為：關鍵行為或特徵詞
   - 範例：薪水小偷、罷免、效率、900、割草、教訓、支持、反對
   - 提取留言中的核心行為或特徵

3. 態度：對該行為的態度
   - 肯定標籤：贊同、支持該行為（如「確實是薪水小偷」）
   - 否定標籤：反對、質疑該行為（如「不是薪水小偷」）
   - 質疑標籤：對該行為表示懷疑（如「真的是這樣嗎？」）

4. 語氣：表達方式
   - 直白：直接表達（如「徐巧芯是薪水小偷」）
   - 反諷：諷刺意味（如「這波罷免真的很科學」）
   - 懷疑：質疑口吻（如「誰說徐巧芯是薪水小偷？」）
   - 諷刺：帶有諷刺意味
   - 附和：附和他人（如「+1」、「確實」）

【範例輸出格式】
徐巧芯|薪水小偷|肯定標籤|直白
民進黨|效率|肯定標籤|直白
罷免|科學|否定標籤|反諷
無對象|罷免|肯定標籤|直白

【留言列表】
"""

        for i, (msg, label) in enumerate(zip(messages, labels), 1):
            # 截斷過長的留言（保留前150字符，確保關鍵信息不丟失）
            truncated_msg = msg[:150] + "..." if len(msg) > 150 else msg
            prompt += f"{i}. {truncated_msg}\n"

        prompt += "\n【重要提醒】\n"
        prompt += "請按照留言順序，每行只輸出四個特徵值，用 | 分隔。\n"
        prompt += "不要包含任何編號、標記、句點或其他符號。\n"
        prompt += "每行格式：對象|行為|態度|語氣\n"
        prompt += "\n開始分析："
        return prompt

    def _parse_batch_dehydration_response(self, response_text: str, expected_count: int) -> List[str]:
        """解析批次邏輯特徵萃取回應"""
        import re

        # 清理回應
        response_text = response_text.strip()

        # 按行分割
        lines = response_text.split('\n')
        results = []

        for line in lines:
            line = line.strip()
            if not line:
                continue

            # 移除可能的行號前綴（如 "1. "）
            line = re.sub(r'^\d+\.\s*', '', line)

            # 分割邏輯特徵（用 | 分隔）
            parts = line.split('|')
            if len(parts) >= 4:
                # 正確的四個邏輯特徵
                result = '|'.join([p.strip() for p in parts[:4]])
                results.append(result)
            elif len(parts) >= 2:
                # 如果特徵數量不完整，補上預設值
                if len(parts) == 2:
                    # 只有對象和行為，補上態度(中性)和語氣(直白)
                    result = f"{parts[0].strip()}|{parts[1].strip()}|中性態度|直白"
                elif len(parts) == 3:
                    # 只有三個特徵，補上語氣(直白)
                    result = f"{parts[0].strip()}|{parts[1].strip()}|{parts[2].strip()}|直白"
                results.append(result)

        # 確保返回正確數量的結果
        while len(results) < expected_count:
            results.append("政治|未知|中性態度|直白")  # 補全缺失的結果

        return results[:expected_count]  # 不超過預期數量

    def _extract_political_core(self, tester, message: str, label: str, reply_history: str = "") -> str:
        """
        🔥 v11.0：上下文合併脫水 - 實現上下文合併的邏輯特徵萃取

        將長留言轉換為結構化邏輯特徵，同時考慮回覆上下文：
        - 如果是附和類留言（如+1、確實），會繼承父留言的對象與行為
        - 捕捉意圖而非表面關鍵詞

        格式：[對象]|[行為]|[態度]|[語氣]

        對象：政治人物/政黨名稱（如：徐巧芯、國民黨）
        行為：關鍵行為或特徵詞（如：薪水小偷、罷免、效率）
        態度：贊同/反對該標籤（如：肯定標籤、否定標籤）
        語氣：直白/反諷/質疑/附和（如：直接、諷刺、懷疑、附和）

        例如：
        - 「徐巧芯是薪水小偷」 -> 「徐巧芯|薪水小偷|肯定標籤|直白」
        - 「+1」（回覆上述） -> 「徐巧芯|薪水小偷|肯定標籤|附和」
        - 「誰說徐巧芯是薪水小偷？」 -> 「徐巧芯|薪水小偷|否定標籤|質疑」
        - 「這波罷免真的很科學」（反諷） -> 「罷免|科學|否定標籤|反諷」

        優勢：能區分「攻擊標籤」vs「質疑標籤」，處理附和邏輯，避免向量空間重疊問題。

        Args:
            tester: ModelTester 實例（用於調用 Ollama）
            message: 原始留言
            label: 標籤（POSITIVE/NEGATIVE）
            reply_history: 回覆上下文（父留言）

        Returns:
            邏輯特徵字串（格式：[對象]|[行為]|[態度]|[語氣]）
        """
        try:
            # 🔥 v11.0：上下文合併脫水 Prompt - 同時考慮當前留言與回覆上下文
            context_info = ""
            if reply_history:
                context_info = f"""

回覆上下文（父留言）：
{reply_history}

注意：如果當前留言是附和類表達（如+1、確實、沒錯、支持），請分析父留言的對象與行為，然後將當前留言標記為「附和」語氣。"""

            prompt = f"""你是一位政治留言分析專家。請分析以下政治留言，提取結構化邏輯特徵。

【輸出格式要求】
- 用 | 分隔五個部分：[對象]|[行為]|[態度]|[語氣]|[動作]
- 嚴禁輸出任何解釋、標點符號、前綴或其他文字
- 只輸出特徵值，格式：對象|行為|態度|語氣|動作

【五個部分的定義】
1. 對象：政治人物/政黨名稱
   - 範例：徐巧芯、國民黨、民進黨、賴清德、朱立倫、趙少康
   - 如果沒有明確對象，填寫「無對象」或「政治」

2. 行為：關鍵行為或特徵詞
   - 範例：薪水小偷、罷免、效率、900、割草、教訓、支持、反對、連署、捐款

3. 態度：對該行為的態度
   - 攻擊友軍：攻擊藍營成員（如「徐巧芯是薪水小偷」）
   - 攻擊敵軍：攻擊綠營成員（如「民進黨很爛」）
   - 質疑標籤：質疑該行為（如「真的是這樣嗎？」）

4. 語氣：表達方式
   - 直白：直接表達（如「徐巧芯是薪水小偷」）
   - 反諷：諷刺意味（如「這波罷免真的很科學」）
   - 懷疑：質疑口吻（如「誰說徐巧芯是薪水小偷？」）
   - 諷刺：帶有諷刺意味
   - 附和：附和他人（如「+1」、「確實」、「沒錯」）

5. 動作：投票動作/行動意圖
   - 範例：投不同意、投同意、簽名連署、捐款、無動作

【範例分析】
- 「徐巧芯是薪水小偷」 -> 「徐巧芯|薪水小偷|攻擊友軍|直白|無動作」
- 「+1」（附和上述攻擊） -> 「徐巧芯|薪水小偷|攻擊友軍|附和|無動作」
- 「投不同意教訓民進黨」 -> 「民進黨|教訓|攻擊敵軍|直白|投不同意」
- 「簽名連署罷免」 -> 「無對象|罷免|攻擊友軍|直白|簽名連署」
- 「這波罷免真的很科學」（反諷） -> 「罷免|科學|攻擊友軍|反諷|無動作」
- 「捐款給反罷免團體」 -> 「反罷免團體|支持|攻擊友軍|直白|捐款」
- 「確實如此」（附和） -> 「同上|同上|同上|附和|無動作」{context_info}

【待分析的留言】
{message}

【重要提醒】
請只輸出五個特徵值，用 | 分隔，格式：對象|行為|態度|語氣|動作
不要包含任何編號、標記、句點或其他文字。"""

            # 調用 Ollama API（使用 Qwen2.5-14B）
            import requests
            import time

            # 🔥 添加重試機制
            max_retries = 3
            retry_delay = 2  # 秒

            for attempt in range(max_retries):
                try:
                    if attempt > 0:
                        logger.debug(f"🔄 第 {attempt + 1} 次重試單個脫水...")
                        time.sleep(retry_delay)

                    url = f"{tester.ollama_base_url}/api/generate"
                    payload = {
                        "model": "qwen2.5:14b",
                        "prompt": prompt,
                        "stream": False,
                        "options": {
                            "temperature": 0,
                            "num_predict": 30,  # 🔥 v9.9：縮短輸出長度，只需要三個關鍵詞
                            "num_ctx": 512
                        }
                    }

                    response = requests.post(url, json=payload, timeout=30)  # 30秒超時
                    if response.status_code == 200:
                        break  # 成功，跳出重試循環

                except (requests.exceptions.Timeout, requests.exceptions.RequestException) as e:
                    if attempt == max_retries - 1:
                        # 最後一次重試也失敗了
                        raise e
                    logger.debug(f"⚠️ 單個脫水第 {attempt + 1} 次嘗試失敗: {e}")
                    continue

            if response.status_code == 200:
                result = response.json()
                extracted = result.get("response", "").strip()

                # 🔥 v9.9：增強清理邏輯，確保輸出格式正確
                import re

                # 移除可能的 markdown 代碼塊和多餘文字
                extracted = re.sub(r'```\w*\n?', '', extracted)
                extracted = re.sub(r'^.*?(?=\w)', '', extracted, flags=re.DOTALL)  # 移除開頭的非字母文字

                # 清理標點和多餘空白
                extracted = re.sub(r'[，。！？、：；""''（）《》〈〉【】\[\]{}()]\n?', ' ', extracted)
                extracted = re.sub(r'\s+', ' ', extracted).strip()

                # 🔥 v12.0：驗證輸出格式（應該是五個邏輯特徵）
                parts = extracted.split('|')
                if len(parts) == 5:
                    # 正確的五個邏輯特徵格式
                    object_part, behavior_part, attitude_part, tone_part, action_part = [p.strip() for p in parts]
                    logger.debug(f"✅ 邏輯特徵萃取成功：{message[:30]}... -> {extracted}")
                    return extracted
                elif len(parts) >= 2:
                    # 如果特徵數量不完整，補上預設值
                    if len(parts) == 2:
                        # 只有對象和行為，補上態度(中性)和語氣(直白)和動作(無動作)
                        extracted = f"{parts[0].strip()}|{parts[1].strip()}|中性態度|直白|無動作"
                    elif len(parts) == 3:
                        # 只有三個特徵，補上語氣(直白)和動作(無動作)
                        extracted = f"{parts[0].strip()}|{parts[1].strip()}|{parts[2].strip()}|直白|無動作"
                    elif len(parts) == 4:
                        # 只有四個特徵，補上動作(無動作)
                        extracted = f"{parts[0].strip()}|{parts[1].strip()}|{parts[2].strip()}|{parts[3].strip()}|無動作"
                    logger.debug(f"⚠️ 邏輯特徵補全：{message[:30]}... -> {extracted}")
                    return extracted
                else:
                    # 格式不正確，使用備用邏輯
                    logger.warning(f"⚠️ 邏輯特徵格式不正確：{extracted}，使用備用邏輯")

                    # 備用邏輯：從原始留言中提取邏輯特徵
                    # 提取政治人物/政黨
                    political_entities = []
                    for entity in ["徐巧芯", "國民黨", "民進黨", "朱立倫", "賴清德", "趙少康"]:
                        if entity in message:
                            political_entities.append(entity)
                            break  # 只取第一個找到的

                    # 根據標籤確定態度
                    if label == "NEGATIVE":
                        attitude = "肯定標籤"  # NEGATIVE表示贊同攻擊標籤
                        behavior = "負面行為"
                    else:
                        attitude = "否定標籤"  # POSITIVE表示反對攻擊標籤
                        behavior = "正面行為"

                    if political_entities:
                        extracted = f"{political_entities[0]}|{behavior}|{attitude}|直白|無動作"
                    else:
                        extracted = f"政治|{behavior}|{attitude}|直白|無動作"

                    logger.debug(f"✅ 邏輯特徵備用：{message[:30]}... -> {extracted}")
                    return extracted
            else:
                logger.warning(f"⚠️ Ollama API 調用失敗，使用原始留言前 50 字")
                return message[:50].strip()
        
        except Exception as e:
            logger.warning(f"⚠️ AI 脫水處理失敗：{e}，使用原始留言前 50 字")
            return message[:50].strip()
    
    def close(self):
        """關閉連接"""
        if self.client:
            self.client.close()
            logger.info("✅ MongoDB 連接已關閉")


def main():
    """主函數（支援建立不同規模的 RAG）"""
    import sys
    
    # 🔥 檢查命令行參數
    rag_sizes = []
    if "--rag-sizes" in sys.argv:
        idx = sys.argv.index("--rag-sizes")
        if idx + 1 < len(sys.argv):
            sizes_str = sys.argv[idx + 1]
            rag_sizes = []
            for s in sizes_str.split(","):
                s = s.strip()
                if s.lower() == "all" or s == "":
                    rag_sizes.append(None)
                elif s.isdigit():
                    rag_sizes.append(int(s))
    
    # 如果沒有指定，建立所有規模（200、600、1000、全部）
    if not rag_sizes:
        rag_sizes = [200, 600, 1000, None]  # None 表示全部
    
    # 固定參數
    audit_file = str(PROJECT_ROOT / "backend" / "analytics" / "outputs" / "training_data")
    positive_party = "國民黨"
    negative_party = "民進黨"
    
    auditor = UserImpactAuditor()
    
    try:
        # 🔥 為每個規模建立 RAG
        for rag_size in rag_sizes:
            if rag_size is None:
                logger.info("\n" + "="*80)
                logger.info("建立 RAG：全部資料（無限制）")
                logger.info("="*80)
                collection_suffix = "_all"  # 全部使用 "_all" 後綴
                size_desc = "全部"
            else:
                logger.info("\n" + "="*80)
                logger.info(f"建立 RAG：{rag_size} 筆")
                logger.info("="*80)
                collection_suffix = f"_{rag_size}"  # 按照數量：_200, _600, _1000
                size_desc = f"{rag_size} 筆"
            
            auditor.run_rag_training(
                audit_file_path=audit_file,
                target=None,
                positive_party=positive_party,
                negative_party=negative_party,
                rag_size_limit=rag_size,
                rag_collection_suffix=collection_suffix
            )
            
            logger.info(f"\n✅ RAG ({size_desc}) 建立完成！")
    
    finally:
        auditor.close()
        
    logger.info("\n" + "="*80)
    logger.info("✅ 所有 RAG 規模建立完成！")
    logger.info("="*80)
    logger.info("\n💡 RAG Collection 列表：")
    for rag_size in rag_sizes:
        if rag_size is None:
            logger.info("   - political_stance_fixes_bge_m3_all (全部資料)")
        else:
            logger.info(f"   - political_stance_fixes_bge_m3_{rag_size} ({rag_size} 筆)")


if __name__ == "__main__":
    main()

