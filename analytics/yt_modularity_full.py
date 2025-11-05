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
    """
    YouTube Modularity 計算器（選項 B：記錄所有用戶互動，計算真正的雙社群 Modularity）
    
    功能：
    - 從 YouTube JSON 檔案讀取留言和回覆資料
    - 從 MongoDB 載入用戶情感標籤（POSITIVE/NEGATIVE/NEUTRAL）
    - 建立包含所有用戶互動的網路圖（不限情感標籤）
    - 計算 POSITIVE 和 NEGATIVE 兩個社群的分離度（Modularity）
    - 輸出包含邊分佈統計的分析結果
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
        - backup_dir: YouTube JSON 資料目錄路徑（None 則使用預設路徑）
        - mongo_uri: MongoDB 連線字串
        - db_name: MongoDB 資料庫名稱
        
        功能：
        - 設定備份目錄路徑（處理相對路徑和絕對路徑）
        - 初始化 MongoDB 連線參數
        - 初始化用戶情感標籤字典（user_sentiments）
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
        
        # MongoDB 連線物件（延遲初始化）
        self.client: Optional[MongoClient] = None
        self.db = None
        
        # 用戶情感標籤快取：{用戶名: 情感標籤}
        # 例如：{"@user123": "POSITIVE", "@user456": "NEGATIVE"}
        self.user_sentiments: Dict[str, str] = {}

    def connect(self) -> None:
        """
        連接到 MongoDB 資料庫
        
        功能：
        - 如果尚未連接，則建立 MongoDB 連線
        - 取得指定的資料庫物件
        - 使用延遲初始化，只在需要時才連接
        """
        if self.client is None:
            self.client = MongoClient(self.mongo_uri)
            self.db = self.client[self.db_name]

    def close(self) -> None:
        """
        關閉 MongoDB 連線
        
        功能：
        - 安全地關閉 MongoDB 連線
        - 清理連線物件和資料庫物件
        - 確保資源正確釋放
        """
        try:
            if self.client:
                self.client.close()
        finally:
            self.client = None
            self.db = None

    def _load_user_sentiments(self, targets: Optional[List[str]] = None) -> None:
        """
        從 MongoDB 載入用戶的情感標籤
        
        參數：
        - targets: 目標立委名稱列表（None 則載入全部用戶）
        
        功能：
        - 從 MongoDB 的 crawler_data 集合查詢 YouTube 用戶的情感標籤
        - 將結果存入 self.user_sentiments 字典供後續查詢使用
        - 保留 @ 符號（因為 MongoDB 直接存包含 @ 的用戶名）
        
        查詢條件：
        - platform = "youtube"
        - 如果指定 targets，則只查詢相關目標的用戶
        """
        # 連接到 MongoDB
        self.connect()
        coll = self.db["crawler_data"]

        # 建立查詢條件
        query: Dict[str, Any] = {"platform": "youtube"}
        
        # 如果指定目標，則只查詢相關目標的用戶
        if targets:
            query["$or"] = [
                {"target": {"$in": targets}},
                {"legislator_name": {"$in": targets}},
            ]

        # 只取得需要的欄位：用戶名和情感標籤
        projection = {"user_name": 1, "情感標籤": 1, "_id": 0}

        logger.info(f"載入用戶情感標籤（目標：{targets or '全部'}）...")
        count = 0
        
        # 遍歷查詢結果，將用戶情感標籤存入字典
        for doc in coll.find(query, projection=projection):
            user_name = (doc.get("user_name") or "").strip()
            sentiment = (doc.get("情感標籤") or "").strip().upper()
            
            # 只處理有效的用戶名和情感標籤
            if user_name and sentiment in ["POSITIVE", "NEGATIVE", "NEUTRAL"]:
                # 不移除 @ 符號（MongoDB 直接存包含 @）
                self.user_sentiments[user_name] = sentiment
                count += 1

        logger.info(f"載入 {count} 個用戶的情感標籤")

    def _normalize_username(self, username: str) -> str:
        """
        正規化用戶名
        
        參數：
        - username: 原始用戶名字串
        
        返回值：
        - 正規化後的用戶名（去除前後空白，保留 @ 符號）
        
        功能：
        - 統一處理用戶名格式
        - 不移除 @ 符號（因為 MongoDB 直接存包含 @ 的用戶名）
        """
        return username.strip()

    def _get_user_sentiment(self, username: str) -> Optional[str]:
        """
        取得用戶的情感標籤
        
        參數：
        - username: 用戶名
        
        返回值：
        - 情感標籤（"POSITIVE"/"NEGATIVE"/"NEUTRAL"）或 None（找不到用戶）
        
        功能：
        - 從 self.user_sentiments 字典查詢用戶的情感標籤
        - 找不到用戶時返回 None（不預設為 NEUTRAL）
        """
        normalized = self._normalize_username(username)
        return self.user_sentiments.get(normalized)

    def _load_youtube_json_files(self, targets: Optional[List[str]] = None, target_type: str = "legislator") -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
        """
        從 JSON 檔案讀取 YouTube 資料
        
        參數：
        - targets: 目標立委名稱列表（None 則讀取所有檔案）
        - target_type: 目標類型（"legislator"/"politician"/"event"）
        
        返回值：
        - (資料列表, 檔案路徑 -> 立委名稱 的映射)
          - 資料列表：所有影片的資料（包含留言和回覆）
          - 映射字典：用來找出每個影片屬於哪位立委
        
        功能：
        - 從指定目錄讀取 JSON 檔案
        - 支援讀取單一檔案或所有檔案
        - 處理 JSON 可能是 list 或 dict 的情況
        - 建立檔案路徑到立委名稱的映射關係
        """
        # 建立資料目錄路徑（例如：backup_dir/legislator）
        data_dir = self.backup_dir / target_type
        
        logger.debug(f"嘗試讀取資料目錄: {data_dir} (絕對路徑: {data_dir.resolve()})")
        
        # 檢查目錄是否存在
        if not data_dir.exists():
            logger.warning(f"資料目錄不存在: {data_dir}")
            logger.warning(f"絕對路徑: {data_dir.resolve()}")
            logger.warning(f"請確認路徑是否正確，或使用 --backup-dir 指定正確的路徑")
            return [], {}

        all_data: List[Dict[str, Any]] = []  # 儲存所有影片資料
        file_to_legislator: Dict[str, str] = {}  # 檔案路徑 -> 立委名稱
        
        # 如果指定目標，只讀取指定檔案的資料
        if targets:
            for target in targets:
                json_file = data_dir / f"{target}.json"
                if json_file.exists():
                    try:
                        with open(json_file, 'r', encoding='utf-8') as f:
                            data = json.load(f)
                            # 處理 JSON 可能是 list 或 dict 的情況
                            if isinstance(data, list):
                                all_data.extend(data)  # 如果是 list，擴展到 all_data
                                file_to_legislator[str(json_file)] = target
                            else:
                                all_data.append(data)  # 如果是 dict，加入 all_data
                                file_to_legislator[str(json_file)] = target
                        logger.info(f"載入 {target}.json: {len(data) if isinstance(data, list) else 1} 筆資料")
                    except Exception as e:
                        logger.error(f"讀取 {json_file} 失敗: {e}")
        else:
            # 讀取目錄下所有 JSON 檔案
            for json_file in data_dir.glob("*.json"):
                try:
                    legislator_name = json_file.stem  # 檔案名稱（不含副檔名）就是立委名稱
                    with open(json_file, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                        # 處理 JSON 可能是 list 或 dict 的情況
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
        
        參數：
        - youtube_data: YouTube 影片資料列表（包含留言和回覆）
        - video_to_legislator: 影片網址 -> 立委名稱 的映射
        
        返回值：
        - (graph, node_sentiments)
          - graph: NetworkX 無向圖，節點是用戶名和立委名，邊是互動關係（帶權重）
          - node_sentiments: 節點 -> 情感標籤 的映射
        
        建圖邏輯：
        1. 所有用戶（POSITIVE/NEGATIVE/NEUTRAL）都加入圖中作為節點
        2. 記錄所有用戶的互動作為邊（不限情感標籤）：
           - 規則 1：所有主留言者都與立委建立邊：user ←→ 立委
           - 規則 2：所有回覆都建立邊：回覆者 ←→ 主留言者
        3. 邊的權重：如果兩個節點之間有多條邊，權重會累加
        
        意義：
        - 可以看到 POSITIVE 內部的互動（同溫層）
        - 可以看到 NEGATIVE 內部的互動（同溫層）
        - 可以看到跨社群的互動（對立互動）
        - Q > 0：同立場用戶傾向彼此互動（分群明顯）
        - Q ≈ 0：互動是隨機的（沒有明顯分群）
        - Q < 0：對立陣營反而常互嗆（POSITIVE 常與 NEGATIVE 互動）
        """
        # 建立無向圖（Graph），用於表示用戶之間的互動關係
        graph = nx.Graph()
        # 儲存每個節點的情感標籤：{節點名稱: 情感標籤}
        node_sentiments: Dict[str, str] = {}

        # 遍歷所有影片
        for video in youtube_data:
            video_url = video.get("影片網址", "")
            legislator_name = video_to_legislator.get(video_url)
            
            # 如果找不到對應的立委，跳過這個影片
            if not legislator_name:
                continue
            
            # 立委節點設為 POSITIVE（假設立委反對罷免），並加入圖中
            node_sentiments[legislator_name] = "POSITIVE"
            if not graph.has_node(legislator_name):
                graph.add_node(legislator_name)
            
            # 取得該影片的所有留言資料
            comments_data = video.get("留言資料", [])
            
            # 遍歷每個留言
            for comment_item in comments_data:
                main_comment = comment_item.get("主留言", {})
                if not main_comment:
                    continue

                # 取得主留言者的用戶名
                main_user_raw = main_comment.get("用戶名", "").strip()
                main_user = self._normalize_username(main_user_raw)
                
                if not main_user:
                    continue

                # 取得主留言者的情感標籤（找不到用戶不預設為 NEUTRAL）
                main_sentiment = self._get_user_sentiment(main_user_raw)
                if main_sentiment:
                    node_sentiments[main_user] = main_sentiment
                
                # 所有用戶都加入圖中作為節點（不論情感標籤）
                if not graph.has_node(main_user):
                    graph.add_node(main_user)

                # 🔹 規則 1：所有主留言者都與立委建立邊（不限情感標籤）
                # 如果邊已存在，權重加 1；否則建立新邊，權重為 1
                if graph.has_edge(main_user, legislator_name):
                    graph[main_user][legislator_name]["weight"] += 1
                else:
                    graph.add_edge(main_user, legislator_name, weight=1)

                # 處理該留言的所有回覆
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
                    
                    # 所有回覆用戶都加入圖中作為節點（不論情感標籤）
                    if not graph.has_node(reply_user):
                        graph.add_node(reply_user)
                    
                    # 🔹 規則 2：所有回覆都建立邊（不限情感標籤，但避免自回覆）
                    # 回覆者 → 主留言者（建立有向邊，但圖是無向的，所以會自動變成雙向）
                    if reply_user != main_user:
                        # 如果邊已存在，權重加 1；否則建立新邊，權重為 1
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
        
        參數：
        - graph: NetworkX 無向圖，包含所有用戶和立委的互動關係
        - node_sentiments: 節點 -> 情感標籤 的映射
        
        返回值：
        - (modularity 值, 矩陣密度, 按社群分組的節點列表, 邊分佈統計)
          - modularity 值：Q 值，範圍通常在 -1 到 1 之間
          - 矩陣密度：實際邊數 / 最大可能邊數
          - 按社群分組的節點列表：{情感標籤: [節點列表]}
          - 邊分佈統計：{邊類型: 數量}
        
        公式（手動計算，不使用 NetworkX）：
        Q = (1/2m) × Σ [A_uv - (k_u × k_v)/(2m)] × δ(c_u, c_v)
        
        其中：
        - m：總邊權重
        - A_uv：邊 (u, v) 的實際權重
        - k_u, k_v：節點 u 和 v 的度數（連接的邊權重總和）
        - δ(c_u, c_v)：Kronecker Delta 函數
          - = 1 當 u 和 v 屬於同一社群（都是 POSITIVE 或都是 NEGATIVE）
          - = 0 當 u 和 v 屬於不同社群或包含 NEUTRAL/找不到標籤的用戶
        
        意義：
        - Q > 0：同立場用戶傾向彼此互動（分群明顯，同溫層效應）
        - Q ≈ 0：互動是隨機的（沒有明顯分群）
        - Q < 0：對立陣營反而常互嗆（POSITIVE 常與 NEGATIVE 互動）
        
        注意：
        - 完全手動計算，不使用 NetworkX 的 modularity 函數
        - 只有當存在至少兩個社群時才能計算分離度
        """
        # 如果圖中沒有節點，直接返回 0
        if graph.number_of_nodes() == 0:
            return 0.0, 0.0, {}, {}

        # 計算總邊數 m（權重總和）
        # 遍歷所有邊，累加權重（預設權重為 1）
        total_weight = sum(data.get('weight', 1) for _, _, data in graph.edges(data=True))
        m = total_weight

        # 根據情感標籤將節點劃分為不同社群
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

        # 如果沒有任何社群，返回 0
        if len(communities) == 0:
            return 0.0, 0.0, {}, {}

        # 統計邊的分佈（用於後續分析和輸出）
        positive_edges = 0  # POSITIVE 用戶之間的邊
        negative_edges = 0  # NEGATIVE 用戶之間的邊
        cross_edges = 0     # POSITIVE ↔ NEGATIVE 之間的邊
        neutral_edges = 0   # 包含 NEUTRAL 或找不到標籤的邊
        
        # 遍歷所有邊，根據兩端節點的情感標籤分類
        for u, v, data in graph.edges(data=True):
            weight = data.get('weight', 1)  # 邊的權重
            u_sentiment = node_sentiments.get(u)  # 節點 u 的情感標籤
            v_sentiment = node_sentiments.get(v)  # 節點 v 的情感標籤
            
            # 分類邊的類型
            if u_sentiment == "POSITIVE" and v_sentiment == "POSITIVE":
                positive_edges += weight  # POSITIVE 內部邊
            elif u_sentiment == "NEGATIVE" and v_sentiment == "NEGATIVE":
                negative_edges += weight  # NEGATIVE 內部邊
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
            # 如果沒有邊，Modularity 為 0
            modularity_value = 0.0
        elif len(communities) == 1:
            # 只有一個社群，無法計算分離度（需要至少兩個社群）
            modularity_value = 0.0
        else:
            # 步驟 1：計算所有節點的度數（連接的邊權重總和）
            node_degrees = {}
            for node in graph.nodes():
                # 計算該節點連接的所有邊的權重總和
                degree = sum(data.get('weight', 1) for _, _, data in graph.edges(node, data=True))
                node_degrees[node] = degree
            
            # 步驟 2：手動計算 Q 值
            q_sum = 0.0
            for u, v, data in graph.edges(data=True):
                weight = data.get('weight', 1)  # 邊的實際權重 A_uv
                u_sentiment = node_sentiments.get(u)
                v_sentiment = node_sentiments.get(v)
                
                # 計算 δ(c_u, c_v)
                # δ = 1 如果同社群（都是 POSITIVE 或都是 NEGATIVE）
                # 注意：找不到情感標籤的用戶或 NEUTRAL 與其他社群互動時，δ = 0
                if u_sentiment and v_sentiment and u_sentiment == v_sentiment and u_sentiment in ["POSITIVE", "NEGATIVE"]:
                    delta = 1.0  # 同社群
                else:
                    delta = 0.0  # 不同社群或包含 NEUTRAL/找不到標籤
                
                # 計算期望值：(k_u × k_v) / (2m)
                # 這是在隨機圖中，兩個節點之間預期會有的邊權重
                k_u = node_degrees.get(u, 0)  # 節點 u 的度數
                k_v = node_degrees.get(v, 0)  # 節點 v 的度數
                expected = (k_u * k_v) / (2 * m) if m > 0 else 0.0
                
                # 累加貢獻：(實際權重 - 預期權重) × δ
                # 只有同社群的邊才會貢獻（δ = 1）
                q_sum += (weight - expected) * delta
            
            # 最終 Q 值 = q_sum / (2m)
            modularity_value = q_sum / (2 * m) if m > 0 else 0.0

        # 計算矩陣密度（實際邊數 / 最大可能邊數）
        # 用於評估圖的連通程度
        n_nodes = graph.number_of_nodes()
        max_possible_edges = n_nodes * (n_nodes - 1) / 2  # 完全圖的邊數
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
        """
        分析單一立委的資料
        
        參數：
        - legislator_name: 立委名稱
        - legislator_videos: 該立委的所有影片資料列表
        
        返回值：
        - 包含分析結果的字典，包含：
          - Modularity 值、節點數、邊數、社群分佈、邊分佈統計等
        
        功能：
        - 建立該立委的互動圖
        - 計算 Modularity 值
        - 統計社群分佈和邊分佈
        - 計算各種比例指標
        """
        # 建立 影片網址 -> 立委名稱 的映射（用於建圖時識別影片屬於哪位立委）
        video_to_legislator = {video.get("影片網址", ""): legislator_name for video in legislator_videos}
        
        # 建圖：建立包含所有用戶互動的網路圖
        graph, node_sentiments = self._build_reply_graph(legislator_videos, video_to_legislator)
        
        # 如果圖中沒有節點，跳過分析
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
        
        # 計算社群佔比（節點數比例）
        total_nodes = graph.number_of_nodes()
        positive_ratio = (community_sizes.get("POSITIVE", 0) / total_nodes * 100) if total_nodes > 0 else 0.0
        negative_ratio = (community_sizes.get("NEGATIVE", 0) / total_nodes * 100) if total_nodes > 0 else 0.0
        
        # 計算邊分佈比例（邊權重比例）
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

        # 組裝分析結果字典
        result = {
            "legislator_name": legislator_name,
            "num_nodes": graph.number_of_nodes(),  # 總節點數
            "num_edges": graph.number_of_edges(),  # 總邊數（不考慮權重）
            "total_weight_m": total_weight,  # 總邊權重
            "modularity": modularity_value,  # Modularity 值
            "matrix_density": matrix_density,  # 矩陣密度
            "positive_nodes": community_sizes.get("POSITIVE", 0),  # POSITIVE 節點數
            "negative_nodes": community_sizes.get("NEGATIVE", 0),  # NEGATIVE 節點數
            "neutral_nodes": community_sizes.get("NEUTRAL", 0),  # NEUTRAL 節點數
            "positive_ratio": positive_ratio,  # POSITIVE 節點佔比
            "negative_ratio": negative_ratio,  # NEGATIVE 節點佔比
            "sentiment_distribution": sentiment_distribution,  # 情感分佈字典
            "num_videos": len(legislator_videos),  # 分析的影片數
            "edge_distribution": edge_distribution,  # 邊分佈統計
            "positive_edge_ratio": positive_edge_ratio,  # POSITIVE 內部邊佔比
            "negative_edge_ratio": negative_edge_ratio,  # NEGATIVE 內部邊佔比
            "cross_edge_ratio": cross_edge_ratio,  # 跨社群邊佔比
        }
        
        return result

    def analyze(
        self,
        targets: Optional[List[str]] = None,
        target_type: str = "legislator",
    ) -> List[Dict[str, Any]]:
        """
        主分析流程
        
        參數：
        - targets: 目標立委名稱列表（None 則分析所有立委）
        - target_type: 目標類型（"legislator"/"politician"/"event"）
        
        返回值：
        - 每個立委的分析結果列表，每個結果包含完整的 Modularity 分析數據
        
        流程：
        1. 載入用戶情感標籤（從 MongoDB 一次載入全部）
        2. 讀取 YouTube JSON 資料（取得檔案到立委的映射）
        3. 按立委分組資料（重新讀取檔案以建立正確映射）
        4. 對每個立委分別建圖並計算 Modularity
        5. 返回所有立委的分析結果
        """
        
        # 步驟 1：載入用戶情感標籤（一次載入全部，提高效率）
        self._load_user_sentiments(None)
        
        # 步驟 2：讀取 YouTube JSON 資料（取得檔案到立委的映射）
        _, file_to_legislator = self._load_youtube_json_files(targets, target_type)
        
        # 步驟 3：按立委分組資料（重新讀取檔案以建立正確映射）
        # 因為讀取時所有影片混在一起，需要重新分組
        legislator_to_videos = self._group_videos_by_legislator([], file_to_legislator, target_type)
        
        total_videos = sum(len(videos) for videos in legislator_to_videos.values())
        logger.info(f"總共讀取 {total_videos} 個影片的資料，分屬 {len(legislator_to_videos)} 位立委")
        
        # 步驟 4：每個立委分別計算 Modularity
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
        將影片按立委分組
        
        參數：
        - youtube_data: YouTube 影片資料列表（通常為空，因為會重新讀取）
        - file_to_legislator: 檔案路徑 -> 立委名稱 的映射
        - target_type: 目標類型（"legislator"/"politician"/"event"）
        
        返回值：
        - 立委名稱 -> 該立委的影片列表 的映射
        
        功能：
        - 由於讀取時所有影片混在一起，需要重新讀取每個檔案來正確分組
        - 確保每個立委的影片資料正確對應
        - 處理 JSON 檔案可能是 list 或 dict 的情況
        """
        legislator_to_videos: Dict[str, List[Dict[str, Any]]] = {}
        
        # 取得所有立委名稱（去重）
        legislators = list(set(file_to_legislator.values()))
        
        # 如果只有一個立委，直接使用已讀取的資料
        if len(legislators) == 1:
            legislator_name = legislators[0]
            legislator_to_videos[legislator_name] = youtube_data
        else:
            # 多個立委：重新讀取每個檔案以建立正確映射
            logger.info(f"重新讀取檔案以建立 {len(legislators)} 位立委的正確映射...")
            data_dir = self.backup_dir / target_type
            
            # 遍歷每個檔案，重新讀取並分組
            for json_file_path, legislator_name in file_to_legislator.items():
                json_file = Path(json_file_path)
                # 如果路徑不存在，嘗試從檔案名稱重建路徑
                if not json_file.exists():
                    json_file = data_dir / f"{legislator_name}.json"
                
                if json_file.exists():
                    try:
                        with open(json_file, 'r', encoding='utf-8') as f:
                            data = json.load(f)
                            # 處理 JSON 可能是 list 或 dict 的情況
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
    """
    解析命令行參數
    
    返回值：
    - 包含所有命令行參數的 Namespace 物件
    
    參數說明：
    - --targets: 目標名單（例如立委名），省略則處理所有資料
    - --target-type: 目標類型（"legislator"/"politician"/"event"）
    - --backup-dir: YouTube JSON 資料目錄（預設：專案根目錄/backend/backups/data/youtube）
    - --output: 輸出 CSV 檔案路徑（預設：youtube_modularity_full_results.csv）
    - --mongo-uri: MongoDB 連線字串（預設：mongodb://localhost:27017/）
    - --db-name: MongoDB 資料庫名稱（預設：legislator_recall）
    """
    parser = argparse.ArgumentParser(description="Compute YouTube modularity (full version: all user interactions)")
    parser.add_argument("--targets", nargs="+", default=None, help="目標名單（例如立委名），省略則處理所有資料")
    parser.add_argument("--target-type", default="legislator", choices=["legislator", "politician", "event"], help="目標類型")
    parser.add_argument("--backup-dir", default=None, help="YouTube JSON 資料目錄（預設：專案根目錄/backend/backups/data/youtube）")
    parser.add_argument("--output", default="youtube_modularity_full_results.csv", help="輸出 CSV 檔案路徑")
    parser.add_argument("--mongo-uri", default="mongodb://localhost:27017/", help="MongoDB 連線字串")
    parser.add_argument("--db-name", default="legislator_recall", help="MongoDB 資料庫名稱")
    return parser.parse_args()


def save_results_to_csv(results: List[Dict[str, Any]], output_path: str) -> None:
    """
    將結果儲存為 CSV 檔案（包含完整結果和排序結果）
    
    參數：
    - results: 分析結果列表，每個結果包含立委的 Modularity 分析數據
    - output_path: 輸出 CSV 檔案路徑
    
    功能：
    - 將分析結果轉換為 CSV 格式
    - 包含三個區塊：
      1. 完整結果（所有立委的資料）
      2. Q 值較高者（前 20 名，按 Q 值從高到低排序）
      3. Q 值較低者（後 20 名，按 Q 值從低到高排序）
    - 使用 UTF-8-sig 編碼（支援 Excel 正確顯示中文）
    """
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
    
    # 準備資料：將分析結果轉換為 CSV 行格式
    rows = []
    for result in results:
        # 將情感分布字典轉換為字串（將單引號改為雙引號以符合 JSON 格式）
        sentiment_dist_str = str(result["sentiment_distribution"]).replace("'", '"')
        edge_dist = result.get("edge_distribution", {})
        
        # 建立一行資料
        row = {
            "立委": result["legislator_name"],
            "Q值": f"{result['modularity']:.6f}",  # 格式化為 6 位小數
            "總用戶數": result["num_nodes"],
            "正面社群用戶數": result["positive_nodes"],
            "負面社群用戶數": result["negative_nodes"],
            "正面社群佔比": f"{result['positive_ratio']:.1f}%",  # 格式化為百分比
            "負面社群佔比": f"{result['negative_ratio']:.1f}%",
            "總邊數m": f"{result['total_weight_m']:.1f}",
            "POSITIVE內部邊數": edge_dist.get("positive_internal", 0),
            "NEGATIVE內部邊數": edge_dist.get("negative_internal", 0),
            "跨社群邊數": edge_dist.get("cross_community", 0),
            "POSITIVE內部邊佔比": f"{result.get('positive_edge_ratio', 0):.1f}%",
            "NEGATIVE內部邊佔比": f"{result.get('negative_edge_ratio', 0):.1f}%",
            "跨社群邊佔比": f"{result.get('cross_edge_ratio', 0):.1f}%",
            "矩陣密度": f"{result['matrix_density']:.10f}",  # 格式化為 10 位小數
            "情感分布": sentiment_dist_str,
            "影片數量": result["num_videos"],
        }
        row['Q值_float'] = result['modularity']  # 用於排序的臨時欄位（不會寫入 CSV）
        rows.append(row)
    
    # 按 Q 值排序（用於後續的排序區塊）
    sorted_high_to_low = sorted(rows, key=lambda x: x['Q值_float'], reverse=True)  # 從高到低
    sorted_low_to_high = sorted(rows, key=lambda x: x['Q值_float'])  # 從低到高
    
    # 寫入 CSV 檔案
    output_file = Path(output_path)
    output_file.parent.mkdir(parents=True, exist_ok=True)  # 確保目錄存在
    
    with open(output_file, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        
        # === 第一個區塊：完整結果 ===
        writer.writeheader()  # 寫入欄位標題
        for row in rows:
            # 只寫入定義的欄位（排除臨時欄位）
            row_dict = {k: row[k] for k in fieldnames}
            writer.writerow(row_dict)
        
        # 寫入分隔（空行）
        writer.writerow({})
        writer.writerow({})
        
        # === 第二個區塊：Q 值較高者（前 20 名）===
        writer.writerow({fieldnames[0]: "=== B版本（雙社群Modularity） Q 值較高者（前 20 名）==="})
        writer.writerow({})
        writer.writeheader()
        for row in sorted_high_to_low[:20]:  # 只取前 20 名
            row_dict = {k: row[k] for k in fieldnames}
            writer.writerow(row_dict)
        
        # 寫入分隔
        writer.writerow({})
        writer.writerow({})
        
        # === 第三個區塊：Q 值較低者（後 20 名）===
        writer.writerow({fieldnames[0]: "=== B版本（雙社群Modularity） Q 值較低者（後 20 名）==="})
        writer.writerow({})
        writer.writeheader()
        for row in sorted_low_to_high[:20]:  # 只取後 20 名
            row_dict = {k: row[k] for k in fieldnames}
            writer.writerow(row_dict)
    
    logger.info(f"結果已儲存至: {output_file.resolve()}")
    logger.info(f"共 {len(rows)} 筆資料（包含完整結果和排序結果）")


def main() -> None:
    """
    主函數：執行 YouTube Modularity 分析流程
    
    流程：
    1. 設定日誌格式
    2. 解析命令行參數
    3. 建立分析器物件
    4. 執行分析（讀取資料、建圖、計算 Modularity）
    5. 儲存結果為 CSV
    6. 顯示分析摘要
    7. 關閉 MongoDB 連線
    """
    # 設定日誌格式（時間、模組名、級別、訊息）
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    # 解析命令行參數
    args = parse_args()
    
    # 建立分析器物件
    analyzer = YouTubeModularityAnalyzerFull(args.backup_dir, args.mongo_uri, args.db_name)
    
    try:
        # 執行分析：讀取資料、建圖、計算 Modularity
        results = analyzer.analyze(args.targets, args.target_type)
        logger.info(f"YouTube modularity (full) 計算完成，共分析 {len(results)} 位立委")
        
        # 儲存為 CSV（包含完整結果和排序結果）
        save_results_to_csv(results, args.output)
        
        # 顯示分析摘要（統計資訊和前 5 名）
        print("\n=== 分析摘要 ===")
        print(f"共分析 {len(results)} 位立委")
        if results:
            # 計算總體統計
            total_nodes = sum(r["num_nodes"] for r in results)
            total_edges = sum(r["num_edges"] for r in results)
            avg_modularity = sum(r["modularity"] for r in results) / len(results)
            
            # 統計邊分佈（所有立委的邊分佈總和）
            total_positive_edges = sum(r.get("edge_distribution", {}).get("positive_internal", 0) for r in results)
            total_negative_edges = sum(r.get("edge_distribution", {}).get("negative_internal", 0) for r in results)
            total_cross_edges = sum(r.get("edge_distribution", {}).get("cross_community", 0) for r in results)
            total_weight = sum(r["total_weight_m"] for r in results)
            
            # 顯示總體統計
            print(f"總節點數: {total_nodes}")
            print(f"總邊數: {total_edges}")
            print(f"總邊權重: {total_weight:.1f}")
            print(f"平均 Modularity: {avg_modularity:.6f}")
            print(f"\n邊分佈統計:")
            print(f"  POSITIVE 內部: {total_positive_edges} ({total_positive_edges/total_weight*100:.1f}%)")
            print(f"  NEGATIVE 內部: {total_negative_edges} ({total_negative_edges/total_weight*100:.1f}%)")
            print(f"  跨社群 (P-N): {total_cross_edges} ({total_cross_edges/total_weight*100:.1f}%)")
            
            # 顯示前 5 名（按 modularity 排序）
            sorted_results = sorted(results, key=lambda x: x["modularity"], reverse=True)
            print("\n=== Modularity 前5名 ===")
            for i, result in enumerate(sorted_results[:5], 1):
                cross_ratio = result.get("cross_edge_ratio", 0)
                print(f"{i}. {result['legislator_name']}: {result['modularity']:.6f} "
                      f"(節點: {result['num_nodes']}, 邊: {result['num_edges']}, "
                      f"跨社群: {cross_ratio:.1f}%)")
    finally:
        # 確保 MongoDB 連線正確關閉
        analyzer.close()


if __name__ == "__main__":
    main()

