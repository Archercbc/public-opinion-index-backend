#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
重新判斷情感標籤腳本

功能：
1. 從 MongoDB 讀取已判斷的資料（限制 10000 筆）
2. 使用 v5 提示詞重新判斷
3. 比較新舊標籤差異
4. 將不一致的案例輸出到 CSV，供手動確認後存入 RAG
"""

import json
import csv
import time
import logging
import os
import sys
from typing import Dict, List, Any, Optional
from pathlib import Path
from datetime import datetime
import pymongo
from pymongo import MongoClient

# 添加 backend 目錄到路徑
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent.parent  # scripts -> analytics -> backend -> 專案根目錄
BACKEND_DIR = PROJECT_ROOT / "backend"

# 添加 backend 和 backend/crawler 到路徑（讓 ollama_analyzer 能找到 json_utils）
sys.path.insert(0, str(BACKEND_DIR))
sys.path.insert(0, str(BACKEND_DIR / "crawler"))

from ollama_analyzer import OllamaAnalyzer

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s'
)
logger = logging.getLogger(__name__)

# 獲取專案根目錄（SCRIPT_DIR 已經是 scripts 目錄）
OUTPUT_DIR = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "training_data"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


class SentimentRerunAnalyzer:
    """重新判斷情感標籤分析器"""
    
    def __init__(self, per_legislator: int = 10, model_name: str = "qwen2.5:14b", use_rag: bool = True, 
                 include_all: bool = True):
        """
        初始化
        
        Args:
            per_legislator: 每個立委抽取的留言數量（預設：10）
            model_name: Ollama 模型名稱
            use_rag: 是否使用 RAG 系統
            include_all: 是否輸出所有案例（True：所有案例，False：只輸出不一致的）
        """
        self.per_legislator = per_legislator
        self.include_all = include_all
        self.analyzer = OllamaAnalyzer(model_name=model_name, use_rag=use_rag)
        self.mongo_client = None
        self.db = None
        self.collection = None
        self._init_mongodb()
        
    def _init_mongodb(self):
        """初始化 MongoDB 連接"""
        try:
            mongo_uri = os.getenv("MONGO_URI", "mongodb://localhost:27017/")
            db_name = os.getenv("MONGO_DB_NAME", "legislator_recall")
            
            self.mongo_client = MongoClient(mongo_uri)
            self.db = self.mongo_client[db_name]
            self.collection = self.db["crawler_data"]
            
            logger.info(f"✅ MongoDB 連接成功: {db_name}")
        except Exception as e:
            logger.error(f"❌ MongoDB 連接失敗: {e}")
            raise
    
    def fetch_analyzed_comments(self) -> List[Dict[str, Any]]:
        """
        從 MongoDB 讀取已判斷的留言資料（從每個立委隨機抽取指定數量）
        
        Returns:
            留言資料列表
        """
        logger.info(f"正在從 MongoDB 讀取已判斷的留言（每個立委隨機抽取 {self.per_legislator} 筆）...")
        
        # 查詢條件：有情感標籤的資料（支援多種可能的欄位名稱），且只抓取 yt 和 ptt 平台
        base_query = {
            "$and": [
                {
                    "$or": [
                        {"ai_sentiment.Label": {"$exists": True, "$ne": None, "$ne": ""}},
                        {"ai_sentiment.Emotion": {"$exists": True, "$ne": None, "$ne": ""}},
                        {"Label": {"$exists": True, "$ne": None, "$ne": ""}},
                        {"Emotion": {"$exists": True, "$ne": None, "$ne": ""}},
                        {"情感標籤": {"$exists": True, "$ne": None, "$ne": ""}},  # 🔥 支援中文欄位名稱
                        {"情緒": {"$exists": True, "$ne": None, "$ne": ""}}  # 🔥 支援中文欄位名稱
                    ]
                },
                {
                    "platform": {"$in": ["youtube", "ptt"]}  # 🔥 只抓取 yt 和 ptt 平台
                }
            ]
        }
        
        # 只選取需要的欄位
        projection = {
            "_id": 1,
            "user_name": 1,
            "legislator": 1,
            "target": 1,  # 🔥 支援 target 欄位（可能是 legislator 的別名）
            "positive_party": 1,
            "negative_party": 1,
            "combined_content": 1,
            "layered_comments": 1,
            "comments_history": 1,  # 🔥 可能需要從 comments_history 提取內容
            "ai_sentiment": 1,
            "Label": 1,
            "Emotion": 1,
            "情感標籤": 1,  # 🔥 支援中文欄位名稱
            "情緒": 1,  # 🔥 支援中文欄位名稱
            "Reasoning": 1
        }
        
        # 🔥 從每個立委隨機抽取指定數量
        import random
        
        # 先找出所有有資料的立委（使用聚合查詢，更高效）
        pipeline = [
            {"$match": base_query},
            {"$group": {
                "_id": {
                    "$ifNull": ["$target", "$legislator"]  # 優先使用 target，沒有則用 legislator
                }
            }},
            {"$project": {"_id": 0, "legislator": "$_id"}}
        ]
        
        legislators_result = list(self.collection.aggregate(pipeline))
        legislators = [item["legislator"] for item in legislators_result if item.get("legislator")]
        
        logger.info(f"找到 {len(legislators)} 個立委")
        
        all_comments = []
        for legislator in legislators:
            # 查詢該立委的所有留言（使用 $and 組合 base_query 和立委條件）
            query = {
                "$and": [
                    base_query,
                    {
                        "$or": [
                            {"target": legislator},
                            {"legislator": legislator}
                        ]
                    }
                ]
            }
            
            # 先獲取所有符合條件的 ID
            cursor = self.collection.find(query, {"_id": 1})
            all_ids = [doc["_id"] for doc in cursor]
            
            if not all_ids:
                continue
            
            # 隨機抽取指定數量
            sample_size = min(self.per_legislator, len(all_ids))
            sampled_ids = random.sample(all_ids, sample_size)
            
            # 根據 ID 查詢完整資料
            query_with_ids = {
                "_id": {"$in": sampled_ids}
            }
            cursor = self.collection.find(query_with_ids, projection)
            legislator_comments = list(cursor)
            all_comments.extend(legislator_comments)
            
            logger.info(f"  立委 {legislator}: 抽取 {len(legislator_comments)} 筆（總共 {len(all_ids)} 筆可用）")
        
        logger.info(f"✅ 成功讀取 {len(all_comments)} 筆已判斷的留言（來自 {len(legislators)} 個立委）")
        return all_comments
    
    def rerun_analysis(self, comment: Dict[str, Any]) -> Dict[str, Any]:
        """
        重新判斷單一留言
        
        Args:
            comment: 留言資料
            
        Returns:
            新的判斷結果
        """
        try:
            user_name = comment.get("user_name", "")
            # 🔥 支援多種 target 欄位名稱
            target = comment.get("legislator") or comment.get("target", "")
            positive_party = comment.get("positive_party", "國民黨")
            negative_party = comment.get("negative_party", "民進黨")
            
            # 🔥 支援多種內容欄位結構
            combined_content = comment.get("combined_content", "")
            layered_comments = comment.get("layered_comments")
            
            # 🔥 如果沒有 combined_content，嘗試從 comments_history 構建
            if not combined_content and comment.get("comments_history"):
                comments_history = comment.get("comments_history", [])
                if isinstance(comments_history, list) and len(comments_history) > 0:
                    # 提取所有留言內容
                    contents = []
                    for cmt in comments_history:
                        if isinstance(cmt, dict):
                            content = cmt.get("content", "")
                            if content:
                                contents.append(content)
                    if contents:
                        combined_content = "\n".join(contents)
            
            # 使用 v5 提示詞重新判斷
            prompt = self.analyzer.build_prompt(
                combined_content=combined_content,
                user_name=user_name,
                target=target,
                positive_party=positive_party,
                negative_party=negative_party,
                mode="legislators",
                layered_comments=layered_comments
            )
            
            # 調用 Ollama
            response_text = self.analyzer.call_ollama(prompt, max_retries=2)
            
            if not response_text:
                return {
                    "success": False,
                    "error": "Ollama API 無回應"
                }
            
            # 解析 JSON
            result = self.analyzer.parse_json_response(response_text)
            
            if not result:
                return {
                    "success": False,
                    "error": "無法解析 JSON 回應"
                }
            
            # 🔥 獲取 RAG 相似度（用於自動採納判斷）
            # 提取上下文和當前留言（每條留言獨立，只包含回覆鏈）
            current_message = combined_content
            current_comment = None
            
            if comment.get("comments_history"):
                comments_history = comment.get("comments_history", [])
                if isinstance(comments_history, list) and len(comments_history) > 0:
                    current_comment = comments_history[-1]
                    if isinstance(current_comment, dict):
                        current_message = current_comment.get("content", "")
            
            # 🔥 構建上下文：只提取回覆鏈（reply_history），不包含用戶之前的留言歷史
            # 每條留言獨立存入，proactive_history 為空
            context_parts = []
            
            if current_comment and isinstance(current_comment, dict):
                # 優先使用 reply_chain
                reply_chain = current_comment.get("reply_chain", [])
                if reply_chain and isinstance(reply_chain, list):
                    # 使用完整的回覆鏈
                    for chain_item in reply_chain:
                        if isinstance(chain_item, dict):
                            chain_user = chain_item.get("user", "")
                            chain_content = chain_item.get("content", "")
                            if chain_user and chain_content:
                                context_parts.append(f"[{chain_user}: {chain_content}]")
                else:
                    # 只有直接父留言
                    parent_user = current_comment.get("parent_user")
                    parent_content = current_comment.get("parent_content")
                    if parent_user and parent_content:
                        context_parts.append(f"[{parent_user}: {parent_content}]")
            
            # 如果沒有從 comments_history 找到，嘗試從 layered_comments 提取
            if not context_parts and comment.get("layered_comments"):
                layered_comments = comment.get("layered_comments")
                if isinstance(layered_comments, list):
                    # layered_comments 通常包含回覆鏈結構
                    for layer in layered_comments:
                        if isinstance(layer, dict):
                            parent_user = layer.get("parent_user")
                            parent_content = layer.get("parent_content")
                            if parent_user and parent_content:
                                context_parts.append(f"[{parent_user}: {parent_content}]")
            
            # 構建回覆鏈上下文（用 " → " 連接）
            context = " → ".join(context_parts) if context_parts else ""
            
            # 獲取相似度
            _, similarity = self.analyzer.get_dynamic_few_shot(context, current_message)
            
            return {
                "success": True,
                "new_label": result.get("Label"),
                "new_emotion": result.get("Emotion"),
                "new_reasoning": result.get("Reasoning", ""),
                "confidence": result.get("Confidence", None),
                "similarity": similarity,
                "context": context,
                "current_message": current_message  # 🔥 新增：當前留言內容和上下文
            }
            
        except Exception as e:
            logger.error(f"❌ 重新判斷失敗: {e}")
            return {
                "success": False,
                "error": str(e)
            }
    
    def compare_results(self, old_label: str, old_emotion: str, 
                       new_label: str, new_emotion: str) -> bool:
        """
        比較新舊標籤是否一致
        
        Args:
            old_label: 舊的 Label
            old_emotion: 舊的 Emotion
            new_label: 新的 Label
            new_emotion: 新的 Emotion
            
        Returns:
            True 如果一致，False 如果不一致
        """
        label_match = (old_label == new_label) if old_label and new_label else False
        emotion_match = (old_emotion == new_emotion) if old_emotion and new_emotion else False
        
        # 如果 Label 或 Emotion 不一致，返回 False
        return label_match and emotion_match
    
    def export_to_csv(self, all_comments: List[Dict[str, Any]], include_all: bool = True, suffix: str = "") -> str:
        """
        將案例輸出到 CSV（預設輸出所有案例，包含一致和不一致的）
        
        Args:
            all_comments: 所有留言列表（包含 comment 和 result）
            include_all: 是否包含所有案例（True：所有案例，False：只輸出不一致的）
            suffix: 檔案名稱後綴（例如：high_confidence, low_confidence）
            
        Returns:
            CSV 檔案路徑
        """
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        if suffix:
            filename = f"sentiment_rerun_{suffix}_{timestamp}.csv"
        else:
            filename = f"sentiment_rerun_all_{timestamp}.csv" if include_all else f"sentiment_mismatch_{timestamp}.csv"
        filepath = OUTPUT_DIR / filename
        
        # 如果只輸出不一致的，先過濾
        if not include_all:
            all_comments = [
                item for item in all_comments
                if not self._is_match(item["comment"], item["result"])
            ]
        
        with open(filepath, 'w', newline='', encoding='utf-8-sig') as f:
            writer = csv.writer(f)
            
            # 寫入標題行（簡化版 + 信心度 + 相似度 + 自動採納狀態）
            writer.writerow([
                "用戶名稱",
                "留言內容",
                "上下文",
                "原始情感標籤",
                "判斷後情感標籤",
                "人工修正後情感標籤",
                "AI判斷原因",
                "信心度",
                "相似度",
                "已自動存入RAG"
            ])
            
            # 寫入數據行（簡化版）
            for item in all_comments:
                comment = item["comment"]
                result = item["result"]
                
                # 支援多種可能的欄位結構
                old_sentiment = comment.get("ai_sentiment", {})
                if isinstance(old_sentiment, dict):
                    old_label = (old_sentiment.get("Label", "") or 
                               comment.get("Label", "") or 
                               comment.get("情感標籤", ""))  # 🔥 支援中文欄位
                    old_reasoning = old_sentiment.get("Reasoning", "") or comment.get("Reasoning", "")
                else:
                    old_label = comment.get("Label", "") or comment.get("情感標籤", "")
                    old_reasoning = comment.get("Reasoning", "")
                
                new_label = result.get("new_label", "")
                new_reasoning = result.get("new_reasoning", "")
                confidence = result.get("confidence", None)
                similarity = result.get("similarity", 0.0)
                
                # 🔥 提取留言內容和上下文（每條留言獨立，只包含回覆鏈）
                user_name = comment.get("user_name", "")
                
                # 留言內容：從 combined_content 或 comments_history 提取
                message_content = comment.get("combined_content", "")
                current_comment = None
                
                if not message_content and comment.get("comments_history"):
                    comments_history = comment.get("comments_history", [])
                    if isinstance(comments_history, list) and len(comments_history) > 0:
                        # 取最後一條留言作為當前留言
                        current_comment = comments_history[-1]
                        if isinstance(current_comment, dict):
                            message_content = current_comment.get("content", "")
                
                # 🔥 上下文：只提取回覆鏈（reply_history），不包含用戶之前的留言歷史
                # 每條留言獨立存入，proactive_history 為空
                context_parts = []
                
                # 從當前留言提取回覆鏈
                if current_comment is None and comment.get("comments_history"):
                    comments_history = comment.get("comments_history", [])
                    if isinstance(comments_history, list) and len(comments_history) > 0:
                        current_comment = comments_history[-1]
                
                if current_comment and isinstance(current_comment, dict):
                    # 優先使用 reply_chain
                    reply_chain = current_comment.get("reply_chain", [])
                    if reply_chain and isinstance(reply_chain, list):
                        # 使用完整的回覆鏈
                        for chain_item in reply_chain:
                            if isinstance(chain_item, dict):
                                chain_user = chain_item.get("user", "")
                                chain_content = chain_item.get("content", "")
                                if chain_user and chain_content:
                                    context_parts.append(f"[{chain_user}: {chain_content}]")
                    else:
                        # 只有直接父留言
                        parent_user = current_comment.get("parent_user")
                        parent_content = current_comment.get("parent_content")
                        if parent_user and parent_content:
                            context_parts.append(f"[{parent_user}: {parent_content}]")
                
                # 如果沒有從 comments_history 找到，嘗試從 layered_comments 提取
                if not context_parts and comment.get("layered_comments"):
                    layered_comments = comment.get("layered_comments")
                    if isinstance(layered_comments, list):
                        # layered_comments 通常包含回覆鏈結構
                        for layer in layered_comments:
                            if isinstance(layer, dict):
                                parent_user = layer.get("parent_user")
                                parent_content = layer.get("parent_content")
                                if parent_user and parent_content:
                                    context_parts.append(f"[{parent_user}: {parent_content}]")
                
                # 構建回覆鏈上下文（用 " → " 連接）
                context = " → ".join(context_parts) if context_parts else ""
                
                # 格式化信心度和相似度
                confidence_str = f"{confidence:.3f}" if confidence is not None else "N/A"
                similarity_str = f"{similarity:.3f}" if similarity else "0.000"
                
                auto_adopted = item.get("auto_adopted", False)
                auto_adopted_str = "是" if auto_adopted else "否"
                
                writer.writerow([
                    user_name,
                    message_content[:1000] if message_content else "",  # 留言內容（限制長度）
                    context[:1000] if context else "",  # 上下文（限制長度）
                    old_label,  # 原始情感標籤
                    new_label,  # 判斷後情感標籤
                    new_label,  # 人工修正後情感標籤（預填為 AI 判斷結果，用戶可手動修改）
                    new_reasoning[:200] if new_reasoning else "",  # AI判斷原因（限制長度）
                    confidence_str,  # 信心度
                    similarity_str,  # 相似度
                    auto_adopted_str  # 是否已自動存入 RAG
                ])
        
        logger.info(f"✅ 案例已輸出至: {filepath} (共 {len(all_comments)} 筆)")
        return str(filepath)
    
    def _is_match(self, comment: Dict[str, Any], result: Dict[str, Any]) -> bool:
        """檢查新舊標籤是否一致（輔助方法）"""
        old_sentiment = comment.get("ai_sentiment", {})
        if isinstance(old_sentiment, dict):
            old_label = old_sentiment.get("Label", "") or comment.get("Label", "")
            old_emotion = old_sentiment.get("Emotion", "") or comment.get("Emotion", "")
        else:
            old_label = comment.get("Label", "")
            old_emotion = comment.get("Emotion", "")
        
        new_label = result.get("new_label", "")
        new_emotion = result.get("new_emotion", "")
        
        label_match = (old_label == new_label) if old_label and new_label else False
        emotion_match = (old_emotion == new_emotion) if old_emotion and new_emotion else False
        return label_match and emotion_match
    
    def export_test_dataset_csv(self, test_comments: List[Dict[str, Any]], suffix: str = "test") -> str:
        """
        輸出測試集 CSV（格式與訓練集相同，但只有人工標籤）
        
        Args:
            test_comments: 測試集留言列表（包含 comment 和 result）
            suffix: 檔案名稱後綴
        
        Returns:
            CSV 檔案路徑
        """
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"sentiment_rerun_{suffix}_{timestamp}.csv"
        filepath = OUTPUT_DIR / filename
        
        with open(filepath, 'w', newline='', encoding='utf-8-sig') as f:
            writer = csv.writer(f)
            
            # 寫入標題行（與訓練集格式相同）
            writer.writerow([
                "用戶名稱",
                "留言內容",
                "上下文",
                "原始情感標籤",
                "判斷後情感標籤",
                "人工修正後情感標籤",
                "AI判斷原因",
                "信心度",
                "相似度",
                "已自動存入RAG"
            ])
            
            # 寫入數據行（只包含人工標籤，不包含 AI 判斷）
            for item in test_comments:
                comment = item["comment"]
                result = item.get("result", {})
                
                # 支援多種可能的欄位結構
                old_sentiment = comment.get("ai_sentiment", {})
                if isinstance(old_sentiment, dict):
                    old_label = (old_sentiment.get("Label", "") or 
                               comment.get("Label", "") or 
                               comment.get("情感標籤", ""))
                else:
                    old_label = comment.get("Label", "") or comment.get("情感標籤", "")
                
                # 🔥 測試集：只使用人工標籤（原始標籤），不包含 AI 判斷
                manual_label = old_label  # 人工標籤（原始標籤）
                
                # 提取留言內容和上下文
                user_name = comment.get("user_name", "")
                message_content = comment.get("combined_content", "")
                current_comment = None
                
                if not message_content and comment.get("comments_history"):
                    comments_history = comment.get("comments_history", [])
                    if isinstance(comments_history, list) and len(comments_history) > 0:
                        current_comment = comments_history[-1]
                        if isinstance(current_comment, dict):
                            message_content = current_comment.get("content", "")
                
                # 構建上下文
                context_parts = []
                if current_comment is None and comment.get("comments_history"):
                    comments_history = comment.get("comments_history", [])
                    if isinstance(comments_history, list) and len(comments_history) > 0:
                        current_comment = comments_history[-1]
                
                if current_comment and isinstance(current_comment, dict):
                    reply_chain = current_comment.get("reply_chain", [])
                    if reply_chain and isinstance(reply_chain, list):
                        for chain_item in reply_chain:
                            if isinstance(chain_item, dict):
                                chain_user = chain_item.get("user", "")
                                chain_content = chain_item.get("content", "")
                                if chain_user and chain_content:
                                    context_parts.append(f"[{chain_user}: {chain_content}]")
                    else:
                        parent_user = current_comment.get("parent_user")
                        parent_content = current_comment.get("parent_content")
                        if parent_user and parent_content:
                            context_parts.append(f"[{parent_user}: {parent_content}]")
                
                if not context_parts and comment.get("layered_comments"):
                    layered_comments = comment.get("layered_comments")
                    if isinstance(layered_comments, list):
                        for layer in layered_comments:
                            if isinstance(layer, dict):
                                parent_user = layer.get("parent_user")
                                parent_content = layer.get("parent_content")
                                if parent_user and parent_content:
                                    context_parts.append(f"[{parent_user}: {parent_content}]")
                
                context = " → ".join(context_parts) if context_parts else ""
                
                # 測試集：不包含 AI 判斷結果，只保留人工標籤
                writer.writerow([
                    user_name,
                    message_content[:1000] if message_content else "",
                    context[:1000] if context else "",
                    old_label,  # 原始情感標籤
                    manual_label,  # 判斷後情感標籤（使用人工標籤）
                    manual_label,  # 人工修正後情感標籤（使用人工標籤）
                    "",  # AI判斷原因（測試集不包含）
                    "",  # 信心度（測試集不包含）
                    "",  # 相似度（測試集不包含）
                    "否"  # 已自動存入RAG（測試集不存入）
                ])
        
        logger.info(f"✅ 測試集已輸出至: {filepath} (共 {len(test_comments)} 筆)")
        return str(filepath)
    
    def run(self, auto_adopt_threshold: float = 0.95, similarity_threshold: float = 0.95, 
            test_dataset_size: int = 300, test_only: bool = False):
        """
        執行重新判斷流程（整合自動採納機制 + 測試集輸出）
        
        Args:
            auto_adopt_threshold: 自動採納的信心度門檻（預設：0.95）
            similarity_threshold: 自動採納的相似度門檻（預設：0.95）
            test_dataset_size: 測試集大小（預設：300 筆）
            test_only: 是否只輸出測試集（True：只輸出測試集，False：輸出訓練集和測試集）
        """
        logger.info("="*80)
        if test_only:
            logger.info("開始提取測試集（只輸出測試集 CSV）")
        else:
            logger.info("開始重新判斷情感標籤（使用 v5 提示詞 + 自動採納機制 + 測試集輸出）")
            logger.info(f"自動採納門檻：信心度 >= {auto_adopt_threshold}, 相似度 >= {similarity_threshold}")
        logger.info(f"測試集大小：{test_dataset_size} 筆")
        logger.info("="*80)
        
        # 1. 讀取已判斷的留言
        comments = self.fetch_analyzed_comments()
        
        if not comments:
            logger.warning("⚠️ 沒有找到已判斷的留言")
            return
        
        # 🔥 2. 隨機選取測試集（在重新判斷前選取，確保測試集不進入 RAG）
        import random
        random.seed(42)  # 確保可重現
        shuffled_comments = comments.copy()
        random.shuffle(shuffled_comments)
        
        test_dataset = shuffled_comments[:min(test_dataset_size, len(shuffled_comments))]
        training_comments = shuffled_comments[min(test_dataset_size, len(shuffled_comments)):]
        
        logger.info(f"\n📊 資料分離：")
        logger.info(f"   - 測試集：{len(test_dataset)} 筆（不進入 RAG，只用於測試）")
        if not test_only:
            logger.info(f"   - 訓練集：{len(training_comments)} 筆（可進入 RAG）")
        
        # 🔥 如果只輸出測試集，跳過訓練集處理
        if test_only:
            # 準備測試集資料（不重新判斷，只使用原始標籤）
            test_dataset_results = []
            for comment in test_dataset:
                test_dataset_results.append({
                    "comment": comment,
                    "result": {}  # 測試集不包含 AI 判斷結果
                })
            
            # 輸出測試集 CSV
            test_csv_path = self.export_test_dataset_csv(test_dataset_results, suffix="test")
            logger.info(f"\n✅ 測試集（{len(test_dataset_results)} 筆，只有人工標籤）已輸出至: {test_csv_path}")
            return
        
        # 3. 重新判斷訓練集並分類
        logger.info(f"\n開始重新判斷訓練集 {len(training_comments)} 筆留言...")
        high_confidence_results = []  # 🔥 高信心度（自動加入 RAG）
        low_confidence_results = []  # 🔥 低信心度（需要人工審核）
        auto_adopted_count = 0
        processed = 0
        
        for i, comment in enumerate(training_comments, 1):
            if i % 100 == 0:
                logger.info(f"已處理 {i}/{len(training_comments)} 筆...")
            
            # 重新判斷
            result = self.rerun_analysis(comment)
            
            if not result.get("success"):
                logger.warning(f"⚠️ 留言 {comment.get('_id')} 重新判斷失敗: {result.get('error')}")
                continue
            
            confidence = result.get("confidence")
            similarity = result.get("similarity", 0.0)
            new_label = result.get("new_label", "")
            
            # 🔥 提取上下文和當前留言（用於歧義檢查）
            current_message = result.get("current_message", "")
            context = result.get("context", "")
            user_name = comment.get("user_name", "")
            
            # 🔥 判斷是否應該自動採納（增強版：包含語意歧義處理）
            should_auto_adopt = self.analyzer.should_auto_adopt(
                confidence=confidence,
                similarity=similarity,
                message=current_message,
                context=context,
                current_label=new_label,
                user_id=user_name,
                confidence_threshold=auto_adopt_threshold,
                similarity_threshold=similarity_threshold
            )
            
            # 🔥 跳過 UNKNOWN 標籤（不存入 RAG）
            if new_label == "UNKNOWN":
                logger.debug(f"⚠️  跳過 UNKNOWN 標籤：{user_name}")
                continue
            
            if should_auto_adopt and new_label in ["POSITIVE", "NEGATIVE"]:
                # 高信心度 → 自動存入 RAG
                try:
                    # 存入 RAG（增強版：包含 user_id 和 confidence）
                    self.analyzer.save_correction(
                        context=context,
                        message=current_message,
                        correct_label=new_label,
                        reason=result.get("new_reasoning", ""),
                        user_id=user_name,
                        confidence=confidence
                    )
                    
                    auto_adopted_count += 1
                    high_confidence_results.append({
                        "comment": comment,
                        "result": result,
                        "auto_adopted": True
                    })
                    logger.debug(f"✅ 自動存入 RAG：信心度 {confidence:.3f}, 相似度 {similarity:.3f}, 標籤 {new_label}")
                except Exception as e:
                    logger.warning(f"⚠️ 自動存入 RAG 失敗: {e}")
                    # 存入失敗，歸類為低信心度（需要人工審核）
                    low_confidence_results.append({
                        "comment": comment,
                        "result": result,
                        "auto_adopted": False
                    })
            else:
                # 低信心度 → 需要人工審核
                low_confidence_results.append({
                    "comment": comment,
                    "result": result,
                    "auto_adopted": False
                })
            
            processed += 1
            
            # 稍微延遲，避免過載
            if i % 10 == 0:
                time.sleep(0.5)
        
        # 🔥 4. 準備測試集資料（不重新判斷，只使用原始標籤）
        test_dataset_results = []
        for comment in test_dataset:
            test_dataset_results.append({
                "comment": comment,
                "result": {}  # 測試集不包含 AI 判斷結果
            })
        
        # 5. 輸出 CSV
        logger.info(f"\n處理完成！共處理 {processed} 筆訓練集")
        logger.info(f"   - 自動存入 RAG：{auto_adopted_count} 筆（高信心度）")
        logger.info(f"   - 需要人工審核：{len(low_confidence_results)} 筆（低信心度）")
        
        # 輸出訓練集 CSV
        if high_confidence_results:
            high_csv_path = self.export_to_csv(high_confidence_results, suffix="high_confidence", include_all=True)
            logger.info(f"\n✅ 高信心度案例（已自動存入 RAG）已輸出至: {high_csv_path}")
        
        if low_confidence_results:
            low_csv_path = self.export_to_csv(low_confidence_results, suffix="low_confidence", include_all=True)
            logger.info(f"✅ 低信心度案例（需要人工審核）已輸出至: {low_csv_path}")
        
        # 🔥 輸出測試集 CSV（格式相同，但只有人工標籤）
        if test_dataset_results:
            test_csv_path = self.export_test_dataset_csv(test_dataset_results, suffix="test")
            logger.info(f"✅ 測試集（{len(test_dataset_results)} 筆，只有人工標籤）已輸出至: {test_csv_path}")
        
        logger.info("\n💡 建議：")
        logger.info("   1. 檢查低信心度 CSV，人工確認並修正「人工修正後情感標籤」欄位")
        logger.info("   2. 確認測試集 CSV 的「人工修正後情感標籤」欄位是否正確")
        logger.info("   3. 使用 user_impact_audit.py 將確認後的訓練案例存入 RAG")
        
        if not high_confidence_results and not low_confidence_results:
            logger.info("⚠️ 沒有成功處理任何訓練案例")


def main():
    """主函數（固定參數：專門重跑分析）"""
    import sys
    
    # 🔥 檢查是否只輸出測試集
    test_only = "--test-only" in sys.argv or "-t" in sys.argv
    
    # 固定參數
    per_legislator = 10
    model_name = "qwen2.5:14b"
    use_rag = True
    include_all = True
    auto_adopt_threshold = 0.95
    similarity_threshold = 0.95
    test_dataset_size = 300  # 🔥 測試集大小
    
    analyzer = SentimentRerunAnalyzer(
        per_legislator=per_legislator,
        model_name=model_name,
        use_rag=use_rag,
        include_all=include_all
    )
    
    analyzer.run(
        auto_adopt_threshold=auto_adopt_threshold,
        similarity_threshold=similarity_threshold,
        test_dataset_size=test_dataset_size,
        test_only=test_only
    )


if __name__ == "__main__":
    main()

