#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
YouTube 網路 3D 視覺化工具

使用 Plotly 建立互動式 3D 網路圖，顯示：
- 節點：用戶
- 邊（連線）：用戶之間的共現關係
- 線粗細：留言次數（邊權重）
- 節點顏色：POSITIVE=藍色，NEGATIVE=綠色
- 邊顏色：根據兩端節點的情感標籤決定

使用方式：
  python backend/analytics/scripts/yt_network_3d_visualization.py
  python backend/analytics/scripts/yt_network_3d_visualization.py --max-nodes 500
  python backend/analytics/scripts/yt_network_3d_visualization.py --output outputs/visualization/network_3d.html
"""

import argparse
import json
import logging
from pathlib import Path
from typing import Dict, List, Any, Optional, Tuple
from collections import defaultdict

import networkx as nx
import numpy as np

try:
    import plotly.graph_objects as go
    import plotly.express as px
    PLOTLY_AVAILABLE = True
except ImportError:
    PLOTLY_AVAILABLE = False
    logging.warning("plotly 未安裝，無法建立 3D 視覺化。請執行：pip install plotly")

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


class Network3DVisualizer:
    """
    3D 網路視覺化器
    
    功能：
    - 從分析結果讀取網路圖資料
    - 使用 3D 佈局計算節點位置
    - 建立互動式 3D 視覺化
    - 匯出 HTML 檔案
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
    
    def _load_user_sentiments(self, targets: Optional[List[str]] = None) -> None:
        """從 MongoDB 載入用戶情感標籤"""
        if not MONGO_AVAILABLE:
            logger.warning("pymongo 未安裝，無法載入用戶情感標籤")
            return
        
        try:
            if self.client is None:
                self.client = MongoClient(self.mongo_uri)
                self.db = self.client[self.db_name]
            
            coll = self.db["crawler_data"]
            
            query = {}
            if targets:
                query = {
                    "$or": [
                        {"legislator_name": {"$in": targets}},
                        {"event_name": {"$in": targets}},
                    ]
                }
            
            projection = {"user_name": 1, "情感標籤": 1, "_id": 0}
            
            logger.info(f"載入用戶情感標籤（目標：{targets or '全部'}）...")
            count = 0
            
            for doc in coll.find(query, projection=projection):
                user_name = doc.get("user_name", "").strip()
                sentiment = doc.get("情感標籤", "").strip()
                if user_name and sentiment:
                    self.user_sentiments[user_name] = sentiment
                    count += 1
            
            logger.info(f"✅ 載入 {count:,} 個用戶的情感標籤")
        except Exception as e:
            logger.error(f"載入用戶情感標籤失敗: {e}")
    
    def _load_network_data(
        self,
        targets: Optional[List[str]] = None,
        target_type: str = "legislator"
    ) -> Dict[str, Any]:
        """
        載入網路資料（從 eigenvector 分析結果或重新計算）
        
        參數：
        - targets: 目標立委名稱列表
        - target_type: 目標類型
        
        返回：
        - 包含網路圖和用戶屬性的字典
        """
        # 這裡我們可以從 eigenvector 分析結果讀取，或重新計算
        # 為了簡化，我們直接使用 eigenvector 分析器的邏輯
        try:
            # 嘗試相對導入（作為模組使用時）
            from .yt_eigenvector import YouTubeEigenvectorAnalyzer
        except ImportError:
            # 嘗試絕對導入（直接執行腳本時）
            import sys
            from pathlib import Path
            scripts_dir = Path(__file__).parent
            if str(scripts_dir) not in sys.path:
                sys.path.insert(0, str(scripts_dir))
            from yt_eigenvector import YouTubeEigenvectorAnalyzer
        
        analyzer = YouTubeEigenvectorAnalyzer(
            str(self.backup_dir),
            self.mongo_uri,
            self.db_name
        )
        
        try:
            # 分析全網路（自動包含「大罷免」事件）
            result = analyzer.analyze_all_network(targets, target_type, include_events=None)
            
            # 提取 Eigenvector 分數（用於篩選核心節點）
            if result:
                eigenvector_scores = result.get('eigenvector_cocomment', {})
                logger.info(f"✅ 已載入 {len(eigenvector_scores):,} 個用戶的 Eigenvector 分數")
                result['eigenvector_scores'] = eigenvector_scores
            
            return result
        finally:
            analyzer.close()
    
    def _compute_3d_layout(
        self,
        graph: nx.Graph,
        max_iter: int = 50
    ) -> Dict[str, Tuple[float, float, float]]:
        """
        計算 3D 佈局位置（優化版）
        
        參數：
        - graph: NetworkX 圖
        - max_iter: 迭代次數（對於大型圖會自動減少）
        
        返回：
        - 節點名稱 -> (x, y, z) 座標的映射
        
        優化策略：
        1. 對於大型圖（>1萬節點），減少迭代次數
        2. 對於超大型圖（>5萬節點），使用更快的佈局算法（kamada_kawai）
        3. 添加時間記錄，方便監控性能
        """
        import time
        start_time = time.time()
        num_nodes = graph.number_of_nodes()
        num_edges = graph.number_of_edges()
        
        logger.info(f"計算 3D 佈局位置（{num_nodes:,} 個節點，{num_edges:,} 條邊）...")
        
        # 計算節點間距參數 k（越大，節點越分散）
        # 根據節點數動態調整，確保節點不會擠在一起
        if num_nodes <= 100:
            k = 3.0  # 小圖：較大間距
        elif num_nodes <= 1000:
            k = 2.0  # 中圖：中等間距
        elif num_nodes <= 5000:
            k = 1.5  # 大圖：較小間距
        else:
            k = 1.2  # 超大圖：最小間距（但仍比原本的 1.0 大）
        
        # 對於大型圖，減少迭代次數
        if num_nodes > 10000:
            max_iter_optimized = min(20, max_iter)  # 最多 20 次迭代
            logger.info(f"檢測到大型圖，減少迭代次數至 {max_iter_optimized}")
        else:
            max_iter_optimized = max_iter
        
        # 對於超大型圖，使用更快的佈局算法
        if num_nodes > 50000:
            logger.warning("⚠️ 超大型圖（>5萬節點），佈局計算可能很慢")
            logger.warning("   建議：使用 --max-nodes 參數限制節點數（例如：--max-nodes 1000）")
            logger.info("嘗試使用快速佈局算法...")
            
            # 對於超大型圖，直接使用 spring_layout（減少迭代），不嘗試 kamada_kawai
            # 因為 kamada_kawai 對於超大型圖也會很慢
            logger.info(f"使用 spring_layout（k={k:.2f}，極少迭代，快速近似）...")
            pos_2d = nx.spring_layout(
                graph, 
                k=k,  # 增加節點間距
                iterations=min(5, max_iter_optimized),  # 最多 5 次迭代（快速近似）
                seed=42
            )
            logger.info("✅ 快速近似佈局計算完成（精度較低但速度快）")
        elif num_nodes > 10000:
            # 中型圖：使用 spring_layout，但減少迭代次數
            logger.info(f"使用 spring_layout（k={k:.2f}，減少迭代）...")
            pos_2d = nx.spring_layout(
                graph, 
                k=k,  # 增加節點間距
                iterations=max_iter_optimized, 
                seed=42
            )
        else:
            # 小型圖：使用標準 spring_layout
            logger.info(f"使用 spring_layout（k={k:.2f}，標準迭代）...")
            pos_2d = nx.spring_layout(graph, k=k, iterations=max_iter, seed=42)
        
        # 將 2D 位置擴展到 3D
        # 方法：使用節點的度數作為 z 軸座標（度數高的節點在更高層）
        pos_3d = {}
        degrees = dict(graph.degree())
        max_degree = max(degrees.values()) if degrees else 1
        
        for node, (x, y) in pos_2d.items():
            # z 座標：根據度數正規化到 0-1 範圍
            z = degrees.get(node, 0) / max_degree if max_degree > 0 else 0
            pos_3d[node] = (x, y, z)
        
        elapsed = time.time() - start_time
        logger.info(f"✅ 計算完成，共 {len(pos_3d):,} 個節點，耗時 {elapsed:.1f} 秒")
        return pos_3d
    
    def _get_node_color(self, sentiment: str) -> str:
        """
        根據情感標籤返回節點顏色
        
        參數：
        - sentiment: 用戶的立場（POSITIVE/NEGATIVE/NEUTRAL）
        
        返回：
        - 節點顏色：POSITIVE=藍色，NEGATIVE=綠色，NEUTRAL=灰色
        """
        color_map = {
            "POSITIVE": "blue",      # 藍色 = 支持
            "NEGATIVE": "green",     # 綠色 = 反對
            "NEUTRAL": "gray",       # 灰色 = 中立
        }
        return color_map.get(sentiment, "black")
    
    def _get_edge_color(self, sentiment1: str, sentiment2: str) -> str:
        """
        根據兩端節點的情感標籤返回邊顏色
        
        參數：
        - sentiment1: 第一個用戶的立場
        - sentiment2: 第二個用戶的立場
        
        返回：
        - 邊顏色：
          - 藍色：支持者之間（POSITIVE ↔ POSITIVE）
          - 綠色：反對者之間（NEGATIVE ↔ NEGATIVE）
          - 紅色：跨社群（POSITIVE ↔ NEGATIVE）
        """
        # 如果兩端都是 POSITIVE（支持者之間），使用藍色
        if sentiment1 == "POSITIVE" and sentiment2 == "POSITIVE":
            return "rgba(0, 0, 255, 0.5)"  # 藍色，半透明
        # 如果兩端都是 NEGATIVE（反對者之間），使用綠色
        elif sentiment1 == "NEGATIVE" and sentiment2 == "NEGATIVE":
            return "rgba(0, 255, 0, 0.5)"  # 綠色，半透明
        # 如果兩端不同（跨社群），使用紅色
        else:
            return "rgba(255, 0, 0, 0.3)"  # 紅色，更透明
    
    def _filter_core_nodes_by_eigenvector(
        self,
        graph: nx.Graph,
        eigenvector_scores: Optional[Dict[str, float]] = None,
        max_nodes: int = 1000
    ) -> nx.Graph:
        """
        根據 Eigenvector Centrality 篩選核心節點
        
        參數：
        - graph: 原始圖
        - eigenvector_scores: Eigenvector 分數字典（如果提供，使用此分數；否則計算度數）
        - max_nodes: 要保留的節點數
        
        返回：
        - 過濾後的子圖
        """
        if eigenvector_scores:
            logger.info(f"根據 Eigenvector Centrality 篩選前 {max_nodes} 個核心節點...")
            # 按 Eigenvector 分數排序
            top_nodes = sorted(
                eigenvector_scores.items(),
                key=lambda x: x[1],
                reverse=True
            )[:max_nodes]
            top_node_set = set(node for node, _ in top_nodes)
        else:
            logger.info(f"根據度數篩選前 {max_nodes} 個核心節點...")
            # 按度數排序
            degrees = dict(graph.degree())
            top_nodes = sorted(degrees.items(), key=lambda x: x[1], reverse=True)[:max_nodes]
            top_node_set = set(node for node, _ in top_nodes)
        
        # 建立子圖（只保留核心節點及其之間的邊）
        subgraph = graph.subgraph(top_node_set).copy()
        logger.info(f"✅ 已過濾到 {subgraph.number_of_nodes():,} 個節點，{subgraph.number_of_edges():,} 條邊")
        return subgraph
    
    def visualize(
        self,
        graph: nx.Graph,
        node_sentiments: Dict[str, str],
        user_attributes: Optional[Dict[str, Any]] = None,
        max_nodes: Optional[int] = None,
        output_path: str = "outputs/visualization/network_3d.html",
        eigenvector_scores: Optional[Dict[str, float]] = None,
        max_edges: Optional[int] = None
    ) -> None:
        """
        建立 3D 視覺化（優化版：智能篩選核心節點和邊）
        
        參數：
        - graph: NetworkX 圖（共現圖）
        - node_sentiments: 節點情感標籤映射
        - user_attributes: 用戶屬性（可選）
        - max_nodes: 最大節點數（如果圖太大，只顯示前 N 個重要節點）
        - output_path: 輸出 HTML 檔案路徑
        - eigenvector_scores: Eigenvector 分數字典（用於篩選核心節點）
        - max_edges: 最大邊數（只顯示權重最高的邊）
        """
        if not PLOTLY_AVAILABLE:
            logger.error("plotly 未安裝，無法建立視覺化")
            return
        
        logger.info("="*60)
        logger.info("開始建立 3D 網路視覺化（優化版）...")
        logger.info("="*60)
        
        original_num_nodes = graph.number_of_nodes()
        original_num_edges = graph.number_of_edges()
        
        # 智能篩選：對於超大型圖，自動限制節點數
        if original_num_nodes > 100000:
            if max_nodes is None:
                # 自動設定為 1000 個核心節點
                max_nodes = 1000
                logger.warning(f"⚠️ 圖很大（{original_num_nodes:,} 個節點），自動限制為 {max_nodes} 個核心節點")
                logger.warning(f"   如需更多節點，請使用 --max-nodes 參數")
        
        # 如果節點太多，只保留最重要的節點
        if max_nodes and graph.number_of_nodes() > max_nodes:
            graph = self._filter_core_nodes_by_eigenvector(
                graph,
                eigenvector_scores,
                max_nodes
            )
        
        # 計算 3D 佈局
        pos_3d = self._compute_3d_layout(graph)
        
        # 準備節點資料
        node_x = []
        node_y = []
        node_z = []
        node_text = []
        node_color = []
        node_size = []
        
        for node in graph.nodes():
            x, y, z = pos_3d[node]
            node_x.append(x)
            node_y.append(y)
            node_z.append(z)
            
            # 節點標籤
            sentiment = node_sentiments.get(node, "未知")
            attrs = user_attributes.get(node, {}) if user_attributes else {}
            legislators = attrs.get("legislators", [])
            legislators_str = ", ".join(legislators[:3]) if legislators else "無"
            
            node_text.append(
                f"用戶: {node}<br>"
                f"立場: {sentiment}<br>"
                f"參與立委: {legislators_str}<br>"
                f"度數: {graph.degree(node)}"
            )
            
            # 節點顏色：根據用戶的立場（POSITIVE=藍色，NEGATIVE=綠色）
            node_color.append(self._get_node_color(sentiment))
            
            # 節點大小（根據度數，度數高的節點更大）
            degree = graph.degree(node)
            node_size.append(max(5, min(20, degree * 2)))  # 5-20 像素
        
        # 建立邊的 trace（優化：按顏色分組，每種顏色一個 trace，大幅減少 trace 數量）
        # 分組：藍色（支持者之間）、綠色（反對者之間）、紅色（跨社群）
        edge_groups = {
            'blue': {'x': [], 'y': [], 'z': []},   # POSITIVE ↔ POSITIVE
            'green': {'x': [], 'y': [], 'z': []},  # NEGATIVE ↔ NEGATIVE
            'red': {'x': [], 'y': [], 'z': []}     # 跨社群
        }
        
        # 收集所有邊及其權重
        all_edges = []
        for u, v, data in graph.edges(data=True):
            if u in pos_3d and v in pos_3d:
                weight = data.get('weight', 1)
                all_edges.append((u, v, weight, data))
        
        # 智能過濾邊：預設使用「簡化模式」，只顯示最重要的邊
        num_nodes = graph.number_of_nodes()
        all_edges.sort(key=lambda x: x[2], reverse=True)  # 按權重排序
        
        if max_edges and len(all_edges) > max_edges:
            logger.info(f"邊數 {len(all_edges):,} 超過限制 {max_edges:,}，只保留權重最高的邊...")
            edges_to_render = all_edges[:max_edges]
            logger.info(f"✅ 已過濾到 {len(edges_to_render):,} 條邊")
        elif len(all_edges) > 5000:
            # 預設「簡化模式」：只顯示權重最高的邊，避免視覺混亂
            # 計算權重閾值：只保留權重 >= 平均權重 * 1.5 的邊
            if len(all_edges) > 0:
                avg_weight = sum(w for _, _, w, _ in all_edges) / len(all_edges)
                weight_threshold = avg_weight * 1.5
                
                # 先按權重過濾，再限制數量
                filtered_by_weight = [(u, v, w, d) for u, v, w, d in all_edges if w >= weight_threshold]
                
                # 根據節點數動態決定保留的邊數：每個節點平均 3-5 條邊（更保守）
                target_edges = min(3000, max(1000, num_nodes * 4))  # 最多 3000 條，最少 1000 條
                
                # 如果過濾後的邊數仍太多，再限制數量
                if len(filtered_by_weight) > target_edges:
                    edges_to_render = filtered_by_weight[:target_edges]
                else:
                    edges_to_render = filtered_by_weight
                
                logger.info(f"⚠️ 邊數過多（{len(all_edges):,}），簡化模式：只顯示權重 ≥ {weight_threshold:.1f} 的前 {len(edges_to_render):,} 條邊")
                logger.info(f"   （約 {len(edges_to_render)/num_nodes:.1f} 條/節點，避免視覺混亂）")
            else:
                edges_to_render = []
        else:
            edges_to_render = all_edges
        
        # 按顏色分組收集邊的資料（優化：減少 trace 數量）
        for u, v, weight, data in edges_to_render:
            x0, y0, z0 = pos_3d[u]
            x1, y1, z1 = pos_3d[v]
            
            sentiment_u = node_sentiments.get(u, "未知")
            sentiment_v = node_sentiments.get(v, "未知")
            # 邊的顏色：根據兩端用戶的立場
            color = self._get_edge_color(sentiment_u, sentiment_v)
            
            # 根據顏色分組（直接根據情感標籤判斷，更準確）
            if sentiment_u == "POSITIVE" and sentiment_v == "POSITIVE":
                group = 'blue'  # 支持者之間
            elif sentiment_u == "NEGATIVE" and sentiment_v == "NEGATIVE":
                group = 'green'  # 反對者之間
            else:
                group = 'red'  # 跨社群或其他
            
            edge_groups[group]['x'].extend([x0, x1, None])
            edge_groups[group]['y'].extend([y0, y1, None])
            edge_groups[group]['z'].extend([z0, z1, None])
        
        # 建立邊的 trace（每種顏色一個 trace，最多 3 個 trace）
        # 優化：提高顏色飽和度和對比度，讓邊更明顯
        edge_traces = []
        # 使用更鮮豔、對比度更高的顏色，提高透明度讓邊更明顯
        color_map = {
            'blue': {
                'color': 'rgba(0, 100, 255, 0.6)',      # 藍色：提高透明度到 0.6
                'width': 2.0,                            # 增加線寬
                'name': '支持者之間（藍色）'
            },
            'green': {
                'color': 'rgba(0, 200, 50, 0.6)',       # 綠色：提高透明度到 0.6
                'width': 2.0,                            # 增加線寬
                'name': '反對者之間（綠色）'
            },
            'red': {
                'color': 'rgba(255, 80, 80, 0.5)',      # 紅色：提高透明度到 0.5
                'width': 2.5,                            # 跨社群用更粗的線
                'name': '跨社群（紅色）'
            }
        }
        
        for group, style in color_map.items():
            if edge_groups[group]['x']:
                edge_traces.append(
                    go.Scatter3d(
                        x=edge_groups[group]['x'],
                        y=edge_groups[group]['y'],
                        z=edge_groups[group]['z'],
                        mode='lines',
                        line=dict(
                            color=style['color'],
                            width=style['width']
                        ),
                        hoverinfo='skip',
                        showlegend=True,
                        name=style['name'],
                        opacity=0.7  # 提高整體不透明度
                    )
                )
        
        # 建立節點的 trace
        # 優化：隱藏文字標籤（太多會重疊），改用 hover 顯示
        node_trace = go.Scatter3d(
            x=node_x,
            y=node_y,
            z=node_z,
            mode='markers',  # 只顯示標記，不顯示文字（避免重疊）
            marker=dict(
                size=node_size,
                color=node_color,
                line=dict(width=1.5, color='white'),  # 白色邊框，增加對比
                opacity=0.9  # 提高節點不透明度，更清晰
            ),
            text=node_text,  # 保留文字用於 hover
            hovertext=node_text,
            hoverinfo='text',
            name='用戶節點'
        )
        
        # 建立圖形
        fig = go.Figure()
        
        # 先加入邊（在節點下方）
        for trace in edge_traces:
            fig.add_trace(trace)
        
        # 再加入節點（在邊上方）
        fig.add_trace(node_trace)
        
        # 計算統計資訊（在過濾後計算）
        total_edges = len(all_edges)  # all_edges 在過濾前已定義
        rendered_edges = len(edges_to_render)
        reduction_ratio = (1 - rendered_edges / total_edges) * 100 if total_edges > 0 else 0
        
        # 設定佈局
        fig.update_layout(
            title={
                'text': f'YouTube 網路 3D 視覺化（簡化模式）<br>'
                        f'<sub>節點：{num_nodes:,} 個 | 邊：顯示 {rendered_edges:,} / {total_edges:,} 條（已過濾 {reduction_ratio:.0f}%）<br>'
                        f'節點顏色：藍色=支持，綠色=反對 | 邊顏色：藍色=支持者之間，綠色=反對者之間，紅色=跨社群<br>'
                        f'💡 提示：將滑鼠移到節點上查看詳細資訊，使用滑鼠拖曳旋轉視角，點擊圖例可切換顯示/隱藏</sub>',
                'x': 0.5,
                'xanchor': 'center',
                'font': {'size': 14}
            },
            scene=dict(
                xaxis_title='X 軸',
                yaxis_title='Y 軸',
                zaxis_title='Z 軸（度數）',
                bgcolor='#f5f5f5',  # 淺灰色背景，增加對比
                aspectmode='cube',
                # 改善相機視角，讓圖形更清晰
                camera=dict(
                    eye=dict(x=1.5, y=1.5, z=1.2),  # 調整初始視角
                    center=dict(x=0, y=0, z=0)
                )
            ),
            width=1600,  # 增加寬度
            height=1000,  # 增加高度
            hovermode='closest',
            showlegend=True,  # 顯示圖例
            legend=dict(
                x=0.02,
                y=0.95,
                bgcolor='rgba(255, 255, 255, 0.9)',
                bordercolor='black',
                borderwidth=1,
                font=dict(size=12),
                # 添加圖例說明
                title=dict(
                    text='圖例（點擊切換顯示/隱藏）',
                    font=dict(size=11)
                )
            ),
            # 添加註解說明
            annotations=[
                dict(
                    text=f'💡 簡化模式：已自動過濾 {reduction_ratio:.0f}% 的邊，只顯示最重要的連接<br>'
                         f'如需顯示更多邊，請使用 --max-edges 參數重新生成',
                    xref='paper',
                    yref='paper',
                    x=0.5,
                    y=-0.05,
                    xanchor='center',
                    yanchor='top',
                    showarrow=False,
                    font=dict(size=10, color='gray'),
                    bgcolor='rgba(255, 255, 255, 0.8)',
                    bordercolor='gray',
                    borderwidth=1
                )
            ]
        )
        
        # 處理輸出路徑
        if not Path(output_path).is_absolute():
            analytics_dir = Path(__file__).parent.parent
            output_file = analytics_dir / output_path
        else:
            output_file = Path(output_path)
        
        output_file.parent.mkdir(parents=True, exist_ok=True)
        
        # 儲存 HTML（優化：使用 CDN 載入 Plotly.js，減少檔案大小）
        logger.info(f"儲存 3D 視覺化到：{output_file.resolve()}")
        fig.write_html(
            str(output_file),
            include_plotlyjs='cdn',  # 從 CDN 載入 Plotly.js，不內嵌（大幅減少檔案大小）
            config={
                'displayModeBar': True,
                'responsive': True,
                'toImageButtonOptions': {
                    'format': 'png',
                    'filename': 'network_3d',
                    'height': 1000,
                    'width': 1600,
                    'scale': 1
                }
            },
            div_id='plotly-network-3d'  # 指定 div ID，方便後續操作
        )
        
        # 後處理：添加互動控制說明
        self._add_interactive_controls(str(output_file), num_nodes, rendered_edges, total_edges)
        
        logger.info(f"✅ 3D 視覺化已儲存：{output_file.resolve()}")
        logger.info(f"📊 節點數: {len(node_x)}, 邊數: {rendered_edges:,} / {total_edges:,}")
        logger.info(f"💡 提示：點擊圖例可切換顯示/隱藏不同類型的邊")
    
    def _add_interactive_controls(self, html_path: str, num_nodes: int, rendered_edges: int, total_edges: int) -> None:
        """
        在生成的 HTML 中添加互動控制說明
        
        參數:
        - html_path: HTML 檔案路徑
        - num_nodes: 節點數
        - rendered_edges: 顯示的邊數
        - total_edges: 總邊數
        """
        try:
            with open(html_path, 'r', encoding='utf-8') as f:
                html_content = f.read()
            
            # 在 </body> 標籤前添加互動說明
            interactive_help = f"""
            <div style="position: fixed; bottom: 20px; right: 20px; background: rgba(255, 255, 255, 0.95); 
                        padding: 15px; border-radius: 8px; box-shadow: 0 2px 10px rgba(0,0,0,0.2); 
                        max-width: 300px; font-family: Arial, sans-serif; z-index: 1000; border: 2px solid #333;">
                <h3 style="margin: 0 0 10px 0; font-size: 14px; color: #333;">🎮 互動操作指南</h3>
                <ul style="margin: 0; padding-left: 20px; font-size: 12px; line-height: 1.6; color: #555;">
                    <li><strong>旋轉視角</strong>：拖曳滑鼠</li>
                    <li><strong>縮放</strong>：滾輪或雙指縮放</li>
                    <li><strong>平移</strong>：Shift + 拖曳</li>
                    <li><strong>查看詳情</strong>：滑鼠移到節點上</li>
                    <li><strong>切換顯示</strong>：點擊圖例項目</li>
                </ul>
                <div style="margin-top: 10px; padding-top: 10px; border-top: 1px solid #ddd; font-size: 11px; color: #777;">
                    <strong>簡化模式</strong><br>
                    顯示 {rendered_edges:,} / {total_edges:,} 條邊<br>
                    （已過濾 {(1 - rendered_edges/total_edges)*100:.0f}%，避免視覺混亂）
                </div>
                <button onclick="this.parentElement.style.display='none'" 
                        style="margin-top: 10px; padding: 5px 10px; background: #666; color: white; 
                               border: none; border-radius: 4px; cursor: pointer; font-size: 11px;">
                    關閉
                </button>
            </div>
            """
            
            # 在 </body> 前插入
            if '</body>' in html_content:
                html_content = html_content.replace('</body>', interactive_help + '</body>')
            else:
                html_content += interactive_help
            
            with open(html_path, 'w', encoding='utf-8') as f:
                f.write(html_content)
            
            logger.info("✅ 已添加互動控制說明")
        except Exception as e:
            logger.warning(f"⚠️ 添加互動控制說明時發生錯誤: {e}")
    
    def close(self) -> None:
        """關閉 MongoDB 連線"""
        if self.client:
            self.client.close()
            self.client = None
            self.db = None


def parse_args():
    """解析命令行參數"""
    parser = argparse.ArgumentParser(description="YouTube 網路 3D 視覺化")
    parser.add_argument("--targets", nargs="+", default=None, help="目標名單（例如立委名）")
    parser.add_argument("--target-type", default="legislator", choices=["legislator", "politician", "event"], help="目標類型")
    parser.add_argument("--max-nodes", type=int, default=None, help="最大節點數（預設：大型圖自動限制為 1000）")
    parser.add_argument("--max-edges", type=int, default=None, help="最大邊數（預設：基於節點數自動計算）")
    parser.add_argument("--output", default="outputs/visualization/network_3d.html", help="輸出 HTML 檔案路徑")
    parser.add_argument("--backup-dir", default=None, help="YouTube JSON 資料目錄")
    parser.add_argument("--mongo-uri", default="mongodb://localhost:27017/", help="MongoDB 連線字串")
    parser.add_argument("--db-name", default="legislator_recall", help="MongoDB 資料庫名稱")
    
    return parser.parse_args()


def main() -> None:
    """主函數"""
    args = parse_args()
    
    visualizer = Network3DVisualizer(
        args.backup_dir,
        args.mongo_uri,
        args.db_name
    )
    
    try:
        # 載入網路資料
        print("\n" + "="*60)
        print("步驟 1/2：載入網路資料...")
        print("="*60)
        network_data = visualizer._load_network_data(args.targets, args.target_type)
        
        if not network_data:
            logger.error("無法載入網路資料")
            return
        
        cocomment_graph = network_data.get("cocomment_graph")
        node_sentiments = network_data.get("node_sentiments", {})
        user_attributes = network_data.get("user_attributes", {})
        eigenvector_scores = network_data.get("eigenvector_scores", {})
        
        if not cocomment_graph:
            logger.error("網路資料中沒有共現圖")
            return
        
        # 建立 3D 視覺化
        print("\n" + "="*60)
        print("步驟 2/2：建立 3D 視覺化...")
        print("="*60)
        
        # 最大邊數（如果未指定，將保留所有邊）
        max_edges = args.max_edges
        
        visualizer.visualize(
            cocomment_graph,
            node_sentiments,
            user_attributes,
            max_nodes=args.max_nodes,
            output_path=args.output,
            eigenvector_scores=eigenvector_scores,
            max_edges=max_edges
        )
        
        print("\n=== 視覺化摘要 ===")
        print(f"節點數: {cocomment_graph.number_of_nodes():,}")
        print(f"邊數: {cocomment_graph.number_of_edges():,}")
        print(f"輸出檔案: {args.output}")
        print("\n✅ 完成！請用瀏覽器開啟 HTML 檔案查看互動式 3D 視覺化")
        
    finally:
        visualizer.close()


if __name__ == "__main__":
    main()

