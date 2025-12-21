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
        csv_dir = _project_root / "backend" / "analytics" / "legislator_network_yt_data"
        # 檔名格式處理：有些檔名可能有特殊後綴，這裡嘗試最標準的格式
        filename = f"{legislator_name}_network_{group_filter}.csv" if group_filter else f"{legislator_name}_network.csv"
        csv_path = csv_dir / filename
        
        if not csv_path.exists():
            # 嘗試找看看有沒有檔案 (有時候檔名可能不完全一致)
            logger.warning(f"⚠️ 找不到檔案: {csv_path}，跳過此圖表")
            return None
        
        df = pd.read_csv(csv_path, encoding='utf-8-sig')
        
        df = df.rename(columns={
            '用戶名稱': '用戶', '用戶': '用戶',
            '立場': '情感標籤', '情感標籤': '情感標籤',
            '總留言次數': 'total_count',
            '對影片留言數': 'root_count',
            '互動對象列表': 'interactions'
        })
        
        df['用戶'] = df['用戶'].fillna('').astype(str).str.strip()
        df['情感標籤'] = df['情感標籤'].fillna('').astype(str).str.strip().str.upper()
        df['total_count'] = pd.to_numeric(df['total_count'], errors='coerce').fillna(1).astype(int)
        df['root_count'] = pd.to_numeric(df['root_count'], errors='coerce').fillna(0).astype(int)
        
        return df[df['用戶'] != '']

    def build_graph(self, df: pd.DataFrame, legislator_name: str, max_nodes=300) -> Tuple[nx.DiGraph, Dict]:
        # ... (維持原有的 build_graph 邏輯，完全不變) ...
        G_temp = nx.Graph()
        valid_users = set(df['用戶'].unique())
        
        for idx, row in df.iterrows():
            interaction_str = row.get('interactions', '')
            if pd.notna(interaction_str) and str(interaction_str).strip():
                try:
                    interactions = json.loads(str(interaction_str))
                    for target, weight in interactions.items():
                        if target in valid_users:
                            G_temp.add_edge(row['用戶'], target, weight=weight)
                except: pass

        scores = {}
        degrees = dict(G_temp.degree(weight='weight'))
        
        for u in valid_users:
            if u == legislator_name: continue
            deg_score = degrees.get(u, 0)
            if deg_score > 0:
                scores[u] = deg_score + 10000 
            else:
                row = df[df['用戶'] == u]
                if not row.empty:
                    scores[u] = row['total_count'].values[0]
        
        sorted_users = sorted(scores.items(), key=lambda x: x[1], reverse=True)
        top_users = [u for u, s in sorted_users[:max_nodes]]
        if legislator_name not in top_users: top_users.append(legislator_name)
        top_users_set = set(top_users)

        G = nx.DiGraph()
        G.add_node(legislator_name, type='legislator')
        node_sentiments = {legislator_name: 'NEUTRAL'}
        
        target_df = df[df['用戶'].isin(top_users_set)]
        
        for idx, row in target_df.iterrows():
            user = row['用戶'] 
            sentiment = row['情感標籤']
            
            if user not in node_sentiments:
                node_sentiments[user] = self.user_sentiments.get(user, sentiment)

            if user != legislator_name:
                G.add_edge(user, legislator_name, weight=0, layout_weight=0.05, edge_type='gravity')

            interaction_str = row.get('interactions', '')
            if pd.notna(interaction_str) and str(interaction_str).strip():
                try:
                    interactions = json.loads(str(interaction_str))
                    for target, weight in interactions.items():
                        if target in top_users_set and target != user:
                            phy_weight = weight ** 1.5 
                            if G.has_edge(user, target):
                                G[user][target]['weight'] += weight
                                G[user][target]['layout_weight'] += phy_weight
                            else:
                                G.add_edge(user, target, weight=weight, layout_weight=phy_weight, edge_type='interaction')
                except: pass
        
        isolates = [n for n in nx.isolates(G.to_undirected()) if n != legislator_name]
        G.remove_nodes_from(isolates)
        
        return G, node_sentiments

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
                plt.close(fig) # 釋放記憶體
        else:
                logger.warning(f"⚠️ {leg_name} 無有效數據繪圖，跳過")
                plt.close(fig)
        
    finally:
        viz.close()

if __name__ == "__main__":
    main()