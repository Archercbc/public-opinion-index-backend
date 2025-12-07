#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
網路指標計算器（統一矩陣模式）

從邊列表 CSV 計算網路指標（in/out degree, centrality 等）
支援 YouTube 和 Threads 兩種平台

計算方式：
- 建立統一矩陣：包含所有立委 + 所有用戶在同一個圖中
- 不區分立委，所有節點都在同一個網路中計算
- 支援跨立委用戶（用戶可能在不同立委下留言）

計算的指標：
- in_degree: 未加權入度
- out_degree: 未加權出度
- in_degree_weighted: 加權入度
- out_degree_weighted: 加權出度
- eigenvector_in: 入向特徵向量中心性
- eigenvector_out: 出向特徵向量中心性
- pagerank: PageRank 分數
- betweenness: 中介中心性

邊的建立規則：
- 用戶回覆立委 → 建立邊
- 用戶回覆用戶 → 建立邊
- 立委之間 → 不建立邊

使用方式：
  python backend/analytics/scripts/network_metrics_calculator.py --platform youtube
  python backend/analytics/scripts/network_metrics_calculator.py --platform threads

輸出：
  - outputs/network_metrics/{platform}_network_metrics_output.xlsx（Excel，多工作表）
    - 總覽：所有立委的基本統計
    - In_Degree排序：按 in_degree 排序
    - Out_Degree排序：按 out_degree 排序
    - Eigenvector_In排序：按 eigenvector_in 排序
    - Eigenvector_Out排序：按 eigenvector_out 排序
    - PageRank排序：按 pagerank 排序
    - Betweenness排序：按 betweenness 排序
    - 完整數據：所有立委的所有指標
"""

        # 標準庫導入
import csv  # CSV 文件處理（目前未使用，保留以備未來擴展）
import logging  # 日誌記錄功能，用於輸出執行過程和錯誤信息
import sys  # 系統相關功能，用於處理編碼問題
import io  # 輸入輸出處理，用於 Windows 編碼修復
import time  # 時間處理，用於記錄計算耗時
from pathlib import Path  # 路徑處理，用於跨平台文件路徑操作
from typing import Dict, List, Any, Optional  # 類型提示，提高代碼可讀性
from collections import defaultdict  # 默認字典，用於累積邊權重
import json  # JSON 處理，用於讀取原始數據文件

# 第三方庫導入
import networkx as nx  # 網路圖分析庫，用於建立圖和計算網路指標
import pandas as pd  # 數據處理庫，用於讀取 CSV 和處理 DataFrame

# 修復 Windows 編碼問題
# Windows 系統預設使用 cp950 編碼，無法正確顯示中文
# 將標準輸出和錯誤輸出重新包裝為 UTF-8 編碼，確保中文正常顯示
if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')  # 標準輸出改為 UTF-8
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')  # 錯誤輸出改為 UTF-8

# 建立日誌記錄器
# 用於記錄程式執行過程、警告和錯誤信息
logger = logging.getLogger(__name__)


class NetworkMetricsCalculator:
    """
    網路指標計算器類
    
    功能：從邊列表建立統一矩陣，計算所有節點的網路指標
    核心概念：所有立委和所有用戶都在同一個圖中，形成 (31立委+全部用戶) × (31立委+全部用戶) 的矩陣
    """
    
    def __init__(self, platform: str = "youtube", mongo_uri: str = "mongodb://localhost:27017/", db_name: str = "legislator_recall"):
        """
        初始化計算器
        
        參數：
        - platform: 平台名稱（"youtube" 或 "threads"）
        - mongo_uri: MongoDB 連接 URI
        - db_name: MongoDB 數據庫名稱
        
        作用：設定平台類型，用於後續的數據處理和路徑設定
        """
        # 將平台名稱轉為小寫，統一格式
        self.platform = platform.lower()
        
        # 驗證平台是否支援
        # 只支援 YouTube 和 Threads 兩個平台
        if self.platform not in ["youtube", "threads"]:
            raise ValueError(f"不支援的平台: {platform}，請使用 'youtube' 或 'threads'")
        
        # MongoDB 連接設定
        self.mongo_uri = mongo_uri
        self.db_name = db_name
        self.client = None
        self.db = None
        
        # 用戶信息快取（從 MongoDB 獲取）
        self.user_info: Dict[str, Dict[str, Any]] = {}  # {user_name: {sentiment, note, all_comments}}
    
    def load_edge_list_from_csv(self, csv_path: str) -> pd.DataFrame:
        """
        從 CSV 載入邊列表
        
        參數：
        - csv_path: CSV 檔案路徑
        
        返回值：
        - DataFrame: 邊列表數據，包含欄位：legislator, source_user, target_user, sentiment, weight
        
        作用：讀取邊列表 CSV 文件，準備建立網路圖
        """
        # 將路徑字串轉換為 Path 對象，便於跨平台處理
        csv_file = Path(csv_path)
        
        # 檢查文件是否存在
        # 如果文件不存在，記錄錯誤並返回空的 DataFrame
        if not csv_file.exists():
            logger.error(f"CSV 檔案不存在: {csv_file}")
            return pd.DataFrame()  # 返回空 DataFrame，避免後續處理出錯
        
        try:
            # 讀取 CSV 文件
            # encoding='utf-8-sig' 處理 Excel 導出的 CSV 可能帶有的 BOM（Byte Order Mark）
            df = pd.read_csv(csv_file, encoding='utf-8-sig')
            
            # 記錄成功載入的邊數
            logger.info(f"✅ 從 CSV 載入 {len(df)} 條邊")
            return df
        except Exception as e:
            # 如果讀取失敗（文件損壞、格式錯誤等），記錄錯誤並返回空 DataFrame
            logger.error(f"讀取 CSV 失敗: {e}")
            return pd.DataFrame()
    
    def connect_mongodb(self) -> None:
        """連接到 MongoDB"""
        if self.client is None:
            try:
                from pymongo import MongoClient
                self.client = MongoClient(self.mongo_uri)
                self.db = self.client[self.db_name]
                logger.info("✅ 已連接到 MongoDB")
            except ImportError:
                logger.warning("⚠️ pymongo 未安裝，無法從 MongoDB 獲取用戶信息")
                self.client = None
                self.db = None
            except Exception as e:
                logger.warning(f"⚠️ 連接 MongoDB 失敗: {e}")
                self.client = None
                self.db = None
    
    def close_mongodb(self) -> None:
        """關閉 MongoDB 連線"""
        if self.client:
            self.client.close()
            self.client = None
            self.db = None
    
    def load_user_info_from_mongodb(self, all_users: set) -> None:
        """
        從 MongoDB 載入用戶信息（情感標籤、備註、所有發言內容）
        
        參數：
        - all_users: 所有用戶名稱集合（包括立委和普通用戶）
        """
        self.connect_mongodb()
        if self.db is None:
            logger.warning("無法連接到 MongoDB，將使用邊列表中的情感標籤")
            return
        
        coll = self.db["crawler_data"]
        
        # 建立查詢條件
        query: Dict[str, Any] = {"platform": self.platform}
        
        # 只取得需要的欄位
        projection = {
            "user_name": 1, 
            "情感標籤": 1, 
            "備註": 1,
            "留言內容": 1,  # 使用 留言內容 而不是 content
            "content": 1,  # 也保留 content 以向後兼容
            "_id": 0
        }
        
        logger.info(f"從 MongoDB 載入用戶信息（平台：{self.platform}）...")
        count = 0
        
        # 遍歷查詢結果，收集用戶信息
        for doc in coll.find(query, projection=projection):
            user_name = (doc.get("user_name") or "").strip()
            if not user_name:
                continue
            
            # 初始化用戶信息
            if user_name not in self.user_info:
                self.user_info[user_name] = {
                    "sentiment": "unknown",
                    "note": "",
                    "all_comments": []
                }
            
            # 更新情感標籤（取最新的非空值）
            sentiment = (doc.get("情感標籤") or "").strip().upper()
            if sentiment in ["POSITIVE", "NEGATIVE", "NEUTRAL"]:
                self.user_info[user_name]["sentiment"] = sentiment
            
            # 更新備註（合併所有備註，用分號分隔）
            note = (doc.get("備註") or "").strip()
            if note:
                existing_note = self.user_info[user_name]["note"]
                if existing_note:
                    self.user_info[user_name]["note"] = f"{existing_note}; {note}"
                else:
                    self.user_info[user_name]["note"] = note
            
            # 收集所有發言內容
            # 優先使用 留言內容，如果沒有則使用 content（向後兼容）
            comments_text = (doc.get("留言內容") or doc.get("content") or "").strip()
            if comments_text:
                # 處理留言內容：可能包含多條留言，用 "---" 分隔
                # 格式示例：
                # "平台：youtube\n留言內容：為了一萬元啦！ 4\n時間：2025-08-05\n\n---\n\n平台：youtube\n留言內容：張麗善騙很大，力壓…"
                comments_list = []
                
                # 按 "---" 分割多條留言
                if "---" in comments_text:
                    parts = comments_text.split("---")
                    for part in parts:
                        part = part.strip()
                        if not part:
                            continue
                        
                        # 提取留言內容（查找 "留言內容：" 後面的文字）
                        if "留言內容：" in part:
                            # 找到 "留言內容：" 的位置
                            content_start = part.find("留言內容：") + len("留言內容：")
                            # 提取到下一行或結尾
                            content_line = part[content_start:].split("\n")[0].strip()
                            if content_line:
                                comments_list.append(content_line)
                        else:
                            # 如果沒有 "留言內容：" 標記，取第一行非空文字
                            lines = [line.strip() for line in part.split("\n") if line.strip()]
                            if lines:
                                comments_list.append(lines[0])
                else:
                    # 單條留言，提取留言內容
                    if "留言內容：" in comments_text:
                        content_start = comments_text.find("留言內容：") + len("留言內容：")
                        content_line = comments_text[content_start:].split("\n")[0].strip()
                        if content_line:
                            comments_list.append(content_line)
                    else:
                        # 如果沒有標記，直接使用整個文本（限制長度）
                        if len(comments_text) > 500:
                            comments_list.append(comments_text[:500] + "...")
                        else:
                            comments_list.append(comments_text)
                
                # 添加到用戶的發言列表中（去重）
                for comment in comments_list:
                    if comment and comment not in self.user_info[user_name]["all_comments"]:
                        self.user_info[user_name]["all_comments"].append(comment)
            
            count += 1
        
        logger.info(f"✅ 從 MongoDB 載入 {count} 筆記錄，涵蓋 {len(self.user_info)} 個用戶")
    
    def load_user_comments_from_edge_list(self, df: pd.DataFrame) -> None:
        """
        從邊列表中收集用戶的所有發言內容（如果邊列表包含 content 或 留言內容 欄位）
        
        參數：
        - df: 邊列表 DataFrame
        """
        # 檢查是否有 content 或 留言內容 欄位
        has_content = 'content' in df.columns
        has_comments = '留言內容' in df.columns
        
        if not has_content and not has_comments:
            return
        
        logger.info("從邊列表中收集用戶發言內容...")
        for _, row in df.iterrows():
            source_user = str(row.get('source_user', '')).strip()
            # 優先使用 留言內容，如果沒有則使用 content
            content = str(row.get('留言內容', row.get('content', ''))).strip()
            
            if source_user and content:
                if source_user not in self.user_info:
                    self.user_info[source_user] = {
                        "sentiment": "unknown",
                        "note": "",
                        "all_comments": []
                    }
                
                # 處理留言內容（可能包含多條，用 "---" 分隔）
                if "---" in content:
                    parts = content.split("---")
                    for part in parts:
                        part = part.strip()
                        if part and part not in self.user_info[source_user]["all_comments"]:
                            # 提取留言內容部分
                            if "留言內容：" in part:
                                content_start = part.find("留言內容：") + len("留言內容：")
                                comment = part[content_start:].split("\n")[0].strip()
                                if comment and comment not in self.user_info[source_user]["all_comments"]:
                                    self.user_info[source_user]["all_comments"].append(comment)
                            else:
                                if part not in self.user_info[source_user]["all_comments"]:
                                    self.user_info[source_user]["all_comments"].append(part)
                else:
                    # 單條留言
                    if "留言內容：" in content:
                        content_start = content.find("留言內容：") + len("留言內容：")
                        comment = content[content_start:].split("\n")[0].strip()
                        if comment and comment not in self.user_info[source_user]["all_comments"]:
                            self.user_info[source_user]["all_comments"].append(comment)
                    else:
                        if content not in self.user_info[source_user]["all_comments"]:
                            self.user_info[source_user]["all_comments"].append(content)
    
    def build_digraph(self, df: pd.DataFrame) -> nx.DiGraph:
        """
        從邊列表建立有向圖（DiGraph）
        
        參數：
        - df: 邊列表 DataFrame，包含 source_user, target_user, weight
        
        返回值：
        - DiGraph: NetworkX 有向圖對象，包含所有節點和邊
        
        作用：將邊列表轉換為 NetworkX 有向圖，用於後續的網路分析
        核心邏輯：累積同一對節點之間的多條邊的權重
        """
        # 建立空的有向圖（Directed Graph）
        # 有向圖表示邊有方向性：A → B 和 B → A 是不同的邊
        G = nx.DiGraph()
        
        # 使用 defaultdict 累積權重
        # 如果同一對節點（source, target）有多條邊，將權重相加
        # 例如：用戶 A 回覆立委 B 3 次，則權重為 3.0
        edge_weights = defaultdict(float)  # 默認值為 0.0
        
        # 遍歷邊列表的每一行
        for _, row in df.iterrows():
            # 提取來源節點（回覆者），轉為字串並去除首尾空白
            source = str(row['source_user']).strip()
            
            # 提取目標節點（被回覆者），轉為字串並去除首尾空白
            target = str(row['target_user']).strip()
            
            # 提取邊權重，如果沒有則默認為 1.0
            # 權重表示互動次數，通常為 1.0（每條邊代表一次互動）
            weight = float(row.get('weight', 1.0))
            
            # 確保來源和目標節點都不為空
            if source and target:
                # 累積權重：如果 (source, target) 已存在，則權重相加
                # 這處理了同一用戶多次回覆同一目標的情況
                edge_weights[(source, target)] += weight
        
        # 將累積後的邊添加到圖中
        for (source, target), weight in edge_weights.items():
            # 添加有向邊，並設定權重屬性
            # 權重用於加權度數和加權中心性計算
            G.add_edge(source, target, weight=weight)
        
        # 記錄圖的基本統計信息
        logger.info(f"✅ 建立有向圖：{G.number_of_nodes()} 個節點，{G.number_of_edges()} 條邊")
        return G
    
    def calculate_metrics(self, G: nx.DiGraph, df: pd.DataFrame) -> pd.DataFrame:
        """
        計算網路指標
        
        參數：
        - G: 有向圖（統一矩陣）
        - df: 邊列表 DataFrame（用於獲取情感標籤）
        
        返回值：
        - DataFrame: 包含所有節點指標的數據
        
        作用：計算每個節點（立委+用戶）的各種網路指標
        指標說明：
        1. in_degree: 有多少個不同的節點指向此節點（未加權）
        2. out_degree: 此節點指向多少個不同的節點（未加權）
        3. in_degree_weighted: 指向此節點的邊的權重總和（加權）
        4. out_degree_weighted: 此節點指向其他節點的邊的權重總和（加權）
        5. eigenvector_in: 入向特徵向量中心性（考慮連接節點的重要性）
        6. eigenvector_out: 出向特徵向量中心性（考慮連接節點的重要性）
        7. pagerank: PageRank 分數（衡量節點在網路中的重要性）
        8. betweenness: 中介中心性（衡量節點作為橋樑的重要性）
        """
        # 用於儲存所有節點的指標
        metrics = []
        
        # 建立用戶情感標籤映射
        # 用途：為每個節點標記情感標籤（POSITIVE/NEGATIVE/NEUTRAL/unknown）
        # 策略：取第一個出現的情感標籤（如果同一用戶有多個標籤，取第一個）
        user_sentiments = {}
        
        # 從 source_user（回覆者）獲取情感標籤
        for _, row in df.iterrows():
            user = str(row['source_user']).strip()  # 提取用戶名
            sentiment = str(row.get('sentiment', 'unknown')).strip()  # 提取情感標籤，默認為 'unknown'
            
            # 如果用戶尚未有標籤，則設定標籤
            # 使用 if user not in user_sentiments 確保只取第一個標籤
            if user and user not in user_sentiments:
                user_sentiments[user] = sentiment
        
        # 也從 target_user（被回覆者）獲取情感標籤
        # 因為被回覆者（如立委）也可能有情感標籤
        for _, row in df.iterrows():
            user = str(row['target_user']).strip()
            sentiment = str(row.get('sentiment', 'unknown')).strip()
            
            # 同樣只取第一個標籤
            if user and user not in user_sentiments:
                user_sentiments[user] = sentiment
        
        # 計算各項指標
        # 遍歷圖中的所有節點（包括立委和用戶）
        logger.info(f"開始計算基本度數指標（{G.number_of_nodes()} 個節點）...")
        start_time = time.time()
        
        for node in G.nodes():
            # 1. 未加權入度（In-Degree）
            # 定義：有多少個不同的節點指向此節點
            # 計算：G.in_degree(node) 返回指向此節點的邊的數量（不考慮權重）
            # 意義：衡量節點受歡迎程度（有多少人回覆此節點）
            in_degree = G.in_degree(node)
            
            # 2. 未加權出度（Out-Degree）
            # 定義：此節點指向多少個不同的節點
            # 計算：G.out_degree(node) 返回此節點指向其他節點的邊的數量（不考慮權重）
            # 意義：衡量節點的活躍程度（此節點回覆了多少人）
            out_degree = G.out_degree(node)
            
            # 3. 加權入度（Weighted In-Degree）
            # 定義：指向此節點的所有邊的權重總和
            # 計算：遍歷所有指向此節點的邊，累加權重
            # 意義：考慮互動次數的受歡迎程度（如果同一用戶多次回覆，權重會累加）
            in_degree_weighted = sum(data.get('weight', 1.0) for _, _, data in G.in_edges(node, data=True))
            
            # 4. 加權出度（Weighted Out-Degree）
            # 定義：此節點指向其他節點的所有邊的權重總和
            # 計算：遍歷此節點指向的所有邊，累加權重
            # 意義：考慮互動次數的活躍程度
            out_degree_weighted = sum(data.get('weight', 1.0) for _, _, data in G.out_edges(node, data=True))
            
            # 5. 情感標籤（優先使用邊列表中的，如果沒有則從 MongoDB 獲取）
            sentiment = user_sentiments.get(node, 'unknown')
            if sentiment == 'unknown' and hasattr(self, 'user_info') and node in self.user_info:
                sentiment = self.user_info[node].get('sentiment', 'unknown')
            
            # 6. 備註和所有發言內容（從 MongoDB 獲取）
            note = ""
            all_comments = ""
            if hasattr(self, 'user_info') and node in self.user_info:
                note = self.user_info[node].get('note', '')
                comments_list = self.user_info[node].get('all_comments', [])
                # 將所有發言內容用換行符連接（Excel 中會顯示為多行）
                all_comments = '\n'.join(comments_list[:100])  # 限制最多100條，避免 Excel 文件過大
                if len(comments_list) > 100:
                    all_comments += f"\n...（共 {len(comments_list)} 條發言，僅顯示前 100 條）"
            
            # 將節點的指標添加到列表中
            metrics.append({
                'node': node,  # 節點名稱（立委名稱或用戶名）
                'in_degree': in_degree,  # 未加權入度
                'out_degree': out_degree,  # 未加權出度
                'in_degree_weighted': in_degree_weighted,  # 加權入度
                'out_degree_weighted': out_degree_weighted,  # 加權出度
                'sentiment': sentiment,  # 情感標籤（從 MongoDB 或邊列表獲取）
                '備註': note,  # 備註（從 MongoDB 獲取）
                '所有發言': all_comments,  # 所有發言內容（從 MongoDB 和邊列表收集）
            })
        
        elapsed = time.time() - start_time
        logger.info(f"✅ 基本度數指標計算完成，耗時 {elapsed:.2f} 秒")
        
        # 將指標列表轉換為 DataFrame，便於後續處理
        metrics_df = pd.DataFrame(metrics)
        
        # 4. 計算中心性指標（需要整個圖）
        # 這些指標需要考慮整個網路的結構，不能單獨計算每個節點
        logger.info("開始計算中心性指標...")
        
        # 判斷是否為大圖（節點數 > 50000）
        # 對於大圖，某些計算會非常耗時，需要優化或跳過
        is_large_graph = G.number_of_nodes() > 50000
        
        if is_large_graph:
            logger.warning(f"⚠️  檢測到大圖（{G.number_of_nodes()} 個節點），將使用優化策略")
            logger.warning("   - Betweenness Centrality 將使用採樣近似算法（k=100）")
            logger.warning("   - 這可能需要較長時間，請耐心等待...")
        
        try:
            # Eigenvector Centrality (入向)
            # 定義：衡量節點的重要性，考慮連接節點的重要性（遞迴概念）
            # 計算：使用圖的反向（reverse），因為要計算入向中心性
            # 公式：x_i = (1/λ) * Σ(A_ij * x_j)，其中 A 是鄰接矩陣，λ 是最大特徵值
            # 意義：如果連接的節點很重要，則此節點也很重要
            # max_iter=1000：最大迭代次數，確保收斂
            logger.info("  計算 Eigenvector Centrality (入向)...")
            start_time = time.time()
            try:
                eigenvector_in = nx.eigenvector_centrality(G.reverse(), max_iter=1000, weight='weight')
                # 將計算結果映射到 DataFrame
                # fillna(0.0)：如果節點沒有計算結果（孤立節點），設為 0.0
                metrics_df['eigenvector_in'] = metrics_df['node'].map(eigenvector_in).fillna(0.0)
                elapsed = time.time() - start_time
                logger.info(f"  ✅ Eigenvector In 計算完成，耗時 {elapsed:.2f} 秒")
            except Exception as e:
                # 如果計算失敗（圖結構問題、不收斂等），設為 0
                logger.warning(f"  無法計算 eigenvector_in: {e}，設為 0")
                metrics_df['eigenvector_in'] = 0.0
            
            # Eigenvector Centrality (出向)
            # 定義：衡量節點的重要性，考慮此節點指向的節點的重要性
            # 計算：使用原始圖（不反向）
            # 意義：如果指向的節點很重要，則此節點也很重要
            # 重要：如果節點的 out_degree = 0，則 eigenvector_out 必須為 0
            # 原因：沒有出邊 → 無法指向任何節點 → 無法累積出向特徵向量值
            logger.info("  計算 Eigenvector Centrality (出向)...")
            start_time = time.time()
            try:
                eigenvector_out = nx.eigenvector_centrality(G, max_iter=1000, weight='weight')
                # 將計算結果映射到 DataFrame
                metrics_df['eigenvector_out'] = metrics_df['node'].map(eigenvector_out).fillna(0.0)
                
                # 修正：對於 out_degree = 0 的節點，強制將 eigenvector_out 設為 0
                # 因為沒有出邊就無法累積出向特徵向量值
                # 即使 NetworkX 的計算可能給出非零值（因為圖的整體結構），也應該設為 0
                metrics_df.loc[metrics_df['out_degree'] == 0, 'eigenvector_out'] = 0.0
                
                elapsed = time.time() - start_time
                logger.info(f"  ✅ Eigenvector Out 計算完成，耗時 {elapsed:.2f} 秒")
                logger.info(f"     已修正 {len(metrics_df[metrics_df['out_degree'] == 0])} 個 out_degree=0 節點的 eigenvector_out 為 0")
            except Exception as e:
                logger.warning(f"  無法計算 eigenvector_out: {e}，設為 0")
                metrics_df['eigenvector_out'] = 0.0
            
            # PageRank
            # 定義：衡量節點在網路中的重要性（類似 Google 的網頁排名算法）
            # 計算：考慮隨機遊走和阻尼係數（默認 0.85）
            # 公式：PR(v) = (1-d) + d * Σ(PR(u) / L(u))，其中 d 是阻尼係數，L(u) 是 u 的出度
            # 意義：如果很多重要節點指向此節點，則此節點也很重要
            # weight='weight'：考慮邊權重
            logger.info("  計算 PageRank...")
            start_time = time.time()
            try:
                pagerank = nx.pagerank(G, weight='weight')
                metrics_df['pagerank'] = metrics_df['node'].map(pagerank).fillna(0.0)
                elapsed = time.time() - start_time
                logger.info(f"  ✅ PageRank 計算完成，耗時 {elapsed:.2f} 秒")
            except Exception as e:
                logger.warning(f"  無法計算 pagerank: {e}，設為 0")
                metrics_df['pagerank'] = 0.0
            
            # Betweenness Centrality（中介中心性）
            # 定義：衡量節點作為「橋樑」的重要性
            # 計算：計算所有最短路徑中經過此節點的比例
            # 公式：C_B(v) = Σ(σ_st(v) / σ_st)，其中 σ_st 是 s 到 t 的最短路徑數，σ_st(v) 是經過 v 的路徑數
            # 意義：如果很多節點對之間的最短路徑都經過此節點，則此節點很重要（是關鍵橋樑）
            # weight='weight'：考慮邊權重（權重越大，路徑越短）
            # 注意：對於大圖，完整計算 betweenness 的時間複雜度是 O(V*E)，非常耗時
            # 因此對於大圖使用採樣近似算法（k 參數）
            logger.info("  計算 Betweenness Centrality（這可能需要很長時間）...")
            start_time = time.time()
            try:
                if is_large_graph:
                    # 對於大圖，使用採樣近似算法
                    # k=100：隨機選擇 100 個節點作為起點，計算這些節點到所有其他節點的最短路徑
                    # 這可以大幅減少計算時間，但結果是近似的
                    logger.info("    使用採樣近似算法（k=100）...")
                    betweenness = nx.betweenness_centrality(G, weight='weight', k=100)
                else:
                    # 對於小圖，使用完整計算
                    betweenness = nx.betweenness_centrality(G, weight='weight')
                
                metrics_df['betweenness'] = metrics_df['node'].map(betweenness).fillna(0.0)
                elapsed = time.time() - start_time
                logger.info(f"  ✅ Betweenness 計算完成，耗時 {elapsed:.2f} 秒")
            except Exception as e:
                logger.warning(f"  無法計算 betweenness: {e}，設為 0")
                metrics_df['betweenness'] = 0.0
                
        except Exception as e:
            # 如果整個中心性計算過程出錯，記錄錯誤並將所有指標設為 0
            logger.error(f"計算中心性指標時出錯: {e}")
            metrics_df['eigenvector_in'] = 0.0
            metrics_df['eigenvector_out'] = 0.0
            metrics_df['pagerank'] = 0.0
            metrics_df['betweenness'] = 0.0
        
        logger.info("✅ 所有中心性指標計算完成")
        
        return metrics_df
    
    def calculate_unified_matrix(self, df: pd.DataFrame, excel_output_path: str) -> None:
        """
        建立統一矩陣計算網路指標（所有立委 + 所有用戶在同一個圖中）
        
        參數：
        - df: 邊列表 DataFrame，包含所有立委和用戶的邊
        - excel_output_path: Excel 輸出文件路徑
        
        作用：
        1. 建立統一矩陣（所有立委 + 所有用戶）
        2. 計算所有節點的網路指標
        3. 篩選出立委的指標
        4. 輸出 Excel，包含總覽和各指標排序表
        
        核心概念：
        - 矩陣大小：(31立委 + 全部用戶) × (31立委 + 全部用戶)
        - 所有節點都在同一個網路中，支援跨立委用戶
        """
        # 將輸出路徑轉換為 Path 對象
        excel_file = Path(excel_output_path)
        
        # 確保輸出目錄存在
        # parents=True：如果父目錄不存在，則創建
        # exist_ok=True：如果目錄已存在，不報錯
        excel_file.parent.mkdir(parents=True, exist_ok=True)
        
        # 輸出分隔線和標題，便於日誌閱讀
        logger.info("\n" + "="*60)
        logger.info("建立統一矩陣（所有立委 + 所有用戶）")
        logger.info("="*60)
        
        # 收集所有用戶名稱（包括立委和普通用戶）
        all_users = set()
        for _, row in df.iterrows():
            source = str(row.get('source_user', '')).strip()
            target = str(row.get('target_user', '')).strip()
            if source:
                all_users.add(source)
            if target:
                all_users.add(target)
        
        # 從 MongoDB 載入用戶信息（情感標籤、備註、所有發言內容）
        logger.info("從 MongoDB 載入用戶信息...")
        self.load_user_info_from_mongodb(all_users)
        
        # 從邊列表中收集發言內容（補充）
        self.load_user_comments_from_edge_list(df)
        
        # 建立統一的大圖（包含所有立委和所有用戶）
        # 這一步將所有邊（跨立委的邊也會包含）都加入到同一個圖中
        # 形成 (31立委+全部用戶) × (31立委+全部用戶) 的矩陣
        G = self.build_digraph(df)
        
        # 檢查圖是否為空
        # 如果沒有節點，無法進行計算
        if G.number_of_nodes() == 0:
            logger.error("統一矩陣為空，無法計算")
            return
        
        # 記錄統一矩陣的基本統計
        logger.info(f"✅ 統一矩陣建立完成：{G.number_of_nodes()} 個節點，{G.number_of_edges()} 條邊")
        
        # 計算所有節點的指標（包括立委和用戶）
        # 在統一矩陣上計算，所有指標都考慮整個網路的結構
        logger.info("開始計算所有節點的網路指標...")
        all_metrics_df = self.calculate_metrics(G, df)
        logger.info("✅ 所有節點指標計算完成")
        
        # 識別立委節點
        # 從邊列表中提取所有立委名稱，轉為集合（set）以便快速查找
        legislators = set(df['legislator'].unique())
        
        # 標記節點是否為立委
        # 使用 apply 和 lambda 函數，檢查節點名稱是否在立委集合中
        # 結果：True 表示是立委，False 表示是用戶
        all_metrics_df['is_legislator'] = all_metrics_df['node'].apply(
            lambda x: x in legislators
        )
        
        # 分離立委和用戶的指標
        # 過濾出 is_legislator == True 的行（立委）
        # copy() 創建副本，避免修改原始 DataFrame
        legislator_metrics = all_metrics_df[all_metrics_df['is_legislator'] == True].copy()
        
        # 過濾出 is_legislator == False 的行（用戶）
        user_metrics = all_metrics_df[all_metrics_df['is_legislator'] == False].copy()
        
        # 為立委添加立委名稱欄位
        # 節點名稱就是立委名稱，添加 '立委' 欄位便於 Excel 顯示
        legislator_metrics['立委'] = legislator_metrics['node']
        
        # 為用戶添加用戶名稱欄位
        user_metrics['用戶'] = user_metrics['node']
        
        # 計算每個立委的用戶節點數（連接到該立委的不同用戶數量）
        # 這是指在統一矩陣中，有多少個不同的用戶節點連接到該立委
        # 注意：這裡計算的是連接到立委的用戶節點數，不包括其他立委
        logger.info("計算每個立委的用戶節點數...")
        legislator_user_counts = {}
        
        # 從邊列表中統計每個立委有多少個不同的用戶連接到他
        # 使用集合（set）來去重，確保每個用戶只計算一次
        for legislator in legislators:
            # 找出所有以該立委為目標的邊（用戶回覆立委）
            # 來源節點是用戶，目標節點是立委
            user_set = set()
            for _, row in df.iterrows():
                if str(row['target_user']).strip() == legislator:
                    source = str(row['source_user']).strip()
                    # 只計算非立委的節點（即用戶）
                    if source and source not in legislators:
                        user_set.add(source)
            legislator_user_counts[legislator] = len(user_set)
        
        # 將用戶節點數添加到立委指標中
        legislator_metrics['節點數'] = legislator_metrics['node'].map(legislator_user_counts).fillna(0)
        
        # 重新排列欄位順序
        # 定義理想的欄位順序，便於閱讀
        column_order = ['立委', 'node', '節點數', 'in_degree', 'out_degree', 
                       'in_degree_weighted', 'out_degree_weighted',
                       'eigenvector_in', 'eigenvector_out', 
                       'pagerank', 'betweenness', 'sentiment', '備註', '所有發言', 'is_legislator']
        
        # 只保留存在的欄位，按順序排列
        # 這確保了即使某些欄位不存在，也不會出錯
        legislator_metrics = legislator_metrics[[col for col in column_order if col in legislator_metrics.columns]]
        
        # 保存 Excel（多工作表）
        # 使用 openpyxl 引擎，支援多工作表
        logger.info("開始輸出 Excel 文件...")
        with pd.ExcelWriter(str(excel_file), engine='openpyxl') as writer:
            # 1. 總覽表（所有立委的基本統計）
            # 用途：快速查看所有立委的關鍵指標
            # 包含：節點數、度數指標、eigenvector指標、PageRank、Betweenness
            summary_data = []
            
            # 遍歷每個立委的指標
            for _, row in legislator_metrics.iterrows():
                summary_data.append({
                    '立委': row['立委'],  # 立委名稱
                    '節點數': int(row.get('節點數', 0)),  # 連接到該立委的不同用戶節點數（從統一矩陣中計算）
                    'in_degree': row['in_degree'],  # 未加權入度（有多少個不同節點指向此立委）
                    'out_degree': row['out_degree'],  # 未加權出度（此立委指向多少個不同節點）
                    'in_degree_weighted': row['in_degree_weighted'],  # 加權入度（考慮互動次數）
                    'out_degree_weighted': row['out_degree_weighted'],  # 加權出度（考慮互動次數）
                    'eigenvector_in': row['eigenvector_in'],  # 入向特徵向量中心性（考慮連接節點的重要性）
                    'eigenvector_out': row['eigenvector_out'],  # 出向特徵向量中心性（考慮指向節點的重要性）
                    'pagerank': row['pagerank'],  # PageRank 分數（衡量節點在網路中的重要性）
                    'betweenness': row['betweenness'],  # 中介中心性（衡量節點作為橋樑的重要性）
                })
            
            # 將總覽數據轉換為 DataFrame 並寫入 Excel
            summary_df = pd.DataFrame(summary_data)
            summary_df.to_excel(writer, sheet_name='總覽', index=False)  # index=False 不寫入行索引
            
            # 2. 各指標排序表
            # 用途：快速查看各指標的排名（誰最高、誰最低）
            
            # In Degree 排序
            # nlargest：按 in_degree 降序排列，取前 N 名（N = 所有立委數量，即全部）
            # 選擇相關欄位：立委名稱、in_degree、in_degree_weighted、eigenvector_in
            in_degree_sorted = legislator_metrics.nlargest(len(legislator_metrics), 'in_degree')[
                ['立委', 'in_degree', 'in_degree_weighted', 'eigenvector_in']
            ].copy()
            # 重新命名欄位，確保一致性
            in_degree_sorted.columns = ['立委', 'in_degree', 'in_degree_weighted', 'eigenvector_in']
            # 寫入 Excel
            in_degree_sorted.to_excel(writer, sheet_name='In_Degree排序', index=False)
            
            # Out Degree 排序
            # 按 out_degree 降序排列
            out_degree_sorted = legislator_metrics.nlargest(len(legislator_metrics), 'out_degree')[
                ['立委', 'out_degree', 'out_degree_weighted', 'eigenvector_out']
            ].copy()
            out_degree_sorted.columns = ['立委', 'out_degree', 'out_degree_weighted', 'eigenvector_out']
            out_degree_sorted.to_excel(writer, sheet_name='Out_Degree排序', index=False)
            
            # Eigenvector In 排序
            # 按 eigenvector_in 降序排列
            # 同時顯示 in_degree 和 in_degree_weighted，便於對比
            eigenvector_in_sorted = legislator_metrics.nlargest(len(legislator_metrics), 'eigenvector_in')[
                ['立委', 'eigenvector_in', 'in_degree', 'in_degree_weighted']
            ].copy()
            eigenvector_in_sorted.columns = ['立委', 'eigenvector_in', 'in_degree', 'in_degree_weighted']
            eigenvector_in_sorted.to_excel(writer, sheet_name='Eigenvector_In排序', index=False)
            
            # Eigenvector Out 排序
            # 按 eigenvector_out 降序排列
            eigenvector_out_sorted = legislator_metrics.nlargest(len(legislator_metrics), 'eigenvector_out')[
                ['立委', 'eigenvector_out', 'out_degree', 'out_degree_weighted']
            ].copy()
            eigenvector_out_sorted.columns = ['立委', 'eigenvector_out', 'out_degree', 'out_degree_weighted']
            eigenvector_out_sorted.to_excel(writer, sheet_name='Eigenvector_Out排序', index=False)
            
            # PageRank 排序
            # 按 pagerank 降序排列
            # 同時顯示 in_degree 和 out_degree，便於理解 PageRank 與度數的關係
            pagerank_sorted = legislator_metrics.nlargest(len(legislator_metrics), 'pagerank')[
                ['立委', 'pagerank', 'in_degree', 'out_degree']
            ].copy()
            pagerank_sorted.columns = ['立委', 'pagerank', 'in_degree', 'out_degree']
            pagerank_sorted.to_excel(writer, sheet_name='PageRank排序', index=False)
            
            # Betweenness 排序
            # 按 betweenness 降序排列
            # 同時顯示 in_degree 和 out_degree，便於理解中介中心性與度數的關係
            betweenness_sorted = legislator_metrics.nlargest(len(legislator_metrics), 'betweenness')[
                ['立委', 'betweenness', 'in_degree', 'out_degree']
            ].copy()
            betweenness_sorted.columns = ['立委', 'betweenness', 'in_degree', 'out_degree']
            betweenness_sorted.to_excel(writer, sheet_name='Betweenness排序', index=False)
            
            # 3. 完整數據（所有立委的所有指標）
            # 用途：提供完整的數據，便於深入分析
            # 移除 is_legislator 欄位（因為已經知道都是立委）
            full_data = legislator_metrics.drop(columns=['is_legislator']).copy()
            full_data.to_excel(writer, sheet_name='完整數據', index=False)
            
            # 4. 所有用戶的指標（非立委）
            # 用途：查看所有用戶的網絡指標，包括 eigenvector、PageRank 等
            # 準備用戶指標數據
            user_column_order = ['用戶', 'node', 'in_degree', 'out_degree', 
                               'in_degree_weighted', 'out_degree_weighted',
                               'eigenvector_in', 'eigenvector_out', 
                               'pagerank', 'betweenness', 'sentiment', '備註', '所有發言', 'is_legislator']
            user_output = user_metrics[[col for col in user_column_order if col in user_metrics.columns]].copy()
            
            # 按 PageRank 降序排列（顯示最有影響力的用戶）
            user_output_sorted = user_output.nlargest(len(user_output), 'pagerank')
            user_output_sorted.to_excel(writer, sheet_name='所有用戶指標', index=False)
            
            # 5. 用戶指標排序表（按各指標排序）
            # 5.1 用戶 In_Degree 排序
            user_in_degree_sorted = user_metrics.nlargest(min(1000, len(user_metrics)), 'in_degree')[
                ['node', 'in_degree', 'in_degree_weighted', 'eigenvector_in', 'pagerank']
            ].copy()
            user_in_degree_sorted.columns = ['用戶', 'in_degree', 'in_degree_weighted', 'eigenvector_in', 'pagerank']
            user_in_degree_sorted.to_excel(writer, sheet_name='用戶_In_Degree排序', index=False)
            
            # 5.2 用戶 Out_Degree 排序
            user_out_degree_sorted = user_metrics.nlargest(min(1000, len(user_metrics)), 'out_degree')[
                ['node', 'out_degree', 'out_degree_weighted', 'eigenvector_out', 'pagerank']
            ].copy()
            user_out_degree_sorted.columns = ['用戶', 'out_degree', 'out_degree_weighted', 'eigenvector_out', 'pagerank']
            user_out_degree_sorted.to_excel(writer, sheet_name='用戶_Out_Degree排序', index=False)
            
            # 5.3 用戶 Eigenvector_In 排序
            user_eigenvector_in_sorted = user_metrics.nlargest(min(1000, len(user_metrics)), 'eigenvector_in')[
                ['node', 'eigenvector_in', 'in_degree', 'in_degree_weighted', 'pagerank']
            ].copy()
            user_eigenvector_in_sorted.columns = ['用戶', 'eigenvector_in', 'in_degree', 'in_degree_weighted', 'pagerank']
            user_eigenvector_in_sorted.to_excel(writer, sheet_name='用戶_Eigenvector_In排序', index=False)
            
            # 5.4 用戶 Eigenvector_Out 排序
            user_eigenvector_out_sorted = user_metrics.nlargest(min(1000, len(user_metrics)), 'eigenvector_out')[
                ['node', 'eigenvector_out', 'out_degree', 'out_degree_weighted', 'pagerank']
            ].copy()
            user_eigenvector_out_sorted.columns = ['用戶', 'eigenvector_out', 'out_degree', 'out_degree_weighted', 'pagerank']
            user_eigenvector_out_sorted.to_excel(writer, sheet_name='用戶_Eigenvector_Out排序', index=False)
            
            # 5.5 用戶 PageRank 排序
            user_pagerank_sorted = user_metrics.nlargest(min(1000, len(user_metrics)), 'pagerank')[
                ['node', 'pagerank', 'in_degree', 'out_degree', 'eigenvector_in', 'eigenvector_out']
            ].copy()
            user_pagerank_sorted.columns = ['用戶', 'pagerank', 'in_degree', 'out_degree', 'eigenvector_in', 'eigenvector_out']
            user_pagerank_sorted.to_excel(writer, sheet_name='用戶_PageRank排序', index=False)
            
            # 5.6 用戶 Betweenness 排序
            user_betweenness_sorted = user_metrics.nlargest(min(1000, len(user_metrics)), 'betweenness')[
                ['node', 'betweenness', 'in_degree', 'out_degree', 'pagerank']
            ].copy()
            user_betweenness_sorted.columns = ['用戶', 'betweenness', 'in_degree', 'out_degree', 'pagerank']
            user_betweenness_sorted.to_excel(writer, sheet_name='用戶_Betweenness排序', index=False)
        
        # 關閉 MongoDB 連接
        self.close_mongodb()
        
        # 記錄輸出結果
        logger.info(f"✅ 已保存 Excel: {excel_file}")
        logger.info(f"   立委工作表：總覽 + 6個排序表 + 完整數據")
        logger.info(f"   用戶工作表：所有用戶指標 + 6個排序表（各前1000名）")
        logger.info(f"   總計：{len(legislator_metrics)} 位立委，{len(user_metrics)} 位用戶")
        logger.info(f"   所有工作表都包含：情感標籤、備註、所有發言內容")
        logger.info(f"   共 {len(legislator_metrics)} 位立委")

def main():
    """
    主函數：只需要選擇平台，其他參數固定
    
    作用：
    1. 解析命令行參數（平台選擇）
    2. 設定固定路徑（邊列表輸入、Excel 輸出）
    3. 載入邊列表
    4. 計算網路指標
    5. 輸出結果
    """
    import argparse  # 命令行參數解析
    
    # 設定日誌格式
    # level=logging.INFO：只記錄 INFO 級別以上的日誌（INFO, WARNING, ERROR）
    # format：定義日誌格式（時間、記錄器名稱、級別、訊息）
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    # 建立命令行參數解析器
    parser = argparse.ArgumentParser(description="計算網路指標（in/out degree, centrality 等）")
    
    # 添加平台參數
    # --platform：平台名稱，可選值為 "youtube" 或 "threads"
    # default="youtube"：默認值為 YouTube
    # choices：限制可選值
    parser.add_argument("--platform", default="youtube", choices=["youtube", "threads"], help="平台名稱（youtube 或 threads）")
    
    # 解析命令行參數
    args = parser.parse_args()
    
    # 固定參數設定
    # 獲取當前腳本的絕對路徑
    _current_file = Path(__file__).resolve()
    
    # 計算 analytics 目錄路徑
    # parent：backend/analytics/scripts
    # parent.parent：backend/analytics
    _analytics_dir = _current_file.parent.parent
    
    # 固定路徑
    # 邊列表輸入路徑：backend/analytics/outputs/edge_lists/{platform}_edge_list.csv
    edge_list_path = _analytics_dir / "outputs" / "edge_lists" / f"{args.platform}_edge_list.csv"
    
    # Excel 輸出路徑：backend/analytics/outputs/network_metrics/{platform}_network_metrics_output.xlsx
    excel_output_path = _analytics_dir / "outputs" / "network_metrics" / f"{args.platform}_network_metrics_output.xlsx"
    
    # 建立計算器實例
    # 傳入平台名稱，初始化計算器
    calculator = NetworkMetricsCalculator(args.platform)
    
    # 載入邊列表
    logger.info(f"載入邊列表: {edge_list_path}")
    df = calculator.load_edge_list_from_csv(str(edge_list_path))
    
    # 檢查邊列表是否為空
    if df.empty:
        logger.error("邊列表為空，無法計算")
        return  # 如果為空，直接返回，不進行計算
    
    # 計算指標（使用統一矩陣模式，只輸出 Excel）
    # 這一步會建立統一矩陣，計算所有指標，並輸出 Excel
    calculator.calculate_unified_matrix(df, str(excel_output_path))
    
    # 輸出完成訊息
    logger.info("\n" + "="*60)
    logger.info("✅ 計算完成！")
    logger.info(f"📊 Excel 文件：{excel_output_path}")
    logger.info("="*60)


# 程式入口點
# 當直接執行此腳本時（而非作為模組導入），執行 main() 函數
if __name__ == "__main__":
    main()
