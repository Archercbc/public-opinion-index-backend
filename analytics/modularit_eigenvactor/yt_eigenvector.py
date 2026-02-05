#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
YouTube Eigenvector Centrality 計算模組

專門計算用戶的 Eigenvector Centrality 指標，用於找出抱團群體的核心人物。

功能：
1. 計算全網路的 Eigenvector（所有用戶）
2. 計算每位立委子圖的 Eigenvector（各立委的核心用戶）
3. 計算回覆網路的 in-degree / out-degree（判斷相互回覆）

輸出：
- outputs/eigenvector/youtube_eigenvector_results.xlsx
  - Sheet 1: 全台跨立委討論的核心用戶排行榜（Top 1000）
  - Sheet 2: 每位立委的核心用戶（Eigenvector Top 20）

使用方式：
  python backend/analytics/scripts/yt_eigenvector.py --targets 羅智強 鄭麗文
  python backend/analytics/scripts/yt_eigenvector.py --include-events 大罷免
  python backend/analytics/scripts/yt_eigenvector.py --output outputs/eigenvector/custom_output.xlsx
"""

import argparse
import json
import logging
from pathlib import Path
from typing import Dict, List, Any, Optional, Set, Tuple, Callable
from collections import defaultdict

import networkx as nx
import numpy as np

try:
    from scipy.sparse import csr_matrix
    from scipy.sparse.linalg import eigs, eigsh
    SCIPY_AVAILABLE = True
except ImportError:
    SCIPY_AVAILABLE = False
    eigsh = None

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
    logging.warning("pymongo 未安裝，無法從 MongoDB 載入用戶情感標籤")

# 設定日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# 專案根目錄
_project_root = Path(__file__).parent.parent.parent.parent  # scripts -> analytics -> backend -> project_root


class YouTubeEigenvectorAnalyzer:
    """
    YouTube Eigenvector Centrality 計算器
    
    功能：
    - 從 YouTube JSON 檔案讀取留言和回覆資料
    - 從 MongoDB 載入用戶情感標籤
    - 建立共現圖和回覆圖
    - 計算 Eigenvector Centrality（全網路和各立委子圖）
    - 計算回覆網路的 in-degree / out-degree
    """
    
    def __init__(
        self,
        backup_dir: Optional[str] = None,
        mongo_uri: str = "mongodb://localhost:27017/",
        db_name: str = "legislator_recall",
    ) -> None:
        """
        初始化分析器
        
        參數：
        - backup_dir: YouTube JSON 資料目錄路徑
        - mongo_uri: MongoDB 連線字串
        - db_name: MongoDB 資料庫名稱
        """
        # 處理備份目錄路徑
        if backup_dir is None:
            # 使用預設路徑：專案根目錄/backend/backups/data/youtube
            backup_dir = _project_root / "backend" / "backups" / "data" / "youtube"
        else:
            # 如果提供的是相對路徑，從專案根目錄開始
            if not Path(backup_dir).is_absolute():
                backup_dir = _project_root / backup_dir
            else:
                backup_dir = Path(backup_dir)
        self.backup_dir = Path(backup_dir)
        logger.debug(f"備份目錄設定為: {self.backup_dir} (絕對路徑: {self.backup_dir.resolve()})")
        
        # MongoDB 連線參數
        self.mongo_uri = mongo_uri
        self.db_name = db_name
        self.client: Optional[MongoClient] = None
        self.db = None
        
        # 用戶情感標籤快取
        self.user_sentiments: Dict[str, str] = {}
    
    def _load_user_sentiments(
        self, 
        targets: Optional[List[str]] = None,
        include_events: Optional[List[str]] = None
    ) -> None:
        """
        從 MongoDB 載入用戶情感標籤
        
        參數：
        - targets: 目標立委名稱列表
        - include_events: 要包含的事件列表（例如：["大罷免"]）
        """
        if not MONGO_AVAILABLE:
            logger.warning("pymongo 未安裝，無法載入用戶情感標籤")
            return
        
        if self.client is None:
            try:
                self.client = MongoClient(self.mongo_uri)
                self.db = self.client[self.db_name]
            except Exception as e:
                logger.warning(f"無法連接到 MongoDB: {e}")
                return
        
        coll = self.db["crawler_data"]
        query = {"platform": "youtube"}
        
        # 建立所有要查詢的目標列表（立委 + 事件）
        all_targets = []
        if targets:
            all_targets.extend(targets)
        if include_events:
            all_targets.extend(include_events)
        
        if all_targets:
            # 如果指定目標，只載入相關的情感標籤（包含立委和事件）
            query["target"] = {"$in": all_targets}
        
        logger.info(f"從 MongoDB 載入用戶情感標籤（目標：{all_targets if all_targets else '全部'}）...")
        count = 0
        for doc in coll.find(query, {"user_name": 1, "情感標籤": 1}):
            user_name = doc.get("user_name", "").strip()
            sentiment = doc.get("情感標籤", "").strip().upper()
            if user_name and sentiment in ["POSITIVE", "NEGATIVE", "NEUTRAL"]:
                self.user_sentiments[user_name] = sentiment
                count += 1
        
        logger.info(f"✅ 載入 {count} 筆用戶情感標籤")
    
    def _load_youtube_json_files(
        self, 
        targets: Optional[List[str]] = None,
        target_type: str = "legislator"
    ) -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
        """讀取 YouTube JSON 檔案"""
        data_dir = self.backup_dir / target_type
        
        if not data_dir.exists():
            logger.warning(f"資料目錄不存在: {data_dir}")
            return [], {}
        
        all_data = []
        file_to_legislator = {}
        
        if targets:
            for target in targets:
                json_file = data_dir / f"{target}.json"
                if json_file.exists():
                    try:
                        with open(json_file, 'r', encoding='utf-8') as f:
                            data = json.load(f)
                            video_list = data if isinstance(data, list) else [data]
                            all_data.extend(video_list)
                            file_to_legislator[str(json_file)] = target
                    except Exception as e:
                        logger.error(f"讀取 {json_file} 失敗: {e}")
        else:
            for json_file in data_dir.glob("*.json"):
                try:
                    legislator_name = json_file.stem
                    with open(json_file, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                        video_list = data if isinstance(data, list) else [data]
                        all_data.extend(video_list)
                        file_to_legislator[str(json_file)] = legislator_name
                except Exception as e:
                    logger.error(f"讀取 {json_file} 失敗: {e}")
        
        logger.info(f"✅ 讀取 {len(all_data)} 支影片的資料")
        return all_data, file_to_legislator
    
    def _normalize_username(self, username: str) -> str:
        """標準化用戶名"""
        if not username:
            return ""
        return username.strip()

    def _process_nested_replies(
        self,
        replies: List[Dict[str, Any]],
        callback: Callable[[Dict[str, Any], Optional[str]], None],
        parent_user: Optional[str] = None
    ) -> None:
        """
        遞歸處理多層次回復結構
        
        參數：
        - replies: 回復列表（可以是第一層回復或嵌套回復）
        - callback: 處理每個回復的回調函數，簽名為 (reply_dict, parent_user) -> None
        - parent_user: 父回復的用戶名（用於建立回復關係）
        
        功能：
        - 遞歸遍歷所有層級的回復
        - 對每個回復調用 callback 函數
        - 支援多層嵌套結構（每個回復可以包含 '回覆' 欄位）
        
        結構範例：
        - 第一層回復：直接回復主留言
        - 第二層回復：回復第一層回復（在回復的 '回覆' 欄位中）
        - 第三層回復：回復第二層回復（在第二層回復的 '回覆' 欄位中）
        - 以此類推...
        """
        if not replies:
            return
        
        for reply in replies:
            if not isinstance(reply, dict):
                continue
            
            # 處理當前回復
            callback(reply, parent_user)
            
            # 取得當前回復的用戶名（用於子回復的父用戶）
            reply_user_raw = reply.get("回覆留言用戶", "").strip()
            if not reply_user_raw:
                # 嘗試其他可能的欄位名稱
                reply_user_raw = reply.get("回覆留言者", "").strip()
            
            current_reply_user = self._normalize_username(reply_user_raw) if reply_user_raw else None
            
            # 遞歸處理嵌套回復
            nested_replies = reply.get("回覆", [])
            if nested_replies:
                self._process_nested_replies(
                    nested_replies,
                    callback,
                    parent_user=current_reply_user  # 當前回復的用戶成為子回復的父用戶
                )
    
    def _build_cocomment_matrix(
        self,
        videos: List[Dict[str, Any]],
        video_to_legislator: Dict[str, str]
    ) -> Tuple[csr_matrix, List[str], Dict[str, str], Set[str]]:
        """
        建立「用戶-影片」稀疏矩陣 B（高效版本，使用 SVD 避免產生巨大的 A = B @ B.T 矩陣）
        
        邏輯：建立一個「用戶-影片」的稀疏矩陣 B。
        - 舊做法：計算 A = B @ B.T（會產生巨大的用戶×用戶矩陣，導致記憶體爆炸）
        - 新做法：直接對 B 使用 SVD，數學上等同於計算 A 的特徵向量，但記憶體佔用降低 90%
        
        返回：
        - B: 用戶-影片矩陣 (csr_matrix)，形狀為 (用戶數, 影片數)
        - user_list: 用戶列表（對應矩陣索引）
        - node_sentiments: 用戶情感標籤
        - user_nodes: 用戶節點集合
        """
        if not SCIPY_AVAILABLE:
            logger.warning("SciPy 未安裝，無法使用矩陣版本")
            return None, [], {}, set()
        
        node_sentiments = {}
        user_nodes = set()
        video_to_users = defaultdict(set)  # 影片網址 -> 用戶集合
        
        # 1. 收集所有用戶和影片
        all_video_urls = set()
        
        for video in videos:
            video_url = video.get("影片網址", "")
            if not video_url:
                continue
            all_video_urls.add(video_url)
            comments_data = video.get("留言資料", [])
            
            for comment_item in comments_data:
                main_comment = comment_item.get("主留言", {})
                if main_comment:
                    user = self._normalize_username(main_comment.get("用戶名", ""))
                    if user:
                        video_to_users[video_url].add(user)
                        user_nodes.add(user)
                        if user not in node_sentiments:
                            node_sentiments[user] = self.user_sentiments.get(user, "未知")
                
                # 處理回覆
                replies = comment_item.get("回覆", [])
                def process_reply_for_cocomment(reply_dict: Dict[str, Any], parent_user: Optional[str]) -> None:
                    reply_user_raw = reply_dict.get("回覆留言用戶", "").strip()
                    if not reply_user_raw:
                        reply_user_raw = reply_dict.get("回覆留言者", "").strip()
                    reply_user = self._normalize_username(reply_user_raw)
                    if reply_user:
                        video_to_users[video_url].add(reply_user)
                        user_nodes.add(reply_user)
                        if reply_user not in node_sentiments:
                            node_sentiments[reply_user] = self.user_sentiments.get(reply_user, "未知")
                self._process_nested_replies(replies, process_reply_for_cocomment)
        
        # 2. 建立索引映射
        user_list = sorted(list(user_nodes))
        video_list = sorted(list(all_video_urls))
        u_map = {name: i for i, name in enumerate(user_list)}
        v_map = {url: i for i, url in enumerate(video_list)}
        
        # 3. 建立稀疏矩陣 B (User x Video)
        # 🔥 不限制人數：使用 SVD 方法，不需要計算 A = B @ B.T，因此不需要限制人數
        logger.info(f"建立稀疏矩陣 B（{len(user_list):,} 個用戶 × {len(video_list):,} 個影片）...")
        rows, cols = [], []
        for video_url, users in video_to_users.items():
            if video_url not in v_map:
                continue
            v_idx = v_map[video_url]
            for u_name in users:
                if u_name in u_map:
                    rows.append(u_map[u_name])
                    cols.append(v_idx)
        
        B = csr_matrix(([1]*len(rows), (rows, cols)), shape=(len(user_list), len(video_list)))
        logger.info(f"✅ 稀疏矩陣 B 建立完成：{B.shape}，{B.nnz:,} 個非零元素")
        logger.info(f"   使用 SVD 方法，不會計算 A = B @ B.T，記憶體佔用降低 90%")
        return B, user_list, node_sentiments, user_nodes
    
    def _build_cocomment_graph_fast(
        self,
        videos: List[Dict[str, Any]],
        video_to_legislator: Dict[str, str]
    ) -> Tuple[nx.Graph, Dict[str, str], Set[str]]:
        """
        使用矩陣運算建立共現圖（高效版本，用於立委子圖）
        
        注意：全網路應使用 _build_cocomment_matrix 直接回傳矩陣，此函數僅用於需要 NetworkX 圖的子圖分析。
        """
        if not SCIPY_AVAILABLE:
            logger.warning("SciPy 未安裝，回退到迴圈版本")
            return self._build_cocomment_graph(videos, video_to_legislator)
        
        # 使用矩陣版本建立 B 矩陣
        B, user_list, node_sentiments, user_nodes = self._build_cocomment_matrix(videos, video_to_legislator)
        
        if B is None:
            return self._build_cocomment_graph(videos, video_to_legislator)
        
        # 計算 A = B @ B.T（只針對這個立委的子集，不會產生巨大矩陣）
        A = B @ B.T
        A.setdiag(0)  # 移除自環
        
        # 僅在需要 NetworkX 圖時才轉換（例如立委子圖）
        # 🔥 記憶體優化：使用 NetworkX 內建的高速轉換，避免 for 迴圈記憶體爆炸
        logger.info("將稀疏矩陣轉換為 NetworkX 圖（僅用於子圖分析）...")
        try:
            # 使用 NetworkX 內建的高速轉換（比 for 迴圈快 50 倍以上）
            if hasattr(nx, 'from_scipy_sparse_array'):
                graph = nx.from_scipy_sparse_array(A, create_using=nx.Graph, edge_attribute='weight')
            else:
                # 舊版本使用 from_scipy_sparse_matrix
                graph = nx.from_scipy_sparse_matrix(A, create_using=nx.Graph, edge_attribute='weight')
            
            # 映射節點名稱（從索引映射到用戶名）
            mapping = {i: user_list[i] for i in range(len(user_list))}
            graph = nx.relabel_nodes(graph, mapping)
            
            logger.info(f"✅ 共現圖建圖完成（矩陣運算版本，使用 NetworkX 內建轉換）：{len(user_nodes):,} 個用戶節點，{graph.number_of_edges():,} 條邊")
        except Exception as e:
            logger.warning(f"使用 NetworkX 內建轉換失敗: {e}，回退到 for 迴圈方法（可能較慢）")
            # 回退到 for 迴圈方法（僅用於小規模資料）
            graph = nx.Graph()
            graph.add_nodes_from(user_list)
            coo = A.tocoo()
            for i, j, weight in zip(coo.row, coo.col, coo.data):
                if i < j:  # 只處理上三角矩陣（無向圖）
                    graph.add_edge(user_list[i], user_list[j], weight=int(weight))
            logger.info(f"✅ 共現圖建圖完成（矩陣運算版本，使用 for 迴圈）：{len(user_nodes):,} 個用戶節點，{graph.number_of_edges():,} 條邊")
        return graph, node_sentiments, user_nodes
    
    def _build_cocomment_graph(
        self,
        videos: List[Dict[str, Any]],
        video_to_legislator: Dict[str, str]
    ) -> Tuple[nx.Graph, Dict[str, str], Set[str]]:
        """
        建立共現圖（無向圖）- 使用矩陣運算版本（高效）
        
        🔥 更新：優先使用矩陣運算版本，如果 SciPy 不可用則回退到迴圈版本
        
        返回：
        - graph: 共現圖
        - node_sentiments: 用戶情感標籤
        - user_nodes: 用戶節點集合
        """
        # 優先使用矩陣運算版本
        return self._build_cocomment_graph_fast(videos, video_to_legislator)
    
    def _build_cocomment_graph_from_mongodb(
        self,
        graph: nx.Graph,
        node_sentiments: Dict[str, str],
        user_nodes: Set[str],
        video_to_legislator: Dict[str, str]
    ) -> None:
        """
        從 MongoDB comments_history 建立共現圖
        
        Args:
            graph: 圖對象（會修改）
            node_sentiments: 情感標籤字典（會修改）
            user_nodes: 用戶節點集合（會修改）
            video_to_legislator: 影片到立委的映射（用於過濾）
        """
        if self.db is None:
            return
        
        coll = self.db["crawler_data"]
        
        # 🔥 按立委分組處理（因為共現圖是按立委建立的）
        legislators = set(video_to_legislator.values()) if video_to_legislator else set()
        
        for legislator_name in legislators:
            query = {
                "target": legislator_name,
                "target_type": "legislator",
                "platform": "youtube",
                "comments_history": {"$exists": True, "$ne": []}
            }
            
            # 收集該立委下的所有用戶（從 comments_history）
            legislator_users = set()
            
            for doc in coll.find(query, {"user_name": 1, "comments_history": 1, "情感標籤": 1}):
                user_name = doc.get("user_name", "").strip()
                if not user_name:
                    continue
                
                comments_history = doc.get("comments_history", [])
                if not comments_history:
                    continue
                
                normalized_user = self._normalize_username(user_name)
                if normalized_user:
                    legislator_users.add(normalized_user)
                    user_nodes.add(normalized_user)
                    
                    # 載入情感標籤
                    if normalized_user not in node_sentiments:
                        sentiment = doc.get("情感標籤", "").strip().upper()
                        node_sentiments[normalized_user] = self.user_sentiments.get(normalized_user, sentiment if sentiment in ["POSITIVE", "NEGATIVE", "NEUTRAL"] else "未知")
                
                # 處理回覆關係中的用戶
                for comment in comments_history:
                    reply_path = comment.get("reply_path", [])
                    if reply_path:
                        # 回覆關係：找到父用戶
                        parent_info = reply_path[0]
                        parent_user_name = parent_info.get("user_name", "").strip()
                        if parent_user_name:
                            parent_user = self._normalize_username(parent_user_name)
                            if parent_user:
                                legislator_users.add(parent_user)
                                user_nodes.add(parent_user)
                                
                                if parent_user not in node_sentiments:
                                    node_sentiments[parent_user] = self.user_sentiments.get(parent_user, "未知")
            
            # 在該立委下留言的所有用戶之間建立邊
            legislator_users_list = list(legislator_users)
            for i, u in enumerate(legislator_users_list):
                for v in legislator_users_list[i+1:]:
                    if graph.has_edge(u, v):
                        graph[u][v]['weight'] += 1
                    else:
                        graph.add_edge(u, v, weight=1)
    
    def _build_reply_graph(
        self,
        videos: List[Dict[str, Any]],
        video_to_legislator: Dict[str, str]
    ) -> Tuple[nx.DiGraph, Dict[str, str]]:
        """
        建立回覆圖（有向圖）
        
        返回：
        - graph: 回覆圖（有向）
        - node_sentiments: 用戶情感標籤
        """
        graph = nx.DiGraph()
        node_sentiments = {}
        
        # 🔥 優先從 MongoDB 讀取 comments_history
        if self.db is not None:
            self._build_reply_graph_from_mongodb(graph, node_sentiments, video_to_legislator)
        
        # 🔥 從 JSON 檔案讀取（向後兼容）
        for video in videos:
            comments_data = video.get("留言資料", [])
            
            for comment_item in comments_data:
                main_comment = comment_item.get("主留言", {})
                if not main_comment:
                    continue
                
                main_user = self._normalize_username(main_comment.get("用戶名", ""))
                if not main_user:
                    continue
                
                if main_user not in node_sentiments:
                    node_sentiments[main_user] = self.user_sentiments.get(main_user, "未知")
                
                # 處理回覆（遞歸處理多層次回復）
                replies = comment_item.get("回覆", [])
                
                def process_reply_for_reply_graph(reply_dict: Dict[str, Any], parent_user: Optional[str]) -> None:
                    """處理回復，建立回復關係邊"""
                    reply_user_raw = reply_dict.get("回覆留言用戶", "").strip()
                    if not reply_user_raw:
                        reply_user_raw = reply_dict.get("回覆留言者", "").strip()
                    reply_user = self._normalize_username(reply_user_raw)
                    
                    if not reply_user:
                        return
                    
                    if reply_user not in node_sentiments:
                        node_sentiments[reply_user] = self.user_sentiments.get(reply_user, "未知")
                    
                    # 建立回復邊（user → user）
                    # 如果 parent_user 存在，回復 parent_user；否則回復主留言者
                    target_user = parent_user if parent_user else main_user
                    
                    if reply_user != target_user:
                        # 建立有向邊：reply_user → target_user
                        if graph.has_edge(reply_user, target_user):
                            graph[reply_user][target_user]['weight'] += 1
                        else:
                            graph.add_edge(reply_user, target_user, weight=1)
                
                self._process_nested_replies(replies, process_reply_for_reply_graph)
        
        logger.info(f"✅ 回覆圖建圖完成：{graph.number_of_nodes()} 個用戶節點，{graph.number_of_edges()} 條回覆邊")
        return graph, node_sentiments
    
    def _build_reply_graph_from_mongodb(
        self,
        graph: nx.DiGraph,
        node_sentiments: Dict[str, str],
        video_to_legislator: Dict[str, str]
    ) -> None:
        """
        從 MongoDB comments_history 建立回覆圖
        
        Args:
            graph: 圖對象（會修改）
            node_sentiments: 情感標籤字典（會修改）
            video_to_legislator: 影片到立委的映射（用於過濾）
        """
        if self.db is None:
            return
        
        coll = self.db["crawler_data"]
        
        # 🔥 按立委分組處理
        legislators = set(video_to_legislator.values()) if video_to_legislator else set()
        
        for legislator_name in legislators:
            query = {
                "target": legislator_name,
                "target_type": "legislator",
                "platform": "youtube",
                "comments_history": {"$exists": True, "$ne": []}
            }
            
            for doc in coll.find(query, {"user_name": 1, "comments_history": 1, "情感標籤": 1}):
                user_name = doc.get("user_name", "").strip()
                if not user_name:
                    continue
                
                comments_history = doc.get("comments_history", [])
                if not comments_history:
                    continue
                
                current_user = self._normalize_username(user_name)
                if not current_user:
                    continue
                
                # 載入情感標籤
                if current_user not in node_sentiments:
                    sentiment = doc.get("情感標籤", "").strip().upper()
                    node_sentiments[current_user] = self.user_sentiments.get(current_user, sentiment if sentiment in ["POSITIVE", "NEGATIVE", "NEUTRAL"] else "未知")
                
                # 處理每個留言的回覆關係
                for comment in comments_history:
                    reply_path = comment.get("reply_path", [])
                    if reply_path:
                        # 回覆關係：找到父用戶
                        parent_info = reply_path[0]
                        parent_user_name = parent_info.get("user_name", "").strip()
                        if parent_user_name:
                            parent_user = self._normalize_username(parent_user_name)
                            if parent_user and parent_user != current_user:
                                # 載入父用戶的情感標籤
                                if parent_user not in node_sentiments:
                                    node_sentiments[parent_user] = self.user_sentiments.get(parent_user, "未知")
                                
                                # 建立有向邊：回覆者 -> 被回覆者
                                if graph.has_edge(current_user, parent_user):
                                    graph[current_user][parent_user]['weight'] += 1
                                else:
                                    graph.add_edge(current_user, parent_user, weight=1)
    
    def _calculate_pagerank_from_matrix(
        self,
        B: csr_matrix,
        user_list: List[str],
        damping: float = 0.85,
        max_iter: int = 30,  # 🔥 降低迭代次數：對於 28 萬人的網路，30 次迭代通常已足夠看清排名趨勢
        tol: float = 1e-06
    ) -> Dict[str, float]:
        """
        直接從 B 矩陣計算 PageRank（高效版本，避免產生巨大的 A = B @ B.T 矩陣）
        
        PageRank 公式：PR(v) = (1-d)/N + d * Σ(PR(u) / L(u))
        - d: 阻尼係數（通常 0.85）
        - N: 節點總數
        - L(u): 節點 u 的出度
        
        對於無向圖（共現矩陣），我們將其視為雙向有向圖（每個邊變成雙向）。
        使用 B @ (B.T @ x) 的方式計算，避免產生巨大的 A 矩陣。
        
        參數：
        - B: 用戶-影片矩陣 (csr_matrix)，形狀為 (用戶數, 影片數)
        - user_list: 用戶列表（對應矩陣索引）
        - damping: 阻尼係數（預設 0.85）
        - max_iter: 最大迭代次數
        - tol: 收斂閾值
        
        返回：
        - Dict[str, float]: 用戶名 -> PageRank 分數
        """
        import time
        start_time = time.time()
        n = B.shape[0]
        
        logger.info(f"開始從 B 矩陣計算 PageRank（用戶數: {n:,}，影片數: {B.shape[1]:,}，最大迭代 {max_iter} 次）...")
        
        try:
            # 計算每個節點的出度（對於無向圖，出度 = 入度 = 度數）
            # 出度 = B 矩陣每行的總和（該用戶出現在多少影片中）
            out_degrees = np.array(B.sum(axis=1)).flatten()  # 每行的總和（出度）
            
            # 避免除零錯誤（孤立節點）
            out_degrees[out_degrees == 0] = 1
            
            # 初始化 PageRank 向量（均勻分佈）
            pagerank = np.ones(n, dtype=np.float64) / n
            
            # 迭代計算 PageRank
            # 使用 B @ (B.T @ x) 的方式，避免產生巨大的 A = B @ B.T 矩陣
            final_iteration = max_iter
            for iteration in range(max_iter):
                # 計算 A @ pagerank = B @ (B.T @ pagerank)，但需要正規化
                # 先計算 B.T @ pagerank（得到影片的權重）
                video_weights = B.T @ pagerank
                
                # 再計算 B @ video_weights（得到用戶的權重）
                user_weights = B @ video_weights
                
                # 正規化：除以出度
                user_weights = user_weights / out_degrees
                
                # PageRank 更新公式：PR_new = (1-d)/N + d * T @ PR_old
                pagerank_new = (1 - damping) / n + damping * user_weights
                
                # 檢查收斂
                diff = np.linalg.norm(pagerank_new - pagerank)
                if diff < tol:
                    final_iteration = iteration + 1
                    logger.info(f"PageRank 收斂於第 {final_iteration} 次迭代（誤差: {diff:.2e}）")
                    break
                
                pagerank = pagerank_new
            
            # 正規化（確保總和為 1）
            pagerank_sum = pagerank.sum()
            if pagerank_sum > 0:
                pagerank = pagerank / pagerank_sum
            
            # 轉換回字典
            result = {user_list[i]: float(pagerank[i]) for i in range(n)}
            
            elapsed = time.time() - start_time
            logger.info(f"✅ PageRank 計算完成（{final_iteration} 次迭代），耗時 {elapsed:.1f} 秒")
            return result
            
        except Exception as e:
            logger.error(f"從 B 矩陣計算 PageRank 失敗: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return {user: 0.0 for user in user_list}
    
    def _calculate_eigenvector_from_matrix(
        self,
        B: csr_matrix,
        user_list: List[str]
    ) -> Dict[str, float]:
        """
        使用矩陣向量冪律迭代法 (Power Iteration on B) 計算 Eigenvector。
        
        🔥 直接改用 Power Iteration，不要用 svds
        因為 svds 在處理不連通的 28 萬人矩陣時極度不穩定，會報 Initialize Error
        
        核心邏輯：利用矩陣分解特性計算特徵向量
        優點：不產生巨大的 B@B.T，不當機，不報 Initialize Error
        
        這在數學上等同於計算 BB^T 的特徵向量，但記憶體佔用極低（降低 90%）。
        共現矩陣 A = B @ B^T 的最大特徵向量，通過 B @ (B.T @ x) 迭代計算。
        
        參數：
        - B: 用戶-影片矩陣 (csr_matrix)，形狀為 (用戶數, 影片數)
        - user_list: 用戶列表（對應矩陣索引）
        
        返回：
        - Dict[str, float]: 用戶名 -> Eigenvector 分數
        """
        # 🔥 直接改用 Power Iteration，不要用 svds
        # 因為 svds 在處理不連通的 28 萬人矩陣時極度不穩定
        return self._power_iteration_on_B(B, user_list, max_iter=100, tol=1e-6)
    
    def _power_iteration_on_B(
        self,
        B: csr_matrix,
        user_list: List[str],
        max_iter: int = 100,
        tol: float = 1e-6
    ) -> Dict[str, float]:
        """
        直接利用 B 和 B.T 進行迭代，永遠不會產生巨大的 A = B @ B.T 矩陣。
        
        原理：A @ x = (B @ B.T) @ x = B @ (B.T @ x)
        這樣計算永遠只會產生向量，不會產生巨大矩陣。
        
        優點：比 SciPy 的 svds 更穩定，不會報 Initialize Error
        """
        import time
        start_time = time.time()
        n = B.shape[0]
        
        logger.info(f"開始 Power Iteration on B（用戶數: {n:,}，影片數: {B.shape[1]:,}，最大迭代: {max_iter}）...")
        
        # 初始化向量（隨機，L2 正規化）
        np.random.seed(42)  # 確保可重現性
        x = np.random.rand(n).astype(np.float64)
        x /= np.linalg.norm(x)
        
        # 迭代計算
        for i in range(max_iter):
            x_last = x.copy()
            
            # 分步運算，確保不產生 A 矩陣
            # A @ x 等於 B @ (B.T @ x)
            # 這樣計算永遠只會產生向量，不會產生巨大矩陣
            tmp = B.T @ x
            x = B @ tmp
            
            # L2 正規化（防止數值爆炸）
            norm = np.linalg.norm(x)
            if norm > 0:
                x /= norm
            else:
                # 如果向量變成零向量，重新初始化
                x = np.random.rand(n).astype(np.float64)
                x /= np.linalg.norm(x)
                continue
            
            # 檢查收斂
            diff = np.linalg.norm(x - x_last)
            if diff < tol:
                logger.info(f"✅ Power Iteration 在第 {i+1} 次迭代收斂（誤差: {diff:.2e}）")
                break
            
            # 🔥 物理保護：每 5 次迭代休息一下，讓 CPU 降溫，防止主機板斷電保護
            if i > 0 and i % 5 == 0:
                time.sleep(0.05)
        
        # 確保所有值為正（Eigenvector Centrality 要求非負）
        x = np.abs(x)
        
        # 再次正規化
        norm = np.linalg.norm(x)
        if norm > 0:
            x /= norm
        else:
            x = np.ones(n, dtype=np.float64) / np.sqrt(n)
        
        elapsed = time.time() - start_time
        logger.info(f"✅ Power Iteration on B 計算完成，耗時 {elapsed:.1f} 秒")
        return {user_list[i]: float(x[i]) for i in range(n)}
    
    def _calculate_eigenvector_centrality(
        self,
        graph: nx.Graph,
        weight: str = 'weight',
        max_iter: int = 1000
    ) -> Dict[str, float]:
        """
        計算 Eigenvector Centrality（優化版：使用 SciPy 稀疏矩陣）
        
        公式：A × x = λ × x
        - A：鄰接矩陣（A_ij = 用戶 i 和用戶 j 的回覆次數總和）
        - x：特徵向量（Eigenvector），即中心性分數
        - λ：最大特徵值（用於正規化）
        
        計算原理：
        - 一個節點的重要性，不僅取決於它連接了多少節點，更取決於它連接的節點本身有多重要
        - 使用迭代方法：x_i^(t+1) = (1/λ_max) × Σ_j A_ij × x_j^(t)
        - 正規化：使用 L2 正規化（而非總和正規化），這樣不同規模的圖可以比較相對重要性
        
        優化策略：
        1. 對於大型圖（>5萬節點，>100萬邊），使用 SciPy 稀疏矩陣（快 5-10 倍，記憶體減少 90%）
        2. 對於小型圖，使用 NetworkX 標準方法（更簡單）
        3. 如果 SciPy 不可用，自動回退到 NetworkX
        
        詳細方法論請參考：backend/analytics/docs/eigenvector_calculation_methodology.md
        """
        import time
        start_time = time.time()
        num_nodes = graph.number_of_nodes()
        num_edges = graph.number_of_edges()
        
        logger.info(f"開始計算 Eigenvector Centrality（{num_nodes:,} 個節點，{num_edges:,} 條邊）...")
        
        try:
            # 對於大型圖，嘗試使用 SciPy 稀疏矩陣（更快）
            if SCIPY_AVAILABLE and num_nodes > 50000 and num_edges > 1000000:
                logger.info("檢測到大型圖，使用 SciPy 稀疏矩陣計算（更快）...")
                
                try:
                    # 建立節點到索引的映射
                    nodes = list(graph.nodes())
                    node_to_idx = {node: i for i, node in enumerate(nodes)}
                    
                    # 建立稀疏鄰接矩陣
                    n = len(nodes)
                    row_indices = []
                    col_indices = []
                    data = []
                    
                    logger.info("建立稀疏鄰接矩陣...")
                    for u, v, d in graph.edges(data=True):
                        i = node_to_idx[u]
                        j = node_to_idx[v]
                        w = d.get(weight, 1.0)
                        row_indices.append(i)
                        col_indices.append(j)
                        data.append(w)
                        # 無向圖，添加對稱邊
                        if not graph.is_directed():
                            row_indices.append(j)
                            col_indices.append(i)
                            data.append(w)
                    
                    # 建立稀疏矩陣
                    logger.info("建立 CSR 稀疏矩陣...")
                    adj_matrix = csr_matrix((data, (row_indices, col_indices)), shape=(n, n))
                    
                    # 計算最大特徵值和對應的特徵向量
                    # k=1：只計算最大特徵值
                    # which='LM'：最大模（Largest Magnitude）
                    # maxiter：最大迭代次數（對於大型圖，200 次通常足夠）
                    logger.info("計算最大特徵值和特徵向量...")
                    max_iter_sparse = min(200, max_iter)  # SciPy 的 maxiter 通常不需要太多
                    eigenvalues, eigenvectors = eigs(
                        adj_matrix, 
                        k=1, 
                        which='LM', 
                        maxiter=max_iter_sparse
                    )
                    
                    # 提取特徵向量（取實部，因為特徵值可能是複數）
                    eigenvector = np.real(eigenvectors[:, 0])
                    
                    # 正規化（確保所有值為正）
                    eigenvector = np.abs(eigenvector)
                    
                    # 重要：使用 L2 正規化（而非總和正規化），這樣不同規模的圖可以比較
                    # L2 正規化：eigenvector = eigenvector / ||eigenvector||_2
                    # 這樣可以保持相對重要性，而不受圖規模影響
                    eigenvector_norm = np.linalg.norm(eigenvector)
                    if eigenvector_norm > 0:
                        eigenvector = eigenvector / eigenvector_norm
                    else:
                        # 如果範數為 0，設為均勻分佈（L2 正規化）
                        eigenvector = np.ones(n) / np.sqrt(n)
                    
                    # 轉換回字典
                    result = {nodes[i]: float(eigenvector[i]) for i in range(n)}
                    
                    elapsed = time.time() - start_time
                    logger.info(f"✅ Eigenvector Centrality 計算完成（使用 SciPy 稀疏矩陣），耗時 {elapsed:.1f} 秒")
                    return result
                    
                except Exception as e:
                    logger.warning(f"SciPy 稀疏矩陣計算失敗: {e}，改用 NetworkX 標準方法")
                    logger.debug(f"錯誤詳情: {type(e).__name__}: {str(e)}")
                    # 繼續使用 NetworkX 方法
            
            # 回退到 NetworkX 標準方法
            logger.info("使用 NetworkX 標準方法計算...")
            
            # 對於大型圖，減少迭代次數（通常 50-100 次就收斂了）
            if num_nodes > 100000:
                max_iter_optimized = min(200, max_iter)
                logger.info(f"檢測到超大型圖，減少迭代次數至 {max_iter_optimized}")
            else:
                max_iter_optimized = max_iter
            
            if isinstance(graph, nx.DiGraph):
                eigenvector = nx.eigenvector_centrality(
                    graph, 
                    weight=weight, 
                    max_iter=max_iter_optimized,
                    tol=1e-6
                )
            else:
                eigenvector = nx.eigenvector_centrality(
                    graph, 
                    weight=weight, 
                    max_iter=max_iter_optimized,
                    tol=1e-6
                )
            
            elapsed = time.time() - start_time
            logger.info(f"✅ Eigenvector Centrality 計算完成（使用 NetworkX），耗時 {elapsed:.1f} 秒")
            return eigenvector
            
        except Exception as e:
            logger.error(f"計算 Eigenvector Centrality 失敗: {e}")
            import traceback
            logger.debug(traceback.format_exc())
            return {node: 0.0 for node in graph.nodes()}
    
    def analyze_all_network(
        self,
        targets: Optional[List[str]] = None,
        target_type: str = "legislator",
        include_events: Optional[List[str]] = None
    ) -> Dict[str, Any]:
        """
        分析全網路（整合所有立委 + 指定事件）
        
        參數：
        - targets: 目標立委名稱列表
        - target_type: 目標類型（"legislator"/"politician"/"event"）
        - include_events: 要包含的事件列表（例如：["大罷免"]），None 則預設包含「大罷免」
        
        返回：
        - cocomment_graph: 共現圖
        - reply_graph: 回覆圖
        - node_sentiments: 用戶情感標籤
        - user_attributes: 用戶屬性（參與哪些立委/事件）
        - user_comment_stats: 用戶留言統計
        - eigenvector_cocomment: 共現圖的 Eigenvector
        - reply_in_degree: 回覆圖的 in-degree
        - reply_out_degree: 回覆圖的 out-degree
        """
        logger.info("="*60)
        logger.info("開始全網路 Eigenvector 分析...")
        logger.info("="*60)
        
        # 1. 預設包含「大罷免」事件（如果未指定則自動包含）
        if include_events is None:
            include_events = ["大罷免"]
        
        # 2. 載入用戶情感標籤（包含立委和事件）
        self._load_user_sentiments(targets, include_events)
        
        # 3. 讀取立委資料
        all_data, file_to_legislator = self._load_youtube_json_files(targets, target_type)
        
        # 4. 同時讀取事件資料
        if include_events:
            logger.info(f"同時讀取事件資料：{include_events}")
            event_data, event_file_map = self._load_youtube_json_files(include_events, "event")
            all_data.extend(event_data)
            file_to_legislator.update(event_file_map)
        
        if not all_data:
            logger.warning("沒有資料可分析")
            return None
        
        # 4. 建立影片網址到立委/事件的映射
        video_to_legislator = {}
        
        # 讀取立委資料的映射
        legislator_dir = self.backup_dir / target_type
        if targets:
            for target in targets:
                json_file = legislator_dir / f"{target}.json"
                if json_file.exists():
                    try:
                        with open(json_file, 'r', encoding='utf-8') as f:
                            data = json.load(f)
                            video_list = data if isinstance(data, list) else [data]
                            for video_data in video_list:
                                video_url = video_data.get("影片網址", "")
                                if video_url:
                                    video_to_legislator[video_url] = target
                    except Exception as e:
                        logger.error(f"讀取 {json_file} 失敗: {e}")
        else:
            for json_file in legislator_dir.glob("*.json"):
                try:
                    legislator_name = json_file.stem
                    with open(json_file, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                        video_list = data if isinstance(data, list) else [data]
                        for video_data in video_list:
                            video_url = video_data.get("影片網址", "")
                            if video_url:
                                video_to_legislator[video_url] = legislator_name
                except Exception as e:
                    logger.error(f"讀取 {json_file} 失敗: {e}")
        
        # 讀取事件資料的映射
        if include_events:
            event_dir = self.backup_dir / "event"
            for event_name in include_events:
                json_file = event_dir / f"{event_name}.json"
                if json_file.exists():
                    try:
                        with open(json_file, 'r', encoding='utf-8') as f:
                            data = json.load(f)
                            video_list = data if isinstance(data, list) else [data]
                            for video_data in video_list:
                                video_url = video_data.get("影片網址", "")
                                if video_url:
                                    # 如果影片已經在立委映射中，保留立委映射（不覆蓋）
                                    if video_url not in video_to_legislator:
                                        video_to_legislator[video_url] = event_name
                    except Exception as e:
                        logger.error(f"讀取 {json_file} 失敗: {e}")
        
        # 4. 建立共現矩陣（全網路使用矩陣，避免轉換為 NetworkX 圖的效能瓶頸）
        logger.info("建立共現矩陣（全網路使用矩陣版本，高效）...")
        cocomment_matrix, user_list, node_sentiments, user_nodes = self._build_cocomment_matrix(
            all_data, video_to_legislator
        )
        
        # 如果矩陣建立失敗，回退到圖版本
        if cocomment_matrix is None:
            logger.warning("矩陣建立失敗，回退到圖版本...")
            cocomment_graph, node_sentiments, user_nodes = self._build_cocomment_graph(
                all_data, video_to_legislator
            )
            cocomment_matrix = None
        else:
            cocomment_graph = None  # 全網路不需要圖，只保留矩陣
        
        # 5. 建立回覆圖
        logger.info("建立回覆圖...")
        reply_graph, _ = self._build_reply_graph(all_data, video_to_legislator)
        
        # 6. 計算全網路的 Eigenvector Centrality（直接從矩陣計算）
        logger.info("計算全網路的 Eigenvector Centrality（直接從矩陣計算）...")
        if cocomment_matrix is not None:
            eigenvector_cocomment = self._calculate_eigenvector_from_matrix(cocomment_matrix, user_list)
        else:
            eigenvector_cocomment = self._calculate_eigenvector_centrality(cocomment_graph)
        
        # 6.5. 計算共現圖的 PageRank（處理碎片化網路的孤立島嶼問題）
        # PageRank 內建「隨機跳轉」機制，能確保每個小島都能分配到合理的分數
        # 這對於極度碎片化的 YouTube 網路特別重要，避免 Eigenvector 把所有分數都給「連通性最強的那個小島」
        # 🔥 記憶體優化：直接從矩陣計算 PageRank，避免將整個矩陣轉換成 NetworkX 圖（記憶體殺手）
        pagerank_cocomment = {}
        if cocomment_matrix is not None:
            logger.info("計算共現圖的 PageRank（處理碎片化網路，直接從矩陣計算）...")
            try:
                # 直接從稀疏矩陣計算 PageRank，避免記憶體爆炸
                # 🔥 降低迭代次數：對於 28 萬人的網路，30 次迭代通常已足夠看清排名趨勢
                pagerank_cocomment = self._calculate_pagerank_from_matrix(
                    cocomment_matrix, 
                    user_list,
                    damping=0.85,
                    max_iter=30,  # 降低迭代次數，防止硬體過載
                    tol=1e-06
                )
                logger.info(f"✅ 共現圖 PageRank 計算完成（{len(pagerank_cocomment):,} 個用戶）")
            except Exception as e:
                logger.warning(f"共現圖 PageRank 計算失敗: {e}")
                import traceback
                logger.warning(traceback.format_exc())
        elif cocomment_graph is not None:
            # 回退情況：如果只有圖沒有矩陣（理論上不應該發生，但保留作為備用）
            logger.info("計算共現圖的 PageRank（處理碎片化網路，從圖計算）...")
            try:
                # 轉換為有向圖（每個邊變成雙向）
                cocomment_digraph = cocomment_graph.to_directed()
                pagerank_scores = nx.pagerank(cocomment_digraph, weight='weight', max_iter=100, tol=1e-06)
                pagerank_cocomment = pagerank_scores
                logger.info(f"✅ 共現圖 PageRank 計算完成（{len(pagerank_cocomment):,} 個用戶）")
            except Exception as e:
                logger.warning(f"共現圖 PageRank 計算失敗: {e}")
        
        # 7. 計算回覆網路的 PageRank 和 in-degree/out-degree
        reply_pagerank = {}
        reply_in_degree = {}
        reply_out_degree = {}
        if reply_graph:
            logger.info("計算回覆網路的 PageRank...")
            try:
                # 轉換為有向圖（如果原本是無向圖）
                if not reply_graph.is_directed():
                    reply_digraph = nx.DiGraph(reply_graph)
                else:
                    reply_digraph = reply_graph
                
                # 計算 PageRank
                pagerank_scores = nx.pagerank(reply_digraph, weight='weight', max_iter=100, tol=1e-06)
                reply_pagerank = pagerank_scores
                logger.info(f"✅ PageRank 計算完成（{len(reply_pagerank):,} 個用戶）")
            except Exception as e:
                logger.warning(f"PageRank 計算失敗: {e}，只計算 in-degree/out-degree")
            
            # 計算 in-degree 和 out-degree
            for user in reply_graph.nodes():
                if reply_graph.is_directed():
                    reply_in_degree[user] = reply_graph.in_degree(user)
                    reply_out_degree[user] = reply_graph.out_degree(user)
                else:
                    # 如果是無向圖，轉換為有向圖
                    reply_digraph = nx.DiGraph(reply_graph)
                    reply_in_degree[user] = reply_digraph.in_degree(user)
                    reply_out_degree[user] = reply_digraph.out_degree(user)
        
        # 8. 建立用戶屬性映射（每個用戶參與哪些立委、留言統計、留言內容）
        user_attributes = {}
        user_comment_details = defaultdict(lambda: {
            "video_count": set(),  # 參與的影片數
            "video_comment_count": defaultdict(int),  # 每個影片的留言數（用於計算單一影片佔比）
            "total_comments": 0,  # 總留言次數（主留言 + 回覆）
            "main_comments": 0,  # 主留言數
            "replies": 0,  # 回覆數
            "replied_count": 0,  # 被回覆數
            "comment_contents": [],  # 留言內容（保留前 10 條）
            "comment_lengths": [],  # 留言長度（用於計算平均長度）
        })
        
        for video in all_data:
            video_url = video.get("影片網址", "")
            legislator_name = video_to_legislator.get(video_url, "未知")
            
            comments_data = video.get("留言資料", [])
            for comment_item in comments_data:
                main_comment = comment_item.get("主留言", {})
                if main_comment:
                    user_id = self._normalize_username(main_comment.get("用戶名", ""))
                    if user_id and user_id in user_nodes:
                        if user_id not in user_attributes:
                            user_attributes[user_id] = {
                                "legislators": set(),
                                "sentiment": node_sentiments.get(user_id, "未知")
                            }
                        user_attributes[user_id]["legislators"].add(legislator_name)
                        
                        # 統計留言資訊
                        user_comment_details[user_id]["video_count"].add(video_url)
                        user_comment_details[user_id]["video_comment_count"][video_url] += 1
                        user_comment_details[user_id]["total_comments"] += 1
                        user_comment_details[user_id]["main_comments"] += 1
                        
                        # 🔥 延遲處理留言內容：不在此時收集，等確定 Top 1000 後再抓
                        # 這樣可以避免為 28 萬用戶存儲留言內容，節省數 GB 記憶體
                        comment_text = main_comment.get("留言內容", "").strip()
                        if comment_text:
                            # 只收集留言長度（用於計算平均長度），不存留言內容
                            user_comment_details[user_id]["comment_lengths"].append(len(comment_text))
                
                # 處理回覆（遞歸處理多層次回復）
                replies = comment_item.get("回覆", [])
                
                def process_reply_for_stats(reply_dict: Dict[str, Any], parent_user: Optional[str]) -> None:
                    """處理回復，統計回復資訊"""
                    reply_user_raw = reply_dict.get("回覆留言用戶", "").strip()
                    if not reply_user_raw:
                        reply_user_raw = reply_dict.get("回覆留言者", "").strip()
                    reply_user = self._normalize_username(reply_user_raw)
                    
                    if reply_user and reply_user in user_nodes:
                        if reply_user not in user_attributes:
                            user_attributes[reply_user] = {
                                "legislators": set(),
                                "sentiment": node_sentiments.get(reply_user, "未知")
                            }
                        user_attributes[reply_user]["legislators"].add(legislator_name)
                        
                        # 統計回覆資訊
                        user_comment_details[reply_user]["video_count"].add(video_url)
                        user_comment_details[reply_user]["video_comment_count"][video_url] += 1
                        user_comment_details[reply_user]["total_comments"] += 1
                        user_comment_details[reply_user]["replies"] += 1
                        
                        # 🔥 延遲處理回覆內容：不在此時收集，等確定 Top 1000 後再抓
                        reply_text = reply_dict.get("回覆留言內容", "").strip()
                        if not reply_text:
                            reply_text = reply_dict.get("回覆留言", "").strip()
                        if reply_text:
                            # 只收集回覆長度（用於計算平均長度），不存回覆內容
                            user_comment_details[reply_user]["comment_lengths"].append(len(reply_text))
                    
                    # 統計被回覆數（被回復的用戶）
                    target_user = parent_user if parent_user else (main_comment.get("用戶名", "") if main_comment else None)
                    if target_user:
                        target_user_id = self._normalize_username(target_user)
                        if target_user_id and target_user_id in user_nodes:
                            user_comment_details[target_user_id]["replied_count"] += 1
                
                self._process_nested_replies(replies, process_reply_for_stats)
        
        # 轉換集合為列表和計算統計
        for user_id, attrs in user_attributes.items():
            attrs["legislators"] = list(attrs["legislators"])
        
        # 轉換 user_comment_details 的集合為數字，並計算異常行為標註
        user_comment_stats = {}
        for user_id, details in user_comment_details.items():
            video_count = len(details["video_count"])
            total_comments = details["total_comments"]
            
            # 計算單一影片佔比（最大單一影片留言數 / 總留言數）
            video_comment_counts = list(details["video_comment_count"].values())
            max_single_video_comments = max(video_comment_counts) if video_comment_counts else 0
            single_video_ratio = max_single_video_comments / total_comments if total_comments > 0 else 0.0
            
            # 計算留言/影片比（總留言次數 / 參與影片數）
            comments_per_video = total_comments / video_count if video_count > 0 else 0.0
            
            # 計算 In/Out Ratio（in-degree / out-degree），設定封頂值 100（被關注倍率）
            in_deg = reply_in_degree.get(user_id, 0)
            out_deg = reply_out_degree.get(user_id, 0)
            if out_deg > 0:
                in_out_ratio = min(in_deg / out_deg, 100.0)  # 封頂值 100
            elif in_deg > 0:
                in_out_ratio = 100.0  # 被關注倍率（無限大時設為 100）
            else:
                in_out_ratio = 0.0
            
            # 計算互動廣度（參與立委數 / 留言影片數）
            # 正常用戶：在 3 支影片留 5 則言 → 係數約 0.6
            # 網軍帳號：在 1 位立委的 1 支影片留 500 則言 → 係數趨近 0（極度集中）
            # KOL 帳號：在 10 位立委的 50 支影片留 50 則言 → 係數較高且穩定
            legislator_count = len(user_attributes.get(user_id, {}).get("legislators", []))
            interaction_breadth = legislator_count / video_count if video_count > 0 else 0.0
            
            user_comment_stats[user_id] = {
                "video_count": video_count,
                "total_comments": total_comments,
                "main_comments": details["main_comments"],
                "replies": details["replies"],
                "replied_count": details["replied_count"],
                # 🔥 延遲處理留言內容：不在此時存儲，等確定 Top 1000 後再抓
                # "comment_contents": details["comment_contents"][:10],  # 移除：避免為 28 萬用戶存儲留言內容
                "avg_comment_length": sum(details["comment_lengths"]) / len(details["comment_lengths"]) if details["comment_lengths"] else 0,
                "single_video_ratio": single_video_ratio,  # 單一影片佔比
                "comments_per_video": comments_per_video,  # 留言/影片比
                "in_out_ratio": in_out_ratio,  # In/Out Ratio（被關注倍率，封頂值 100）
                "interaction_breadth": interaction_breadth,  # 互動廣度（參與立委數 / 留言影片數）
            }
        
        result = {
            "cocomment_matrix": cocomment_matrix,  # 新增：用戶-影片矩陣 B（全網路使用，使用 SVD 避免產生巨大的 A = B @ B.T）
            "cocomment_graph": cocomment_graph,  # 保留：用於立委子圖分析
            "user_list": user_list if cocomment_matrix is not None else None,  # 新增：用戶列表（對應矩陣索引）
            "reply_graph": reply_graph,
            "node_sentiments": node_sentiments,
            "user_attributes": user_attributes,
            "user_comment_stats": user_comment_stats,  # 新增：用戶留言統計
            "eigenvector_cocomment": eigenvector_cocomment,
            "pagerank_cocomment": pagerank_cocomment,  # 新增：共現圖的 PageRank（處理碎片化網路）
            "reply_pagerank": reply_pagerank,  # 新增：回覆網路的 PageRank
            "reply_in_degree": reply_in_degree,
            "reply_out_degree": reply_out_degree,
        }
        
        logger.info("✅ 全網路 Eigenvector 分析完成")
        return result
    
    def extract_legislator_eigenvector(
        self,
        all_network_result: Dict[str, Any],
        targets: Optional[List[str]] = None
    ) -> List[Dict[str, Any]]:
        """
        從全網路中提取各立委的 Eigenvector（使用矩陣向量迭代，避免建立 B @ B.T 和 NetworkX 圖）
        
        🔥 核心優化：
        - 絕對不建立 B @ B.T 的實體矩陣（避免 O(N²) 記憶體災難）
        - 絕對不建立 NetworkX 圖（避免 568 萬條邊佔用 RAM）
        - 直接使用 B 矩陣進行矩陣向量迭代：B @ (B.T @ x)
        - 記憶體消耗從 10GB 降到 100MB 以內
        
        返回：
        - 各立委的核心用戶列表（每個立委 Top 20）
        """
        logger.info("從全網路中提取各立委的 Eigenvector（使用矩陣向量迭代）...")
        
        cocomment_matrix = all_network_result.get("cocomment_matrix")  # 這是原始矩陣 B
        user_list = all_network_result.get("user_list")
        user_attributes = all_network_result.get("user_attributes", {})
        node_sentiments = all_network_result.get("node_sentiments", {})
        reply_pagerank = all_network_result.get("reply_pagerank", {})
        reply_in_degree = all_network_result.get("reply_in_degree", {})
        reply_out_degree = all_network_result.get("reply_out_degree", {})
        
        if cocomment_matrix is None or user_list is None:
            logger.warning("全網路結果中沒有共現矩陣，無法進行高效分析")
            return []
        
        # 建立用戶名到索引的映射
        user_to_idx = {user: i for i, user in enumerate(user_list)}
        
        # 按立委分組用戶
        legislator_users = defaultdict(list)
        for user, attrs in user_attributes.items():
            for legislator in attrs.get("legislators", []):
                if legislator != "大罷免":  # 排除純事件標籤
                    legislator_users[legislator].append(user)
        
        if targets:
            legislator_users = {k: v for k, v in legislator_users.items() if k in targets}
        
        logger.info(f"找到 {len(legislator_users)} 位立委的用戶資料")
        
        legislator_core_users = []
        
        for legislator, users in legislator_users.items():
            if len(users) < 3:
                continue
            
            try:
                # 1. 取得該立委用戶在 B 矩陣中的索引
                indices = [user_to_idx[u] for u in users if u in user_to_idx]
                if not indices:
                    continue
                
                # 2. 提取 B 的子矩陣 (User_sub x Video_all)
                # 🔥 關鍵：我們只拿矩陣 B 的「列」，不計算 B @ B.T
                B_sub = cocomment_matrix[indices, :]
                
                # 3. 🔥 直接對 B_sub 使用矩陣版 Eigenvector 函數
                # 這步完全不產生 568 萬條邊，記憶體消耗極低
                # 使用矩陣向量迭代：B_sub @ (B_sub.T @ x)，永遠只產生向量，不產生巨大矩陣
                sub_eigen_dict = self._calculate_eigenvector_from_matrix(B_sub, users)
                
                # 4. 收集數據
                for user in users:
                    if user in sub_eigen_dict:
                        attrs = user_attributes.get(user, {})
                        legislator_core_users.append({
                            "立委": legislator,
                            "user_id": user,
                            "eigenvector_score": sub_eigen_dict[user],
                            "pagerank_reply": reply_pagerank.get(user, 0.0),
                            "in_degree": reply_in_degree.get(user, 0),
                            "out_degree": reply_out_degree.get(user, 0),
                            "pos_neg": node_sentiments.get(user, "未知"),
                            "參與立委數": len(attrs.get("legislators", [])),
                            "參與立委列表": ", ".join(sorted(attrs.get("legislators", []))),
                        })
                
                # 5. 強制清理記憶體，避免立委之間數據堆積
                del B_sub
                del sub_eigen_dict
                if 'indices' in locals():
                    del indices
                
                import gc
                import time
                gc.collect()
                time.sleep(0.1)  # 給作業系統喘息的機會
                
                logger.info(f"✅ 完成立委 {legislator} 的核心提取（{len(users)} 個用戶）")
                
            except Exception as e:
                logger.error(f"❌ 處理 {legislator} 時出錯: {e}")
                # 即使發生錯誤也要清理記憶體
                if 'B_sub' in locals():
                    del B_sub
                if 'sub_eigen_dict' in locals():
                    del sub_eigen_dict
                if 'indices' in locals():
                    del indices
                import gc
                gc.collect()
                continue
        
        # 按立委和 Eigenvector 排序，每個立委只保留 Top 20
        legislator_core_users_sorted = []
        for legislator in legislator_users.keys():
            legislator_users_list = [
                item for item in legislator_core_users 
                if item["立委"] == legislator
            ]
            legislator_users_list_sorted = sorted(
                legislator_users_list,
                key=lambda x: x["eigenvector_score"],
                reverse=True
            )[:20]  # 每個立委只保留 Top 20
            legislator_core_users_sorted.extend(legislator_users_list_sorted)
        
        logger.info(f"✅ 完成所有立委的核心用戶提取（共 {len(legislator_core_users_sorted)} 筆）")
        return legislator_core_users_sorted
        
        # 按立委和 Eigenvector 排序，每個立委只保留 Top 20
        legislator_core_users_sorted = []
        for legislator in legislator_users.keys():
            legislator_users_list = [
                item for item in legislator_core_users 
                if item["立委"] == legislator
            ]
            legislator_users_list_sorted = sorted(
                legislator_users_list,
                key=lambda x: x["eigenvector_score"],
                reverse=True
            )[:20]
            legislator_core_users_sorted.extend(legislator_users_list_sorted)
        
        return legislator_core_users_sorted
    
    def close(self) -> None:
        """關閉 MongoDB 連線"""
        if self.client:
            self.client.close()
            self.client = None
            self.db = None


def save_results_to_excel(
    all_network_result: Dict[str, Any],
    legislator_core_users: List[Dict[str, Any]],
    output_path: str
) -> None:
    """將結果儲存為 Excel"""
    if not PANDAS_AVAILABLE:
        logger.warning("pandas 未安裝，無法創建 Excel 檔案")
        return
    
    # 處理輸出路徑
    if not Path(output_path).is_absolute():
        analytics_dir = Path(__file__).parent.parent
        output_file = analytics_dir / output_path
    else:
        output_file = Path(output_path)
    
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    logger.info(f"準備生成 Excel 檔案：{output_file.resolve()}")
    
    try:
        with pd.ExcelWriter(output_file, engine='openpyxl') as writer:
            
            # ========== Sheet 0：說明 ==========
            logger.info("正在生成 Sheet 0: 說明...")
            glossary_data = [
                {
                    "名詞": "Eigenvector Centrality（特徵向量中心性）",
                    "定義": "衡量用戶在網路中的核心程度，基於共現圖（無向圖）計算",
                    "說明": "Eigenvector Centrality 衡量一個節點的重要性，不僅取決於它連接了多少節點，更取決於它連接的節點本身有多重要。公式：A × x = λ × x，其中 A 是鄰接矩陣，x 是特徵向量（中心性分數），λ 是最大特徵值。在共現圖中，如果用戶 A 經常與高影響力用戶（Eigenvector 分數高）在同一影片下留言，則 A 的 Eigenvector 分數也會較高。這代表 A 位於「抱團核心」中。"
                },
                {
                    "名詞": "共現圖（Co-comment Graph）",
                    "定義": "無向圖，邊表示兩個用戶在同一影片下留言的次數",
                    "說明": "如果用戶 A 和用戶 B 在同一影片下留言，則在他們之間建立一條無向邊，權重 = 共同出現的影片數量。共現圖用於計算 Eigenvector Centrality，找出「抱團核心」的用戶。計算方式：使用矩陣運算 B × B^T，其中 B 是用戶-影片的稀疏矩陣，B^T 是 B 的轉置矩陣。這樣可以高效處理大規模資料（即使單支影片留言人數上萬，記憶體也不會崩潰）。"
                },
                {
                    "名詞": "回覆圖（Reply Graph）",
                    "定義": "有向圖，邊表示用戶 A 回覆用戶 B",
                    "說明": "如果用戶 A 回覆用戶 B，則建立 A → B 的有向邊，權重 = 回覆次數。回覆圖用於計算 PageRank 和 in-degree/out-degree，判斷用戶的互動模式。"
                },
                {
                    "名詞": "PageRank（回覆網路）",
                    "定義": "衡量用戶在回覆網路中的重要性，基於回覆圖（有向圖）計算",
                    "說明": "PageRank 衡量用戶被其他用戶回覆的影響力（被動影響力）。如果很多重要用戶回覆某個用戶，該用戶的 PageRank 就高。PageRank 與 Eigenvector 的交叉比對：如果一個用戶 Eigenvector 高但 PageRank 低，通常就是「自嗨型機器人」（自己講話，但沒人理）；如果兩者皆高，那就是「意見領袖」（既在抱團核心，又被很多人關注）。"
                },
                {
                    "名詞": "in-degree（入度）",
                    "定義": "回覆圖中被回覆的次數（被關注度）",
                    "說明": "in-degree 高表示被攻擊/被詢問的焦點。如果 in-degree 遠高於 out-degree，代表該用戶是「被動回應型」或「被圍攻對象」。"
                },
                {
                    "名詞": "out-degree（出度）",
                    "定義": "回覆圖中主動回覆的次數（主動參與度）",
                    "說明": "out-degree 高表示主動攻擊者、客服型帳號、帶節奏者。如果 out-degree 遠高於 in-degree，代表該用戶是「主動攻擊型」或「洗板機器人」。"
                },
                {
                    "名詞": "In/Out Ratio（回覆比）",
                    "定義": "in-degree / out-degree 的比例",
                    "說明": "衡量用戶的互動模式。Ratio > 1：被動回應型（被回覆多於主動回覆）；Ratio < 1：主動攻擊型（主動回覆多於被回覆）；Ratio ≈ 1：平衡互動型。異常值：Ratio 極高（>10）可能是「被圍攻對象」；Ratio 極低（<0.1）可能是「洗板機器人」。"
                },
                {
                    "名詞": "單一影片佔比",
                    "定義": "該用戶在某單一影片的留言數 / 總留言數",
                    "說明": "衡量用戶是否集中在單一影片洗板。佔比 > 90%：網軍常見特徵（集中在單一影片大量留言）。佔比 < 10%：分散參與型（在多個影片下留言）。"
                },
                {
                    "名詞": "留言/影片比",
                    "定義": "總留言次數 / 參與影片數",
                    "說明": "衡量用戶的平均參與度。數值過高（>100）代表在洗板（平均每支影片留言超過 100 次）。數值適中（10-50）代表正常參與。數值過低（<5）代表只是路過留言。"
                },
                {
                    "名詞": "抱團群組（Community Detection）",
                    "定義": "使用 Louvain 演算法偵測的社群結構，群組中的用戶有較高的共現關係",
                    "說明": "抱團群組中的用戶經常在同一影片下留言，可能是同一陣營的活躍用戶。偵測邏輯與 yt_modularity_full.py 的內部碎片化 Q 值計算邏輯一致：1) 選取 Eigenvector Top 500 的用戶；2) 過濾掉小於 5 人的連通分量（排除路人、兩人對，與 modularity 分析一致）；3) 剔除權重 < 2 的邊（抱團群組僅計算共同出現在 2 支影片以上的連結，過濾掉「因為路過同一支大影片而產生的弱連結」）；4) 使用 Louvain 演算法偵測社群結構（seed=42，確保可重現性）。這樣可以找出更實際的「核心抱團」結構，而不會因為全網路規模過大而運算超時。與 Clique（完全子圖）不同，Louvain 演算法可以找出更實際的社群結構（不需要所有節點之間都有邊）。此邏輯與 modularity 分析一致，可以互相驗證。"
                },
                {
                    "名詞": "探索性異常值分析",
                    "定義": "不進行機器人過濾，讓高頻發言者自然推高分數",
                    "說明": "本分析不進行機器人過濾，而是讓高頻發言者自然推高分數，再透過分數回頭去抓出這些「奇怪用戶」。這本身就是一種識別網軍或核心操盤手的強力方法。如果一個用戶 Eigenvector 極高但 PageRank 極低，且單一影片佔比 > 90%，留言/影片比 > 100，則很可能是「洗板機器人」或「網軍帳號」。"
                },
                {
                    "名詞": "POSITIVE / NEGATIVE / NEUTRAL",
                    "定義": "用戶的情感標籤",
                    "說明": "POSITIVE = 反對罷免 = 與立委同一立場（護衛隊）。NEGATIVE = 支持罷免（黑粉）。NEUTRAL = 中立。結合 Eigenvector 可判斷是護衛隊核心還是黑粉核心。"
                },
                {
                    "名詞": "參與立委數",
                    "定義": "該用戶在多少位立委的影片下留言過",
                    "說明": "用於識別跨立委活躍的用戶。如果參與立委數 > 5，且 Eigenvector 高，可能是「政治 KOL」或「跨立委網軍」。"
                },
                {
                    "名詞": "互動廣度（聲量爆發係數）",
                    "定義": "參與立委數 / 留言影片數",
                    "說明": "衡量用戶的參與廣度，用於區分「區域性網軍」與「中央級 KOL/水軍」。\n【解讀範例】正常用戶：在 3 支影片留 5 則言 → 係數約 0.6。區域性網軍：在 1 位立委的 1 支影片留 500 則言 → 係數趨近 0（極度集中，專打某立委）。中央級 KOL/水軍：在 10 位立委的 50 支影片留 50 則言 → 係數較高且穩定（跨立委作戰）。\n【研究意義】係數 < 0.1：可能是「區域性網軍」（專打某立委，如徐巧芯的 100 支影片留言 → 係數 = 1/100 = 0.01）。係數 > 0.5：可能是「中央級 KOL/水軍」（跨立委作戰，如 10 個立委的 10 支影片留言 → 係數 = 10/10 = 1.0）。"
                },
                {
                    "名詞": "PageRank（共現圖版）",
                    "定義": "基於共現圖計算的 PageRank，用於處理碎片化網路的孤立島嶼問題",
                    "說明": "PageRank 內建「隨機跳轉」機制，能確保每個小島都能分配到合理的分數，避免 Eigenvector 把所有分數都給「連通性最強的那個小島」。對於極度碎片化的 YouTube 網路特別重要，可以識別出其他小島中的核心用戶。"
                },
            ]
            df_glossary = pd.DataFrame(glossary_data)
            df_glossary.to_excel(writer, sheet_name='0_說明', index=False)
            logger.info("✅ Sheet 0 完成")
            
            # ========== Sheet 1：全台跨立委討論的核心用戶排行榜（Top 1000）==========
            logger.info("正在生成 Sheet 1: 全台核心用戶Top1000...")
            eigenvector_cocomment = all_network_result.get("eigenvector_cocomment", {})
            pagerank_cocomment = all_network_result.get("pagerank_cocomment", {})  # 新增：共現圖的 PageRank
            user_attributes = all_network_result.get("user_attributes", {})
            user_comment_stats = all_network_result.get("user_comment_stats", {})
            node_sentiments = all_network_result.get("node_sentiments", {})
            reply_pagerank = all_network_result.get("reply_pagerank", {})
            reply_in_degree = all_network_result.get("reply_in_degree", {})
            reply_out_degree = all_network_result.get("reply_out_degree", {})
            
            # 🔥 記憶體優化：先排序取前 1000 名，再建立字典（避免為 28 萬用戶建立字典）
            # 🛡️ 關鍵：嚴格遵守「先排序取 Top 1000，再進行詳細資料填充」的原則
            # 這對 28 萬人的網路分析是生死攸關的，任何對全體用戶的 append 操作都會導致黑屏
            total_users = len(eigenvector_cocomment)
            logger.info(f"正在進行最終數據過濾（全網路共 {total_users:,} 名用戶，只保留 Top 1000，防止記憶體炸裂）...")
            
            # 1. 先排序，只拿前 1000 名的 ID（絕對不能先建立全量列表再切片）
            top_1000_pairs = sorted(
                eigenvector_cocomment.items(), 
                key=lambda x: x[1], 
                reverse=True
            )[:1000]
            
            top_1000_names = {u[0] for u in top_1000_pairs}
            logger.info(f"✅ 已篩選出 Top 1000 用戶（從 {total_users:,} 名用戶中），開始建立詳細資料...")
            
            # 2. 建立一個只包含 Top 1000 的資料清單（絕對不能循環所有用戶）
            user_eigenvector_data = []
            
            # 3. 只循環這 1000 個人，而不是 28 萬個人
            for user, eigenvector_score in top_1000_pairs:
                attrs = user_attributes.get(user, {})
                stats = user_comment_stats.get(user, {})
                
                # 🔥 延遲處理留言內容：由於在建立 user_comment_stats 時沒有存儲留言內容（節省記憶體）
                # 這裡暫時留空，如果需要留言內容，需要從原始數據重新抓取（但會增加複雜度）
                # 為了避免記憶體爆炸，我們選擇不顯示留言內容，或者可以後續優化為只為 Top 1000 重新抓取
                comment_contents_str = ""  # 暫時留空，避免記憶體問題
                
                # 計算 In/Out Ratio（被關注倍率，封頂值 100）
                in_deg = reply_in_degree.get(user, 0)
                out_deg = reply_out_degree.get(user, 0)
                if out_deg > 0:
                    in_out_ratio = min(in_deg / out_deg, 100.0)
                elif in_deg > 0:
                    in_out_ratio = 100.0
                else:
                    in_out_ratio = 0.0
                
                # 異常標註邏輯
                is_strange = ""
                if stats.get('comments_per_video', 0) > 50:
                    is_strange += "高頻洗板; "
                if stats.get('single_video_ratio', 0) > 0.8:
                    is_strange += "集中單一影片; "
                if in_deg == 0 and eigenvector_score > 0.01:
                    is_strange += "自嗨型帳號; "
                if in_out_ratio < 0.1 and out_deg > 10:
                    is_strange += "洗板機器人; "
                if in_out_ratio > 10 and in_deg > 10:
                    is_strange += "被圍攻對象; "
                
                user_eigenvector_data.append({
                    "user_id": user,
                    "eigenvector_score": eigenvector_score,
                    "pagerank_cocomment": pagerank_cocomment.get(user, 0.0),  # 新增：共現圖的 PageRank
                    "pagerank_reply": reply_pagerank.get(user, 0.0),
                    "in_degree": in_deg,
                    "out_degree": out_deg,
                    "in_out_ratio": round(in_out_ratio, 2),
                    "互動廣度": round(stats.get("interaction_breadth", 0.0), 3),  # 新增：互動廣度
                    "異常標註": is_strange.strip() if is_strange else "正常",
                    "pos_neg": node_sentiments.get(user, "未知"),
                    "參與立委數": len(attrs.get("legislators", [])),
                    "參與立委列表": ", ".join(sorted(attrs.get("legislators", []))),
                    "留言影片數": stats.get("video_count", 0),
                    "總留言次數": stats.get("total_comments", 0),
                    "留言/影片比": round(stats.get("comments_per_video", 0), 2),
                    "單一影片佔比": f"{stats.get('single_video_ratio', 0.0)*100:.2f}%",
                    "主留言數": stats.get("main_comments", 0),
                    "回覆數": stats.get("replies", 0),
                    "被回覆數": stats.get("replied_count", 0),
                    "平均留言長度": round(stats.get("avg_comment_length", 0), 1),
                    "留言內容": comment_contents_str,
                })
            
            # 已經排序過了，直接使用
            user_eigenvector_data_sorted = user_eigenvector_data
            
            if user_eigenvector_data_sorted:
                df_user_eigenvector = pd.DataFrame(user_eigenvector_data_sorted)
                
                # 格式化 Eigenvector 分數（根據數值大小選擇合適的小數位數）
                def format_eigenvector_score(score):
                    if score >= 0.01:
                        return f"{score:.4f}"  # 較大的值：4 位小數
                    elif score >= 0.001:
                        return f"{score:.5f}"  # 中等值：5 位小數
                    else:
                        return f"{score:.6f}"  # 較小的值：6 位小數
                
                df_user_eigenvector['eigenvector_score'] = df_user_eigenvector['eigenvector_score'].apply(format_eigenvector_score)
                
                description_row = pd.DataFrame([{
                    "user_id": f"【說明】此分頁包含全網路中 Eigenvector 最高的前 1000 名用戶（共 {len(eigenvector_cocomment):,} 名用戶）。這些用戶可能是政治 KOL、粉專側翼或網軍。本分析不進行機器人過濾，讓高頻發言者自然推高分數，再透過分數回頭去抓出這些「奇怪用戶」。",
                    "eigenvector_score": f"【指標說明】eigenvector_score：基於共現圖（無向）計算，衡量用戶在全網路中的核心程度。連接到其他高影響力用戶的用戶會有更高的分數。\n【注意】全網路的 Eigenvector 分數通常較小（0.000xxx），因為圖規模很大（{len(eigenvector_cocomment):,} 個節點）。分數的相對大小比絕對大小更重要。\n【孤立島嶼問題】對於極度碎片化的網路，Eigenvector 會把全部分數都給「連通性最強的那個小島」，其他小島的分數會趨近於 0。建議同時參考 pagerank_cocomment 來識別其他小島中的核心用戶。",
                    "pagerank_cocomment": "【指標說明】pagerank_cocomment：基於共現圖（無向轉有向）計算的 PageRank，用於處理碎片化網路的孤立島嶼問題。PageRank 內建「隨機跳轉」機制，能確保每個小島都能分配到合理的分數，避免 Eigenvector 把所有分數都給「連通性最強的那個小島」。\n【交叉比對】如果 Eigenvector 極低但 PageRank 適中，代表該用戶在一個較小的「孤立島嶼」中，但仍具有影響力。",
                    "pagerank_reply": "【指標說明】pagerank_reply：基於回覆圖（有向）計算，衡量用戶被其他用戶回覆的影響力（被動影響力）。如果很多重要用戶回覆某個用戶，該用戶的 PageRank 就高。\n【交叉比對】如果 Eigenvector 高但 PageRank 低，通常是「自嗨型機器人」（自己講話，但沒人理）；如果兩者皆高，那就是「意見領袖」（既在抱團核心，又被很多人關注）。",
                    "互動廣度": "【指標說明】互動廣度（參與立委數 / 留言影片數）：衡量用戶的參與廣度，用於區分「區域性網軍」與「中央級 KOL/水軍」。\n【解讀範例】正常用戶：在 3 支影片留 5 則言 → 係數約 0.6。區域性網軍：在 1 位立委的 1 支影片留 500 則言 → 係數趨近 0（極度集中，專打某立委）。中央級 KOL/水軍：在 10 位立委的 50 支影片留 50 則言 → 係數較高且穩定（跨立委作戰）。\n【研究意義】係數 < 0.1：可能是「區域性網軍」（專打某立委）。係數 > 0.5：可能是「中央級 KOL/水軍」（跨立委作戰）。",
                    "in_degree": "【指標說明】in_degree：回覆圖中被回覆的次數（被關注度）。in-degree 高表示被攻擊/被詢問的焦點。",
                    "out_degree": "【指標說明】out_degree：回覆圖中主動回覆的次數（主動參與度）。out-degree 高表示主動攻擊者、客服型帳號、帶節奏者。",
                    "in_out_ratio": "【指標說明】in_out_ratio（被關注倍率）：in-degree / out-degree 的比例，封頂值 100。Ratio > 1：被動回應型；Ratio < 1：主動攻擊型；Ratio ≈ 1：平衡互動型。異常值：Ratio 極高（>10）可能是「被圍攻對象」；Ratio 極低（<0.1）可能是「洗板機器人」。",
                    "異常標註": "【指標說明】異常標註：自動標註的異常行為模式。包含：高頻洗板（留言/影片比 > 50）、集中單一影片（單一影片佔比 > 80%）、自嗨型帳號（Eigenvector 高但 PageRank 低）、洗板機器人（In/Out Ratio < 0.1 且 out-degree > 10）、被圍攻對象（In/Out Ratio > 10 且 in-degree > 10）。",
                    "pos_neg": "【指標說明】pos_neg：情感標籤。POSITIVE=反對罷免，NEGATIVE=支持罷免。結合 Eigenvector 可判斷是護衛隊核心還是黑粉核心。",
                    "參與立委數": "【指標說明】參與立委數：該用戶在多少位立委的影片下留言過。用於識別跨立委活躍的用戶。如果參與立委數 > 5，且 Eigenvector 高，可能是「政治 KOL」或「跨立委網軍」。",
                    "參與立委列表": "【指標說明】參與立委列表：該用戶參與討論的立委名稱列表。",
                    "留言影片數": "【指標說明】留言影片數：該用戶在多少部影片下留言過（主留言或回覆都算）。",
                    "總留言次數": "【指標說明】總留言次數：該用戶的總留言數（主留言 + 回覆）。",
                    "留言/影片比": "【指標說明】留言/影片比：總留言次數 / 參與影片數。數值過高（>100）代表在洗板（平均每支影片留言超過 100 次）。數值適中（10-50）代表正常參與。數值過低（<5）代表只是路過留言。",
                    "單一影片佔比": "【指標說明】單一影片佔比：該用戶在某單一影片的留言數 / 總留言數。佔比 > 90%：網軍常見特徵（集中在單一影片大量留言）。佔比 < 10%：分散參與型（在多個影片下留言）。",
                    "主留言數": "【指標說明】主留言數：該用戶發表的主留言數量。",
                    "回覆數": "【指標說明】回覆數：該用戶回覆其他人的次數。",
                    "被回覆數": "【指標說明】被回覆數：該用戶的留言被其他人回覆的次數。",
                    "平均留言長度": "【指標說明】平均留言長度：該用戶留言的平均字數（字符數）。",
                    "留言內容": "【指標說明】留言內容：該用戶的代表性留言內容（最多顯示 10 條，用 | 分隔）。",
                }])
                df_user_eigenvector = pd.concat([description_row, df_user_eigenvector], ignore_index=True)
                df_user_eigenvector.to_excel(writer, sheet_name='1_全台核心用戶Top1000', index=False)
                logger.info(f"✅ Sheet 1 完成（前 1000 名）")
            
            # ========== Sheet 2：每位立委的核心用戶（Top 20）==========
            logger.info("正在生成 Sheet 2: 各立委核心用戶Top20...")
            if legislator_core_users:
                df_legislator_core = pd.DataFrame(legislator_core_users)
                # 格式化 Eigenvector 分數（與全網路使用相同的格式化函數）
                def format_eigenvector_score(score):
                    if score >= 0.01:
                        return f"{score:.4f}"  # 較大的值：4 位小數
                    elif score >= 0.001:
                        return f"{score:.5f}"  # 中等值：5 位小數
                    else:
                        return f"{score:.6f}"  # 較小的值：6 位小數
                
                df_legislator_core['eigenvector_score'] = df_legislator_core['eigenvector_score'].apply(format_eigenvector_score)
                
                description_row = pd.DataFrame([{
                    "立委": "【說明】此分頁包含每位立委的核心用戶（Eigenvector Top 20）。pos_neg 表示對該立委的立場：POSITIVE=護衛隊，NEGATIVE=黑粉核心。",
                    "user_id": "",
                    "eigenvector_score": "【指標說明】eigenvector_score：該立委子圖的 Eigenvector 分數（基於共現圖，無向）。分數越高，表示在該立委的討論中越核心。\n【注意】立委子圖的 Eigenvector 分數通常比全網路分數大（0.xxx），因為子圖規模較小（通常數百到數千個節點）。不同立委之間的分數不能直接比較，因為子圖規模不同。",
                    "in_degree": "【指標說明】in_degree：回覆圖中被回覆的次數。in-degree 高表示被攻擊/被詢問的焦點。",
                    "out_degree": "【指標說明】out_degree：回覆圖中主動回覆的次數。out-degree 高表示主動攻擊者、客服型帳號、帶節奏者。",
                    "pos_neg": "【指標說明】pos_neg：對該立委的立場。POSITIVE=反對罷免，NEGATIVE=支持罷免。結合 Eigenvector 可判斷是護衛隊核心還是黑粉核心。",
                    "參與立委數": "【指標說明】參與立委數：該用戶在多少位立委的影片下留言過。用於識別跨立委活躍的用戶（可能是政治 KOL 或網軍）。",
                    "參與立委列表": "【指標說明】參與立委列表：該用戶參與討論的立委名稱列表。",
                }])
                df_legislator_core = pd.concat([description_row, df_legislator_core], ignore_index=True)
                df_legislator_core.to_excel(writer, sheet_name='2_各立委核心用戶Top20', index=False)
                logger.info(f"✅ Sheet 2 完成（{len(legislator_core_users)} 筆資料）")
            
            # ========== Sheet 3：全體抱團社群偵測（與 Modularity 邏輯一致）==========
            # 🔥 研究一致性：使用回覆圖對全體用戶進行社群偵測，與 Modularity 分析一致
            # 回覆圖是稀疏的（邊數約為節點數的 1-2 倍），可以安全處理 28 萬用戶
            # 共現圖是稠密的（可能上億條邊），直接轉成 NetworkX 會當機
            logger.info("正在對全體用戶進行回覆社群偵測（與 Modularity 邏輯一致）...")
            reply_graph = all_network_result.get("reply_graph")
            
            if reply_graph:
                # 1. 移除孤立點，只看有互動的人
                G_reply = reply_graph.copy()
                isolated_nodes = list(nx.isolates(G_reply))
                if isolated_nodes:
                    G_reply.remove_nodes_from(isolated_nodes)
                    logger.info(f"移除 {len(isolated_nodes):,} 個孤立點，剩餘 {G_reply.number_of_nodes():,} 個節點，{G_reply.number_of_edges():,} 條邊")
                
                if G_reply.number_of_nodes() == 0:
                    logger.warning("回覆圖沒有節點，無法進行社群偵測")
                else:
                    # 2. 🔥 過濾弱連結（只保留 weight >= 2 的邊，避免產生異常大群組）
                    # 原因：weight=1 的邊可能是隨機回覆，不代表真正的抱團關係
                    # 只有 weight >= 2 的邊才代表用戶之間有多次互動，是真正的抱團
                    MIN_EDGE_WEIGHT = 2
                    edges_to_keep = [(u, v, d) for u, v, d in G_reply.edges(data=True) 
                                     if d.get('weight', 0) >= MIN_EDGE_WEIGHT]
                    G_filtered = nx.DiGraph()
                    G_filtered.add_edges_from(edges_to_keep)
                    # 保留所有節點（即使沒有強連結）
                    G_filtered.add_nodes_from(G_reply.nodes())
                    
                    logger.info(f"過濾弱連結（weight >= {MIN_EDGE_WEIGHT}）："
                              f"{G_reply.number_of_edges():,} 條邊 → {G_filtered.number_of_edges():,} 條邊")
                    
                    # 3. 將有向圖轉為無向圖（回覆關係是雙向的互動）
                    # 如果 A 回覆 B，我們認為 A 和 B 有互動關係
                    G_undirected = G_filtered.to_undirected()
                    logger.info(f"轉換為無向圖：{G_undirected.number_of_nodes():,} 個節點，{G_undirected.number_of_edges():,} 條邊")
                    
                    # 4. 跑 Louvain（處理 28 萬人回覆圖大約只需 1-2 分鐘，很安全）
                    logger.info("開始使用 Louvain 演算法偵測全體用戶的社群結構...")
                    try:
                        if hasattr(nx.community, 'louvain_communities'):
                            communities = list(nx.community.louvain_communities(
                                G_undirected, weight='weight', seed=42
                            ))
                        elif hasattr(nx.community, 'greedy_modularity_communities'):
                            communities = list(nx.community.greedy_modularity_communities(
                                G_undirected, weight='weight'
                            ))
                        else:
                            # 回退到連通分量
                            communities = [set(comp) for comp in nx.connected_components(G_undirected)]
                        
                        logger.info(f"找到 {len(communities)} 個社群（總用戶數：{G_undirected.number_of_nodes():,}）")
                        
                        # 5. 排序並篩選：只看人數 >= 5 的社群（與 Modularity 一致，避免雜訊）
                        min_nodes = 5  # 最小群組人數（與 yt_modularity_full.py 一致，排除路人、兩人對）
                        large_comms = sorted([c for c in communities if len(c) >= min_nodes], key=len, reverse=True)
                        logger.info(f"過濾後：{len(large_comms)} 個 >={min_nodes} 人的社群")
                        
                        # 🔥 檢查異常大群組（> 1000 人），可能是邏輯錯誤
                        very_large_comms = [c for c in large_comms if len(c) >= 1000]
                        if very_large_comms:
                            logger.warning(f"⚠️ 發現 {len(very_large_comms)} 個異常大群組（>= 1000 人），最大群組：{max(len(c) for c in very_large_comms):,} 人")
                            logger.warning("   這些超大群組可能是「公共廣場」或「熱門戰場」，而非真正的抱團群組")
                        
                        if not large_comms:
                            logger.info(f"✅ Sheet 3 完成（沒有找到 >={min_nodes} 人的社群）")
                        else:
                            community_data = []
                            # 🔥 過濾參數：只保留真正的抱團群組
                            MIN_PURITY = 0.70  # 立場純度 >= 70%（真正的抱團應該是立場高度一致）
                            MAX_GROUP_SIZE = 200  # 最大群組規模（超過此規模可能是「討論核心」而非「行動小組」）
                            
                            filtered_count = 0
                            for idx, comm in enumerate(large_comms, 1):
                                # 統計立場
                                pos_count = sum(1 for u in comm if node_sentiments.get(u) == "POSITIVE")
                                neg_count = sum(1 for u in comm if node_sentiments.get(u) == "NEGATIVE")
                                neutral_count = sum(1 for u in comm if node_sentiments.get(u) == "NEUTRAL")
                                
                                # 計算群組立場純度 = max(POS數, NEG數) / 群組總人數
                                total_count = len(comm)
                                max_sentiment_count = max(pos_count, neg_count)
                                sentiment_purity = max_sentiment_count / total_count if total_count > 0 else 0.0
                                
                                # 🔥 關鍵過濾：只保留立場高度一致且規模合理的群組
                                # 如果立場不統一（純度 < 70%），這叫「戰場」不叫「抱團」
                                if sentiment_purity < MIN_PURITY:
                                    filtered_count += 1
                                    continue
                                
                                # 如果群組規模過大（> 200 人），可能是「討論核心」而非「行動小組」
                                if total_count > MAX_GROUP_SIZE:
                                    filtered_count += 1
                                    logger.debug(f"   跳過超大群組：{total_count} 人，純度 {sentiment_purity*100:.1f}%（可能是討論核心而非行動小組）")
                                    continue
                                
                                # 找出該社群內 Eigenvector 分數最高的「領頭羊」（核心成員）
                                comm_eigen_scores = [(u, eigenvector_cocomment.get(u, 0.0)) for u in comm]
                                comm_eigen_scores.sort(key=lambda x: x[1], reverse=True)
                                
                                # 整理前 5 名核心成員
                                top_members = [f"{u}({score:.4f})" for u, score in comm_eigen_scores[:5]]
                                
                                # 計算群組的平均 Eigenvector 分數
                                avg_eigenvector = sum(score for _, score in comm_eigen_scores) / len(comm_eigen_scores) if comm_eigen_scores else 0.0
                                
                                # 判斷群組性質（護衛隊 vs 罷免團體）
                                group_nature = "護衛隊" if pos_count > neg_count else "罷免團體" if neg_count > pos_count else "混合"
                                
                                # 整理用戶名稱列表（按 Eigenvector 排序，只顯示前 100 名，避免 Excel 過大）
                                user_names = [u for u, _ in comm_eigen_scores]
                                if len(user_names) <= 100:
                                    user_names_str = ", ".join(user_names)
                                else:
                                    user_names_str = ", ".join(user_names[:100]) + f" ... (共 {len(user_names)} 人)"
                                
                                # 🔥 明確標示抱團群組編號（與 Modularity 邏輯一致）
                                # 格式：抱團1、抱團2、抱團3...，並列出所有用戶
                                community_data.append({
                                    "群組ID": f"抱團{len(community_data) + 1}",  # 重新編號（只計算通過過濾的群組）
                                    "性質": group_nature,  # 護衛隊 / 罷免團體 / 混合
                                    "總人數": len(comm),
                                    "平均Eigenvector": f"{avg_eigenvector:.6f}",
                                    "立場純度": f"{sentiment_purity*100:.2f}%",
                                    "POSITIVE人數": pos_count,
                                    "NEGATIVE人數": neg_count,
                                    "NEUTRAL人數": neutral_count,
                                    "核心成員(Top 5 Eigenvector)": " | ".join(top_members),
                                    "社群所有人名": user_names_str,  # 列出所有用戶（超過 100 人只顯示前 100 名）
                                })
                            
                            if filtered_count > 0:
                                logger.info(f"過濾掉 {filtered_count} 個低純度或超大群組（純度 < {MIN_PURITY*100:.0f}% 或人數 > {MAX_GROUP_SIZE}）")
                            
                            if not community_data:
                                logger.info(f"✅ Sheet 3 完成（沒有找到符合條件的抱團群組：純度 >= {MIN_PURITY*100:.0f}%，人數 <= {MAX_GROUP_SIZE}）")
                            else:
                                logger.info(f"✅ 找到 {len(community_data)} 個真正的抱團群組（純度 >= {MIN_PURITY*100:.0f}%，人數 <= {MAX_GROUP_SIZE}）")
                            
                            if community_data:
                                df_communities = pd.DataFrame(community_data)
                                description_row = pd.DataFrame([{
                                    "群組ID": "【說明】此分頁包含真正的抱團用戶群組（使用嚴格過濾條件，只保留高純度、合理規模的群組）。\n【偵測邏輯】1) 使用回覆圖（Reply Graph）對全體用戶進行社群偵測（與 Modularity 分析一致，確保研究一致性）；2) 🔥 過濾弱連結（只保留 weight >= 2 的邊，避免產生異常大群組）；3) 過濾掉小於 5 人的社群（排除路人、兩人對，與 modularity 分析一致）；4) 使用 Louvain 演算法偵測社群結構（seed=42，確保可重現性）；5) 🔥 立場純度過濾（只保留純度 >= 70% 的群組，排除「戰場」型群組）；6) 🔥 群組規模限制（只保留 <= 200 人的群組，排除「討論核心」型超大群組）；7) 在每個社群中，使用共現圖的 Eigenvector 分數識別核心成員（領頭羊）。\n【研究意義】此邏輯與 yt_modularity_full.py 的內部碎片化 Q 值計算邏輯一致，可以互相驗證。回覆圖是稀疏的（邊數約為節點數的 1-2 倍），可以安全處理 28 萬用戶，不會當機。\n【邊權重過濾】只保留 weight >= 2 的邊，因為 weight=1 的邊可能是隨機回覆，不代表真正的抱團關係。只有 weight >= 2 的邊才代表用戶之間有多次互動，是真正的抱團。\n【立場純度過濾】只保留純度 >= 70% 的群組。純度 < 70% 的群組通常是「公共廣場」或「熱門戰場」（正反方混雜），而非真正的抱團群組。真正的抱團應該是立場高度一致（例如：護衛隊、罷免團體）。\n【群組規模限制】只保留 <= 200 人的群組。超過 200 人的群組可能是「討論核心 (Topic Hub)」而非「行動小組 (Action Group)」。真正的抱團通常是 10-200 人的高純度群組。\n【群組性質】「護衛隊」= 正面立場為主，「罷免團體」= 負面立場為主，「混合」= 立場混雜（但純度仍 >= 70%）。\n【群組編號】抱團1、抱團2、抱團3... 表示不同的抱團群組，每個群組列出所有成員用戶名。",
                                    "性質": "群組性質：護衛隊（正面立場為主）/ 罷免團體（負面立場為主）/ 混合",
                                    "總人數": "群組總人數（<= 200 人，排除超大群組）",
                                    "平均Eigenvector": "群組成員的平均 Eigenvector 分數（基於共現圖），分數越高代表群組越核心",
                                    "立場純度": "群組立場純度 = max(POS數, NEG數) / 群組總人數。純度 > 95% 且平均 Eigenvector 分數很高 → 可能是該立委的核心網軍或鋼鐵粉專圈",
                                    "POSITIVE人數": "群組中 POSITIVE（反對罷免）用戶數",
                                    "NEGATIVE人數": "群組中 NEGATIVE（支持罷免）用戶數",
                                    "NEUTRAL人數": "群組中 NEUTRAL（中立）用戶數",
                                    "核心成員(Top 5 Eigenvector)": "群組中 Eigenvector 分數最高的前 5 名核心成員（領頭羊），格式：用戶名(分數)",
                                    "社群所有人名": "群組成員列表（按 Eigenvector 分數排序，超過 100 人只顯示前 100 名）。此欄位列出抱團群組的所有用戶，例如：用戶A, 用戶B, 用戶C...",
                                }])
                                df_communities = pd.concat([description_row, df_communities], ignore_index=True)
                                df_communities.to_excel(writer, sheet_name='3_抱團用戶群組', index=False)
                                logger.info(f"✅ Sheet 3 完成（{len(community_data)} 個群組，涵蓋全體用戶）")
                            else:
                                logger.info(f"✅ Sheet 3 完成（沒有找到 >={min_nodes} 人的社群）")
                            
                            # 🔥 記憶體優化：清理 Sheet 3 的臨時變數
                            del G_reply
                            del G_filtered
                            del G_undirected
                            del communities
                            del large_comms
                            del community_data
                            if 'edges_to_keep' in locals():
                                del edges_to_keep
                            import gc
                            gc.collect()
                    except Exception as e:
                        logger.warning(f"社群偵測失敗: {e}，跳過 Sheet 3")
                        import traceback
                        logger.debug(traceback.format_exc())
                        # 即使發生錯誤也清理記憶體
                        if 'G_reply' in locals():
                            del G_reply
                        if 'G_undirected' in locals():
                            del G_undirected
                        import gc
                        gc.collect()
            else:
                logger.warning("沒有回覆圖，無法檢測抱團群組")
            
            # 🔥 確保在所有情況下都清理臨時變數
            if 'G_reply' in locals():
                del G_reply
            if 'G_undirected' in locals():
                del G_undirected
            if 'communities' in locals():
                del communities
            if 'large_comms' in locals():
                del large_comms
            import gc
            gc.collect()
            logger.info("✅ Sheet 3 記憶體清理完成")
        
        # 🔥 Excel 寫入安全機制：在寫入前清理大型字典的引用，避免觸發虛擬記憶體分頁
        # 注意：user_comment_stats 和 user_attributes 是從 all_network_result 中獲取的引用
        # 我們不需要清理原始數據（因為可能被其他地方使用），只需要確保局部變數被清理
        logger.info("正在清理局部變數，準備寫入 Excel...")
        
        # 清理 Sheet 1 的局部變數
        if 'user_eigenvector_data' in locals():
            del user_eigenvector_data
        if 'user_eigenvector_data_sorted' in locals():
            del user_eigenvector_data_sorted
        if 'top_1000_pairs' in locals():
            del top_1000_pairs
        if 'top_1000_names' in locals():
            del top_1000_names
        
        # 清理 Sheet 3 的局部變數（如果還沒清理）
        if 'core_subgraph' in locals():
            del core_subgraph
        if 'submatrix' in locals():
            del submatrix
        if 'top_user_indices_array' in locals():
            del top_user_indices_array
        
        import gc
        gc.collect()
        logger.info("✅ 記憶體清理完成，準備寫入 Excel")
        
        if output_file.exists():
            file_size = output_file.stat().st_size
            logger.info(f"✅ Excel 檔案已生成：{output_file.resolve()}")
            logger.info(f"📁 檔案大小: {file_size / 1024 / 1024:.2f} MB")
    
    except Exception as e:
        logger.error(f"❌ 創建 Excel 檔案失敗: {e}")
        import traceback
        traceback.print_exc()


def parse_args():
    """解析命令行參數"""
    parser = argparse.ArgumentParser(description="YouTube Eigenvector Centrality 計算")
    parser.add_argument("--targets", nargs="+", default=None, help="目標名單（例如立委名）")
    parser.add_argument("--target-type", default="legislator", choices=["legislator", "politician", "event"], help="目標類型")
    parser.add_argument("--include-events", nargs="+", default=None, help="要包含的事件列表（例如：大罷免），會整合到全網路分析中")
    parser.add_argument("--backup-dir", default=None, help="YouTube JSON 資料目錄")
    parser.add_argument("--output", default="outputs/eigenvector/youtube_eigenvector_results.xlsx", help="輸出 Excel 檔案路徑")
    parser.add_argument("--mongo-uri", default="mongodb://localhost:27017/", help="MongoDB 連線字串")
    parser.add_argument("--db-name", default="legislator_recall", help="MongoDB 資料庫名稱")
    return parser.parse_args()


def main() -> None:
    """主函數"""
    args = parse_args()
    
    analyzer = YouTubeEigenvectorAnalyzer(
        args.backup_dir,
        args.mongo_uri,
        args.db_name
    )
    
    try:
        # 分析全網路
        print("\n" + "="*60)
        print("步驟 1/2：分析全網路 Eigenvector...")
        print("="*60)
        # 預設包含「大罷免」事件（不需要參數）
        all_network_result = analyzer.analyze_all_network(
            args.targets, 
            args.target_type,
            include_events=None  # None 會自動包含「大罷免」
        )
        
        if not all_network_result:
            logger.error("全網路分析失敗，無法繼續")
            return
        
        # 提取各立委的核心用戶
        print("\n" + "="*60)
        print("步驟 2/2：提取各立委的核心用戶...")
        print("="*60)
        legislator_core_users = analyzer.extract_legislator_eigenvector(
            all_network_result,
            args.targets
        )
        
        # 儲存結果
        print("\n" + "="*60)
        print("儲存結果...")
        print("="*60)
        save_results_to_excel(all_network_result, legislator_core_users, args.output)
        
        print("\n=== 分析摘要 ===")
        print(f"全網路用戶數: {len(all_network_result.get('eigenvector_cocomment', {})):,}")
        print(f"統計 {len(set(u['立委'] for u in legislator_core_users))} 位立委的核心用戶")
        print(f"總共 {len(legislator_core_users)} 筆核心用戶資料")
        
    finally:
        analyzer.close()


if __name__ == "__main__":
    main()

