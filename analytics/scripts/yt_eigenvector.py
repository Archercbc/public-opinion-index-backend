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
    from scipy.sparse.linalg import eigs
    SCIPY_AVAILABLE = True
except ImportError:
    SCIPY_AVAILABLE = False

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
    
    def _build_cocomment_graph(
        self,
        videos: List[Dict[str, Any]],
        video_to_legislator: Dict[str, str]
    ) -> Tuple[nx.Graph, Dict[str, str], Set[str]]:
        """
        建立共現圖（無向圖）
        
        🔥 更新：支援從 MongoDB comments_history 讀取數據
        
        返回：
        - graph: 共現圖
        - node_sentiments: 用戶情感標籤
        - user_nodes: 用戶節點集合
        """
        graph = nx.Graph()
        node_sentiments = {}
        user_nodes = set()
        
        # 🔥 優先從 MongoDB 讀取 comments_history
        if self.db is not None:
            self._build_cocomment_graph_from_mongodb(graph, node_sentiments, user_nodes, video_to_legislator)
        
        # 🔥 從 JSON 檔案讀取（向後兼容）
        for video in videos:
            video_url = video.get("影片網址", "")
            comments_data = video.get("留言資料", [])
            
            # 收集該影片下的所有用戶
            video_users = set()
            
            for comment_item in comments_data:
                main_comment = comment_item.get("主留言", {})
                if main_comment:
                    user = self._normalize_username(main_comment.get("用戶名", ""))
                    if user:
                        video_users.add(user)
                        user_nodes.add(user)
                        
                        # 載入情感標籤
                        if user not in node_sentiments:
                            node_sentiments[user] = self.user_sentiments.get(user, "未知")
                
                # 處理回覆（遞歸處理多層次回復）
                replies = comment_item.get("回覆", [])
                
                def process_reply_for_cocomment(reply_dict: Dict[str, Any], parent_user: Optional[str]) -> None:
                    """處理回復，將回復者加入影片用戶列表"""
                    reply_user_raw = reply_dict.get("回覆留言用戶", "").strip()
                    if not reply_user_raw:
                        reply_user_raw = reply_dict.get("回覆留言者", "").strip()
                    reply_user = self._normalize_username(reply_user_raw)
                    
                    if reply_user:
                        video_users.add(reply_user)
                        user_nodes.add(reply_user)
                        
                        if reply_user not in node_sentiments:
                            node_sentiments[reply_user] = self.user_sentiments.get(reply_user, "未知")
                
                self._process_nested_replies(replies, process_reply_for_cocomment)
            
            # 在該影片下留言的所有用戶之間建立邊
            video_users_list = list(video_users)
            for i, u in enumerate(video_users_list):
                for v in video_users_list[i+1:]:
                    if graph.has_edge(u, v):
                        graph[u][v]['weight'] += 1
                    else:
                        graph.add_edge(u, v, weight=1)
        
        logger.info(f"✅ 共現圖建圖完成：{len(user_nodes)} 個用戶節點，{graph.number_of_edges()} 條邊")
        return graph, node_sentiments, user_nodes
    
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
        
        # 4. 建立共現圖
        logger.info("建立共現圖...")
        cocomment_graph, node_sentiments, user_nodes = self._build_cocomment_graph(
            all_data, video_to_legislator
        )
        
        # 5. 建立回覆圖
        logger.info("建立回覆圖...")
        reply_graph, _ = self._build_reply_graph(all_data, video_to_legislator)
        
        # 6. 計算全網路的 Eigenvector Centrality
        logger.info("計算全網路的 Eigenvector Centrality...")
        eigenvector_cocomment = self._calculate_eigenvector_centrality(cocomment_graph)
        
        # 7. 計算回覆網路的 in-degree 和 out-degree
        reply_in_degree = {}
        reply_out_degree = {}
        if reply_graph:
            for user in reply_graph.nodes():
                reply_in_degree[user] = reply_graph.in_degree(user)
                reply_out_degree[user] = reply_graph.out_degree(user)
        
        # 8. 建立用戶屬性映射（每個用戶參與哪些立委、留言統計、留言內容）
        user_attributes = {}
        user_comment_details = defaultdict(lambda: {
            "video_count": set(),  # 參與的影片數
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
                        user_comment_details[user_id]["total_comments"] += 1
                        user_comment_details[user_id]["main_comments"] += 1
                        
                        # 收集留言內容
                        comment_text = main_comment.get("留言內容", "").strip()
                        if comment_text:
                            if len(user_comment_details[user_id]["comment_contents"]) < 10:
                                user_comment_details[user_id]["comment_contents"].append(comment_text)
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
                        user_comment_details[reply_user]["total_comments"] += 1
                        user_comment_details[reply_user]["replies"] += 1
                        
                        # 收集回覆內容
                        reply_text = reply_dict.get("回覆留言內容", "").strip()
                        if not reply_text:
                            reply_text = reply_dict.get("回覆留言", "").strip()
                        if reply_text:
                            if len(user_comment_details[reply_user]["comment_contents"]) < 10:
                                user_comment_details[reply_user]["comment_contents"].append(reply_text)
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
        
        # 轉換 user_comment_details 的集合為數字
        user_comment_stats = {}
        for user_id, details in user_comment_details.items():
            user_comment_stats[user_id] = {
                "video_count": len(details["video_count"]),
                "total_comments": details["total_comments"],
                "main_comments": details["main_comments"],
                "replies": details["replies"],
                "replied_count": details["replied_count"],
                "comment_contents": details["comment_contents"][:10],  # 最多保留 10 條
                "avg_comment_length": sum(details["comment_lengths"]) / len(details["comment_lengths"]) if details["comment_lengths"] else 0,
            }
        
        result = {
            "cocomment_graph": cocomment_graph,
            "reply_graph": reply_graph,
            "node_sentiments": node_sentiments,
            "user_attributes": user_attributes,
            "user_comment_stats": user_comment_stats,  # 新增：用戶留言統計
            "eigenvector_cocomment": eigenvector_cocomment,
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
        從全網路中提取各立委的 Eigenvector（不重新計算圖）
        
        返回：
        - 各立委的核心用戶列表（每個立委 Top 20）
        """
        logger.info("從全網路中提取各立委的 Eigenvector...")
        
        cocomment_graph = all_network_result.get("cocomment_graph")
        user_attributes = all_network_result.get("user_attributes", {})
        node_sentiments = all_network_result.get("node_sentiments", {})
        reply_in_degree = all_network_result.get("reply_in_degree", {})
        reply_out_degree = all_network_result.get("reply_out_degree", {})
        
        if not cocomment_graph:
            logger.warning("全網路結果中沒有共現圖")
            return []
        
        # 按立委分組用戶
        legislator_users = defaultdict(set)
        for user, attrs in user_attributes.items():
            for legislator in attrs.get("legislators", []):
                legislator_users[legislator].add(user)
        
        if targets:
            legislator_users = {k: v for k, v in legislator_users.items() if k in targets}
        
        logger.info(f"找到 {len(legislator_users)} 位立委的用戶資料")
        
        # 為每個立委計算 Eigenvector
        legislator_core_users = []
        
        for legislator, users in legislator_users.items():
            if not users:
                continue
            
            try:
                # 從全圖中提取子圖
                subgraph = cocomment_graph.subgraph(users).copy()
                
                if subgraph.number_of_nodes() == 0:
                    continue
                
                # 計算該子圖的 Eigenvector
                subgraph_eigenvector = self._calculate_eigenvector_centrality(subgraph)
                
                # 為該立委的每個用戶建立資料
                for user in users:
                    if user not in subgraph_eigenvector:
                        continue
                    
                    attrs = user_attributes.get(user, {})
                    legislator_core_users.append({
                        "立委": legislator,
                        "user_id": user,
                        "eigenvector_score": subgraph_eigenvector[user],
                        "in_degree": reply_in_degree.get(user, 0),
                        "out_degree": reply_out_degree.get(user, 0),
                        "pos_neg": node_sentiments.get(user, "未知"),
                        "參與立委數": len(attrs.get("legislators", [])),
                        "參與立委列表": ", ".join(sorted(attrs.get("legislators", []))),
                    })
                
            except Exception as e:
                logger.error(f"❌ 處理 {legislator} 的核心用戶時發生錯誤: {e}")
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
            
            # ========== Sheet 1：全台跨立委討論的核心用戶排行榜（Top 1000）==========
            logger.info("正在生成 Sheet 1: 全台核心用戶Top1000...")
            eigenvector_cocomment = all_network_result.get("eigenvector_cocomment", {})
            user_attributes = all_network_result.get("user_attributes", {})
            user_comment_stats = all_network_result.get("user_comment_stats", {})
            node_sentiments = all_network_result.get("node_sentiments", {})
            reply_in_degree = all_network_result.get("reply_in_degree", {})
            reply_out_degree = all_network_result.get("reply_out_degree", {})
            
            user_eigenvector_data = []
            for user, eigenvector_score in eigenvector_cocomment.items():
                attrs = user_attributes.get(user, {})
                stats = user_comment_stats.get(user, {})
                
                # 整理留言內容（最多 10 條，用分號分隔）
                comment_contents = stats.get("comment_contents", [])
                comment_contents_str = " | ".join(comment_contents[:10]) if comment_contents else ""
                
                user_eigenvector_data.append({
                    "user_id": user,
                    "eigenvector_score": eigenvector_score,
                    "in_degree": reply_in_degree.get(user, 0),
                    "out_degree": reply_out_degree.get(user, 0),
                    "pos_neg": node_sentiments.get(user, "未知"),
                    "參與立委數": len(attrs.get("legislators", [])),
                    "參與立委列表": ", ".join(sorted(attrs.get("legislators", []))),
                    "留言影片數": stats.get("video_count", 0),
                    "總留言次數": stats.get("total_comments", 0),
                    "主留言數": stats.get("main_comments", 0),
                    "回覆數": stats.get("replies", 0),
                    "被回覆數": stats.get("replied_count", 0),
                    "平均留言長度": round(stats.get("avg_comment_length", 0), 1),
                    "留言內容": comment_contents_str,
                })
            
            # 按 Eigenvector 排序，只保留前 1000 名
            user_eigenvector_data_sorted = sorted(
                user_eigenvector_data,
                key=lambda x: x["eigenvector_score"],
                reverse=True
            )[:1000]
            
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
                    "user_id": f"【說明】此分頁包含全網路中 Eigenvector 最高的前 1000 名用戶（共 {len(eigenvector_cocomment):,} 名用戶）。這些用戶可能是政治 KOL、粉專側翼或網軍。",
                    "eigenvector_score": f"【指標說明】eigenvector_score：基於共現圖（無向）計算，衡量用戶在全網路中的核心程度。連接到其他高影響力用戶的用戶會有更高的分數。\n【注意】全網路的 Eigenvector 分數通常較小（0.000xxx），因為圖規模很大（{len(eigenvector_cocomment):,} 個節點）。分數的相對大小比絕對大小更重要。",
                    "in_degree": "【指標說明】in_degree：回覆圖中被回覆的次數（被關注度）。in-degree 高表示被攻擊/被詢問的焦點。",
                    "out_degree": "【指標說明】out_degree：回覆圖中主動回覆的次數（主動參與度）。out-degree 高表示主動攻擊者、客服型帳號、帶節奏者。",
                    "pos_neg": "【指標說明】pos_neg：情感標籤。POSITIVE=反對罷免，NEGATIVE=支持罷免。結合 Eigenvector 可判斷是護衛隊核心還是黑粉核心。",
                    "參與立委數": "【指標說明】參與立委數：該用戶在多少位立委的影片下留言過。用於識別跨立委活躍的用戶。",
                    "參與立委列表": "【指標說明】參與立委列表：該用戶參與討論的立委名稱列表。",
                    "留言影片數": "【指標說明】留言影片數：該用戶在多少部影片下留言過（主留言或回覆都算）。",
                    "總留言次數": "【指標說明】總留言次數：該用戶的總留言數（主留言 + 回覆）。",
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
            
            # ========== Sheet 3：抱團用戶群組（>=3 人）==========
            logger.info("正在生成 Sheet 3: 抱團用戶群組...")
            cocomment_graph = all_network_result.get("cocomment_graph")
            if cocomment_graph:
                # 轉換為無向圖（如果 A 和 B 有共現，則視為有連接）
                undirected = cocomment_graph.to_undirected()
                
                # 找出所有 clique（完全子圖，>=3 人）
                cliques = list(nx.find_cliques(undirected))
                large_cliques = [clique for clique in cliques if len(clique) >= 3]
                
                # 按群組大小排序
                large_cliques_sorted = sorted(large_cliques, key=len, reverse=True)
                
                clique_data = []
                for idx, clique in enumerate(large_cliques_sorted, 1):
                    # 統計群組中的情感分佈
                    positive_count = sum(1 for user in clique if node_sentiments.get(user) == "POSITIVE")
                    negative_count = sum(1 for user in clique if node_sentiments.get(user) == "NEGATIVE")
                    neutral_count = sum(1 for user in clique if node_sentiments.get(user) == "NEUTRAL")
                    
                    # 取得群組成員的 Eigenvector 分數
                    clique_eigenvector_scores = [
                        (user, eigenvector_cocomment.get(user, 0.0)) 
                        for user in clique
                    ]
                    clique_eigenvector_scores.sort(key=lambda x: x[1], reverse=True)
                    
                    # 整理用戶名稱列表（按 Eigenvector 排序）
                    user_names = [user for user, _ in clique_eigenvector_scores]
                    user_names_str = ", ".join(user_names)
                    
                    clique_data.append({
                        "群組ID": idx,
                        "群組人數": len(clique),
                        "POSITIVE人數": positive_count,
                        "NEGATIVE人數": negative_count,
                        "NEUTRAL人數": neutral_count,
                        "用戶名稱": user_names_str,
                    })
                
                if clique_data:
                    df_cliques = pd.DataFrame(clique_data)
                    description_row = pd.DataFrame([{
                        "群組ID": "【說明】此分頁包含抱團用戶群組（>=3 人，相互有共現關係）。群組中的用戶經常在同一影片下留言，可能是同一陣營的活躍用戶。",
                        "群組人數": "",
                        "POSITIVE人數": "群組中 POSITIVE（反對罷免）用戶數",
                        "NEGATIVE人數": "群組中 NEGATIVE（支持罷免）用戶數",
                        "NEUTRAL人數": "群組中 NEUTRAL（中立）用戶數",
                        "用戶名稱": "群組成員列表（按 Eigenvector 分數排序）",
                    }])
                    df_cliques = pd.concat([description_row, df_cliques], ignore_index=True)
                    df_cliques.to_excel(writer, sheet_name='3_抱團用戶群組', index=False)
                    logger.info(f"✅ Sheet 3 完成（{len(clique_data)} 個群組）")
                else:
                    logger.info("✅ Sheet 3 完成（沒有找到 >=3 人的群組）")
            else:
                logger.warning("沒有共現圖，無法檢測抱團群組")
        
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

