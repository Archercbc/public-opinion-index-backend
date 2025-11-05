#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
YouTube Modularity 計算模組（選項 A：分別分析 POSITIVE 和 NEGATIVE 社群凝聚力）

功能:
- 從 backend/backups/data/youtube/legislator/*.json 讀取留言回復關係
- 從 MongoDB crawler_data 查詢用戶的情感標籤（POSITIVE/NEGATIVE/NEUTRAL）
- 分別計算 POSITIVE 和 NEGATIVE 用戶的互動網路
- 只將指定情感標籤的用戶加入圖中作為節點
- 以「留言回復關係」建構使用者-使用者無向加權圖
- 分別計算 POSITIVE 和 NEGATIVE 社群的凝聚力（單一社群相對於整個網路的 Modularity）

使用方式（需於 venv 中執行）:
  python -m analytics.yt_modularity
  
  或指定參數：
  python -m analytics.yt_modularity --targets 羅智強 鄭麗文

注意:
- POSITIVE = 反對罷免 = 與立委同一立場
- NEGATIVE = 支持罷免
- 此版本分別分析「反對罷免」和「支持罷免」群體的凝聚力，不計算「支持 vs 反對」的分離度
- 不加入其他情感標籤的用戶作為節點
- Q 值反映「單一社群凝聚力」，不是「雙社群分離度」
- 若要計算真正的雙社群 Modularity，請使用 yt_modularity_full.py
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


class YouTubeModularityAnalyzer:
    """YouTube Modularity 計算器（選項 A：分別分析 POSITIVE 和 NEGATIVE 社群凝聚力）"""

    def __init__(
        self,
        backup_dir: Optional[str] = None,
        mongo_uri: str = "mongodb://localhost:27017/",
        db_name: str = "legislator_recall",
    ) -> None:
        if backup_dir is None:
            # 預設路徑：從專案根目錄開始
            backup_dir = _project_root / "backend" / "backups" / "data" / "youtube"
        else:
            # 如果提供相對路徑，從專案根目錄開始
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
        self.user_sentiments: Dict[str, str] = {}  # user_name -> sentiment_label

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
        file_to_legislator: Dict[str, str] = {}  # 檔案路徑 -> 立委名稱
        
        if targets:
            # 只讀取指定目標的檔案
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
            # 讀取所有檔案
            for json_file in data_dir.glob("*.json"):
                try:
                    legislator_name = json_file.stem  # 檔案名稱（不含副檔名）就是立委名稱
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
        sentiment_type: str = "POSITIVE",
    ) -> Tuple[nx.Graph, Dict[str, str]]:
        """
        建立留言回復關係圖（只建立指定情感標籤用戶的互動網路）
        
        參數：
        - sentiment_type: "POSITIVE" 或 "NEGATIVE"，指定要分析的社群
        
        邏輯：
        1. 只處理指定情感標籤的用戶，不加入其他用戶作為節點
        2. 只記錄指定情感標籤用戶的互動作為邊：
           - 用戶在立委貼文下留言 → 邊：user ←→ 立委
           - 用戶回覆其他同標籤用戶 → 邊：user_a ←→ user_b
        3. 這樣可以計算單一社群的凝聚力（相對於整個網路的 Modularity）
        
        意義：
        - sentiment_type="POSITIVE"：分析「反對罷免」群體的互動模式
        - sentiment_type="NEGATIVE"：分析「支持罷免」群體的互動模式
        - Q 值反映單一社群的內部凝聚力
        """
        graph = nx.Graph()
        node_sentiments: Dict[str, str] = {}

        for video in youtube_data:
            video_url = video.get("影片網址", "")
            legislator_name = video_to_legislator.get(video_url)
            
            if not legislator_name:
                continue
            
            # 立委節點不加入圖中（因為立委的情感標籤與分析目標可能不同）
            # 如果分析 POSITIVE，立委不加入；如果分析 NEGATIVE，立委也不加入
            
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
                
                # 🔹 只處理指定情感標籤的用戶（找不到情感標籤的用戶跳過）
                if main_sentiment == sentiment_type:
                    # 加入節點
                    if not graph.has_node(main_user):
                        graph.add_node(main_user)
                        node_sentiments[main_user] = sentiment_type
                    
                    # 不建立與立委的邊（因為立委不在圖中）
                    # 只記錄用戶之間的互動

                # 處理回覆（只記錄 POSITIVE ←→ POSITIVE）
                replies = comment_item.get("回覆", [])
                for reply in replies:
                    reply_user_raw = reply.get("回覆留言用戶", "").strip()
                    reply_user = self._normalize_username(reply_user_raw)
                    
                    if not reply_user:
                        continue

                    # 取得回覆者的情感標籤（找不到用戶不預設為 NEUTRAL）
                    reply_sentiment = self._get_user_sentiment(reply_user_raw)
                    
                    # 🔹 只處理同標籤用戶之間的回覆（找不到情感標籤的用戶跳過）
                    if reply_sentiment == sentiment_type and main_sentiment == sentiment_type and reply_user != main_user:
                        # 加入節點
                        if not graph.has_node(reply_user):
                            graph.add_node(reply_user)
                            node_sentiments[reply_user] = sentiment_type
                        
                        # 建立邊
                        if graph.has_edge(reply_user, main_user):
                            graph[reply_user][main_user]["weight"] += 1
                        else:
                            graph.add_edge(reply_user, main_user, weight=1)

        return graph, node_sentiments
    @staticmethod
    def _compute_modularity_by_sentiment(
        graph: nx.Graph,
        node_sentiments: Dict[str, str]
    ) -> Tuple[float, float, Dict[str, List[str]]]:
        """
        手動計算單一社群的凝聚力（POSITIVE 社群相對於整個網路）
        
        公式（手動計算，不使用 NetworkX）：
        Q = (1/2m) × Σ [A_uv - (k_u × k_v)/(2m)] × δ(c_u, c_v)
        
        其中：
        - 只有一個社群：POSITIVE（圖中所有節點都是 POSITIVE）
        - δ(c_u, c_v) = 1（因為所有節點都在同一社群）
        
        意義：
        - Q > 0：POSITIVE 用戶的互動比隨機預期更密集（凝聚力高）
        - Q ≈ 0：POSITIVE 用戶的互動接近隨機分布
        - Q < 0：POSITIVE 用戶的互動比隨機預期更稀疏（凝聚力低）
        
        注意：
        - 此值反映「POSITIVE 社群凝聚力」，不是「雙社群分離度」
        - 不包含 NEGATIVE/NEUTRAL 用戶，因此無法反映「支持 vs 反對」的對立程度
        - 若要計算真正的雙社群 Modularity，請使用 yt_modularity_full.py
        - 完全手動計算，不使用 NetworkX 的 modularity 函數
        
        回傳：(modularity 值, 矩陣密度, 按社群分組的節點列表)
        """
        if graph.number_of_nodes() == 0:
            return 0.0, 0.0, {}

        # 計算總邊數 m（權重總和）
        total_weight = sum(data.get('weight', 1) for _, _, data in graph.edges(data=True))
        m = total_weight

        # 🔹 只有一個社群：所有節點都是同一情感標籤
        # 從 node_sentiments 中取得第一個節點的標籤（所有節點應該都是同一標籤）
        if len(node_sentiments) == 0:
            return 0.0, 0.0, {}
        
        # 取得社群類型（POSITIVE 或 NEGATIVE）
        community_type = list(node_sentiments.values())[0] if node_sentiments else None
        community = set(graph.nodes())
        communities = [community]

        if len(communities) == 0 or len(community) == 0:
            return 0.0, 0.0, {}

        # 手動計算單一社群的凝聚力（NetworkX 在只有一個社群時會返回 0，但我們需要實際值）
        # 當所有節點都在同一社群時，δ = 1，所以公式簡化為：
        # Q = (1/2m) × Σ [A_uv - (k_u × k_v)/(2m)] × 1
        if m == 0:
            modularity_value = 0.0
        else:
            # 計算所有節點的度數
            node_degrees = {}
            for node in graph.nodes():
                degree = sum(data.get('weight', 1) for _, _, data in graph.edges(node, data=True))
                node_degrees[node] = degree
            
            # 手動計算 Q 值（所有邊都在同一社群，δ = 1）
            q_sum = 0.0
            for u, v, data in graph.edges(data=True):
                weight = data.get('weight', 1)
                
                # δ = 1（因為所有節點都在同一社群）
                delta = 1.0
                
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
        communities_output = {
            community_type: sorted(list(community))
        }

        logger.info(f"{community_type} 社群凝聚力計算：節點數={len(community)}, 邊數={graph.number_of_edges()}, "
                   f"總權重={m}, Q值={modularity_value:.6f}")

        return float(modularity_value), float(matrix_density), communities_output


    def _analyze_single_legislator(
        self,
        legislator_name: str,
        legislator_videos: List[Dict[str, Any]],
        sentiment_type: str = "POSITIVE",
    ) -> Dict[str, Any]:
        """分析單一立委的資料（針對指定情感標籤）"""
        # 建立 影片網址 -> 立委名稱 的映射
        video_to_legislator = {video.get("影片網址", ""): legislator_name for video in legislator_videos}
        
        # 建圖（針對指定情感標籤）
        graph, node_sentiments = self._build_reply_graph(legislator_videos, video_to_legislator, sentiment_type)
        
        if graph.number_of_nodes() == 0:
            logger.warning(f"{legislator_name}: {sentiment_type} 沒有節點，跳過")
            return None
        
        logger.info(f"{legislator_name}: {sentiment_type} 建圖完成 - {graph.number_of_nodes()} 個節點，{graph.number_of_edges()} 條邊")
        
        # 計算 Modularity 及相關指標
        modularity_value, matrix_density, communities = self._compute_modularity_by_sentiment(graph, node_sentiments)

        # 統計各社群的節點數
        community_sizes = {sentiment: len(nodes) for sentiment, nodes in communities.items()}
        
        # 計算總邊數 m（權重總和）
        total_weight = sum(data.get('weight', 1) for _, _, data in graph.edges(data=True))
        
        # 計算社群佔比
        total_nodes = graph.number_of_nodes()
        if sentiment_type == "POSITIVE":
            positive_ratio = 100.0 if total_nodes > 0 else 0.0
            negative_ratio = 0.0
        else:
            positive_ratio = 0.0
            negative_ratio = 100.0 if total_nodes > 0 else 0.0
        
        # 建立情感分布字典
        sentiment_distribution = {
            "POSITIVE": community_sizes.get("POSITIVE", 0) if sentiment_type == "POSITIVE" else 0,
            "NEGATIVE": community_sizes.get("NEGATIVE", 0) if sentiment_type == "NEGATIVE" else 0,
            "NEUTRAL": 0,
        }

        result = {
            "legislator_name": legislator_name,
            "sentiment_type": sentiment_type,  # 標記是哪種情感標籤的分析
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
        }
        
        return result

    def analyze(
        self,
        targets: Optional[List[str]] = None,
        target_type: str = "legislator",
    ) -> List[Dict[str, Any]]:
        """
        主流程：讀取 JSON -> 載入情感標籤 -> 每個立委分別建圖計算 POSITIVE 和 NEGATIVE -> 回傳結果列表
        
        回傳：每個立委的 POSITIVE 和 NEGATIVE 分析結果列表
        """
        
        # 載入用戶情感標籤（一次載入全部）
        self._load_user_sentiments(None)  # 載入全部用戶
        
        # 讀取 YouTube JSON 資料（取得檔案到立委的映射）
        _, file_to_legislator = self._load_youtube_json_files(targets, target_type)
        
        # 按立委分組資料（重新讀取檔案以建立正確映射）
        legislator_to_videos = self._group_videos_by_legislator([], file_to_legislator, target_type)
        
        total_videos = sum(len(videos) for videos in legislator_to_videos.values())
        logger.info(f"總共讀取 {total_videos} 個影片的資料，分屬 {len(legislator_to_videos)} 位立委")
        
        # 每個立委分別計算 POSITIVE 和 NEGATIVE
        results: List[Dict[str, Any]] = []
        for legislator_name, videos in legislator_to_videos.items():
            logger.info(f"開始分析 {legislator_name} ({len(videos)} 個影片)...")
            
            # 計算 POSITIVE 社群凝聚力
            positive_result = self._analyze_single_legislator(legislator_name, videos, "POSITIVE")
            if positive_result:
                results.append(positive_result)
            
            # 計算 NEGATIVE 社群凝聚力
            negative_result = self._analyze_single_legislator(legislator_name, videos, "NEGATIVE")
            if negative_result:
                results.append(negative_result)
        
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
            # 只有一個立委，直接使用已讀取的資料
            legislator_name = legislators[0]
            legislator_to_videos[legislator_name] = youtube_data
        else:
            # 多個立委：重新讀取每個檔案以建立正確映射
            logger.info(f"重新讀取檔案以建立 {len(legislators)} 位立委的正確映射...")
            data_dir = self.backup_dir / target_type
            
            for json_file_path, legislator_name in file_to_legislator.items():
                json_file = Path(json_file_path)
                # 如果路徑是絕對路徑但不存在，嘗試從檔案名稱重建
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
    parser = argparse.ArgumentParser(description="Compute YouTube modularity (option A: POSITIVE community cohesion only)")
    parser.add_argument("--targets", nargs="+", default=None, help="目標名單（例如立委名），省略則處理所有資料")
    parser.add_argument("--target-type", default="legislator", choices=["legislator", "politician", "event"], help="目標類型")
    parser.add_argument("--backup-dir", default=None, help="YouTube JSON 資料目錄（預設：專案根目錄/backend/backups/data/youtube）")
    parser.add_argument("--output", default="youtube_modularity_results.csv", help="輸出 CSV 檔案路徑")
    parser.add_argument("--mongo-uri", default="mongodb://localhost:27017/", help="MongoDB 連線字串")
    parser.add_argument("--db-name", default="legislator_recall", help="MongoDB 資料庫名稱")
    return parser.parse_args()


def save_results_to_csv(results: List[Dict[str, Any]], output_path: str) -> None:
    """將結果儲存為 CSV 檔案（包含 POSITIVE 和 NEGATIVE 的完整結果和排序結果）"""
    if not results:
        logger.warning("沒有結果可儲存")
        return
    
    # 分離 POSITIVE 和 NEGATIVE 的結果
    positive_results = [r for r in results if r.get("sentiment_type") == "POSITIVE"]
    negative_results = [r for r in results if r.get("sentiment_type") == "NEGATIVE"]
    
    # 定義 CSV 欄位順序
    fieldnames = [
        "立委",
        "情感標籤",
        "Q值",
        "總用戶數",
        "正面社群用戶數",
        "負面社群用戶數",
        "正面社群佔比",
        "負面社群佔比",
        "總邊數m",
        "矩陣密度",
        "情感分布",
        "影片數量",
    ]
    
    # 準備資料
    def prepare_rows(sentiment_results, sentiment_label):
        rows = []
        for result in sentiment_results:
            sentiment_dist_str = str(result["sentiment_distribution"]).replace("'", '"')
            row = {
                "立委": result["legislator_name"],
                "情感標籤": sentiment_label,
                "Q值": f"{result['modularity']:.6f}",
                "總用戶數": result["num_nodes"],
                "正面社群用戶數": result["positive_nodes"],
                "負面社群用戶數": result["negative_nodes"],
                "正面社群佔比": f"{result['positive_ratio']:.1f}%",
                "負面社群佔比": f"{result['negative_ratio']:.1f}%",
                "總邊數m": f"{result['total_weight_m']:.1f}",
                "矩陣密度": f"{result['matrix_density']:.10f}",
                "情感分布": sentiment_dist_str,
                "影片數量": result["num_videos"],
            }
            row['Q值_float'] = result['modularity']  # 用於排序
            rows.append(row)
        return rows
    
    positive_rows = prepare_rows(positive_results, "POSITIVE")
    negative_rows = prepare_rows(negative_results, "NEGATIVE")
    
    # 按 Q 值排序
    positive_sorted_high = sorted(positive_rows, key=lambda x: x['Q值_float'], reverse=True)
    positive_sorted_low = sorted(positive_rows, key=lambda x: x['Q值_float'])
    negative_sorted_high = sorted(negative_rows, key=lambda x: x['Q值_float'], reverse=True)
    negative_sorted_low = sorted(negative_rows, key=lambda x: x['Q值_float'])
    
    # 寫入 CSV
    output_file = Path(output_path)
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    with open(output_file, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        
        # === 第一個區塊：POSITIVE 完整結果 ===
        writer.writerow({fieldnames[0]: "=== POSITIVE 社群凝聚力（完整結果）==="})
        writer.writerow({})
        writer.writeheader()
        for row in positive_rows:
            row_dict = {k: row[k] for k in fieldnames}
            writer.writerow(row_dict)
        
        # 寫入分隔
        writer.writerow({})
        writer.writerow({})
        
        # === 第二個區塊：POSITIVE Q 值較高者（前 20 名）===
        writer.writerow({fieldnames[0]: "=== POSITIVE 社群凝聚力 Q 值較高者（前 20 名）==="})
        writer.writerow({})
        writer.writeheader()
        for row in positive_sorted_high[:20]:
            row_dict = {k: row[k] for k in fieldnames}
            writer.writerow(row_dict)
        
        # 寫入分隔
        writer.writerow({})
        writer.writerow({})
        
        # === 第三個區塊：POSITIVE Q 值較低者（後 20 名）===
        writer.writerow({fieldnames[0]: "=== POSITIVE 社群凝聚力 Q 值較低者（後 20 名）==="})
        writer.writerow({})
        writer.writeheader()
        for row in positive_sorted_low[:20]:
            row_dict = {k: row[k] for k in fieldnames}
            writer.writerow(row_dict)
        
        # 寫入分隔
        writer.writerow({})
        writer.writerow({})
        writer.writerow({})
        
        # === 第四個區塊：NEGATIVE 完整結果 ===
        writer.writerow({fieldnames[0]: "=== NEGATIVE 社群凝聚力（完整結果）==="})
        writer.writerow({})
        writer.writeheader()
        for row in negative_rows:
            row_dict = {k: row[k] for k in fieldnames}
            writer.writerow(row_dict)
        
        # 寫入分隔
        writer.writerow({})
        writer.writerow({})
        
        # === 第五個區塊：NEGATIVE Q 值較高者（前 20 名）===
        writer.writerow({fieldnames[0]: "=== NEGATIVE 社群凝聚力 Q 值較高者（前 20 名）==="})
        writer.writerow({})
        writer.writeheader()
        for row in negative_sorted_high[:20]:
            row_dict = {k: row[k] for k in fieldnames}
            writer.writerow(row_dict)
        
        # 寫入分隔
        writer.writerow({})
        writer.writerow({})
        
        # === 第六個區塊：NEGATIVE Q 值較低者（後 20 名）===
        writer.writerow({fieldnames[0]: "=== NEGATIVE 社群凝聚力 Q 值較低者（後 20 名）==="})
        writer.writerow({})
        writer.writeheader()
        for row in negative_sorted_low[:20]:
            row_dict = {k: row[k] for k in fieldnames}
            writer.writerow(row_dict)
    
    logger.info(f"結果已儲存至: {output_file.resolve()}")
    logger.info(f"共 {len(positive_rows)} 筆 POSITIVE 資料，{len(negative_rows)} 筆 NEGATIVE 資料（包含完整結果和排序結果）")


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    args = parse_args()
    analyzer = YouTubeModularityAnalyzer(args.backup_dir, args.mongo_uri, args.db_name)
    try:
        results = analyzer.analyze(args.targets, args.target_type)
        
        # 分離 POSITIVE 和 NEGATIVE 的結果
        positive_results = [r for r in results if r.get("sentiment_type") == "POSITIVE"]
        negative_results = [r for r in results if r.get("sentiment_type") == "NEGATIVE"]
        
        logger.info(f"YouTube modularity 計算完成，共分析 {len(set(r['legislator_name'] for r in results))} 位立委")
        logger.info(f"POSITIVE 結果: {len(positive_results)} 筆，NEGATIVE 結果: {len(negative_results)} 筆")
        
        # 儲存為 CSV（包含完整結果和排序結果）
        save_results_to_csv(results, args.output)
        
        # 顯示摘要
        print("\n=== 單一社群凝聚力分析摘要 ===")
        print(f"共分析 {len(set(r['legislator_name'] for r in results))} 位立委")
        print("注意：此版本分別分析 POSITIVE 和 NEGATIVE 用戶的凝聚力")
        
        if positive_results:
            total_nodes_p = sum(r["num_nodes"] for r in positive_results)
            total_edges_p = sum(r["num_edges"] for r in positive_results)
            avg_modularity_p = sum(r["modularity"] for r in positive_results) / len(positive_results)
            print(f"\n=== POSITIVE 社群 ===")
            print(f"總節點數: {total_nodes_p}")
            print(f"總邊數: {total_edges_p}")
            print(f"平均 Modularity: {avg_modularity_p:.6f}")
            
            sorted_p = sorted(positive_results, key=lambda x: x["modularity"], reverse=True)
            print("\nPOSITIVE 社群凝聚力前5名：")
            for i, result in enumerate(sorted_p[:5], 1):
                print(f"  {i}. {result['legislator_name']}: {result['modularity']:.6f} "
                      f"(節點: {result['num_nodes']}, 邊: {result['num_edges']})")
        
        if negative_results:
            total_nodes_n = sum(r["num_nodes"] for r in negative_results)
            total_edges_n = sum(r["num_edges"] for r in negative_results)
            avg_modularity_n = sum(r["modularity"] for r in negative_results) / len(negative_results)
            print(f"\n=== NEGATIVE 社群 ===")
            print(f"總節點數: {total_nodes_n}")
            print(f"總邊數: {total_edges_n}")
            print(f"平均 Modularity: {avg_modularity_n:.6f}")
            
            sorted_n = sorted(negative_results, key=lambda x: x["modularity"], reverse=True)
            print("\nNEGATIVE 社群凝聚力前5名：")
            for i, result in enumerate(sorted_n[:5], 1):
                print(f"  {i}. {result['legislator_name']}: {result['modularity']:.6f} "
                      f"(節點: {result['num_nodes']}, 邊: {result['num_edges']})")
        
        print(f"\nQ 值意義：")
        print(f"  Q > 0：用戶的互動比隨機預期更密集（凝聚力高）")
        print(f"  Q ≈ 0：用戶的互動接近隨機分布")
        print(f"  Q < 0：用戶的互動比隨機預期更稀疏（凝聚力低）")
    finally:
        analyzer.close()


if __name__ == "__main__":
    main()
