#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
YouTube 回覆關係 2D 網路視覺化工具

功能：
1. 建立回覆關係圖（有向圖）：A 回覆 B → 邊 (A, B)，帶箭頭表示方向
2. 只顯示立委和與立委直接連線的用戶（分數最高/連線最多）
3. 中間是立委名稱，周圍是用戶
4. 邊粗細：使用線性關係計算（根據所有邊的權重範圍正規化到 0.5-10）
5. 節點大小：根據 Eigenvector score（重要程度越高，節點越大，範圍 10-50）
6. 節點顏色：藍色=反對罷免（POSITIVE），綠色=支持罷免（NEGATIVE）
7. 邊顏色：根據回覆者的立場（藍色=反對罷免，綠色=支持罷免）
8. 箭頭：線段有箭頭代表方向性，代表他是在針對誰

使用方式：
  python backend/analytics/scripts/yt_reply_network_3d.py --legislator 徐巧芯
  python backend/analytics/scripts/yt_reply_network_3d.py --legislator 徐巧芯 --group 剷除黑心
  python backend/analytics/scripts/yt_reply_network_3d.py --legislator 徐巧芯 --query-user 邱若華
"""

import argparse
import json
import logging
import math
from pathlib import Path
from typing import Dict, List, Any, Optional, Set, Tuple
from collections import defaultdict

import networkx as nx
import numpy as np

try:
    import matplotlib.pyplot as plt
    import matplotlib.patches as mpatches
    from matplotlib.patches import FancyBboxPatch, FancyArrowPatch
    MATPLOTLIB_AVAILABLE = True
except ImportError:
    MATPLOTLIB_AVAILABLE = False
    logging.warning("matplotlib 未安裝，無法建立視覺化。請執行：pip install matplotlib")

try:
    import plotly.graph_objects as go
    PLOTLY_AVAILABLE = True
except ImportError:
    PLOTLY_AVAILABLE = False
    logging.warning("plotly 未安裝，無法建立 HTML 視覺化。請執行：pip install plotly")

try:
    import pandas as pd
    PANDAS_AVAILABLE = True
except ImportError:
    PANDAS_AVAILABLE = False
    logging.warning("pandas 未安裝，無法讀取 modularity 結果")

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
_project_root = Path(__file__).parent.parent.parent.parent


class ReplyNetwork3DVisualizer:
    """
    回覆關係 3D 視覺化器
    
    功能：
    - 從 YouTube JSON 資料建立回覆關係圖
    - 計算 Eigenvector Centrality
    - 檢測抱團和閉環
    - 生成 3D 視覺化
    """
    
    def __init__(
        self,
        backup_dir: Optional[str] = None,
        mongo_uri: str = "mongodb://localhost:27017/",
        db_name: str = "legislator_recall",
    ) -> None:
        """
        初始化視覺化器
        
        參數：
        - backup_dir: YouTube JSON 資料目錄路徑
        - mongo_uri: MongoDB 連線字串
        - db_name: MongoDB 資料庫名稱
        """
        # 處理備份目錄路徑
        if backup_dir is None:
            backup_dir = _project_root / "backend" / "backups" / "data" / "youtube"
        else:
            if not Path(backup_dir).is_absolute():
                backup_dir = _project_root / backup_dir
            else:
                backup_dir = Path(backup_dir)
        self.backup_dir = Path(backup_dir)
        
        # MongoDB 連線參數
        self.mongo_uri = mongo_uri
        self.db_name = db_name
        self.client = None
        self.db = None
        
        # 用戶情感標籤
        self.user_sentiments: Dict[str, str] = {}
    
    def _load_user_sentiments(self, legislator_name: str) -> None:
        """從 MongoDB 載入用戶情感標籤"""
        if not MONGO_AVAILABLE:
            logger.warning("pymongo 未安裝，無法載入用戶情感標籤")
            return
        
        try:
            self.client = MongoClient(self.mongo_uri)
            self.db = self.client[self.db_name]
            collection = self.db['crawler_data']
            
            # 查詢該立委的所有留言資料（使用正確的欄位名稱）
            query = {
                "$or": [
                    {"target": legislator_name},
                    {"legislator_name": legislator_name}
                ],
                "platform": "youtube"
            }
            
            # 只取得需要的欄位
            projection = {"user_name": 1, "情感標籤": 1, "_id": 0}
            
            cursor = collection.find(query, projection=projection)
            count = 0
            
            for doc in cursor:
                # 處理用戶名（保留 @ 符號，因為 MongoDB 存的是帶 @ 的）
                user_name = doc.get('user_name', '').strip()
                if not user_name:
                    continue
                
                # 取得情感標籤（使用正確的欄位名稱）
                sentiment = doc.get('情感標籤', '').strip().upper()
                if sentiment in ["POSITIVE", "NEGATIVE", "NEUTRAL"]:
                    # 正規化用戶名（移除 @ 用於匹配）
                    normalized_name = self._normalize_username(user_name)
                    if normalized_name:
                        self.user_sentiments[normalized_name] = sentiment
                        count += 1
            
            logger.info(f"✅ 已載入 {count} 個用戶的情感標籤")
            
        except Exception as e:
            logger.warning(f"⚠️  載入用戶情感標籤失敗: {e}")
            import traceback
            logger.debug(traceback.format_exc())
    
    def _normalize_username(self, username: str) -> str:
        """正規化用戶名"""
        if not username:
            return ""
        # 移除 @ 符號和空白
        username = username.strip().replace('@', '')
        return username
    
    def _load_youtube_data(self, legislator_name: str, group_filter: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        載入 YouTube JSON 資料
        
        參數：
        - legislator_name: 立委名稱
        - group_filter: 群組過濾（例如 "剷除黑心"）
        
        返回：
        - YouTube 資料列表
        """
        # 嘗試多個可能的檔案路徑
        possible_paths = [
            self.backup_dir / f"{legislator_name}.json",
            _project_root / "backend" / "crawler" / "data" / "youtube" / "legislator" / f"{legislator_name}.json",
            _project_root / "backend" / "crawler" / "processed" / "alldata" / "legislator" / f"{legislator_name}_alldata.json",
        ]
        
        youtube_data = []
        
        for filepath in possible_paths:
            if filepath.exists():
                logger.info(f"📂 載入資料：{filepath}")
                try:
                    with open(filepath, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                        if isinstance(data, list):
                            youtube_data = data
                        else:
                            youtube_data = [data]
                    
                    # 如果指定了群組過濾，只保留該群組的資料
                    if group_filter:
                        filtered_data = []
                        for video in youtube_data:
                            filtered_comments = []
                            for comment in video.get("留言資料", []):
                                comment_group = comment.get("recall_group", "")
                                if group_filter in comment_group:
                                    filtered_comments.append(comment)
                            
                            if filtered_comments:
                                video_copy = video.copy()
                                video_copy["留言資料"] = filtered_comments
                                filtered_data.append(video_copy)
                        
                        youtube_data = filtered_data
                        logger.info(f"✅ 已過濾群組 '{group_filter}'：{len(youtube_data)} 部影片")
                    
                    break
                except Exception as e:
                    logger.warning(f"⚠️  載入 {filepath} 失敗: {e}")
                    continue
        
        if not youtube_data:
            logger.error(f"❌ 找不到 {legislator_name} 的 YouTube 資料")
        
        return youtube_data
    
    def _build_reply_graph(
        self,
        youtube_data: List[Dict[str, Any]],
        legislator_name: Optional[str] = None
    ) -> Tuple[nx.DiGraph, Dict[str, str], Dict[str, int]]:
        """
        建立回覆關係圖（有向圖）
        
        🔥 更新：支援從 MongoDB comments_history 讀取數據
        
        參數：
        - youtube_data: YouTube 資料列表
        - legislator_name: 立委名稱（用於 MongoDB 查詢）
        
        返回：
        - (graph, node_sentiments, reply_counts)
          - graph: 有向圖（A 回覆 B → 邊 (A, B)）
          - node_sentiments: 節點情感標籤
          - reply_counts: 每個用戶的回覆次數統計
        """
        graph = nx.DiGraph()
        node_sentiments: Dict[str, str] = {}
        reply_counts: Dict[Tuple[str, str], int] = defaultdict(int)  # (回覆者, 被回覆者) -> 次數
        
        # 🔥 優先從 MongoDB 讀取 comments_history
        if self.db is not None and legislator_name:
            self._build_reply_graph_from_mongodb(graph, node_sentiments, reply_counts, legislator_name)
        
        # 遍歷所有影片（從 JSON 檔案，向後兼容）
        for video in youtube_data:
            comments_data = video.get("留言資料", [])
            
            for comment_item in comments_data:
                # 處理主留言
                main_comment = comment_item.get("主留言", {})
                if not main_comment:
                    continue
                
                main_user_raw = main_comment.get("用戶名", "").strip()
                main_user = self._normalize_username(main_user_raw)
                if not main_user:
                    continue
                
                # 取得主留言的情感標籤
                main_sentiment = self.user_sentiments.get(main_user, "")
                if main_sentiment:
                    node_sentiments[main_user] = main_sentiment
                
                # 將主留言用戶加入圖中
                if not graph.has_node(main_user):
                    graph.add_node(main_user)
                
                # 處理回覆
                replies = comment_item.get("回覆", [])
                for reply in replies:
                    reply_user_raw = reply.get("回覆留言用戶", "").strip()
                    reply_user = self._normalize_username(reply_user_raw)
                    
                    if not reply_user or reply_user == main_user:
                        continue
                    
                    # 取得回覆者的情感標籤
                    reply_sentiment = self.user_sentiments.get(reply_user, "")
                    if reply_sentiment:
                        node_sentiments[reply_user] = reply_sentiment
                    
                    # 將回覆者加入圖中
                    if not graph.has_node(reply_user):
                        graph.add_node(reply_user)
                    
                    # 建立回覆邊：reply_user → main_user（回覆者指向被回覆者）
                    if graph.has_edge(reply_user, main_user):
                        graph[reply_user][main_user]["weight"] += 1
                    else:
                        graph.add_edge(reply_user, main_user, weight=1)
                    
                    # 統計回覆次數
                    reply_counts[(reply_user, main_user)] += 1
        
        logger.info(f"✅ 建立回覆圖：{graph.number_of_nodes()} 個節點，{graph.number_of_edges()} 條邊")
        
        return graph, node_sentiments, dict(reply_counts)
    
    def _build_reply_graph_from_mongodb(
        self,
        graph: nx.DiGraph,
        node_sentiments: Dict[str, str],
        reply_counts: Dict[Tuple[str, str], int],
        legislator_name: str
    ) -> None:
        """
        從 MongoDB comments_history 建立回覆圖
        
        參數：
        - graph: 圖對象（會修改）
        - node_sentiments: 情感標籤字典（會修改）
        - reply_counts: 回覆次數統計（會修改）
        - legislator_name: 立委名稱
        """
        if self.db is None:
            return
        
        coll = self.db["crawler_data"]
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
            
            # 將用戶加入圖中
            if not graph.has_node(current_user):
                graph.add_node(current_user)
            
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
                            
                            # 將父用戶加入圖中
                            if not graph.has_node(parent_user):
                                graph.add_node(parent_user)
                            
                            # 建立有向邊：回覆者 -> 被回覆者
                            if graph.has_edge(current_user, parent_user):
                                graph[current_user][parent_user]['weight'] += 1
                            else:
                                graph.add_edge(current_user, parent_user, weight=1)
                            
                            # 統計回覆次數
                            reply_counts[(current_user, parent_user)] += 1
                else:
                    # 主留言：如果目標是立委，建立用戶 -> 立委的邊
                    if legislator_name:
                        legislator_normalized = self._normalize_username(legislator_name)
                        if legislator_normalized and legislator_normalized != current_user:
                            if not graph.has_node(legislator_normalized):
                                graph.add_node(legislator_normalized)
                            
                            if graph.has_edge(current_user, legislator_normalized):
                                graph[current_user][legislator_normalized]['weight'] += 1
                            else:
                                graph.add_edge(current_user, legislator_normalized, weight=1)
                            
                            reply_counts[(current_user, legislator_normalized)] += 1
    
    def _calculate_eigenvector_centrality(self, graph: nx.DiGraph) -> Dict[str, float]:
        """
        計算 Eigenvector Centrality（基於回覆圖）
        
        參數：
        - graph: 有向回覆圖
        
        返回：
        - 每個節點的 Eigenvector 分數
        """
        if graph.number_of_nodes() == 0:
            return {}
        
        try:
            # 計算反向圖的 Eigenvector（被回覆越多，分數越高）
            reversed_graph = graph.reverse()
            eigenvector = nx.eigenvector_centrality(reversed_graph, max_iter=1000, weight='weight')
            logger.info(f"✅ 已計算 {len(eigenvector)} 個節點的 Eigenvector 分數")
            return eigenvector
        except Exception as e:
            logger.warning(f"⚠️  Eigenvector 計算失敗: {e}，使用 degree 代替")
            # 如果計算失敗，使用 in-degree 代替
            in_degrees = dict(graph.in_degree(weight='weight'))
            max_degree = max(in_degrees.values()) if in_degrees.values() else 1.0
            return {node: degree / max_degree for node, degree in in_degrees.items()}
    
    def _detect_cliques(self, graph: nx.DiGraph, min_size: int = 3) -> List[Set[str]]:
        """
        檢測抱團（相互回覆的群組，>= min_size 人）
        
        參數：
        - graph: 有向回覆圖
        - min_size: 最小群組大小
        
        返回：
        - 抱團群組列表
        """
        # 轉換為無向圖（如果 A 回覆 B 或 B 回覆 A，則視為有連接）
        undirected = graph.to_undirected()
        
        # 找出所有 clique（完全子圖）
        cliques = list(nx.find_cliques(undirected))
        
        # 只保留大小 >= min_size 的群組
        large_cliques = [clique for clique in cliques if len(clique) >= min_size]
        
        logger.info(f"✅ 檢測到 {len(large_cliques)} 個抱團群組（>= {min_size} 人）")
        
        return large_cliques
    
    def _detect_cycles(self, graph: nx.DiGraph, min_length: int = 2) -> List[List[str]]:
        """
        檢測閉環（a->b->c->a 或 a->b->a）
        
        參數：
        - graph: 有向回覆圖
        - min_length: 最小環長度
        
        返回：
        - 閉環列表
        """
        cycles = []
        
        # 找出所有簡單環
        try:
            simple_cycles = list(nx.simple_cycles(graph))
            
            # 只保留長度 >= min_length 的環
            for cycle in simple_cycles:
                if len(cycle) >= min_length:
                    cycles.append(cycle)
            
            logger.info(f"✅ 檢測到 {len(cycles)} 個閉環（長度 >= {min_length}）")
        except Exception as e:
            logger.warning(f"⚠️  閉環檢測失敗: {e}")
        
        return cycles
    
    def _query_user_relationships(self, graph: nx.DiGraph, username: str) -> Dict[str, Any]:
        """
        查詢特定用戶的關係
        
        參數：
        - graph: 有向回覆圖
        - username: 用戶名
        
        返回：
        - 用戶關係資訊
        """
        if not graph.has_node(username):
            return {"error": f"找不到用戶：{username}"}
        
        # 找出該用戶回覆的人（出邊）
        out_neighbors = list(graph.successors(username))
        out_edges = [(username, neighbor, graph[username][neighbor].get('weight', 1)) 
                     for neighbor in out_neighbors]
        
        # 找出回覆該用戶的人（入邊）
        in_neighbors = list(graph.predecessors(username))
        in_edges = [(neighbor, username, graph[neighbor][username].get('weight', 1)) 
                    for neighbor in in_neighbors]
        
        return {
            "用戶": username,
            "回覆的人": [{"用戶": neighbor, "次數": weight} for neighbor, weight in 
                        [(n, graph[username][n].get('weight', 1)) for n in out_neighbors]],
            "被回覆的人": [{"用戶": neighbor, "次數": weight} for neighbor, weight in 
                          [(n, graph[n][username].get('weight', 1)) for n in in_neighbors]],
            "總回覆次數": sum(weight for _, _, weight in out_edges),
            "總被回覆次數": sum(weight for _, _, weight in in_edges),
        }
    
    def visualize_3d(
        self,
        graph: nx.DiGraph,
        node_sentiments: Dict[str, str],
        eigenvector_scores: Dict[str, float],
        reply_counts: Dict[Tuple[str, str], int],
        output_path: str,
        legislator_name: str,
        use_log_scale: bool = False,
        max_nodes: Optional[int] = None,
        sentiment_filter: Optional[str] = None,
        use_gui: bool = True
    ) -> None:
        """
        生成 2D 視覺化（只顯示立委和與立委直接連線的用戶）
        
        參數：
        - graph: 有向回覆圖
        - node_sentiments: 節點情感標籤
        - eigenvector_scores: Eigenvector 分數
        - reply_counts: 回覆次數統計
        - output_path: 輸出檔案路徑
        - use_log_scale: 是否使用 log 縮放邊粗細（預設 False，直接使用權重）
        - max_nodes: 最大節點數（只顯示與立委連線最多的用戶）
        - sentiment_filter: 情感過濾（"POSITIVE" 只顯示正面，"NEGATIVE" 只顯示負面，None 顯示全部）
        - use_gui: 是否使用 GUI 視窗顯示（True=matplotlib 視窗，False=保存 HTML）
        """
        if use_gui:
            if not MATPLOTLIB_AVAILABLE:
                logger.error("matplotlib 未安裝，無法建立 GUI 視覺化。請執行：pip install matplotlib")
                logger.info("將改用 HTML 輸出...")
                use_gui = False
        
        if not use_gui:
            if not PLOTLY_AVAILABLE:
                logger.error("plotly 未安裝，無法建立 HTML 視覺化")
                return
        
        # 🔥 只保留與立委有直接連線的用戶（回覆立委或被立委回覆）
        connected_users = set()
        if legislator_name in graph:
            # 找出所有回覆立委的用戶（出邊：用戶 -> 立委）
            for user in graph.predecessors(legislator_name):
                connected_users.add(user)
            # 找出所有被立委回覆的用戶（入邊：立委 -> 用戶）
            for user in graph.successors(legislator_name):
                connected_users.add(user)
        
        if not connected_users:
            logger.warning(f"立委 {legislator_name} 沒有直接連線的用戶")
            return
        
        # 計算每個用戶與立委的連線權重
        user_weights = {}
        for user in connected_users:
            # 計算該用戶與立委的總連線權重
            weight_to_legislator = graph.get_edge_data(user, legislator_name, {}).get('weight', 0)
            weight_from_legislator = graph.get_edge_data(legislator_name, user, {}).get('weight', 0)
            user_weights[user] = weight_to_legislator + weight_from_legislator
        
        # 如果指定了情感過濾，只保留該情感的用戶
        if sentiment_filter:
            filtered_users = {user for user in connected_users if node_sentiments.get(user) == sentiment_filter}
            if not filtered_users:
                logger.warning(f"沒有 {sentiment_filter} 情感的用戶")
                return
            connected_users = filtered_users
            logger.info(f"✅ 已過濾到 {len(connected_users)} 個 {sentiment_filter} 用戶")
        
        # 🔥 預設只顯示前 30 個連線最多的用戶（避免圖表太混雜）
        default_max_nodes = max_nodes if max_nodes else 30
        if len(connected_users) > default_max_nodes:
            logger.info(f"用戶數 {len(connected_users):,} 超過限制 {default_max_nodes}，只保留連線最多的用戶...")
            sorted_users = sorted(user_weights.items(), key=lambda x: x[1], reverse=True)[:default_max_nodes]
            connected_users = set(user for user, _ in sorted_users)
            logger.info(f"✅ 已過濾到 {len(connected_users)} 個連線最多的用戶")
        
        # 建立子圖（只包含立委和直接連線的用戶，且只保留與立委的連線）
        subgraph_nodes = {legislator_name} | connected_users
        subgraph = nx.DiGraph()
        
        # 只添加節點
        for node in subgraph_nodes:
            subgraph.add_node(node)
        
        # 只添加與立委的連線（不顯示用戶之間的連線，避免混雜）
        for user in connected_users:
            # 用戶 -> 立委
            if graph.has_edge(user, legislator_name):
                weight = graph[user][legislator_name].get('weight', 1)
                subgraph.add_edge(user, legislator_name, weight=weight)
            # 立委 -> 用戶
            if graph.has_edge(legislator_name, user):
                weight = graph[legislator_name][user].get('weight', 1)
                subgraph.add_edge(legislator_name, user, weight=weight)
        
        logger.info(f"✅ 建立子圖：{subgraph.number_of_nodes()} 個節點（立委 + {len(connected_users)} 個用戶），{subgraph.number_of_edges()} 條邊（只顯示與立委的連線）")
        
        # 計算 2D 佈局（以立委為中心）
        logger.info("計算 2D 佈局（以立委為中心）...")
        pos_2d = self._compute_2d_layout_centered(subgraph, eigenvector_scores, legislator_name)
        
        # 準備節點資料
        user_nodes = list(connected_users)
        node_x = [pos_2d[node][0] for node in user_nodes]
        node_y = [pos_2d[node][1] for node in user_nodes]
        
        # 節點大小（根據 Eigenvector score，代表用戶重要程度）
        node_sizes = []
        node_colors = []
        node_texts = []
        
        # 只計算當前用戶的 Eigenvector 範圍（用於正規化）
        user_eigenvectors = [eigenvector_scores.get(node, 0.0) for node in user_nodes]
        max_eigenvector = max(user_eigenvectors) if user_eigenvectors else 1.0
        min_eigenvector = min(user_eigenvectors) if user_eigenvectors else 0.0
        
        for node in user_nodes:
            eigenvector = eigenvector_scores.get(node, 0.0)
            # 線性正規化 Eigenvector 到節點大小範圍
            if max_eigenvector > min_eigenvector:
                normalized = (eigenvector - min_eigenvector) / (max_eigenvector - min_eigenvector)
                size = 10 + normalized * 40  # 10-50（重要程度越高，節點越大）
            else:
                size = 25  # 如果所有 Eigenvector 相同，使用中間值
            node_sizes.append(size)
            
            # 節點顏色（根據立場）：藍色=反對罷免（POSITIVE），綠色=支持罷免（NEGATIVE）
            sentiment = node_sentiments.get(node, "UNKNOWN")
            if sentiment == "POSITIVE":
                color = "#3498db"  # 藍色（反對罷免）
            elif sentiment == "NEGATIVE":
                color = "#2ecc71"  # 綠色（支持罷免）
            else:
                color = "#95a5a6"  # 灰色
            node_colors.append(color)
            
            # 節點文字（hover 資訊）
            in_degree = subgraph.in_degree(node, weight='weight')
            out_degree = subgraph.out_degree(node, weight='weight')
            node_texts.append(
                f"用戶: {node}<br>"
                f"情感: {sentiment}<br>"
                f"Eigenvector: {eigenvector:.4f}<br>"
                f"被回覆: {in_degree} 次<br>"
                f"回覆他人: {out_degree} 次"
            )
        
        # 建立用戶節點 trace（2D）
        node_trace = go.Scatter(
            x=node_x,
            y=node_y,
            mode='markers',
            marker=dict(
                size=node_sizes,
                color=node_colors,
                opacity=0.9,
                line=dict(width=1, color='white')
            ),
            text=node_texts,
            hoverinfo='text',
            name='用戶'
        )
        
        # 建立立委節點（在中心，較大且特殊顏色）
        if legislator_name in pos_2d:
            legislator_x = [pos_2d[legislator_name][0]]
            legislator_y = [pos_2d[legislator_name][1]]
            
            # 計算立委的統計資訊
            legislator_in_degree = subgraph.in_degree(legislator_name, weight='weight') if legislator_name in subgraph else 0
            legislator_out_degree = subgraph.out_degree(legislator_name, weight='weight') if legislator_name in subgraph else 0
            legislator_eigenvector = eigenvector_scores.get(legislator_name, 0.0)
            
            legislator_trace = go.Scatter(
                x=legislator_x,
                y=legislator_y,
                mode='markers+text',
                text=[legislator_name],
                textposition="middle center",
                textfont=dict(size=14, color='white', family='Arial Black'),
                marker=dict(
                    size=100,  # 立委節點較大
                    color="#e74c3c",  # 紅色，突出顯示
                    opacity=0.9,
                    line=dict(width=3, color='white'),
                    symbol='diamond'  # 菱形標記
                ),
                hovertext=[f"立委: {legislator_name}<br>"
                      f"Eigenvector: {legislator_eigenvector:.4f}<br>"
                      f"被回覆: {legislator_in_degree} 次<br>"
                      f"回覆他人: {legislator_out_degree} 次"],
                hoverinfo='text',
                name='立委'
            )
        else:
            legislator_trace = None
        
        # 準備邊資料
        edge_traces = []
        
        # 根據邊的類型分組（POSITIVE, NEGATIVE, Other）
        edge_groups = {
            "POSITIVE": [],
            "NEGATIVE": [],
            "Other": []
        }
        
        # 先收集所有邊的權重，用於線性正規化
        all_weights = [data.get('weight', 1) for _, _, data in subgraph.edges(data=True)]
        max_weight = max(all_weights) if all_weights else 1.0
        min_weight = min(all_weights) if all_weights else 0.0
        
        for u, v, data in subgraph.edges(data=True):
            weight = data.get('weight', 1)
            
            # 計算邊粗細（使用線性關係正規化）
            if use_log_scale:
                # 使用 log10 基底：log10(weight + 1) * 係數
                if weight > 0:
                    thickness = max(0.5, min(10, math.log10(weight + 1) * 3))
                else:
                    thickness = 0.5
            else:
                # 線性正規化：將權重正規化到 0.5-10 的範圍
                if max_weight > min_weight:
                    normalized = (weight - min_weight) / (max_weight - min_weight)
                    thickness = 0.5 + normalized * 9.5  # 0.5 到 10
                else:
                    thickness = 5.0  # 如果所有權重相同，使用中間值
            
            # 設定邊顏色（根據回覆者的情感）
            sentiment_u = node_sentiments.get(u, "UNKNOWN")
            sentiment_v = node_sentiments.get(v, "UNKNOWN")
            
            # 邊的顏色：根據回覆者（u）的立場決定
            if sentiment_u == "POSITIVE":
                color = "#3498db"  # 藍色（反對罷免）
                group = "POSITIVE"
            elif sentiment_u == "NEGATIVE":
                color = "#2ecc71"  # 綠色（支持罷免）
                group = "NEGATIVE"
            else:
                color = "#95a5a6"  # 灰色
                group = "Other"
            
            edge_groups[group].append({
                'u': u,
                'v': v,
                'weight': weight,
                'thickness': thickness,
                'color': color
            })
        
        # 為每組邊建立 trace（每條邊單獨一個 trace 以支持不同寬度）
        # 為了性能，如果邊太多，我們會限制顯示的邊數
        max_edges_per_group = 500  # 每組最多顯示 500 條邊
        
        for group_name, edges in edge_groups.items():
            if not edges:
                continue
            
            # 如果邊太多，按權重排序，只顯示最重要的
            if len(edges) > max_edges_per_group:
                edges = sorted(edges, key=lambda e: e['weight'], reverse=True)[:max_edges_per_group]
                logger.info(f"⚠️  {group_name} 組邊數過多，僅顯示權重最高的 {max_edges_per_group} 條")
            
            # 為每條邊創建單獨的 trace（2D，帶箭頭）
            for edge in edges:
                u, v = edge['u'], edge['v']
                if u not in pos_2d or v not in pos_2d:
                    continue
                
                # 計算箭頭位置（在目標節點附近）
                x0, y0 = pos_2d[u]
                x1, y1 = pos_2d[v]
                
                # 計算方向向量
                dx = x1 - x0
                dy = y1 - y0
                length = math.sqrt(dx*dx + dy*dy)
                
                if length > 0:
                    # 正規化方向向量
                    dx_norm = dx / length
                    dy_norm = dy / length
                    
                    # 箭頭起點（稍微遠離源節點）
                    arrow_start_x = x0 + dx_norm * 15  # 假設節點半徑約 15
                    arrow_start_y = y0 + dy_norm * 15
                    
                    # 箭頭終點（稍微遠離目標節點）
                    arrow_end_x = x1 - dx_norm * 15
                    arrow_end_y = y1 - dy_norm * 15
                    
                    # 繪製線段
                    edge_trace = go.Scatter(
                        x=[arrow_start_x, arrow_end_x],
                        y=[arrow_start_y, arrow_end_y],
                        mode='lines',
                        line=dict(
                            width=edge['thickness'],  # 直接使用權重作為粗細
                            color=edge['color']
                        ),
                        hoverinfo='text',
                        text=f"{u} → {v}<br>回覆次數: {edge['weight']}",
                        name=group_name,
                        showlegend=(edge == edges[0]),  # 只在第一條邊時顯示圖例
                        legendgroup=group_name  # 將同一組的邊歸為同一圖例項
                    )
                    edge_traces.append(edge_trace)
                    
                    # 添加箭頭（使用 annotation）
                    # 注意：箭頭會在 layout 中添加
        
        # 建立圖表
        sentiment_title = {
            "POSITIVE": "正面",
            "NEGATIVE": "負面",
            None: "全部"
        }.get(sentiment_filter, "全部")
        
        # 組合所有 traces（邊、用戶節點、立委節點）
        all_traces = [*edge_traces, node_trace]
        if legislator_trace:
            all_traces.append(legislator_trace)
        fig = go.Figure(data=all_traces)
        
        # 添加箭頭 annotations
        annotations = []
        for u, v, data in subgraph.edges(data=True):
            if u not in pos_2d or v not in pos_2d:
                continue
            
            x0, y0 = pos_2d[u]
            x1, y1 = pos_2d[v]
            
            # 計算方向向量
            dx = x1 - x0
            dy = y1 - y0
            length = math.sqrt(dx*dx + dy*dy)
            
            if length > 0:
                # 正規化方向向量
                dx_norm = dx / length
                dy_norm = dy / length
                
                # 箭頭終點（稍微遠離目標節點）
                arrow_end_x = x1 - dx_norm * 15
                arrow_end_y = y1 - dy_norm * 15
                
                # 設定箭頭顏色（根據回覆者的立場）
                sentiment_u = node_sentiments.get(u, "UNKNOWN")
                if sentiment_u == "POSITIVE":
                    arrow_color = "#3498db"  # 藍色（反對罷免）
                elif sentiment_u == "NEGATIVE":
                    arrow_color = "#2ecc71"  # 綠色（支持罷免）
                else:
                    arrow_color = "#95a5a6"  # 灰色
                
                annotations.append(dict(
                    ax=arrow_end_x - dx_norm * 20,  # 箭頭起點
                    ay=arrow_end_y - dy_norm * 20,
                    x=arrow_end_x,  # 箭頭終點
                    y=arrow_end_y,
                    xref="x",
                    yref="y",
                    axref="x",
                    ayref="y",
                    showarrow=True,
                    arrowhead=2,
                    arrowsize=2,
                    arrowwidth=max(1, min(10, data.get('weight', 1) * 0.3)),  # 箭頭寬度根據權重（線性縮放）
                    arrowcolor=arrow_color
                ))
        
        fig.update_layout(
            title=f"回覆關係 2D 網路圖 - {sentiment_title}",
            xaxis=dict(title="", showgrid=True, showticklabels=False, zeroline=False),
            yaxis=dict(title="", showgrid=True, showticklabels=False, zeroline=False),
            plot_bgcolor="#f5f5f5",
            paper_bgcolor="#ffffff",
            width=1600,
            height=1000,
            showlegend=True,
            annotations=annotations
        )
        
        if use_gui:
            # 使用 matplotlib GUI 視窗顯示
            self._visualize_with_matplotlib(
                subgraph, pos_2d, node_sentiments, eigenvector_scores, 
                legislator_name, sentiment_title, all_weights, max_weight, min_weight
            )
        else:
            # 儲存 HTML
            output_file = Path(output_path)
            output_file.parent.mkdir(parents=True, exist_ok=True)
            fig.write_html(str(output_file), include_plotlyjs='cdn')
            logger.info(f"✅ 已儲存 2D 視覺化：{output_file}")
    
    def _visualize_with_matplotlib(
        self,
        graph: nx.DiGraph,
        pos: Dict[str, Tuple[float, float]],
        node_sentiments: Dict[str, str],
        eigenvector_scores: Dict[str, float],
        legislator_name: str,
        sentiment_title: str,
        all_weights: List[int],
        max_weight: float,
        min_weight: float
    ) -> None:
        """
        使用 matplotlib 在 GUI 視窗中顯示網絡圖
        
        參數：
        - graph: 有向回覆圖
        - pos: 節點位置字典
        - node_sentiments: 節點情感標籤
        - eigenvector_scores: Eigenvector 分數
        - legislator_name: 立委名稱
        - sentiment_title: 情感標題
        - all_weights: 所有邊的權重列表
        - max_weight: 最大權重
        - min_weight: 最小權重
        """
        if not MATPLOTLIB_AVAILABLE:
            return
        
        # 設置中文字體（解決中文顯示問題）
        try:
            # Windows 系統字體
            plt.rcParams['font.sans-serif'] = ['Microsoft YaHei', 'SimHei', 'Arial Unicode MS', 'DejaVu Sans']
            plt.rcParams['axes.unicode_minus'] = False  # 解決負號顯示問題
        except Exception as e:
            logger.warning(f"設置中文字體失敗: {e}，將使用預設字體")
        
        # 創建圖形
        plt.figure(figsize=(16, 10))
        ax = plt.gca()
        ax.set_aspect('equal')
        ax.axis('off')
        
        # 準備節點資料
        user_nodes = [node for node in graph.nodes() if node != legislator_name]
        user_eigenvectors = [eigenvector_scores.get(node, 0.0) for node in user_nodes]
        max_eigenvector = max(user_eigenvectors) if user_eigenvectors else 1.0
        min_eigenvector = min(user_eigenvectors) if user_eigenvectors else 0.0
        
        # 繪製邊（帶箭頭）
        for u, v, data in graph.edges(data=True):
            if u not in pos or v not in pos:
                continue
            
            weight = data.get('weight', 1)
            
            # 計算邊粗細（線性正規化）
            if max_weight > min_weight:
                normalized = (weight - min_weight) / (max_weight - min_weight)
                linewidth = 0.5 + normalized * 9.5  # 0.5 到 10
            else:
                linewidth = 5.0
            
            # 設定邊顏色（根據回覆者的立場）
            sentiment_u = node_sentiments.get(u, "UNKNOWN")
            if sentiment_u == "POSITIVE":
                edge_color = "#3498db"  # 藍色（反對罷免）
            elif sentiment_u == "NEGATIVE":
                edge_color = "#2ecc71"  # 綠色（支持罷免）
            else:
                edge_color = "#95a5a6"  # 灰色
            
            # 計算箭頭位置
            x0, y0 = pos[u]
            x1, y1 = pos[v]
            dx = x1 - x0
            dy = y1 - y0
            length = math.sqrt(dx*dx + dy*dy)
            
            if length > 0:
                # 正規化方向向量
                dx_norm = dx / length
                dy_norm = dy / length
                
                # 箭頭起點和終點（稍微遠離節點，根據節點大小調整）
                # 立委節點較大，用戶節點較小
                if u == legislator_name or v == legislator_name:
                    node_radius = 0.6  # 立委節點半徑
                else:
                    node_radius = 0.2  # 用戶節點半徑
                
                arrow_start_x = x0 + dx_norm * node_radius
                arrow_start_y = y0 + dy_norm * node_radius
                arrow_end_x = x1 - dx_norm * node_radius
                arrow_end_y = y1 - dy_norm * node_radius
                
                # 繪製帶箭頭的邊（調整透明度，讓圖表更清晰）
                arrow = FancyArrowPatch(
                    (arrow_start_x, arrow_start_y),
                    (arrow_end_x, arrow_end_y),
                    arrowstyle='->',
                    mutation_scale=25,  # 增大箭頭
                    linewidth=max(1.0, linewidth),  # 最小線寬 1.0
                    color=edge_color,
                    alpha=0.7,  # 提高透明度
                    zorder=1
                )
                ax.add_patch(arrow)
        
        # 繪製用戶節點
        for node in user_nodes:
            x, y = pos[node]
            eigenvector = eigenvector_scores.get(node, 0.0)
            
            # 節點大小（根據 Eigenvector）
            if max_eigenvector > min_eigenvector:
                normalized = (eigenvector - min_eigenvector) / (max_eigenvector - min_eigenvector)
                size = 10 + normalized * 40  # 10-50
            else:
                size = 25
            
            # 節點顏色（根據立場）
            sentiment = node_sentiments.get(node, "UNKNOWN")
            if sentiment == "POSITIVE":
                node_color = "#3498db"  # 藍色（反對罷免）
            elif sentiment == "NEGATIVE":
                node_color = "#2ecc71"  # 綠色（支持罷免）
            else:
                node_color = "#95a5a6"  # 灰色
            
            # 繪製節點（調整大小比例，讓節點更明顯）
            node_radius = max(0.15, size / 300)  # 調整節點大小比例
            circle = plt.Circle((x, y), node_radius, color=node_color, alpha=0.9, zorder=2,
                              edgecolor='white', linewidth=1.5)
            ax.add_patch(circle)
            
            # 添加節點標籤（只顯示前幾個字符，避免擁擠）
            label = node[:8] + "..." if len(node) > 8 else node
            ax.text(x, y, label, fontsize=9, ha='center', va='center', 
                   color='white', weight='bold', zorder=3,
                   bbox=dict(boxstyle='round,pad=0.3', facecolor='black', alpha=0.6, edgecolor='white', linewidth=0.5))
        
        # 繪製立委節點（在中心）
        if legislator_name in pos:
            x, y = pos[legislator_name]
            # 立委節點較大
            circle = plt.Circle((x, y), 0.6, color="#e74c3c", alpha=0.95, zorder=2,
                              edgecolor='white', linewidth=3)
            ax.add_patch(circle)
            ax.text(x, y, legislator_name, fontsize=16, ha='center', va='center',
                   color='white', weight='bold', zorder=3,
                   bbox=dict(boxstyle='round,pad=0.5', facecolor='black', alpha=0.7, edgecolor='white', linewidth=1))
        
        # 設置標題
        plt.title(f"回覆關係 2D 網路圖 - {sentiment_title}\n立委: {legislator_name}\n（只顯示與立委的連線，{len(user_nodes)} 個範例用戶）", 
                 fontsize=16, pad=20)
        
        # 添加圖例
        positive_patch = mpatches.Patch(color='#3498db', label='反對罷免 (POSITIVE)')
        negative_patch = mpatches.Patch(color='#2ecc71', label='支持罷免 (NEGATIVE)')
        plt.legend(handles=[positive_patch, negative_patch], loc='upper right', fontsize=10)
        
        # 調整佈局
        plt.tight_layout()
        
        # 顯示視窗
        logger.info("✅ 正在顯示 GUI 視窗...")
        plt.show()
    
    def _compute_2d_layout_centered(
        self,
        graph: nx.DiGraph,
        eigenvector_scores: Dict[str, float],
        legislator_name: str,
        max_iter: int = 50
    ) -> Dict[str, Tuple[float, float]]:
        """
        計算 2D 佈局位置（以立委為中心，用戶圍繞立委，根據 Eigenvector 調整距離）
        
        參數：
        - graph: 有向回覆圖
        - eigenvector_scores: Eigenvector 分數
        - legislator_name: 立委名稱
        - max_iter: 迭代次數
        
        返回：
        - 節點名稱 -> (x, y) 座標的映射
        """
        import time
        start_time = time.time()
        num_nodes = graph.number_of_nodes()
        
        logger.info(f"計算 2D 佈局位置（{num_nodes:,} 個節點）...")
        
        # 將立委放在中心 (0, 0)
        pos_2d = {legislator_name: (0.0, 0.0)}
        
        # 其他用戶圍繞立委排列（圓形佈局，根據 Eigenvector 調整距離）
        user_nodes = [node for node in graph.nodes() if node != legislator_name]
        num_users = len(user_nodes)
        
        if num_users > 0:
            # 計算 Eigenvector 範圍（用於調整距離）
            user_eigenvectors = [eigenvector_scores.get(node, 0.0) for node in user_nodes]
            max_eigenvector = max(user_eigenvectors) if user_eigenvectors else 1.0
            min_eigenvector = min(user_eigenvectors) if user_eigenvectors else 0.0
            
            # 基礎半徑（根據用戶數量動態調整）
            base_radius = max(3.0, min(6.0, 2.0 + num_users * 0.15))
            
            # 將用戶均勻分佈在圓周上，重要用戶（Eigenvector 高）距離更遠
            for i, user in enumerate(user_nodes):
                angle = 2 * math.pi * i / num_users
                
                # 根據 Eigenvector 調整半徑（重要用戶更遠，讓圖表更清晰）
                eigenvector = eigenvector_scores.get(user, 0.0)
                if max_eigenvector > min_eigenvector:
                    normalized = (eigenvector - min_eigenvector) / (max_eigenvector - min_eigenvector)
                    radius = base_radius + normalized * 2.0  # 基礎半徑 + 額外距離
                else:
                    radius = base_radius
                
                x = radius * math.cos(angle)
                y = radius * math.sin(angle)
                pos_2d[user] = (x, y)
        
        elapsed = time.time() - start_time
        logger.info(f"✅ 計算完成，共 {len(pos_2d):,} 個節點，耗時 {elapsed:.1f} 秒")
        return pos_2d
    
    def close(self) -> None:
        """關閉 MongoDB 連線"""
        if self.client:
            self.client.close()


def find_top_q_legislator(modularity_output_path: str) -> Optional[str]:
    """
    從 modularity 輸出檔案中找到 Q 值最高的立委
    
    參數：
    - modularity_output_path: modularity Excel 輸出檔案路徑
    
    返回：
    - Q 值最高的立委名稱，如果找不到則返回 None
    """
    if not PANDAS_AVAILABLE:
        logger.warning("pandas 未安裝，無法讀取 modularity 結果")
        return None
    
    try:
        import pandas as pd
        
        # 處理路徑：如果是相對路徑，轉換為絕對路徑
        if not Path(modularity_output_path).is_absolute():
            analytics_dir = Path(__file__).parent.parent
            modularity_file = analytics_dir / modularity_output_path
        else:
            modularity_file = Path(modularity_output_path)
        
        if not modularity_file.exists():
            logger.warning(f"找不到 modularity 結果檔案: {modularity_file}")
            logger.warning(f"   嘗試的絕對路徑: {modularity_file.resolve()}")
            # 嘗試其他可能的路徑
            possible_paths = [
                _project_root / "backend" / "analytics" / "outputs" / "modularity" / "youtube_modularity_full_results_new.xlsx",
                analytics_dir / "outputs" / "modularity" / "youtube_modularity_full_results_new.xlsx",
                _project_root / "backend" / "analytics" / "outputs" / "modularity" / "youtube_modularity_results_new.xlsx",
                _project_root / "backend" / "analytics" / "outputs" / "modularity" / "youtube_modularity_results.xlsx",
            ]
            for path in possible_paths:
                if path.exists():
                    logger.info(f"找到 modularity 結果檔案: {path}")
                    modularity_file = path
                    break
            else:
                logger.error("無法找到 modularity 結果檔案，請確認已執行 yt_modularity_full.py")
                return None
        
        df = pd.read_excel(modularity_file, sheet_name='3_各立委Q值表')
        
        # 檢查可用的 Q 值欄位（兼容舊版和新版）
        q_column = None
        if 'Q值_總體' in df.columns:
            q_column = 'Q值_總體'
        elif 'Q值' in df.columns:
            q_column = 'Q值'
        else:
            logger.error(f"Excel 檔案中找不到 Q 值欄位。可用欄位: {df.columns.tolist()}")
            return None
        
        logger.info(f"使用 Q 值欄位: {q_column}")
        
        # 收集所有立委的 Q 值，找出最高的
        legislator_q_values = []
        
        for idx, row in df.iterrows():
            legislator = row.get('立委')
            if pd.notna(legislator) and legislator != '' and not str(legislator).startswith('【'):
                # 讀取 Q 值
                q_value_raw = row.get(q_column, 0)
                
                # 處理不同類型的值（可能是數字、字串、或 NaN）
                if pd.isna(q_value_raw):
                    continue
                
                try:
                    # 轉換為字串並清理
                    q_value_str = str(q_value_raw).replace(',', '').strip()
                    # 移除可能的格式化字符
                    q_value_str = q_value_str.replace('nan', '').replace('N/A', '').strip()
                    if not q_value_str or q_value_str == '':
                        continue
                    
                    q_value = float(q_value_str)
                    if q_value > 0:  # 只考慮 Q 值 > 0 的立委
                        legislator_q_values.append((str(legislator), q_value))
                except (ValueError, AttributeError, TypeError) as e:
                    logger.debug(f"無法解析 Q 值: {q_value_raw} (類型: {type(q_value_raw)}) - {e}")
                    continue
        
        if legislator_q_values:
            # 按 Q 值排序，找出最高的
            legislator_q_values.sort(key=lambda x: x[1], reverse=True)
            top_legislator, top_q = legislator_q_values[0]
            logger.info(f"找到 Q 值最高的立委：{top_legislator} (Q = {top_q:.6f})")
            logger.info(f"共找到 {len(legislator_q_values)} 個有效立委的 Q 值")
            return str(top_legislator)
        
        logger.warning("無法從 modularity 結果中找到有效的立委")
        return None
    except Exception as e:
        logger.warning(f"讀取 modularity 結果失敗: {e}")
        return None


def parse_args():
    """解析命令行參數"""
    parser = argparse.ArgumentParser(description="回覆關係 3D 網路視覺化")
    parser.add_argument("--legislator", default=None, help="立委名稱（例如：徐巧芯）。如果不指定，會自動從 modularity 結果中選擇 Q 值最高的立委")
    parser.add_argument("--modularity-output", default="outputs/modularity/youtube_modularity_full_results_new.xlsx", help="Modularity 輸出檔案路徑（用於自動選擇立委）")
    parser.add_argument("--group", default=None, help="群組過濾（例如：剷除黑心）")
    parser.add_argument("--query-user", default=None, help="查詢特定用戶的關係（例如：邱若華）")
    parser.add_argument("--output-dir", default=None, help="輸出目錄（預設：backend/analytics/outputs/visualization）")
    parser.add_argument("--max-nodes", type=int, default=None, help="最大節點數")
    parser.add_argument("--use-log-scale", action="store_true", help="使用 log 縮放邊粗細")
    parser.add_argument("--gui", action="store_true", default=True, help="使用 GUI 視窗顯示（預設：True）")
    parser.add_argument("--html", action="store_true", help="保存為 HTML 文件（預設：使用 GUI）")
    parser.add_argument("--backup-dir", default=None, help="YouTube JSON 資料目錄")
    parser.add_argument("--mongo-uri", default="mongodb://localhost:27017/", help="MongoDB 連線字串")
    parser.add_argument("--db-name", default="legislator_recall", help="MongoDB 資料庫名稱")
    
    return parser.parse_args()


def main() -> None:
    """主函數"""
    args = parse_args()
    
    # 如果沒有指定立委，從 modularity 結果中自動選擇 Q 值最高的立委
    legislator_name = args.legislator
    if not legislator_name:
        logger.info("未指定立委，從 modularity 結果中自動選擇 Q 值最高的立委...")
        legislator_name = find_top_q_legislator(args.modularity_output)
        if not legislator_name:
            logger.error("無法自動選擇立委，請使用 --legislator 參數指定")
            return
        logger.info(f"✅ 自動選擇立委：{legislator_name}")
    
    visualizer = ReplyNetwork3DVisualizer(
        args.backup_dir,
        args.mongo_uri,
        args.db_name
    )
    
    try:
        # 載入用戶情感標籤
        logger.info("載入用戶情感標籤...")
        visualizer._load_user_sentiments(legislator_name)
        
        # 載入 YouTube 資料
        logger.info(f"載入 {legislator_name} 的 YouTube 資料...")
        youtube_data = visualizer._load_youtube_data(legislator_name, args.group)
        
        if not youtube_data:
            logger.error("無法載入資料")
            return
        
        # 建立回覆圖
        logger.info("建立回覆關係圖...")
        graph, node_sentiments, reply_counts = visualizer._build_reply_graph(youtube_data, legislator_name)
        
        if graph.number_of_nodes() == 0:
            logger.error("圖中沒有節點")
            return
        
        # 計算 Eigenvector
        logger.info("計算 Eigenvector Centrality...")
        eigenvector_scores = visualizer._calculate_eigenvector_centrality(graph)
        
        # 檢測抱團
        logger.info("檢測抱團群組...")
        cliques = visualizer._detect_cliques(graph, min_size=3)
        logger.info(f"抱團群組（>=3 人）：{len(cliques)} 個")
        for i, clique in enumerate(cliques[:10], 1):  # 只顯示前 10 個
            logger.info(f"  群組 {i}: {', '.join(list(clique)[:5])}... ({len(clique)} 人)")
        
        # 檢測閉環
        logger.info("檢測閉環...")
        cycles = visualizer._detect_cycles(graph, min_length=2)
        logger.info(f"閉環（>=2 人）：{len(cycles)} 個")
        for i, cycle in enumerate(cycles[:10], 1):  # 只顯示前 10 個
            logger.info(f"  閉環 {i}: {' → '.join(cycle)} → {cycle[0]}")
        
        # 查詢特定用戶
        if args.query_user:
            logger.info(f"查詢用戶 {args.query_user} 的關係...")
            relationships = visualizer._query_user_relationships(graph, args.query_user)
            print("\n=== 用戶關係 ===")
            print(json.dumps(relationships, ensure_ascii=False, indent=2))
        
        # 確定輸出目錄
        if args.output_dir:
            output_dir = Path(args.output_dir)
        else:
            output_dir = _project_root / "backend" / "analytics" / "outputs" / "visualization"
        output_dir.mkdir(parents=True, exist_ok=True)
        
        group_suffix = f"_{args.group}" if args.group else ""
        
        # 生成一張包含所有節點的圖（不過濾情感）
        logger.info("生成 2D 視覺化（全部節點）...")
        output_path = output_dir / f"reply_network_2d_{legislator_name}{group_suffix}.html"
        # 決定使用 GUI 還是 HTML
        use_gui = args.gui and not args.html
        
        visualizer.visualize_3d(
            graph,
            node_sentiments,
            eigenvector_scores,
            reply_counts,
            str(output_path),
            legislator_name,
            args.use_log_scale,
            args.max_nodes,
            sentiment_filter=None,  # 不過濾，顯示全部
            use_gui=use_gui
        )
        
        print("\n=== 分析摘要 ===")
        print(f"立委: {legislator_name}")
        print(f"節點數: {graph.number_of_nodes():,}")
        print(f"邊數: {graph.number_of_edges():,}")
        print(f"抱團群組（>=3 人）: {len(cliques)} 個")
        print(f"閉環（>=2 人）: {len(cycles)} 個")
        print(f"\n✅ 完成！視覺化檔案：")
        print(f"  - {output_path}")
        
    finally:
        visualizer.close()


if __name__ == "__main__":
    main()

