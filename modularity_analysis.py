#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
社群媒體 Modularity 分析工具
基於立委罷免數據的社群網路分析與模組化計算

功能：
1. 從備份 JSON 資料載入社群互動數據
2. 建構用戶互動網路圖
3. 計算 Modularity 指標
4. 社群檢測與分析
5. 視覺化結果輸出

作者：AI Assistant
日期：2025-10-14
"""

import json
import pandas as pd
import networkx as nx
import numpy as np
import matplotlib.pyplot as plt
import seaborn as sns
from collections import defaultdict, Counter
from datetime import datetime, timedelta
import re
import jieba
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.cluster import SpectralClustering, KMeans
import warnings
warnings.filterwarnings('ignore')

# MongoDB 連接
from pymongo import MongoClient

# Excel 輸出
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side

# 設置中文字體
plt.rcParams['font.sans-serif'] = ['Microsoft JhengHei', 'SimHei', 'Arial Unicode MS']
plt.rcParams['axes.unicode_minus'] = False

class SocialMediaModularityAnalyzer:
    """社群媒體 Modularity 分析器"""
    
    def __init__(self, data_path: str, target_name: str = "徐巧芯", mongodb_uri: str = "mongodb://localhost:27017/"):
        """
        初始化分析器
        
        Args:
            data_path: 備份 JSON 檔案路徑
            target_name: 目標立委名稱
            mongodb_uri: MongoDB 連接字串
        """
        self.data_path = data_path
        self.target_name = target_name
        self.mongodb_uri = mongodb_uri
        self.raw_data = []
        self.processed_data = []
        self.user_interactions = defaultdict(list)
        self.network_graph = nx.Graph()
        self.modularity_score = 0.0
        self.communities = {}
        self.user_sentiment_cache = {}
        self.users_not_found = 0  # 統計未找到情感標籤的用戶數
        self.users_found = 0  # 統計找到情感標籤的用戶數
        
        # 連接 MongoDB
        self._connect_mongodb()
        
        # 載入資料
        self.load_data()
        
        # 預先載入情感標籤
        self._preload_sentiment_labels()
        
        # 處理原始資料
        self.process_raw_data()
    
    def _connect_mongodb(self):
        """連接 MongoDB 並處理錯誤"""
        try:
            self.mongo_client = MongoClient(self.mongodb_uri, serverSelectionTimeoutMS=5000)
            self.db = self.mongo_client.legislator_recall
            # 測試連接
            self.db.command('ping')
            print("✅ MongoDB 連接成功")
        except Exception as e:
            print(f"⚠️ MongoDB 連接失敗: {e}")
            print("   將使用預設情感標籤 (NEUTRAL)")
            self.mongo_client = None
            self.db = None
        
    def load_data(self):
        """載入備份 JSON 資料"""
        print(f"📊 載入 {self.target_name} 的社群媒體資料...")
        
        try:
            with open(self.data_path, 'r', encoding='utf-8') as f:
                self.raw_data = json.load(f)
            
            print(f"✅ 成功載入 {len(self.raw_data)} 個影片的資料")
            
        except Exception as e:
            print(f"❌ 載入資料失敗: {e}")
            raise
    
    def _preload_sentiment_labels(self):
        """預先載入所有用戶的情感標籤"""
        print("🔄 預先載入情感標籤...")
        
        if  self.db is None:
            print("⚠️ MongoDB 未連接，使用預設情感標籤")
            return
        
        try:
            # 使用聚合查詢提高效率，去重複
            pipeline = [
                {
                    "$match": {
                        "target": self.target_name,
                        "情感標籤": {"$exists": True, "$ne": None}
                    }
                },
                {
                    "$group": {
                        "_id": "$user_name",
                        "sentiment": {"$first": "$情感標籤"}
                    }
                }
            ]
            
            cursor = self.db.crawler_data.aggregate(pipeline)
            
            loaded_count = 0
            for doc in cursor:
                username = doc.get("_id", "")
                sentiment = doc.get("sentiment", "NEUTRAL")
                
                # 標準化情感標籤
                if sentiment in ["POSITIVE", "positive", "正面", "支持"]:
                    sentiment = "POSITIVE"
                elif sentiment in ["NEGATIVE", "negative", "負面", "反對"]:
                    sentiment = "NEGATIVE"
                else:
                    sentiment = "NEUTRAL"
                
                self.user_sentiment_cache[username] = sentiment
                loaded_count += 1
            
            print(f"✅ 預先載入 {loaded_count} 個用戶的情感標籤")
            
        except Exception as e:
            print(f"⚠️ 預先載入情感標籤失敗: {e}")
            print("   將使用預設情感標籤 (NEUTRAL)")
    
    def process_raw_data(self):
        """處理原始資料，提取用戶互動資訊"""
        print("🔄 處理原始資料...")
        
        total_videos = len(self.raw_data)
        processed_videos = 0
        total_comments = 0
        
        for video in self.raw_data:
            video_url = video.get("影片網址", "")
            video_title = video.get("影片標題", "")
            channel_name = video.get("頻道名稱", "")
            
            # 處理留言資料
            comments = video.get("留言資料", [])
            video_comment_count = 0
            
            for comment in comments:
                # 處理主留言
                main_comment = comment.get("主留言", {})
                if main_comment:
                    self._process_comment(
                        main_comment, video_url, video_title, 
                        channel_name, is_reply=False
                    )
                    video_comment_count += 1
                
                # 處理回覆留言
                replies = comment.get("回覆", [])
                for reply in replies:
                    self._process_comment(
                        reply, video_url, video_title, 
                        channel_name, is_reply=True, 
                        parent_user=main_comment.get("用戶名", "")
                    )
                    video_comment_count += 1
            
            total_comments += video_comment_count
            processed_videos += 1
            
            # 進度顯示
            if processed_videos % 50 == 0 or processed_videos == total_videos:
                progress = processed_videos / total_videos * 100
        
    
    def _process_comment(self, comment_data, video_url, video_title, 
                        channel_name, is_reply=False, parent_user=""):
        """處理單一留言資料"""
        
        # 提取基本資訊（處理回覆留言的不同欄位名稱）
        if is_reply:
            username = comment_data.get("回覆留言用戶", "")
            content = comment_data.get("回覆留言內容", "")
            time_str = comment_data.get("回覆留言時間", "")
            likes_str = str(comment_data.get("回覆留言按讚數", "0"))
        else:
            username = comment_data.get("用戶名", "")
            content = comment_data.get("留言內容", "")
            time_str = comment_data.get("留言時間", "")
            likes_str = str(comment_data.get("按讚數", "0"))
        # 處理特殊字符，如 '⁸' 等
        try:
            likes = int(likes_str)
        except ValueError:
            # 如果無法轉換，嘗試提取數字
            import re
            numbers = re.findall(r'\d+', likes_str)
            likes = int(numbers[0]) if numbers else 0
        
        if not username or not content:
            return
        
        # 時間處理
        comment_time = self._parse_time(time_str)
        
        # 從 MongoDB 獲取用戶情感標籤
        sentiment = self._get_user_sentiment_from_mongodb(username)
        
        # 如果找不到情感標籤，設為 NEUTRAL
        if sentiment is None:
            sentiment = "NEUTRAL"
        
        # 建立留言記錄
        comment_record = {
            "username": username,
            "content": content,
            "time": comment_time,
            "likes": likes,
            "video_url": video_url,
            "video_title": video_title,
            "channel_name": channel_name,
            "is_reply": is_reply,
            "parent_user": parent_user,
            "sentiment": sentiment,
            "target_legislator": self.target_name
        }
        
        self.processed_data.append(comment_record)
        
        # 記錄用戶互動（只記錄一次，避免重複計算）
        if is_reply and parent_user:
            # 回覆關係：A 回覆 B，記錄為 A -> B 的邊
            self.user_interactions[username].append({
                "type": "reply_to",
                "target": parent_user,
                "content": content,
                "time": comment_time,
                "weight": 1.0
            })
    
    def _parse_time(self, time_str):
        """解析時間字串"""
        try:
            # 處理 "4 個月前" 格式
            if "個月前" in time_str:
                months = int(re.findall(r'(\d+)', time_str)[0])
                return datetime.now() - timedelta(days=months*30)
            elif "天前" in time_str:
                days = int(re.findall(r'(\d+)', time_str)[0])
                return datetime.now() - timedelta(days=days)
            elif "小時前" in time_str:
                hours = int(re.findall(r'(\d+)', time_str)[0])
                return datetime.now() - timedelta(hours=hours)
            else:
                return datetime.now()
        except:
            return datetime.now()
    
    def _get_user_sentiment_from_mongodb(self, username):
        """從預載入的快取中獲取用戶情感標籤"""
        # 檢查快取
        if username in self.user_sentiment_cache:
            sentiment = self.user_sentiment_cache[username]
            self.users_found += 1
        # 不顯示找到的用戶，減少輸出
            return sentiment
        
        # 如果快取中沒有，直接返回 None 跳過
        self.users_not_found += 1
        # 不顯示未找到的用戶，減少輸出
        return None
    
    def build_pure_user_network(self, min_interactions=1, remove_selfloops=True):
        """
        🎯 建構純用戶網路（只計算回覆關係）
        
        特點：
        - ✅ 最直接，只看用戶互動
        - ✅ Modularity 有明確意義
        - ❌ 資料較稀疏（邊數少）
        
        Args:
            min_interactions: 最小互動次數閾值
            remove_selfloops: 是否移除自迴圈
        """
        print("🕸️ 建構純用戶網路（只計算回覆關係）...")
        
        self.network_graph.clear()
        user_interaction_counts = defaultdict(int)
        edge_weights = defaultdict(float)
        
        # 統計互動
        for user, interactions in self.user_interactions.items():
            for interaction in interactions:
                target = interaction["target"]
                weight = interaction["weight"]
                
                user_interaction_counts[user] += 1
                user_interaction_counts[target] += 1
                
                user_clean = user
                target_clean = target
                
                edge_key = tuple(sorted([user_clean, target_clean]))
                edge_weights[edge_key] += weight
        
        # 過濾低互動用戶
        active_users = {user for user, count in user_interaction_counts.items() 
                       if count >= min_interactions}
        
        print(f"📊 活躍用戶數量: {len(active_users)}")
        
        # 建構圖
        for user in active_users:
            self.network_graph.add_node(user, node_type="user")
        
        # 添加用戶間的回覆關係邊
        edges_added = 0
        for (user1, user2), weight in edge_weights.items():
            if user1 in active_users and user2 in active_users:
                self.network_graph.add_edge(user1, user2, weight=weight, edge_type="reply")
                edges_added += 1
        
        # 添加用戶與立委的邊（基於用戶留言數量）
        legislator_name = self.target_name
        self.network_graph.add_node(legislator_name, node_type="legislator")
        
        user_comment_counts = defaultdict(int)
        for comment in self.processed_data:
            if comment["username"] in active_users:
                user_comment_counts[comment["username"]] += 1
        
        legislator_edges_added = 0
        for user, comment_count in user_comment_counts.items():
            if user in active_users:
                self.network_graph.add_edge(user, legislator_name, 
                                          weight=comment_count, edge_type="discussion")
                legislator_edges_added += 1
        
        # 移除自迴圈
        if remove_selfloops:
            selfloops = list(nx.selfloop_edges(self.network_graph))
            self.network_graph.remove_edges_from(selfloops)
            if selfloops:
                print(f"🔧 移除 {len(selfloops)} 個自迴圈")
        
        print(f"✅ 純用戶網路建構完成: {self.network_graph.number_of_nodes()} 節點, "
              f"{self.network_graph.number_of_edges()} 邊")
        print(f"📊 網路統計: {self.network_graph.number_of_nodes()} 節點, "
              f"{self.network_graph.number_of_edges()} 邊, "
              f"平均權重 {sum(d['weight'] for u, v, d in self.network_graph.edges(data=True))/self.network_graph.number_of_edges():.2f}")
        
        self._debug_network_structure()
        return self.network_graph
    
    def build_network_graph(self, interaction_types=None, min_interactions=1):
        """
        建構社群網路圖
        
        Args:
            interaction_types: 互動類型列表，None 表示包含所有類型
            min_interactions: 最小互動次數閾值
        """
        print("🕸️ 建構社群網路圖...")
        
        # 清空現有圖
        self.network_graph.clear()
        
        # 添加立委節點（基於檔案名稱）
        legislator_name = self.target_name
        self.network_graph.add_node(legislator_name, node_type="legislator")
        print(f"📌 添加立委節點: {legislator_name}")
        
        # 統計用戶互動
        user_interaction_counts = defaultdict(int)
        edge_weights = defaultdict(float)
        
        for user, interactions in self.user_interactions.items():
            for interaction in interactions:
                if interaction_types and interaction["type"] not in interaction_types:
                    continue
                
                target = interaction["target"]
                weight = interaction["weight"]
                
                # 🔧 修復 1：統計雙方的互動次數
                user_interaction_counts[user] += 1
                user_interaction_counts[target] += 1  # ⬅️ 新增：統計被回覆者
                
                # 🔧 修復 2：保持用戶名格式一致（保留 @ 以對應 MongoDB）
                user_clean = user
                target_clean = target
                
                # 累積邊權重
                edge_key = tuple(sorted([user_clean, target_clean]))
                edge_weights[edge_key] += weight
        
        # 過濾低互動用戶
        active_users = {user for user, count in user_interaction_counts.items() 
                       if count >= min_interactions}
        
        print(f"📊 活躍用戶數量: {len(active_users)}")
        print(f"📈 情感標籤統計: 找到 {self.users_found} 個用戶, 跳過 {self.users_not_found} 個用戶")
        print(f"🔗 邊權重統計: {len(edge_weights)} 個邊對")
        
        # 顯示前10個邊權重
        if edge_weights:
            top_edges = sorted(edge_weights.items(), key=lambda x: x[1], reverse=True)[:10]
            print(f"📊 前10大邊權重:")
            for (u, v), weight in top_edges:
                print(f"  {u} - {v}: {weight}")
        else:
            print("⚠️ 沒有找到任何邊權重")
        
        # 🔧 修復 3：添加節點時保持用戶名格式（保留 @ 以對應 MongoDB）
        for user in active_users:
            user_clean = user
            self.network_graph.add_node(user_clean, node_type="user")
        
        # 添加用戶間的回覆關係邊
        edges_added = 0
        for (user1, user2), weight in edge_weights.items():
            if user1 in active_users and user2 in active_users:
                self.network_graph.add_edge(user1, user2, weight=weight, edge_type="reply")
                edges_added += 1
        
        # 添加用戶與立委的關係邊
        user_legislator_edges = 0
        for user in active_users:
            user_clean = user
            # 計算用戶對該立委的參與度
            user_comments = [c for c in self.processed_data if c['username'] == user]
            participation_weight = len(user_comments)  # 留言數量作為參與度
            
            if participation_weight > 0:
                self.network_graph.add_edge(
                    user_clean, 
                    legislator_name, 
                    weight=participation_weight, 
                    edge_type="discussion"
                )
                user_legislator_edges += 1
        
        print(f"✅ 網路圖建構完成: {self.network_graph.number_of_nodes()} 個節點, {self.network_graph.number_of_edges()} 條邊")
        print(f"📊 成功添加 {edges_added} 條用戶間回覆邊")
        print(f"📊 成功添加 {user_legislator_edges} 條用戶-立委討論邊")
        
        # 🔧 修復 4：如果還是沒有邊，輸出調試信息
        if self.network_graph.number_of_edges() == 0:
            print("\n⚠️ 警告：網路圖中沒有邊！")
            print("🔍 調試信息：")
            print(f"  - edge_weights 中的邊數: {len(edge_weights)}")
            print(f"  - active_users 中的用戶數: {len(active_users)}")
            
            # 檢查前5個邊是否在 active_users 中
            if edge_weights:
                print("  - 檢查前5個邊的用戶是否在 active_users 中：")
                for (u, v), w in list(edge_weights.items())[:5]:
                    u_in = u in active_users
                    v_in = v in active_users
                    print(f"    {u} (in: {u_in}) - {v} (in: {v_in}): {w}")
        
        # 診斷網路結構
        self._debug_network_structure()
    def _debug_network_structure(self):
        """簡化的網路結構診斷"""
        G = self.network_graph
        total_edges = G.number_of_edges()
        total_weight = sum(d.get('weight', 1.0) for _, _, d in G.edges(data=True))
        
        print(f"📊 網路統計: {G.number_of_nodes()} 節點, {total_edges} 邊, "
              f"平均權重 {total_weight/total_edges:.2f}" if total_edges > 0 else "無邊")
    
    def calculate_modularity(self, communities=None, method="sentiment"):
        """
        計算 Modularity 指標
        
        使用 Newman & Girvan (2004) 的公式：
        Q = (1/2m) * Σ[Aij - (ki*kj/2m)] * δ(ci, cj)
        
        Args:
            communities: 社群劃分，None 表示使用自動檢測
            method: 社群劃分方法 ("sentiment" 或 "louvain")
        """
        print("📈 計算 Modularity 指標...")
        
        if communities is None:
            # 預設使用情感標籤進行社群檢測
            print("🔍 使用情感標籤進行社群劃分...")
            communities = self._simple_community_detection()
        
        self.communities = communities
        
        # 將社群劃分轉換為 NetworkX 需要的格式
        community_sets = defaultdict(set)
        for node, community_id in communities.items():
            community_sets[community_id].add(node)
        
        community_list = list(community_sets.values())
        
        # 檢查是否有邊
        if self.network_graph.number_of_edges() == 0:
            print("⚠️ 網路圖沒有邊，無法計算 Modularity")
            self.modularity_score = 0.0
            return self.modularity_score
        
        # 使用 NetworkX 的 modularity 計算
        self.modularity_score = nx.community.modularity(
            self.network_graph, 
            community_list
        )
        
        # 手動驗證計算（基於 Newman & Girvan 公式）
        manual_score = self._calculate_modularity_manual(communities)
        
        print(f"✅ Modularity 分數 (NetworkX): {self.modularity_score:.4f}")
        print(f"✅ Modularity 分數 (手動計算): {manual_score:.4f}")
        
        # 使用 Numpy 版本驗證
        numpy_score = self.modularity_numpy(self.network_graph, communities)
        print(f"✅ Modularity 分數 (Numpy): {numpy_score:.4f}")
        
        # 比較不同社群劃分的 Modularity
        self._compare_community_methods(communities)
        
        # 顯示基於情感標籤的社群統計
        self._show_sentiment_community_stats(communities)
        
        return self.modularity_score
    
    def _calculate_modularity_manual(self, communities):
        """
        手動計算 Modularity 指標
        
        基於 Newman & Girvan (2004) 公式：
        Q = (1/2m) * Σ[Aij - (ki*kj/2m)] * δ(ci, cj)
        """
        # 獲取圖的基本資訊
        nodes = list(self.network_graph.nodes())
        edges = list(self.network_graph.edges(data=True))
        
        # 計算總邊權重 m（NetworkX 的定義：所有邊權重的總和）
        m = sum(edge[2].get('weight', 1) for edge in edges)
        
        if m == 0:
            return 0.0
        
        # 計算每個節點的度數
        degrees = dict(self.network_graph.degree(weight='weight'))
        
        # 計算 Modularity
        Q = 0.0
        
        # 遍歷所有節點對（包括 i=j）
        for i, node_i in enumerate(nodes):
            for j, node_j in enumerate(nodes):
                # δ(ci, cj) - 只計算同一社群內的節點對
                if communities.get(node_i) == communities.get(node_j):
                    # Aij: 節點 i 和 j 之間的邊權重
                    if self.network_graph.has_edge(node_i, node_j):
                        Aij = self.network_graph[node_i][node_j].get('weight', 1)
                    else:
                        Aij = 0
                    
                    # ki, kj: 節點 i 和 j 的度數
                    ki = degrees.get(node_i, 0)
                    kj = degrees.get(node_j, 0)
                    
                    # Newman-Girvan 公式
                    Q += (Aij - (ki * kj) / (2 * m))
        
        # 乘以 1/(2m)
        Q = Q / (2 * m)
        
        return Q
    
    def _compare_community_methods(self, current_communities):
        """比較不同社群劃分方法的 Modularity 分數"""
        print("\n🔬 比較不同社群劃分方法：")
        
        try:
            # 1) Louvain 自動社群劃分
            import community as community_louvain
            louvain_communities = community_louvain.best_partition(self.network_graph)
            q_louvain = self.modularity_numpy(self.network_graph, louvain_communities)
            print(f"  - Louvain 自動劃分: Q = {q_louvain:.4f}")
            
            # 2) 情感標籤劃分（當前使用的方法）
            q_sentiment = self.modularity_numpy(self.network_graph, current_communities)
            print(f"  - 情感標籤劃分: Q = {q_sentiment:.4f}")
            
            # 3) 隨機劃分（作為對照）
            import random
            community_names = ['支持罷免', '反對罷免', '中性']
            random_communities = {node: random.choice(community_names) for node in self.network_graph.nodes()}
            q_random = self.modularity_numpy(self.network_graph, random_communities)
            print(f"  - 隨機劃分: Q = {q_random:.4f}")
            
            # 4) 單一社群（所有節點在同一社群）
            single_community = {node: '支持罷免' for node in self.network_graph.nodes()}
            q_single = self.modularity_numpy(self.network_graph, single_community)
            print(f"  - 單一社群: Q = {q_single:.4f}")
            
            print(f"\n📊 結果分析：")
            if q_sentiment > q_louvain + 0.1:
                print(f"  ⚠️ 情感標籤劃分的 Q 明顯高於 Louvain，可能存在問題")
            if q_sentiment > 0.8:
                print(f"  ⚠️ Q > 0.8 在真實資料中極不尋常，建議檢查邊權重或社群劃分邏輯")
            if q_random > 0.1:
                print(f"  ⚠️ 隨機劃分的 Q 過高，可能網路結構本身有問題")
                
        except ImportError:
            print("  ⚠️ 需要安裝 python-louvain: pip install python-louvain")
        except Exception as e:
            print(f"  ❌ 比較過程出錯: {e}")
    
    def modularity_numpy(self, G, partition):
        """使用 Numpy 的明確 Modularity 計算（避免歧義）"""
        import numpy as np
        
        nodes = list(G.nodes())
        n = len(nodes)
        idx = {node:i for i,node in enumerate(nodes)}
        
        # 建立鄰接矩陣
        A = nx.to_numpy_array(G, nodelist=nodes, weight='weight')
        k = A.sum(axis=1)  # 度數
        m = A.sum() / 2.0  # 總邊權重的一半（無向圖）
        
        # 社群標籤
        labels = [partition[node] for node in nodes]
        
        Q = 0.0
        for i in range(n):
            for j in range(n):
                if labels[i] == labels[j]:
                    Q += A[i, j] - (k[i] * k[j]) / (2.0 * m)
        Q = Q / (2.0 * m)
        return Q
    
    def test_unweighted_vs_weighted(self):
        """測試無權重 vs 有權重圖的 Modularity 差異"""
        print("\n🧪 測試無權重 vs 有權重圖的 Modularity：")
        
        # 建立無權重版本
        G_unweighted = self.network_graph.copy()
        for u, v, d in G_unweighted.edges(data=True):
            d['weight'] = 1.0
        
        # 使用情感標籤劃分
        communities = self._simple_community_detection()
        
        # 計算有權重版本的 Q
        q_weighted = self.modularity_numpy(self.network_graph, communities)
        
        # 計算無權重版本的 Q
        q_unweighted = self.modularity_numpy(G_unweighted, communities)
        
        print(f"  - 有權重圖 Q: {q_weighted:.4f}")
        print(f"  - 無權重圖 Q: {q_unweighted:.4f}")
        print(f"  - 差異: {q_weighted - q_unweighted:.4f}")
        
        if abs(q_weighted - q_unweighted) > 0.1:
            print("  ⚠️ 權重對 Q 值影響很大，可能存在邊權重異常")
        else:
            print("  ✅ 權重對 Q 值影響正常")
    
    def test_manual_vs_networkx(self, test_graph=None):
        """測試手動與 NetworkX modularity 是否一致"""
        print("🧪 測試手動與 NetworkX modularity 計算一致性...")
        
        # 使用 Karate Club 圖進行測試
        import networkx as nx
        if test_graph is None:
            G = nx.karate_club_graph()
            # 為 Karate Club 圖添加權重屬性
            for u, v in G.edges():
                G[u][v]['weight'] = 1.0
        else:
            G = test_graph
        
        # 使用 Louvain 演算法找社群
        try:
            import community as community_louvain
            communities = community_louvain.best_partition(G)
            
            # 轉換為 NetworkX 格式
            community_sets = defaultdict(set)
            for node, community_id in communities.items():
                community_sets[community_id].add(node)
            community_list = list(community_sets.values())
            
            # NetworkX 計算
            nx_q = nx.community.modularity(G, community_list)
            
            # 手動計算（需要臨時設定 network_graph）
            original_graph = getattr(self, 'network_graph', None)
            self.network_graph = G
            manual_q = self._calculate_modularity_manual(communities)
            if original_graph is not None:
                self.network_graph = original_graph
            
            print(f"NetworkX Q = {nx_q:.6f}")
            print(f"手動計算 Q = {manual_q:.6f}")
            print(f"誤差 = {abs(nx_q - manual_q):.8f}")
            
            if abs(nx_q - manual_q) < 0.001:
                print("✅ 計算結果一致！")
            else:
                print("❌ 計算結果不一致，需要檢查公式")
                
        except ImportError:
            print("⚠️ 需要安裝 python-louvain: pip install python-louvain")
    
    
    def _simple_community_detection(self):
        """基於情感標籤的社群檢測方法"""
        communities = {}
        
        # 基於情感標籤劃分社群
        for node in self.network_graph.nodes():
            # 檢查是否為立委節點
            if node == self.target_name:
                communities[node] = '立委'  # 立委節點單獨分類
                continue
                
            # 從處理過的資料中獲取情感標籤
            user_comments = [c for c in self.processed_data if c['username'] == node]
            if user_comments:
                sentiment = user_comments[0].get('sentiment', 'NEUTRAL')
                
                # 社群劃分：直接使用有意義的名稱
                if sentiment == 'POSITIVE':
                    communities[node] = '支持罷免'
                elif sentiment == 'NEGATIVE':
                    communities[node] = '反對罷免'
                else:
                    communities[node] = '中性'
            else:
                communities[node] = '中性'  # 默認為中性
        
        return communities
    
    def build_network_graph_original(self, interaction_types=None, min_interactions=1):
        """
        原始版本的網路圖建構（只計算用戶間回覆關係）
        
        Args:
            interaction_types: 互動類型列表，None 表示包含所有類型
            min_interactions: 最小互動次數閾值
        """
        print("🕸️ 建構原始版本社群網路圖（只計算用戶間回覆關係）...")
        
        # 清空現有圖
        self.network_graph.clear()
        
        # 統計用戶互動
        user_interaction_counts = defaultdict(int)
        edge_weights = defaultdict(float)
        
        for user, interactions in self.user_interactions.items():
            for interaction in interactions:
                if interaction_types and interaction["type"] not in interaction_types:
                    continue
                
                target = interaction["target"]
                weight = interaction["weight"]
                
                # 統計互動次數（用於過濾活躍用戶）
                user_interaction_counts[user] += 1
                
                # 確保用戶名格式一致（保留 @ 以對應 MongoDB）
                user_clean = user
                target_clean = target
                
                # 累積邊權重
                edge_key = tuple(sorted([user_clean, target_clean]))
                edge_weights[edge_key] += weight
        
        # 過濾低互動用戶
        active_users = {user for user, count in user_interaction_counts.items() 
                       if count >= min_interactions}
        
        print(f"📊 活躍用戶數量: {len(active_users)}")
        print(f"📈 情感標籤統計: 找到 {self.users_found} 個用戶, 跳過 {self.users_not_found} 個用戶")
        print(f"🔗 邊權重統計: {len(edge_weights)} 個邊對")
        
        # 顯示前10個邊權重
        if edge_weights:
            top_edges = sorted(edge_weights.items(), key=lambda x: x[1], reverse=True)[:10]
            print(f"📊 前10大邊權重:")
            for (u, v), weight in top_edges:
                print(f"  {u} - {v}: {weight}")
        else:
            print("⚠️ 沒有找到任何邊權重")
        
        # 添加用戶節點
        for user in active_users:
            self.network_graph.add_node(user, node_type="user")
        
        # 添加用戶間的回覆關係邊
        edges_added = 0
        for (user1, user2), weight in edge_weights.items():
            if user1 in active_users and user2 in active_users:
                self.network_graph.add_edge(user1, user2, weight=weight, edge_type="reply")
                edges_added += 1
        
        print(f"✅ 原始版本網路圖建構完成: {self.network_graph.number_of_nodes()} 個節點, {self.network_graph.number_of_edges()} 條邊")
        print(f"📊 成功添加 {edges_added} 條用戶間回覆邊")
        
        # 診斷網路結構
        self._debug_network_structure()
    
    def _show_sentiment_community_stats(self, communities):
        """簡化的社群統計"""
        # 社群大小
        community_sizes = Counter(communities.values())
        print(f"📊 社群統計: {len(community_sizes)} 個社群")
        for comm_id, size in community_sizes.most_common(3):
            print(f"  {comm_id}: {size} 人")
    
    def analyze_louvain_quality(self):
        """分析 Louvain 社群檢測品質"""
        print("🔬 分析 Louvain 社群檢測品質...")
        
        try:
            import community as community_louvain
        except ImportError:
            print("❌ 需要安裝 python-louvain: pip install python-louvain")
            return None
        
        # 移除自迴圈
        G = self.network_graph.copy()
        selfloops = list(nx.selfloop_edges(G))
        if selfloops:
            G.remove_edges_from(selfloops)
            print(f"🔧 移除 {len(selfloops)} 個自迴圈")
        
        # 運行 Louvain
        louvain_communities = community_louvain.best_partition(G)
        
        # 計算 Q 值
        community_sets = defaultdict(set)
        for node, comm_id in louvain_communities.items():
            community_sets[comm_id].add(node)
        community_list = list(community_sets.values())
        
        q_louvain = nx.community.modularity(G, community_list)
        
        # 社群統計
        sizes = Counter(louvain_communities.values())
        print(f"📊 Louvain 結果:")
        print(f"  - Q 值: {q_louvain:.4f}")
        print(f"  - 社群數量: {len(sizes)}")
        print(f"  - 平均社群大小: {np.mean(list(sizes.values())):.1f}")
        
        return {
            'q_louvain': q_louvain,
            'num_communities': len(sizes),
            'community_sizes': dict(sizes.most_common(10)),
            'louvain_communities': louvain_communities
        }
    
    def analyze_communities(self):
        """分析社群特徵"""
        if not self.communities:
            print("⚠️ 請先計算 Modularity")
            return
        
        print("🔍 分析社群特徵...")
        
        # 統計社群大小
        community_sizes = Counter(self.communities.values())
        print(f"📊 社群數量: {len(community_sizes)}")
        print(f"📊 社群大小分布: {dict(community_sizes.most_common(10))}")
        
        # 分析每個社群的特徵
        community_features = {}
        
        for community_id in set(self.communities.values()):
            community_users = [user for user, cid in self.communities.items() 
                             if cid == community_id]
            
            # 分析社群內用戶的留言特徵
            community_comments = [comment for comment in self.processed_data 
                                if comment["username"] in community_users]
            
            if not community_comments:
                continue
            
            # 統計特徵
            features = {
                "size": len(community_users),
                "total_comments": len(community_comments),
                "avg_likes": np.mean([c["likes"] for c in community_comments]),
                "sentiment_dist": Counter([c["sentiment"] for c in community_comments]),
                "top_users": Counter([c["username"] for c in community_comments]).most_common(5)
            }
            
            community_features[community_id] = features
        
        return community_features
    
    def analyze_community_details(self):
        """詳細分析社群特徵"""
        print("🔍 詳細分析社群特徵...")
        
        if not self.communities:
            print("⚠️ 請先計算 Modularity")
            return {}
        
        # 統計社群大小
        community_sizes = Counter(self.communities.values())
        
        print(f"📊 社群統計:")
        print(f"  - 總社群數: {len(community_sizes)}")
        print(f"  - 最大社群: {max(community_sizes.values())} 人")
        print(f"  - 最小社群: {min(community_sizes.values())} 人")
        print(f"  - 平均社群大小: {np.mean(list(community_sizes.values())):.1f} 人")
        
        # 分析前10大社群
        top_communities = community_sizes.most_common(10)
        print(f"\n📈 前10大社群:")
        for i, (community_id, size) in enumerate(top_communities, 1):
            print(f"  {i:2d}. {community_id}: {size} 人")
        
        # 分析各社群的情感分布
        community_sentiment_analysis = {}
        
        for community_id in set(self.communities.values()):
            community_users = [user for user, cid in self.communities.items() 
                             if cid == community_id]
            
            # 分析社群內用戶的留言特徵
            community_comments = [comment for comment in self.processed_data 
                                if comment["username"] in community_users]
            
            if not community_comments:
                continue
            
            # 統計特徵
            sentiment_dist = Counter([c["sentiment"] for c in community_comments])
            total_comments = len(community_comments)
            avg_likes = np.mean([c["likes"] for c in community_comments])
            
            community_sentiment_analysis[community_id] = {
                "size": len(community_users),
                "total_comments": total_comments,
                "avg_likes": avg_likes,
                "sentiment_dist": dict(sentiment_dist),
                "sentiment_ratio": {
                    "POSITIVE": sentiment_dist.get("POSITIVE", 0) / total_comments,
                    "NEGATIVE": sentiment_dist.get("NEGATIVE", 0) / total_comments,
                    "NEUTRAL": sentiment_dist.get("NEUTRAL", 0) / total_comments
                }
            }
        
        # 顯示情感分析結果
        print(f"\n💭 社群情感分析 (前5大社群):")
        for i, (community_id, size) in enumerate(top_communities[:5], 1):
            if community_id in community_sentiment_analysis:
                analysis = community_sentiment_analysis[community_id]
                print(f"  {community_id} ({size}人):")
                print(f"    總留言: {analysis['total_comments']}")
                print(f"    平均按讚: {analysis['avg_likes']:.1f}")
                print(f"    情感分布: POSITIVE={analysis['sentiment_ratio']['POSITIVE']:.2f}, "
                      f"NEGATIVE={analysis['sentiment_ratio']['NEGATIVE']:.2f}, "
                      f"NEUTRAL={analysis['sentiment_ratio']['NEUTRAL']:.2f}")
        
        return community_sentiment_analysis
    
    def manual_modularity_verification(self):
        """手動驗證 Modularity 計算"""
        print("🔍 手動驗證 Modularity 計算...")
        
        if not self.communities:
            print("⚠️ 請先計算 Modularity")
            return None
        
        # 獲取圖的基本資訊
        nodes = list(self.network_graph.nodes())
        edges = list(self.network_graph.edges(data=True))
        
        # 計算總邊權重 m
        m = sum(edge[2].get('weight', 1) for edge in edges)
        
        if m == 0:
            print("⚠️ 圖中沒有邊")
            return None
        
        print(f"📊 基本參數:")
        print(f"  節點數: {len(nodes)}")
        print(f"  邊數: {len(edges)}")
        print(f"  總邊權重 m: {m}")
        print(f"  2m: {2*m}")
        
        # 計算每個節點的度數
        degrees = dict(self.network_graph.degree(weight='weight'))
        
        # 統計社群
        community_sizes = Counter(self.communities.values())
        print(f"  社群數: {len(community_sizes)}")
        print(f"  社群大小分布: {dict(community_sizes.most_common(5))}")
        
        # 手動計算 Modularity
        Q = 0.0
        detailed_calculations = []
        
        print(f"\n📈 詳細計算過程:")
        print(f"{'節點對':<20} {'Aij':<5} {'ki':<5} {'kj':<5} {'期望邊數':<10} {'貢獻':<10}")
        print("-" * 70)
        
        # 遍歷所有節點對（包括 i=j）
        for i, node_i in enumerate(nodes):
            for j, node_j in enumerate(nodes):
                # 檢查是否在同一社群
                if self.communities.get(node_i) == self.communities.get(node_j):
                    # Aij: 節點 i 和 j 之間的邊權重
                    if self.network_graph.has_edge(node_i, node_j):
                        Aij = self.network_graph[node_i][node_j].get('weight', 1)
                    else:
                        Aij = 0
                    
                    # ki, kj: 節點 i 和 j 的度數
                    ki = degrees.get(node_i, 0)
                    kj = degrees.get(node_j, 0)
                    
                    # 計算期望邊數
                    expected_edges = (ki * kj) / (2 * m)
                    
                    # 計算貢獻
                    contribution = Aij - expected_edges
                    Q += contribution
                    
                    # 記錄詳細計算（只記錄前20個）
                    if len(detailed_calculations) < 20:
                        detailed_calculations.append({
                            'node_pair': f"{node_i}-{node_j}",
                            'Aij': Aij,
                            'ki': ki,
                            'kj': kj,
                            'expected_edges': expected_edges,
                            'contribution': contribution,
                            'community': self.communities.get(node_i)
                        })
                        
                        print(f"{node_i}-{node_j:<15} {Aij:<5} {ki:<5} {kj:<5} {expected_edges:<10.3f} {contribution:<10.3f}")
        
        # 最終 Modularity
        Q = Q / (2 * m)
        
        print(f"\n📊 計算結果:")
        print(f"  總貢獻: {Q * (2 * m):.6f}")
        print(f"  Modularity Q = {Q:.6f}")
        print(f"  NetworkX 結果: {self.modularity_score:.6f}")
        print(f"  差異: {abs(Q - self.modularity_score):.6f}")
        
        return {
            'manual_Q': Q,
            'networkx_Q': self.modularity_score,
            'difference': abs(Q - self.modularity_score),
            'detailed_calculations': detailed_calculations,
            'parameters': {
                'nodes': len(nodes),
                'edges': len(edges),
                'total_weight': m,
                'communities': len(community_sizes)
            }
        }
    
    def export_excel_report(self, output_path="modularity_analysis_report.xlsx"):
        """匯出 Excel 分析報告"""
        print(f"📊 匯出 Excel 分析報告: {output_path}")
        
        # 創建 Excel 工作簿
        wb = openpyxl.Workbook()
        
        # 移除預設工作表
        wb.remove(wb.active)
        
        # 1. 摘要頁面
        self._create_summary_sheet(wb)
        
        # 2. 社群詳細資訊
        self._create_communities_sheet(wb)
        
        # 3. 手動計算驗證
        self._create_verification_sheet(wb)
        
        # 4. 網路統計
        self._create_network_stats_sheet(wb)
        
        # 5. 用戶互動記錄
        self._create_interactions_sheet(wb)
        
        # 保存檔案
        wb.save(output_path)
        print(f"✅ Excel 報告已保存: {output_path}")
        
        return output_path
    
    def _create_summary_sheet(self, wb):
        """創建摘要頁面"""
        ws = wb.create_sheet("分析摘要", 0)
        
        # 標題
        ws['A1'] = f"{self.target_name} Modularity 分析報告"
        ws['A1'].font = Font(size=16, bold=True)
        ws.merge_cells('A1:F1')
        
        # 基本資訊
        ws['A3'] = "基本資訊"
        ws['A3'].font = Font(size=14, bold=True)
        
        basic_info = [
            ("目標立委", self.target_name),
            ("分析時間", datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            ("Modularity 分數", f"{self.modularity_score:.6f}"),
            ("節點數", self.network_graph.number_of_nodes()),
            ("邊數", self.network_graph.number_of_edges()),
            ("社群數", len(set(self.communities.values())) if self.communities else 0),
            ("總留言數", len(self.processed_data))
        ]
        
        for i, (label, value) in enumerate(basic_info, 4):
            ws[f'A{i}'] = label
            ws[f'B{i}'] = value
            ws[f'A{i}'].font = Font(bold=True)
        
        # Modularity 分數解釋
        ws['A12'] = "Modularity 分數解釋"
        ws['A12'].font = Font(size=14, bold=True)
        
        explanations = [
            ("Q > 0.7", "極強社群結構（回音室效應）"),
            ("0.5 < Q ≤ 0.7", "強社群結構"),
            ("0.3 < Q ≤ 0.5", "中等社群結構"),
            ("0.1 < Q ≤ 0.3", "弱社群結構"),
            ("Q ≤ 0.1", "幾乎無社群結構"),
            ("Q < 0", "反社群結構（比隨機更差）")
        ]
        
        for i, (range_text, explanation) in enumerate(explanations, 13):
            ws[f'A{i}'] = range_text
            ws[f'B{i}'] = explanation
            if range_text.startswith("Q > 0.7") and self.modularity_score > 0.7:
                ws[f'A{i}'].fill = PatternFill(start_color="FFE6E6", end_color="FFE6E6", fill_type="solid")
                ws[f'B{i}'].fill = PatternFill(start_color="FFE6E6", end_color="FFE6E6", fill_type="solid")
    
    def _create_communities_sheet(self, wb):
        """創建社群詳細資訊頁面"""
        ws = wb.create_sheet("社群詳細資訊")
        
        # 標題
        ws['A1'] = "社群詳細資訊"
        ws['A1'].font = Font(size=14, bold=True)
        
        # 表頭
        headers = ["社群ID", "用戶名", "情感標籤", "度數", "留言數", "平均按讚數"]
        for i, header in enumerate(headers, 1):
            cell = ws.cell(row=2, column=i, value=header)
            cell.font = Font(bold=True)
            cell.fill = PatternFill(start_color="CCCCCC", end_color="CCCCCC", fill_type="solid")
        
        # 數據
        row = 3
        community_stats = defaultdict(lambda: {'users': set(), 'total_comments': 0, 'total_likes': 0})
        
        # 統計每個社群的資訊
        for comment in self.processed_data:
            username = comment['username']
            if username in self.communities:
                community_id = self.communities[username]
                community_stats[community_id]['users'].add(username)
                community_stats[community_id]['total_comments'] += 1
                community_stats[community_id]['total_likes'] += comment['likes']
        
        # 填入數據
        for community_id, stats in community_stats.items():
            for username in stats['users']:
                # 計算用戶統計
                user_comments = [c for c in self.processed_data if c['username'] == username]
                user_likes = [c['likes'] for c in user_comments]
                avg_likes = np.mean(user_likes) if user_likes else 0
                
                # 獲取用戶度數
                degree = self.network_graph.degree(username) if username in self.network_graph else 0
                
                # 獲取情感標籤
                sentiment = user_comments[0]['sentiment'] if user_comments else 'UNKNOWN'
                
                # 填入數據
                ws.cell(row=row, column=1, value=community_id)
                ws.cell(row=row, column=2, value=username)
                ws.cell(row=row, column=3, value=sentiment)
                ws.cell(row=row, column=4, value=degree)
                ws.cell(row=row, column=5, value=len(user_comments))
                ws.cell(row=row, column=6, value=round(avg_likes, 2))
                
                row += 1
        
        # 調整欄寬
        for column in ws.columns:
            max_length = 0
            column_letter = column[0].column_letter
            for cell in column:
                try:
                    if len(str(cell.value)) > max_length:
                        max_length = len(str(cell.value))
                except:
                    pass
            adjusted_width = min(max_length + 2, 50)
            ws.column_dimensions[column_letter].width = adjusted_width
    
    def _create_verification_sheet(self, wb):
        """創建手動計算驗證頁面"""
        ws = wb.create_sheet("手動計算驗證")
        
        # 標題
        ws['A1'] = "Modularity 手動計算驗證"
        ws['A1'].font = Font(size=14, bold=True)
        
        # 執行手動計算
        verification_result = self.manual_modularity_verification()
        
        if verification_result:
            # 基本參數
            ws['A3'] = "基本參數"
            ws['A3'].font = Font(size=12, bold=True)
            
            params = verification_result['parameters']
            param_data = [
                ("節點數", params['nodes']),
                ("邊數", params['edges']),
                ("總邊權重 (m)", params['total_weight']),
                ("2m", params['total_weight'] * 2),
                ("社群數", params['communities'])
            ]
            
            for i, (label, value) in enumerate(param_data, 4):
                ws[f'A{i}'] = label
                ws[f'B{i}'] = value
                ws[f'A{i}'].font = Font(bold=True)
            
            # 計算結果比較
            ws['A10'] = "計算結果比較"
            ws['A10'].font = Font(size=12, bold=True)
            
            ws['A11'] = "手動計算 Q"
            ws['B11'] = verification_result['manual_Q']
            ws['A12'] = "NetworkX Q"
            ws['B12'] = verification_result['networkx_Q']
            ws['A13'] = "差異"
            ws['B13'] = verification_result['difference']
            
            # 詳細計算過程（前20個）
            ws['A15'] = "詳細計算過程（前20個節點對）"
            ws['A15'].font = Font(size=12, bold=True)
            
            headers = ["節點對", "Aij", "ki", "kj", "期望邊數", "貢獻", "社群ID"]
            for i, header in enumerate(headers, 1):
                cell = ws.cell(row=16, column=i, value=header)
                cell.font = Font(bold=True)
                cell.fill = PatternFill(start_color="CCCCCC", end_color="CCCCCC", fill_type="solid")
            
            detailed_calc = verification_result['detailed_calculations'][:20]
            for i, calc in enumerate(detailed_calc, 17):
                ws.cell(row=i, column=1, value=calc['node_pair'])
                ws.cell(row=i, column=2, value=calc['Aij'])
                ws.cell(row=i, column=3, value=calc['ki'])
                ws.cell(row=i, column=4, value=calc['kj'])
                ws.cell(row=i, column=5, value=round(calc['expected_edges'], 6))
                ws.cell(row=i, column=6, value=round(calc['contribution'], 6))
                ws.cell(row=i, column=7, value=calc['community'])
    
    def _create_network_stats_sheet(self, wb):
        """創建網路統計頁面"""
        ws = wb.create_sheet("網路統計")
        
        # 標題
        ws['A1'] = "網路統計資訊"
        ws['A1'].font = Font(size=14, bold=True)
        
        # 基本統計
        ws['A3'] = "基本統計"
        ws['A3'].font = Font(size=12, bold=True)
        
        stats_data = [
            ("節點數", self.network_graph.number_of_nodes()),
            ("邊數", self.network_graph.number_of_edges()),
            ("密度", nx.density(self.network_graph)),
            ("平均度數", np.mean([d for n, d in self.network_graph.degree()])),
            ("最大度數", max([d for n, d in self.network_graph.degree()])),
            ("最小度數", min([d for n, d in self.network_graph.degree()])),
            ("是否連通", nx.is_connected(self.network_graph))
        ]
        
        for i, (label, value) in enumerate(stats_data, 4):
            ws[f'A{i}'] = label
            ws[f'B{i}'] = value
            ws[f'A{i}'].font = Font(bold=True)
        
        # 社群統計
        if self.communities:
            ws['A12'] = "社群統計"
            ws['A12'].font = Font(size=12, bold=True)
            
            community_sizes = Counter(self.communities.values())
            ws['A13'] = "社群大小分布"
            ws['A13'].font = Font(bold=True)
            
            ws['A14'] = "社群ID"
            ws['B14'] = "大小"
            ws['A14'].font = Font(bold=True)
            ws['B14'].font = Font(bold=True)
            
            for i, (community_id, size) in enumerate(community_sizes.most_common(), 15):
                ws.cell(row=i, column=1, value=community_id)
                ws.cell(row=i, column=2, value=size)
    
    def _create_interactions_sheet(self, wb):
        """創建用戶互動記錄頁面"""
        ws = wb.create_sheet("用戶互動記錄")
        
        # 標題
        ws['A1'] = "用戶互動記錄"
        ws['A1'].font = Font(size=14, bold=True)
        
        # 表頭
        headers = ["用戶A", "用戶B", "互動類型", "權重", "社群A", "社群B", "同社群"]
        for i, header in enumerate(headers, 1):
            cell = ws.cell(row=2, column=i, value=header)
            cell.font = Font(bold=True)
            cell.fill = PatternFill(start_color="CCCCCC", end_color="CCCCCC", fill_type="solid")
        
        # 數據（前100個互動）
        row = 3
        edge_count = 0
        for edge in self.network_graph.edges(data=True):
            if edge_count >= 100:  # 限制顯示數量
                break
                
            user_a, user_b = edge[0], edge[1]
            weight = edge[2].get('weight', 1)
            
            community_a = self.communities.get(user_a, -1)
            community_b = self.communities.get(user_b, -1)
            same_community = "是" if community_a == community_b else "否"
            
            ws.cell(row=row, column=1, value=user_a)
            ws.cell(row=row, column=2, value=user_b)
            ws.cell(row=row, column=3, value="回覆")
            ws.cell(row=row, column=4, value=weight)
            ws.cell(row=row, column=5, value=community_a)
            ws.cell(row=row, column=6, value=community_b)
            ws.cell(row=row, column=7, value=same_community)
            
            row += 1
            edge_count += 1
    
    def export_results(self, output_dir="modularity_results"):
        """匯出分析結果"""
        import os
        
        os.makedirs(output_dir, exist_ok=True)
        
        print(f"💾 匯出分析結果至 {output_dir}/...")
        
        # 匯出網路資料
        nx.write_gexf(self.network_graph, f"{output_dir}/network.gexf")
        
        # 匯出社群劃分
        with open(f"{output_dir}/communities.json", 'w', encoding='utf-8') as f:
            json.dump(self.communities, f, ensure_ascii=False, indent=2)
        
        # 匯出統計摘要
        summary = {
            "target_legislator": self.target_name,
            "modularity_score": self.modularity_score,
            "total_nodes": self.network_graph.number_of_nodes(),
            "total_edges": self.network_graph.number_of_edges(),
            "total_comments": len(self.processed_data),
            "communities_count": len(set(self.communities.values())) if self.communities else 0,
            "analysis_time": datetime.now().isoformat()
        }
        
        with open(f"{output_dir}/summary.json", 'w', encoding='utf-8') as f:
            json.dump(summary, f, ensure_ascii=False, indent=2)
        
        # 生成 Excel 報告
        self._export_excel_report(output_dir)
        
        print("✅ 結果匯出完成")
    
    def _export_excel_report(self, output_dir):
        """生成 Excel 分析報告"""
        print("📊 生成 Excel 分析報告...")
        
        try:
            wb = openpyxl.Workbook()
            
            # 移除預設工作表
            wb.remove(wb.active)
            
            # 1. 分析摘要
            self._create_summary_sheet(wb)
            
            # 2. 社群詳細資訊
            self._create_communities_sheet(wb)
            
            # 3. 網路統計
            self._create_network_stats_sheet(wb)
            
            # 4. 用戶互動記錄
            self._create_interactions_sheet(wb)
            
            # 儲存檔案
            excel_path = f"{output_dir}/modularity_analysis_report.xlsx"
            wb.save(excel_path)
            print(f"✅ Excel 報告已儲存: {excel_path}")
            
        except Exception as e:
            print(f"⚠️ Excel 報告生成失敗: {e}")
    
    def _create_summary_sheet(self, wb):
        """創建分析摘要工作表"""
        ws = wb.create_sheet("分析摘要")
        
        # 標題
        ws['A1'] = "社群媒體 Modularity 分析報告"
        ws['A1'].font = Font(size=16, bold=True)
        ws.merge_cells('A1:D1')
        
        # 基本資訊
        ws['A3'] = "目標立委"
        ws['B3'] = self.target_name
        ws['A4'] = "Modularity 分數"
        ws['B4'] = f"{self.modularity_score:.4f}"
        ws['A5'] = "節點數"
        ws['B5'] = self.network_graph.number_of_nodes()
        ws['A6'] = "邊數"
        ws['B6'] = self.network_graph.number_of_edges()
        ws['A7'] = "分析時間"
        ws['B7'] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        
        # 解釋
        ws['A9'] = "Modularity 分數解釋:"
        ws['A10'] = "Q > 0.7: 極強社群結構（回音室效應）"
        ws['A11'] = "Q > 0.5: 強社群結構"
        ws['A12'] = "Q > 0.3: 中等社群結構"
        ws['A13'] = "Q > 0.1: 弱社群結構"
        ws['A14'] = "Q ≈ 0: 幾乎無社群結構"
        ws['A15'] = "Q < 0: 反社群結構"
        
        # 調整欄寬
        for col in ['A', 'B', 'C', 'D']:
            ws.column_dimensions[col].width = 25
    
    def _create_communities_sheet(self, wb):
        """創建社群詳細資訊工作表"""
        ws = wb.create_sheet("社群詳細資訊")
        
        # 標題
        headers = ["用戶名", "社群", "情感標籤", "度數", "留言數", "平均按讚數"]
        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col, value=header)
            cell.font = Font(bold=True)
        
        # 數據
        row = 2
        for node in self.network_graph.nodes():
            # 獲取用戶資訊
            user_comments = [c for c in self.processed_data if c['username'] == node]
            
            if user_comments:
                sentiment = user_comments[0].get('sentiment', 'NEUTRAL')
                comment_count = len(user_comments)
                avg_likes = sum(c.get('likes', 0) for c in user_comments) / comment_count
            else:
                sentiment = 'NEUTRAL'
                comment_count = 0
                avg_likes = 0
            
            # 社群標籤
            community = self.communities.get(node, '未知')
            
            # 度數
            degree = self.network_graph.degree(node)
            
            # 寫入數據
            ws.cell(row=row, column=1, value=node)
            ws.cell(row=row, column=2, value=community)
            ws.cell(row=row, column=3, value=sentiment)
            ws.cell(row=row, column=4, value=degree)
            ws.cell(row=row, column=5, value=comment_count)
            ws.cell(row=row, column=6, value=round(avg_likes, 2))
            
            row += 1
        
        # 調整欄寬
        for col in range(1, 7):
            ws.column_dimensions[chr(64 + col)].width = 15
    
    def _create_network_stats_sheet(self, wb):
        """創建網路統計工作表"""
        ws = wb.create_sheet("網路統計")
        
        # 基本統計
        ws['A1'] = "網路基本統計"
        ws['A1'].font = Font(size=14, bold=True)
        
        stats = [
            ("節點數", self.network_graph.number_of_nodes()),
            ("邊數", self.network_graph.number_of_edges()),
            ("網路密度", nx.density(self.network_graph)),
            ("平均度數", np.mean([d for n, d in self.network_graph.degree()])),
            ("最大度數", max([d for n, d in self.network_graph.degree()])),
            ("最小度數", min([d for n, d in self.network_graph.degree()])),
        ]
        
        for i, (label, value) in enumerate(stats, 2):
            ws[f'A{i}'] = label
            ws[f'B{i}'] = f"{value:.4f}" if isinstance(value, float) else value
        
        # 社群統計
        ws['A9'] = "社群統計"
        ws['A9'].font = Font(size=14, bold=True)
        
        community_sizes = Counter(self.communities.values())
        ws['A11'] = "社群"
        ws['B11'] = "人數"
        
        for i, (community, size) in enumerate(community_sizes.most_common(), 12):
            ws[f'A{i}'] = community
            ws[f'B{i}'] = size
        
        # 調整欄寬
        ws.column_dimensions['A'].width = 20
        ws.column_dimensions['B'].width = 15
    
    def _create_interactions_sheet(self, wb):
        """創建用戶互動記錄工作表"""
        ws = wb.create_sheet("用戶互動記錄")
        
        # 標題
        headers = ["用戶A", "用戶B", "權重", "社群A", "社群B", "同社群"]
        for col, header in enumerate(headers, 1):
            cell = ws.cell(row=1, column=col, value=header)
            cell.font = Font(bold=True)
        
        # 數據（限制前100條邊）
        row = 2
        edge_count = 0
        for u, v, data in self.network_graph.edges(data=True):
            if edge_count >= 100:  # 限制顯示數量
                break
                
            weight = data.get('weight', 1.0)
            comm_u = self.communities.get(u, '未知')
            comm_v = self.communities.get(v, '未知')
            same_community = "是" if comm_u == comm_v else "否"
            
            ws.cell(row=row, column=1, value=u)
            ws.cell(row=row, column=2, value=v)
            ws.cell(row=row, column=3, value=weight)
            ws.cell(row=row, column=4, value=comm_u)
            ws.cell(row=row, column=5, value=comm_v)
            ws.cell(row=row, column=6, value=same_community)
            
            row += 1
            edge_count += 1
        
        # 調整欄寬
        for col in range(1, 7):
            ws.column_dimensions[chr(64 + col)].width = 20

def main():
    """主程式"""
    print("🚀 社群媒體 Modularity 分析工具")
    print("="*50)
    
    # 初始化分析器
    analyzer = SocialMediaModularityAnalyzer(
        data_path="backups/data/youtube/legislator/徐巧芯.json",
        target_name="徐巧芯"
    )
    
    # 建構純用戶網路
    print("\n🕸️ 建構用戶網路...")
    analyzer.build_pure_user_network(min_interactions=1, remove_selfloops=True)
    
    # 計算 Modularity
    print("\n📈 計算 Modularity...")
    analyzer.calculate_modularity(method="sentiment")
    
    # Louvain 比較
    print("\n🔬 Louvain 社群檢測...")
    louvain_result = analyzer.analyze_louvain_quality()
    
    # 匯出結果
    print("\n💾 匯出分析結果...")
    analyzer.export_results("modularity_results/")
    
    print("\n🎉 分析完成！")


if __name__ == "__main__":
    main()
