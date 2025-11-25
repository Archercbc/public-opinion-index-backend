#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
邊列表（Edge List）生成器

將 YouTube 或 Threads 留言關係轉換為標準邊列表 CSV 格式：
legislator, source_user, target_user, sentiment, weight

格式說明：
- legislator: 立委名稱
- source_user: 來源用戶（回覆者或主留言者/主貼文者）
- target_user: 目標用戶（被回覆者或立委）
- sentiment: 情感標籤（POSITIVE/NEGATIVE/NEUTRAL/unknown，僅儲存，不影響權重）
- weight: 邊權重（固定為 1.0，表示互動次數）

支援平台：
- YouTube: 處理影片留言和回覆
- Threads: 處理貼文和回覆

注意：
- 此生成器不包含過濾邏輯（機器人過濾、相似留言過濾）
- 情感標籤僅儲存，不影響權重計算
- 直接從原始數據生成邊列表
- 按立委分組處理
- 主留言/主貼文視為回覆立委的關係
- 使用真正的數據（從 JSON 和 MongoDB 載入）
"""

import csv
import json
import logging
import os
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Any, Tuple, Optional, Set

logger = logging.getLogger(__name__)


class EdgeListGenerator:
    """邊列表生成器（支援 YouTube 和 Threads）"""
    
    def __init__(
        self,
        platform: str = "youtube",
        backup_dir: Optional[str] = None,
        mongo_uri: str = "mongodb://localhost:27017/",
        db_name: str = "legislator_recall",
    ) -> None:
        """
        初始化邊列表生成器
        
        參數：
        - platform: 平台名稱（"youtube" 或 "threads"）
        - backup_dir: JSON 資料目錄路徑（None 則使用預設路徑）
        - mongo_uri: MongoDB 連線字串
        - db_name: MongoDB 資料庫名稱
        """
        self.platform = platform.lower()
        if self.platform not in ["youtube", "threads"]:
            raise ValueError(f"不支援的平台: {platform}，請使用 'youtube' 或 'threads'")
        
        # 處理備份目錄路徑
        _current_file = Path(__file__).resolve()
        # 腳本在 backend/analytics/scripts/，所以：
        # parent = backend/analytics/scripts
        # parent.parent = backend/analytics
        # parent.parent.parent = backend
        # 所以 _backend_dir 已經是 backend/，直接使用
        _backend_dir = _current_file.parent.parent.parent
        
        if backup_dir is None:
            backup_dir = _backend_dir / "backups" / "data" / self.platform
        else:
            if not Path(backup_dir).is_absolute():
                backup_dir = _backend_dir.parent / backup_dir
            else:
                backup_dir = Path(backup_dir)
        self.backup_dir = Path(backup_dir)
        
        # MongoDB 連線參數
        self.mongo_uri = mongo_uri
        self.db_name = db_name
        self.client = None
        self.db = None
        
        # 用戶情感標籤快取
        self.user_sentiments: Dict[str, str] = {}
    
    def connect(self) -> None:
        """連接到 MongoDB"""
        if self.client is None:
            try:
                from pymongo import MongoClient
                self.client = MongoClient(self.mongo_uri)
                self.db = self.client[self.db_name]
            except ImportError:
                logger.warning("pymongo 未安裝，無法載入情感標籤")
                self.client = None
                self.db = None
    
    def close(self) -> None:
        """關閉 MongoDB 連線"""
        if self.client:
            self.client.close()
            self.client = None
            self.db = None
    
    def _load_user_sentiments(self, targets: Optional[List[str]] = None) -> None:
        """從 MongoDB 載入用戶的情感標籤（僅儲存，不影響權重）"""
        self.connect()
        if self.db is None:
            logger.warning("無法連接到 MongoDB，情感標籤將設為 unknown")
            return
        
        coll = self.db["crawler_data"]
        
        query: Dict[str, Any] = {"platform": self.platform}
        if targets:
            query["$or"] = [
                {"target": {"$in": targets}},
                {"legislator_name": {"$in": targets}},
            ]
        
        projection = {"user_name": 1, "情感標籤": 1, "_id": 0}
        
        logger.info(f"載入用戶情感標籤（目標：{targets or '全部'}）...")
        count = 0
        
        for doc in coll.find(query, projection=projection):
            user_name = (doc.get("user_name") or "").strip()
            sentiment = (doc.get("情感標籤") or "").strip().upper()
            
            if user_name:
                if sentiment in ["POSITIVE", "NEGATIVE", "NEUTRAL"]:
                    self.user_sentiments[user_name] = sentiment
                else:
                    self.user_sentiments[user_name] = "unknown"
                count += 1
        
        logger.info(f"載入 {count} 個用戶的情感標籤")
    
    def _get_user_sentiment(self, username: str) -> str:
        """取得用戶的情感標籤（找不到則返回 unknown）"""
        normalized = self._normalize_username(username)
        return self.user_sentiments.get(normalized, "unknown")
    
    def _normalize_username(self, username: str) -> str:
        """正規化用戶名"""
        return username.strip()
    
    
    def _load_json_files(self, targets: Optional[List[str]] = None, target_type: str = "legislator") -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
        """
        從 JSON 檔案讀取資料（支援 YouTube 和 Threads）
        
        參數：
        - targets: 目標立委名稱列表（None 則讀取所有檔案）
        - target_type: 目標類型（"legislator"/"politician"/"event"）
        
        返回值：
        - (資料列表, 檔案路徑 -> 立委名稱 的映射)
        """
        data_dir = self.backup_dir / target_type
        
        if not data_dir.exists():
            logger.warning(f"資料目錄不存在: {data_dir}")
            return [], {}
        
        all_data: List[Dict[str, Any]] = []
        file_to_legislator: Dict[str, str] = {}
        
        if targets:
            for target in targets:
                json_file = data_dir / f"{target}.json"
                if json_file.exists():
                    try:
                        with open(json_file, 'r', encoding='utf-8') as f:
                            data = json.load(f)
                            if isinstance(data, list):
                                all_data.extend(data)
                                file_to_legislator[str(json_file)] = target
                            else:
                                all_data.append(data)
                                file_to_legislator[str(json_file)] = target
                        logger.info(f"載入 {target}.json: {len(data) if isinstance(data, list) else 1} 筆資料")
                    except Exception as e:
                        logger.error(f"讀取 {json_file} 失敗: {e}")
        else:
            for json_file in data_dir.glob("*.json"):
                try:
                    legislator_name = json_file.stem
                    with open(json_file, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                        if isinstance(data, list):
                            all_data.extend(data)
                            file_to_legislator[str(json_file)] = legislator_name
                        else:
                            all_data.append(data)
                            file_to_legislator[str(json_file)] = legislator_name
                    logger.info(f"載入 {json_file.name}: {len(data) if isinstance(data, list) else 1} 筆資料")
                except Exception as e:
                    logger.error(f"讀取 {json_file} 失敗: {e}")
        
        return all_data, file_to_legislator
    
    def _group_data_by_legislator(
        self,
        data: List[Dict[str, Any]],
        file_to_legislator: Dict[str, str],
        target_type: str,
    ) -> Dict[str, List[Dict[str, Any]]]:
        """將資料按立委分組（支援 YouTube 影片和 Threads 貼文）"""
        legislator_to_data: Dict[str, List[Dict[str, Any]]] = {}
        legislators = list(set(file_to_legislator.values()))
        
        if len(legislators) == 1:
            legislator_name = legislators[0]
            legislator_to_data[legislator_name] = data
        else:
            data_dir = self.backup_dir / target_type
            for json_file_path, legislator_name in file_to_legislator.items():
                json_file = Path(json_file_path)
                if not json_file.exists():
                    json_file = data_dir / f"{legislator_name}.json"
                
                if json_file.exists():
                    try:
                        with open(json_file, 'r', encoding='utf-8') as f:
                            file_data = json.load(f)
                            if isinstance(file_data, list):
                                legislator_to_data[legislator_name] = file_data
                            else:
                                legislator_to_data[legislator_name] = [file_data]
                    except Exception as e:
                        logger.error(f"重新讀取 {json_file} 失敗: {e}")
        
        return legislator_to_data
    
    def generate_edge_list(
        self,
        data: List[Dict[str, Any]],
        item_to_legislator: Dict[str, str],
        legislator_name: str
    ) -> List[Dict[str, Any]]:
        """
        生成邊列表（不包含過濾邏輯，包含情感標籤但不影響權重）
        
        參數：
        - data: 資料列表（YouTube 影片或 Threads 貼文，原始數據，未過濾）
        - item_to_legislator: 項目識別符 -> 立委名稱 的映射（影片網址或貼文 URL）
        - legislator_name: 立委名稱
        
        返回值：
        - 邊列表：[{legislator, source_user, target_user, sentiment, weight}, ...]
        
        注意：
        - 此方法不進行任何過濾（機器人、相似留言等）
        - 情感標籤僅儲存，不影響權重（權重固定為 1.0）
        - 直接從原始數據生成所有邊
        - 主留言/主貼文視為回覆立委的關係
        """
        if self.platform == "youtube":
            return self._generate_youtube_edges(data, item_to_legislator, legislator_name)
        elif self.platform == "threads":
            return self._generate_threads_edges(data, item_to_legislator, legislator_name)
        else:
            raise ValueError(f"不支援的平台: {self.platform}")
    
    def _generate_youtube_edges(
        self,
        youtube_data: List[Dict[str, Any]],
        video_to_legislator: Dict[str, str],
        legislator_name: str
    ) -> List[Dict[str, Any]]:
        """生成 YouTube 邊列表"""
        edges = []
        
        # 遍歷所有影片
        for video in youtube_data:
            video_url = video.get("影片網址", "")
            current_legislator = video_to_legislator.get(video_url)
            
            # 只處理屬於當前立委的影片
            if not current_legislator or current_legislator != legislator_name:
                continue
            
            comments_data = video.get("留言資料", [])
            
            # 遍歷每個留言
            for comment_item in comments_data:
                main_comment = comment_item.get("主留言", {})
                if not main_comment:
                    continue
                
                # 取得主留言者資訊
                main_user_raw = main_comment.get("用戶名", "").strip()
                main_user = self._normalize_username(main_user_raw)
                
                if not main_user:
                    continue
                
                # 取得主留言者的情感標籤（僅儲存，不影響權重）
                main_sentiment = self._get_user_sentiment(main_user_raw)
                
                # 🔹 規則 1：主留言者回覆立委（主留言就是回覆立委）
                edges.append({
                    "legislator": legislator_name,  # 立委名稱
                    "source_user": main_user,       # 主留言者
                    "target_user": legislator_name, # 立委
                    "sentiment": main_sentiment,    # 主留言者的情感標籤（僅儲存）
                    "weight": 1.0                    # 固定權重，不依賴 sentiment
                })
                
                # 🔹 規則 2：回覆者回覆主留言者
                replies = comment_item.get("回覆", [])
                for reply in replies:
                    reply_user_raw = reply.get("回覆留言用戶", "").strip()
                    reply_user = self._normalize_username(reply_user_raw)
                    
                    if not reply_user or reply_user == main_user:
                        continue  # 跳過自回覆
                    
                    # 取得回覆者的情感標籤（僅儲存，不影響權重）
                    reply_sentiment = self._get_user_sentiment(reply_user_raw)
                    
                    edges.append({
                        "legislator": legislator_name, # 立委名稱
                        "source_user": reply_user,     # 回覆者
                        "target_user": main_user,      # 主留言者
                        "sentiment": reply_sentiment,   # 回覆者的情感標籤（僅儲存）
                        "weight": 1.0                   # 固定權重，不依賴 sentiment
                    })
        
        return edges
    
    def _generate_threads_edges(
        self,
        threads_data: List[Dict[str, Any]],
        post_to_legislator: Dict[str, str],
        legislator_name: str
    ) -> List[Dict[str, Any]]:
        """生成 Threads 邊列表"""
        edges = []
        
        # 遍歷所有貼文
        for post in threads_data:
            post_url = post.get("threads_post_url", "") or post.get("url", "")
            current_legislator = post_to_legislator.get(post_url)
            
            # 只處理屬於當前立委的貼文
            if not current_legislator or current_legislator != legislator_name:
                continue
            
            # 處理主貼文格式（新格式：主貼文/回覆）
            main_post = post.get("主貼文", {})
            if main_post:
                # 取得主貼文者資訊
                main_user_raw = main_post.get("用戶", "").strip()
                main_user = self._normalize_username(main_user_raw)
                
                if main_user:
                    # 取得主貼文者的情感標籤（僅儲存，不影響權重）
                    main_sentiment = self._get_user_sentiment(main_user_raw)
                    
                    # 🔹 規則 1：主貼文者回覆立委（主貼文就是回覆立委）
                    edges.append({
                        "legislator": legislator_name,  # 立委名稱
                        "source_user": main_user,       # 主貼文者
                        "target_user": legislator_name, # 立委
                        "sentiment": main_sentiment,    # 主貼文者的情感標籤（僅儲存）
                        "weight": 1.0                    # 固定權重，不依賴 sentiment
                    })
                    
                    # 🔹 規則 2：回覆者回覆主貼文者
                    replies = post.get("回覆", [])
                    for reply in replies:
                        reply_user_raw = reply.get("用戶", "").strip()
                        reply_user = self._normalize_username(reply_user_raw)
                        
                        if not reply_user or reply_user == main_user:
                            continue  # 跳過自回覆
                        
                        # 取得回覆者的情感標籤（僅儲存，不影響權重）
                        reply_sentiment = self._get_user_sentiment(reply_user_raw)
                        
                        edges.append({
                            "legislator": legislator_name, # 立委名稱
                            "source_user": reply_user,     # 回覆者
                            "target_user": main_user,      # 主貼文者
                            "sentiment": reply_sentiment,   # 回覆者的情感標籤（僅儲存）
                            "weight": 1.0                   # 固定權重，不依賴 sentiment
                        })
            else:
                # 處理扁平格式（舊格式：is_reply）
                # 這種格式需要先找到主貼文
                user = post.get("user", "").strip()
                is_reply = post.get("is_reply", False)
                
                if not user:
                    continue
                
                user_normalized = self._normalize_username(user)
                sentiment = self._get_user_sentiment(user)
                
                if not is_reply:
                    # 主貼文
                    edges.append({
                        "legislator": legislator_name,
                        "source_user": user_normalized,
                        "target_user": legislator_name,
                        "sentiment": sentiment,
                        "weight": 1.0
                    })
                else:
                    # 回覆：需要找到主貼文者
                    # 在同一個 URL 下找到 is_reply=False 的項目
                    main_post_user = None
                    for other_post in threads_data:
                        if (other_post.get("url", "") == post_url and 
                            not other_post.get("is_reply", False)):
                            main_post_user = self._normalize_username(other_post.get("user", "").strip())
                            break
                    
                    if main_post_user and main_post_user != user_normalized:
                        edges.append({
                            "legislator": legislator_name,
                            "source_user": user_normalized,
                            "target_user": main_post_user,
                            "sentiment": sentiment,
                            "weight": 1.0
                        })
        
        return edges
    
    def save_edge_list_to_csv(
        self,
        edges: List[Dict[str, Any]],
        output_path: str
    ) -> None:
        """
        將邊列表儲存為 CSV 檔案
        
        參數：
        - edges: 邊列表
        - output_path: 輸出 CSV 檔案路徑
        """
        if not edges:
            logger.warning("邊列表為空，無法儲存")
            return
        
        output_file = Path(output_path)
        output_file.parent.mkdir(parents=True, exist_ok=True)
        
        fieldnames = ["legislator", "source_user", "target_user", "sentiment", "weight"]
        
        with open(output_file, 'w', encoding='utf-8-sig', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            
            for edge in edges:
                writer.writerow({
                    "legislator": edge.get("legislator", ""),
                    "source_user": edge["source_user"],
                    "target_user": edge["target_user"],
                    "sentiment": edge.get("sentiment", "unknown"),  # 如果沒有 sentiment，設為 unknown
                    "weight": edge["weight"]
                })
        
        logger.info(f"✅ 邊列表已儲存至: {output_file.resolve()}")
        logger.info(f"   總邊數: {len(edges)}")
    
    def load_edge_list_from_csv(
        self,
        csv_path: str
    ) -> List[Dict[str, Any]]:
        """
        從 CSV 檔案載入邊列表
        
        參數：
        - csv_path: CSV 檔案路徑
        
        返回值：
        - 邊列表
        """
        edges = []
        csv_file = Path(csv_path)
        
        if not csv_file.exists():
            logger.error(f"CSV 檔案不存在: {csv_file}")
            return edges
        
        with open(csv_file, 'r', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            for row in reader:
                edges.append({
                    "legislator": row.get("legislator", ""),
                    "source_user": row["source_user"],
                    "target_user": row["target_user"],
                    "sentiment": row.get("sentiment", "unknown"),  # 如果 CSV 沒有 sentiment 欄位，設為 unknown
                    "weight": float(row["weight"])
                })
        
        logger.info(f"✅ 從 CSV 載入 {len(edges)} 條邊")
        return edges


def main():
    """主函數：使用真正的數據生成邊列表（支援 YouTube 和 Threads）"""
    import argparse
    import logging
    
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    parser = argparse.ArgumentParser(description="生成 YouTube 或 Threads 留言關係邊列表 CSV")
    parser.add_argument("--platform", default="youtube", choices=["youtube", "threads"], help="平台名稱（youtube 或 threads）")
    parser.add_argument("--targets", nargs="+", default=None, help="目標立委名稱列表（省略則處理所有立委）")
    parser.add_argument("--target-type", default="legislator", choices=["legislator", "politician", "event"], help="目標類型")
    parser.add_argument("--backup-dir", default=None, help="JSON 資料目錄（None 則使用預設路徑）")
    parser.add_argument("--output", default=None, help="邊列表 CSV 輸出檔案（None 則使用預設路徑）")
    parser.add_argument("--output-excel", default=None, help="邊列表 Excel 輸出檔案（可選，每個立委一個分頁）")
    parser.add_argument("--mongo-uri", default="mongodb://localhost:27017/", help="MongoDB 連線字串")
    parser.add_argument("--db-name", default="legislator_recall", help="MongoDB 資料庫名稱")
    
    args = parser.parse_args()
    
    # 設定預設輸出路徑
    if args.output is None:
        platform_name = args.platform
        args.output = f"outputs/edge_lists/{platform_name}_edge_list.csv"
    
    # 建立生成器
    generator = EdgeListGenerator(args.platform, args.backup_dir, args.mongo_uri, args.db_name)
    
    try:
        # 載入用戶情感標籤
        logger.info(f"載入 {args.platform} 用戶情感標籤...")
        generator._load_user_sentiments(args.targets)
        
        # 讀取 JSON 資料
        logger.info(f"讀取 {args.platform} JSON 資料...")
        all_data, file_to_legislator = generator._load_json_files(args.targets, args.target_type)
        
        if not all_data:
            logger.warning("沒有讀取到任何資料")
            return
        
        # 按立委分組
        legislator_to_data = generator._group_data_by_legislator(all_data, file_to_legislator, args.target_type)
        
        data_type = "影片" if args.platform == "youtube" else "貼文"
        logger.info(f"總共讀取 {sum(len(data) for data in legislator_to_data.values())} 個{data_type}的資料，分屬 {len(legislator_to_data)} 位立委")
        
        # 收集所有立委的邊列表
        all_edges = []  # 所有立委的邊列表（合併）
        legislator_edges_dict = {}  # 每個立委的邊列表（用於 Excel 分頁）
        
        for legislator_name, data_items in legislator_to_data.items():
            logger.info(f"\n處理 {legislator_name} ({len(data_items)} 個{data_type})...")
            
            # 建立項目到立委的映射
            if args.platform == "youtube":
                item_to_legislator = {item.get("影片網址", ""): legislator_name for item in data_items}
            else:  # threads
                item_to_legislator = {
                    item.get("threads_post_url", "") or item.get("url", ""): legislator_name 
                    for item in data_items
                }
            
            # 生成邊列表
            edges = generator.generate_edge_list(data_items, item_to_legislator, legislator_name)
            
            if not edges:
                logger.warning(f"{legislator_name}: 沒有生成任何邊")
                continue
            
            # 加入總列表
            all_edges.extend(edges)
            legislator_edges_dict[legislator_name] = edges
            
            # 統計資訊
            sentiment_counts = {}
            for edge in edges:
                sentiment = edge.get("sentiment", "unknown")
                sentiment_counts[sentiment] = sentiment_counts.get(sentiment, 0) + 1
            
            logger.info(f"{legislator_name}: 生成 {len(edges)} 條邊")
            logger.info(f"  情感標籤分佈: {sentiment_counts}")
        
        # 儲存為單一 CSV（所有立委合併）
        if all_edges:
            # 處理相對路徑（相對於 analytics 目錄）
            output_path = Path(args.output)
            if not output_path.is_absolute():
                analytics_dir = Path(__file__).parent.parent
                output_path = analytics_dir / output_path
            output_path.parent.mkdir(parents=True, exist_ok=True)
            generator.save_edge_list_to_csv(all_edges, str(output_path))
            logger.info(f"\n✅ CSV 已儲存至: {output_path.resolve()}")
            logger.info(f"   總邊數: {len(all_edges)}")
        
        # 儲存為 Excel（每個立委一個分頁）
        if args.output_excel and legislator_edges_dict:
            try:
                import pandas as pd
                
                # 處理相對路徑（相對於 analytics 目錄）
                excel_path = Path(args.output_excel)
                if not excel_path.is_absolute():
                    analytics_dir = Path(__file__).parent.parent
                    excel_path = analytics_dir / excel_path
                excel_path.parent.mkdir(parents=True, exist_ok=True)
                
                with pd.ExcelWriter(str(excel_path), engine='openpyxl') as writer:
                    # 為每個立委創建一個分頁
                    for legislator_name, edges in legislator_edges_dict.items():
                        # 限制分頁名稱長度（Excel 限制 31 字元）
                        sheet_name = legislator_name[:31] if len(legislator_name) <= 31 else legislator_name[:28] + "..."
                        
                        # 轉換為 DataFrame
                        df = pd.DataFrame(edges)
                        df.to_excel(writer, sheet_name=sheet_name, index=False)
                    
                    # 總覽分頁（所有立委的統計）
                    overview_data = []
                    for legislator_name, edges in legislator_edges_dict.items():
                        sentiment_counts = {}
                        for edge in edges:
                            sentiment = edge.get("sentiment", "unknown")
                            sentiment_counts[sentiment] = sentiment_counts.get(sentiment, 0) + 1
                        
                        overview_data.append({
                            "立委": legislator_name,
                            "邊數": len(edges),
                            "POSITIVE": sentiment_counts.get("POSITIVE", 0),
                            "NEGATIVE": sentiment_counts.get("NEGATIVE", 0),
                            "NEUTRAL": sentiment_counts.get("NEUTRAL", 0),
                            "unknown": sentiment_counts.get("unknown", 0),
                        })
                    
                    if overview_data:
                        df_overview = pd.DataFrame(overview_data)
                        df_overview.to_excel(writer, sheet_name='總覽', index=False)
                
                logger.info(f"✅ Excel 已儲存至: {excel_path.resolve()}")
                logger.info(f"   總分頁數: {len(legislator_edges_dict) + 1} (1個總覽 + {len(legislator_edges_dict)}個立委分頁)")
                
            except ImportError:
                logger.warning("pandas 未安裝，無法生成 Excel 檔案。安裝方式：pip install pandas openpyxl")
            except Exception as e:
                logger.error(f"生成 Excel 檔案失敗: {e}")
        
        logger.info(f"\n✅ 完成！總共生成 {len(all_edges)} 條邊")
        
    finally:
        generator.close()


if __name__ == "__main__":
    main()

