#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
YouTube 立委社群結構顯影器 (全自動批量生產版)

功能升級：
1. 自動掃描：自動從 MongoDB 找出所有立委與對應的罷免團體。
2. 批量產圖：一次執行，生成所有立委的社群結構圖。
3. 核心邏輯：保持「葡萄串聚落 + 防重疊 + 清晰線條」的最佳視覺效果。
"""

import argparse
import logging
import math
import json
import random
import os
from pathlib import Path
from typing import Dict, Tuple, List, Set
from collections import defaultdict

import networkx as nx
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import matplotlib.patheffects as path_effects

# 設定字體與日誌
plt.rcParams['font.sans-serif'] = ['Microsoft JhengHei', 'Microsoft YaHei', 'SimHei', 'Arial Unicode MS']
plt.rcParams['axes.unicode_minus'] = False
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(message)s')
logger = logging.getLogger(__name__)

_project_root = Path(__file__).parent.parent.parent.parent

class ClusterVisualizer:
    
    def __init__(self, mongo_uri="mongodb://localhost:27017/", db_name="legislator_recall"):
        self.mongo_uri = mongo_uri
        self.db_name = db_name
        self.client = None
        self.db = None
        self.user_sentiments = {}
        
        # 初始化連線
        try:
            from pymongo import MongoClient
            self.client = MongoClient(self.mongo_uri)
            self.db = self.client[self.db_name]
            logger.info("✅ MongoDB 連線成功")
        except Exception as e:
            logger.error(f"❌ MongoDB 連線失敗: {e}")
    
    def get_all_legislators(self) -> List[Dict]:
        """
        🔥 自動從資料庫找出所有立委及其罷免團體
        """
        if self.db is None: 
            return []
        
        collection = self.db['crawler_data']
        
        # 1. 查詢所有立委（有 comments_history 的）
        legislators = collection.distinct("target", {
            "target_type": "legislator",
            "platform": "youtube",
            "comments_history": {"$exists": True, "$ne": []}
        })
        
        # 2. 查詢所有有 recall_group 的文檔，建立立委->罷團映射
        cursor = collection.find(
            {
                "target_type": "legislator",
                "platform": "youtube",
                "recall_group": {"$exists": True, "$ne": None, "$ne": ""},
                "comments_history": {"$exists": True, "$ne": []}
            },
            {"target": 1, "recall_group": 1}
        )
        
        # 統計每個立委的罷團（一個立委可能有多個罷團，取第一個作為主要罷團）
        legislator_to_group = {}
        for doc in cursor:
            legislator = doc.get("target", "").strip()
            recall_group = doc.get("recall_group", "").strip()
            if legislator and recall_group:
                # 如果該立委還沒有罷團，或當前罷團更常見，則更新
                if legislator not in legislator_to_group:
                    legislator_to_group[legislator] = recall_group
        
        cursor.close()
        
        # 3. 建立完整的對照表（從實際資料庫提取 + fallback）
        # Fallback 對照表（根據實際 CSV 檔案和已知資料建立）
        fallback_map = {
            "徐巧芯": "剷除黑芯",
            "丁學忠": "雲林拔釘",
            "傅崐萁": "微光花蓮",
            "呂玉玲": "罷呂清玲",
            "廖偉翔": "展翅廢翔",
            "廖先翔": "齊心斷翔",
            "張智倫": "倫刪立舒",
            "徐欣瑩": "除舊汰欣",
            "李彥秀": "港湖除銹",
            "林德福": "無獻清林",
            "林思銘": "撕除惡銘",
            "林沛祥": "基隆絕沛",
            "楊瓊瓔": "中三拒瓔",
            "江啟臣": "一罷擊臣",
            "洪孟楷": "罷洪刻不容楷",
            "涂權吉": "全力一擊",
            "游顥": "去游除垢",
            "牛煦庭": "桃園罷牛",
            "王鴻薇": "山除薇害",
            "萬美玲": "萬罷了沒啦",
            "羅廷瑋": "敲羅行動",
            "羅明才": "拔羅波",
            "羅智強": "大安強強滾",
            "葉元之": "板橋大刪元",
            "謝衣鳳": "罷免缺衣不可",
            "賴士葆": "文山退葆",
            "邱若華": "桃六刪邱",
            "邱鎮軍": "刪鎮出局",
            "鄭正鈐": "罷鈐反中",
            "陳超明": "超無作為",
            "顏寬恒": "中二解顏",
            "馬文君": "all罷馬",
            "魯明哲": "壢拔魯蛋",
            "黃健豪": "斷健行動",
            "黃建賓": "挫賓行動",
        }
        
        # 4. 組裝結果
        targets = []
        for leg_name in legislators:
            if not leg_name:
                continue
            
            # 優先使用資料庫中的 recall_group
            group_name = legislator_to_group.get(leg_name)
            
            # 如果資料庫沒有，使用 fallback 對照表
            if not group_name:
                group_name = fallback_map.get(leg_name)
            
            targets.append({"name": leg_name, "group": group_name})
        
        logger.info(f"🔍 掃描到 {len(targets)} 位立委資料（其中 {len([t for t in targets if t['group']])} 位有罷團）")
        return targets
    
    def _load_user_sentiments(self):
        """一次載入所有用戶情感，提升效率"""
        if self.db is None: 
            return
        try:
            collection = self.db['crawler_data']
            cursor = collection.find(
                {"platform": "youtube", "comments_history": {"$exists": True}}, 
                {"user_name": 1, "情感標籤": 1, "_id": 0}
            )
            count = 0
            for doc in cursor:
                u = doc.get('user_name', '').strip()
                s = doc.get('情感標籤', '').strip().upper()
                if u and s in ["POSITIVE", "NEGATIVE", "NEUTRAL"]:
                    self.user_sentiments[u] = s
                    count += 1
            logger.info(f"✅ 已快取 {count} 筆用戶情感資料")
        except Exception as e:
            logger.warning(f"情感資料載入失敗: {e}")

    def load_csv_data(self, legislator_name: str, group_filter: str = None) -> pd.DataFrame:
        """
        從 CSV 檔案讀取資料（格式與 create_legislator_network.py 一致）
        
        預期 CSV 格式：
        用戶, 情感標籤, 上文用戶, 留言內容, 標題, 累積發言次數, 立委
        """
        # 優先從 data_from_alldata_enriched 讀取（與 create_legislator_network.py 一致）
        csv_dir = _project_root / "backend" / "analytics" / "data_from_alldata_enriched"
        
        # 如果找不到，嘗試從 data_from_alldata 讀取
        if not csv_dir.exists():
            csv_dir = _project_root / "backend" / "analytics" / "data_from_alldata"
        
        # 如果還是找不到，嘗試從 legislator_network_yt_data 讀取（舊格式）
        if not csv_dir.exists():
            csv_dir = _project_root / "backend" / "analytics" / "legislator_network_yt_data"
            filename = f"{legislator_name}_network_{group_filter}.csv" if group_filter else f"{legislator_name}_network.csv"
        else:
            # 新格式：直接使用立委名稱作為檔名
            filename = f"{legislator_name}.csv"
        
        csv_path = csv_dir / filename
        
        if not csv_path.exists():
            logger.warning(f"⚠️ 找不到檔案: {csv_path}，跳過此圖表")
            return None
        
        try:
            df = pd.read_csv(csv_path, encoding='utf-8-sig')
        except Exception as e:
            logger.error(f"❌ 讀取 CSV 失敗: {e}")
            return None
        
        # 清理資料（與 create_legislator_network.py 一致）
        df['用戶'] = df['用戶'].fillna('').astype(str).str.strip()
        df['上文用戶'] = df['上文用戶'].fillna('').astype(str).str.strip()
        df['情感標籤'] = df['情感標籤'].fillna('').astype(str).str.strip().str.upper()
        
        # 移除空白用戶
        df = df[df['用戶'] != '']
        
        logger.info(f"✅ 成功讀取 CSV: {csv_path} ({len(df)} 筆資料)")
        return df

    def build_graph(self, df: pd.DataFrame, legislator_name: str, max_nodes=300) -> Tuple[nx.DiGraph, Dict]:
        """
        建立回覆網路（完全按照 create_legislator_network.py 的方式）
        
        從 CSV 資料建立回覆網路：
        - CSV 格式：用戶, 情感標籤, 上文用戶, 留言內容, 標題, 累積發言次數, 立委
        - 使用「上文用戶」欄位建立回覆關係（user -> parent_user）
        - 統計每個用戶的資訊（留言數、正面、負面、中性）
        - 找出核心用戶（留言數最多的）
        - 計算層級（Layer 0-3）
        - 篩選重要節點
        """
        from collections import defaultdict
        
        # 統計每個用戶的資訊
        user_stats = defaultdict(lambda: {
            'comment_count': 0,
            'positive': 0,
            'negative': 0,
            'neutral': 0,
        })
        
        G = nx.DiGraph()
        
        # 建立回覆網路
        for idx, row in df.iterrows():
            user = row['用戶']
            parent_user = row['上文用戶']
            sentiment = row['情感標籤']
            
            # 統計用戶資訊
            user_stats[user]['comment_count'] += 1
            if sentiment == 'POSITIVE':
                user_stats[user]['positive'] += 1
            elif sentiment == 'NEGATIVE':
                user_stats[user]['negative'] += 1
            else:
                user_stats[user]['neutral'] += 1
            
            # 如果有回覆關係（上文用戶不為空）
            if parent_user and parent_user != '':
                if G.has_edge(user, parent_user):
                    G[user][parent_user]['weight'] += 1
                else:
                    G.add_edge(user, parent_user, weight=1)
        
        logger.info(f"回覆網路 - 節點數: {G.number_of_nodes()}, 邊數: {G.number_of_edges()}")
        
        # 為節點添加屬性
        for node in G.nodes():
            stats = user_stats[node]
            G.nodes[node]['comment_count'] = stats['comment_count']
            G.nodes[node]['positive'] = stats['positive']
            G.nodes[node]['negative'] = stats['negative']
            
            # 計算主要情感
            total = stats['positive'] + stats['negative']
            if total > 0:
                pos_ratio = stats['positive'] / total
                G.nodes[node]['dominant_sentiment'] = 'positive' if pos_ratio > 0.5 else 'negative'
                G.nodes[node]['pos_ratio'] = pos_ratio * 100
            else:
                G.nodes[node]['dominant_sentiment'] = 'neutral'
                G.nodes[node]['pos_ratio'] = 0
        
        # 找出核心用戶（留言數最多的）
        top_users = sorted(user_stats.items(), key=lambda x: x[1]['comment_count'], reverse=True)
        core_user = top_users[0][0] if top_users else legislator_name
        
        # 如果核心用戶不在網路中（沒有回覆關係），添加它
        if core_user not in G.nodes():
            G.add_node(core_user)
            stats = user_stats[core_user]
            G.nodes[core_user]['comment_count'] = stats['comment_count']
            G.nodes[core_user]['positive'] = stats['positive']
            G.nodes[core_user]['negative'] = stats['negative']
            total = stats['positive'] + stats['negative']
            if total > 0:
                pos_ratio = stats['positive'] / total
                G.nodes[core_user]['dominant_sentiment'] = 'positive' if pos_ratio > 0.5 else 'negative'
                G.nodes[core_user]['pos_ratio'] = pos_ratio * 100
            else:
                G.nodes[core_user]['dominant_sentiment'] = 'neutral'
                G.nodes[core_user]['pos_ratio'] = 0
        
        # 計算層級
        layers = {0: {core_user}}
        
        # Layer 1: 直接回覆核心用戶的人
        if core_user in G.nodes():
            layer1 = set(G.predecessors(core_user))
            layers[1] = layer1
            
            # Layer 2: 回覆 Layer 1 的人
            layer2 = set()
            for user in layers[1]:
                layer2.update(G.predecessors(user))
            layers[2] = layer2 - layers[1] - layers[0]
            
            # Layer 3: 回覆 Layer 2 的人
            layer3 = set()
            for user in layers[2]:
                layer3.update(G.predecessors(user))
            layers[3] = layer3 - layers[2] - layers[1] - layers[0]
        else:
            layers[1] = set()
            layers[2] = set()
            layers[3] = set()
        
        # 為節點添加層級屬性
        for layer_num, layer_users in layers.items():
            for user in layer_users:
                if user in G.nodes():
                    G.nodes[user]['layer'] = layer_num
        
        # 篩選重要節點
        MIN_EDGE_WEIGHT = 2
        TOP_N_PER_LAYER = max_nodes // 4 if max_nodes > 0 else 25
        
        # 先過濾邊
        edges_to_keep = [(u, v) for u, v, d in G.edges(data=True) if d.get('weight', 0) >= MIN_EDGE_WEIGHT]
        G_filtered = nx.DiGraph()
        G_filtered.add_edges_from(edges_to_keep)
        
        # 複製節點屬性
        for node in G_filtered.nodes():
            for attr, value in G.nodes[node].items():
                G_filtered.nodes[node][attr] = value
        
        # 找出連通的節點
        G_undirected = G_filtered.to_undirected()
        if core_user in G_undirected:
            connected_nodes = nx.node_connected_component(G_undirected, core_user)
        else:
            connected_nodes = set([core_user])
        
        # 每層選擇最活躍的用戶
        important_nodes = set()
        
        for layer_num in [0, 1, 2, 3]:
            layer_nodes = [n for n in connected_nodes if G_filtered.nodes.get(n, {}).get('layer') == layer_num]
            
            if layer_num == 0:
                important_nodes.add(core_user)
            else:
                # 按留言數排序
                layer_nodes_sorted = sorted(
                    layer_nodes,
                    key=lambda n: G_filtered.nodes.get(n, {}).get('comment_count', 0),
                    reverse=True
                )
                top = layer_nodes_sorted[:TOP_N_PER_LAYER]
                important_nodes.update(top)
        
        # 建立子圖
        G_final = G_filtered.subgraph(important_nodes).copy()
        
        # 複製邊的權重屬性
        for u, v in G_final.edges():
            if 'weight' not in G_final[u][v]:
                G_final[u][v]['weight'] = G_filtered[u][v].get('weight', 1)
        
        # 移除孤立節點
        isolated = list(nx.isolates(G_final.to_undirected()))
        for node in isolated:
            if node != core_user:
                G_final.remove_node(node)
                important_nodes.discard(node)
        
        logger.info(f"最終圖表 - 節點數: {G_final.number_of_nodes()}, 邊數: {G_final.number_of_edges()}")
        
        # 建立情感標籤映射
        node_sentiments = {}
        for node in G_final.nodes():
            sentiment = G_final.nodes[node].get('dominant_sentiment', 'neutral')
            if sentiment == 'positive':
                node_sentiments[node] = 'POSITIVE'
            elif sentiment == 'negative':
                node_sentiments[node] = 'NEGATIVE'
            else:
                node_sentiments[node] = 'NEUTRAL'
        
        # 為視覺化添加 layout_weight（用於布局計算）
        for u, v in G_final.edges():
            weight = G_final[u][v].get('weight', 1)
            G_final[u][v]['layout_weight'] = weight ** 1.5
            G_final[u][v]['edge_type'] = 'interaction'
        
        return G_final, node_sentiments

    def calculate_centrality(self, G: nx.DiGraph):
        if G.number_of_nodes() == 0: return {}
        G_inter = G.copy()
        bad_edges = [(u,v) for u,v,d in G_inter.edges(data=True) if d.get('edge_type')=='gravity']
        G_inter.remove_edges_from(bad_edges)
        try:
            return nx.eigenvector_centrality(G_inter.reverse(), max_iter=1000, weight='weight')
        except:
            return nx.in_degree_centrality(G)

    def prevent_text_overlap(self, pos, min_dist=0.25, iterations=100):
        # ... (維持原有的防重疊邏輯) ...
        nodes = list(pos.keys())
        if len(nodes) == 0: return pos
        coords = np.array([pos[n] for n in nodes])
        
        for _ in range(iterations):
            delta = coords[:, np.newaxis, :] - coords[np.newaxis, :, :]
            dist = np.sqrt(np.sum(delta**2, axis=-1))
            np.fill_diagonal(dist, np.inf)
            overlap_indices = np.where(dist < min_dist)
            if len(overlap_indices[0]) == 0: break
            
            for i, j in zip(overlap_indices[0], overlap_indices[1]):
                if i >= j: continue 
                diff = coords[i] - coords[j]
                norm = np.linalg.norm(diff)
                if norm == 0:
                    diff = np.random.rand(2) - 0.5
                    norm = np.linalg.norm(diff)
                correction = (diff / norm) * (min_dist - norm) * 0.8
                coords[i] += correction
                coords[j] -= correction
        
        for i, n in enumerate(nodes):
            pos[n] = coords[i]
        return pos

    def compute_layout(self, G, legislator_name):
        fixed = [legislator_name] if legislator_name in G else None
        pos_init = {legislator_name: (0, 0)}
        for n in G.nodes():
            if n != legislator_name:
                pos_init[n] = (np.random.uniform(-4, 4), np.random.uniform(-4, 4))
        
        n = len(G.nodes())
        k_val = 5.0 / math.sqrt(n) if n > 0 else 1.0
        
        pos = nx.spring_layout(G, pos=pos_init, fixed=fixed, k=k_val, iterations=500, weight='layout_weight', seed=42)
        pos = self.prevent_text_overlap(pos, min_dist=0.35, iterations=150)
        return pos

    def visualize(self, G, pos, centrality, sentiments, center_name, title, ax):
        ax.set_aspect('equal')
        ax.axis('off')
        
        if pos:
            xs = [p[0] for p in pos.values()]
            ys = [p[1] for p in pos.values()]
            limit = max(max(map(abs, xs)), max(map(abs, ys))) * 1.2
            ax.set_xlim(-limit, limit)
            ax.set_ylim(-limit, limit)

        if not centrality: max_cen = 1
        else: max_cen = max(centrality.values()) if max(centrality.values()) > 0 else 1

        inter_edges = [(u, v) for u, v, d in G.edges(data=True) if d.get('edge_type') == 'interaction']
        if inter_edges:
            weights = [G[u][v].get('weight', 1) for u, v in inter_edges]
            max_w = max(weights) if weights else 1
            widths = [0.5 + (w / max_w) * 3.5 for w in weights]
            
            for i, (u, v) in enumerate(inter_edges):
                if u not in pos or v not in pos: continue
                x1, y1 = pos[u]
                x2, y2 = pos[v]
                ax.annotate("", xy=(x2, y2), xycoords='data', xytext=(x1, y1), textcoords='data',
                            arrowprops=dict(arrowstyle="-|>", color="#333333", lw=widths[i], alpha=0.6,
                                            shrinkA=0, shrinkB=15, mutation_scale=15, connectionstyle="arc3,rad=0.15"),
                            zorder=2)

        for n in G.nodes():
            if n not in pos: continue
            x, y = pos[n]
            sent = sentiments.get(n, 'NEUTRAL')
            
            if n == center_name:
                bg, ec, fc, fs, fw, pad, z, lw = '#FF4d4d', '#8b0000', 'white', 16, 'bold', 0.6, 100, 0
            else:
                if sent == 'POSITIVE': bg, ec, fc = '#4da6ff', '#004080', 'white'
                elif sent == 'NEGATIVE': bg, ec, fc = '#66ff66', '#006600', 'black'
                else: bg, ec, fc = '#e0e0e0', '#888888', 'black'
                
                score = centrality.get(n, 0)
                fs = 6 + (score / max_cen) * 8 
                fw = 'bold' if score > max_cen * 0.2 else 'normal'
                pad, z, lw = 0.2, 50, 1.0

            label = n
            if n != center_name and len(label) > 8: label = label[:7] + ".."

            ax.text(x, y, label, fontsize=fs, fontweight=fw, ha='center', va='center', 
                    fontfamily='Microsoft YaHei', color=fc, zorder=z,
                    bbox=dict(boxstyle=f"round,pad={pad}", facecolor=bg, edgecolor=ec, linewidth=lw, alpha=0.95))

        ax.set_title(title, fontsize=18, fontweight='bold', y=1.02)

    def close(self):
        if self.client: self.client.close()

def main():
    parser = argparse.ArgumentParser()
    # 移除單一立委參數，改為預設跑全部，但保留參數以防想單跑
    parser.add_argument("--legislator", default=None, help="指定單一立委 (選填)")
    parser.add_argument("--max-nodes", type=int, default=300, help="顯示節點數")
    args = parser.parse_args()
    
    viz = ClusterVisualizer()
    try:
        # 1. 預先載入所有情感資料
        viz._load_user_sentiments()
        
        # 2. 獲取所有目標立委
        targets = viz.get_all_legislators()
        
        # 如果有指定立委，就只跑那一個
        if args.legislator:
            targets = [t for t in targets if t['name'] == args.legislator]
            if not targets:
                # 假如 DB 沒這個人，但可能有 CSV，嘗試手動構造
                targets = [{"name": args.legislator, "group": None}] 
        
        # 3. 批次迴圈
        for target in targets:
            leg_name = target['name']
            group_name = target.get('group')
            
            print(f"\n======== 正在處理: {leg_name} (群組: {group_name}) ========")
            
            fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(40, 20))
            has_data = False
            
            # --- 畫左圖 (全域) ---
            df1 = viz.load_csv_data(leg_name)
            if df1 is not None:
                G1, s1 = viz.build_graph(df1, leg_name, max_nodes=args.max_nodes)
                if G1.number_of_nodes() > 1: # 至少要有立委+1人
                    c1 = viz.calculate_centrality(G1)
                    pos1 = viz.compute_layout(G1, leg_name)
                    viz.visualize(G1, pos1, c1, s1, leg_name, 
                                  f"{leg_name} 全域互動網絡 (Top {G1.number_of_nodes()})", ax1)
                    has_data = True
                else:
                    ax1.text(0.5, 0.5, "資料不足或無互動", ha='center', fontsize=20)
            else:
                ax1.text(0.5, 0.5, "找不到全域 CSV 檔案", ha='center', fontsize=20)

            # --- 畫右圖 (群組) ---
            if group_name:
                df2 = viz.load_csv_data(leg_name, group_name)
                if df2 is not None:
                    G2, s2 = viz.build_graph(df2, leg_name, max_nodes=150)
                    if G2.number_of_nodes() > 1:
                        c2 = viz.calculate_centrality(G2)
                        pos2 = viz.compute_layout(G2, leg_name)
                        viz.visualize(G2, pos2, c2, s2, leg_name, 
                                      f"{group_name} 內部互動網絡 (Top {G2.number_of_nodes()})", ax2)
                        has_data = True
                    else:
                        ax2.text(0.5, 0.5, "群組內無顯著互動", ha='center', fontsize=20)
                else:
                    ax2.text(0.5, 0.5, f"找不到群組 CSV ({group_name})", ha='center', fontsize=20)
            else:
                ax2.text(0.5, 0.5, "未設定對應罷免群組", ha='center', fontsize=20)
            
            # --- 存檔 ---
            if has_data:
                legend = [
                    mpatches.Patch(color='#FF4d4d', label='立委核心'),
                    mpatches.Patch(color='#4da6ff', label='正面 (支持)'),
                    mpatches.Patch(color='#66ff66', label='負面 (反對)'),
                    mpatches.Patch(color='#e0e0e0', label='中性'),
                    mpatches.Patch(color='#333333', label='互動連線 (箭頭=回覆)'),
                ]
                fig.legend(handles=legend, loc='upper center', ncol=5, fontsize=16, bbox_to_anchor=(0.5, 0.98))
                
                output_dir = _project_root / "backend/analytics/outputs/visualization"
                output_dir.mkdir(parents=True, exist_ok=True)
                out_path = output_dir / f"network_analysis_{leg_name}.png"
                
                plt.savefig(out_path, dpi=300, bbox_inches='tight')
                logger.info(f"✅ 圖片已儲存: {out_path}")
                plt.close(fig)  # 釋放記憶體
            else:
                logger.warning(f"⚠️ {leg_name} 無有效數據繪圖，跳過")
                plt.close(fig)
        
    finally:
        viz.close()

if __name__ == "__main__":
    main()