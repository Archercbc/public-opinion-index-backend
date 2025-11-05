#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
YouTube Modularity 計算模組（選項 B：真正的雙社群 Modularity）

功能:
- 從 backend/backups/data/youtube/legislator/*.json 讀取留言回復關係
- 從 MongoDB crawler_data 查詢用戶的情感標籤（POSITIVE/NEGATIVE/NEUTRAL）
- 記錄所有用戶的互動（不限情感標籤），建立完整的互動網路
- 以「留言回復關係」建構使用者-使用者無向加權圖
- 基於情感標籤進行社群劃分，計算真正的雙社群 Modularity 值

使用方式（需於 venv 中執行）:
  python -m analytics.yt_modularity_full
  
  或指定參數：
  python -m analytics.yt_modularity_full --targets 羅智強 鄭麗文

注意:
- POSITIVE = 反對罷免 = 與立委同一立場
- NEGATIVE = 支持罷免
- 記錄所有用戶的互動（POSITIVE/NEGATIVE/NEUTRAL），不限制只記錄 POSITIVE
- 社群劃分基於情感標籤（POSITIVE/NEGATIVE/NEUTRAL），不是演算法
- 此版本計算「真正的雙社群 Modularity」，可反映「支持 vs 反對」的對立程度
- 詳細公式說明請參考 modularity_formula_explanation.md
"""

import argparse
import csv
import json
import logging
import os
from pathlib import Path
from typing import Dict, List, Any, Tuple, Optional, Set

# 取得專案根目錄（backend 的上一層）
_current_file = Path(__file__).resolve()
_project_root = _current_file.parent.parent.parent  # backend/analytics -> backend -> project_root

try:
    import networkx as nx
except Exception as e:
    raise RuntimeError("需要安裝 networkx 才能計算 modularity，請在 venv 中執行: pip install networkx") from e

try:
    from pymongo import MongoClient
except Exception as e:
    raise RuntimeError("需要安裝 pymongo 以讀取 MongoDB，請在 venv 中執行: pip install pymongo") from e


logger = logging.getLogger(__name__)


class YouTubeModularityAnalyzerFull:
    """YouTube Modularity 計算器（選項 B：記錄所有用戶互動，計算真正的雙社群 Modularity）"""

    def __init__(
        self,
        backup_dir: Optional[str] = None,
        mongo_uri: str = "mongodb://localhost:27017/",
        db_name: str = "legislator_recall",
    ) -> None:
        if backup_dir is None:
            backup_dir = _project_root / "backend" / "backups" / "data" / "youtube"
        else:
            if not Path(backup_dir).is_absolute():
                backup_dir = _project_root / backup_dir
            else:
                backup_dir = Path(backup_dir)
        self.backup_dir = Path(backup_dir)
        logger.debug(f"備份目錄設定為: {self.backup_dir} (絕對路徑: {self.backup_dir.resolve()})")
        self.mongo_uri = mongo_uri
        self.db_name = db_name
        self.client: Optional[MongoClient] = None
        self.db = None
        self.user_sentiments: Dict[str, str] = {}

    def connect(self) -> None:
        if self.client is None:
            self.client = MongoClient(self.mongo_uri)
            self.db = self.client[self.db_name]

    def close(self) -> None:
        try:
            if self.client:
                self.client.close()
        finally:
            self.client = None
            self.db = None

    def _load_user_sentiments(self, targets: Optional[List[str]] = None) -> None:
        """從 MongoDB 載入用戶的情感標籤"""
        self.connect()
        coll = self.db["crawler_data"]

        query: Dict[str, Any] = {"platform": "youtube"}
        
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
            
            if user_name and sentiment in ["POSITIVE", "NEGATIVE", "NEUTRAL"]:
                # 不移除 @ 符號（MongoDB 直接存包含 @）
                self.user_sentiments[user_name] = sentiment
                count += 1

        logger.info(f"載入 {count} 個用戶的情感標籤")

    def _normalize_username(self, username: str) -> str:
        """正規化用戶名（不移除 @ 符號，MongoDB 直接存包含 @）"""
        return username.strip()

    def _get_user_sentiment(self, username: str) -> Optional[str]:
        """取得用戶的情感標籤（找不到用戶不預設為 NEUTRAL）"""
        normalized = self._normalize_username(username)
        return self.user_sentiments.get(normalized)

    def _load_youtube_json_files(self, targets: Optional[List[str]] = None, target_type: str = "legislator") -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
        """
        從 JSON 檔案讀取 YouTube 資料
        
        回傳：(資料列表, 檔案路徑 -> 立委名稱 的映射)
        """
        data_dir = self.backup_dir / target_type
        
        logger.debug(f"嘗試讀取資料目錄: {data_dir} (絕對路徑: {data_dir.resolve()})")
        
        if not data_dir.exists():
            logger.warning(f"資料目錄不存在: {data_dir}")
            logger.warning(f"絕對路徑: {data_dir.resolve()}")
            logger.warning(f"請確認路徑是否正確，或使用 --backup-dir 指定正確的路徑")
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

    def _build_reply_graph(
        self,
        youtube_data: List[Dict[str, Any]],
        video_to_legislator: Dict[str, str],
    ) -> Tuple[nx.Graph, Dict[str, str]]:
        """
        建立留言回復關係圖（選項 B：記錄所有用戶的互動）
        
        邏輯：
        1. 所有用戶（POSITIVE/NEGATIVE/NEUTRAL）都加入圖中作為節點
        2. 記錄所有用戶的互動作為邊（不限情感標籤）：
           - 所有主留言者都與立委建立邊：user ←→ 立委
           - 所有回覆都建立邊：回覆者 ←→ 主留言者
        3. 這樣可以正確計算真正的雙社群 Modularity（POSITIVE vs NEGATIVE）
        
        意義：
        - 可以看到 POSITIVE 內部的互動（同溫層）
        - 可以看到 NEGATIVE 內部的互動（同溫層）
        - 可以看到跨社群的互動（對立互動）
        - Q > 0：同立場用戶傾向彼此互動（分群明顯）
        - Q ≈ 0：互動是隨機的（沒有明顯分群）
        - Q < 0：對立陣營反而常互嗆（POSITIVE 常與 NEGATIVE 互動）
        """
        graph = nx.Graph()
        node_sentiments: Dict[str, str] = {}

        for video in youtube_data:
            video_url = video.get("影片網址", "")
            legislator_name = video_to_legislator.get(video_url)
            
            if not legislator_name:
                continue
            
            # 立委節點設為 POSITIVE（假設立委反對罷免），並加入圖中
            node_sentiments[legislator_name] = "POSITIVE"
            if not graph.has_node(legislator_name):
                graph.add_node(legislator_name)
            
            comments_data = video.get("留言資料", [])
            
            for comment_item in comments_data:
                main_comment = comment_item.get("主留言", {})
                if not main_comment:
                    continue

                main_user_raw = main_comment.get("用戶名", "").strip()
                main_user = self._normalize_username(main_user_raw)
                
                if not main_user:
                    continue

                # 取得主留言者的情感標籤（找不到用戶不預設為 NEUTRAL）
                main_sentiment = self._get_user_sentiment(main_user_raw)
                if main_sentiment:
                    node_sentiments[main_user] = main_sentiment
                
                # 所有用戶都加入圖中作為節點
                if not graph.has_node(main_user):
                    graph.add_node(main_user)

                # 🔹 規則 1：所有主留言者都與立委建立邊（不限情感標籤）
                if graph.has_edge(main_user, legislator_name):
                    graph[main_user][legislator_name]["weight"] += 1
                else:
                    graph.add_edge(main_user, legislator_name, weight=1)

                # 處理回覆
                replies = comment_item.get("回覆", [])
                for reply in replies:
                    reply_user_raw = reply.get("回覆留言用戶", "").strip()
                    reply_user = self._normalize_username(reply_user_raw)
                    
                    if not reply_user:
                        continue

                    # 取得回覆者的情感標籤（找不到用戶不預設為 NEUTRAL）
                    reply_sentiment = self._get_user_sentiment(reply_user_raw)
                    if reply_sentiment:
                        node_sentiments[reply_user] = reply_sentiment
                    
                    # 所有回覆用戶都加入圖中作為節點
                    if not graph.has_node(reply_user):
                        graph.add_node(reply_user)
                    
                    # 🔹 規則 2：所有回覆都建立邊（不限情感標籤，但避免自回覆）
                    if reply_user != main_user:
                        if graph.has_edge(reply_user, main_user):
                            graph[reply_user][main_user]["weight"] += 1
                        else:
                            graph.add_edge(reply_user, main_user, weight=1)

        return graph, node_sentiments

    @staticmethod
    def _compute_modularity_by_sentiment(
        graph: nx.Graph,
        node_sentiments: Dict[str, str]
    ) -> Tuple[float, float, Dict[str, List[str]], Dict[str, int]]:
        """
        手動計算真正的雙社群 Modularity（POSITIVE vs NEGATIVE）
        
        公式（手動計算，不使用 NetworkX）：
        Q = (1/2m) × Σ [A_uv - (k_u × k_v)/(2m)] × δ(c_u, c_v)
        
        其中：
        - δ(c_u, c_v) = 1 當 u 和 v 屬於同一社群（都是 POSITIVE 或都是 NEGATIVE）
        - δ(c_u, c_v) = 0 當 u 和 v 屬於不同社群
        
        意義：
        - Q > 0：同立場用戶傾向彼此互動（分群明顯，同溫層效應）
        - Q ≈ 0：互動是隨機的（沒有明顯分群）
        - Q < 0：對立陣營反而常互嗆（POSITIVE 常與 NEGATIVE 互動）
        
        注意：
        - 完全手動計算，不使用 NetworkX 的 modularity 函數
        
        回傳：(modularity 值, 矩陣密度, 按社群分組的節點列表, 邊分佈統計)
        """
        if graph.number_of_nodes() == 0:
            return 0.0, 0.0, {}, {}

        # 計算總邊數 m（權重總和）
        total_weight = sum(data.get('weight', 1) for _, _, data in graph.edges(data=True))
        m = total_weight

        # 雙社群劃分：POSITIVE 和 NEGATIVE
        positive_community = {node for node in graph.nodes() if node_sentiments.get(node) == "POSITIVE"}
        negative_community = {node for node in graph.nodes() if node_sentiments.get(node) == "NEGATIVE"}
        neutral_community = {node for node in graph.nodes() if node_sentiments.get(node) == "NEUTRAL"}

        # 建立社群列表（只包含有節點的社群）
        communities = []
        if len(positive_community) > 0:
            communities.append(positive_community)
        if len(negative_community) > 0:
            communities.append(negative_community)
        if len(neutral_community) > 0:
            communities.append(neutral_community)

        if len(communities) == 0:
            return 0.0, 0.0, {}, {}

        # 統計邊的分佈
        positive_edges = 0
        negative_edges = 0
        cross_edges = 0
        neutral_edges = 0
        
        for u, v, data in graph.edges(data=True):
            weight = data.get('weight', 1)
            u_sentiment = node_sentiments.get(u)
            v_sentiment = node_sentiments.get(v)
            
            if u_sentiment == "POSITIVE" and v_sentiment == "POSITIVE":
                positive_edges += weight
            elif u_sentiment == "NEGATIVE" and v_sentiment == "NEGATIVE":
                negative_edges += weight
            elif u_sentiment == "NEUTRAL" or v_sentiment == "NEUTRAL":
                # 包含 NEUTRAL 的邊（可能是 POSITIVE-NEUTRAL 或 NEGATIVE-NEUTRAL）
                neutral_edges += weight
            elif u_sentiment and v_sentiment:
                # POSITIVE 與 NEGATIVE 之間的跨社群邊（兩個都有情感標籤且不同）
                cross_edges += weight
            else:
                # 包含找不到情感標籤的用戶的邊，歸類為 neutral_edges
                neutral_edges += weight
        
        edge_distribution = {
            "positive_internal": positive_edges,
            "negative_internal": negative_edges,
            "cross_community": cross_edges,
            "neutral_involved": neutral_edges,
        }
        
        logger.info(f"邊分佈：POSITIVE內部={positive_edges}, NEGATIVE內部={negative_edges}, "
                   f"跨社群(P-N)={cross_edges}, 含NEUTRAL={neutral_edges}, 總邊數={m}")

        # 手動計算雙社群 Modularity（不使用 NetworkX）
        # 公式：Q = (1/2m) × Σ [A_uv - (k_u × k_v)/(2m)] × δ(c_u, c_v)
        if m == 0:
            modularity_value = 0.0
        elif len(communities) == 1:
            # 只有一個社群，無法計算分離度
            modularity_value = 0.0
        else:
            # 計算所有節點的度數
            node_degrees = {}
            for node in graph.nodes():
                degree = sum(data.get('weight', 1) for _, _, data in graph.edges(node, data=True))
                node_degrees[node] = degree
            
            # 手動計算 Q 值
            q_sum = 0.0
            for u, v, data in graph.edges(data=True):
                weight = data.get('weight', 1)
                u_sentiment = node_sentiments.get(u)
                v_sentiment = node_sentiments.get(v)
                
                # δ(c_u, c_v) = 1 如果同社群（都是 POSITIVE 或都是 NEGATIVE）
                # 注意：找不到情感標籤的用戶或 NEUTRAL 與其他社群互動時，δ = 0
                if u_sentiment and v_sentiment and u_sentiment == v_sentiment and u_sentiment in ["POSITIVE", "NEGATIVE"]:
                    delta = 1.0
                else:
                    delta = 0.0
                
                # 計算期望值
                k_u = node_degrees.get(u, 0)
                k_v = node_degrees.get(v, 0)
                expected = (k_u * k_v) / (2 * m) if m > 0 else 0.0
                
                # 累加貢獻：(實際權重 - 預期權重) × δ
                q_sum += (weight - expected) * delta
            
            modularity_value = q_sum / (2 * m) if m > 0 else 0.0

        # 計算矩陣密度
        n_nodes = graph.number_of_nodes()
        max_possible_edges = n_nodes * (n_nodes - 1) / 2
        matrix_density = graph.number_of_edges() / max_possible_edges if max_possible_edges > 0 else 0.0

        # 輸出社群資訊
        communities_output = {}
        if len(positive_community) > 0:
            communities_output["POSITIVE"] = sorted(list(positive_community))
        if len(negative_community) > 0:
            communities_output["NEGATIVE"] = sorted(list(negative_community))
        if len(neutral_community) > 0:
            communities_output["NEUTRAL"] = sorted(list(neutral_community))

        return float(modularity_value), float(matrix_density), communities_output, edge_distribution

    def _analyze_single_legislator(
        self,
        legislator_name: str,
        legislator_videos: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """分析單一立委的資料"""
        # 建立 影片網址 -> 立委名稱 的映射
        video_to_legislator = {video.get("影片網址", ""): legislator_name for video in legislator_videos}
        
        # 建圖
        graph, node_sentiments = self._build_reply_graph(legislator_videos, video_to_legislator)
        
        if graph.number_of_nodes() == 0:
            logger.warning(f"{legislator_name}: 沒有節點，跳過")
            return None
        
        logger.info(f"{legislator_name}: 建圖完成 - {graph.number_of_nodes()} 個節點，{graph.number_of_edges()} 條邊")
        
        # 計算 Modularity 及相關指標
        modularity_value, matrix_density, communities, edge_distribution = self._compute_modularity_by_sentiment(
            graph, node_sentiments
        )

        # 統計各社群的節點數
        community_sizes = {sentiment: len(nodes) for sentiment, nodes in communities.items()}
        
        # 計算總邊數 m（權重總和）
        total_weight = sum(data.get('weight', 1) for _, _, data in graph.edges(data=True))
        
        # 計算社群佔比
        total_nodes = graph.number_of_nodes()
        positive_ratio = (community_sizes.get("POSITIVE", 0) / total_nodes * 100) if total_nodes > 0 else 0.0
        negative_ratio = (community_sizes.get("NEGATIVE", 0) / total_nodes * 100) if total_nodes > 0 else 0.0
        
        # 計算邊分佈比例
        if total_weight > 0:
            positive_edge_ratio = (edge_distribution.get("positive_internal", 0) / total_weight * 100)
            negative_edge_ratio = (edge_distribution.get("negative_internal", 0) / total_weight * 100)
            cross_edge_ratio = (edge_distribution.get("cross_community", 0) / total_weight * 100)
        else:
            positive_edge_ratio = 0.0
            negative_edge_ratio = 0.0
            cross_edge_ratio = 0.0
        
        # 建立情感分布字典（用於輸出）
        sentiment_distribution = {
            "POSITIVE": community_sizes.get("POSITIVE", 0),
            "NEGATIVE": community_sizes.get("NEGATIVE", 0),
            "NEUTRAL": community_sizes.get("NEUTRAL", 0),
        }

        result = {
            "legislator_name": legislator_name,
            "num_nodes": graph.number_of_nodes(),
            "num_edges": graph.number_of_edges(),
            "total_weight_m": total_weight,
            "modularity": modularity_value,
            "matrix_density": matrix_density,
            "positive_nodes": community_sizes.get("POSITIVE", 0),
            "negative_nodes": community_sizes.get("NEGATIVE", 0),
            "neutral_nodes": community_sizes.get("NEUTRAL", 0),
            "positive_ratio": positive_ratio,
            "negative_ratio": negative_ratio,
            "sentiment_distribution": sentiment_distribution,
            "num_videos": len(legislator_videos),
            "edge_distribution": edge_distribution,
            "positive_edge_ratio": positive_edge_ratio,
            "negative_edge_ratio": negative_edge_ratio,
            "cross_edge_ratio": cross_edge_ratio,
        }
        
        return result

    def analyze(
        self,
        targets: Optional[List[str]] = None,
        target_type: str = "legislator",
    ) -> List[Dict[str, Any]]:
        """
        主流程：讀取 JSON -> 載入情感標籤 -> 每個立委分別建圖計算 -> 回傳結果列表
        
        回傳：每個立委的分析結果列表
        """
        
        # 載入用戶情感標籤（一次載入全部）
        self._load_user_sentiments(None)
        
        # 讀取 YouTube JSON 資料（取得檔案到立委的映射）
        _, file_to_legislator = self._load_youtube_json_files(targets, target_type)
        
        # 按立委分組資料（重新讀取檔案以建立正確映射）
        legislator_to_videos = self._group_videos_by_legislator([], file_to_legislator, target_type)
        
        total_videos = sum(len(videos) for videos in legislator_to_videos.values())
        logger.info(f"總共讀取 {total_videos} 個影片的資料，分屬 {len(legislator_to_videos)} 位立委")
        
        # 每個立委分別計算
        results: List[Dict[str, Any]] = []
        for legislator_name, videos in legislator_to_videos.items():
            logger.info(f"開始分析 {legislator_name} ({len(videos)} 個影片)...")
            result = self._analyze_single_legislator(legislator_name, videos)
            if result:
                results.append(result)
        
        return results

    def _group_videos_by_legislator(
        self,
        youtube_data: List[Dict[str, Any]],
        file_to_legislator: Dict[str, str],
        target_type: str,
    ) -> Dict[str, List[Dict[str, Any]]]:
        """
        將影片按立委分組。
        
        由於讀取時所有影片混在一起，需要重新讀取每個檔案來正確分組。
        """
        legislator_to_videos: Dict[str, List[Dict[str, Any]]] = {}
        
        # 取得所有立委名稱（去重）
        legislators = list(set(file_to_legislator.values()))
        
        if len(legislators) == 1:
            legislator_name = legislators[0]
            legislator_to_videos[legislator_name] = youtube_data
        else:
            logger.info(f"重新讀取檔案以建立 {len(legislators)} 位立委的正確映射...")
            data_dir = self.backup_dir / target_type
            
            for json_file_path, legislator_name in file_to_legislator.items():
                json_file = Path(json_file_path)
                if not json_file.exists():
                    json_file = data_dir / f"{legislator_name}.json"
                
                if json_file.exists():
                    try:
                        with open(json_file, 'r', encoding='utf-8') as f:
                            data = json.load(f)
                            if isinstance(data, list):
                                legislator_to_videos[legislator_name] = data
                            else:
                                legislator_to_videos[legislator_name] = [data]
                        logger.debug(f"重新讀取 {legislator_name}: {len(legislator_to_videos[legislator_name])} 個影片")
                    except Exception as e:
                        logger.error(f"重新讀取 {json_file} 失敗: {e}")
                else:
                    logger.warning(f"找不到檔案: {json_file}")
        
        return legislator_to_videos


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Compute YouTube modularity (full version: all user interactions)")
    parser.add_argument("--targets", nargs="+", default=None, help="目標名單（例如立委名），省略則處理所有資料")
    parser.add_argument("--target-type", default="legislator", choices=["legislator", "politician", "event"], help="目標類型")
    parser.add_argument("--backup-dir", default=None, help="YouTube JSON 資料目錄（預設：專案根目錄/backend/backups/data/youtube）")
    parser.add_argument("--output", default="youtube_modularity_full_results.csv", help="輸出 CSV 檔案路徑")
    parser.add_argument("--mongo-uri", default="mongodb://localhost:27017/", help="MongoDB 連線字串")
    parser.add_argument("--db-name", default="legislator_recall", help="MongoDB 資料庫名稱")
    return parser.parse_args()


def save_results_to_csv(results: List[Dict[str, Any]], output_path: str) -> None:
    """將結果儲存為 CSV 檔案（包含完整結果和排序結果）"""
    if not results:
        logger.warning("沒有結果可儲存")
        return
    
    # 定義 CSV 欄位順序（包含邊分佈資訊）
    fieldnames = [
        "立委",
        "Q值",
        "總用戶數",
        "正面社群用戶數",
        "負面社群用戶數",
        "正面社群佔比",
        "負面社群佔比",
        "總邊數m",
        "POSITIVE內部邊數",
        "NEGATIVE內部邊數",
        "跨社群邊數",
        "POSITIVE內部邊佔比",
        "NEGATIVE內部邊佔比",
        "跨社群邊佔比",
        "矩陣密度",
        "情感分布",
        "影片數量",
    ]
    
    # 準備資料
    rows = []
    for result in results:
        sentiment_dist_str = str(result["sentiment_distribution"]).replace("'", '"')
        edge_dist = result.get("edge_distribution", {})
        row = {
            "立委": result["legislator_name"],
            "Q值": f"{result['modularity']:.6f}",
            "總用戶數": result["num_nodes"],
            "正面社群用戶數": result["positive_nodes"],
            "負面社群用戶數": result["negative_nodes"],
            "正面社群佔比": f"{result['positive_ratio']:.1f}%",
            "負面社群佔比": f"{result['negative_ratio']:.1f}%",
            "總邊數m": f"{result['total_weight_m']:.1f}",
            "POSITIVE內部邊數": edge_dist.get("positive_internal", 0),
            "NEGATIVE內部邊數": edge_dist.get("negative_internal", 0),
            "跨社群邊數": edge_dist.get("cross_community", 0),
            "POSITIVE內部邊佔比": f"{result.get('positive_edge_ratio', 0):.1f}%",
            "NEGATIVE內部邊佔比": f"{result.get('negative_edge_ratio', 0):.1f}%",
            "跨社群邊佔比": f"{result.get('cross_edge_ratio', 0):.1f}%",
            "矩陣密度": f"{result['matrix_density']:.10f}",
            "情感分布": sentiment_dist_str,
            "影片數量": result["num_videos"],
        }
        row['Q值_float'] = result['modularity']  # 用於排序
        rows.append(row)
    
    # 按 Q 值排序
    sorted_high_to_low = sorted(rows, key=lambda x: x['Q值_float'], reverse=True)
    sorted_low_to_high = sorted(rows, key=lambda x: x['Q值_float'])
    
    # 寫入 CSV
    output_file = Path(output_path)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    with open(output_file, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        
        # === 第一個區塊：完整結果 ===
        writer.writeheader()
        for row in rows:
            row_dict = {k: row[k] for k in fieldnames}
            writer.writerow(row_dict)
        
        # 寫入分隔
        writer.writerow({})
        writer.writerow({})
        
        # === 第二個區塊：Q 值較高者（前 20 名）===
        writer.writerow({fieldnames[0]: "=== B版本（雙社群Modularity） Q 值較高者（前 20 名）==="})
        writer.writerow({})
        writer.writeheader()
        for row in sorted_high_to_low[:20]:
            row_dict = {k: row[k] for k in fieldnames}
            writer.writerow(row_dict)
        
        # 寫入分隔
        writer.writerow({})
        writer.writerow({})
        
        # === 第三個區塊：Q 值較低者（後 20 名）===
        writer.writerow({fieldnames[0]: "=== B版本（雙社群Modularity） Q 值較低者（後 20 名）==="})
        writer.writerow({})
        writer.writeheader()
        for row in sorted_low_to_high[:20]:
            row_dict = {k: row[k] for k in fieldnames}
            writer.writerow(row_dict)
    
    logger.info(f"結果已儲存至: {output_file.resolve()}")
    logger.info(f"共 {len(rows)} 筆資料（包含完整結果和排序結果）")


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    args = parse_args()
    analyzer = YouTubeModularityAnalyzerFull(args.backup_dir, args.mongo_uri, args.db_name)
    try:
        results = analyzer.analyze(args.targets, args.target_type)
        logger.info(f"YouTube modularity (full) 計算完成，共分析 {len(results)} 位立委")
        
        # 儲存為 CSV（包含完整結果和排序結果）
        save_results_to_csv(results, args.output)
        
        # 顯示摘要
        print("\n=== 分析摘要 ===")
        print(f"共分析 {len(results)} 位立委")
        if results:
            total_nodes = sum(r["num_nodes"] for r in results)
            total_edges = sum(r["num_edges"] for r in results)
            avg_modularity = sum(r["modularity"] for r in results) / len(results)
            
            # 統計邊分佈
            total_positive_edges = sum(r.get("edge_distribution", {}).get("positive_internal", 0) for r in results)
            total_negative_edges = sum(r.get("edge_distribution", {}).get("negative_internal", 0) for r in results)
            total_cross_edges = sum(r.get("edge_distribution", {}).get("cross_community", 0) for r in results)
            total_weight = sum(r["total_weight_m"] for r in results)
            
            print(f"總節點數: {total_nodes}")
            print(f"總邊數: {total_edges}")
            print(f"總邊權重: {total_weight:.1f}")
            print(f"平均 Modularity: {avg_modularity:.6f}")
            print(f"\n邊分佈統計:")
            print(f"  POSITIVE 內部: {total_positive_edges} ({total_positive_edges/total_weight*100:.1f}%)")
            print(f"  NEGATIVE 內部: {total_negative_edges} ({total_negative_edges/total_weight*100:.1f}%)")
            print(f"  跨社群 (P-N): {total_cross_edges} ({total_cross_edges/total_weight*100:.1f}%)")
            
            # 顯示前5名（按 modularity 排序）
            sorted_results = sorted(results, key=lambda x: x["modularity"], reverse=True)
            print("\n=== Modularity 前5名 ===")
            for i, result in enumerate(sorted_results[:5], 1):
                cross_ratio = result.get("cross_edge_ratio", 0)
                print(f"{i}. {result['legislator_name']}: {result['modularity']:.6f} "
                      f"(節點: {result['num_nodes']}, 邊: {result['num_edges']}, "
                      f"跨社群: {cross_ratio:.1f}%)")
    finally:
        analyzer.close()


if __name__ == "__main__":
    main()

