#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Threads Modularity 計算模組（選項 B：真正的雙社群 Modularity - NEW 邏輯版本）

================================================================================
📋 整體邏輯流程說明
================================================================================

【階段 1：資料載入與準備】
1. 從 backend/backups/data/threads/legislator/*.json 讀取所有貼文和回覆資料
2. 從 MongoDB crawler_data 集合載入用戶的情感標籤（POSITIVE/NEGATIVE/NEUTRAL）
3. 按立委分組資料，準備進行個別分析

【階段 2：過濾機器人與重複發言（NEW 邏輯）】
此階段包含兩個過濾機制：

2.1 過濾大量發言的機器人用戶（基於統計方法）
    - 統計每個用戶的發言次數（主留言 + 回覆）
    - 計算所有用戶發言次數的平均值和標準差
    - 使用「平均值 + 3標準差」作為閾值
    - 移除發言次數超過閾值的用戶（視為機器人或重複發言）
    - 統計資訊：總留言數、有效留言數、過濾用戶數等

2.2 過濾語義相似的留言（NEW：使用 Hugging Face 文本相似度檢測）
    - 使用 sentence-transformers 模型計算留言的語義向量
    - 模型：paraphrase-multilingual-MiniLM-L12-v2（支援中文）
    - 計算所有留言之間的餘弦相似度
    - 相似度 ≥ 0.85 的留言視為相似留言群組
    - 保留每個群組中最早出現的留言，過濾其他相似留言
    - 可檢測不同用戶但內容相似的留言（例如：「加油」、「市場加油」、「要加油」）
    - 統計資訊：過濾的相似留言數

【階段 3：建立互動網路圖】
3.1 建圖規則（正確的 SNA 模型）：
    - 節點類型：
      * 用戶節點（user）：所有留言和回覆的用戶
      * 貼文節點（post）：使用 post_url 作為節點ID
      * ❌ 不包含立委節點（立委只是分類標籤）
    - 邊的類型：
      * (A) user → post：用戶在貼文下留言（權重 = 該用戶在該貼文的留言次數）
      * (B) user → user：用戶之間的回覆行為（權重 = 回覆次數）
    - 邊的權重：如果兩個節點之間有多條邊，權重會累加

3.2 圖的意義：
    - 可以看到 POSITIVE 內部的互動（同溫層）
    - 可以看到 NEGATIVE 內部的互動（同溫層）
    - 可以看到跨社群的互動（對立互動）
    - 所有中心性指標（PageRank、Eigenvector、Betweenness）都在用戶節點上計算
    - Q 值只分群用戶，不包含立委或貼文節點

【階段 4：計算雙社群 Modularity（Q 值）】
4.1 公式：Q = (1/2m) × Σ [A_uv - (k_u × k_v)/(2m)] × δ(c_u, c_v)

4.2 參數說明：
    - m：總邊權重（所有邊的權重總和）
    - A_uv：邊 (u, v) 的實際權重（實際互動次數）
    - k_u, k_v：節點 u 和 v 的度數（連接的邊權重總和）
    - δ(c_u, c_v)：Kronecker Delta 函數
      * = 1 當 u 和 v 屬於同一社群（都是 POSITIVE 或都是 NEGATIVE）
      * = 0 當 u 和 v 屬於不同社群或包含 NEUTRAL/找不到標籤

4.3 計算步驟：
    - 步驟 1：計算所有節點的度數（連接的邊權重總和）
    - 步驟 2：遍歷所有邊，計算每條邊對 Q 值的貢獻
      * 計算 δ(c_u, c_v)：判斷兩節點是否同社群
      * 計算期望值：(k_u × k_v) / (2m)（隨機圖中的預期權重）
      * 累加貢獻：(實際權重 - 預期權重) × δ
    - 步驟 3：正規化得到最終 Q 值 = q_sum / (2m)

4.4 Q 值意義：
    - Q > 0：同立場用戶傾向彼此互動（分群明顯，同溫層效應）
    - Q ≈ 0：互動接近隨機分布（沒有明顯分群）
    - Q < 0：對立陣營反而常互嗆（POSITIVE 常與 NEGATIVE 互動）

【階段 5：統計分析與輸出】
5.1 計算統計指標：
    - 社群分佈：POSITIVE、NEGATIVE、NEUTRAL 的節點數和佔比
    - 邊分佈：POSITIVE 內部、NEGATIVE 內部、跨社群、含 NEUTRAL 的邊數和佔比
    - 矩陣密度：實際邊數 / 最大可能邊數
    - 過濾統計：總留言數、有效留言數、過濾用戶數、過濾相似留言數等

5.2 輸出 CSV 檔案（NEW 邏輯版本）：
    - 檔案名稱：threads_modularity_full_results_new.csv
    - 包含三個區塊：
      * 完整結果（所有立委的資料）
      * Q 值較高者（前 20 名，按 Q 值從高到低排序）
      * Q 值較低者（後 20 名，按 Q 值從低到高排序）
    - 欄位包含：立委、Q值、過濾統計、社群分佈、邊分佈等完整資訊

================================================================================
📊 與其他版本的差異
================================================================================

此版本（選項 B）vs 選項 A（yt_modularity.py）：
- 選項 A：分別計算 POSITIVE 和 NEGATIVE 社群的凝聚力（單一社群相對於整個網路）
- 選項 B：計算 POSITIVE vs NEGATIVE 的雙社群分離度（真正的雙社群 Modularity）

NEW 邏輯版本 vs 舊版本：
- 新增：過濾機器人用戶（基於發言次數統計）
- 新增：過濾語義相似留言（基於 Hugging Face 文本相似度）
- 新增：詳細的過濾統計資訊輸出
- 新增：Modularity 計算步驟的詳細標註

================================================================================
🔧 使用方式（需於 venv 中執行）
================================================================================

基本使用：
  python -m analytics.threads_modularity_full

指定目標立委：
  python -m analytics.threads_modularity_full --targets 羅智強 鄭麗文

指定輸出檔案：
  python -m analytics.threads_modularity_full --output custom_output.csv

================================================================================
📝 重要說明
================================================================================

1. 情感標籤定義：
   - POSITIVE = 反對罷免 = 與立委同一立場
   - NEGATIVE = 支持罷免
   - NEUTRAL = 中立

2. 建圖邏輯：
   - 記錄所有用戶的互動（POSITIVE/NEGATIVE/NEUTRAL），不限制只記錄 POSITIVE
   - 社群劃分基於情感標籤（POSITIVE/NEGATIVE/NEUTRAL），不是演算法

3. Modularity 計算：
   - 此版本計算「真正的雙社群 Modularity」，可反映「支持 vs 反對」的對立程度
   - 完全手動計算，不使用 NetworkX 的 modularity 函數

4. 過濾機制（NEW）：
   - 機器人過濾：使用平均值 + 3標準差作為閾值
   - 相似留言過濾：使用 Hugging Face sentence-transformers（需安裝）
   - 如果 sentence-transformers 未安裝，會跳過相似留言檢測，不影響其他功能

5. 依賴套件：
   - 必需：networkx, pymongo
   - 可選：sentence-transformers, scikit-learn（用於文本相似度檢測）

詳細公式說明請參考 modularity_formula_explanation.md
"""

import csv
import json
import logging
import os
import statistics
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Any, Tuple, Optional, Set

# 嘗試導入 pandas 和 openpyxl（用於創建多分頁 Excel）
try:
    import pandas as pd
    PANDAS_AVAILABLE = True
except ImportError:
    PANDAS_AVAILABLE = False
    logger.warning("pandas 未安裝，將使用 CSV 格式輸出。安裝方式：pip install pandas openpyxl")

# 嘗試導入 sentence-transformers（用於文本相似度檢測）
try:
    from sentence_transformers import SentenceTransformer
    import numpy as np
    from sklearn.metrics.pairwise import cosine_similarity
    SENTENCE_TRANSFORMERS_AVAILABLE = True
except ImportError:
    SENTENCE_TRANSFORMERS_AVAILABLE = False
    # logger 尚未初始化，稍後在類別中處理

# 取得專案根目錄（backend 的上一層）
_current_file = Path(__file__).resolve()
# 從 backend/analytics/scripts/threads_modularity_full.py 往上 4 層到專案根目錄
_project_root = _current_file.parent.parent.parent.parent  # scripts -> analytics -> backend -> project_root

try:
    import networkx as nx
except Exception as e:
    raise RuntimeError("需要安裝 networkx 才能計算 modularity，請在 venv 中執行: pip install networkx") from e

try:
    from pymongo import MongoClient
except Exception as e:
    raise RuntimeError("需要安裝 pymongo 以讀取 MongoDB，請在 venv 中執行: pip install pymongo") from e


logger = logging.getLogger(__name__)


class ThreadsModularityAnalyzerFull:
    """
    Threads Modularity 計算器（選項 B：記錄所有用戶互動，計算真正的雙社群 Modularity）
    
    功能：
    - 從 Threads JSON 檔案讀取貼文和回覆資料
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
            # 使用預設路徑：專案根目錄/backend/backups/data/threads
            backup_dir = _project_root / "backend" / "backups" / "data" / "threads"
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
        
        # 文本相似度檢測模型（可選）
        self.similarity_model = None
        if SENTENCE_TRANSFORMERS_AVAILABLE:
            try:
                # 使用中文語義相似度模型（paraphrase-multilingual-MiniLM-L12-v2 支援中文）
                logger.info("正在載入文本相似度檢測模型...")
                self.similarity_model = SentenceTransformer('paraphrase-multilingual-MiniLM-L12-v2')
                logger.info("文本相似度檢測模型載入完成")
            except Exception as e:
                logger.warning(f"無法載入文本相似度檢測模型: {e}，將跳過相似留言檢測")
                self.similarity_model = None
        else:
            logger.warning("sentence-transformers 未安裝，將跳過文本相似度檢測功能。"
                          "安裝方式：pip install sentence-transformers scikit-learn")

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
        query: Dict[str, Any] = {"platform": "threads"}
        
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

    def _load_threads_json_files(self, targets: Optional[List[str]] = None, target_type: str = "legislator") -> Tuple[List[Dict[str, Any]], Dict[str, str]]:
        """
        從 JSON 檔案讀取 Threads 資料
        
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
        # 建立資料目錄路徑
        # 如果 target_type 是 legislator，先檢查 legislator 子目錄，如果沒有則使用根目錄
        if target_type == "legislator":
            legislator_subdir = self.backup_dir / "legislator"
            if legislator_subdir.exists() and any(legislator_subdir.glob("*.json")):
                data_dir = legislator_subdir
                logger.info(f"使用 legislator 子目錄: {data_dir}")
            else:
                # 如果 legislator 子目錄不存在或為空，使用根目錄
                data_dir = self.backup_dir
                logger.info(f"legislator 子目錄不存在或為空，使用根目錄: {data_dir}")
        else:
            data_dir = self.backup_dir / target_type
        
        logger.debug(f"嘗試讀取資料目錄: {data_dir} (絕對路徑: {data_dir.resolve()})")
        
        # 檢查目錄是否存在
        if not data_dir.exists():
            logger.warning(f"資料目錄不存在: {data_dir}")
            logger.warning(f"絕對路徑: {data_dir.resolve()}")
            logger.warning(f"請確認路徑是否正確，或使用 --backup-dir 指定正確的路徑")
            return [], {}

        all_data: List[Dict[str, Any]] = []  # 儲存所有貼文資料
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

    def _detect_similar_comments(
        self,
        threads_data: List[Dict[str, Any]],
        similarity_threshold: float = 0.85,
    ) -> Tuple[Set[Tuple[str, int]], List[Dict[str, Any]]]:
        """
        檢測語義相似的貼文（即使來自不同用戶）
        
        參數：
        - threads_data: Threads 貼文資料列表
        - similarity_threshold: 相似度閾值（0-1），超過此值視為相似貼文
        
        返回值：
        - (需要過濾的留言集合, 被過濾留言的詳細資訊列表)
          - 留言集合：{(影片網址, 留言索引), ...}
          - 詳細資訊：[{用戶名, 留言內容, 過濾原因, 相似度}, ...]
        
        功能：
        - 使用 Hugging Face sentence-transformers 計算留言的語義相似度
        - 檢測相似度超過閾值的留言群組
        - 保留每個相似群組中最早出現的留言，過濾其他相似留言
        """
        if not self.similarity_model:
            logger.debug("文本相似度檢測模型未載入，跳過相似留言檢測")
            return set(), []
        
        # 收集所有留言內容和位置資訊（包含用戶名）
        comments_with_info = []  # [(留言內容, 影片網址, 留言索引, 用戶名), ...]
        
        for post in threads_data:
            # 檢查數據格式
            has_main_post_format = "主貼文" in post
            has_flat_format = "is_reply" in post or ("url" in post and "user" in post)
            
            if has_main_post_format:
                # 格式 1：新格式
                post_url = post.get("threads_post_url", "")
                main_post = post.get("主貼文", {})
                
                if not main_post:
                    continue
                
                # 取得貼文內容和用戶名
                comment_text = main_post.get("內容", "").strip()
                user_name = main_post.get("用戶", "").strip()
                if not comment_text or len(comment_text) < 2:  # 太短的貼文跳過
                    continue
                
                comments_with_info.append((comment_text, post_url, 0, user_name))
            
            elif has_flat_format:
                # 格式 2：舊格式
                post_url = post.get("url", "")
                is_reply = post.get("is_reply", False)
                
                if is_reply:
                    continue  # 只處理主貼文，不處理回覆
                
                comment_text = post.get("content", "").strip()
                user_name = post.get("user", "").strip()
                if not comment_text or len(comment_text) < 2:  # 太短的貼文跳過
                    continue
                
                comments_with_info.append((comment_text, post_url, 0, user_name))
        
        if len(comments_with_info) < 2:
            return set(), []
        
        logger.info(f"開始檢測相似留言，共 {len(comments_with_info)} 條留言...")
        
        # 提取所有留言文本
        comment_texts = [info[0] for info in comments_with_info]
        
        # 計算所有留言的語義向量
        logger.info(f"正在計算語義向量（共 {len(comment_texts)} 條留言）...")
        try:
            embeddings = self.similarity_model.encode(comment_texts, show_progress_bar=True, batch_size=32)
            logger.info(f"語義向量計算完成，向量維度: {embeddings.shape}")
        except Exception as e:
            logger.warning(f"計算語義向量失敗: {e}，跳過相似留言檢測")
            return set(), []
        
        # 🔹 使用批次計算相似度，避免一次性計算整個矩陣（記憶體友好）
        # 批次大小：每次計算 1000 個留言的相似度
        BATCH_SIZE = 1000
        logger.info(f"使用批次計算相似度（批次大小: {BATCH_SIZE}），避免記憶體不足...")
        
        # 定義相反的關鍵詞對（如果兩個留言包含相反的關鍵詞，不視為相似）
        opposite_keywords = [
            ("支持", "反對"), ("贊成", "反對"), ("同意", "不同意"),
            ("贊同", "反對"), ("擁護", "反對"), ("挺", "反"),
            ("支持罷免", "反對罷免"), ("贊成罷免", "反對罷免"),
        ]
        
        def has_opposite_sentiment(text1: str, text2: str) -> bool:
            """檢查兩個留言是否包含相反的立場關鍵詞"""
            for pos_word, neg_word in opposite_keywords:
                # 如果一個留言包含正面詞，另一個包含負面詞，視為相反立場
                if (pos_word in text1 and neg_word in text2) or (pos_word in text2 and neg_word in text1):
                    return True
            return False
        
        # 找出相似留言群組
        filtered_comments = set()
        filtered_comments_details = []  # 被過濾留言的詳細資訊
        
        # 使用簡單的群組標記來找出相似留言群組
        visited = set()
        total_pairs = len(comments_with_info) * (len(comments_with_info) - 1) // 2
        checked_pairs = 0
        
        logger.info(f"開始比對相似留言（共需檢查約 {total_pairs:,} 個留言對）...")
        
        # 🔹 批次計算相似度，避免一次性計算整個矩陣
        for i in range(len(comments_with_info)):
            if i in visited:
                continue
            
            # 每處理 100 個留言，顯示進度
            if i % 100 == 0:
                progress = (i / len(comments_with_info)) * 100
                logger.info(f"相似留言檢測進度: {i}/{len(comments_with_info)} ({progress:.1f}%)")
            
            # 找出與留言 i 相似的所有留言
            similar_indices = []
            comment_i_text = comments_with_info[i][0]  # 取得留言 i 的內容
            embedding_i = embeddings[i:i+1]  # 取得留言 i 的向量（保持 2D 形狀）
            
            # 批次計算相似度：每次處理 BATCH_SIZE 個留言
            for batch_start in range(i + 1, len(comments_with_info), BATCH_SIZE):
                batch_end = min(batch_start + BATCH_SIZE, len(comments_with_info))
                batch_indices = list(range(batch_start, batch_end))
                
                # 計算當前批次與留言 i 的相似度
                batch_embeddings = embeddings[batch_start:batch_end]
                batch_similarities = cosine_similarity(embedding_i, batch_embeddings)[0]  # 取得一維陣列
                
                # 檢查批次中的每個留言
                for local_idx, j in enumerate(batch_indices):
                    checked_pairs += 1
                    
                    # 每檢查 50,000 個留言對，顯示進度
                    if checked_pairs % 50000 == 0:
                        progress = (checked_pairs / total_pairs) * 100
                        logger.info(f"相似度比對進度: {checked_pairs:,}/{total_pairs:,} ({progress:.1f}%)")
                    
                    similarity_score = batch_similarities[local_idx]
                    
                    if similarity_score >= similarity_threshold:
                        comment_j_text = comments_with_info[j][0]  # 取得留言 j 的內容
                        
                        # 🔹 檢查是否為相反立場（如果相反，即使相似度高也不視為相似）
                        if has_opposite_sentiment(comment_i_text, comment_j_text):
                            logger.debug(f"跳過相反立場的留言對：'{comment_i_text[:30]}...' vs '{comment_j_text[:30]}...' "
                                       f"(相似度: {similarity_score:.3f})")
                            continue
                        
                        similar_indices.append((j, similarity_score))  # 記錄相似度
                        visited.add(j)
            
            # 如果有相似留言，建立群組
            if similar_indices:
                # 保留最早的留言（索引最小的），過濾其他相似留言
                all_similar = [i] + [idx for idx, _ in similar_indices]
                representative = min(all_similar)  # 代表留言（保留）
                to_filter = [(idx, sim) for idx, sim in [(i, 1.0)] + similar_indices if idx != representative]
                
                # 取得代表留言的資訊
                rep_comment_text, rep_video_url, _, rep_user = comments_with_info[representative]
                
                # 記錄要過濾的留言位置和詳細資訊
                for idx, similarity_score in to_filter:
                    comment_text, video_url, comment_idx, user_name = comments_with_info[idx]
                    filtered_comments.add((video_url, comment_idx))
                    
                    # 記錄詳細資訊
                    filtered_comments_details.append({
                        "用戶名": user_name,
                        "留言內容": comment_text,
                        "過濾原因": "語義相似留言",
                        "相似度": f"{similarity_score:.3f}",
                        "代表留言用戶": rep_user,
                        "代表留言內容": rep_comment_text[:100],  # 限制長度
                        "貼文網址": post_url,
                    })
                
                logger.debug(f"發現相似留言群組：代表留言索引={representative}, "
                           f"相似留言數={len(similar_indices)}, "
                           f"代表留言內容={rep_comment_text[:50]}...")
        
        logger.info(f"相似留言檢測完成：發現 {len(filtered_comments)} 條相似留言需要過濾")
        
        return filtered_comments, filtered_comments_details

    def _detect_and_filter_spam(
        self,
        threads_data: List[Dict[str, Any]],
        post_to_legislator: Dict[str, str],
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """
        檢測並過濾機器人或大量重複發言
        
        參數：
        - threads_data: Threads 貼文資料列表
        - post_to_legislator: 貼文網址 -> 立委名稱 的映射
        
        返回值：
        - (過濾後的資料列表, 統計資訊字典)
          - 統計資訊包含：總留言數、有效留言數、過濾的用戶數等
        
        過濾邏輯：
        1. 統計每個用戶的發言次數（主留言 + 回覆）
        2. 計算所有用戶發言次數的平均值和標準差
        3. 使用平均值 + 3標準差作為閾值
        4. 移除發言次數超過閾值的用戶（視為機器人或重複發言）
        """
        # 統計每個用戶的發言次數
        user_comment_count: Counter = Counter()
        total_comments = 0
        total_replies = 0
        
        # 遍歷所有貼文，統計用戶發言次數
        for post in threads_data:
            # 檢查數據格式
            has_main_post_format = "主貼文" in post
            has_flat_format = "is_reply" in post or ("url" in post and "user" in post)
            
            if has_main_post_format:
                # 格式 1：新格式（主貼文 + 回覆）
                post_url = post.get("threads_post_url", "")
                legislator_name = post_to_legislator.get(post_url)
                
                if not legislator_name:
                    continue
                
                main_post = post.get("主貼文", {})
                if not main_post:
                    continue
                
                main_user_raw = main_post.get("用戶", "").strip()
                main_user = self._normalize_username(main_user_raw)
                
                if not main_user:
                    continue
                
                # 統計主貼文
                user_comment_count[main_user] += 1
                total_comments += 1
                
                # 統計回覆
                replies = post.get("回覆", [])
                for reply in replies:
                    reply_user_raw = reply.get("用戶", "").strip()
                    reply_user = self._normalize_username(reply_user_raw)
                    
                    if reply_user:
                        user_comment_count[reply_user] += 1
                        total_replies += 1
            
            elif has_flat_format:
                # 格式 2：舊格式（扁平結構）
                post_url = post.get("url", "")
                legislator_name = post_to_legislator.get(post_url)
                
                if not legislator_name:
                    continue
                
                is_reply = post.get("is_reply", False)
                user_raw = post.get("user", "").strip()
                user = self._normalize_username(user_raw)
                
                if not user:
                    continue
                
                if is_reply:
                    # 回覆
                    user_comment_count[user] += 1
                    total_replies += 1
                else:
                    # 主貼文
                    user_comment_count[user] += 1
                    total_comments += 1
        
        # 計算統計資訊
        if len(user_comment_count) == 0:
            return threads_data, {
                "total_comments": 0,
                "total_replies": 0,
                "total_users": 0,
                "valid_comments": 0,
                "valid_replies": 0,
                "valid_users": 0,
                "filtered_users": 0,
                "mean_comments": 0.0,
                "std_comments": 0.0,
                "threshold": 0.0,
            }
        
        # 取得所有用戶的發言次數列表
        comment_counts = list(user_comment_count.values())
        
        # 計算平均值和標準差
        mean_comments = statistics.mean(comment_counts)
        std_comments = statistics.stdev(comment_counts) if len(comment_counts) > 1 else 0.0
        
        # 計算閾值：平均值 + 3標準差
        threshold = mean_comments + 3 * std_comments
        
        # 找出需要過濾的用戶（發言次數超過閾值）
        spam_users = {user for user, count in user_comment_count.items() if count > threshold}
        
        # 記錄被過濾用戶的詳細資訊
        filtered_users_details = []
        for user, count in user_comment_count.items():
            if count > threshold:
                filtered_users_details.append({
                    "用戶名": user,
                    "發言次數": count,
                    "過濾原因": f"發言次數超過閾值（{threshold:.2f}）",
                    "平均值": f"{mean_comments:.2f}",
                    "標準差": f"{std_comments:.2f}",
                })
        
        logger.info(f"重複發言檢測：總用戶數={len(user_comment_count)}, "
                   f"平均發言數={mean_comments:.2f}, 標準差={std_comments:.2f}, "
                   f"閾值={threshold:.2f}, 過濾用戶數={len(spam_users)}")
        
        # 🔹 步驟 2：檢測語義相似的貼文（即使來自不同用戶）
        # 例如：「加油」、「市場加油」、「要加油」這種相似貼文
        similar_comments_to_filter, similar_comments_details = self._detect_similar_comments(threads_data, similarity_threshold=0.85)
        logger.info(f"相似留言檢測：發現 {len(similar_comments_to_filter)} 條相似留言需要過濾")
        
        # 過濾資料：移除被標記為機器人的用戶的留言和回覆，以及相似留言
        filtered_data = []
        valid_comments = 0
        valid_replies = 0
        filtered_similar_comments = 0
        
        # 記錄被過濾的留言詳細資訊（機器人用戶的留言）
        filtered_comments_by_spam_users = []
        
        for post in threads_data:
            # 檢查數據格式
            has_main_post_format = "主貼文" in post
            has_flat_format = "is_reply" in post or ("url" in post and "user" in post)
            
            if has_main_post_format:
                # 格式 1：新格式
                post_url = post.get("threads_post_url", "")
                legislator_name = post_to_legislator.get(post_url)
                
                if not legislator_name:
                    continue
                
                main_post = post.get("主貼文", {})
                if not main_post:
                    continue
                
                # 檢查是否為相似貼文（需要過濾）
                if (post_url, 0) in similar_comments_to_filter:
                    filtered_similar_comments += 1
                    logger.debug(f"過濾相似貼文：貼文={post_url}")
                    continue
                
                main_user_raw = main_post.get("用戶", "").strip()
                main_user = self._normalize_username(main_user_raw)
                comment_text = main_post.get("內容", "").strip()
                
                # 如果主貼文者是機器人，跳過整個貼文
                if main_user in spam_users:
                    # 記錄被過濾的貼文資訊
                    filtered_comments_by_spam_users.append({
                        "用戶名": main_user,
                        "留言內容": comment_text,
                        "過濾原因": f"機器人用戶（發言{user_comment_count[main_user]}次，超過閾值{threshold:.2f}）",
                        "發言次數": user_comment_count[main_user],
                        "貼文網址": post_url,
                    })
                    continue
                
                # 過濾回覆：移除機器人的回覆
                replies = post.get("回覆", [])
                filtered_replies = []
                
                for reply in replies:
                    reply_user_raw = reply.get("用戶", "").strip()
                    reply_user = self._normalize_username(reply_user_raw)
                    
                    # 只保留非機器人的回覆
                    if reply_user and reply_user not in spam_users:
                        filtered_replies.append(reply)
                        valid_replies += 1
                
                # 建立過濾後的貼文資料
                filtered_post = post.copy()
                filtered_post["主貼文"] = main_post
                filtered_post["回覆"] = filtered_replies
                filtered_data.append(filtered_post)
                valid_comments += 1
            
            elif has_flat_format:
                # 格式 2：舊格式
                post_url = post.get("url", "")
                legislator_name = post_to_legislator.get(post_url)
                
                if not legislator_name:
                    continue
                
                is_reply = post.get("is_reply", False)
                user_raw = post.get("user", "").strip()
                user = self._normalize_username(user_raw)
                comment_text = post.get("content", "").strip()
                
                if not user:
                    continue
                
                if is_reply:
                    # 回覆：只保留非機器人的回覆
                    if user not in spam_users:
                        filtered_data.append(post)
                        valid_replies += 1
                else:
                    # 主貼文：檢查是否為相似貼文
                    if (post_url, 0) in similar_comments_to_filter:
                        filtered_similar_comments += 1
                        logger.debug(f"過濾相似貼文：貼文={post_url}")
                        continue
                    
                    # 如果主貼文者是機器人，跳過整個貼文
                    if user in spam_users:
                        filtered_comments_by_spam_users.append({
                            "用戶名": user,
                            "留言內容": comment_text,
                            "過濾原因": f"機器人用戶（發言{user_comment_count[user]}次，超過閾值{threshold:.2f}）",
                            "發言次數": user_comment_count[user],
                            "貼文網址": post_url,
                        })
                        continue
                    
                    # 保留主貼文
                    filtered_data.append(post)
                    valid_comments += 1
        
        # 合併所有被過濾的留言詳細資訊（機器人用戶 + 相似留言）
        all_filtered_comments_details = filtered_comments_by_spam_users + similar_comments_details
        
        # 統計資訊
        stats = {
            "total_comments": total_comments,
            "total_replies": total_replies,
            "total_users": len(user_comment_count),
            "valid_comments": valid_comments,
            "valid_replies": valid_replies,
            "valid_users": len(user_comment_count) - len(spam_users),
            "filtered_users": len(spam_users),
            "filtered_similar_comments": filtered_similar_comments,  # 過濾的相似留言數
            "mean_comments": mean_comments,
            "std_comments": std_comments,
            "threshold": threshold,
            # 詳細過濾資訊（用於 Excel 輸出）
            "filtered_users_details": filtered_users_details,  # 被過濾用戶的詳細資訊
            "filtered_comments_details": all_filtered_comments_details,  # 被過濾留言的詳細資訊
        }
        
        logger.info(f"過濾結果：總留言數={total_comments}, 有效留言數={valid_comments}, "
                   f"總回覆數={total_replies}, 有效回覆數={valid_replies}, "
                   f"總用戶數={len(user_comment_count)}, 有效用戶數={stats['valid_users']}, "
                   f"過濾機器人用戶數={len(spam_users)}, 過濾相似留言數={filtered_similar_comments}")
        
        return filtered_data, stats

    def _build_reply_graph(
        self,
        threads_data: List[Dict[str, Any]],
        post_to_legislator: Dict[str, str],
    ) -> Tuple[nx.Graph, Dict[str, str]]:
        """
        建立貼文回覆關係圖（正確的網絡模型：只有用戶和貼文節點）
        
        參數：
        - threads_data: Threads 貼文資料列表（包含主貼文和回覆）
        - post_to_legislator: 貼文網址 -> 立委名稱 的映射（僅用於分類，不作為節點）
        
        返回值：
        - (graph, node_sentiments)
          - graph: NetworkX 無向圖，節點是用戶名和貼文ID，邊是互動關係（帶權重）
          - node_sentiments: 用戶節點 -> 情感標籤 的映射（貼文節點沒有情感標籤）
        
        建圖邏輯（正確的 SNA 模型）：
        1. 節點類型：
           - 用戶節點（user）：所有留言和回覆的用戶
           - 貼文節點（post）：使用 post_url 作為節點ID
           - ❌ 不包含立委節點（立委只是分類標籤）
        
        2. 邊的類型：
           - (A) user → post：用戶在貼文下留言（權重 = 該用戶在該貼文的留言次數）
           - (B) user → user：用戶之間的回覆行為（權重 = 回覆次數）
        
        3. 邊的權重：如果兩個節點之間有多條邊，權重會累加
        
        意義：
        - 可以看到 POSITIVE 內部的互動（同溫層）
        - 可以看到 NEGATIVE 內部的互動（同溫層）
        - 可以看到跨社群的互動（對立互動）
        - Q > 0：同立場用戶傾向彼此互動（分群明顯）
        - Q ≈ 0：互動是隨機的（沒有明顯分群）
        - Q < 0：對立陣營反而常互嗆（POSITIVE 常與 NEGATIVE 互動）
        """
        # 建立無向圖（Graph），用於表示用戶和貼文之間的互動關係
        graph = nx.Graph()
        # 儲存每個用戶節點的情感標籤：{用戶名稱: 情感標籤}
        # 注意：貼文節點沒有情感標籤
        node_sentiments: Dict[str, str] = {}

        # 遍歷所有貼文
        for post in threads_data:
            # 檢查數據格式：是否有「主貼文」欄位（新格式）或「is_reply」欄位（舊格式）
            has_main_post_format = "主貼文" in post
            has_flat_format = "is_reply" in post or "url" in post
            
            if has_main_post_format:
                # 格式 1：新格式（主貼文 + 回覆）
                post_url = post.get("threads_post_url", "")
                if not post_url:
                    continue
                
                # 使用 post_url 作為貼文節點ID（例如：post:https://threads.net/...）
                post_node_id = f"post:{post_url}"
                
                # 貼文節點加入圖中（貼文節點不需要情感標籤）
                if not graph.has_node(post_node_id):
                    graph.add_node(post_node_id)
                
                # 取得該貼文的主貼文資料
                main_post = post.get("主貼文", {})
                if not main_post:
                    continue

                # 取得主貼文者的用戶名
                main_user_raw = main_post.get("用戶", "").strip()
                main_user = self._normalize_username(main_user_raw)
                
                if not main_user:
                    continue

                # 取得主貼文者的情感標籤（找不到用戶不預設為 NEUTRAL）
                main_sentiment = self._get_user_sentiment(main_user_raw)
                if main_sentiment:
                    node_sentiments[main_user] = main_sentiment
                
                # 所有用戶都加入圖中作為節點（不論情感標籤）
                if not graph.has_node(main_user):
                    graph.add_node(main_user)

                # 🔹 規則 1：用戶 → 貼文（用戶在貼文下留言）
                # 權重 = 該用戶在該貼文的留言次數（這裡每次留言權重+1）
                if graph.has_edge(main_user, post_node_id):
                    graph[main_user][post_node_id]["weight"] += 1
                else:
                    graph.add_edge(main_user, post_node_id, weight=1)

                # 處理該貼文的所有回覆
                replies = post.get("回覆", [])
                for reply in replies:
                    reply_user_raw = reply.get("用戶", "").strip()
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
                    # 回覆者 → 主貼文者（建立有向邊，但圖是無向的，所以會自動變成雙向）
                    if reply_user != main_user:
                        # 如果邊已存在，權重加 1；否則建立新邊，權重為 1
                        if graph.has_edge(reply_user, main_user):
                            graph[reply_user][main_user]["weight"] += 1
                        else:
                            graph.add_edge(reply_user, main_user, weight=1)
            
            elif has_flat_format:
                # 格式 2：舊格式（扁平結構，用 is_reply 區分）
                post_url = post.get("url", "")
                if not post_url:
                    continue
                
                # 使用 post_url 作為貼文節點ID
                post_node_id = f"post:{post_url}"
                
                # 貼文節點加入圖中（貼文節點不需要情感標籤）
                if not graph.has_node(post_node_id):
                    graph.add_node(post_node_id)
                
                is_reply = post.get("is_reply", False)
                user_raw = post.get("user", "").strip()
                user = self._normalize_username(user_raw)
                
                if not user:
                    continue
                
                # 取得用戶的情感標籤
                user_sentiment = self._get_user_sentiment(user_raw)
                if user_sentiment:
                    node_sentiments[user] = user_sentiment
                
                # 所有用戶都加入圖中作為節點
                if not graph.has_node(user):
                    graph.add_node(user)
                
                if not is_reply:
                    # 主貼文：用戶 → 貼文
                    if graph.has_edge(user, post_node_id):
                        graph[user][post_node_id]["weight"] += 1
                    else:
                        graph.add_edge(user, post_node_id, weight=1)
                else:
                    # 回覆：需要找到主貼文者
                    # 在扁平格式中，同一個 url 下的 is_reply=False 的項目是主貼文
                    # 我們需要找到同 url 的主貼文者
                    main_post_user = None
                    for other_post in threads_data:
                        if (other_post.get("url") == post_url and 
                            not other_post.get("is_reply", False)):
                            main_post_user_raw = other_post.get("user", "").strip()
                            main_post_user = self._normalize_username(main_post_user_raw)
                            break
                    
                    if main_post_user and main_post_user != user:
                        # 回覆者與主貼文者建立邊（用戶 → 用戶）
                        if graph.has_edge(user, main_post_user):
                            graph[user][main_post_user]["weight"] += 1
                        else:
                            graph.add_edge(user, main_post_user, weight=1)
            else:
                # 未知格式，跳過
                continue

        return graph, node_sentiments

    @staticmethod
    def _compute_modularity_by_sentiment(
        graph: nx.Graph,
        node_sentiments: Dict[str, str]
    ) -> Tuple[float, float, Dict[str, List[str]], Dict[str, int]]:
        """
        手動計算真正的雙社群 Modularity（POSITIVE vs NEGATIVE）
        
        參數：
        - graph: NetworkX 無向圖，包含用戶和貼文節點的互動關係
        - node_sentiments: 用戶節點 -> 情感標籤 的映射（貼文節點沒有情感標籤）
        
        返回值：
        - (modularity 值, 矩陣密度, 按社群分組的節點列表, 邊分佈統計)
          - modularity 值：Q 值，範圍通常在 -1 到 1 之間（只分群用戶，不包含貼文節點）
          - 矩陣密度：實際用戶-用戶邊數 / 最大可能用戶-用戶邊數
          - 按社群分組的節點列表：{情感標籤: [用戶節點列表]}（不包含貼文節點）
          - 邊分佈統計：{邊類型: 數量}（只統計用戶-用戶邊）
        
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

        # 過濾出用戶節點（排除貼文節點）
        # 貼文節點的ID格式為 "post:..." 或包含 "post" 關鍵字
        user_nodes = {node for node in graph.nodes() if not str(node).startswith("post:")}
        
        # 計算總邊數 m（權重總和）
        # 只考慮用戶-用戶邊的權重（排除用戶-貼文邊和貼文-貼文邊）
        # 因為 modularity 只分群用戶，不考慮貼文節點
        total_weight = 0
        for u, v, data in graph.edges(data=True):
            u_is_post = str(u).startswith("post:")
            v_is_post = str(v).startswith("post:")
            if not u_is_post and not v_is_post:  # 只計算用戶-用戶邊
                total_weight += data.get('weight', 1)
        m = total_weight

        # 根據情感標籤將用戶節點劃分為不同社群（只考慮用戶節點，不考慮貼文節點）
        positive_community = {node for node in user_nodes if node_sentiments.get(node) == "POSITIVE"}
        negative_community = {node for node in user_nodes if node_sentiments.get(node) == "NEGATIVE"}
        neutral_community = {node for node in user_nodes if node_sentiments.get(node) == "NEUTRAL"}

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
        # 注意：只考慮用戶-用戶邊和用戶-貼文邊（但貼文節點不參與 modularity 計算）
        for u, v, data in graph.edges(data=True):
            weight = data.get('weight', 1)  # 邊的權重
            
            # 跳過貼文-貼文邊（不應該存在，但以防萬一）
            u_is_post = str(u).startswith("post:")
            v_is_post = str(v).startswith("post:")
            if u_is_post and v_is_post:
                continue  # 跳過貼文-貼文邊
            
            # 如果一邊是貼文節點，另一邊是用戶，則該邊不參與 modularity 計算
            # 因為 modularity 只分群用戶，不考慮貼文
            if u_is_post or v_is_post:
                # 這是用戶-貼文邊，不參與 modularity 計算，但可以統計
                continue
            
            # 兩個都是用戶節點，參與 modularity 計算
            u_sentiment = node_sentiments.get(u)  # 節點 u 的情感標籤
            v_sentiment = node_sentiments.get(v)  # 節點 v 的情感標籤
            
            # 分類邊的類型（只考慮用戶-用戶邊）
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

        # ============================================================
        # 🔹 Modularity (Q) 計算步驟詳解
        # ============================================================
        # 公式：Q = (1/2m) × Σ [A_uv - (k_u × k_v)/(2m)] × δ(c_u, c_v)
        # 
        # 計算原理：
        # 1. A_uv：邊 (u, v) 的實際權重（實際互動次數）
        # 2. (k_u × k_v)/(2m)：在隨機圖中，邊 (u, v) 的預期權重
        #    - k_u, k_v：節點 u 和 v 的度數（連接的邊權重總和）
        #    - m：總邊權重
        # 3. A_uv - (k_u × k_v)/(2m)：實際與預期的差異
        # 4. δ(c_u, c_v)：Kronecker Delta 函數
        #    - = 1 當 u 和 v 屬於同一社群（都是 POSITIVE 或都是 NEGATIVE）
        #    - = 0 當 u 和 v 屬於不同社群或包含 NEUTRAL/找不到標籤
        # 5. 只累加同社群邊的貢獻（δ = 1）
        # 6. 最後除以 (2m) 正規化
        #
        # Q 值意義：
        # - Q > 0：同立場用戶傾向彼此互動（分群明顯，同溫層效應）
        # - Q ≈ 0：互動接近隨機分布
        # - Q < 0：對立陣營反而常互嗆（POSITIVE 常與 NEGATIVE 互動）
        # ============================================================
        
        if m == 0:
            # 如果沒有邊，Modularity 為 0
            modularity_value = 0.0
            logger.info("Modularity 計算：沒有邊，Q = 0")
        elif len(communities) == 1:
            # 只有一個社群，無法計算分離度（需要至少兩個社群）
            modularity_value = 0.0
            logger.info("Modularity 計算：只有一個社群，無法計算分離度，Q = 0")
        else:
            # ========== 步驟 1：計算所有用戶節點的度數 ==========
            # 度數 k_i = 節點 i 連接的所有用戶-用戶邊的權重總和
            # 注意：只計算用戶-用戶邊，不計算用戶-貼文邊（因為 modularity 只分群用戶）
            node_degrees = {}
            for node in user_nodes:  # 只計算用戶節點的度數
                # 計算該節點連接的所有用戶-用戶邊的權重總和
                degree = 0
                for neighbor in graph.neighbors(node):
                    # 只計算與其他用戶節點的邊（排除貼文節點）
                    if not str(neighbor).startswith("post:"):
                        edge_data = graph.get_edge_data(node, neighbor)
                        if edge_data:
                            degree += edge_data.get('weight', 1)
                node_degrees[node] = degree
            
            logger.debug(f"Modularity 計算：已計算 {len(node_degrees)} 個節點的度數")
            
            # ========== 步驟 2：手動計算 Q 值 ==========
            # 遍歷所有邊，累加每條邊對 Q 值的貢獻
            q_sum = 0.0
            edge_count = 0
            same_community_edges = 0
            
            for u, v, data in graph.edges(data=True):
                edge_count += 1
                weight = data.get('weight', 1)  # 邊的實際權重 A_uv
                u_sentiment = node_sentiments.get(u)
                v_sentiment = node_sentiments.get(v)
                
                # ========== 步驟 2.1：計算 δ(c_u, c_v) ==========
                # δ = 1 如果同社群（都是 POSITIVE 或都是 NEGATIVE）
                # 注意：找不到情感標籤的用戶或 NEUTRAL 與其他社群互動時，δ = 0
                if u_sentiment and v_sentiment and u_sentiment == v_sentiment and u_sentiment in ["POSITIVE", "NEGATIVE"]:
                    delta = 1.0  # 同社群
                    same_community_edges += 1
                else:
                    delta = 0.0  # 不同社群或包含 NEUTRAL/找不到標籤
                
                # ========== 步驟 2.2：計算期望值 ==========
                # 期望值 = (k_u × k_v) / (2m)
                # 這是在隨機圖中，兩個節點之間預期會有的邊權重
                k_u = node_degrees.get(u, 0)  # 節點 u 的度數
                k_v = node_degrees.get(v, 0)  # 節點 v 的度數
                expected = (k_u * k_v) / (2 * m) if m > 0 else 0.0
                
                # ========== 步驟 2.3：累加貢獻 ==========
                # 貢獻 = (實際權重 - 預期權重) × δ
                # 只有同社群的邊才會貢獻（δ = 1）
                contribution = (weight - expected) * delta
                q_sum += contribution
            
            # ========== 步驟 3：正規化得到最終 Q 值 ==========
            # Q = q_sum / (2m)
            modularity_value = q_sum / (2 * m) if m > 0 else 0.0
            
            logger.info(f"Modularity 計算完成：總邊數={edge_count}, 同社群邊數={same_community_edges}, "
                       f"q_sum={q_sum:.6f}, m={m:.1f}, Q={modularity_value:.6f}")

        # 計算矩陣密度（實際用戶-用戶邊數 / 最大可能用戶-用戶邊數）
        # 用於評估用戶網絡的連通程度
        # 只考慮用戶節點，不考慮貼文節點
        n_user_nodes = len(user_nodes)
        # 計算實際的用戶-用戶邊數
        user_user_edges = sum(1 for u, v in graph.edges() 
                             if not str(u).startswith("post:") and not str(v).startswith("post:"))
        max_possible_edges = n_user_nodes * (n_user_nodes - 1) / 2  # 完全圖的邊數（只考慮用戶）
        matrix_density = user_user_edges / max_possible_edges if max_possible_edges > 0 else 0.0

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
        legislator_posts: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        分析單一立委的資料
        
        參數：
        - legislator_name: 立委名稱
        - legislator_posts: 該立委的所有貼文資料列表
        
        返回值：
        - 包含分析結果的字典，包含：
          - Modularity 值、節點數、邊數、社群分佈、邊分佈統計等
        
        功能：
        - 建立該立委的互動圖
        - 計算 Modularity 值
        - 統計社群分佈和邊分佈
        - 計算各種比例指標
        """
        # 建立 貼文網址 -> 立委名稱 的映射（用於建圖時識別貼文屬於哪位立委）
        # 支援兩種格式：新格式（threads_post_url）和舊格式（url）
        post_to_legislator = {}
        for post in legislator_posts:
            # 檢查數據格式
            if "threads_post_url" in post:
                # 新格式：每個貼文物件有唯一的 threads_post_url
                post_url = post.get("threads_post_url", "")
                if post_url:
                    post_to_legislator[post_url] = legislator_name
            elif "url" in post:
                # 舊格式：同一 URL 下的所有項目（主貼文+回覆）共用同一 URL
                # 只需要建立一次映射即可
                post_url = post.get("url", "")
                if post_url and post_url not in post_to_legislator:
                    post_to_legislator[post_url] = legislator_name
        
        # 🔹 步驟 1：計算「沒過濾」的 Q 值（使用原始資料）
        logger.info(f"{legislator_name}: 開始計算沒過濾的 Q 值...")
        graph_no_filter, node_sentiments_no_filter = self._build_reply_graph(legislator_posts, post_to_legislator)
        
        modularity_no_filter = 0.0
        if graph_no_filter.number_of_nodes() > 0:
            modularity_no_filter, _, _, _ = self._compute_modularity_by_sentiment(
                graph_no_filter, node_sentiments_no_filter
            )
            logger.info(f"{legislator_name}: 沒過濾的 Q 值 = {modularity_no_filter:.6f}")
        else:
            logger.warning(f"{legislator_name}: 沒過濾的圖中沒有節點")
        
        # 🔹 步驟 2：檢測並過濾機器人或大量重複發言
        # 使用平均值 + 3標準差作為閾值，移除發言次數異常的用戶
        filtered_posts, spam_stats = self._detect_and_filter_spam(legislator_posts, post_to_legislator)
        
        logger.info(f"{legislator_name}: 過濾前總留言數={spam_stats['total_comments']}, "
                   f"過濾後有效留言數={spam_stats['valid_comments']}, "
                   f"過濾用戶數={spam_stats['filtered_users']}, "
                   f"過濾相似留言數={spam_stats.get('filtered_similar_comments', 0)}")
        
        # 🔹 步驟 3：建圖：建立包含所有用戶互動的網路圖（使用過濾後的資料）
        # 建立過濾後的 貼文網址 -> 立委名稱 的映射
        # 支援兩種格式：新格式（threads_post_url）和舊格式（url）
        post_to_legislator_filtered = {}
        for post in filtered_posts:
            if "threads_post_url" in post:
                post_url = post.get("threads_post_url", "")
            elif "url" in post:
                post_url = post.get("url", "")
            else:
                continue
            if post_url:
                post_to_legislator_filtered[post_url] = legislator_name
        graph, node_sentiments = self._build_reply_graph(filtered_posts, post_to_legislator_filtered)
        
        # 如果圖中沒有節點，跳過分析
        if graph.number_of_nodes() == 0:
            logger.warning(f"{legislator_name}: 過濾後沒有節點，跳過")
            return None
        
        logger.info(f"{legislator_name}: 建圖完成 - {graph.number_of_nodes()} 個節點，{graph.number_of_edges()} 條邊")
        
        # 計算「有過濾」的 Modularity 及相關指標
        modularity_value, matrix_density, communities, edge_distribution = self._compute_modularity_by_sentiment(
            graph, node_sentiments
        )
        logger.info(f"{legislator_name}: 有過濾的 Q 值 = {modularity_value:.6f}")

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

        # 計算過濾統計比例
        total_comments = spam_stats["total_comments"]
        valid_comments = spam_stats["valid_comments"]
        total_users = spam_stats["total_users"]
        filtered_users = spam_stats["filtered_users"]
        
        # 留言過濾率 = (總留言數 - 有效留言數) / 總留言數 * 100%
        comment_filter_rate = ((total_comments - valid_comments) / total_comments * 100) if total_comments > 0 else 0.0
        
        # 機器人數量百分比 = 過濾用戶數 / 總用戶數 * 100%
        bot_percentage = (filtered_users / total_users * 100) if total_users > 0 else 0.0
        
        # 有過濾 vs 沒過濾的比例 = 有效留言數 / 總留言數 * 100%
        filtered_vs_unfiltered_ratio = (valid_comments / total_comments * 100) if total_comments > 0 else 0.0
        
        # 組裝分析結果字典（包含過濾統計資訊）
        result = {
            "legislator_name": legislator_name,
            "num_nodes": graph.number_of_nodes(),  # 總節點數
            "num_edges": graph.number_of_edges(),  # 總邊數（不考慮權重）
            "total_weight_m": total_weight,  # 總邊權重
            "modularity": modularity_value,  # Modularity 值（有過濾）
            "modularity_no_filter": modularity_no_filter,  # Modularity 值（沒過濾）
            "matrix_density": matrix_density,  # 矩陣密度
            "positive_nodes": community_sizes.get("POSITIVE", 0),  # POSITIVE 節點數
            "negative_nodes": community_sizes.get("NEGATIVE", 0),  # NEGATIVE 節點數
            "neutral_nodes": community_sizes.get("NEUTRAL", 0),  # NEUTRAL 節點數
            "positive_ratio": positive_ratio,  # POSITIVE 節點佔比
            "negative_ratio": negative_ratio,  # NEGATIVE 節點佔比
            "sentiment_distribution": sentiment_distribution,  # 情感分佈字典
            "num_videos": len(legislator_posts),  # 分析的貼文數
            "edge_distribution": edge_distribution,  # 邊分佈統計
            "positive_edge_ratio": positive_edge_ratio,  # POSITIVE 內部邊佔比
            "negative_edge_ratio": negative_edge_ratio,  # NEGATIVE 內部邊佔比
            "cross_edge_ratio": cross_edge_ratio,  # 跨社群邊佔比
            # 過濾統計資訊
            "total_comments": spam_stats["total_comments"],  # 總留言數（過濾前）
            "valid_comments": spam_stats["valid_comments"],  # 有效留言數（過濾後）
            "total_replies": spam_stats["total_replies"],  # 總回覆數（過濾前）
            "valid_replies": spam_stats["valid_replies"],  # 有效回覆數（過濾後）
            "total_users": spam_stats["total_users"],  # 總用戶數（過濾前）
            "valid_users": spam_stats["valid_users"],  # 有效用戶數（過濾後）
            "filtered_users": spam_stats["filtered_users"],  # 過濾的用戶數
            "filtered_similar_comments": spam_stats.get("filtered_similar_comments", 0),  # 過濾的相似留言數
            "mean_comments": spam_stats["mean_comments"],  # 平均發言數
            "std_comments": spam_stats["std_comments"],  # 標準差
            "threshold": spam_stats["threshold"],  # 過濾閾值（平均值+3標準差）
            # 過濾統計比例
            "comment_filter_rate": comment_filter_rate,  # 留言過濾率（%）
            "bot_percentage": bot_percentage,  # 機器人數量百分比（%）
            "filtered_vs_unfiltered_ratio": filtered_vs_unfiltered_ratio,  # 有過濾 vs 沒過濾的比例（%）
            # 完整的過濾統計資訊（用於 Excel 輸出）
            "spam_stats": spam_stats,  # 包含 filtered_users_details 和 filtered_comments_details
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
        
        # 步驟 2：讀取 Threads JSON 資料（取得檔案到立委的映射）
        all_data, file_to_legislator = self._load_threads_json_files(targets, target_type)
        
        # 步驟 3：按立委分組資料（重新讀取檔案以建立正確映射）
        # 因為讀取時所有貼文混在一起，需要重新分組
        # 傳入已讀取的資料，如果只有一個立委可以直接使用
        legislator_to_posts = self._group_posts_by_legislator(all_data, file_to_legislator, target_type)
        
        total_posts = sum(len(posts) for posts in legislator_to_posts.values())
        logger.info(f"總共讀取 {total_posts} 個貼文的資料，分屬 {len(legislator_to_posts)} 位立委")
        
        # 步驟 4：每個立委分別計算 Modularity
        results: List[Dict[str, Any]] = []
        for legislator_name, posts in legislator_to_posts.items():
            logger.info(f"開始分析 {legislator_name} ({len(posts)} 個貼文)...")
            result = self._analyze_single_legislator(legislator_name, posts)
            if result:
                results.append(result)
        
        return results

    def _group_posts_by_legislator(
        self,
        threads_data: List[Dict[str, Any]],
        file_to_legislator: Dict[str, str],
        target_type: str,
    ) -> Dict[str, List[Dict[str, Any]]]:
        """
        將貼文按立委分組
        
        參數：
        - threads_data: Threads 貼文資料列表（通常為空，因為會重新讀取）
        - file_to_legislator: 檔案路徑 -> 立委名稱 的映射
        - target_type: 目標類型（"legislator"/"politician"/"event"）
        
        返回值：
        - 立委名稱 -> 該立委的貼文列表 的映射
        
        功能：
        - 由於讀取時所有貼文混在一起，需要重新讀取每個檔案來正確分組
        - 確保每個立委的貼文資料正確對應
        - 處理 JSON 檔案可能是 list 或 dict 的情況
        """
        legislator_to_posts: Dict[str, List[Dict[str, Any]]] = {}
        
        # 取得所有立委名稱（去重）
        legislators = list(set(file_to_legislator.values()))
        
        # 如果只有一個立委，直接使用已讀取的資料
        if len(legislators) == 1:
            legislator_name = legislators[0]
            legislator_to_posts[legislator_name] = threads_data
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
                                legislator_to_posts[legislator_name] = data
                            else:
                                legislator_to_posts[legislator_name] = [data]
                        logger.debug(f"重新讀取 {legislator_name}: {len(legislator_to_posts[legislator_name])} 個貼文")
                    except Exception as e:
                        logger.error(f"重新讀取 {json_file} 失敗: {e}")
                else:
                    logger.warning(f"找不到檔案: {json_file}")
        
        return legislator_to_posts




def save_results_to_excel(results: List[Dict[str, Any]], output_path: str) -> None:
    """
    將結果儲存為多分頁 Excel 檔案（NEW 邏輯版本）
    
    參數：
    - results: 分析結果列表，每個結果包含立委的 Modularity 分析數據
    - output_path: 輸出 Excel 檔案路徑
    
    功能：
    - 創建多分頁 Excel 檔案（.xlsx）
    - 每個立委一個分頁，包含：
      1. 過濾前後對比統計
      2. 被過濾的用戶列表（用戶名、發言次數、過濾原因）
      3. 被過濾的留言列表（用戶名、留言內容、過濾原因）
    - 總覽分頁：所有立委的對比統計
    
    分頁結構：
    - 分頁 1：總覽（所有立委的對比統計）
    - 分頁 2-N：每個立委的詳細過濾資訊（N = 立委數 + 1）
    """
    if not results:
        logger.warning("沒有結果可儲存")
        return
    
    # 檢查是否可以使用 Excel 格式
    if not PANDAS_AVAILABLE:
        logger.warning("pandas 未安裝，無法創建 Excel 檔案，改用 CSV 格式")
        # 如果沒有 pandas，改用 CSV 格式
        csv_path = output_path.replace('.xlsx', '.csv').replace('.xls', '.csv')
        save_results_to_csv(results, csv_path)
        return
    
    # 處理輸出路徑：如果是相對路徑，相對於 analytics 目錄
    if not Path(output_path).is_absolute():
        # 取得 analytics 目錄（當前檔案在 scripts/ 子目錄，需要回到 analytics/）
        analytics_dir = Path(__file__).parent.parent
        output_file = analytics_dir / output_path
    else:
        output_file = Path(output_path)
    
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    logger.info(f"準備生成 Excel 檔案：{output_file.resolve()}")
    print(f"\n📝 準備生成 Excel 檔案：{output_file.resolve()}")
    
    try:
        with pd.ExcelWriter(output_file, engine='openpyxl') as writer:
            # ========== 分頁 1：總覽（所有立委的對比統計）==========
            overview_data = []
            for result in results:
                spam_stats = result.get("spam_stats", {})
                overview_data.append({
                    "立委": result["legislator_name"],
                    "Q值（有過濾）": f"{result['modularity']:.6f}",
                    "Q值（沒過濾）": f"{result.get('modularity_no_filter', 0):.6f}",
                    "總留言數": spam_stats.get("total_comments", 0),
                    "有效留言數": spam_stats.get("valid_comments", 0),
                    "留言過濾率": f"{result.get('comment_filter_rate', 0):.1f}%",
                    "機器人數量百分比": f"{result.get('bot_percentage', 0):.1f}%",
                    "有過濾vs沒過濾比例": f"{result.get('filtered_vs_unfiltered_ratio', 0):.1f}%",
                    "總回覆數": spam_stats.get("total_replies", 0),
                    "有效回覆數": spam_stats.get("valid_replies", 0),
                    "總用戶數": spam_stats.get("total_users", 0),
                    "有效用戶數": spam_stats.get("valid_users", 0),
                    "過濾用戶數": spam_stats.get("filtered_users", 0),
                    "過濾相似留言數": spam_stats.get("filtered_similar_comments", 0),
                    "平均發言數": f"{spam_stats.get('mean_comments', 0):.2f}",
                    "標準差": f"{spam_stats.get('std_comments', 0):.2f}",
                    "過濾閾值": f"{spam_stats.get('threshold', 0):.2f}",
                    "正面社群用戶數": result.get("positive_nodes", 0),
                    "負面社群用戶數": result.get("negative_nodes", 0),
                    "總邊數m": f"{result.get('total_weight_m', 0):.1f}",
                })
            
            if overview_data:
                df_overview = pd.DataFrame(overview_data)
                df_overview.to_excel(writer, sheet_name='總覽', index=False)
            
            # ========== 分頁 2-N：每個立委的詳細過濾資訊 ==========
            for result in results:
                legislator_name = result["legislator_name"]
                spam_stats = result.get("spam_stats", {})
                
                # 限制分頁名稱長度（Excel 限制 31 字元）
                sheet_name = legislator_name[:31] if len(legislator_name) <= 31 else legislator_name[:28] + "..."
                
                # 準備該立委的所有資料
                sheets_data = {}
                
                # 1. 過濾前後對比統計
                comparison_data = [{
                    "項目": "總留言數",
                    "過濾前": spam_stats.get("total_comments", 0),
                    "過濾後": spam_stats.get("valid_comments", 0),
                    "差異": spam_stats.get("total_comments", 0) - spam_stats.get("valid_comments", 0),
                }, {
                    "項目": "總回覆數",
                    "過濾前": spam_stats.get("total_replies", 0),
                    "過濾後": spam_stats.get("valid_replies", 0),
                    "差異": spam_stats.get("total_replies", 0) - spam_stats.get("valid_replies", 0),
                }, {
                    "項目": "總用戶數",
                    "過濾前": spam_stats.get("total_users", 0),
                    "過濾後": spam_stats.get("valid_users", 0),
                    "差異": spam_stats.get("total_users", 0) - spam_stats.get("valid_users", 0),
                }, {
                    "項目": "過濾用戶數",
                    "過濾前": spam_stats.get("filtered_users", 0),
                    "過濾後": 0,
                    "差異": spam_stats.get("filtered_users", 0),
                }, {
                    "項目": "過濾相似留言數",
                    "過濾前": spam_stats.get("filtered_similar_comments", 0),
                    "過濾後": 0,
                    "差異": spam_stats.get("filtered_similar_comments", 0),
                }]
                sheets_data["過濾前後對比"] = comparison_data
                
                # 2. 被過濾的用戶列表
                filtered_users_details = spam_stats.get("filtered_users_details", [])
                if filtered_users_details:
                    sheets_data["被過濾用戶"] = filtered_users_details
                else:
                    sheets_data["被過濾用戶"] = [{"用戶名": "無", "發言次數": 0, "過濾原因": "無被過濾用戶"}]
                
                # 3. 被過濾的留言列表
                filtered_comments_details = spam_stats.get("filtered_comments_details", [])
                if filtered_comments_details:
                    sheets_data["被過濾留言"] = filtered_comments_details
                else:
                    sheets_data["被過濾留言"] = [{"用戶名": "無", "留言內容": "無", "過濾原因": "無被過濾留言"}]
                
                # 寫入該立委的分頁（每個立委一個分頁，包含 3 個表格）
                # 使用 ExcelWriter 的 startrow 參數在同一個分頁中放置多個表格
                start_row = 0
                for idx, (sub_sheet_name, data) in enumerate(sheets_data.items()):
                    df = pd.DataFrame(data)
                    # 在同一個分頁中，使用 startrow 參數放置多個表格
                    # 第一個表格從第 0 行開始，後續表格需要加上間距
                    try:
                        df.to_excel(writer, sheet_name=sheet_name, index=False, startrow=start_row)
                        # 更新下一個表格的起始行（當前表格行數 + 標題行 + 空行間距）
                        # len(df) 是資料行數，+1 是標題行，+2 是空行間距
                        start_row += len(df) + 1 + 2
                    except Exception as e:
                        logger.error(f"寫入 {legislator_name} 的 {sub_sheet_name} 表格失敗: {e}")
                        raise
        
        # 確認檔案是否真的生成
        if output_file.exists():
            file_size = output_file.stat().st_size
            logger.info(f"✅ 結果已儲存至 Excel: {output_file.resolve()}")
            logger.info(f"📊 共 {len(results)} 位立委，{len(results) + 1} 個分頁（1個總覽 + {len(results)}個立委分頁）")
            logger.info(f"📁 檔案大小: {file_size / 1024 / 1024:.2f} MB")
            print(f"\n✅ Excel 檔案已生成：{output_file.resolve()}")
            print(f"📊 共 {len(results)} 位立委，{len(results) + 1} 個分頁")
            print(f"📁 檔案大小: {file_size / 1024 / 1024:.2f} MB")
        else:
            raise FileNotFoundError(f"Excel 檔案未生成：{output_file.resolve()}")
        
    except Exception as e:
        logger.error(f"❌ 創建 Excel 檔案失敗: {e}")
        import traceback
        traceback.print_exc()
        print(f"\n⚠️  Excel 生成失敗，改用 CSV 格式")
        # 處理 CSV 輸出路徑
        if not Path(output_path).is_absolute():
            analytics_dir = Path(__file__).parent
            csv_path = analytics_dir / output_path.replace('.xlsx', '.csv').replace('.xls', '.csv')
        else:
            csv_path = Path(output_path.replace('.xlsx', '.csv').replace('.xls', '.csv'))
        save_results_to_csv(results, str(csv_path))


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
    
    # 定義 CSV 欄位順序（包含邊分佈資訊和過濾統計資訊）
    fieldnames = [
        "立委",
        "Q值（有過濾）",
        "Q值（沒過濾）",
        "總留言數",
        "有效留言數",
        "留言過濾率",
        "機器人數量百分比",
        "有過濾vs沒過濾比例",
        "總回覆數",
        "有效回覆數",
        "總用戶數",
        "有效用戶數",
        "過濾用戶數",
        "過濾相似留言數",
        "平均發言數",
        "標準差",
        "過濾閾值",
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
        
        # 建立一行資料（包含過濾統計資訊）
        row = {
            "立委": result["legislator_name"],
            "Q值（有過濾）": f"{result['modularity']:.6f}",  # 格式化為 6 位小數
            "Q值（沒過濾）": f"{result.get('modularity_no_filter', 0):.6f}",  # 沒過濾的 Q 值
            "總留言數": result.get("total_comments", 0),  # 過濾前的總留言數
            "有效留言數": result.get("valid_comments", 0),  # 過濾後的有效留言數
            "留言過濾率": f"{result.get('comment_filter_rate', 0):.1f}%",  # 留言過濾率
            "機器人數量百分比": f"{result.get('bot_percentage', 0):.1f}%",  # 機器人數量百分比
            "有過濾vs沒過濾比例": f"{result.get('filtered_vs_unfiltered_ratio', 0):.1f}%",  # 有過濾 vs 沒過濾的比例
            "總回覆數": result.get("total_replies", 0),  # 過濾前的總回覆數
            "有效回覆數": result.get("valid_replies", 0),  # 過濾後的有效回覆數
            "總用戶數": result.get("total_users", 0),  # 過濾前的總用戶數
            "有效用戶數": result.get("valid_users", 0),  # 過濾後的有效用戶數
            "過濾用戶數": result.get("filtered_users", 0),  # 被過濾的用戶數
            "過濾相似留言數": result.get("filtered_similar_comments", 0),  # 過濾的相似留言數
            "平均發言數": f"{result.get('mean_comments', 0):.2f}",  # 平均發言數
            "標準差": f"{result.get('std_comments', 0):.2f}",  # 標準差
            "過濾閾值": f"{result.get('threshold', 0):.2f}",  # 過濾閾值（平均值+3標準差）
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
        row['Q值_float_no_filter'] = result.get('modularity_no_filter', 0)  # 沒過濾的 Q 值（用於排序）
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
        writer.writerow({fieldnames[0]: "=== Threads B版本（雙社群Modularity - NEW 邏輯版本） Q 值較高者（前 20 名）==="})
        writer.writerow({})
        writer.writeheader()
        for row in sorted_high_to_low[:20]:  # 只取前 20 名
            row_dict = {k: row[k] for k in fieldnames}
            writer.writerow(row_dict)
        
        # 寫入分隔
        writer.writerow({})
        writer.writerow({})
        
        # === 第三個區塊：Q 值較低者（後 20 名）===
        writer.writerow({fieldnames[0]: "=== Threads B版本（雙社群Modularity - NEW 邏輯版本） Q 值較低者（後 20 名）==="})
        writer.writerow({})
        writer.writeheader()
        for row in sorted_low_to_high[:20]:  # 只取後 20 名
            row_dict = {k: row[k] for k in fieldnames}
            writer.writerow(row_dict)
    
    logger.info(f"✅ 結果已儲存至 CSV: {output_file.resolve()}")
    print(f"\n✅ CSV 檔案已生成：{output_file.resolve()}")
    logger.info(f"共 {len(rows)} 筆資料（包含完整結果和排序結果）")


def main() -> None:
    """
    主函數：執行 Threads Modularity 分析流程
    
    流程：
    1. 設定日誌格式
    2. 建立分析器物件
    3. 執行分析（讀取資料、建圖、計算 Modularity）- 處理所有立委
    4. 儲存結果為 Excel（固定檔名：threads_modularity_full_results_new.xlsx）
    5. 顯示分析摘要
    6. 關閉 MongoDB 連線
    """
    # 設定日誌格式（時間、模組名、級別、訊息）
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    # 固定參數設定
    backup_dir = None  # 使用預設路徑：backend/backups/data/threads
    mongo_uri = "mongodb://localhost:27017/"
    db_name = "legislator_recall"
    target_type = "legislator"  # 固定處理 legislator
    output_file = "outputs/modularity/threads_modularity_full_results_new.xlsx"  # 固定輸出檔案名稱
    
    # 建立分析器物件
    analyzer = ThreadsModularityAnalyzerFull(backup_dir, mongo_uri, db_name)
    
    try:
        # 執行分析：讀取資料、建圖、計算 Modularity（處理所有立委）
        print("\n" + "="*60)
        print("開始分析 Threads 資料（所有立委）...")
        print("="*60)
        results = analyzer.analyze(None, target_type)  # None 表示處理所有立委
        logger.info(f"Threads modularity (full) 計算完成，共分析 {len(results)} 位立委")
        print(f"\n✅ 分析完成，共分析 {len(results)} 位立委")
        
        # 儲存為 Excel（固定檔名）
        print("\n" + "="*60)
        print("開始儲存結果...")
        print("="*60)
        save_results_to_excel(results, output_file)
        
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

