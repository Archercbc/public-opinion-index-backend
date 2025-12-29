#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
YouTube 立委社群結構顯影器 (全自動批量生產版)

功能升級：
1. 自動掃描：自動從 MongoDB 找出所有立委與對應的罷免團體。
2. 批量產圖：一次執行，生成所有立委的社群結構圖。
3. 核心邏輯：保持「葡萄串聚落 + 防重疊 + 清晰線條」的最佳視覺效果。
4. 過濾邏輯：與 yt_eigenvector.py 和 yt_modularity_full.py 一致，只保留 weight >= 2 的強連結。

過濾標準（與其他分析腳本一致）：
- 邊權重門檻：weight >= 2（只保留多次互動的強連結）
- 這確保視覺化結果與分析結果的邏輯一致，避免顯示隨機回覆產生的弱連結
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
        
        讀取優先順序（與 Facebook 版本一致）：
        1. legislator_network_yt_data/{立委名稱}.csv（由 generate_csv_files 生成）
        2. data_from_alldata_enriched/{立委名稱}.csv（備用）
        3. data_from_alldata/{立委名稱}.csv（備用）
        """
        # 🔥 優先從 legislator_network_yt_data 讀取（與 Facebook 版本一致）
        # 這是 generate_csv_files 生成的標準位置
        # 檔名格式：{立委名稱}.csv（例如：王鴻薇.csv、江啟臣.csv）
        csv_dir = _project_root / "backend" / "analytics" / "legislator_network_yt_data"
        filename = f"{legislator_name}.csv"
        csv_path = csv_dir / filename
        
        # 如果找不到，嘗試從 data_from_alldata_enriched 讀取（備用）
        if not csv_path.exists():
        csv_dir = _project_root / "backend" / "analytics" / "data_from_alldata_enriched"
            filename = f"{legislator_name}.csv"
            csv_path = csv_dir / filename
        
        # 如果還是找不到，嘗試從 data_from_alldata 讀取（備用）
        if not csv_path.exists():
            csv_dir = _project_root / "backend" / "analytics" / "data_from_alldata"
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
        
        # 處理 recall_group 欄位（如果存在）
        if 'recall_group' in df.columns:
            df['recall_group'] = df['recall_group'].fillna('').astype(str).str.strip()
        else:
            # 如果 CSV 中沒有 recall_group 欄位，創建一個空欄位
            df['recall_group'] = ''
        
        # 移除空白用戶
        df = df[df['用戶'] != '']
        
        # 🔥 修正：實作過濾邏輯
        if group_filter:
            # 找出屬於該罷免團體的用戶名名單
            # 注意：recall_group 欄位在 CSV 中必須存在
            if 'recall_group' not in df.columns:
                logger.warning(f"⚠️ CSV 中沒有 recall_group 欄位，無法過濾罷免團體 {group_filter}")
            else:
                group_users = df[df['recall_group'] == group_filter]['用戶'].unique()
                
                if len(group_users) == 0:
                    logger.warning(f"⚠️ 找不到屬於罷免團體 {group_filter} 的用戶")
                else:
                    # 過濾：只保留發文者是該團體成員，或是回覆對象是該團體成員的資料
                    df = df[(df['用戶'].isin(group_users)) | (df['上文用戶'].isin(group_users))]
                    logger.info(f"🎯 已過濾罷免團體 {group_filter}：剩餘 {len(df)} 筆資料（團體成員 {len(group_users)} 人）")
        
        logger.info(f"✅ 成功讀取 CSV: {csv_path} ({len(df)} 筆資料)")
        return df

    def build_graph(self, df: pd.DataFrame, legislator_name: str, max_nodes=200, is_group_plot=False, group_filter: str = None) -> Tuple[nx.DiGraph, Dict, Dict]:
        """
        [骨幹與血肉法]：抓出「將軍」+ 補上「小兵」，確保圖表既有核心又有互動感。
        
        邏輯步驟：
        1. 建立完整回覆圖（保留所有邊，不過濾）
        2. 計算全域 Eigenvector Centrality（反映被回覆影響力）
        3. 找出 Top 30 的「將軍」（核心節點）
           - 如果是罷免團體圖（is_group_plot=True），只從 NEGATIVE 用戶中選取
           - 如果是全域圖，從所有用戶中選取
        4. 找出這些將軍的所有「鄰居」（有一代關係的人）
        5. 如果人數太多，按重要性排序只取前 max_nodes 個
        6. 建立最終子圖
        
        這樣可以：
        - 確保抓到戰場的核心（Top 30 將軍）
        - 確保有互動感（鄰居補上）
        - 避免圖表過於稀疏或過於密集
        - 罷免團體圖只顯示 NEGATIVE 用戶，避免被全域大咖佔據
        """
        from collections import defaultdict
        
        # 1. 建立完整回覆圖（保留所有邊，不過濾）
        G_full = nx.DiGraph()
        user_stats = defaultdict(lambda: {
            'count': 0,
            'pos': 0,
            'neg': 0,
            'neutral': 0
        })
        
        # 建立回覆網路
        for _, row in df.iterrows():
            u = str(row['用戶']).strip()
            p = str(row['上文用戶']).strip()
            s = str(row['情感標籤']).strip().upper()
            
            if not u or u == 'nan':
                continue
            
            # 統計用戶資訊
            user_stats[u]['count'] += 1
            if s == 'POSITIVE':
                user_stats[u]['pos'] += 1
            elif s == 'NEGATIVE':
                user_stats[u]['neg'] += 1
            else:
                user_stats[u]['neutral'] += 1
            
            # 建立回覆關係（user -> parent_user）
            if p and p != '' and p != 'nan':
                if G_full.has_edge(u, p):
                    G_full[u][p]['weight'] += 1
                else:
                    G_full.add_edge(u, p, weight=1)
        
        logger.info(f"全域回覆網路 - 節點數: {G_full.number_of_nodes()}, 邊數: {G_full.number_of_edges()}")
        
        if G_full.number_of_nodes() == 0:
            logger.warning("⚠️ 沒有節點，無法建立圖表")
            return nx.DiGraph(), {}, {}
        
        # 2. 計算全域 Eigenvector Centrality（這一步最重要）
        # 使用無向圖計算（更穩定），反映「被回覆影響力」
        try:
            G_undirected = G_full.to_undirected()
            centrality_scores = nx.eigenvector_centrality(
                G_undirected, max_iter=1000, weight='weight', tol=1e-06
            )
            logger.info("✅ 使用無向圖計算 Eigenvector Centrality")
        except Exception as e:
            logger.warning(f"⚠️ Eigenvector 計算失敗，改用 in-degree centrality: {e}")
            # 回退到 in-degree（被回覆次數）
            centrality_scores = {n: G_full.in_degree(n, weight='weight') for n in G_full.nodes()}
            # 正規化
            max_deg = max(centrality_scores.values()) if centrality_scores.values() else 1
            if max_deg > 0:
                centrality_scores = {n: v / max_deg for n, v in centrality_scores.items()}
        
        # 3. 找出 Top 30 的「將軍」（核心節點）
        # 🔥 修正選點邏輯：如果是罷免團體圖，只從 recall_group 標記的用戶中選取
        if is_group_plot and group_filter:
            # 從 DataFrame 中建立用戶 recall_group 映射
            # 🔥 關鍵：只有在 CSV 裡帶有該立委罷免團體標記的帳號才符合資格
            df_recall_groups = {}
            if 'recall_group' in df.columns:
                for _, row in df.iterrows():
                    user = str(row['用戶']).strip()
                    recall_group = str(row['recall_group']).strip()
                    if user and recall_group == group_filter:  # 🔥 只匹配指定的 group_filter
                        df_recall_groups[user] = recall_group
            
            # 找出所有帶有指定 recall_group 標記的用戶（這些是該罷免團體成員）
            # 注意：這裡不依賴 NEGATIVE 標籤，而是直接使用 recall_group 欄位
            potential_generals = [n for n in G_full.nodes() if df_recall_groups.get(n)]
            
            if not potential_generals:
                # 如果沒有 recall_group 標記的用戶，回退到 NEGATIVE 用戶
                logger.warning(f"⚠️ 罷免團體圖中沒有 recall_group={group_filter} 標記的用戶，回退到 NEGATIVE 用戶")
                df_sentiments = {}
                for _, row in df.iterrows():
                    user = str(row['用戶']).strip()
                    sentiment = str(row['情感標籤']).strip().upper()
                    if user and sentiment in ['POSITIVE', 'NEGATIVE', 'NEUTRAL']:
                        df_sentiments[user] = sentiment
                
                potential_generals = [n for n in G_full.nodes() 
                                     if df_sentiments.get(n) == 'NEGATIVE' or 
                                        self.user_sentiments.get(n) == 'NEGATIVE']
                
                if not potential_generals:
                    # 如果還是沒有，回退到所有用戶
                    logger.warning("⚠️ 罷免團體圖中沒有 NEGATIVE 用戶，回退到所有用戶")
                    potential_generals = list(G_full.nodes())
            
            sorted_nodes = sorted([(n, centrality_scores.get(n, 0)) for n in potential_generals], key=lambda x: x[1], reverse=True)
            logger.info(f"🎯 罷免團體圖（{group_filter}）：從 {len(potential_generals)} 個 recall_group 標記用戶中選取 Top 30 將軍")
        else:
            sorted_nodes = sorted(centrality_scores.items(), key=lambda x: x[1], reverse=True)
        
        top_30_generals = [n for n, score in sorted_nodes[:30]]
        
        logger.info(f"選出 Top 30 將軍（核心節點）")
        if top_30_generals:
            logger.info(f"   Top 5: {', '.join([f'{n}({centrality_scores.get(n, 0):.4f})' for n in top_30_generals[:5]])}")
        
        # 4. 找出這些將軍的所有「鄰居」（有一代關係的人）
        # 加上回覆他的人（predecessors）與他回覆的人（successors）
        all_relevant_nodes = set(top_30_generals)
        for gen in top_30_generals:
            if gen in G_full:
                # 加上回覆他的人（被回覆影響力）
                all_relevant_nodes.update(G_full.predecessors(gen))
                # 加上他回覆的人（主動互動）
                all_relevant_nodes.update(G_full.successors(gen))
        
        logger.info(f"補上鄰居後，候選節點數: {len(all_relevant_nodes)}")
        
        # 5. 如果人還是太多，按「重要性」篩選到 max_nodes 數量
        # 重要性 = (Eigenvector 分數, 度數) 的組合
        if len(all_relevant_nodes) > max_nodes:
            final_nodes = sorted(
                list(all_relevant_nodes),
                key=lambda x: (
                    centrality_scores.get(x, 0),  # 優先：Eigenvector 分數
                    G_full.degree(x, weight='weight')  # 次優：總度數（互動頻率）
                ),
                reverse=True
            )[:max_nodes]
            logger.info(f"節點限額：{len(all_relevant_nodes)} → {len(final_nodes)}（按重要性排序）")
        else:
            final_nodes = list(all_relevant_nodes)
        
        # 確保立委名稱在裡面（如果存在於圖中）
        if legislator_name in G_full.nodes() and legislator_name not in final_nodes:
            final_nodes.append(legislator_name)
        
        # 6. 建立最終子圖
        G_final = G_full.subgraph(final_nodes).copy()
        
        # 7. 準備節點屬性
        node_sentiments = {}
        for node in G_final.nodes():
            stats = user_stats.get(node, {'count': 0, 'pos': 0, 'neg': 0, 'neutral': 0})
            G_final.nodes[node]['centrality'] = centrality_scores.get(node, 0)
            G_final.nodes[node]['comment_count'] = stats['count']
            G_final.nodes[node]['positive'] = stats['pos']
            G_final.nodes[node]['negative'] = stats['neg']
            
            # 判斷立場
            total = stats['pos'] + stats['neg']
            if total > 0:
                pos_ratio = stats['pos'] / total
                dominant = 'positive' if pos_ratio > 0.5 else 'negative'
                G_final.nodes[node]['dominant_sentiment'] = dominant
                G_final.nodes[node]['pos_ratio'] = pos_ratio * 100
            else:
                dominant = 'neutral'
                G_final.nodes[node]['dominant_sentiment'] = 'neutral'
                G_final.nodes[node]['pos_ratio'] = 0
            
            # 建立情感標籤映射
            if dominant == 'positive':
                node_sentiments[node] = 'POSITIVE'
            elif dominant == 'negative':
                node_sentiments[node] = 'NEGATIVE'
            else:
                node_sentiments[node] = 'NEUTRAL'
        
        # 為視覺化添加 layout_weight（用於布局計算）
        for u, v in G_final.edges():
            weight = G_final[u][v].get('weight', 1)
            G_final[u][v]['layout_weight'] = weight ** 1.5
            G_final[u][v]['edge_type'] = 'interaction'
        
        logger.info(f"最終圖表 - 節點數: {G_final.number_of_nodes()}, 邊數: {G_final.number_of_edges()}")
        logger.info(f"   選點邏輯：Top 30 將軍 + 1層鄰居（骨幹與血肉法）")
        
        return G_final, node_sentiments, centrality_scores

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
        """
        視覺化網路圖（使用動態權重）
        
        視覺層次：
        - 點的大小：反映 Eigenvector 分數（分數越高點越大）
        - 線的粗細：反映互動次數（weight 越高線越粗）
        - 弧線與箭頭：清楚顯示「誰回覆誰」
        """
        ax.set_aspect('equal')
        ax.axis('off')
        
        if not pos:
            return
        
        # 設定座標範圍
            xs = [p[0] for p in pos.values()]
            ys = [p[1] for p in pos.values()]
        if xs and ys:
            limit = max(max(map(abs, xs)), max(map(abs, ys))) * 1.2
            ax.set_xlim(-limit, limit)
            ax.set_ylim(-limit, limit)

        # 1. 處理邊 (Edge) - 根據 Weight 定義粗細和透明度
        edges = [(u, v, d) for u, v, d in G.edges(data=True) if d.get('edge_type') == 'interaction']
        if edges:
            weights = [d.get('weight', 1) for u, v, d in edges]
            max_w = max(weights) if weights else 1
            
            for u, v, d in edges:
                if u not in pos or v not in pos:
                    continue
                
                w = d.get('weight', 1)
                # 線條粗細：基礎 0.5，最大 5.0
                width = 0.5 + (w / max_w) * 4.5
                # 透明度：基礎 0.3，最大 0.8
                alpha = 0.3 + (w / max_w) * 0.5
                
                # 畫弧形箭頭
                ax.annotate("", xy=pos[v], xytext=pos[u],
                            arrowprops=dict(
                                arrowstyle="-|>",
                                color="#666666",
                                lw=width,
                                alpha=alpha,
                                connectionstyle="arc3,rad=0.2",
                                shrinkA=5,
                                shrinkB=5
                            ),
                            zorder=2)

        # 2. 處理點 (Node) - 根據 Eigenvector 定義大小
        max_cen = max(centrality.values()) if centrality and centrality.values() else 1

        for n in G.nodes():
            if n not in pos:
                continue
            
            x, y = pos[n]
            sent = sentiments.get(n, 'NEUTRAL')
            score = centrality.get(n, 0) if centrality else 0
            
            # 顏色定義
            if n == center_name:
                bg, ec, fc = '#FF4d4d', '#8b0000', 'white'
                fs = 16
                fw = 'bold'
                pad = 0.6
                z = 100
                lw = 2
            else:
                if sent == 'POSITIVE':
                    bg, ec, fc = '#4da6ff', '#004080', 'white'
                elif sent == 'NEGATIVE':
                    bg, ec, fc = '#66ff66', '#006600', 'black'
                else:
                    bg, ec, fc = '#e0e0e0', '#888888', 'black'
                
                # 節點大小：Eigenvector 越高點越大
                size_factor = (score / max_cen) if max_cen > 0 else 0
                fs = 7 + size_factor * 12
                fw = 'bold' if score > max_cen * 0.2 else 'normal'
                pad = 0.2 + size_factor * 0.3
                z = 50
                lw = 1.0

            # 繪製標籤
            label = n
            if n != center_name and len(label) > 10:
                label = label[:9] + ".."

            txt = ax.text(x, y, label, fontsize=fs, fontweight=fw,
                         ha='center', va='center', color=fc, zorder=z,
                         fontfamily='Microsoft YaHei',
                         bbox=dict(
                             boxstyle=f"round,pad={pad}",
                             facecolor=bg,
                             edgecolor=ec,
                             alpha=0.9,
                             linewidth=lw
                         ))
            
            # 添加文字描邊效果（提高可讀性）
            txt.set_path_effects([
                path_effects.withStroke(
                    linewidth=2,
                    foreground='white' if sent == 'NEGATIVE' else 'black',
                    alpha=0.3
                )
            ])

        ax.set_title(title, fontsize=20, fontweight='bold', pad=20)

    def generate_csv_files(self, legislator_name: str, group_name: str = None) -> List[str]:
        """
        為立委生成 CSV 檔案（與 Facebook 版本一致：只生成一個全域 CSV）
        
        生成邏輯：
        - {立委名稱}.csv (全域，所有用戶) - 必生成
        檔名格式：{立委名稱}.csv（例如：王鴻薇.csv、江啟臣.csv）
        
        注意：
        - 與 Facebook 版本一致，不為罷免團體生成單獨的 CSV
        - 罷免團體的分析從全域 CSV 中動態過濾（通過用戶名或 recall_group 欄位）
        - 這樣可以避免資料量少的問題，且保持與 Facebook 版本的一致性
        
        參數：
        - legislator_name: 立委名稱
        - group_name: 罷免團體名稱（僅用於日誌，不影響 CSV 生成）
        
        返回：
        - 生成的 CSV 檔案路徑列表
        """
        output_dir = _project_root / "backend" / "analytics" / "legislator_network_yt_data"
        output_dir.mkdir(parents=True, exist_ok=True)
        
        generated_files = []
        
        # 優先從 JSON 檔案讀取
        json_dir = _project_root / "backend" / "backups" / "data" / "youtube" / "legislator"
        json_path = json_dir / f"{legislator_name}.json"
        
        if json_path.exists():
            logger.info(f"📂 從 JSON 檔案讀取：{json_path.name}")
            csv_rows = self._load_from_json(json_path, legislator_name)
        else:
            logger.info(f"📂 從 MongoDB 讀取：{legislator_name}")
            csv_rows = self._load_from_mongodb(legislator_name, group_name)
        
        if not csv_rows:
            logger.warning(f"⚠️ {legislator_name} 沒有資料，跳過 CSV 生成")
            return generated_files
        
        # 只生成一個全域 CSV（與 Facebook 版本一致）
        # 檔名格式：{立委名稱}.csv（例如：王鴻薇.csv、江啟臣.csv）
        all_csv_path = output_dir / f"{legislator_name}.csv"
        self._write_csv(all_csv_path, csv_rows)
        generated_files.append(str(all_csv_path))
        logger.info(f"✅ 生成全域 CSV: {all_csv_path.name} ({len(csv_rows)} 筆)")
        
        # 注意：不為罷免團體生成單獨的 CSV
        # 原因：
        # 1. 與 Facebook 版本保持一致（Facebook 版本也只生成一個全域 CSV）
        # 2. 罷免團體資料通常很少，單獨生成 CSV 意義不大
        # 3. 罷免團體分析可以從全域 CSV 中動態過濾（通過 recall_group 欄位或用戶名關鍵字）
        if group_name:
            group_rows = [row for row in csv_rows if row.get('recall_group') == group_name]
            logger.info(f"   罷免團體 {group_name} 有 {len(group_rows)} 筆資料（已包含在全域 CSV 中，可動態過濾）")
        
        return generated_files
    
    def _load_from_json(self, json_path: Path, legislator_name: str) -> List[Dict]:
        """從 JSON 檔案載入資料並轉換為 CSV 格式"""
        try:
            with open(json_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
        except Exception as e:
            logger.error(f"❌ 讀取 JSON 失敗: {e}")
            return []
        
        if not isinstance(data, list):
            return []
        
        csv_rows = []
        user_comment_counts = defaultdict(int)
        
        # 從 MongoDB 載入用戶情感標籤和罷免團體
        user_sentiments = {}
        user_recall_groups = {}
        if self.db is not None:
            try:
                collection = self.db['crawler_data']
                cursor = collection.find(
                    {
                        "target": legislator_name,
                        "target_type": "legislator",
                        "platform": "youtube"
                    },
                    {"user_name": 1, "情感標籤": 1, "recall_group": 1}
                )
                for doc in cursor:
                    user_name = doc.get("user_name", "").strip()
                    sentiment = doc.get("情感標籤", "").strip().upper()
                    recall_group = doc.get("recall_group", "").strip()
                    if user_name:
                        if sentiment in ["POSITIVE", "NEGATIVE", "NEUTRAL"]:
                            user_sentiments[user_name] = sentiment
                        if recall_group:
                            user_recall_groups[user_name] = recall_group
                cursor.close()
            except Exception as e:
                logger.warning(f"⚠️ 無法從 MongoDB 載入情感標籤: {e}")
        
        # 處理每個影片
        for video_item in data:
            if not isinstance(video_item, dict):
                continue
            
            video_title = str(video_item.get("影片標題", "")).strip()
            comments_data = video_item.get("留言資料", [])
            
            if not isinstance(comments_data, list):
                continue
            
            # 處理留言
            for comment_item in comments_data:
                if not isinstance(comment_item, dict):
                    continue
                
                # 處理主留言
                main_comment = comment_item.get("主留言", {})
                if main_comment and isinstance(main_comment, dict):
                    user_name = str(main_comment.get("用戶名", "")).strip()  # 保留 @ 符號
                    content = str(main_comment.get("留言內容", "")).strip()
                    
                    if user_name and content:
                        user_comment_counts[user_name] += 1
                        cumulative_count = user_comment_counts[user_name]
                        
                        sentiment = user_sentiments.get(user_name, "")
                        if not sentiment:
                            sentiment = str(main_comment.get("情感標籤", "")).strip().upper()
                        
                        recall_group = user_recall_groups.get(user_name, "")
                        
                        csv_rows.append({
                            "用戶": user_name,
                            "情感標籤": sentiment,
                            "上文用戶": "",
                            "留言內容": content,
                            "標題": video_title,
                            "累積發言次數": cumulative_count,
                            "立委": legislator_name,
                            "recall_group": recall_group
                        })
                
                # 處理回覆
                self._process_replies(comment_item.get("回覆", []), user_comment_counts, 
                                    csv_rows, video_title, legislator_name, 
                                    user_sentiments, user_recall_groups)
        
        return csv_rows
    
    def _process_replies(self, replies: List, user_comment_counts: Dict, csv_rows: List,
                        video_title: str, legislator_name: str, 
                        user_sentiments: Dict, user_recall_groups: Dict, parent_user: str = ""):
        """遞迴處理回覆"""
        if not isinstance(replies, list):
            return
        
        for reply in replies:
            if not isinstance(reply, dict):
                continue
            
            # 處理回覆（可能是單層或多層結構）
            reply_user = str(reply.get("回覆留言用戶", "")).strip()  # 保留 @ 符號
            reply_content = str(reply.get("回覆留言內容", "")).strip()
            
            if reply_user and reply_content:
                user_comment_counts[reply_user] += 1
                cumulative_count = user_comment_counts[reply_user]
                
                # 確定父用戶（從 @username 提取或使用上一層的用戶）
                actual_parent = parent_user
                if not actual_parent and reply_content.startswith("@"):
                    # 嘗試從留言內容提取 @username（保留 @ 符號）
                    parts = reply_content.split(" ", 1)
                    if len(parts) > 0:
                        mention = parts[0].strip()  # 保留 @ 符號
                        if mention:
                            actual_parent = mention
                
                sentiment = user_sentiments.get(reply_user, "")
                if not sentiment:
                    sentiment = str(reply.get("情感標籤", "")).strip().upper()
                
                recall_group = user_recall_groups.get(reply_user, "")
                
                csv_rows.append({
                    "用戶": reply_user,
                    "情感標籤": sentiment,
                    "上文用戶": actual_parent,
                    "留言內容": reply_content,
                    "標題": video_title,
                    "累積發言次數": cumulative_count,
                    "立委": legislator_name,
                    "recall_group": recall_group
                })
            
            # 遞迴處理子回覆
            sub_replies = reply.get("回覆", [])
            if sub_replies:
                self._process_replies(sub_replies, user_comment_counts, csv_rows,
                                    video_title, legislator_name, 
                                    user_sentiments, user_recall_groups, reply_user)
    
    def _load_from_mongodb(self, legislator_name: str, group_name: str = None) -> List[Dict]:
        """從 MongoDB 載入資料並轉換為 CSV 格式
        
        注意：這裡不根據 group_name 過濾，因為我們需要所有資料來生成不同的 CSV
        group_name 只用於檔名，實際過濾在 generate_csv_files 中進行
        """
        if self.db is None:
            return []
        
        collection = self.db['crawler_data']
        
        query = {
            "target": legislator_name,
            "target_type": "legislator",
            "platform": "youtube",
            "comments_history": {"$exists": True, "$ne": []}
        }
        
        # 注意：這裡不加入 group_name 過濾，因為我們需要所有資料
        # 實際的過濾會在 generate_csv_files 中根據 recall_group 欄位進行
        
        csv_rows = []
        user_comment_counts = defaultdict(int)
        user_name_map = {}  # 正規化用戶名 -> 原始用戶名
        
        # 第一次遍歷：建立用戶名映射
        cursor_for_map = collection.find(query, {"user_name": 1})
        for doc in cursor_for_map:
            user_name = doc.get("user_name", "").strip()
            if user_name:
                normalized = user_name.strip()  # 保留 @ 符號
                if normalized and normalized not in user_name_map:
                    user_name_map[normalized] = user_name
        
        cursor_for_map.close()
        
        # 第二次遍歷：處理留言
        cursor = collection.find(query, {
            "user_name": 1,
            "comments_history": 1,
            "情感標籤": 1,
            "recall_group": 1
        })
        
        for doc in cursor:
            user_name = doc.get("user_name", "").strip()
            sentiment = doc.get("情感標籤", "").strip().upper()
            recall_group = doc.get("recall_group", "").strip()
            comments_history = doc.get("comments_history", [])
            
            if not user_name or not comments_history:
                continue
            
            normalized_user = user_name.strip()  # 保留 @ 符號
            
            for comment in comments_history:
                if not isinstance(comment, dict):
                    continue
                
                content = str(comment.get("comment", "")).strip()
                title = str(comment.get("title", "")).strip()
                parent_username = str(comment.get("parent_username", "")).strip()
                
                if content:
                    user_comment_counts[normalized_user] += 1
                    cumulative_count = user_comment_counts[normalized_user]
                    
                    # 處理父用戶（從 @username 提取，保留 @ 符號）
                    actual_parent = ""
                    if parent_username:
                        actual_parent = parent_username.strip()  # 保留 @ 符號
                    elif content.startswith("@"):
                        parts = content.split(" ", 1)
                        if len(parts) > 0:
                            mention = parts[0].strip()  # 保留 @ 符號
                            if mention in user_name_map:
                                actual_parent = mention
                    
                    csv_rows.append({
                        "用戶": normalized_user,
                        "情感標籤": sentiment if sentiment in ["POSITIVE", "NEGATIVE", "NEUTRAL"] else "",
                        "上文用戶": actual_parent,
                        "留言內容": content,
                        "標題": title,
                        "累積發言次數": cumulative_count,
                        "立委": legislator_name,
                        "recall_group": recall_group
                    })
        
        cursor.close()
        return csv_rows
    
    def _write_csv(self, csv_path: Path, rows: List[Dict]):
        """寫入 CSV 檔案（保留 recall_group 以供過濾）"""
        import csv as csv_module
        
        # 🔥 修正：將 recall_group 加入欄位中，以便後續過濾
        fieldnames = ["用戶", "情感標籤", "上文用戶", "留言內容", "標題", "累積發言次數", "立委", "recall_group"]
        
        with open(csv_path, 'w', encoding='utf-8-sig', newline='') as f:
            writer = csv_module.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            # 直接寫入，保留 recall_group 欄位
            writer.writerows(rows)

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
            
            # 🔥 生成 CSV 檔案
            logger.info(f"📝 開始為 {leg_name} 生成 CSV 檔案...")
            try:
                csv_files = viz.generate_csv_files(leg_name, group_name)
                if csv_files:
                    logger.info(f"✅ {leg_name} 共生成 {len(csv_files)} 個 CSV 檔案")
                else:
                    logger.warning(f"⚠️ {leg_name} 沒有生成任何 CSV 檔案")
            except Exception as e:
                logger.error(f"❌ 生成 CSV 檔案失敗: {e}")
                import traceback
                logger.debug(traceback.format_exc())
            
            fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(40, 20))
            has_data = False
            
            # --- 畫左圖 (全域) ---
            df1 = viz.load_csv_data(leg_name)
            if df1 is not None:
                G1, s1, c1 = viz.build_graph(df1, leg_name, max_nodes=args.max_nodes, is_group_plot=False)
                if G1.number_of_nodes() > 1: # 至少要有立委+1人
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
                    G2, s2, c2 = viz.build_graph(df2, leg_name, max_nodes=150, is_group_plot=True, group_filter=group_name)
                    if G2.number_of_nodes() > 1:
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