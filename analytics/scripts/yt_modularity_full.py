#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
YouTube Modularity 計算模組（選項 B：真正的雙社群 Modularity - NEW 邏輯版本）

專注於 Modularity（Q 值）計算，不包含 Eigenvector 計算。

注意：Eigenvector Centrality 計算已移至 yt_eigenvector.py
- Modularity 計算：使用此模組（yt_modularity_full.py）
- Eigenvector 計算：使用 yt_eigenvector.py
- 輸出位置：
  - Modularity：outputs/modularity/
  - Eigenvector：outputs/eigenvector/

================================================================================
📋 整體邏輯流程說明
================================================================================

【階段 1：資料載入與準備】
1. 從 backend/backups/data/youtube/legislator/*.json 讀取所有影片的留言和回覆資料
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

【階段 3：建立共現網路圖（Co-Comment Network）】
3.1 建圖規則（YouTube SNA 標準做法）：
    - 節點類型：
      * 用戶節點（user）：所有留言和回覆的用戶
      * ❌ 不包含影片節點（影片作為「議題場域」，不作為節點）
      * ❌ 不包含立委節點（立委只是分類標籤）
    - 邊的類型：
      * user → user：在同一影片下留言的用戶之間建立連結（共現邊）
      * 權重 = 兩用戶共同出現的影片數量
    - 邊的權重：如果兩個用戶在多個影片下共同出現，權重會累加

3.2 圖的意義：
    - 反映「議題場域」中的輿論聚集現象
    - 可以看到 POSITIVE 內部的共現（同立場用戶傾向在同一影片下留言）
    - 可以看到 NEGATIVE 內部的共現（同立場用戶傾向在同一影片下留言）
    - 可以看到跨社群的共現（對立陣營是否在同一影片下留言）
    - Q 值只分群用戶，不包含立委或影片節點
    - 注意：Eigenvector 計算已移至 yt_eigenvector.py
    
3.3 為何使用共現網路：
    - YouTube 回覆稀少，回覆網路極度稀疏
    - 共現網路能有效捕捉「議題場域」中的輿論聚集
    - 符合 YouTube SNA 的國際標準做法（Kumar et al., 2018; Rauchfleisch & Kaiser, 2020）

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
    - 檔案名稱：youtube_modularity_full_results_new.csv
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
  python -m analytics.yt_modularity_full

指定目標立委：
  python -m analytics.yt_modularity_full --targets 羅智強 鄭麗文

指定輸出檔案：
  python -m analytics.yt_modularity_full --output custom_output.csv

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

import argparse
import csv
import json
import logging
import os
import statistics
import time
from collections import Counter, defaultdict
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import Dict, List, Any, Tuple, Optional, Set, Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
import multiprocessing as mp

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
# 從 backend/analytics/scripts/yt_modularity_full.py 往上 4 層到專案根目錄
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

# 從 legislators_config.py 導入事件配置
try:
    # 嘗試相對導入（作為模組使用時）
    from .legislators_config import COMMON_EVENTS, LEGISLATOR_EVENTS, get_legislator_events
except ImportError:
    try:
        # 嘗試絕對導入（直接執行腳本時）
        from legislators_config import COMMON_EVENTS, LEGISLATOR_EVENTS, get_legislator_events
    except ImportError:
        # 如果都無法導入，使用預設配置
        logger.warning("無法從 legislators_config.py 導入事件配置，使用預設配置")
        COMMON_EVENTS = [
            {"date": "2025-07-11", "title": "立法院三讀通過普發一萬"},
            {"date": "2025-08-01", "title": "總統公告普發現金"},
            {"date": "2025-08-29", "title": "普發將於公布後 1 個月內啟動"},
            {"date": "2025-09-06", "title": "普發現金外籍永居人士也可領取"},
            {"date": "2025-10-01", "title": "普發一萬元啟動"},
            {"date": "2025-07-05", "title": "雙北機車大掃街"},
            {"date": "2025-07-25", "title": "凱道路權反罷免"},
        ]
        LEGISLATOR_EVENTS = {}
        def get_legislator_events(legislator_name: str) -> list:
            return COMMON_EVENTS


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
        use_parallel: bool = True,  # 預設啟用並行處理
        max_workers: Optional[int] = 6,  # 預設使用 6 個工作進程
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
        
        # 並行處理設定
        self.use_parallel = use_parallel
        self.max_workers = max_workers
        
        # 文本相似度檢測模型（可選）
        self.similarity_model = None
        self.use_gpu = False  # 是否使用 GPU 加速
        if SENTENCE_TRANSFORMERS_AVAILABLE:
            try:
                # 檢查是否有 GPU 可用
                import torch
                if torch.cuda.is_available():
                    self.use_gpu = True
                    device = 'cuda'
                    logger.info(f"檢測到 GPU: {torch.cuda.get_device_name(0)}，將使用 GPU 加速")
                else:
                    device = 'cpu'
                    logger.info("未檢測到 GPU，使用 CPU")
                
                # 使用中文語義相似度模型（paraphrase-multilingual-MiniLM-L12-v2 支援中文）
                logger.info("正在載入文本相似度檢測模型...")
                self.similarity_model = SentenceTransformer('paraphrase-multilingual-MiniLM-L12-v2', device=device)
                logger.info(f"文本相似度檢測模型載入完成（使用 {device}）")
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

    def _load_user_sentiments(
        self, 
        targets: Optional[List[str]] = None,
        include_events: Optional[List[str]] = None
    ) -> None:
        """
        從 MongoDB 載入用戶的情感標籤
        
        參數：
        - targets: 目標立委名稱列表（None 則載入全部用戶）
        - include_events: 要包含的事件列表（例如：["大罷免"]）
        
        功能：
        - 從 MongoDB 的 crawler_data 集合查詢 YouTube 用戶的情感標籤
        - 將結果存入 self.user_sentiments 字典供後續查詢使用
        - 保留 @ 符號（因為 MongoDB 直接存包含 @ 的用戶名）
        
        查詢條件：
        - platform = "youtube"
        - 如果指定 targets 或 include_events，則只查詢相關目標的用戶
        """
        # 連接到 MongoDB
        self.connect()
        coll = self.db["crawler_data"]

        # 建立查詢條件
        query: Dict[str, Any] = {"platform": "youtube"}
        
        # 建立所有要查詢的目標列表（立委 + 事件）
        all_targets = []
        if targets:
            all_targets.extend(targets)
        if include_events:
            all_targets.extend(include_events)
        
        # 如果指定目標，則只查詢相關目標的用戶（包含立委和事件）
        if all_targets:
            query["$or"] = [
                {"target": {"$in": all_targets}},
                {"legislator_name": {"$in": all_targets}},
            ]

        # 只取得需要的欄位：用戶名和情感標籤
        projection = {"user_name": 1, "情感標籤": 1, "_id": 0}

        logger.info(f"載入用戶情感標籤（目標：{all_targets if all_targets else '全部'}）...")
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

    def _process_nested_replies(
        self,
        replies: List[Dict[str, Any]],
        callback: Callable[[Dict[str, Any], Optional[str]], None],
        parent_user: Optional[str] = None
    ) -> None:
        """
        遞歸處理多層次回復結構
        
        參數：
        - replies: 回復列表（可以是第一層回復或嵌套回復）
        - callback: 處理每個回復的回調函數，簽名為 (reply_dict, parent_user) -> None
        - parent_user: 父回復的用戶名（用於建立回復關係）
        
        功能：
        - 遞歸遍歷所有層級的回復
        - 對每個回復調用 callback 函數
        - 支援多層嵌套結構（每個回復可以包含 '回覆' 欄位）
        
        結構範例：
        - 第一層回復：直接回復主留言
        - 第二層回復：回復第一層回復（在回復的 '回覆' 欄位中）
        - 第三層回復：回復第二層回復（在第二層回復的 '回覆' 欄位中）
        - 以此類推...
        """
        if not replies:
            return
        
        for reply in replies:
            if not isinstance(reply, dict):
                continue
            
            # 處理當前回復
            callback(reply, parent_user)
            
            # 取得當前回復的用戶名（用於子回復的父用戶）
            reply_user_raw = reply.get("回覆留言用戶", "").strip()
            if not reply_user_raw:
                # 嘗試其他可能的欄位名稱
                reply_user_raw = reply.get("回覆留言者", "").strip()
            
            current_reply_user = self._normalize_username(reply_user_raw) if reply_user_raw else None
            
            # 遞歸處理嵌套回復
            nested_replies = reply.get("回覆", [])
            if nested_replies:
                self._process_nested_replies(
                    nested_replies,
                    callback,
                    parent_user=current_reply_user  # 當前回復的用戶成為子回復的父用戶
                )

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

    def _detect_similar_comments(
        self,
        youtube_data: List[Dict[str, Any]],
        similarity_threshold: float = 0.85,
    ) -> Tuple[Set[Tuple[str, int]], List[Dict[str, Any]]]:
        """
        檢測語義相似的留言（即使來自不同用戶）
        
        參數：
        - youtube_data: YouTube 影片資料列表
        - similarity_threshold: 相似度閾值（0-1），超過此值視為相似留言
        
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
        
        for video in youtube_data:
            video_url = video.get("影片網址", "")
            comments_data = video.get("留言資料", [])
            
            for idx, comment_item in enumerate(comments_data):
                main_comment = comment_item.get("主留言", {})
                if not main_comment:
                    continue
                
                # 取得留言內容和用戶名
                comment_text = main_comment.get("留言內容", "").strip()
                user_name = main_comment.get("用戶名", "").strip()
                if not comment_text or len(comment_text) < 2:  # 太短的留言跳過
                    continue
                
                comments_with_info.append((comment_text, video_url, idx, user_name))
        
        if len(comments_with_info) < 2:
            return set(), []
        
        logger.info(f"開始檢測相似留言，共 {len(comments_with_info)} 條留言...")
        
        # 提取所有留言文本
        comment_texts = [info[0] for info in comments_with_info]
        
        # 🔹 優化：提前過濾長度差異太大的留言（減少需要計算相似度的留言對）
        # 計算留言長度，用於快速過濾（轉換為 NumPy 陣列以加速後續過濾）
        comment_lengths = np.array([len(text) for text in comment_texts], dtype=np.int32)
        min_length = comment_lengths.min() if len(comment_lengths) > 0 else 0
        max_length = comment_lengths.max() if len(comment_lengths) > 0 else 0
        
        # 計算所有留言的語義向量
        # 根據是否有 GPU 調整批次大小（增加批次大小以加速）
        batch_size = 128 if self.use_gpu else 64  # 增加批次大小以加速
        logger.info(f"正在計算語義向量（共 {len(comment_texts)} 條留言，批次大小: {batch_size}）...")
        try:
            embeddings = self.similarity_model.encode(
                comment_texts, 
                show_progress_bar=True, 
                batch_size=batch_size,
                convert_to_numpy=True  # 使用 numpy 陣列以加速後續計算
            )
            logger.info(f"語義向量計算完成，向量維度: {embeddings.shape}")
        except (MemoryError, OSError) as e:
            logger.error(f"計算語義向量時記憶體不足: {e}")
            # 釋放記憶體
            import gc
            gc.collect()
            # 重新拋出錯誤，讓上層處理（降低進程數）
            raise
        except Exception as e:
            logger.warning(f"計算語義向量失敗: {e}，跳過相似留言檢測")
            return set(), []
        
        # 🔹 使用批次計算相似度，避免一次性計算整個矩陣（記憶體友好）
        # 批次大小：大幅增加批次大小以加速計算（根據記憶體情況調整）
        # 使用更大的批次可以減少迴圈次數，大幅提升速度
        if len(comments_with_info) > 50000:
            BATCH_SIZE = 5000  # 超大量留言時使用較大批次
        elif len(comments_with_info) > 20000:
            BATCH_SIZE = 3000  # 大量留言時使用較大批次
        elif len(comments_with_info) > 10000:
            BATCH_SIZE = 2000  # 中量留言時使用較大批次
        elif len(comments_with_info) > 5000:
            BATCH_SIZE = 1000  # 中少量留言時使用標準批次
        else:
            BATCH_SIZE = 500  # 少量留言時使用較小批次
        logger.info(f"使用批次計算相似度（批次大小: {BATCH_SIZE}），加速計算...")
        
        # 定義相反的關鍵詞對（如果兩個留言包含相反的關鍵詞，不視為相似）
        opposite_keywords = [
            ("支持", "反對"), ("贊成", "反對"), ("同意", "不同意"),
            ("贊同", "反對"), ("擁護", "反對"), ("挺", "反"),
            ("支持罷免", "反對罷免"), ("贊成罷免", "反對罷免"),
        ]
        
        # 🔹 優化：預先建立關鍵詞集合，加速檢查
        pos_keywords = set([pair[0] for pair in opposite_keywords])
        neg_keywords = set([pair[1] for pair in opposite_keywords])
        
        def has_opposite_sentiment(text1: str, text2: str) -> bool:
            """檢查兩個留言是否包含相反的立場關鍵詞（優化版本）"""
            # 快速檢查：如果兩個留言都包含正面詞或都包含負面詞，不可能是相反立場
            text1_has_pos = any(keyword in text1 for keyword in pos_keywords)
            text1_has_neg = any(keyword in text1 for keyword in neg_keywords)
            text2_has_pos = any(keyword in text2 for keyword in pos_keywords)
            text2_has_neg = any(keyword in text2 for keyword in neg_keywords)
            
            # 如果一個包含正面詞，另一個包含負面詞，視為相反立場
            if (text1_has_pos and text2_has_neg) or (text1_has_neg and text2_has_pos):
                    return True
            return False
        
        # 找出相似留言群組
        filtered_comments = set()
        filtered_comments_details = []  # 被過濾留言的詳細資訊
        
        # 將留言分成多個批次
        num_comments = len(comments_with_info)
        
        # 使用 NumPy 布林陣列來追蹤已訪問的留言（比 Python set 更快）
        visited = np.zeros(num_comments, dtype=bool)
        total_pairs = num_comments * (num_comments - 1) // 2
        checked_pairs = 0
        
        logger.info(f"開始比對相似留言（共需檢查約 {total_pairs:,} 個留言對）...")
        
        # 🔹 優化：使用更大的批次和矩陣運算加速相似度計算
        # 策略：將留言分成多個批次，對每個批次一次性計算與所有後續留言的相似度
        logger.info("開始批次相似度計算（優化版本）...")
        
        # 🔹 關鍵優化：預先計算所有向量的範數（避免重複計算）
        logger.info("預先計算所有向量的範數...")
        embedding_norms = np.linalg.norm(embeddings, axis=1)  # 一次性計算所有範數
        logger.info("範數計算完成")
        
        # 使用更大的批次大小來減少迴圈次數（根據留言數量動態調整）
        if num_comments > 500000:
            SIMILARITY_BATCH_SIZE = 50000  # 超大量留言時使用極大批次
        elif num_comments > 200000:
            SIMILARITY_BATCH_SIZE = 30000  # 大量留言時使用較大批次
        elif num_comments > 100000:
            SIMILARITY_BATCH_SIZE = 20000  # 中大量留言時使用較大批次
        else:
            SIMILARITY_BATCH_SIZE = min(BATCH_SIZE * 10, 10000)  # 相似度計算批次大小（比嵌入批次大）
        
        # 預先計算所有留言的索引範圍（用於 NumPy 索引）
        all_indices = np.arange(num_comments, dtype=np.int32)
        
        for i in range(num_comments):
            if visited[i]:
                continue
            
            # 每處理 10000 個留言，顯示進度（減少日誌輸出）
            if i % 10000 == 0:
                progress = (i / num_comments) * 100
                logger.info(f"相似留言檢測進度: {i}/{num_comments} ({progress:.1f}%)")
            
            # 找出與留言 i 相似的所有留言
            similar_indices = []
            comment_i_text = comments_with_info[i][0]  # 取得留言 i 的內容
            embedding_i = embeddings[i:i+1]  # 取得留言 i 的向量（保持 2D 形狀）
            
            # 🔹 關鍵優化：使用 NumPy 向量化過濾（比 Python list comprehension 快 10-100 倍）
            # 1. 過濾掉已訪問的留言
            # 2. 過濾掉長度差異太大的留言
            # 3. 只保留後續留言（j > i）
            
            # 建立候選索引：所有後續留言（j > i）且未訪問
            candidate_mask = (all_indices > i) & (~visited)
            candidate_indices = all_indices[candidate_mask]
            
            if len(candidate_indices) == 0:
                continue  # 如果所有後續留言都已被處理，跳過
            
            # 🔹 使用 NumPy 向量化過濾長度差異（比 Python list comprehension 快很多）
            # 🔹 優化：使用更嚴格的長度過濾（20% 而不是 30%），減少更多計算量
            len_i = comment_lengths[i]
            min_len = int(len_i * 0.8)  # 從 0.7 改為 0.8，更嚴格
            max_len = int(len_i * 1.2)  # 從 1.3 改為 1.2，更嚴格
            
            # 向量化長度過濾
            length_mask = (comment_lengths[candidate_indices] >= min_len) & (comment_lengths[candidate_indices] <= max_len)
            remaining_indices = candidate_indices[length_mask]
            
            if len(remaining_indices) == 0:
                continue  # 如果所有後續留言長度差異都太大，跳過
            
            # 如果剩餘留言數較少，直接一次性計算
            if len(remaining_indices) <= SIMILARITY_BATCH_SIZE:
                try:
                    # 使用 numpy 的向量化運算加速（比 sklearn 的 cosine_similarity 更快）
                    remaining_embeddings = embeddings[remaining_indices]
                    # 🔹 優化：使用預先計算的範數（避免重複計算）
                    embedding_i_norm = embedding_norms[i]  # 使用預先計算的範數
                    remaining_norms = embedding_norms[remaining_indices]  # 使用預先計算的範數
                    # 計算餘弦相似度：dot product / (norm1 * norm2)
                    dot_products = np.dot(embedding_i, remaining_embeddings.T)[0]
                    all_similarities = dot_products / (embedding_i_norm * remaining_norms)
                    
                    # 一次性處理所有相似度（使用 numpy 的布林索引加速）
                    checked_pairs += len(remaining_indices)
                    # 找出相似度 >= threshold 的索引
                    similar_mask = all_similarities >= similarity_threshold
                    similar_local_indices = np.where(similar_mask)[0]
                    
                    # 只處理相似度高的留言對
                    for local_idx in similar_local_indices:
                        j = remaining_indices[local_idx]
                        similarity_score = all_similarities[local_idx]
                        comment_j_text = comments_with_info[j][0]
                        
                        # 檢查是否為相反立場
                        if has_opposite_sentiment(comment_i_text, comment_j_text):
                            continue
                        
                        similar_indices.append((j, similarity_score))
                        visited[j] = True  # 使用 NumPy 布林陣列索引
                            
                except MemoryError as e:
                    logger.warning(f"記憶體不足，改用較小批次計算（留言 {i}）: {e}")
                    # 降級到較小的批次
                    for batch_start in range(i + 1, num_comments, BATCH_SIZE):
                        batch_end = min(batch_start + BATCH_SIZE, num_comments)
                        # 使用 NumPy 索引而不是 Python list
                        batch_indices = np.arange(batch_start, batch_end, dtype=np.int32)
                        # 過濾掉已訪問的留言
                        batch_indices = batch_indices[~visited[batch_indices]]
                        # 過濾掉長度差異太大的留言（使用更嚴格的過濾）
                        len_i = comment_lengths[i]
                        min_len = int(len_i * 0.8)  # 從 0.7 改為 0.8
                        max_len = int(len_i * 1.2)  # 從 1.3 改為 1.2
                        length_mask = (comment_lengths[batch_indices] >= min_len) & (comment_lengths[batch_indices] <= max_len)
                        batch_indices = batch_indices[length_mask]
                        
                        if len(batch_indices) == 0:
                            continue
                        
                        try:
                            # 使用 numpy 的向量化運算加速
                            batch_embeddings = embeddings[batch_indices]
                            # 🔹 優化：使用預先計算的範數（避免重複計算）
                            batch_embedding_i_norm = embedding_norms[i]  # 使用預先計算的範數
                            batch_norms = embedding_norms[batch_indices]  # 使用預先計算的範數
                            batch_dot_products = np.dot(embedding_i, batch_embeddings.T)[0]
                            batch_similarities = batch_dot_products / (batch_embedding_i_norm * batch_norms)
                            
                            checked_pairs += len(batch_indices)
                            # 找出相似度 >= threshold 的索引
                            similar_mask = batch_similarities >= similarity_threshold
                            similar_local_indices = np.where(similar_mask)[0]
                            
                            for local_idx in similar_local_indices:
                                j = batch_indices[local_idx]
                                similarity_score = batch_similarities[local_idx]
                                comment_j_text = comments_with_info[j][0]
                                if not has_opposite_sentiment(comment_i_text, comment_j_text):
                                    similar_indices.append((j, similarity_score))
                                    visited[j] = True  # 使用 NumPy 布林陣列索引
                        except MemoryError:
                            # 如果還是記憶體不足，跳過這個批次
                            logger.warning(f"跳過批次 {batch_start}-{batch_end}（記憶體不足）")
                            continue
            else:
                # 如果剩餘留言數較多，使用批次計算
                # 🔹 優化：直接對 remaining_indices 進行批次處理，而不是重新遍歷所有留言
                for batch_start in range(0, len(remaining_indices), SIMILARITY_BATCH_SIZE):
                    batch_end = min(batch_start + SIMILARITY_BATCH_SIZE, len(remaining_indices))
                    batch_indices = remaining_indices[batch_start:batch_end]
                    
                    try:
                        # 使用 numpy 的向量化運算加速
                        batch_embeddings = embeddings[batch_indices]
                        # 🔹 優化：使用預先計算的範數（避免重複計算）
                        batch_embedding_i_norm = embedding_norms[i]  # 使用預先計算的範數
                        batch_norms = embedding_norms[batch_indices]  # 使用預先計算的範數
                        batch_dot_products = np.dot(embedding_i, batch_embeddings.T)[0]
                        batch_similarities = batch_dot_products / (batch_embedding_i_norm * batch_norms)
                        
                        checked_pairs += len(batch_indices)
                        # 找出相似度 >= threshold 的索引（使用 numpy 的布林索引加速）
                        similar_mask = batch_similarities >= similarity_threshold
                        similar_local_indices = np.where(similar_mask)[0]
                        
                        # 只處理相似度高的留言對
                        for local_idx in similar_local_indices:
                            j = batch_indices[local_idx]
                            similarity_score = batch_similarities[local_idx]
                            comment_j_text = comments_with_info[j][0]
                            if not has_opposite_sentiment(comment_i_text, comment_j_text):
                                similar_indices.append((j, similarity_score))
                                visited[j] = True  # 使用 NumPy 布林陣列索引
                                    
                    except MemoryError as e:
                        logger.warning(f"記憶體不足，跳過批次 {batch_start}-{batch_end}: {e}")
                        import gc
                        gc.collect()
                        continue
                    
                    # 每檢查 500,000 個留言對，顯示進度（減少日誌頻率）
                    if checked_pairs % 500000 == 0:
                        progress = (checked_pairs / total_pairs) * 100
                        logger.info(f"相似度比對進度: {checked_pairs:,}/{total_pairs:,} ({progress:.1f}%)")
            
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
                        "影片網址": video_url,
                    })
                
                logger.debug(f"發現相似留言群組：代表留言索引={representative}, "
                           f"相似留言數={len(similar_indices)}, "
                           f"代表留言內容={rep_comment_text[:50]}...")
        
        logger.info(f"相似留言檢測完成：發現 {len(filtered_comments)} 條相似留言需要過濾")
        
        return filtered_comments, filtered_comments_details

    def _detect_and_filter_spam(
        self,
        youtube_data: List[Dict[str, Any]],
        video_to_legislator: Dict[str, str],
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """
        檢測並過濾機器人或大量重複發言
        
        參數：
        - youtube_data: YouTube 影片資料列表
        - video_to_legislator: 影片網址 -> 立委名稱 的映射
        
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
        
        # 遍歷所有影片，統計用戶發言次數
        for video in youtube_data:
            video_url = video.get("影片網址", "")
            legislator_name = video_to_legislator.get(video_url)
            
            if not legislator_name:
                continue
            
            comments_data = video.get("留言資料", [])
            
            for comment_item in comments_data:
                main_comment = comment_item.get("主留言", {})
                if not main_comment:
                    continue
                
                main_user_raw = main_comment.get("用戶名", "").strip()
                main_user = self._normalize_username(main_user_raw)
                
                if not main_user:
                    continue
                
                # 統計主留言
                user_comment_count[main_user] += 1
                total_comments += 1
                
                # 統計回覆（遞歸處理多層次回復）
                replies = comment_item.get("回覆", [])
                
                def count_reply(reply_dict: Dict[str, Any], parent_user: Optional[str]) -> None:
                    """統計回復的用戶發言次數"""
                    reply_user_raw = reply_dict.get("回覆留言用戶", "").strip()
                    if not reply_user_raw:
                        reply_user_raw = reply_dict.get("回覆留言者", "").strip()
                    reply_user = self._normalize_username(reply_user_raw)
                    
                    if reply_user:
                        user_comment_count[reply_user] += 1
                        nonlocal total_replies
                        total_replies += 1
                
                self._process_nested_replies(replies, count_reply)
        
        # 計算統計資訊
        if len(user_comment_count) == 0:
            return youtube_data, {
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
        
        # 🔹 步驟 2：檢測語義相似的留言（即使來自不同用戶）
        # 例如：「加油」、「市場加油」、「要加油」這種相似留言
        similar_comments_to_filter, similar_comments_details = self._detect_similar_comments(youtube_data, similarity_threshold=0.85)
        logger.info(f"相似留言檢測：發現 {len(similar_comments_to_filter)} 條相似留言需要過濾")
        
        # 過濾資料：移除被標記為機器人的用戶的留言和回覆，以及相似留言
        filtered_data = []
        valid_comments = 0
        valid_replies = 0
        filtered_similar_comments = 0
        
        # 記錄被過濾的留言詳細資訊（機器人用戶的留言）
        filtered_comments_by_spam_users = []
        
        for video in youtube_data:
            video_url = video.get("影片網址", "")
            legislator_name = video_to_legislator.get(video_url)
            
            if not legislator_name:
                continue
            
            comments_data = video.get("留言資料", [])
            filtered_comments = []
            
            for idx, comment_item in enumerate(comments_data):
                main_comment = comment_item.get("主留言", {})
                if not main_comment:
                    continue
                
                # 檢查是否為相似留言（需要過濾）
                if (video_url, idx) in similar_comments_to_filter:
                    filtered_similar_comments += 1
                    logger.debug(f"過濾相似留言：影片={video_url}, 索引={idx}")
                    continue
                
                main_user_raw = main_comment.get("用戶名", "").strip()
                main_user = self._normalize_username(main_user_raw)
                comment_text = main_comment.get("留言內容", "").strip()
                
                # 如果主留言者是機器人，跳過整個留言
                if main_user in spam_users:
                    # 記錄被過濾的留言資訊
                    filtered_comments_by_spam_users.append({
                        "用戶名": main_user,
                        "留言內容": comment_text,
                        "過濾原因": f"機器人用戶（發言{user_comment_count[main_user]}次，超過閾值{threshold:.2f}）",
                        "發言次數": user_comment_count[main_user],
                        "影片網址": video_url,
                    })
                    continue
                
                # 過濾回覆：移除機器人的回覆（遞歸處理多層次回復）
                replies = comment_item.get("回覆", [])
                filtered_replies = []
                
                def filter_reply(reply_dict: Dict[str, Any], parent_user: Optional[str]) -> None:
                    """過濾回復，只保留非機器人的回復"""
                    reply_user_raw = reply_dict.get("回覆留言用戶", "").strip()
                    if not reply_user_raw:
                        reply_user_raw = reply_dict.get("回覆留言者", "").strip()
                    reply_user = self._normalize_username(reply_user_raw)
                    
                    # 只保留非機器人的回覆
                    if reply_user and reply_user not in spam_users:
                        # 遞歸過濾嵌套回復
                        nested_replies = reply_dict.get("回覆", [])
                        if nested_replies:
                            filtered_nested = []
                            def filter_nested(nested_reply: Dict[str, Any], _: Optional[str]) -> None:
                                nested_user_raw = nested_reply.get("回覆留言用戶", "").strip()
                                if not nested_user_raw:
                                    nested_user_raw = nested_reply.get("回覆留言者", "").strip()
                                nested_user = self._normalize_username(nested_user_raw)
                                if nested_user and nested_user not in spam_users:
                                    filtered_nested.append(nested_reply)
                                    nonlocal valid_replies
                                    valid_replies += 1
                            self._process_nested_replies(nested_replies, filter_nested)
                            reply_dict["回覆"] = filtered_nested
                        else:
                            reply_dict["回覆"] = []
                        filtered_replies.append(reply_dict)
                        nonlocal valid_replies
                        valid_replies += 1
                
                self._process_nested_replies(replies, filter_reply)
                
                # 建立過濾後的留言項目
                filtered_comment_item = comment_item.copy()
                filtered_comment_item["回覆"] = filtered_replies
                filtered_comments.append(filtered_comment_item)
                valid_comments += 1
            
            # 建立過濾後的影片資料
            if filtered_comments:
                filtered_video = video.copy()
                filtered_video["留言資料"] = filtered_comments
                filtered_data.append(filtered_video)
        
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

    def _build_cocomment_graph(
        self,
        youtube_data: List[Dict[str, Any]],
        video_to_legislator: Dict[str, str],
    ) -> Tuple[nx.Graph, Dict[str, str], Dict[str, Dict[str, Any]]]:
        """
        建立共現網路（Co-Comment Network）- 主要分析用
        
        參數：
        - youtube_data: YouTube 影片資料列表（包含留言和回覆）
        - video_to_legislator: 影片網址 -> 立委名稱 的映射（僅用於分類，不作為節點）
        
        返回值：
        - (graph, node_sentiments, user_comment_stats)
          - graph: NetworkX 無向圖，節點是用戶名，邊是共現關係（帶權重）
          - node_sentiments: 用戶節點 -> 情感標籤 的映射
          - user_comment_stats: {用戶名: {"comment_targets": set, "comment_count": int, "valid_comment_count": int}}
        
        建圖邏輯（Co-Comment Network）：
        1. 節點類型：
           - 用戶節點（user）：所有留言和回覆的用戶
           - ❌ 不包含影片節點（影片作為「議題場域」，不作為節點）
           - ❌ 不包含立委節點（立委只是分類標籤）
        
        2. 邊的類型：
           - user → user：在同一影片下留言的用戶之間建立連結（共現邊）
           - 權重 = 兩用戶共同出現的影片數量
        
        3. 意義：
           - 反映「議題場域」中的輿論聚集現象
           - 適合分析政治極化和立場分群
           - 解決 YouTube 回覆稀少導致的圖稀疏問題
        
        文獻依據：
        - Kumar et al. (2018) - Community Interaction and Behavior Modeling on YouTube
        - Rauchfleisch & Kaiser (2020) - The False Positive Problem of YouTube Networks
        """
        from collections import defaultdict
        
        # 建立無向圖（Graph），用於表示用戶之間的共現關係
        graph = nx.Graph()
        # 儲存每個用戶節點的情感標籤
        node_sentiments: Dict[str, str] = {}
        # 儲存每個用戶的留言統計
        user_comment_stats: Dict[str, Dict[str, Any]] = defaultdict(lambda: {
            "comment_targets": set(),
            "comment_count": 0,
            "valid_comment_count": 0
        })
        
        # 🔥 優先從 MongoDB 讀取 comments_history
        if self.db:
            self._build_cocomment_graph_from_mongodb(graph, node_sentiments, user_comment_stats, video_to_legislator)
        
        # 步驟 1：收集每個影片的用戶列表（從 JSON 檔案，向後兼容）
        video_users: Dict[str, Set[str]] = defaultdict(set)
        
        for video in youtube_data:
            video_url = video.get("影片網址", "")
            if not video_url:
                continue
            
            comments_data = video.get("留言資料", [])
            
            for comment_item in comments_data:
                main_comment = comment_item.get("主留言", {})
                if not main_comment:
                    continue
            
                main_user_raw = main_comment.get("用戶名", "").strip()
                main_user = self._normalize_username(main_user_raw)
                if not main_user:
                    continue
                
                # 記錄該用戶在此影片留言
                video_users[video_url].add(main_user)
                
                # 儲存情感標籤
                main_sentiment = self._get_user_sentiment(main_user_raw)
                if main_sentiment:
                    node_sentiments[main_user] = main_sentiment
                
                # 統計留言對象和次數
                user_comment_stats[main_user]["comment_targets"].add(video_url)
                user_comment_stats[main_user]["comment_count"] += 1
                user_comment_stats[main_user]["valid_comment_count"] += 1
                
                # 處理回覆（回覆者也算在該影片下留言，遞歸處理多層次回復）
                replies = comment_item.get("回覆", [])
                
                def process_reply_for_cocomment(reply_dict: Dict[str, Any], parent_user: Optional[str]) -> None:
                    """處理回復，將回復者加入影片用戶列表"""
                    reply_user_raw = reply_dict.get("回覆留言用戶", "").strip()
                    if not reply_user_raw:
                        reply_user_raw = reply_dict.get("回覆留言者", "").strip()
                    reply_user = self._normalize_username(reply_user_raw)
                    
                    if reply_user:
                        video_users[video_url].add(reply_user)
                        reply_sentiment = self._get_user_sentiment(reply_user_raw)
                        if reply_sentiment:
                            node_sentiments[reply_user] = reply_sentiment
                        
                        # 統計回覆對象和次數（回復主留言者）
                        user_comment_stats[reply_user]["comment_targets"].add(main_user)
                        user_comment_stats[reply_user]["comment_count"] += 1
                        user_comment_stats[reply_user]["valid_comment_count"] += 1
                
                self._process_nested_replies(replies, process_reply_for_cocomment)
        
        # 步驟 2：建立共現邊（優化版本：使用 itertools.combinations 和批量操作）
        # 對每個影片，將其下的所有用戶兩兩配對
        from itertools import combinations
        user_coappearance: Dict[Tuple[str, str], int] = defaultdict(int)
        
        total_videos = len(video_users)
        processed_videos = 0
        
        for video_url, users in video_users.items():
            users_list = list(users)
            # 🔥 優化：使用 itertools.combinations 替代嵌套循環（更高效）
            # 確保順序一致（使用 sorted 元組作為 key）
            for user1, user2 in combinations(users_list, 2):
                # 確保順序一致（避免 (A,B) 和 (B,A) 重複）
                if user1 > user2:
                    user1, user2 = user2, user1
                user_coappearance[(user1, user2)] += 1
            
            processed_videos += 1
            # 每處理 1000 個影片顯示進度
            if processed_videos % 1000 == 0:
                logger.debug(f"共現邊建立進度: {processed_videos}/{total_videos} ({processed_videos/total_videos*100:.1f}%)")
        
        # 步驟 3：將共現邊加入圖中（優化版本：批量添加節點和邊）
        # 🔥 優化：先批量添加所有節點，再批量添加邊（減少圖操作次數）
        all_users = set()
        for user1, user2 in user_coappearance.keys():
            all_users.add(user1)
            all_users.add(user2)
        
        # 批量添加節點
        graph.add_nodes_from(all_users)
        
        # 批量添加邊（使用 add_edges_from 比逐個 add_edge 更快）
        edges_with_weights = [(user1, user2, {"weight": weight}) 
                              for (user1, user2), weight in user_coappearance.items()]
        graph.add_edges_from(edges_with_weights)
        
        # 將 set 轉換為 list（用於 JSON 序列化）
        for user, stats in user_comment_stats.items():
            stats["comment_targets"] = list(stats["comment_targets"])
        
        logger.info(f"建立共現圖：{graph.number_of_nodes()} 個用戶節點，"
                    f"{graph.number_of_edges()} 條共現邊")
        
        return graph, node_sentiments, dict(user_comment_stats)
    
    def _build_cocomment_graph_from_mongodb(
        self,
        graph: nx.Graph,
        node_sentiments: Dict[str, str],
        user_comment_stats: Dict[str, Dict[str, Any]],
        video_to_legislator: Dict[str, str]
    ) -> None:
        """
        從 MongoDB comments_history 建立共現圖
        
        Args:
            graph: 圖對象（會修改）
            node_sentiments: 情感標籤字典（會修改）
            user_comment_stats: 用戶統計字典（會修改）
            video_to_legislator: 影片到立委的映射（用於過濾）
        """
        if not self.db:
            return
        
        from collections import defaultdict
        coll = self.db["crawler_data"]
        
        # 🔥 按立委分組處理（優化版本：批量查詢）
        legislators = set(video_to_legislator.values()) if video_to_legislator else set()
        video_users: Dict[str, Set[str]] = defaultdict(set)
        
        # 🔥 優化：批量查詢所有立委的資料（減少查詢次數）
        if legislators:
            query = {
                "target": {"$in": list(legislators)},
                "target_type": "legislator",
                "platform": "youtube",
                "comments_history": {"$exists": True, "$ne": []}
            }
            
            # 🔥 優化：使用批量查詢，並添加索引提示
            # 建議在 MongoDB 中創建索引：db.crawler_data.createIndex({"target": 1, "target_type": 1, "platform": 1})
            logger.debug(f"批量查詢 {len(legislators)} 位立委的 MongoDB 資料...")
            doc_count = 0
            for doc in coll.find(query, {"user_name": 1, "comments_history": 1, "情感標籤": 1, "target": 1}).batch_size(1000):
                doc_count += 1
                legislator_name = doc.get("target", "")
                if not legislator_name or legislator_name not in legislators:
                    continue
                
                user_name = doc.get("user_name", "").strip()
                if not user_name:
                    continue
                
                comments_history = doc.get("comments_history", [])
                if not comments_history:
                    continue
                
                current_user = self._normalize_username(user_name)
                if not current_user:
                    continue
                
                # 載入情感標籤
                sentiment = doc.get("情感標籤", "").strip().upper()
                if sentiment in ["POSITIVE", "NEGATIVE", "NEUTRAL"]:
                    node_sentiments[current_user] = sentiment
                else:
                    node_sentiments[current_user] = self._get_user_sentiment(user_name) or "未知"
                
                # 處理每個留言
                for comment in comments_history:
                    content = comment.get("content", "").strip()
                    if not content:
                        continue
                    
                    reply_path = comment.get("reply_path", [])
                    
                    # 使用虛擬影片 URL（因為 comments_history 中沒有影片資訊）
                    virtual_video_url = f"mongodb://{legislator_name}/{current_user}"
                    video_users[virtual_video_url].add(current_user)
                    
                    # 統計留言
                    user_comment_stats[current_user]["comment_targets"].add(virtual_video_url)
                    user_comment_stats[current_user]["comment_count"] += 1
                    user_comment_stats[current_user]["valid_comment_count"] += 1
                    
                    # 處理回覆關係
                    if reply_path:
                        parent_info = reply_path[0]
                        parent_user_name = parent_info.get("user_name", "").strip()
                        if parent_user_name:
                            parent_user = self._normalize_username(parent_user_name)
                            if parent_user:
                                video_users[virtual_video_url].add(parent_user)
                                user_comment_stats[parent_user]["comment_targets"].add(current_user)
                                user_comment_stats[parent_user]["comment_count"] += 1
                                user_comment_stats[parent_user]["valid_comment_count"] += 1
                                
                                if parent_user not in node_sentiments:
                                    node_sentiments[parent_user] = self._get_user_sentiment(parent_user_name) or "未知"
            
            logger.debug(f"MongoDB 共現圖查詢完成，處理了 {doc_count} 筆文件")
        
        # 建立共現邊（優化版本：使用 itertools.combinations）
        from itertools import combinations
        user_coappearance: Dict[Tuple[str, str], int] = defaultdict(int)
        
        total_videos = len(video_users)
        processed_videos = 0
        
        for video_url, users in video_users.items():
            users_list = list(users)
            # 🔥 優化：使用 itertools.combinations 替代嵌套循環
            for user1, user2 in combinations(users_list, 2):
                if user1 > user2:
                    user1, user2 = user2, user1
                user_coappearance[(user1, user2)] += 1
            
            processed_videos += 1
            # 每處理 1000 個影片顯示進度
            if processed_videos % 1000 == 0:
                logger.debug(f"MongoDB 共現邊建立進度: {processed_videos}/{total_videos} ({processed_videos/total_videos*100:.1f}%)")
        
        # 將共現邊加入圖中（優化版本：批量添加）
        # 🔥 優化：先批量添加所有節點，再批量添加邊
        all_users = set()
        for user1, user2 in user_coappearance.keys():
            all_users.add(user1)
            all_users.add(user2)
        
        graph.add_nodes_from(all_users)
        
        edges_with_weights = [(user1, user2, {"weight": weight}) 
                              for (user1, user2), weight in user_coappearance.items()]
        graph.add_edges_from(edges_with_weights)

    def _build_reply_graph_from_mongodb(
        self,
        graph: nx.Graph,
        node_sentiments: Dict[str, str],
        user_comment_stats: Dict[str, Dict[str, Any]],
        video_to_legislator: Dict[str, str]
    ) -> None:
        """
        從 MongoDB comments_history 建立回復圖
        
        Args:
            graph: 圖對象（會修改）
            node_sentiments: 情感標籤字典（會修改）
            user_comment_stats: 用戶統計字典（會修改）
            video_to_legislator: 影片到立委的映射（用於過濾）
        """
        if not self.db:
            return
        
        coll = self.db["crawler_data"]
        
        # 🔥 按立委分組處理（優化版本：批量查詢）
        legislators = set(video_to_legislator.values()) if video_to_legislator else set()
        
        # 🔥 優化：批量查詢所有立委的資料（減少查詢次數）
        if legislators:
            query = {
                "target": {"$in": list(legislators)},
                "target_type": "legislator",
                "platform": "youtube",
                "comments_history": {"$exists": True, "$ne": []}
            }
            
            # 🔥 優化：使用批量查詢，並添加索引提示
            logger.debug(f"批量查詢 {len(legislators)} 位立委的 MongoDB 回復圖資料...")
            doc_count = 0
            for doc in coll.find(query, {"user_name": 1, "comments_history": 1, "情感標籤": 1, "target": 1}).batch_size(1000):
                doc_count += 1
                legislator_name = doc.get("target", "")
                if not legislator_name or legislator_name not in legislators:
                    continue
                user_name = doc.get("user_name", "").strip()
                if not user_name:
                    continue
                
                comments_history = doc.get("comments_history", [])
                if not comments_history:
                    continue
                
                current_user = self._normalize_username(user_name)
                if not current_user:
                    continue
                
                # 載入情感標籤
                sentiment = doc.get("情感標籤", "").strip().upper()
                if sentiment in ["POSITIVE", "NEGATIVE", "NEUTRAL"]:
                    node_sentiments[current_user] = sentiment
                else:
                    node_sentiments[current_user] = self._get_user_sentiment(user_name) or "未知"
                
                # 所有用戶都加入圖中作為節點
                if not graph.has_node(current_user):
                    graph.add_node(current_user)
                
                # 處理每個留言的回覆關係
                for comment in comments_history:
                    content = comment.get("content", "").strip()
                    if not content:
                        continue
                    
                    reply_path = comment.get("reply_path", [])
                    
                    # 統計留言
                    user_comment_stats[current_user]["comment_targets"].add(f"mongodb://{legislator_name}")
                    user_comment_stats[current_user]["comment_count"] += 1
                    user_comment_stats[current_user]["valid_comment_count"] += 1
                    
                    # 處理回覆關係（支援多層次回復）
                    if reply_path:
                        # 處理 reply_path 中的每一層回復關係
                        # reply_path[0] 是直接父回復，reply_path[1] 是祖父回復，以此類推
                        for i, parent_info in enumerate(reply_path):
                            parent_user_name = parent_info.get("user_name", "").strip()
                            if parent_user_name:
                                parent_user = self._normalize_username(parent_user_name)
                                if parent_user and parent_user != current_user:
                                    # 載入父用戶的情感標籤
                                    if parent_user not in node_sentiments:
                                        node_sentiments[parent_user] = self._get_user_sentiment(parent_user_name) or "未知"
                                    
                                    # 所有父用戶都加入圖中作為節點
                                    if not graph.has_node(parent_user):
                                        graph.add_node(parent_user)
                                    
                                    # 建立回復邊（只建立直接父回復的邊，即 i == 0）
                                    # 對於更深層的回復，我們只建立與直接父回復的邊
                                    if i == 0:
                                        if graph.has_edge(current_user, parent_user):
                                            graph[current_user][parent_user]["weight"] += 1
                                        else:
                                            graph.add_edge(current_user, parent_user, weight=1)
                                        
                                        # 統計回覆對象和次數
                                        user_comment_stats[current_user]["comment_targets"].add(parent_user)
                                        user_comment_stats[current_user]["comment_count"] += 1
                                        user_comment_stats[current_user]["valid_comment_count"] += 1

    def _build_bipartite_graph(
        self,
        youtube_data: List[Dict[str, Any]],
        video_to_legislator: Dict[str, str],
    ) -> Tuple[nx.Graph, Dict[str, str], Set[str], Set[str]]:
        """
        建立 User-Video 二分圖（Bipartite Graph）
        
        參數：
        - youtube_data: YouTube 影片資料列表（包含留言和回覆）
        - video_to_legislator: 影片網址 -> 立委名稱 的映射（僅用於分類，不作為節點）
        
        返回值：
        - (graph, node_sentiments, user_nodes, video_nodes)
          - graph: NetworkX 無向二分圖，包含用戶節點和影片節點
          - node_sentiments: 用戶節點 -> 情感標籤 的映射
          - user_nodes: 用戶節點集合
          - video_nodes: 影片節點集合
        
        建圖邏輯（Bipartite Graph）：
        1. 節點類型：
           - 用戶節點（user）：所有留言和回覆的用戶（bipartite=0）
           - 影片節點（video）：所有影片（bipartite=1）
        
        2. 邊的類型：
           - user — video：用戶在影片下留言（無向，帶權重）
           - 權重 = 該用戶在該影片的留言次數（主留言 + 回覆）
        
        3. 意義：
           - 這是所有分析的基礎圖
           - 可以用來驗證共現邊的來源
           - 可以分析用戶對不同議題（影片）的關注度
           - 可以做影片-用戶的 community detection
        
        文獻依據：
        - Newman (2001) - Scientific collaboration networks. I. Network construction
        - Latapy et al. (2008) - Basic notions for the analysis of large two-mode networks
        """
        graph = nx.Graph()
        node_sentiments: Dict[str, str] = {}
        user_nodes: Set[str] = set()
        video_nodes: Set[str] = set()
        
        for video in youtube_data:
            video_url = video.get("影片網址", "")
            if not video_url:
                continue
            
            video_node_id = f"video:{video_url}"
            graph.add_node(video_node_id, bipartite=1)  # 標記為影片節點
            video_nodes.add(video_node_id)
            
            comments_data = video.get("留言資料", [])
            
            for comment_item in comments_data:
                main_comment = comment_item.get("主留言", {})
                if not main_comment:
                    continue
                
                main_user_raw = main_comment.get("用戶名", "").strip()
                main_user = self._normalize_username(main_user_raw)
                if not main_user:
                    continue
                
                # 標記為用戶節點
                if not graph.has_node(main_user):
                    graph.add_node(main_user, bipartite=0)
                    user_nodes.add(main_user)
                
                # 儲存情感標籤
                main_sentiment = self._get_user_sentiment(main_user_raw)
                if main_sentiment:
                    node_sentiments[main_user] = main_sentiment
                
                # 建立 user-video 邊（主留言）
                if graph.has_edge(main_user, video_node_id):
                    graph[main_user][video_node_id]["weight"] += 1
                else:
                    graph.add_edge(main_user, video_node_id, weight=1)
                
                # 處理回覆者（回覆者也算在該影片下留言，遞歸處理多層次回復）
                replies = comment_item.get("回覆", [])
                
                def process_reply_for_bipartite(reply_dict: Dict[str, Any], parent_user: Optional[str]) -> None:
                    """處理回復，建立 user-video 邊"""
                    reply_user_raw = reply_dict.get("回覆留言用戶", "").strip()
                    if not reply_user_raw:
                        reply_user_raw = reply_dict.get("回覆留言者", "").strip()
                    reply_user = self._normalize_username(reply_user_raw)
                    
                    if not reply_user:
                        return
                    
                    if not graph.has_node(reply_user):
                        graph.add_node(reply_user, bipartite=0)
                        user_nodes.add(reply_user)
                    
                    reply_sentiment = self._get_user_sentiment(reply_user_raw)
                    if reply_sentiment:
                        node_sentiments[reply_user] = reply_sentiment
                    
                    # 建立 user-video 邊（回覆）
                    if graph.has_edge(reply_user, video_node_id):
                        graph[reply_user][video_node_id]["weight"] += 1
                    else:
                        graph.add_edge(reply_user, video_node_id, weight=1)
                
                self._process_nested_replies(replies, process_reply_for_bipartite)
        
        logger.info(f"建立二分圖：{len(user_nodes)} 個用戶節點，"
                    f"{len(video_nodes)} 個影片節點，"
                    f"{graph.number_of_edges()} 條邊")
        
        return graph, node_sentiments, user_nodes, video_nodes

    def _build_cocomment_graph_from_bipartite(
        self,
        bipartite_graph: nx.Graph,
        user_nodes: Set[str],
        node_sentiments: Dict[str, str]
    ) -> nx.Graph:
        """
        從二分圖投影生成共現圖（Bipartite Projection）
        
        參數：
        - bipartite_graph: User-Video 二分圖
        - user_nodes: 用戶節點集合
        - node_sentiments: 用戶節點 -> 情感標籤 的映射（保留用於後續分析）
        
        返回值：
        - cocomment_graph: 共現圖（無向圖，只有用戶節點）
        
        原理：
        - 如果兩個用戶都連接到同一個影片，則在他們之間建立邊
        - 權重 = 共同連接的影片數量
        
        這是標準的二部圖投影（Bipartite Projection）
        
        文獻依據：
        - Newman (2001) - Scientific collaboration networks. I. Network construction
        - Latapy et al. (2008) - Basic notions for the analysis of large two-mode networks
        """
        try:
            # 使用 NetworkX 的二部圖投影函數
            # 這會自動計算共現邊和權重
            cocomment_graph = nx.bipartite.weighted_projected_graph(
                bipartite_graph,
                user_nodes  # 只投影用戶節點
            )
            
            logger.info(f"從二分圖投影生成共現圖：{cocomment_graph.number_of_nodes()} 個節點，"
                        f"{cocomment_graph.number_of_edges()} 條邊")
        except Exception as e:
            logger.warning(f"無法從二分圖投影生成共現圖: {e}，使用空圖")
            cocomment_graph = nx.Graph()
            # 至少保留所有用戶節點
            for user in user_nodes:
                cocomment_graph.add_node(user)
        
        return cocomment_graph

    def _build_reply_graph(
        self,
        youtube_data: List[Dict[str, Any]],
        video_to_legislator: Dict[str, str],
    ) -> Tuple[nx.Graph, Dict[str, str], Dict[str, Dict[str, Any]]]:
        """
        建立回覆網路（Reply Network）- 補充分析用（對照）
        
        參數：
        - youtube_data: YouTube 影片資料列表（包含留言和回覆）
        - video_to_legislator: 影片網址 -> 立委名稱 的映射（僅用於分類，不作為節點）
        
        返回值：
        - (graph, node_sentiments, user_comment_stats)
          - graph: NetworkX 無向圖，節點是用戶名，邊是回覆關係（帶權重）
          - node_sentiments: 用戶節點 -> 情感標籤 的映射
          - user_comment_stats: {用戶名: {"comment_targets": set, "comment_count": int, "valid_comment_count": int}}
        
        建圖邏輯（Reply Network）：
        1. 節點類型：
           - 用戶節點（user）：所有留言和回覆的用戶
           - ❌ 不包含影片節點
           - ❌ 不包含立委節點（立委只是分類標籤）
        
        2. 邊的類型：
           - user → user：用戶 A 回覆用戶 B（權重 = 回覆次數）
        
        3. 意義：
           - 僅保留真實的用戶間回覆關係
           - 用於對照，驗證共現網路的必要性（通常圖會很稀疏）
        """
        from collections import defaultdict
        
        # 建立無向圖（Graph），用於表示用戶之間的回覆關係
        graph = nx.Graph()
        # 儲存每個用戶節點的情感標籤
        node_sentiments: Dict[str, str] = {}
        # 儲存每個用戶的留言統計
        user_comment_stats: Dict[str, Dict[str, Any]] = defaultdict(lambda: {
            "comment_targets": set(),
            "comment_count": 0,
            "valid_comment_count": 0
        })

        # 🔥 優先從 MongoDB 讀取 comments_history
        if self.db:
            self._build_reply_graph_from_mongodb(graph, node_sentiments, user_comment_stats, video_to_legislator)
        
        # 遍歷所有影片（從 JSON 檔案，向後兼容）
        for video in youtube_data:
            video_url = video.get("影片網址", "")
            if not video_url:
                continue
            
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

                # 取得主留言者的情感標籤
                main_sentiment = self._get_user_sentiment(main_user_raw)
                if main_sentiment:
                    node_sentiments[main_user] = main_sentiment
                
                # 所有用戶都加入圖中作為節點
                if not graph.has_node(main_user):
                    graph.add_node(main_user)

                # 統計留言對象和次數（影片作為留言對象）
                user_comment_stats[main_user]["comment_targets"].add(video_url)
                user_comment_stats[main_user]["comment_count"] += 1
                user_comment_stats[main_user]["valid_comment_count"] += 1

                # 處理該留言的所有回覆（遞歸處理多層次回復）
                replies = comment_item.get("回覆", [])
                
                def process_reply_for_reply_graph(reply_dict: Dict[str, Any], parent_user: Optional[str]) -> None:
                    """處理回復，建立回復關係邊"""
                    reply_user_raw = reply_dict.get("回覆留言用戶", "").strip()
                    if not reply_user_raw:
                        reply_user_raw = reply_dict.get("回覆留言者", "").strip()
                    reply_user = self._normalize_username(reply_user_raw)
                    
                    if not reply_user:
                        return

                    # 取得回覆者的情感標籤
                    reply_sentiment = self._get_user_sentiment(reply_user_raw)
                    if reply_sentiment:
                        node_sentiments[reply_user] = reply_sentiment
                    
                    # 所有回覆用戶都加入圖中作為節點
                    if not graph.has_node(reply_user):
                        graph.add_node(reply_user)
                    
                    # 建立回覆邊（user → user）
                    # 如果 parent_user 存在，回復 parent_user；否則回復主留言者
                    target_user = parent_user if parent_user else main_user
                    
                    if reply_user != target_user:
                        # 如果邊已存在，權重加 1；否則建立新邊，權重為 1
                        if graph.has_edge(reply_user, target_user):
                            graph[reply_user][target_user]["weight"] += 1
                        else:
                            graph.add_edge(reply_user, target_user, weight=1)

                        # 統計回覆對象和次數
                        user_comment_stats[reply_user]["comment_targets"].add(target_user)
                        user_comment_stats[reply_user]["comment_count"] += 1
                        user_comment_stats[reply_user]["valid_comment_count"] += 1
                
                self._process_nested_replies(replies, process_reply_for_reply_graph)

        # 將 set 轉換為 list（用於 JSON 序列化）
        for user, stats in user_comment_stats.items():
            stats["comment_targets"] = list(stats["comment_targets"])
        
        logger.info(f"建立回覆圖：{graph.number_of_nodes()} 個用戶節點，"
                    f"{graph.number_of_edges()} 條回覆邊")
        
        return graph, node_sentiments, dict(user_comment_stats)

    # 注意：Eigenvector 計算已移至 yt_eigenvector.py
    # 此模組專注於 Modularity（Q 值）計算
    
    def _calculate_user_pagerank(
        self,
        graph: nx.Graph,
        node_sentiments: Dict[str, str]
    ) -> Dict[str, float]:
        """
        計算每個用戶節點的 PageRank（僅用於影片級分析）
        
        注意：此方法僅用於影片級分析，不計算 Eigenvector
        Eigenvector 計算請使用 yt_eigenvector.py
        """
        # 建立有向圖（從無向圖轉換）
        directed_graph = nx.DiGraph()
        for u, v, data in graph.edges(data=True):
            weight = data.get('weight', 1)
            # 建立雙向邊
            directed_graph.add_edge(u, v, weight=weight)
            directed_graph.add_edge(v, u, weight=weight)
        
        # 取得所有節點（共現圖中只有用戶節點）
        user_nodes = list(graph.nodes())
        num_edges = graph.number_of_edges()
        
        if len(user_nodes) == 0:
            return {}
        
        # 初始化結果字典
        pagerank_results = {}
        for user in user_nodes:
            pagerank_results[user] = 0.0
        
        # 計算 PageRank
        try:
            logger.info(f"  計算 PageRank（{len(user_nodes)} 個節點，{num_edges} 條邊）...")
            pagerank = nx.pagerank(directed_graph, weight='weight', max_iter=1000)
            
            # 檢查計算結果
            non_zero_count = sum(1 for v in pagerank.values() if v > 0)
            max_pagerank = max(pagerank.values()) if pagerank else 0.0
            min_pagerank = min(pagerank.values()) if pagerank else 0.0
            
            for user in user_nodes:
                pagerank_results[user] = pagerank.get(user, 0.0)
            
            logger.info(f"  ✅ PageRank 計算完成：{non_zero_count}/{len(user_nodes)} 個用戶有非零值，範圍 [{min_pagerank:.6f}, {max_pagerank:.6f}]")
        except Exception as e:
            logger.warning(f"  無法計算 PageRank: {e}，設為 0")
            import traceback
            traceback.print_exc()
            for user in user_nodes:
                pagerank_results[user] = 0.0
        
        return pagerank_results

    # 注意：Eigenvector 計算已移至 yt_eigenvector.py
    # 此方法已移除，請使用 yt_eigenvector.py 進行 Eigenvector 計算

    def _calculate_user_pagerank(
        self,
        graph: nx.Graph,
        node_sentiments: Dict[str, str]
    ) -> Dict[str, float]:
        """
        計算每個用戶節點的 PageRank
        
        參數：
        - graph: NetworkX 無向圖（共現圖，只有用戶節點）
        - node_sentiments: 用戶節點 -> 情感標籤 的映射
        
        返回值：
        - {用戶名: pagerank_value}
        - 所有用戶節點都有值
        - 如果計算失敗，值設為 0.0
        
        邏輯：
        - 將無向圖轉換為有向圖（雙向邊）
        - 計算 PageRank（考慮邊權重）
        """
        # 建立有向圖（從無向圖轉換）
        directed_graph = nx.DiGraph()
        for u, v, data in graph.edges(data=True):
            weight = data.get('weight', 1)
            # 建立雙向邊
            directed_graph.add_edge(u, v, weight=weight)
            directed_graph.add_edge(v, u, weight=weight)
        
        # 取得所有節點（共現圖中只有用戶節點）
        user_nodes = list(graph.nodes())
        
        if len(user_nodes) == 0:
            logger.warning("  沒有用戶節點，無法計算 PageRank")
            return {}
        
        # 檢查是否有邊
        num_edges = directed_graph.number_of_edges()
        if num_edges == 0:
            logger.warning(f"  圖中沒有邊（{len(user_nodes)} 個節點），PageRank 將全部為 0")
            return {user: 0.0 for user in user_nodes}
        
        # 初始化結果字典
        pagerank_results = {}
        for user in user_nodes:
            pagerank_results[user] = 0.0
        
        # 計算 PageRank
        try:
            logger.info(f"  計算 PageRank（{len(user_nodes)} 個節點，{num_edges} 條邊）...")
            pagerank = nx.pagerank(directed_graph, weight='weight', max_iter=1000)
            
            # 檢查計算結果
            non_zero_count = sum(1 for v in pagerank.values() if v > 0)
            max_pagerank = max(pagerank.values()) if pagerank else 0.0
            min_pagerank = min(pagerank.values()) if pagerank else 0.0
            
            for user in user_nodes:
                pagerank_results[user] = pagerank.get(user, 0.0)
            
            logger.info(f"  ✅ PageRank 計算完成：{non_zero_count}/{len(user_nodes)} 個用戶有非零值，範圍 [{min_pagerank:.6f}, {max_pagerank:.6f}]")
        except Exception as e:
            logger.warning(f"  無法計算 PageRank: {e}，設為 0")
            import traceback
            traceback.print_exc()
            for user in user_nodes:
                pagerank_results[user] = 0.0
        
        return pagerank_results

    def _calculate_user_video_affinity(
        self,
        bipartite_graph: nx.Graph,
        user_nodes: Set[str],
        video_nodes: Set[str]
    ) -> Dict[str, Dict[str, Any]]:
        """
        計算用戶對影片的關注度
        
        參數：
        - bipartite_graph: User-Video 二分圖
        - user_nodes: 用戶節點集合
        - video_nodes: 影片節點集合
        
        返回值：
        {
            用戶名: {
                "video_count": int,           # 留言的影片數量
                "total_comments": int,        # 總留言次數
                "videos": List[str],          # 留言過的影片列表
                "top_video": Optional[str],    # 最常留言的影片
            }
        }
        """
        results = {}
        
        for user in user_nodes:
            if user not in bipartite_graph:
                results[user] = {
                    "video_count": 0,
                    "total_comments": 0,
                    "videos": [],
                    "top_video": None,
                }
                continue
            
            # 取得該用戶連接的所有影片
            connected_videos = []
            for neighbor in bipartite_graph.neighbors(user):
                if neighbor in video_nodes:
                    weight = bipartite_graph[user][neighbor].get('weight', 1)
                    connected_videos.append((neighbor, weight))
            
            # 按權重排序
            connected_videos.sort(key=lambda x: x[1], reverse=True)
            
            results[user] = {
                "video_count": len(connected_videos),
                "total_comments": sum(weight for _, weight in connected_videos),
                "videos": [video for video, _ in connected_videos],
                "top_video": connected_videos[0][0] if connected_videos else None,
            }
        
        logger.info(f"計算用戶對影片的關注度：{len(results)} 個用戶")
        
        return results

    def _calculate_event_support(
        self,
        youtube_data: List[Dict[str, Any]],
        video_to_legislator: Dict[str, str]
    ) -> Dict[str, Dict[str, Any]]:
        """
        計算事件前後支持度
        
        參數：
        - youtube_data: YouTube 影片資料列表（過濾後）
        - video_to_legislator: 影片網址 -> 立委名稱 的映射
        
        返回值：
        - {事件日期: {"event_title": str, "before_support": float, "after_support": float, "before_positive": int, "before_negative": int, "after_positive": int, "after_negative": int}}
        """
        event_support_stats = {}
        
        # 收集所有留言及其日期和情感標籤
        all_comments_with_date = []
        
        for video in youtube_data:
            video_url = video.get("影片網址", "")
            comments_data = video.get("留言資料", [])
            
            for comment_item in comments_data:
                main_comment = comment_item.get("主留言", {})
                if not main_comment:
                    continue
                
                main_user_raw = main_comment.get("用戶名", "").strip()
                main_user = self._normalize_username(main_user_raw)
                if not main_user:
                    continue
                
                # 取得留言時間
                comment_time_str = main_comment.get("時間", "") or main_comment.get("留言時間", "")
                comment_date = self._parse_comment_date(comment_time_str)
                
                # 取得情感標籤
                sentiment = self._get_user_sentiment(main_user_raw)
                
                if comment_date:
                    all_comments_with_date.append({
                        "date": comment_date,
                        "sentiment": sentiment,
                        "user": main_user
                    })
                
                # 處理回覆
                # 處理回覆（遞歸處理多層次回復）
                replies = comment_item.get("回覆", [])
                
                def process_reply_for_event_support(reply_dict: Dict[str, Any], parent_user: Optional[str]) -> None:
                    """處理回復，收集日期和情感資訊"""
                    reply_user_raw = reply_dict.get("回覆留言用戶", "").strip()
                    if not reply_user_raw:
                        reply_user_raw = reply_dict.get("回覆留言者", "").strip()
                    reply_user = self._normalize_username(reply_user_raw)
                    
                    if not reply_user:
                        return
                    
                    reply_time_str = reply_dict.get("時間", "")
                    if not reply_time_str:
                        reply_time_str = reply_dict.get("回覆留言時間", "")
                    reply_date = self._parse_comment_date(reply_time_str)
                    reply_sentiment = self._get_user_sentiment(reply_user_raw)
                    
                    if reply_date:
                        all_comments_with_date.append({
                            "date": reply_date,
                            "sentiment": reply_sentiment,
                            "user": reply_user
                        })
                
                self._process_nested_replies(replies, process_reply_for_event_support)
        
        # 對每個事件計算前後支持度
        logger.info(f"  開始計算事件支持度，共有 {len(COMMON_EVENTS)} 個事件，已收集 {len(all_comments_with_date)} 筆有日期的留言")
        
        for event in COMMON_EVENTS:
            event_date_str = event["date"]
            event_title = event["title"]
            
            try:
                event_date = datetime.strptime(event_date_str, "%Y-%m-%d").date()
            except Exception as e:
                logger.warning(f"  無法解析事件日期 {event_date_str}: {e}")
                continue
            
            # 事件前一個月（精確的一個月，例如：06/11-07/11）
            # 計算前一個月的開始日期（事件日期的前一個月同一天）
            if event_date.month == 1:
                before_start = event_date.replace(year=event_date.year - 1, month=12)
            else:
                before_start = event_date.replace(month=event_date.month - 1)
            before_end = event_date  # 事件日期（不包含）
            
            # 事件後一個月（精確的一個月，例如：07/11-08/11）
            # 計算後一個月的結束日期（事件日期的後一個月同一天）
            after_start = event_date  # 事件日期（包含）
            if event_date.month == 12:
                after_end = event_date.replace(year=event_date.year + 1, month=1)
            else:
                after_end = event_date.replace(month=event_date.month + 1)
            
            # 過濾留言
            before_comments = [c for c in all_comments_with_date if before_start <= c["date"] < before_end]
            after_comments = [c for c in all_comments_with_date if after_start <= c["date"] < after_end]
            
            # 計算支持度
            before_positive = len([c for c in before_comments if c["sentiment"] == "POSITIVE"])
            before_negative = len([c for c in before_comments if c["sentiment"] == "NEGATIVE"])
            before_total = before_positive + before_negative
            before_support = (before_positive / before_total * 100) if before_total > 0 else 0.0
            
            after_positive = len([c for c in after_comments if c["sentiment"] == "POSITIVE"])
            after_negative = len([c for c in after_comments if c["sentiment"] == "NEGATIVE"])
            after_total = after_positive + after_negative
            after_support = (after_positive / after_total * 100) if after_total > 0 else 0.0
            
            logger.debug(f"  事件 {event_title} ({event_date_str}): 前 [{before_start} - {before_end}): {before_total} 筆留言 (POSITIVE: {before_positive}, NEGATIVE: {before_negative}, 支持度: {before_support:.2f}%); 後 [{after_start} - {after_end}): {after_total} 筆留言 (POSITIVE: {after_positive}, NEGATIVE: {after_negative}, 支持度: {after_support:.2f}%)")
            
            event_support_stats[event_date_str] = {
                "event_title": event_title,
                "event_date": event_date_str,
                "before_support": before_support,
                "after_support": after_support,
                "before_positive": before_positive,
                "before_negative": before_negative,
                "after_positive": after_positive,
                "after_negative": after_negative,
                "before_total": before_total,
                "after_total": after_total
            }
        
        return event_support_stats

    def _parse_comment_date(self, time_str: str) -> Optional[date]:
        """
        解析留言日期
        
        參數：
        - time_str: 時間字符串（可能是 ISO 格式或相對時間）
        
        返回值：
        - date 對象或 None
        """
        import re
        
        if not time_str:
            return None
        
        try:
            # 格式1: ISO 格式 "2024-01-01T00:00:00Z"
            if 'T' in time_str and ('Z' in time_str or '+' in time_str):
                dt = datetime.fromisoformat(time_str.replace('Z', '+00:00').split('+')[0])
                return dt.date()
            
            # 格式2: 日期格式 "2024-01-01"
            if re.match(r'\d{4}-\d{2}-\d{2}', time_str):
                return datetime.strptime(time_str.split('T')[0], "%Y-%m-%d").date()
            
            # 格式3: 相對時間 "4 個月前"、"2 小時前" 等
            # 這裡簡化處理，如果無法解析則返回 None
            # 實際應用中可能需要更複雜的相對時間解析
            
        except Exception as e:
            logger.debug(f"無法解析時間字符串 '{time_str}': {e}")
        
        return None

    @staticmethod
    def _compute_modularity_by_sentiment(
        graph: nx.Graph,
        node_sentiments: Dict[str, str],
        sentiment_filter: Optional[str] = None
    ) -> Tuple[float, float, Dict[str, List[str]], Dict[str, int]]:
        """
        手動計算真正的雙社群 Modularity（POSITIVE vs NEGATIVE）
        
        參數：
        - graph: NetworkX 無向圖（共現圖，只有用戶節點，邊是共現關係）
        - node_sentiments: 用戶節點 -> 情感標籤 的映射
        - sentiment_filter: 情感過濾（"POSITIVE" 只計算正面，"NEGATIVE" 只計算負面，None 計算總體）
        
        返回值：
        - (modularity 值, 矩陣密度, 按社群分組的節點列表, 邊分佈統計)
          - modularity 值：Q 值，範圍通常在 -1 到 1 之間
          - 矩陣密度：實際邊數 / 最大可能邊數
          - 按社群分組的節點列表：{情感標籤: [節點列表]}
          - 邊分佈統計：{邊類型: 數量}
        
        公式（手動計算，不使用 NetworkX）：
        Q = (1/2m) × Σ [A_uv - (k_u × k_v)/(2m)] × δ(c_u, c_v)
        
        其中：
        - m：總邊權重（所有共現邊的權重總和）
        - A_uv：邊 (u, v) 的實際權重（兩用戶共同出現的影片數量）
        - k_u, k_v：節點 u 和 v 的度數（連接的邊權重總和）
        - δ(c_u, c_v)：Kronecker Delta 函數
          - = 1 當 u 和 v 屬於同一社群（都是 POSITIVE 或都是 NEGATIVE）
          - = 0 當 u 和 v 屬於不同社群或包含 NEUTRAL/找不到標籤的用戶
        
        意義：
        - Q > 0：同立場用戶傾向在同一影片下留言（分群明顯，同溫層效應）
        - Q ≈ 0：用戶留言分布接近隨機（沒有明顯分群）
        - Q < 0：對立陣營反而常在同一影片下留言（POSITIVE 常與 NEGATIVE 共現）
        
        注意：
        - 完全手動計算，不使用 NetworkX 的 modularity 函數
        - 只有當存在至少兩個社群時才能計算分離度
        - 基於共現網路（Co-Comment Network），反映「議題場域」中的輿論聚集
        """
        # 如果圖中沒有節點，直接返回 0
        if graph.number_of_nodes() == 0:
            return 0.0, 0.0, {}, {}

        # 取得所有節點（共現圖中只有用戶節點）
        user_nodes = set(graph.nodes())
        
        # 如果指定了情感過濾，只保留該情感的節點和相關邊
        if sentiment_filter:
            filtered_nodes = {node for node in user_nodes if node_sentiments.get(node) == sentiment_filter}
            if not filtered_nodes:
                return 0.0, 0.0, {}, {}
            # 建立子圖（只包含該情感的節點）
            graph = graph.subgraph(filtered_nodes).copy()
            user_nodes = filtered_nodes

        # 計算總邊數 m（權重總和）
        # 共現圖中只有用戶-用戶邊，沒有影片節點
        total_weight = 0
        for u, v, data in graph.edges(data=True):
            total_weight += data.get('weight', 1)
        m = total_weight

        # 根據情感標籤將用戶節點劃分為不同社群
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
        # 共現圖中只有用戶-用戶邊，沒有影片節點
        for u, v, data in graph.edges(data=True):
            weight = data.get('weight', 1)  # 邊的權重
            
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
        # 公式：Q = (1/2m) × Σ [A_ij - (k_i × k_j)/(2m)] × δ(c_i, c_j)
        # 
        # 變數說明（針對共現網路）：
        # - i, j：兩個用戶節點（在代碼中記為 u, v）
        # - A_ij（A_uv）：邊 (i, j) 的實際權重
        #   * 在共現圖中 = 用戶 i 和用戶 j 共同出現的影片數量
        #   * 例如：如果用戶 A 和用戶 B 在 3 個影片下都留言，則 A_AB = 3
        # - k_i, k_j（k_u, k_v）：節點 i 和 j 的度數（連接的邊權重總和）
        #   * k_i = 用戶 i 與所有其他用戶共同出現的總次數
        #   * 例如：用戶 A 與用戶 B 共同出現 3 次，與用戶 C 共同出現 2 次，則 k_A = 3 + 2 = 5
        #   * 注意：k_i 不是用戶 i 的留言總數，而是該用戶與其他用戶共現的總次數
        # - m：總邊權重（所有邊的權重總和）
        #   * m = Σ A_ij（所有邊的權重相加）
        #   * 例如：如果有 3 條邊，權重分別是 2, 3, 1，則 m = 2 + 3 + 1 = 6
        # - 2m：總邊權重的兩倍（用於正規化）
        #   * 注意：2m 不是節點數，而是邊權重總和的兩倍
        # 
        # 計算原理：
        # 1. A_ij：邊 (i, j) 的實際權重（兩用戶共同出現的影片數量）
        # 2. (k_i × k_j)/(2m)：在隨機圖中，邊 (i, j) 的預期權重
        #    - 這是在隨機分配邊的情況下，兩個節點之間預期會有的權重
        #    - k_i × k_j 表示兩個節點的「連接潛力」
        #    - 除以 2m 進行正規化
        # 3. A_ij - (k_i × k_j)/(2m)：實際與預期的差異
        #    - 如果 > 0：實際互動比隨機預期多（同社群傾向）
        #    - 如果 < 0：實際互動比隨機預期少（跨社群傾向）
        # 4. δ(c_i, c_j)：Kronecker Delta 函數
        #    - = 1 當 i 和 j 屬於同一社群（都是 POSITIVE 或都是 NEGATIVE）
        #    - = 0 當 i 和 j 屬於不同社群或包含 NEUTRAL/找不到標籤
        # 5. 只累加同社群邊的貢獻（δ = 1）
        # 6. 最後除以 (2m) 正規化，得到 Q 值（範圍通常在 -1 到 1 之間）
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
            # 度數 k_i = 節點 i 連接的所有邊的權重總和
            # 共現圖中只有用戶-用戶邊，沒有影片節點
            node_degrees = {}
            for node in user_nodes:
                # 計算該節點連接的所有邊的權重總和
                degree = 0
                for neighbor in graph.neighbors(node):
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
                # 共現圖中只有用戶-用戶邊，沒有影片節點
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

        # 計算矩陣密度（實際邊數 / 最大可能邊數）
        # 用於評估用戶網絡的連通程度
        # 共現圖中只有用戶節點
        n_user_nodes = len(user_nodes)
        # 計算實際的邊數（所有邊都是用戶-用戶邊）
        actual_edges = graph.number_of_edges()
        max_possible_edges = n_user_nodes * (n_user_nodes - 1) / 2  # 完全圖的邊數
        matrix_density = actual_edges / max_possible_edges if max_possible_edges > 0 else 0.0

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
        
        # 🔹 步驟 1：計算「沒過濾」的 Q 值（使用原始資料）
        logger.info(f"{legislator_name}: 開始計算沒過濾的 Q 值...")
        graph_no_filter, node_sentiments_no_filter, _ = self._build_cocomment_graph(legislator_videos, video_to_legislator)
        
        # 計算沒過濾的三個 Q 值：總體、正面、負面
        modularity_no_filter = 0.0
        modularity_positive_no_filter = 0.0
        modularity_negative_no_filter = 0.0
        
        if graph_no_filter.number_of_nodes() > 0:
            # 總體 Q 值（沒過濾）
            modularity_no_filter, _, _, _ = self._compute_modularity_by_sentiment(
                graph_no_filter, node_sentiments_no_filter, sentiment_filter=None
            )
            logger.info(f"{legislator_name}: 沒過濾的總體 Q 值 = {modularity_no_filter:.6f}")
            
            # 正面 Q 值（沒過濾）
            modularity_positive_no_filter, _, _, _ = self._compute_modularity_by_sentiment(
                graph_no_filter, node_sentiments_no_filter, sentiment_filter="POSITIVE"
            )
            logger.info(f"{legislator_name}: 沒過濾的正面 Q 值 = {modularity_positive_no_filter:.6f}")
            
            # 負面 Q 值（沒過濾）
            modularity_negative_no_filter, _, _, _ = self._compute_modularity_by_sentiment(
                graph_no_filter, node_sentiments_no_filter, sentiment_filter="NEGATIVE"
            )
            logger.info(f"{legislator_name}: 沒過濾的負面 Q 值 = {modularity_negative_no_filter:.6f}")
        else:
            logger.warning(f"{legislator_name}: 沒過濾的圖中沒有節點")
        
        # 🔹 步驟 2：檢測並過濾機器人或大量重複發言
        # 使用平均值 + 3標準差作為閾值，移除發言次數異常的用戶
        filtered_videos, spam_stats = self._detect_and_filter_spam(legislator_videos, video_to_legislator)
        
        logger.info(f"{legislator_name}: 過濾前總留言數={spam_stats['total_comments']}, "
                   f"過濾後有效留言數={spam_stats['valid_comments']}, "
                   f"過濾用戶數={spam_stats['filtered_users']}, "
                   f"過濾相似留言數={spam_stats.get('filtered_similar_comments', 0)}")
        
        # 🔹 步驟 3：建立三種圖（二分圖、共現圖、回覆圖）
        # 3.1 建立 User-Video 二分圖（基礎圖）
        logger.info(f"{legislator_name}: 開始建立 User-Video 二分圖...")
        bipartite_graph, node_sentiments, user_nodes, video_nodes = self._build_bipartite_graph(
            filtered_videos, video_to_legislator
        )
        
        # 如果圖中沒有節點，跳過分析
        if len(user_nodes) == 0:
            logger.warning(f"{legislator_name}: 過濾後沒有用戶節點，跳過")
            return None
        
        logger.info(f"{legislator_name}: 二分圖建圖完成 - {len(user_nodes)} 個用戶節點，{len(video_nodes)} 個影片節點，{bipartite_graph.number_of_edges()} 條邊")
        
        # 3.2 從二分圖投影生成共現圖（主要分析用）
        logger.info(f"{legislator_name}: 從二分圖投影生成共現圖...")
        graph = self._build_cocomment_graph_from_bipartite(bipartite_graph, user_nodes, node_sentiments)
        logger.info(f"{legislator_name}: 共現圖建圖完成 - {graph.number_of_nodes()} 個用戶節點，{graph.number_of_edges()} 條共現邊")
        
        # 3.3 建立回覆網路作為對照（驗證稀疏度）
        logger.info(f"{legislator_name}: 建立回覆網路...")
        graph_reply, node_sentiments_reply, user_comment_stats = self._build_reply_graph(filtered_videos, video_to_legislator)
        logger.info(f"{legislator_name}: 回覆圖建圖完成 - {graph_reply.number_of_nodes()} 個用戶節點，{graph_reply.number_of_edges()} 條回覆邊（對照用）")
        
        # 計算「有過濾」的 Modularity 及相關指標（共現圖）
        # 1. 總體 Q 值（不分支持、反對）
        modularity_value, matrix_density, communities, edge_distribution = self._compute_modularity_by_sentiment(
            graph, node_sentiments, sentiment_filter=None
        )
        logger.info(f"{legislator_name}: 共現圖 Q 值（總體） = {modularity_value:.6f}")
        
        # 2. 正面（反對罷免）Q 值
        modularity_positive, _, communities_positive, edge_distribution_positive = self._compute_modularity_by_sentiment(
            graph, node_sentiments, sentiment_filter="POSITIVE"
        )
        logger.info(f"{legislator_name}: 共現圖 Q 值（正面/反對罷免） = {modularity_positive:.6f}")
        
        # 3. 負面（支持罷免）Q 值
        modularity_negative, _, communities_negative, edge_distribution_negative = self._compute_modularity_by_sentiment(
            graph, node_sentiments, sentiment_filter="NEGATIVE"
        )
        logger.info(f"{legislator_name}: 共現圖 Q 值（負面/支持罷免） = {modularity_negative:.6f}")
        
        # 計算回覆圖的 Modularity（如果回覆圖有邊）
        modularity_reply = 0.0
        communities_reply = {}
        edge_distribution_reply = {}
        if graph_reply.number_of_edges() > 0:
            modularity_reply, _, communities_reply, edge_distribution_reply = self._compute_modularity_by_sentiment(
                graph_reply, node_sentiments_reply
            )
            logger.info(f"{legislator_name}: 回覆圖 Q 值 = {modularity_reply:.6f}")
        else:
            logger.info(f"{legislator_name}: 回覆圖沒有邊，跳過 Modularity 計算")

        # 🔹 步驟 4：計算中心性指標（區分有向/無向）
        logger.info(f"{legislator_name}: 開始計算中心性指標（區分共現圖和回覆圖）...")
        user_centrality_values = self._calculate_user_centrality(graph, graph_reply, node_sentiments)
        logger.info(f"{legislator_name}: 中心性指標計算完成，共 {len(user_centrality_values)} 個用戶有值")
        
        # 🔹 步驟 4.5：計算用戶對影片的關注度
        logger.info(f"{legislator_name}: 開始計算用戶對影片的關注度...")
        user_video_affinity = self._calculate_user_video_affinity(bipartite_graph, user_nodes, video_nodes)
        logger.info(f"{legislator_name}: 用戶對影片的關注度計算完成，共 {len(user_video_affinity)} 個用戶")

        # 🔹 步驟 5：計算事件前後支持度
        logger.info(f"{legislator_name}: 開始計算事件前後支持度...")
        event_support_stats = self._calculate_event_support(filtered_videos, video_to_legislator)
        logger.info(f"{legislator_name}: 事件支持度計算完成，共 {len(event_support_stats)} 個事件")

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
            "modularity": modularity_value,  # Modularity 值（共現圖，總體，有過濾）
            "modularity_positive": modularity_positive,  # Modularity 值（正面/反對罷免，有過濾）
            "modularity_negative": modularity_negative,  # Modularity 值（負面/支持罷免，有過濾）
            "modularity_no_filter": modularity_no_filter,  # Modularity 值（總體，沒過濾）
            "modularity_positive_no_filter": modularity_positive_no_filter,  # Modularity 值（正面，沒過濾）
            "modularity_negative_no_filter": modularity_negative_no_filter,  # Modularity 值（負面，沒過濾）
            "modularity_reply": modularity_reply,  # Modularity 值（回覆圖）
            "communities": communities,  # 共現圖的社群分佈
            "communities_reply": communities_reply,  # 回覆圖的社群分佈
            "edge_distribution": edge_distribution,  # 共現圖的邊分佈
            "edge_distribution_reply": edge_distribution_reply,  # 回覆圖的邊分佈
            # 圖的邊和節點資料（用於 Excel 輸出）
            "cocomment_graph": graph,  # 共現圖
            "reply_graph": graph_reply,  # 回覆圖
            "bipartite_graph": bipartite_graph,  # 二分圖
            "user_nodes": user_nodes,  # 用戶節點集合
            "video_nodes": video_nodes,  # 影片節點集合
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
            # 中心性指標（每個用戶的中心性值，區分共現圖和回覆圖）
            "user_centrality_values": user_centrality_values,  # {用戶名: {"pagerank_cocomment": float, "pagerank_reply": float, "eigenvector_cocomment": float, "eigenvector_reply_in": float, "eigenvector_reply_out": float}}
            # 用戶對影片的關注度
            "user_video_affinity": user_video_affinity,  # {用戶名: {"video_count": int, "total_comments": int, "videos": List[str], "top_video": str}}
            # 回覆圖統計
            "reply_graph_nodes": graph_reply.number_of_nodes(),  # 回覆圖節點數
            "reply_graph_edges": graph_reply.number_of_edges(),  # 回覆圖邊數
            # 二分圖統計
            "bipartite_graph_user_nodes": len(user_nodes),  # 二分圖用戶節點數
            "bipartite_graph_video_nodes": len(video_nodes),  # 二分圖影片節點數
            "bipartite_graph_edges": bipartite_graph.number_of_edges(),  # 二分圖邊數
            # 用戶留言統計（每個用戶的留言對象、次數、有效數）
            "user_comment_stats": user_comment_stats,  # {用戶名: {"comment_targets": list, "comment_count": int, "valid_comment_count": int}}
            # 用戶情感標籤映射（用於 Excel 輸出）
            "node_sentiments": node_sentiments,  # {用戶名: 情感標籤}
            # 事件前後支持度統計
            "event_support_stats": event_support_stats,  # {事件日期: {"event_title": str, "before_support": float, "after_support": float, ...}}
        }
        
        return result

    def analyze_videos(
        self,
        targets: Optional[List[str]] = None,
        target_type: str = "legislator",
    ) -> List[Dict[str, Any]]:
        """
        分析每支影片的社群結構（影片級統計）
        
        參數：
        - targets: 目標立委名稱列表
        - target_type: 目標類型
        
        返回：
        - 每支影片的分析結果列表，包含：
          - video_url: 影片網址
          - video_title: 影片標題
          - legislator: 所屬立委
          - modularity: 該影片的 Q 值
          - num_users: 討論用戶數
          - num_positive: 正面用戶數
          - num_negative: 負面用戶數
          - top_users: 該影片的意見領袖（前10名 PageRank）
        """
        # 1. 載入用戶情感標籤
        self._load_user_sentiments(targets)
        
        # 2. 讀取影片資料
        all_data, file_to_legislator = self._load_youtube_json_files(targets, target_type)
        
        logger.info(f"開始分析影片級統計，共 {len(all_data)} 支影片")
        
        video_results = []
        
        # 3. 建立影片網址到立委的映射
        # 由於 JSON 檔案結構，每個檔案包含一個立委的所有影片
        # 我們需要重新讀取檔案來建立正確的映射
        video_to_legislator_map = {}
        data_dir = self.backup_dir / target_type
        
        # 如果指定目標，只讀取指定檔案的資料
        if targets:
            for target in targets:
                json_file = data_dir / f"{target}.json"
                if json_file.exists():
                    try:
                        with open(json_file, 'r', encoding='utf-8') as f:
                            data = json.load(f)
                            # 處理 JSON 可能是 list 或 dict 的情況
                            video_list = data if isinstance(data, list) else [data]
                            for video_data in video_list:
                                video_url = video_data.get("影片網址", "")
                                if video_url:
                                    video_to_legislator_map[video_url] = target
                    except Exception as e:
                        logger.error(f"讀取 {json_file} 失敗: {e}")
        else:
            # 讀取目錄下所有 JSON 檔案
            for json_file in data_dir.glob("*.json"):
                try:
                    legislator_name = json_file.stem
                    with open(json_file, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                        video_list = data if isinstance(data, list) else [data]
                        for video_data in video_list:
                            video_url = video_data.get("影片網址", "")
                            if video_url:
                                video_to_legislator_map[video_url] = legislator_name
                except Exception as e:
                    logger.error(f"讀取 {json_file} 失敗: {e}")
        
        # 4. 遍歷每支影片
        for idx, video_data in enumerate(all_data, 1):
            video_url = video_data.get("影片網址", "")
            if not video_url:
                continue
            
            legislator_name = video_to_legislator_map.get(video_url, "未知")
            
            logger.info(f"分析影片 {idx}/{len(all_data)}: {video_url[:50]}... (立委: {legislator_name})")
            
            # 5. 過濾資料
            video_to_legislator = {video_url: legislator_name}
            filtered_videos, spam_stats = self._detect_and_filter_spam(
                [video_data], video_to_legislator
            )
            
            if not filtered_videos:
                logger.warning(f"影片 {video_url} 過濾後無資料")
                continue
            
            # 6. 建立網路圖（只使用共現圖，因為單一影片的回覆圖會非常稀疏）
            graph, node_sentiments, _ = self._build_cocomment_graph(
                filtered_videos, video_to_legislator
            )
            
            if graph.number_of_nodes() == 0:
                logger.warning(f"影片 {video_url} 沒有用戶節點")
                continue
            
            # 7. 計算 Q 值
            modularity, _, communities, edge_distribution = self._compute_modularity_by_sentiment(
                graph, node_sentiments
            )
            
            # 8. 計算 PageRank（找意見領袖）
            pagerank = self._calculate_user_pagerank(graph, node_sentiments)
            top_users = sorted(pagerank.items(), key=lambda x: x[1], reverse=True)[:10]
            
            # 9. 計算統計
            num_users = graph.number_of_nodes()
            num_positive = len(communities.get("POSITIVE", []))
            num_negative = len(communities.get("NEGATIVE", []))
            num_neutral = len(communities.get("NEUTRAL", []))
            
            positive_ratio = (num_positive / num_users * 100) if num_users > 0 else 0.0
            negative_ratio = (num_negative / num_users * 100) if num_users > 0 else 0.0
            
            # 10. 收集結果
            video_results.append({
                "video_url": video_url,
                "video_title": video_data.get("影片標題", "未知"),
                "legislator": legislator_name,
                "modularity": modularity,
                "num_users": num_users,
                "num_edges": graph.number_of_edges(),
                "num_positive": num_positive,
                "num_negative": num_negative,
                "num_neutral": num_neutral,
                "positive_ratio": positive_ratio,
                "negative_ratio": negative_ratio,
                "edge_distribution": edge_distribution,
                "top_users": [
                    {
                        "user": u, 
                        "pagerank": f"{pr:.6f}",
                        "sentiment": node_sentiments.get(u, "未知")
                    } 
                    for u, pr in top_users
                ],
                "total_comments": spam_stats.get("total_comments", 0),
                "valid_comments": spam_stats.get("valid_comments", 0),
            })
        
        logger.info(f"影片級分析完成，共 {len(video_results)} 支影片")
        
        # 只返回高留言數的影片（按留言數排序，取前 20 名）
        if video_results:
            video_results_sorted = sorted(
                video_results, 
                key=lambda x: x.get("total_comments", 0), 
                reverse=True
            )
            top_n = min(20, len(video_results_sorted))
            top_videos = video_results_sorted[:top_n]
            logger.info(f"選取前 {top_n} 支高留言數影片（留言數範圍：{top_videos[-1].get('total_comments', 0)} - {top_videos[0].get('total_comments', 0)}）")
            return top_videos
        
        return video_results

    def analyze_all_legislators_combined(
        self,
        targets: Optional[List[str]] = None,
        target_type: str = "legislator",
    ) -> Dict[str, Any]:
        """
        全立委總網路分析：整合所有立委的資料 + 「大罷免」事件，建立一張大網路
        
        參數：
        - targets: 目標立委名稱列表
        - target_type: 目標類型
        
        返回：
        - 包含全網路分析結果的字典：
          - modularity: 總 Q 值（1 個，包含所有立委 + 大罷免事件）
          - user_pagerank: 所有用戶的 PageRank 值
          - user_eigenvector: 所有用戶的 Eigenvector 值
          - num_nodes: 總節點數
          - num_edges: 總邊數
          - communities: 社群分佈
          - edge_distribution: 邊分佈統計
        """
        logger.info("="*60)
        logger.info("開始全立委總網路分析（包含「大罷免」事件）...")
        logger.info("="*60)
        
        # 1. 自動包含「大罷免」事件
        include_events = ["大罷免"]
        
        # 2. 載入用戶情感標籤（包含立委和事件）
        self._load_user_sentiments(targets, include_events)
        
        # 3. 讀取立委資料
        all_data, file_to_legislator = self._load_youtube_json_files(targets, target_type)
        
        # 4. 自動包含「大罷免」事件資料
        logger.info("自動讀取「大罷免」事件資料...")
        event_data, event_file_map = self._load_youtube_json_files(include_events, "event")
        if event_data:
            all_data.extend(event_data)
            file_to_legislator.update(event_file_map)
            logger.info(f"已整合「大罷免」事件資料：{len(event_data)} 支影片")
        
        if not all_data:
            logger.warning("沒有資料可分析")
            return None
        
        logger.info(f"總共讀取 {len(all_data)} 支影片的資料（包含立委 + 大罷免事件）")
        
        # 4. 建立影片網址到立委/事件的映射（整合所有立委 + 大罷免事件）
        # 重新讀取檔案以建立正確的映射（因為 all_data 中沒有保留檔案資訊）
        video_to_legislator = {}
        data_dir = self.backup_dir / target_type
        
        # 讀取立委資料的映射
        if targets:
            for target in targets:
                json_file = data_dir / f"{target}.json"
                if json_file.exists():
                    try:
                        with open(json_file, 'r', encoding='utf-8') as f:
                            data = json.load(f)
                            video_list = data if isinstance(data, list) else [data]
                            for video_data in video_list:
                                video_url = video_data.get("影片網址", "")
                                if video_url:
                                    video_to_legislator[video_url] = target
                    except Exception as e:
                        logger.error(f"讀取 {json_file} 失敗: {e}")
        else:
            # 讀取目錄下所有 JSON 檔案
            for json_file in data_dir.glob("*.json"):
                try:
                    legislator_name = json_file.stem
                    with open(json_file, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                        video_list = data if isinstance(data, list) else [data]
                        for video_data in video_list:
                            video_url = video_data.get("影片網址", "")
                            if video_url:
                                video_to_legislator[video_url] = legislator_name
                except Exception as e:
                    logger.error(f"讀取 {json_file} 失敗: {e}")
        
        # 讀取「大罷免」事件資料的映射
        event_dir = self.backup_dir / "event"
        event_json_file = event_dir / "大罷免.json"
        if event_json_file.exists():
            try:
                with open(event_json_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    video_list = data if isinstance(data, list) else [data]
                    for video_data in video_list:
                        video_url = video_data.get("影片網址", "")
                        if video_url:
                            # 如果影片已經在立委映射中，保留立委映射（不覆蓋）
                            if video_url not in video_to_legislator:
                                video_to_legislator[video_url] = "大罷免"
            except Exception as e:
                logger.error(f"讀取 {event_json_file} 失敗: {e}")
        
        # 4. 過濾資料（使用與單立委分析相同的過濾邏輯）
        logger.info("開始過濾機器人和相似留言...")
        filtered_videos, spam_stats = self._detect_and_filter_spam(all_data, video_to_legislator)
        
        logger.info(f"過濾前總留言數={spam_stats['total_comments']}, "
                   f"過濾後有效留言數={spam_stats['valid_comments']}, "
                   f"過濾用戶數={spam_stats['filtered_users']}, "
                   f"過濾相似留言數={spam_stats.get('filtered_similar_comments', 0)}")
        
        if not filtered_videos:
            logger.warning("過濾後沒有資料")
            return None
        
        # 5. 建立 User-Video 二分圖（整合所有立委）
        logger.info("建立整合所有立委的 User-Video 二分圖...")
        bipartite_graph, node_sentiments, user_nodes, video_nodes = self._build_bipartite_graph(
            filtered_videos, video_to_legislator
        )
        
        if len(user_nodes) == 0:
            logger.warning("整合網路中沒有用戶節點")
            return None
        
        logger.info(f"整合二分圖建圖完成 - {len(user_nodes)} 個用戶節點，{len(video_nodes)} 個影片節點，{bipartite_graph.number_of_edges()} 條邊")
        
        # 6. 從二分圖投影生成共現圖（整合所有立委）
        logger.info("從二分圖投影生成整合共現圖...")
        cocomment_graph = self._build_cocomment_graph_from_bipartite(bipartite_graph, user_nodes, node_sentiments)
        logger.info(f"整合共現圖建圖完成 - {cocomment_graph.number_of_nodes()} 個用戶節點，{cocomment_graph.number_of_edges()} 條共現邊")
        
        # 7. 建立回覆網路（整合所有立委）
        logger.info("建立整合回覆網路...")
        reply_graph, node_sentiments_reply, user_comment_stats = self._build_reply_graph(filtered_videos, video_to_legislator)
        logger.info(f"整合回覆圖建圖完成 - {reply_graph.number_of_nodes()} 個用戶節點，{reply_graph.number_of_edges()} 條回覆邊")
        
        # 8. 計算總 Q 值（基於共現圖）
        logger.info("計算整合網路的總 Q 值...")
        modularity_value, matrix_density, communities, edge_distribution = self._compute_modularity_by_sentiment(
            cocomment_graph, node_sentiments
        )
        logger.info(f"整合網路總 Q 值 = {modularity_value:.6f}")
        
        # 注意：Eigenvector 計算已移至 yt_eigenvector.py
        
        # 10. 建立用戶屬性映射（每個用戶參與哪些立委、立場 pos/neg）
        logger.info("建立用戶屬性映射...")
        user_attributes = {}
        for video_data in filtered_videos:
            video_url = video_data.get("影片網址", "")
            legislator_name = video_to_legislator.get(video_url, "未知")
            
            # 處理留言資料（正確的資料結構）
            comments_data = video_data.get("留言資料", [])
            for comment_item in comments_data:
                # 處理主留言
                main_comment = comment_item.get("主留言", {})
                if main_comment:
                    main_user_raw = main_comment.get("用戶名", "").strip()
                    user_id = self._normalize_username(main_user_raw)
                    if user_id:  # 移除 node_sentiments 的條件，讓所有用戶都被加入
                        if user_id not in user_attributes:
                            user_attributes[user_id] = {
                                "legislators": set(),
                                "sentiment": node_sentiments.get(user_id, "未知")
                            }
                        # 加入 legislator_name（可能是立委名稱或事件名稱）
                        if legislator_name and legislator_name != "未知":
                            user_attributes[user_id]["legislators"].add(legislator_name)
                
                # 處理回覆
                for reply in comment_item.get("回覆", []):
                    reply_user_raw = reply.get("回覆留言用戶", "").strip()
                    user_id = self._normalize_username(reply_user_raw)
                    if user_id:  # 移除 node_sentiments 的條件，讓所有用戶都被加入
                        if user_id not in user_attributes:
                            user_attributes[user_id] = {
                                "legislators": set(),
                                "sentiment": node_sentiments.get(user_id, "未知")
                            }
                        # 加入 legislator_name（可能是立委名稱或事件名稱）
                        if legislator_name and legislator_name != "未知":
                            user_attributes[user_id]["legislators"].add(legislator_name)
        
        # 轉換集合為列表以便序列化
        for user_id, attrs in user_attributes.items():
            attrs["legislators"] = list(attrs["legislators"])
        
        # 統計資訊
        users_with_legislators = sum(1 for attrs in user_attributes.values() if attrs.get("legislators"))
        logger.info(f"✅ 用戶屬性映射完成：{len(user_attributes)} 個用戶，{users_with_legislators} 個用戶有立委資訊")
        
        # 11. 組裝結果
        result = {
            "modularity": modularity_value,
            "num_nodes": cocomment_graph.number_of_nodes(),
            "num_edges": cocomment_graph.number_of_edges(),
            "total_weight_m": sum(data.get('weight', 1) for _, _, data in cocomment_graph.edges(data=True)),
            "matrix_density": matrix_density,
            "communities": communities,
            "edge_distribution": edge_distribution,
            "user_attributes": user_attributes,  # {用戶名: {"legislators": List[str], "sentiment": str}}
            "node_sentiments": node_sentiments,  # {用戶名: 情感標籤}
            "cocomment_graph": cocomment_graph,  # 保留圖結構，供 yt_eigenvector.py 使用
            "reply_graph": reply_graph,  # 保留圖結構，供 yt_eigenvector.py 使用
            "spam_stats": spam_stats,
        }
        
        logger.info("✅ 全立委總網路分析完成")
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
        all_data, file_to_legislator = self._load_youtube_json_files(targets, target_type)
        
        # 步驟 3：按立委分組資料（重新讀取檔案以建立正確映射）
        # 因為讀取時所有影片混在一起，需要重新分組
        # 傳入已讀取的資料，如果只有一個立委可以直接使用
        legislator_to_videos = self._group_videos_by_legislator(all_data, file_to_legislator, target_type)
        
        total_videos = sum(len(videos) for videos in legislator_to_videos.values())
        logger.info(f"總共讀取 {total_videos} 個影片的資料，分屬 {len(legislator_to_videos)} 位立委")
        
        # 步驟 4：每個立委分別計算 Modularity（可選：並行處理）
        # 檢查是否使用多進程並行處理（預設啟用）
        use_parallel = getattr(self, 'use_parallel', True)
        max_workers = getattr(self, 'max_workers', 6)
        
        if use_parallel and len(legislator_to_videos) > 1:
            # 使用多進程並行處理
            logger.info(f"使用多進程並行處理（{max_workers} 個工作進程）...")
            results = self._analyze_parallel(legislator_to_videos, max_workers)
        else:
            # 順序處理（單進程）
            logger.info("使用順序處理（單進程）...")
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

    def _analyze_parallel(
        self,
        legislator_to_videos: Dict[str, List[Dict[str, Any]]],
        max_workers: int
    ) -> List[Dict[str, Any]]:
        """
        使用多進程並行處理多個立委的分析
        
        參數：
        - legislator_to_videos: 立委名稱 -> 影片列表 的映射
        - max_workers: 最大工作進程數
        
        返回值：
        - 所有立委的分析結果列表
        
        注意：
        - 如果發生記憶體錯誤，會自動降低進程數並重試
        """
        # 注意：由於類別方法無法直接序列化，我們需要將資料和參數傳遞給工作函數
        # 建立工作函數所需的參數
        backup_dir_str = str(self.backup_dir)
        mongo_uri = self.mongo_uri
        db_name = self.db_name
        
        # 準備工作任務
        tasks = []
        for legislator_name, videos in legislator_to_videos.items():
            tasks.append((legislator_name, videos, backup_dir_str, mongo_uri, db_name))
        
        # 嘗試執行並行處理，如果記憶體不足則降低進程數
        current_workers = max_workers
        max_retries = 3  # 最多重試 3 次
        
        for retry in range(max_retries):
            try:
                results: List[Dict[str, Any]] = []
                memory_errors = 0
                
                with ProcessPoolExecutor(max_workers=current_workers) as executor:
                    # 提交所有任務
                    future_to_legislator = {
                        executor.submit(_analyze_single_legislator_worker, task): task[0]
                        for task in tasks
                    }
                    
                    # 收集結果
                    completed = 0
                    for future in as_completed(future_to_legislator):
                        legislator_name = future_to_legislator[future]
                        try:
                            result = future.result()
                            if result:
                                results.append(result)
                                completed += 1
                                logger.info(f"✅ {legislator_name} 分析完成 ({completed}/{len(tasks)})")
                            else:
                                logger.warning(f"⚠️ {legislator_name} 分析失敗或無資料")
                        except MemoryError as e:
                            memory_errors += 1
                            logger.warning(f"⚠️ {legislator_name} 分析時記憶體不足: {e}")
                            # 如果記憶體錯誤太多，降低進程數並重試
                            if memory_errors >= 2 and retry < max_retries - 1:
                                logger.warning(f"記憶體錯誤過多（{memory_errors} 個），降低進程數從 {current_workers} 到 {max(1, current_workers - 2)} 並重試...")
                                current_workers = max(1, current_workers - 2)
                                # 重新建立任務列表（只處理失敗的任務）
                                completed_legislators = {r["legislator_name"] for r in results}
                                tasks = [
                                    (name, legislator_to_videos[name], backup_dir_str, mongo_uri, db_name)
                                    for name in legislator_to_videos.keys()
                                    if name not in completed_legislators
                                ]
                                break
                        except Exception as e:
                            logger.error(f"❌ {legislator_name} 分析時發生錯誤: {e}")
                            import traceback
                            traceback.print_exc()
                    
                    # 如果成功完成所有任務，返回結果
                    if completed >= len(tasks) or memory_errors == 0:
                        return results
                    
                    # 如果有記憶體錯誤且還有重試機會，降低進程數並重試
                    if memory_errors > 0 and retry < max_retries - 1:
                        logger.warning(f"檢測到 {memory_errors} 個記憶體錯誤，降低進程數從 {current_workers} 到 {max(1, current_workers - 2)} 並重試...")
                        current_workers = max(1, current_workers - 2)
                        # 重新建立任務列表（只處理失敗的任務）
                        completed_legislators = {r["legislator_name"] for r in results}
                        tasks = [
                            (name, legislator_to_videos[name], backup_dir_str, mongo_uri, db_name)
                            for name in legislator_to_videos.keys()
                            if name not in completed_legislators
                        ]
                        if not tasks:
                            return results
                        continue
                    else:
                        return results
                        
            except MemoryError as e:
                if retry < max_retries - 1:
                    logger.warning(f"整體記憶體不足，降低進程數從 {current_workers} 到 {max(1, current_workers - 2)} 並重試...")
                    current_workers = max(1, current_workers - 2)
                    continue
                else:
                    logger.error(f"記憶體不足且已達最大重試次數，使用單進程順序處理...")
                    # 最後的降級：使用單進程順序處理
                    return self._analyze_sequential(legislator_to_videos)
        
        # 如果所有重試都失敗，使用單進程順序處理
        logger.warning("並行處理失敗，改用單進程順序處理...")
        return self._analyze_sequential(legislator_to_videos)
    
    def _analyze_sequential(
        self,
        legislator_to_videos: Dict[str, List[Dict[str, Any]]]
    ) -> List[Dict[str, Any]]:
        """
        使用單進程順序處理多個立委的分析（記憶體不足時的降級方案）
        
        參數：
        - legislator_to_videos: 立委名稱 -> 影片列表 的映射
        
        返回值：
        - 所有立委的分析結果列表
        """
        results: List[Dict[str, Any]] = []
        for legislator_name, videos in legislator_to_videos.items():
            logger.info(f"開始分析 {legislator_name} ({len(videos)} 個影片)...")
            result = self._analyze_single_legislator(legislator_name, videos)
            if result:
                results.append(result)
                logger.info(f"✅ {legislator_name} 分析完成 ({len(results)}/{len(legislator_to_videos)})")
            else:
                logger.warning(f"⚠️ {legislator_name} 分析失敗或無資料")
        
        return results


def _analyze_single_legislator_worker(
    task: Tuple[str, List[Dict[str, Any]], str, str, str]
) -> Optional[Dict[str, Any]]:
    """
    工作函數：在獨立進程中分析單一立委的資料
    
    參數：
    - task: (legislator_name, videos, backup_dir_str, mongo_uri, db_name)
    
    返回值：
    - 分析結果字典，如果失敗則返回 None
    """
    legislator_name, videos, backup_dir_str, mongo_uri, db_name = task
    
    try:
        # 在每個進程中建立新的分析器實例
        analyzer = YouTubeModularityAnalyzerFull(
            backup_dir=backup_dir_str,
            mongo_uri=mongo_uri,
            db_name=db_name,
            use_parallel=False,  # 工作進程不再使用並行
            max_workers=None
        )
        
        # 載入用戶情感標籤
        analyzer._load_user_sentiments(None)
        
        # 執行分析
        result = analyzer._analyze_single_legislator(legislator_name, videos)
        
        # 關閉 MongoDB 連線
        analyzer.close()
        
        return result
    except Exception as e:
        logger.error(f"工作進程處理 {legislator_name} 時發生錯誤: {e}")
        import traceback
        traceback.print_exc()
        return None


def parse_args() -> argparse.Namespace:
    """
    解析命令行參數
    
    返回值：
    - 包含所有命令行參數的 Namespace 物件
    
    參數說明：
    - --targets: 目標名單（例如立委名），省略則處理所有資料
    - --target-type: 目標類型（"legislator"/"politician"/"event"）
    - --backup-dir: YouTube JSON 資料目錄（預設：專案根目錄/backend/backups/data/youtube）
    - --output: 輸出 Excel 檔案路徑（預設：youtube_modularity_full_results_new.xlsx）
    - --mongo-uri: MongoDB 連線字串（預設：mongodb://localhost:27017/）
    - --db-name: MongoDB 資料庫名稱（預設：legislator_recall）
    """
    parser = argparse.ArgumentParser(description="Compute YouTube modularity (full version: all user interactions)")
    parser.add_argument("--targets", nargs="+", default=None, help="目標名單（例如立委名），省略則處理所有資料")
    parser.add_argument("--target-type", default="legislator", choices=["legislator", "politician", "event"], help="目標類型")
    parser.add_argument("--backup-dir", default=None, help="YouTube JSON 資料目錄（預設：專案根目錄/backend/backups/data/youtube）")
    parser.add_argument("--output", default="outputs/modularity/youtube_modularity_full_results_new.xlsx", help="輸出 Excel 檔案路徑（NEW 邏輯版本，多分頁格式）")
    parser.add_argument("--mongo-uri", default="mongodb://localhost:27017/", help="MongoDB 連線字串")
    parser.add_argument("--db-name", default="legislator_recall", help="MongoDB 資料庫名稱")
    parser.add_argument("--no-parallel", action="store_true", help="不使用多進程並行處理（預設：使用 6 個工作進程）")
    parser.add_argument("--max-workers", type=int, default=6, help="最大工作進程數（預設：6）")
    return parser.parse_args()


def _calculate_avg_centrality(user_centrality_values: Dict[str, Dict[str, float]], key: str) -> str:
    """計算平均中心性指標值"""
    if not user_centrality_values:
        return "0.000000"
    values = [v.get(key, 0.0) for v in user_centrality_values.values() if v.get(key, 0.0) > 0]
    if not values:
        return "0.000000"
    avg = sum(values) / len(values)
    return f"{avg:.6f}"


def _get_top_centrality_user(user_centrality_values: Dict[str, Dict[str, float]], key: str) -> str:
    """取得最高中心性指標值的用戶"""
    if not user_centrality_values:
        return "無"
    top_user = max(user_centrality_values.items(), key=lambda x: x[1].get(key, 0.0), default=(None, {}))
    if top_user[0] and top_user[1].get(key, 0.0) > 0:
        return top_user[0]
    return "無"


def extract_legislator_stats_from_all_network(
    all_network_result: Dict[str, Any],
    targets: Optional[List[str]] = None
) -> List[Dict[str, Any]]:
    """
    從全網路結果中提取各立委的統計（不重新計算圖）
    
    參數：
    - analyzer: 分析器實例（用於調用 _compute_modularity_by_sentiment）
    - all_network_result: 全網路分析結果
    - targets: 目標立委列表（None 則提取所有立委）
    
    返回：
    - 各立委的統計列表
    """
    logger.info("從全網路中提取各立委統計...")
    
    user_attributes = all_network_result.get("user_attributes", {})
    node_sentiments = all_network_result.get("node_sentiments", {})
    cocomment_graph = all_network_result.get("cocomment_graph")
    
    if not cocomment_graph:
        logger.warning("全網路結果中沒有共現圖，無法提取立委統計")
        return []
    
    # 按立委分組用戶（排除「大罷免」事件，只保留立委專屬的用戶）
    legislator_users = defaultdict(set)
    for user, attrs in user_attributes.items():
        legislators = attrs.get("legislators", [])
        # 過濾掉「大罷免」事件，只保留立委名稱
        legislators_only = [l for l in legislators if l != "大罷免"]
        for legislator in legislators_only:
            legislator_users[legislator].add(user)
    
    # 過濾目標立委
    if targets:
        legislator_users = {k: v for k, v in legislator_users.items() if k in targets}
    
    logger.info(f"找到 {len(legislator_users)} 位立委的用戶資料（已排除「大罷免」事件）")
    
    # 為每個立委計算統計
    legislator_stats = []
    
    for legislator, users in legislator_users.items():
        if not users:
            continue
        
        # 從全圖中提取子圖（只包含該立委的用戶，不包含「大罷免」事件的用戶）
        # 注意：這裡的子圖只包含該立委專屬的用戶，不包含同時參與「大罷免」的用戶
        try:
            subgraph = cocomment_graph.subgraph(users).copy()
            
            # 計算該子圖的 Q 值
            subgraph_sentiments = {u: node_sentiments[u] for u in users if u in node_sentiments}
            
            if not subgraph_sentiments:
                logger.warning(f"⚠️  {legislator} 沒有有效的情感標籤，跳過")
                continue
            
            # 計算總體 Q 值
            modularity, _, communities, edge_distribution = YouTubeModularityAnalyzerFull._compute_modularity_by_sentiment(
                subgraph, 
                subgraph_sentiments,
                sentiment_filter=None
            )
            
            # 計算正面（反對罷免）Q 值
            modularity_positive, _, _, _ = YouTubeModularityAnalyzerFull._compute_modularity_by_sentiment(
                subgraph, 
                subgraph_sentiments,
                sentiment_filter="POSITIVE"
            )
            
            # 計算負面（支持罷免）Q 值
            modularity_negative, _, _, _ = YouTubeModularityAnalyzerFull._compute_modularity_by_sentiment(
                subgraph, 
                subgraph_sentiments,
                sentiment_filter="NEGATIVE"
            )
            
            # 統計
            num_positive = len(communities.get("POSITIVE", []))
            num_negative = len(communities.get("NEGATIVE", []))
            num_neutral = len(communities.get("NEUTRAL", []))
            total_users = len(users)
            
            # 🔥 注意：從全網路提取時，沒有沒過濾的圖，所以沒過濾的 Q 值設為 0
            # 如果需要沒過濾的 Q 值，應該使用 analyze() 方法（為每個立委單獨計算）
            legislator_stats.append({
                "legislator": legislator,
                "modularity": modularity,  # 總體 Q 值（有過濾）
                "modularity_positive": modularity_positive,  # 正面 Q 值（有過濾）
                "modularity_negative": modularity_negative,  # 負面 Q 值（有過濾）
                "modularity_no_filter": 0.0,  # 總體 Q 值（沒過濾）- 從全網路提取時無法計算
                "modularity_positive_no_filter": 0.0,  # 正面 Q 值（沒過濾）- 從全網路提取時無法計算
                "modularity_negative_no_filter": 0.0,  # 負面 Q 值（沒過濾）- 從全網路提取時無法計算
                "num_users": total_users,
                "num_edges": subgraph.number_of_edges(),
                "num_positive": num_positive,
                "num_negative": num_negative,
                "num_neutral": num_neutral,
                "positive_ratio": (num_positive / total_users * 100) if total_users > 0 else 0.0,
                "negative_ratio": (num_negative / total_users * 100) if total_users > 0 else 0.0,
                "edge_distribution": edge_distribution,
            })
            
            logger.info(f"✅ {legislator}: Q={modularity:.6f}, 用戶={total_users}, 邊={subgraph.number_of_edges()}")
        except Exception as e:
            logger.error(f"❌ 提取 {legislator} 統計時發生錯誤: {e}")
            import traceback
            logger.error(traceback.format_exc())
            continue
    
    return legislator_stats


def save_results_to_excel(
    results: List[Dict[str, Any]], 
    output_path: str,
    video_results: Optional[List[Dict[str, Any]]] = None,
    all_network_result: Optional[Dict[str, Any]] = None
) -> None:
    """
    將結果儲存為多分頁 Excel 檔案（完整版：全網路 + 單立委 + 高流量影片）
    
    參數：
    - results: 分析結果列表，每個結果包含立委的 Modularity 分析數據
    - output_path: 輸出 Excel 檔案路徑
    - video_results: 高流量影片級分析結果（可選）
    - all_network_result: 全立委總網路分析結果（可選）
    
    分頁結構（符合研究需求）：
    - 0_summary: 總覽（全部立委、全部影片、總 Q 值）
    - 1_all_network_Q: 全網路 Q 值（1 個）
    - 2_all_network_centrality: 所有用戶的 PageRank/Eigenvector
    - 3_each_legislator_Q: 35 位立委各自的 Q 值 + 排名
    - 4_each_legislator_centrality: 每位立委底下用戶的 PageRank/Eigenvector
    - 5_top_videos_Q: 高流量影片資訊 + 影片 Q 值
    - 6_user_attributes: 每個用戶參與哪些立委、立場 pos/neg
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
    
    # Excel 限制：最大 1,048,576 行，16,384 列
    EXCEL_MAX_ROWS = 1048576
    EXCEL_MAX_COLS = 16384
    
    logger.info(f"準備生成 Excel 檔案：{output_file.resolve()}")
    print(f"\n📝 準備生成 Excel 檔案：{output_file.resolve()}")
    
    # 預先檢查資料量，決定是否需要分檔輸出
    total_edges = sum(r.get("num_edges", 0) for r in results)
    logger.info(f"📊 總邊數：{total_edges:,}（Excel 限制：{EXCEL_MAX_ROWS:,} 行）")
    
    # 如果邊資料超過限制，使用分檔輸出
    use_split_output = total_edges > EXCEL_MAX_ROWS
    
    if use_split_output:
        logger.warning(f"⚠️  邊資料量（{total_edges:,} 行）超過 Excel 限制（{EXCEL_MAX_ROWS:,} 行）")
        logger.info(f"📦 將使用分檔輸出：主要統計資料輸出為 Excel，詳細邊資料輸出為 CSV")
        print(f"\n⚠️  資料量過大，將分檔輸出：")
        print(f"   - 主要統計資料 → Excel")
        print(f"   - 詳細邊資料 → CSV")
    
    try:
        with pd.ExcelWriter(output_file, engine='openpyxl') as writer:
            # ========== 分頁 0：名詞解釋 ==========
            logger.info("正在生成 Sheet 0: 說明...")
            print("📄 正在生成 Sheet 0: 說明...")
            glossary_data = [
                {
                    "名詞": "立委",
                    "定義": "分類標籤，不是網路節點",
                    "說明": "在 YouTube 上，立委沒有帳號、沒有留言、不會與用戶互動。立委只是用來分類資料的標籤，用來標記這些資料是從哪個立委的關鍵字影片抓來的。"
                },
                {
                    "名詞": "Q值（Modularity）",
                    "定義": "整張圖的社群結構指標，不是單個節點的指標",
                    "說明": "Q 值是針對「該立委關鍵字影片下的用戶社群」計算的，不是立委個人的 Q 值，也不是單個用戶的 Q 值。每一位立委有一張圖（包含該立委關鍵字影片下的所有用戶），每張圖有一個 Q 值。Q > 0 表示同立場用戶傾向彼此互動（分群明顯，同溫層效應）。"
                },
                {
                    "名詞": "PageRank（與 Q 值不同）",
                    "定義": "每個用戶節點的指標，衡量用戶在網路中的重要性",
                    "說明": "PageRank 是單個節點的指標，每個用戶都有一個 PageRank 值。PageRank 衡量該用戶「被多少重要用戶連結」。如果很多重要用戶指向某個用戶，該用戶的 PageRank 就高。PageRank 和 Q 值（Modularity）是不同的：PageRank 是單個用戶的指標，Q 值是整張圖的指標。"
                },
                {
                    "名詞": "立委沒有 Q 值和 PageRank",
                    "定義": "立委不是網路節點，因此沒有任何網路指標",
                    "說明": "Q 值是整張圖的指標，而圖中只有用戶節點和影片節點，沒有立委節點。PageRank 是單個節點的指標，但立委不是節點，因此立委沒有 PageRank。Excel 中的「Q值」欄位表示「該立委關鍵字影片下的用戶社群」的 Q 值。"
                },
                {
                    "名詞": "用戶有 PageRank，但沒有 Q 值",
                    "定義": "PageRank 是單個節點的指標，Q 值是整張圖的指標",
                    "說明": "每個用戶都有一個 PageRank 值（衡量該用戶在網路中的重要性）和 Eigenvector Centrality 值（衡量該用戶是否位於高影響力集群內）。但 Q 值（Modularity）是整張圖的屬性，不是單個用戶的屬性。每一位立委有一張圖，每張圖有一個 Q 值，這個 Q 值描述的是該圖中所有用戶的社群結構。"
                },
                {
                    "名詞": "Eigenvector In",
                    "定義": "用戶的入向特徵向量中心性",
                    "說明": "衡量用戶被其他用戶回覆的影響力（被動影響力）。值越高，表示該用戶的留言被更多人回覆，影響力越大。這是用戶的指標，不是立委的指標。"
                },
                {
                    "名詞": "Eigenvector Out",
                    "定義": "用戶的出向特徵向量中心性",
                    "說明": "衡量用戶回覆其他用戶的影響力（主動影響力）。值越高，表示該用戶更常回覆其他用戶，主動參與度越高。這是用戶的指標，不是立委的指標。"
                },
                {
                    "名詞": "總留言數",
                    "定義": "過濾前的總留言數（主留言 + 回覆）",
                    "說明": "包含所有留言，包括機器人留言和相似留言。"
                },
                {
                    "名詞": "有效留言數",
                    "定義": "過濾後的有效留言數",
                    "說明": "過濾機器人和相似留言後的有效留言數。"
                },
                {
                    "名詞": "正面社群用戶數",
                    "定義": "POSITIVE 用戶數（過濾後）",
                    "說明": "情感標籤為 POSITIVE 的用戶數量。POSITIVE = 反對罷免 = 與立委同一立場。"
                },
                {
                    "名詞": "負面社群用戶數",
                    "定義": "NEGATIVE 用戶數（過濾後）",
                    "說明": "情感標籤為 NEGATIVE 的用戶數量。NEGATIVE = 支持罷免。"
                },
                {
                    "名詞": "總邊數m",
                    "定義": "網路圖的總邊權重（所有邊的權重總和）",
                    "說明": "用於計算 Q 值的參數。m 越大，表示網路中的互動越多。"
                },
                {
                    "名詞": "Co-Comment Network",
                    "定義": "共現網路（無向圖）",
                    "說明": "用戶共同在同一影片留言次數形成無向邊。如果兩個用戶在同一影片下留言，則在他們之間建立邊，權重 = 共同出現的影片數量。"
                },
                {
                    "名詞": "Reply Network",
                    "定義": "回覆網路（有向圖）",
                    "說明": "A 回覆 B 的有向邊。如果用戶 A 回覆用戶 B，則建立 A → B 的有向邊，權重 = 回覆次數。"
                },
                {
                    "名詞": "Bipartite User-Video Network",
                    "定義": "用戶-影片二分圖（無向圖）",
                    "說明": "用戶在某影片留言的二分圖。節點分為兩類：用戶節點和影片節點。邊連接用戶和影片，權重 = 該用戶在該影片的留言次數。"
                },
                {
                    "名詞": "Eigenvector_in/out",
                    "定義": "有向圖的特徵向量中心性（入向/出向）",
                    "說明": "eigen_in 衡量用戶被其他用戶回覆的影響力（被動影響力）。eigen_out 衡量用戶回覆其他用戶的影響力（主動影響力）。只在有向圖（回覆網路）中有意義。"
                },
                {
                    "名詞": "Legislator",
                    "定義": "立委（分類標籤）",
                    "說明": "此留言所屬立委（從爬蟲來源推斷）。立委不是網路節點，只是用來分類資料的標籤。"
                },
                {
                    "名詞": "Sentiment",
                    "定義": "用戶立場（pos/neg/neutral）",
                    "說明": "POSITIVE = 反對罷免 = 與立委同一立場。NEGATIVE = 支持罷免。NEUTRAL = 中立。"
                },
            ]
            df_glossary = pd.DataFrame(glossary_data)
            df_glossary.to_excel(writer, sheet_name='0_說明', index=False)
            logger.info("✅ Sheet 0 完成")
            
            # ========== Sheet 0_summary: 總覽 ==========
            logger.info("正在生成 Sheet 0_summary: 總覽...")
            print("📄 正在生成 Sheet 0_summary: 總覽...")
            summary_data = []
            
            # 總體統計
            total_legislators = len(results)
            total_videos = sum(r.get("num_videos", 0) for r in results)
            total_users = sum(r.get("num_nodes", 0) for r in results)
            total_edges = sum(r.get("num_edges", 0) for r in results)
            
            # 全網路 Q 值
            all_network_q = all_network_result.get("modularity", 0.0) if all_network_result else 0.0
            
            summary_data.append({
                "項目": "總立委數",
                "數值": total_legislators,
                "說明": "分析的立委總數"
            })
            summary_data.append({
                "項目": "總影片數",
                "數值": total_videos,
                "說明": "所有立委的影片總數"
            })
            summary_data.append({
                "項目": "總用戶數",
                "數值": total_users,
                "說明": "所有立委的用戶總數（可能有重複）"
            })
            summary_data.append({
                "項目": "總邊數",
                "數值": total_edges,
                "說明": "所有立委的邊總數"
            })
            summary_data.append({
                "項目": "全網路 Q 值",
                "數值": f"{all_network_q:.6f}",
                "說明": "整合所有立委的總網路 Q 值（衡量整體輿情是否兩極化）"
            })
            
            if summary_data:
                df_summary = pd.DataFrame(summary_data)
                df_summary.to_excel(writer, sheet_name='0_summary', index=False)
                logger.info(f"✅ Sheet 0_summary 完成（{len(summary_data)} 筆資料）")
            
            # ========== Sheet 1_all_network_Q: 全網路 Q 值 ==========
            if all_network_result:
                logger.info("正在生成 Sheet 1_all_network_Q: 全網路 Q 值...")
                print("📄 正在生成 Sheet 1_all_network_Q: 全網路 Q 值...")
                all_q_data = [{
                    "全網路 Q 值": f"{all_network_result.get('modularity', 0.0):.6f}",
                    "節點數": all_network_result.get('num_nodes', 0),
                    "邊數": all_network_result.get('num_edges', 0),
                    "總邊權重": all_network_result.get('total_weight_m', 0),
                    "矩陣密度": f"{all_network_result.get('matrix_density', 0.0):.6f}",
                    "說明": "整合所有立委的總網路 Q 值。Q > 0 表示整體輿情明顯分成支持/反對兩大社群。"
                }]
                df_all_q = pd.DataFrame(all_q_data)
                df_all_q.to_excel(writer, sheet_name='1_all_network_Q', index=False)
                logger.info("✅ Sheet 1_all_network_Q 完成")
            
            # ========== Sheet 2_all_network_centrality: 所有用戶的 PageRank/Eigenvector ==========
            if all_network_result:
                logger.info("正在生成 Sheet 2_all_network_centrality: 所有用戶的中心性指標...")
                print("📄 正在生成 Sheet 2_all_network_centrality: 所有用戶的中心性指標...")
                all_centrality_data = []
                user_centrality_values = all_network_result.get("user_centrality_values", {})
                node_sentiments = all_network_result.get("node_sentiments", {})
                
                for user, centrality in user_centrality_values.items():
                    all_centrality_data.append({
                        "user_id": user,
                        "sentiment": node_sentiments.get(user, "未知"),
                        "pagerank_cocomment": f"{centrality.get('pagerank_cocomment', 0.0):.6f}",
                        "pagerank_reply": f"{centrality.get('pagerank_reply', 0.0):.6f}",
                        "eigenvector_cocomment": f"{centrality.get('eigenvector_cocomment', 0.0):.6f}",
                        "eigenvector_reply_in": f"{centrality.get('eigenvector_reply_in', 0.0):.6f}",
                        "eigenvector_reply_out": f"{centrality.get('eigenvector_reply_out', 0.0):.6f}",
                    })
                
                # 按 PageRank 排序
                all_centrality_data_sorted = sorted(
                    all_centrality_data,
                    key=lambda x: float(x["pagerank_cocomment"]),
                    reverse=True
                )
                
                if all_centrality_data_sorted:
                    df_all_centrality = pd.DataFrame(all_centrality_data_sorted)
                    description_row = pd.DataFrame([{
                        "user_id": "【說明】此分頁包含所有用戶在全網路中的中心性指標，按 PageRank (Co-comment) 排序",
                        "sentiment": "",
                        "pagerank_cocomment": "",
                        "pagerank_reply": "",
                        "eigenvector_cocomment": "",
                        "eigenvector_reply_in": "",
                        "eigenvector_reply_out": "",
                    }])
                    df_all_centrality = pd.concat([description_row, df_all_centrality], ignore_index=True)
                    df_all_centrality.to_excel(writer, sheet_name='2_all_network_centrality', index=False)
                    logger.info(f"✅ Sheet 2_all_network_centrality 完成（{len(all_centrality_data_sorted)} 筆資料）")
            
            # ========== Sheet 3_each_legislator_Q: 35 位立委各自的 Q 值 + 排名 ==========
            logger.info("正在生成 Sheet 3_each_legislator_Q: 各立委 Q 值...")
            print("📄 正在生成 Sheet 3_each_legislator_Q: 各立委 Q 值...")
            legislator_q_data = []
            for result in results:
                legislator_q_data.append({
                    "legislator": result["legislator_name"],
                    "Q值": f"{result.get('modularity', 0.0):.6f}",
                    "節點數": result.get("num_nodes", 0),
                    "邊數": result.get("num_edges", 0),
                    "總邊權重": result.get("total_weight_m", 0),
                    "POSITIVE用戶數": result.get("positive_nodes", 0),
                    "NEGATIVE用戶數": result.get("negative_nodes", 0),
                    "POSITIVE佔比": f"{result.get('positive_ratio', 0.0):.2f}%",
                    "NEGATIVE佔比": f"{result.get('negative_ratio', 0.0):.2f}%",
                    "影片數": result.get("num_videos", 0),
                })
            
            # 按 Q 值排序並加入排名
            legislator_q_data_sorted = sorted(
                legislator_q_data,
                key=lambda x: float(x["Q值"]),
                reverse=True
            )
            for idx, row in enumerate(legislator_q_data_sorted, 1):
                row["排名"] = idx
            
            if legislator_q_data_sorted:
                df_legislator_q = pd.DataFrame(legislator_q_data_sorted)
                # 調整欄位順序，排名放在最前面
                columns = ["排名", "legislator", "Q值", "節點數", "邊數", "總邊權重", "POSITIVE用戶數", "NEGATIVE用戶數", "POSITIVE佔比", "NEGATIVE佔比", "影片數"]
                df_legislator_q = df_legislator_q[columns]
                description_row = pd.DataFrame([{
                    "排名": "【說明】此分頁包含每位立委的 Q 值，按 Q 值從高到低排序。Q 值越高，表示該立委的護衛隊或反對社群越明顯。",
                    "legislator": "",
                    "Q值": "",
                    "節點數": "",
                    "邊數": "",
                    "總邊權重": "",
                    "POSITIVE用戶數": "",
                    "NEGATIVE用戶數": "",
                    "POSITIVE佔比": "",
                    "NEGATIVE佔比": "",
                    "影片數": "",
                }])
                df_legislator_q = pd.concat([description_row, df_legislator_q], ignore_index=True)
                df_legislator_q.to_excel(writer, sheet_name='3_each_legislator_Q', index=False)
                logger.info(f"✅ Sheet 3_each_legislator_Q 完成（{len(legislator_q_data_sorted)} 筆資料）")
            
            # ========== Sheet 4_each_legislator_centrality: 每位立委底下用戶的 PageRank/Eigenvector ==========
            logger.info("正在生成 Sheet 4_each_legislator_centrality: 各立委用戶中心性指標...")
            print("📄 正在生成 Sheet 4_each_legislator_centrality: 各立委用戶中心性指標...")
            legislator_centrality_data = []
            for result in results:
                legislator_name = result["legislator_name"]
                user_centrality_values = result.get("user_centrality_values", {})
                node_sentiments = result.get("node_sentiments", {})
                
                for user, centrality in user_centrality_values.items():
                    legislator_centrality_data.append({
                        "legislator": legislator_name,
                        "user_id": user,
                        "sentiment": node_sentiments.get(user, "未知"),
                        "pagerank_cocomment": f"{centrality.get('pagerank_cocomment', 0.0):.6f}",
                        "pagerank_reply": f"{centrality.get('pagerank_reply', 0.0):.6f}",
                        "eigenvector_cocomment": f"{centrality.get('eigenvector_cocomment', 0.0):.6f}",
                        "eigenvector_reply_in": f"{centrality.get('eigenvector_reply_in', 0.0):.6f}",
                        "eigenvector_reply_out": f"{centrality.get('eigenvector_reply_out', 0.0):.6f}",
                    })
            
            # 按立委和 PageRank 排序
            legislator_centrality_data_sorted = sorted(
                legislator_centrality_data,
                key=lambda x: (x["legislator"], float(x["pagerank_cocomment"])),
                reverse=True
            )
            
            if legislator_centrality_data_sorted:
                df_legislator_centrality = pd.DataFrame(legislator_centrality_data_sorted)
                description_row = pd.DataFrame([{
                    "legislator": "【說明】此分頁包含每位立委底下所有用戶的中心性指標，按立委和 PageRank 排序",
                    "user_id": "",
                    "sentiment": "",
                    "pagerank_cocomment": "",
                    "pagerank_reply": "",
                    "eigenvector_cocomment": "",
                    "eigenvector_reply_in": "",
                    "eigenvector_reply_out": "",
                }])
                df_legislator_centrality = pd.concat([description_row, df_legislator_centrality], ignore_index=True)
                df_legislator_centrality.to_excel(writer, sheet_name='4_each_legislator_centrality', index=False)
                logger.info(f"✅ Sheet 4_each_legislator_centrality 完成（{len(legislator_centrality_data_sorted)} 筆資料）")
            
            # ========== Sheet 5_top_videos_Q: 高流量影片資訊 + 影片 Q 值 ==========
            if video_results:
                logger.info("正在生成 Sheet 5_top_videos_Q: 高流量影片 Q 值...")
                print("📄 正在生成 Sheet 5_top_videos_Q: 高流量影片 Q 值...")
                video_q_data = []
                for video in video_results:
                    video_q_data.append({
                        "影片網址": video.get("video_url", ""),
                        "影片標題": video.get("video_title", "未知"),
                        "所屬立委": video.get("legislator", "未知"),
                        "Q值": f"{video.get('modularity', 0.0):.6f}",
                        "討論用戶數": video.get("num_users", 0),
                        "邊數": video.get("num_edges", 0),
                        "POSITIVE用戶數": video.get("num_positive", 0),
                        "NEGATIVE用戶數": video.get("num_negative", 0),
                        "POSITIVE佔比": f"{video.get('positive_ratio', 0.0):.2f}%",
                        "NEGATIVE佔比": f"{video.get('negative_ratio', 0.0):.2f}%",
                        "總留言數": video.get("total_comments", 0),
                        "有效留言數": video.get("valid_comments", 0),
                    })
                
                # 按 Q 值排序
                video_q_data_sorted = sorted(
                    video_q_data,
                    key=lambda x: float(x["Q值"]),
                    reverse=True
                )
                
                if video_q_data_sorted:
                    df_video_q = pd.DataFrame(video_q_data_sorted)
                    description_row = pd.DataFrame([{
                        "影片網址": "【說明】此分頁包含高流量影片（前 20 名）的 Q 值，按 Q 值從高到低排序。Q 值越高，表示該影片底下的立場社群非常明確。",
                        "影片標題": "",
                        "所屬立委": "",
                        "Q值": "",
                        "討論用戶數": "",
                        "邊數": "",
                        "POSITIVE用戶數": "",
                        "NEGATIVE用戶數": "",
                        "POSITIVE佔比": "",
                        "NEGATIVE佔比": "",
                        "總留言數": "",
                        "有效留言數": "",
                    }])
                    df_video_q = pd.concat([description_row, df_video_q], ignore_index=True)
                    df_video_q.to_excel(writer, sheet_name='5_top_videos_Q', index=False)
                    logger.info(f"✅ Sheet 5_top_videos_Q 完成（{len(video_q_data_sorted)} 筆資料）")
            
            # ========== Sheet 6_user_attributes: 每個用戶參與哪些立委、立場 pos/neg ==========
            logger.info("正在生成 Sheet 6_user_attributes: 用戶屬性...")
            print("📄 正在生成 Sheet 6_user_attributes: 用戶屬性...")
            user_attributes_data = []
            
            # 從全網路結果取得用戶屬性
            if all_network_result:
                user_attributes_dict = all_network_result.get("user_attributes", {})
                for user, attrs in user_attributes_dict.items():
                    user_attributes_data.append({
                        "user_id": user,
                        "sentiment": attrs.get("sentiment", "未知"),
                        "參與立委": ", ".join(attrs.get("legislators", [])),
                        "參與立委數": len(attrs.get("legislators", [])),
                    })
            else:
                # 如果沒有全網路結果，從單立委結果彙總
                user_legislator_map = {}
                user_sentiment_map = {}
                for result in results:
                    legislator_name = result["legislator_name"]
                    node_sentiments = result.get("node_sentiments", {})
                    for user, sentiment in node_sentiments.items():
                        if user not in user_legislator_map:
                            user_legislator_map[user] = set()
                        user_legislator_map[user].add(legislator_name)
                        if user not in user_sentiment_map:
                            user_sentiment_map[user] = sentiment
                
                for user, legislators in user_legislator_map.items():
                    user_attributes_data.append({
                        "user_id": user,
                        "sentiment": user_sentiment_map.get(user, "未知"),
                        "參與立委": ", ".join(sorted(legislators)),
                        "參與立委數": len(legislators),
                    })
            
            # 按參與立委數排序
            user_attributes_data_sorted = sorted(
                user_attributes_data,
                key=lambda x: x["參與立委數"],
                reverse=True
            )
            
            if user_attributes_data_sorted:
                df_user_attributes = pd.DataFrame(user_attributes_data_sorted)
                description_row = pd.DataFrame([{
                    "user_id": "【說明】此分頁包含每個用戶參與哪些立委的討論，以及用戶的立場（pos/neg/neutral）",
                    "sentiment": "",
                    "參與立委": "",
                    "參與立委數": "",
                }])
                df_user_attributes = pd.concat([description_row, df_user_attributes], ignore_index=True)
                df_user_attributes.to_excel(writer, sheet_name='6_user_attributes', index=False)
                logger.info(f"✅ Sheet 6_user_attributes 完成（{len(user_attributes_data_sorted)} 筆資料）")
            
            # ========== Sheet 1: 用戶總表（User Overview）- 所有指標合併表 ==========
            logger.info("正在生成 Sheet 1: 用戶總表...")
            print("📄 正在生成 Sheet 1: 用戶總表...")
            user_overview_data = []
            for result in results:
                legislator_name = result["legislator_name"]
                user_centrality_values = result.get("user_centrality_values", {})
                user_video_affinity = result.get("user_video_affinity", {})
                user_comment_stats = result.get("user_comment_stats", {})
                node_sentiments = result.get("node_sentiments", {})
                cocomment_graph = result.get("cocomment_graph")
                reply_graph = result.get("reply_graph")
                bipartite_graph = result.get("bipartite_graph")
                
                # 取得所有用戶
                all_users = set(user_centrality_values.keys()) | set(user_video_affinity.keys()) | set(user_comment_stats.keys())
                
                # 顯示進度
                if len(all_users) > 1000:
                    logger.info(f"  處理 {legislator_name} 的 {len(all_users)} 個用戶...")
                
                for idx, user in enumerate(all_users):
                    if len(all_users) > 1000 and idx % 1000 == 0:
                        logger.info(f"    進度: {idx}/{len(all_users)} ({idx/len(all_users)*100:.1f}%)")
                    centrality = user_centrality_values.get(user, {
                        "pagerank_cocomment": 0.0,
                        "pagerank_reply": 0.0,
                        "eigenvector_cocomment": 0.0,
                        "eigenvector_reply_in": 0.0,
                        "eigenvector_reply_out": 0.0,
                    })
                    video_affinity = user_video_affinity.get(user, {
                        "video_count": 0,
                        "total_comments": 0,
                        "videos": [],
                        "top_video": None,
                    })
                    comment_stats = user_comment_stats.get(user, {
                        "comment_targets": [],
                        "comment_count": 0,
                        "valid_comment_count": 0
                    })
                    sentiment = node_sentiments.get(user, "未知")
                    
                    # 計算度數
                    co_degree = 0
                    co_weight = 0
                    if cocomment_graph and user in cocomment_graph:
                        co_degree = cocomment_graph.degree(user)
                        co_weight = sum(data.get('weight', 1) for _, _, data in cocomment_graph.edges(user, data=True))
                    
                    reply_in_degree = 0
                    reply_out_degree = 0
                    if reply_graph and user in reply_graph:
                        if isinstance(reply_graph, nx.DiGraph):
                            reply_in_degree = reply_graph.in_degree(user)
                            reply_out_degree = reply_graph.out_degree(user)
                        else:
                            # 如果是無向圖，轉換為有向圖
                            reply_digraph = nx.DiGraph(reply_graph)
                            reply_in_degree = reply_digraph.in_degree(user)
                            reply_out_degree = reply_digraph.out_degree(user)
                    
                    bipartite_degree = 0
                    if bipartite_graph and user in bipartite_graph:
                        bipartite_degree = bipartite_graph.degree(user)
                    
                    user_overview_data.append({
                        "user_id": user,
                        "legislator": legislator_name,
                        "sentiment": sentiment,
                        "total_comments": comment_stats.get("comment_count", 0),
                        "total_videos": video_affinity.get("video_count", 0),
                        "co_degree": co_degree,
                        "co_weight": co_weight,
                        "co_eigenvector": centrality.get("eigenvector_cocomment", 0.0),
                        "reply_in_degree": reply_in_degree,
                        "reply_out_degree": reply_out_degree,
                        "eigen_in": centrality.get("eigenvector_reply_in", 0.0),
                        "eigen_out": centrality.get("eigenvector_reply_out", 0.0),
                        "pagerank_co": centrality.get("pagerank_cocomment", 0.0),
                        "pagerank_reply": centrality.get("pagerank_reply", 0.0),
                        "bipartite_degree": bipartite_degree,
                    })
            
            if user_overview_data:
                df_user_overview = pd.DataFrame(user_overview_data)
                description_row = pd.DataFrame([{
                    "user_id": "【說明】此分頁包含所有用戶的完整指標，legislator 表示該用戶留言來源的立委，sentiment 表示用戶立場（POSITIVE/NEGATIVE/NEUTRAL）",
                    "legislator": "",
                    "sentiment": "",
                    "total_comments": "",
                    "total_videos": "",
                    "co_degree": "",
                    "co_weight": "",
                    "co_eigenvector": "",
                    "reply_in_degree": "",
                    "reply_out_degree": "",
                    "eigen_in": "",
                    "eigen_out": "",
                    "pagerank_co": "",
                    "pagerank_reply": "",
                    "bipartite_degree": "",
                }])
                df_user_overview = pd.concat([description_row, df_user_overview], ignore_index=True)
                df_user_overview.to_excel(writer, sheet_name='1_用戶總表', index=False)
                logger.info(f"✅ Sheet 1 完成（{len(user_overview_data)} 筆資料）")
            
            # ========== Sheet 2: 共現網路 Co-Comment Network ==========
            logger.info("正在生成 Sheet 2: 共現網路...")
            print("📄 正在生成 Sheet 2: 共現網路...")
            # 2.1 邊資料
            cocomment_edges_data = []
            for result in results:
                legislator_name = result["legislator_name"]
                graph = result.get("cocomment_graph")
                if graph:
                    edge_count = graph.number_of_edges()
                    if edge_count > 10000:
                        logger.info(f"  處理 {legislator_name} 的 {edge_count} 條邊...")
                    edge_idx = 0
                    for u, v, data in graph.edges(data=True):
                        edge_idx += 1
                        if edge_count > 10000 and edge_idx % 10000 == 0:
                            logger.info(f"    進度: {edge_idx}/{edge_count} ({edge_idx/edge_count*100:.1f}%)")
                        weight = data.get('weight', 1)
                        # 找出共同出現的影片（從二分圖）
                        bipartite_graph = result.get("bipartite_graph")
                        video_nodes = result.get("video_nodes", set())
                        common_videos = []
                        if bipartite_graph and u in bipartite_graph and v in bipartite_graph:
                            u_videos = {n for n in bipartite_graph.neighbors(u) if n in video_nodes}
                            v_videos = {n for n in bipartite_graph.neighbors(v) if n in video_nodes}
                            common_videos = list(u_videos & v_videos)
                        
                        cocomment_edges_data.append({
                            "user1": u,
                            "user2": v,
                            "weight": weight,
                            "video_list": json.dumps([v.replace("video:", "") for v in common_videos], ensure_ascii=False),
                            "legislator": legislator_name,
                        })
            
            if cocomment_edges_data:
                df_co_edges = pd.DataFrame(cocomment_edges_data)
                
                # 檢查是否超過 Excel 限制
                if len(df_co_edges) > EXCEL_MAX_ROWS:
                    logger.warning(f"⚠️  共現邊資料（{len(df_co_edges):,} 行）超過 Excel 限制，改為 CSV 輸出")
                    # 輸出為 CSV
                    edges_csv_path = output_file.parent / f"{output_file.stem}_共現_edges.csv"
                    df_co_edges.to_csv(edges_csv_path, index=False, encoding='utf-8-sig')
                    logger.info(f"✅ 共現邊資料已儲存至 CSV: {edges_csv_path}")
                    print(f"📄 共現邊資料（{len(df_co_edges):,} 行）已輸出至: {edges_csv_path.name}")
                    
                    # 在 Excel 中建立說明分頁
                    summary_data = [{
                        "說明": f"共現邊資料量過大（{len(df_co_edges):,} 行），已輸出為獨立 CSV 檔案",
                        "檔案名稱": f"{output_file.stem}_共現_edges.csv",
                        "位置": str(edges_csv_path),
                        "資料筆數": len(df_co_edges),
                    }]
                    df_summary = pd.DataFrame(summary_data)
                    df_summary.to_excel(writer, sheet_name='2_共現_edges', index=False)
                else:
                    description_row = pd.DataFrame([{
                        "user1": "【說明】此分頁包含共現網路的邊資料，weight 表示兩用戶共同出現的影片數，video_list 是 JSON 格式的影片列表",
                        "user2": "",
                        "weight": "",
                        "video_list": "",
                        "legislator": "",
                    }])
                    df_co_edges = pd.concat([description_row, df_co_edges], ignore_index=True)
                    df_co_edges.to_excel(writer, sheet_name='2_共現_edges', index=False)
                logger.info(f"✅ Sheet 2.1 (邊資料) 完成（{len(cocomment_edges_data)} 筆資料）")
            
            # 2.2 節點資料（中心性）
            logger.info("正在生成 Sheet 2.2: 共現網路節點...")
            cocomment_nodes_data = []
            for result in results:
                legislator_name = result["legislator_name"]
                graph = result.get("cocomment_graph")
                user_centrality_values = result.get("user_centrality_values", {})
                node_sentiments = result.get("node_sentiments", {})
                
                if graph:
                    for user in graph.nodes():
                        centrality = user_centrality_values.get(user, {})
                        degree = graph.degree(user)
                        weighted_degree = sum(data.get('weight', 1) for _, _, data in graph.edges(user, data=True))
                        
                        cocomment_nodes_data.append({
                            "user": user,
                            "legislator": legislator_name,
                            "sentiment": node_sentiments.get(user, "未知"),
                            "weighted_degree": weighted_degree,
                            "eigenvector": centrality.get("eigenvector_cocomment", 0.0),
                            "pagerank": centrality.get("pagerank_cocomment", 0.0),
                        })
            
            if cocomment_nodes_data:
                df_co_nodes = pd.DataFrame(cocomment_nodes_data)
                description_row = pd.DataFrame([{
                    "user": "【說明】此分頁包含共現網路的節點中心性指標",
                    "legislator": "",
                    "sentiment": "",
                    "weighted_degree": "",
                    "eigenvector": "",
                    "pagerank": "",
                }])
                df_co_nodes = pd.concat([description_row, df_co_nodes], ignore_index=True)
                df_co_nodes.to_excel(writer, sheet_name='2_共現_nodes', index=False)
                logger.info(f"✅ Sheet 2.2 (節點資料) 完成（{len(cocomment_nodes_data)} 筆資料）")
            
            # ========== Sheet 3: 回覆網路 Reply Network ==========
            logger.info("正在生成 Sheet 3: 回覆網路...")
            print("📄 正在生成 Sheet 3: 回覆網路...")
            # 3.1 邊資料
            reply_edges_data = []
            for result in results:
                legislator_name = result["legislator_name"]
                graph = result.get("reply_graph")
                if graph:
                    # 轉換為有向圖
                    if not isinstance(graph, nx.DiGraph):
                        graph = nx.DiGraph(graph)
                    
                    for u, v, data in graph.edges(data=True):
                        weight = data.get('weight', 1)
                        # 找出回覆發生的影片（從二分圖）
                        bipartite_graph = result.get("bipartite_graph")
                        video_nodes = result.get("video_nodes", set())
                        video_id = ""
                        if bipartite_graph and u in bipartite_graph and v in bipartite_graph:
                            u_videos = {n for n in bipartite_graph.neighbors(u) if n in video_nodes}
                            v_videos = {n for n in bipartite_graph.neighbors(v) if n in video_nodes}
                            common_videos = list(u_videos & v_videos)
                            if common_videos:
                                video_id = common_videos[0].replace("video:", "")
                        
                        reply_edges_data.append({
                            "source_user": u,
                            "target_user": v,
                            "weight": weight,
                            "video_id": video_id,
                            "legislator": legislator_name,
                        })
            
            if reply_edges_data:
                df_reply_edges = pd.DataFrame(reply_edges_data)
                
                # 檢查是否超過 Excel 限制
                if len(df_reply_edges) > EXCEL_MAX_ROWS:
                    logger.warning(f"⚠️  回覆邊資料（{len(df_reply_edges):,} 行）超過 Excel 限制，改為 CSV 輸出")
                    # 輸出為 CSV
                    reply_edges_csv_path = output_file.parent / f"{output_file.stem}_回覆_edges.csv"
                    df_reply_edges.to_csv(reply_edges_csv_path, index=False, encoding='utf-8-sig')
                    logger.info(f"✅ 回覆邊資料已儲存至 CSV: {reply_edges_csv_path}")
                    print(f"📄 回覆邊資料（{len(df_reply_edges):,} 行）已輸出至: {reply_edges_csv_path.name}")
                    
                    # 在 Excel 中建立說明分頁
                    summary_data = [{
                        "說明": f"回覆邊資料量過大（{len(df_reply_edges):,} 行），已輸出為獨立 CSV 檔案",
                        "檔案名稱": f"{output_file.stem}_回覆_edges.csv",
                        "位置": str(reply_edges_csv_path),
                        "資料筆數": len(df_reply_edges),
                    }]
                    df_summary = pd.DataFrame(summary_data)
                    df_summary.to_excel(writer, sheet_name='3_回覆_edges', index=False)
                else:
                    description_row = pd.DataFrame([{
                        "source_user": "【說明】此分頁包含回覆網路的邊資料（有向），source_user 回覆 target_user",
                        "target_user": "",
                        "weight": "",
                        "video_id": "",
                        "legislator": "",
                    }])
                    df_reply_edges = pd.concat([description_row, df_reply_edges], ignore_index=True)
                    df_reply_edges.to_excel(writer, sheet_name='3_回覆_edges', index=False)
                logger.info(f"✅ Sheet 3.1 (邊資料) 完成（{len(reply_edges_data)} 筆資料）")
            
            # 3.2 節點資料（中心性）
            logger.info("正在生成 Sheet 3.2: 回覆網路節點...")
            reply_nodes_data = []
            for result in results:
                legislator_name = result["legislator_name"]
                graph = result.get("reply_graph")
                user_centrality_values = result.get("user_centrality_values", {})
                node_sentiments = result.get("node_sentiments", {})
                
                if graph:
                    # 轉換為有向圖
                    if not isinstance(graph, nx.DiGraph):
                        graph = nx.DiGraph(graph)
                    
                    for user in graph.nodes():
                        centrality = user_centrality_values.get(user, {})
                        in_degree = graph.in_degree(user)
                        out_degree = graph.out_degree(user)
                        
                        reply_nodes_data.append({
                            "user": user,
                            "legislator": legislator_name,
                            "sentiment": node_sentiments.get(user, "未知"),
                            "in_degree": in_degree,
                            "out_degree": out_degree,
                            "eigen_in": centrality.get("eigenvector_reply_in", 0.0),
                            "eigen_out": centrality.get("eigenvector_reply_out", 0.0),
                            "pagerank": centrality.get("pagerank_reply", 0.0),
                        })
            
            if reply_nodes_data:
                df_reply_nodes = pd.DataFrame(reply_nodes_data)
                description_row = pd.DataFrame([{
                    "user": "【說明】此分頁包含回覆網路的節點中心性指標（有向圖）",
                    "legislator": "",
                    "sentiment": "",
                    "in_degree": "",
                    "out_degree": "",
                    "eigen_in": "",
                    "eigen_out": "",
                    "pagerank": "",
                }])
                df_reply_nodes = pd.concat([description_row, df_reply_nodes], ignore_index=True)
                df_reply_nodes.to_excel(writer, sheet_name='3_回覆_nodes', index=False)
                logger.info(f"✅ Sheet 3.2 (節點資料) 完成（{len(reply_nodes_data)} 筆資料）")
            
            # ========== Sheet 4: 用戶-影片 User-Video Network（二分圖）==========
            logger.info("正在生成 Sheet 4: 用戶-影片網路...")
            print("📄 正在生成 Sheet 4: 用戶-影片網路...")
            bipartite_data = []
            for result in results:
                legislator_name = result["legislator_name"]
                bipartite_graph = result.get("bipartite_graph")
                user_nodes = result.get("user_nodes", set())
                video_nodes = result.get("video_nodes", set())
                
                if bipartite_graph:
                    for u, v, data in bipartite_graph.edges(data=True):
                        if u in user_nodes and v in video_nodes:
                            comment_count = data.get('weight', 1)
                            bipartite_data.append({
                                "user": u,
                                "video_id": v.replace("video:", ""),
                                "comment_count": comment_count,
                                "legislator": legislator_name,
                            })
            
            if bipartite_data:
                df_bipartite = pd.DataFrame(bipartite_data)
                description_row = pd.DataFrame([{
                    "user": "【說明】此分頁包含用戶-影片二分圖的邊資料",
                    "video_id": "",
                    "comment_count": "",
                    "legislator": "",
                }])
                df_bipartite = pd.concat([description_row, df_bipartite], ignore_index=True)
                df_bipartite.to_excel(writer, sheet_name='4_user_video', index=False)
                logger.info(f"✅ Sheet 4.1 完成（{len(bipartite_data)} 筆資料）")
            
            # 4.1 用戶節點指標
            logger.info("正在生成 Sheet 4.2: 用戶節點指標...")
            user_video_stats_data = []
            for result in results:
                legislator_name = result["legislator_name"]
                user_video_affinity = result.get("user_video_affinity", {})
                bipartite_graph = result.get("bipartite_graph")
                user_nodes = result.get("user_nodes", set())
                
                for user in user_nodes:
                    affinity = user_video_affinity.get(user, {})
                    video_degree = 0
                    if bipartite_graph and user in bipartite_graph:
                        video_degree = sum(1 for n in bipartite_graph.neighbors(user) if n.startswith("video:"))
                    
                    user_video_stats_data.append({
                        "user": user,
                        "legislator": legislator_name,
                        "video_degree": video_degree,
                    })
            
            if user_video_stats_data:
                df_user_video_stats = pd.DataFrame(user_video_stats_data)
                description_row = pd.DataFrame([{
                    "user": "【說明】此分頁包含用戶在二分圖中的度數（留言過幾支影片）",
                    "legislator": "",
                    "video_degree": "",
                }])
                df_user_video_stats = pd.concat([description_row, df_user_video_stats], ignore_index=True)
                df_user_video_stats.to_excel(writer, sheet_name='4_user_video_stats', index=False)
                logger.info(f"✅ Sheet 4.2 完成（{len(user_video_stats_data)} 筆資料）")
            
            # ========== Sheet 5: Modularity & Communities ==========
            logger.info("正在生成 Sheet 5: Modularity & Communities...")
            print("📄 正在生成 Sheet 5: Modularity & Communities...")
            modularity_data = []
            for result in results:
                legislator_name = result["legislator_name"]
                communities = result.get("communities", {})
                communities_reply = result.get("communities_reply", {})
                
                # 共現圖的 Modularity
                modularity_co = result.get("modularity", 0.0)
                num_pos_co = len(communities.get("POSITIVE", []))
                num_neg_co = len(communities.get("NEGATIVE", []))
                explanation_co = "正向留言者聚在一起" if modularity_co > 0.1 else "幾乎沒有分群現象" if modularity_co < 0.05 else "有輕微分群"
                
                modularity_data.append({
                    "network": "co_comment",
                    "legislator": legislator_name,
                    "modularity_Q": f"{modularity_co:.6f}",
                    "num_pos": num_pos_co,
                    "num_neg": num_neg_co,
                    "explanation": explanation_co,
                })
                
                # 回覆圖的 Modularity
                modularity_reply = result.get("modularity_reply", 0.0)
                num_pos_reply = len(communities_reply.get("POSITIVE", []))
                num_neg_reply = len(communities_reply.get("NEGATIVE", []))
                explanation_reply = "幾乎沒有回覆行為，Q 逼近 0" if modularity_reply < 0.01 else "有回覆分群現象" if modularity_reply > 0.05 else "回覆行為稀疏"
                
                modularity_data.append({
                    "network": "reply",
                    "legislator": legislator_name,
                    "modularity_Q": f"{modularity_reply:.6f}",
                    "num_pos": num_pos_reply,
                    "num_neg": num_neg_reply,
                    "explanation": explanation_reply,
                })
            
            if modularity_data:
                df_modularity = pd.DataFrame(modularity_data)
                description_row = pd.DataFrame([{
                    "network": "【說明】此分頁包含兩種網路的 Modularity Q 值：co_comment（共現網路）和 reply（回覆網路）",
                    "legislator": "",
                    "modularity_Q": "",
                    "num_pos": "",
                    "num_neg": "",
                    "explanation": "",
                }])
                df_modularity = pd.concat([description_row, df_modularity], ignore_index=True)
                df_modularity.to_excel(writer, sheet_name='5_modularity', index=False)
                logger.info(f"✅ Sheet 5 完成（{len(modularity_data)} 筆資料）")
            
            # ========== Sheet 6: 事件支持度分析（Sentiment by Legislator）==========
            logger.info("正在生成 Sheet 6: 事件支持度分析...")
            print("📄 正在生成 Sheet 6: 事件支持度分析...")
            event_sentiment_data = []
            for result in results:
                legislator_name = result["legislator_name"]
                node_sentiments = result.get("node_sentiments", {})
                user_comment_stats = result.get("user_comment_stats", {})
                
                # 計算該立委的用戶和留言統計
                pos_users = sum(1 for s in node_sentiments.values() if s == "POSITIVE")
                neg_users = sum(1 for s in node_sentiments.values() if s == "NEGATIVE")
                
                # 計算留言統計（需要從原始資料計算，這裡簡化處理）
                pos_comments = 0
                neg_comments = 0
                for user, stats in user_comment_stats.items():
                    sentiment = node_sentiments.get(user, "未知")
                    comment_count = stats.get("comment_count", 0)
                    if sentiment == "POSITIVE":
                        pos_comments += comment_count
                    elif sentiment == "NEGATIVE":
                        neg_comments += comment_count
                
                total_comments = pos_comments + neg_comments
                ratio_pos = (pos_comments / total_comments * 100) if total_comments > 0 else 0.0
                ratio_neg = (neg_comments / total_comments * 100) if total_comments > 0 else 0.0
                
                event_sentiment_data.append({
                    "legislator": legislator_name,
                    "pos_users": pos_users,
                    "neg_users": neg_users,
                    "pos_comments": pos_comments,
                    "neg_comments": neg_comments,
                    "ratio_pos": f"{ratio_pos:.2f}%",
                    "ratio_neg": f"{ratio_neg:.2f}%",
                })
            
            if event_sentiment_data:
                df_event_sentiment = pd.DataFrame(event_sentiment_data)
                description_row = pd.DataFrame([{
                    "legislator": "【說明】此分頁包含每個立委的用戶和留言情感分佈統計",
                    "pos_users": "",
                    "neg_users": "",
                    "pos_comments": "",
                    "neg_comments": "",
                    "ratio_pos": "",
                    "ratio_neg": "",
                }])
                df_event_sentiment = pd.concat([description_row, df_event_sentiment], ignore_index=True)
                df_event_sentiment.to_excel(writer, sheet_name='6_event_sentiment', index=False)
                logger.info(f"✅ Sheet 6 完成（{len(event_sentiment_data)} 筆資料）")
            
            # ========== Sheet 7: 影片級統計 ==========
            if video_results:
                logger.info("正在生成 Sheet 7: 影片級統計...")
                print("📄 正在生成 Sheet 7: 影片級統計...")
            if video_results:
                video_data = []
                for video in video_results:
                    edge_dist = video.get("edge_distribution", {})
                    top_users_str = ", ".join([
                        f"{u['user']}({u['sentiment']}, PR={u['pagerank']})" 
                        for u in video.get("top_users", [])[:5]  # 只顯示前5名
                    ])
                    
                    video_data.append({
                        "影片網址": video["video_url"],
                        "影片標題": video.get("video_title", "未知"),
                        "所屬立委": video["legislator"],
                        "Q值": f"{video['modularity']:.6f}",
                        "討論用戶數": video["num_users"],
                        "邊數": video["num_edges"],
                        "POSITIVE用戶數": video["num_positive"],
                        "NEGATIVE用戶數": video["num_negative"],
                        "NEUTRAL用戶數": video["num_neutral"],
                        "POSITIVE佔比": f"{video['positive_ratio']:.1f}%",
                        "NEGATIVE佔比": f"{video['negative_ratio']:.1f}%",
                        "POSITIVE內部邊": edge_dist.get("positive_internal", 0),
                        "NEGATIVE內部邊": edge_dist.get("negative_internal", 0),
                        "跨社群邊": edge_dist.get("cross_community", 0),
                        "總留言數": video.get("total_comments", 0),
                        "有效留言數": video.get("valid_comments", 0),
                        "意見領袖(前5名)": top_users_str,
                    })
                
                if video_data:
                    df_video = pd.DataFrame(video_data)
                    description_row = pd.DataFrame([{
                        "影片網址": "【說明】此分頁包含每支影片的獨立分析，Q值表示該影片討論的立場分群程度",
                        "影片標題": "",
                        "所屬立委": "",
                        "Q值": "",
                        "討論用戶數": "",
                        "邊數": "",
                        "POSITIVE用戶數": "",
                        "NEGATIVE用戶數": "",
                        "NEUTRAL用戶數": "",
                        "POSITIVE佔比": "",
                        "NEGATIVE佔比": "",
                        "POSITIVE內部邊": "",
                        "NEGATIVE內部邊": "",
                        "跨社群邊": "",
                        "總留言數": "",
                        "有效留言數": "",
                        "意見領袖(前5名)": "",
                    }])
                    df_video = pd.concat([description_row, df_video], ignore_index=True)
                    df_video.to_excel(writer, sheet_name='7_影片級統計', index=False)
                    logger.info(f"✅ Sheet 7 完成（{len(video_data)} 筆資料）")
            
            # ========== 保留舊的總覽分頁（向後兼容）==========
            logger.info("正在生成總覽分頁...")
            print("📄 正在生成總覽分頁...")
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
                    # 回覆圖統計
                    "回覆圖節點數": result.get("reply_graph_nodes", 0),
                    "回覆圖邊數": result.get("reply_graph_edges", 0),
                    # 二分圖統計
                    "二分圖用戶節點數": result.get("bipartite_graph_user_nodes", 0),
                    "二分圖影片節點數": result.get("bipartite_graph_video_nodes", 0),
                    "二分圖邊數": result.get("bipartite_graph_edges", 0),
                    # 中心性指標統計（共現圖）
                    "平均 PageRank (Co-comment)": _calculate_avg_centrality(result.get("user_centrality_values", {}), "pagerank_cocomment"),
                    "平均 Eigenvector (Co-comment)": _calculate_avg_centrality(result.get("user_centrality_values", {}), "eigenvector_cocomment"),
                    # 中心性指標統計（回覆圖）
                    "平均 PageRank (Reply)": _calculate_avg_centrality(result.get("user_centrality_values", {}), "pagerank_reply"),
                    "平均 Eigenvector Reply In": _calculate_avg_centrality(result.get("user_centrality_values", {}), "eigenvector_reply_in"),
                    "平均 Eigenvector Reply Out": _calculate_avg_centrality(result.get("user_centrality_values", {}), "eigenvector_reply_out"),
                })
            
            if overview_data:
                # 在第一行插入說明
                df_overview = pd.DataFrame(overview_data)
                # 創建說明行
                description_row = pd.DataFrame([{
                    "立委": "【說明】此分頁包含所有立委的整體統計，Q 值是「該立委關鍵字影片下的用戶社群」的 Q 值，不是立委個人的 Q 值",
                    "Q值（有過濾）": "",
                    "Q值（沒過濾）": "",
                    "總留言數": "",
                    "有效留言數": "",
                    "留言過濾率": "",
                    "機器人數量百分比": "",
                    "有過濾vs沒過濾比例": "",
                    "總回覆數": "",
                    "有效回覆數": "",
                    "總用戶數": "",
                    "有效用戶數": "",
                    "過濾用戶數": "",
                    "過濾相似留言數": "",
                    "平均發言數": "",
                    "標準差": "",
                    "過濾閾值": "",
                    "正面社群用戶數": "",
                    "負面社群用戶數": "",
                    "總邊數m": "",
                    "回覆圖節點數": "",
                    "回覆圖邊數": "",
                    "二分圖用戶節點數": "",
                    "二分圖影片節點數": "",
                    "二分圖邊數": "",
                    "平均 PageRank (Co-comment)": "",
                    "平均 Eigenvector (Co-comment)": "",
                    "平均 PageRank (Reply)": "",
                    "平均 Eigenvector Reply In": "",
                    "平均 Eigenvector Reply Out": "",
                }])
                df_overview = pd.concat([description_row, df_overview], ignore_index=True)
                df_overview.to_excel(writer, sheet_name='總覽', index=False)
                logger.info(f"✅ 總覽分頁完成（{len(overview_data)} 筆資料）")
            
            # ========== 分頁 2：用戶詳細統計 ==========
            logger.info("正在生成用戶詳細統計分頁...")
            user_details_data = []
            for result in results:
                legislator_name = result["legislator_name"]
                user_eigenvector_values = result.get("user_eigenvector_values", {})
                user_pagerank_values = result.get("user_pagerank_values", {})
                user_comment_stats = result.get("user_comment_stats", {})
                node_sentiments = result.get("node_sentiments", {})
                
                # 取得所有用戶
                all_users = set(user_eigenvector_values.keys()) | set(user_pagerank_values.keys()) | set(user_comment_stats.keys())
                
                # 先收集所有用戶資料，然後按 PageRank 排序以計算排名
                user_data_list = []
                for user in all_users:
                    eigenvector = user_eigenvector_values.get(user, {"eigenvector_in": 0.0, "eigenvector_out": 0.0})
                    pagerank = user_pagerank_values.get(user, 0.0)
                    comment_stats = user_comment_stats.get(user, {
                        "comment_targets": [],
                        "comment_count": 0,
                        "valid_comment_count": 0
                    })
                    sentiment = node_sentiments.get(user, "未知")
                    
                    user_data_list.append({
                        "立委名稱": legislator_name,
                        "用戶名稱": user,
                        "情感標籤": sentiment,
                        "PageRank": pagerank,  # 先存原始值用於排序
                        "PageRank_顯示": f"{pagerank:.6f}",
                        "Eigenvector In": f"{eigenvector.get('eigenvector_in', 0.0):.6f}",
                        "Eigenvector Out": f"{eigenvector.get('eigenvector_out', 0.0):.6f}",
                        "留言對象列表": ", ".join(comment_stats.get("comment_targets", [])),
                        "留言對象數量": len(comment_stats.get("comment_targets", [])),
                        "留言次數（總）": comment_stats.get("comment_count", 0),
                        "有效留言數": comment_stats.get("valid_comment_count", 0),
                    })
                
                # 按 PageRank 降序排序，並加入排名
                user_data_list.sort(key=lambda x: x["PageRank"], reverse=True)
                for rank, user_data in enumerate(user_data_list, start=1):
                    user_data["PageRank排名"] = rank
                    # 移除臨時的 PageRank 數值，保留顯示用的字串
                    pagerank_display = user_data.pop("PageRank_顯示")
                    user_data["PageRank"] = pagerank_display
                    user_details_data.append(user_data)
            
            if user_details_data:
                # 在第一行插入說明
                df_user = pd.DataFrame(user_details_data)
                # 創建說明行
                description_row = pd.DataFrame([{
                    "立委名稱": "【說明】此分頁包含所有用戶的詳細統計，每個用戶都有 PageRank、Eigenvector 等網路指標（區分共現圖和回覆圖）",
                    "PageRank排名": "",
                    "用戶名稱": "",
                    "情感標籤": "",
                    "PageRank (Co-comment)": "",
                    "PageRank (Reply)": "",
                    "Eigenvector (Co-comment)": "",
                    "Eigenvector Reply In": "",
                    "Eigenvector Reply Out": "",
                    "留言影片數": "",
                    "最常留言的影片": "",
                    "留言對象列表": "",
                    "留言對象數量": "",
                    "留言次數（總）": "",
                    "有效留言數": "",
                }])
                df_user = pd.concat([description_row, df_user], ignore_index=True)
                df_user.to_excel(writer, sheet_name='用戶詳細統計', index=False)
            
            # ========== 分頁 3：事件支持度分析 ==========
            event_support_data = []
            for result in results:
                legislator_name = result["legislator_name"]
                event_support_stats = result.get("event_support_stats", {})
                
                for event_date_str, event_stats in event_support_stats.items():
                    try:
                        event_date = datetime.strptime(event_date_str, "%Y-%m-%d").date()
                        
                        # 計算前一個月的開始和結束日期
                        if event_date.month == 1:
                            before_start = event_date.replace(year=event_date.year - 1, month=12)
                        else:
                            before_start = event_date.replace(month=event_date.month - 1)
                        before_end = event_date
                        
                        # 計算後一個月的開始和結束日期
                        after_start = event_date
                        if event_date.month == 12:
                            after_end = event_date.replace(year=event_date.year + 1, month=1)
                        else:
                            after_end = event_date.replace(month=event_date.month + 1)
                        
                        before_support = event_stats.get("before_support", 0.0)
                        after_support = event_stats.get("after_support", 0.0)
                        support_change = after_support - before_support
                        
                        event_support_data.append({
                            "立委名稱": legislator_name,
                            "事件日期": event_date_str,
                            "事件標題": event_stats.get("event_title", ""),
                            "事件前開始日期": before_start.strftime("%Y-%m-%d"),
                            "事件前結束日期": before_end.strftime("%Y-%m-%d"),
                            "事件前 POSITIVE 數量": event_stats.get("before_positive", 0),
                            "事件前 NEGATIVE 數量": event_stats.get("before_negative", 0),
                            "事件前支持度": f"{before_support:.2f}%",
                            "事件後開始日期": after_start.strftime("%Y-%m-%d"),
                            "事件後結束日期": after_end.strftime("%Y-%m-%d"),
                            "事件後 POSITIVE 數量": event_stats.get("after_positive", 0),
                            "事件後 NEGATIVE 數量": event_stats.get("after_negative", 0),
                            "事件後支持度": f"{after_support:.2f}%",
                            "支持度變化": f"{support_change:+.2f}%",
                        })
                    except Exception as e:
                        logger.warning(f"處理事件 {event_date_str} 失敗: {e}")
                        continue
            
            if event_support_data:
                # 在第一行插入說明
                df_event = pd.DataFrame(event_support_data)
                # 創建說明行
                description_row = pd.DataFrame([{
                    "立委名稱": "【說明】此分頁包含事件前後支持度分析，顯示每個事件對支持度的影響",
                    "事件日期": "",
                    "事件標題": "",
                    "事件前開始日期": "",
                    "事件前結束日期": "",
                    "事件前 POSITIVE 數量": "",
                    "事件前 NEGATIVE 數量": "",
                    "事件前支持度": "",
                    "事件後開始日期": "",
                    "事件後結束日期": "",
                    "事件後 POSITIVE 數量": "",
                    "事件後 NEGATIVE 數量": "",
                    "事件後支持度": "",
                    "支持度變化": "",
                }])
                df_event = pd.concat([description_row, df_event], ignore_index=True)
                df_event.to_excel(writer, sheet_name='事件支持度分析', index=False)
        
        # 確認檔案是否真的生成
        if output_file.exists():
            file_size = output_file.stat().st_size
            logger.info(f"✅ 結果已儲存至 Excel: {output_file.resolve()}")
            logger.info(f"📊 共 {len(results)} 位立委，4 個分頁（名詞解釋、總覽、用戶詳細統計、事件支持度分析）")
            logger.info(f"📁 檔案大小: {file_size / 1024 / 1024:.2f} MB")
            print(f"\n✅ Excel 檔案已生成：{output_file.resolve()}")
            print(f"📊 共 {len(results)} 位立委，4 個分頁（名詞解釋、總覽、用戶詳細統計、事件支持度分析）")
            print(f"📁 檔案大小: {file_size / 1024 / 1024:.2f} MB")
        else:
            raise FileNotFoundError(f"Excel 檔案未生成：{output_file.resolve()}")
        
    except Exception as e:
        logger.error(f"❌ 創建 Excel 檔案失敗: {e}")
        import traceback
        traceback.print_exc()
        print(f"\n⚠️  Excel 生成失敗（資料量過大），改用 CSV 格式")
        # 處理 CSV 輸出路徑（與 Excel 路徑處理邏輯一致）
        if not Path(output_path).is_absolute():
            # 取得 analytics 目錄（當前檔案在 scripts/ 子目錄，需要回到 analytics/）
            analytics_dir = Path(__file__).parent.parent
            csv_path = analytics_dir / output_path.replace('.xlsx', '.csv').replace('.xls', '.csv')
        else:
            csv_path = Path(output_path.replace('.xlsx', '.csv').replace('.xls', '.csv'))
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        save_results_to_csv(results, str(csv_path))


def save_user_details_to_excel(results: List[Dict[str, Any]], output_path: str) -> None:
    """
    將用戶詳細統計儲存為 Excel 檔案
    
    參數：
    - results: 分析結果列表，每個結果包含立委的 Modularity 分析數據
    - output_path: 輸出 Excel 檔案路徑
    
    功能：
    - 創建用戶詳細統計 Excel 檔案
    - 包含每個用戶的：立委名稱、用戶名稱、情感標籤、Eigenvector、留言統計等
    """
    if not results:
        logger.warning("沒有結果可儲存")
        return
    
    if not PANDAS_AVAILABLE:
        logger.warning("pandas 未安裝，無法創建 Excel 檔案")
        return
    
    # 處理輸出路徑
    if not Path(output_path).is_absolute():
        analytics_dir = Path(__file__).parent.parent
        output_file = analytics_dir / output_path
    else:
        output_file = Path(output_path)
    
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    logger.info(f"準備生成用戶詳細統計 Excel 檔案：{output_file.resolve()}")
    print(f"\n📝 準備生成用戶詳細統計 Excel 檔案：{output_file.resolve()}")
    
    try:
        user_details_data = []
        
        for result in results:
            legislator_name = result["legislator_name"]
            user_eigenvector_values = result.get("user_eigenvector_values", {})
            user_pagerank_values = result.get("user_pagerank_values", {})
            user_comment_stats = result.get("user_comment_stats", {})
            
            # 取得所有用戶（從 eigenvector、pagerank 或 comment_stats）
            all_users = set(user_eigenvector_values.keys()) | set(user_pagerank_values.keys()) | set(user_comment_stats.keys())
            
            # 取得用戶情感標籤映射
            node_sentiments = result.get("node_sentiments", {})
            
            for user in all_users:
                eigenvector = user_eigenvector_values.get(user, {"eigenvector_in": 0.0, "eigenvector_out": 0.0})
                pagerank = user_pagerank_values.get(user, 0.0)
                comment_stats = user_comment_stats.get(user, {
                    "comment_targets": [],
                    "comment_count": 0,
                    "valid_comment_count": 0
                })
                
                # 取得情感標籤
                sentiment = node_sentiments.get(user, "未知")
                
                # 計算回覆相關統計（需要從圖中計算，暫時設為 0）
                reply_count = 0  # 回覆次數
                valid_reply_count = 0  # 有效回覆數
                replied_count = 0  # 被回覆次數
                valid_replied_count = 0  # 被回覆有效數
                
                user_details_data.append({
                    "立委名稱": legislator_name,
                    "用戶名稱": user,
                    "情感標籤": sentiment,
                    "PageRank": f"{pagerank:.6f}",
                    "Eigenvector In": f"{eigenvector.get('eigenvector_in', 0.0):.6f}",
                    "Eigenvector Out": f"{eigenvector.get('eigenvector_out', 0.0):.6f}",
                    "留言對象列表": ", ".join(comment_stats.get("comment_targets", [])),
                    "留言對象數量": len(comment_stats.get("comment_targets", [])),
                    "留言次數（總）": comment_stats.get("comment_count", 0),
                    "有效留言數": comment_stats.get("valid_comment_count", 0),
                    "回覆次數": reply_count,
                    "有效回覆數": valid_reply_count,
                    "被回覆次數": replied_count,
                    "被回覆有效數": valid_replied_count,
                })
        
        if user_details_data:
            with pd.ExcelWriter(output_file, engine='openpyxl') as writer:
                # 名詞解釋工作表
                glossary_data = [
                    {
                        "名詞": "立委名稱",
                        "定義": "分類標籤，不是網路節點",
                        "說明": "用來標記這些用戶資料是從哪個立委的關鍵字影片抓來的。立委不是網路節點，因此沒有網路指標。"
                    },
                    {
                        "名詞": "用戶名稱",
                        "定義": "網路節點",
                        "說明": "YouTube 用戶名，是網路圖中的節點。所有網路指標（Eigenvector、PageRank、Degree 等）都是作用在用戶上。"
                    },
                    {
                        "名詞": "PageRank",
                        "定義": "每個用戶節點的指標，衡量用戶在網路中的重要性",
                        "說明": "PageRank 衡量該用戶「被多少重要用戶連結」。如果很多重要用戶指向某個用戶，該用戶的 PageRank 就高。每個用戶都有一個 PageRank 值。"
                    },
                    {
                        "名詞": "Eigenvector In",
                        "定義": "用戶的入向特徵向量中心性",
                        "說明": "衡量用戶被其他用戶回覆的影響力（被動影響力）。值越高，表示該用戶的留言被更多人回覆，影響力越大。每個用戶都有一個 Eigenvector In 值。"
                    },
                    {
                        "名詞": "Eigenvector Out",
                        "定義": "用戶的出向特徵向量中心性",
                        "說明": "衡量用戶回覆其他用戶的影響力（主動影響力）。值越高，表示該用戶更常回覆其他用戶，主動參與度越高。每個用戶都有一個 Eigenvector Out 值。"
                    },
                    {
                        "名詞": "Degree Centrality",
                        "定義": "用戶的度數中心性",
                        "說明": "衡量用戶連出去的邊數量，表示該用戶跟多少其他用戶同時留言、互動。每個用戶都有一個 Degree Centrality 值。"
                    },
                    {
                        "名詞": "留言對象列表",
                        "定義": "該用戶留言給誰",
                        "說明": "可以是其他用戶或影片（逗號分隔）。"
                    },
                    {
                        "名詞": "留言次數（總）",
                        "定義": "該用戶的總留言數（主留言 + 回覆，過濾前）",
                        "說明": "包含所有留言，包括機器人留言和相似留言。"
                    },
                    {
                        "名詞": "有效留言數",
                        "定義": "過濾後的有效留言數",
                        "說明": "過濾機器人和相似留言後的有效留言數。"
                    },
                ]
                df_glossary = pd.DataFrame(glossary_data)
                df_glossary.to_excel(writer, sheet_name='名詞解釋', index=False)
                
                # 用戶詳細統計工作表
                df = pd.DataFrame(user_details_data)
                df.to_excel(writer, sheet_name='用戶詳細統計', index=False)
            
            logger.info(f"✅ 用戶詳細統計已儲存至 Excel: {output_file.resolve()}")
            print(f"✅ 用戶詳細統計已儲存：{output_file.resolve()}")
        else:
            logger.warning("沒有用戶資料可儲存")
    
    except Exception as e:
        logger.error(f"❌ 創建用戶詳細統計 Excel 檔案失敗: {e}")
        import traceback
        traceback.print_exc()


def save_event_support_to_excel(results: List[Dict[str, Any]], output_path: str) -> None:
    """
    將事件支持度分析儲存為 Excel 檔案
    
    參數：
    - results: 分析結果列表，每個結果包含立委的 Modularity 分析數據
    - output_path: 輸出 Excel 檔案路徑
    
    功能：
    - 創建事件支持度分析 Excel 檔案
    - 包含每個事件的前後支持度比較
    """
    if not results:
        logger.warning("沒有結果可儲存")
        return
    
    if not PANDAS_AVAILABLE:
        logger.warning("pandas 未安裝，無法創建 Excel 檔案")
        return
    
    # 處理輸出路徑
    if not Path(output_path).is_absolute():
        analytics_dir = Path(__file__).parent.parent
        output_file = analytics_dir / output_path
    else:
        output_file = Path(output_path)
    
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    logger.info(f"準備生成事件支持度分析 Excel 檔案：{output_file.resolve()}")
    print(f"\n📝 準備生成事件支持度分析 Excel 檔案：{output_file.resolve()}")
    
    try:
        event_support_data = []
        
        for result in results:
            legislator_name = result["legislator_name"]
            event_support_stats = result.get("event_support_stats", {})
            
            for event_date_str, event_stats in event_support_stats.items():
                try:
                    event_date = datetime.strptime(event_date_str, "%Y-%m-%d").date()
                    
                    # 計算前一個月的開始和結束日期
                    if event_date.month == 1:
                        before_start = event_date.replace(year=event_date.year - 1, month=12)
                    else:
                        before_start = event_date.replace(month=event_date.month - 1)
                    before_end = event_date
                    
                    # 計算後一個月的開始和結束日期
                    after_start = event_date
                    if event_date.month == 12:
                        after_end = event_date.replace(year=event_date.year + 1, month=1)
                    else:
                        after_end = event_date.replace(month=event_date.month + 1)
                    
                    before_support = event_stats.get("before_support", 0.0)
                    after_support = event_stats.get("after_support", 0.0)
                    support_change = after_support - before_support
                    
                    event_support_data.append({
                        "立委名稱": legislator_name,
                        "事件日期": event_date_str,
                        "事件標題": event_stats.get("event_title", ""),
                        "事件前開始日期": before_start.strftime("%Y-%m-%d"),
                        "事件前結束日期": before_end.strftime("%Y-%m-%d"),
                        "事件前 POSITIVE 數量": event_stats.get("before_positive", 0),
                        "事件前 NEGATIVE 數量": event_stats.get("before_negative", 0),
                        "事件前支持度": f"{before_support:.2f}%",
                        "事件後開始日期": after_start.strftime("%Y-%m-%d"),
                        "事件後結束日期": after_end.strftime("%Y-%m-%d"),
                        "事件後 POSITIVE 數量": event_stats.get("after_positive", 0),
                        "事件後 NEGATIVE 數量": event_stats.get("after_negative", 0),
                        "事件後支持度": f"{after_support:.2f}%",
                        "支持度變化": f"{support_change:+.2f}%",
                    })
                except Exception as e:
                    logger.warning(f"處理事件 {event_date_str} 失敗: {e}")
                    continue
        
        if event_support_data:
            with pd.ExcelWriter(output_file, engine='openpyxl') as writer:
                # 名詞解釋工作表
                glossary_data = [
                    {
                        "名詞": "立委名稱",
                        "定義": "分類標籤，不是網路節點",
                        "說明": "用來標記這些事件支持度資料是從哪個立委的關鍵字影片抓來的。立委不是網路節點，因此沒有網路指標。"
                    },
                    {
                        "名詞": "事件日期",
                        "定義": "事件發生日期",
                        "說明": "從 legislators_config.py 中的 COMMON_EVENTS 和 LEGISLATOR_EVENTS 讀取。"
                    },
                    {
                        "名詞": "事件前支持度",
                        "定義": "事件前一個月的 POSITIVE 比例",
                        "說明": "事件前一個月（例如：06/11-07/11）的 POSITIVE 留言數 / (POSITIVE + NEGATIVE) × 100%。"
                    },
                    {
                        "名詞": "事件後支持度",
                        "定義": "事件後一個月的 POSITIVE 比例",
                        "說明": "事件後一個月（例如：07/11-08/11）的 POSITIVE 留言數 / (POSITIVE + NEGATIVE) × 100%。"
                    },
                    {
                        "名詞": "支持度變化",
                        "定義": "事件後支持度 - 事件前支持度",
                        "說明": "正值表示支持度上升（事件後 POSITIVE 比例增加），負值表示支持度下降（事件後 POSITIVE 比例減少）。"
                    },
                ]
                df_glossary = pd.DataFrame(glossary_data)
                df_glossary.to_excel(writer, sheet_name='名詞解釋', index=False)
                
                # 事件支持度分析工作表
                df = pd.DataFrame(event_support_data)
                df.to_excel(writer, sheet_name='事件支持度分析', index=False)
            
            logger.info(f"✅ 事件支持度分析已儲存至 Excel: {output_file.resolve()}")
            print(f"✅ 事件支持度分析已儲存：{output_file.resolve()}")
        else:
            logger.warning("沒有事件支持度資料可儲存")
    
    except Exception as e:
        logger.error(f"❌ 創建事件支持度分析 Excel 檔案失敗: {e}")
        import traceback
        traceback.print_exc()


def save_results_to_excel_v2(
    all_network_result: Dict[str, Any],
    legislator_stats: List[Dict[str, Any]],
    video_results: List[Dict[str, Any]],
    output_path: str
) -> None:
    """
    將結果儲存為 Excel（Modularity 專用結構）
    
    分頁結構：
    0. 說明
    1. 全網路統計（1個Q值）
    2. 各立委Q值表（31-35行，每個立委1行，含排名）
    3. 高流量影片統計
    4. 用戶參與度分析（每個用戶參與哪些立委）
    
    注意：Eigenvector 相關輸出已移至 yt_eigenvector.py
    """
    if not PANDAS_AVAILABLE:
        logger.warning("pandas 未安裝，無法創建 Excel 檔案")
        return
    
    # 處理輸出路徑
    if not Path(output_path).is_absolute():
        analytics_dir = Path(__file__).parent.parent
        output_file = analytics_dir / output_path
    else:
        output_file = Path(output_path)
    
    output_file.parent.mkdir(parents=True, exist_ok=True)
    
    logger.info(f"準備生成 Excel 檔案（新結構：以用戶為主）：{output_file.resolve()}")
    print(f"\n📝 準備生成 Excel 檔案（新結構：以用戶為主）：{output_file.resolve()}")
    
    try:
        with pd.ExcelWriter(output_file, engine='openpyxl') as writer:
            
            # ========== Sheet 0：說明 ==========
            logger.info("正在生成 Sheet 0: 說明...")
            glossary_data = [
                {
                    "名詞": "Q 值結構",
                    "定義": "每位立委 1 個 Q 值 + 全體 1 個 Q 值",
                    "說明": "Q 值用來判斷輿論是否形成抱團社群。Q > 0.5 表示立場明顯社群化（有護衛隊+反對群），Q 低（0.1~0.3）表示不太有抱團現象。"
                },
                {
                    "名詞": "Eigenvector Centrality",
                    "定義": "每位用戶都有 1 個分數，衡量用戶在網路中的核心程度",
                    "說明": "Eigenvector 用來找出抱團的核心人物。高 eigenvector = 此人被高度共現/被高度回覆/身處在最中心的社群。在 Q 高的立委網路中，eigenvector 排名前 20 名 = 護衛隊 or 黑粉核心。"
                },
                {
                    "名詞": "in-degree / out-degree",
                    "定義": "回覆網路中的有向邊統計",
                    "說明": "in-degree = 被多少人回覆（被動影響力），out-degree = 回覆了多少人（主動參與度）。可以用回覆留言看他們是否有相互回復，判斷抱團群體。"
                },
                {
                    "名詞": "pos_neg 標籤",
                    "定義": "用戶對立委的立場（POSITIVE/NEGATIVE/NEUTRAL）",
                    "說明": "POSITIVE = 護衛隊（支持該立委），NEGATIVE = 黑粉核心（反對該立委）。結合 eigenvector 可以找出護衛隊核心 vs 黑粉核心。"
                },
                {
                    "名詞": "抱團群體分析",
                    "定義": "Q 值判斷是否有抱團，Eigenvector 找出抱團核心",
                    "說明": "Q 告訴你「有沒有抱團」，Eigenvector 告訴你「誰在抱團中心」（請使用 yt_eigenvector.py 計算 Eigenvector）。可以用回覆留言看他們是否有相互回復，進一步確認抱團群體。"
                },
                {
                    "名詞": "Eigenvector 計算",
                    "定義": "Eigenvector 計算已移至 yt_eigenvector.py",
                    "說明": "此模組（yt_modularity_full.py）專注於 Modularity（Q 值）計算。Eigenvector Centrality 計算請使用 yt_eigenvector.py，輸出位置：outputs/eigenvector/"
                },
            ]
            df_glossary = pd.DataFrame(glossary_data)
            df_glossary.to_excel(writer, sheet_name='0_說明', index=False)
            logger.info("✅ Sheet 0 完成")
            
            # ========== Sheet 1：全網路統計（1個Q值）==========
            logger.info("正在生成 Sheet 1: 全網路統計...")
            communities = all_network_result.get('communities', {})
            all_network_data = [{
                "全網路 Q 值": f"{all_network_result.get('modularity', 0):.6f}",
                "總用戶數": all_network_result.get('num_nodes', 0),
                "總邊數": all_network_result.get('num_edges', 0),
                "總邊權重": all_network_result.get('total_weight_m', 0),
                "POSITIVE用戶數": len(communities.get('POSITIVE', [])),
                "NEGATIVE用戶數": len(communities.get('NEGATIVE', [])),
                "NEUTRAL用戶數": len(communities.get('NEUTRAL', [])),
                "說明": "這是整合所有立委資料後的全網路 Q 值，衡量整體輿情的兩極化程度。"
            }]
            df_all_network = pd.DataFrame(all_network_data)
            df_all_network.to_excel(writer, sheet_name='1_全網路統計', index=False)
            logger.info("✅ Sheet 1 完成")
            
            # 注意：Eigenvector 相關輸出已移至 yt_eigenvector.py
            # 此模組只輸出 Modularity（Q 值）相關結果
            
            # ========== Sheet 3：整體 Q 值表 ==========
            logger.info("正在生成 Sheet 3: 整體 Q 值表...")
            overall_data = []
            for stat in legislator_stats:
                edge_dist = stat.get("edge_distribution", {})
                legislator_name = stat["legislator"]
                
                q_overall_filtered = stat.get('modularity', 0)
                q_overall_no_filter = stat.get('modularity_no_filter', 0)
                
                overall_data.append({
                    "立委": legislator_name,
                    "Q值（過濾後）": q_overall_filtered,
                    "Q值（過濾前）": q_overall_no_filter,
                    "用戶數": stat["num_users"],
                    "邊數": stat["num_edges"],
                    "POSITIVE用戶": stat["num_positive"],
                    "NEGATIVE用戶": stat["num_negative"],
                    "NEUTRAL用戶": stat["num_neutral"],
                    "POSITIVE內部邊": edge_dist.get("positive_internal", 0),
                    "NEGATIVE內部邊": edge_dist.get("negative_internal", 0),
                    "跨社群邊": edge_dist.get("cross_community", 0),
                })
            
            # 按 Q 值（過濾後）排序
            overall_data_sorted = sorted(overall_data, key=lambda x: x["Q值（過濾後）"], reverse=True)
            
            # 加入排名並格式化 Q 值
            for idx, row in enumerate(overall_data_sorted, 1):
                row["排名"] = idx
                row["Q值（過濾後）"] = f"{row['Q值（過濾後）']:.6f}" if isinstance(row['Q值（過濾後）'], (int, float)) else str(row['Q值（過濾後）'])
                row["Q值（過濾前）"] = f"{row['Q值（過濾前）']:.6f}" if isinstance(row['Q值（過濾前）'], (int, float)) else str(row['Q值（過濾前）'])
            
            if overall_data_sorted:
                df_overall = pd.DataFrame(overall_data_sorted)
                columns = ["排名", "立委", "Q值（過濾後）", "Q值（過濾前）", "用戶數", "邊數", 
                          "POSITIVE用戶", "NEGATIVE用戶", "NEUTRAL用戶", 
                          "POSITIVE內部邊", "NEGATIVE內部邊", "跨社群邊"]
                df_overall = df_overall[columns]
                description_row = pd.DataFrame([{
                    "排名": "【說明】此分頁包含各立委的整體 Q 值（所有用戶，不分立場）。Q 值越高，表示該立委的討論中，同立場用戶傾向聚集在一起（同溫層效應）。",
                    "立委": "",
                    "Q值（過濾後）": "過濾機器人用戶後的 Q 值（推薦使用此值）",
                    "Q值（過濾前）": "未過濾機器人用戶的 Q 值（參考用）",
                    "用戶數": "",
                    "邊數": "",
                    "POSITIVE用戶": "",
                    "NEGATIVE用戶": "",
                    "NEUTRAL用戶": "",
                    "POSITIVE內部邊": "",
                    "NEGATIVE內部邊": "",
                    "跨社群邊": "",
                }])
                df_overall = pd.concat([description_row, df_overall], ignore_index=True)
                df_overall.to_excel(writer, sheet_name='3_整體Q值表', index=False)
                logger.info(f"✅ Sheet 3 完成（{len(overall_data_sorted)} 位立委）")
            
            # ========== Sheet 4：正面 Q 值表（反對罷免）==========
            logger.info("正在生成 Sheet 4: 正面 Q 值表（反對罷免）...")
            positive_data = []
            for stat in legislator_stats:
                edge_dist = stat.get("edge_distribution", {})
                legislator_name = stat["legislator"]
                
                q_positive_filtered = stat.get('modularity_positive', 0)
                q_positive_no_filter = stat.get('modularity_positive_no_filter', 0)
                
                positive_data.append({
                    "立委": legislator_name,
                    "Q值（過濾後）": q_positive_filtered,
                    "Q值（過濾前）": q_positive_no_filter,
                    "用戶數": stat["num_positive"],  # 只統計正面用戶
                    "邊數": edge_dist.get("positive_internal", 0),  # 正面內部邊
                    "POSITIVE用戶": stat["num_positive"],
                    "NEGATIVE用戶": 0,
                    "NEUTRAL用戶": 0,
                    "POSITIVE內部邊": edge_dist.get("positive_internal", 0),
                    "NEGATIVE內部邊": 0,
                    "跨社群邊": 0,
                })
            
            # 按 Q 值（過濾後）排序
            positive_data_sorted = sorted(positive_data, key=lambda x: x["Q值（過濾後）"], reverse=True)
            
            # 加入排名並格式化 Q 值
            for idx, row in enumerate(positive_data_sorted, 1):
                row["排名"] = idx
                row["Q值（過濾後）"] = f"{row['Q值（過濾後）']:.6f}" if isinstance(row['Q值（過濾後）'], (int, float)) else str(row['Q值（過濾後）'])
                row["Q值（過濾前）"] = f"{row['Q值（過濾前）']:.6f}" if isinstance(row['Q值（過濾前）'], (int, float)) else str(row['Q值（過濾前）'])
            
            if positive_data_sorted:
                df_positive = pd.DataFrame(positive_data_sorted)
                columns = ["排名", "立委", "Q值（過濾後）", "Q值（過濾前）", "用戶數", "邊數", 
                          "POSITIVE用戶", "NEGATIVE用戶", "NEUTRAL用戶", 
                          "POSITIVE內部邊", "NEGATIVE內部邊", "跨社群邊"]
                df_positive = df_positive[columns]
                description_row = pd.DataFrame([{
                    "排名": "【說明】此分頁包含各立委的正面 Q 值（只計算 POSITIVE 用戶，即反對罷免的用戶）。Q 值越高，表示反對罷免的用戶越傾向聚集在一起（護衛隊效應）。",
                    "立委": "",
                    "Q值（過濾後）": "過濾機器人用戶後的 Q 值（推薦使用此值）",
                    "Q值（過濾前）": "未過濾機器人用戶的 Q 值（參考用）",
                    "用戶數": "正面（反對罷免）用戶數",
                    "邊數": "正面用戶內部的邊數",
                    "POSITIVE用戶": "",
                    "NEGATIVE用戶": "",
                    "NEUTRAL用戶": "",
                    "POSITIVE內部邊": "",
                    "NEGATIVE內部邊": "",
                    "跨社群邊": "",
                }])
                df_positive = pd.concat([description_row, df_positive], ignore_index=True)
                df_positive.to_excel(writer, sheet_name='4_正面Q值表', index=False)
                logger.info(f"✅ Sheet 4 完成（{len(positive_data_sorted)} 位立委）")
            
            # ========== Sheet 5：負面 Q 值表（支持罷免，包含罷團）==========
            logger.info("正在生成 Sheet 5: 負面 Q 值表（支持罷免，包含罷團）...")
            negative_data = []
            for stat in legislator_stats:
                edge_dist = stat.get("edge_distribution", {})
                legislator_name = stat["legislator"]
                
                q_negative_filtered = stat.get('modularity_negative', 0)
                q_negative_no_filter = stat.get('modularity_negative_no_filter', 0)
                
                negative_data.append({
                    "立委": legislator_name,
                    "Q值（過濾後）": q_negative_filtered,
                    "Q值（過濾前）": q_negative_no_filter,
                    "用戶數": stat["num_negative"],  # 只統計負面用戶
                    "邊數": edge_dist.get("negative_internal", 0),  # 負面內部邊
                    "POSITIVE用戶": 0,
                    "NEGATIVE用戶": stat["num_negative"],
                    "NEUTRAL用戶": 0,
                    "POSITIVE內部邊": 0,
                    "NEGATIVE內部邊": edge_dist.get("negative_internal", 0),
                    "跨社群邊": 0,
                })
            
            # 按 Q 值（過濾後）排序
            negative_data_sorted = sorted(negative_data, key=lambda x: x["Q值（過濾後）"], reverse=True)
            
            # 加入排名並格式化 Q 值
            for idx, row in enumerate(negative_data_sorted, 1):
                row["排名"] = idx
                row["Q值（過濾後）"] = f"{row['Q值（過濾後）']:.6f}" if isinstance(row['Q值（過濾後）'], (int, float)) else str(row['Q值（過濾後）'])
                row["Q值（過濾前）"] = f"{row['Q值（過濾前）']:.6f}" if isinstance(row['Q值（過濾前）'], (int, float)) else str(row['Q值（過濾前）'])
            
            if negative_data_sorted:
                df_negative = pd.DataFrame(negative_data_sorted)
                columns = ["排名", "立委", "Q值（過濾後）", "Q值（過濾前）", "用戶數", "邊數", 
                          "POSITIVE用戶", "NEGATIVE用戶", "NEUTRAL用戶", 
                          "POSITIVE內部邊", "NEGATIVE內部邊", "跨社群邊"]
                df_negative = df_negative[columns]
                description_row = pd.DataFrame([{
                    "排名": "【說明】此分頁包含各立委的負面 Q 值（只計算 NEGATIVE 用戶，即支持罷免的用戶，包含罷團）。Q 值越高，表示支持罷免的用戶越傾向聚集在一起（黑粉/罷團效應）。",
                    "立委": "",
                    "Q值（過濾後）": "過濾機器人用戶後的 Q 值（推薦使用此值）",
                    "Q值（過濾前）": "未過濾機器人用戶的 Q 值（參考用）",
                    "用戶數": "負面（支持罷免）用戶數",
                    "邊數": "負面用戶內部的邊數",
                    "POSITIVE用戶": "",
                    "NEGATIVE用戶": "",
                    "NEUTRAL用戶": "",
                    "POSITIVE內部邊": "",
                    "NEGATIVE內部邊": "",
                    "跨社群邊": "",
                }])
                df_negative = pd.concat([description_row, df_negative], ignore_index=True)
                df_negative.to_excel(writer, sheet_name='5_負面Q值表', index=False)
                logger.info(f"✅ Sheet 5 完成（{len(negative_data_sorted)} 位立委）")
            
            # 注意：已移除 Sheet 5（用戶參與度分析），根據用戶需求
            
            # 注意：Eigenvector 相關輸出已移至 yt_eigenvector.py
            # 此模組只輸出 Modularity（Q 值）相關結果
            
        # 確認檔案生成
        if output_file.exists():
            file_size = output_file.stat().st_size
            logger.info(f"✅ Excel 檔案已生成：{output_file.resolve()}")
            logger.info(f"📁 檔案大小: {file_size / 1024 / 1024:.2f} MB")
            print(f"\n✅ Excel 檔案已生成：{output_file.resolve()}")
            print(f"📁 檔案大小: {file_size / 1024 / 1024:.2f} MB")
            print(f"📊 結構：1個全網路Q值 + {len(legislator_stats)}位立委統計 + Top用戶")
        
    except Exception as e:
        logger.error(f"❌ 創建 Excel 檔案失敗: {e}")
        import traceback
        traceback.print_exc()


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
    # 處理輸出路徑：如果是相對路徑，相對於 analytics 目錄
    if not Path(output_path).is_absolute():
        # 取得 analytics 目錄（當前檔案在 scripts/ 子目錄，需要回到 analytics/）
        analytics_dir = Path(__file__).parent.parent
        output_file = analytics_dir / output_path
    else:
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
        writer.writerow({fieldnames[0]: "=== B版本（雙社群Modularity - NEW 邏輯版本） Q 值較高者（前 20 名）==="})
        writer.writerow({})
        writer.writeheader()
        for row in sorted_high_to_low[:20]:  # 只取前 20 名
            row_dict = {k: row[k] for k in fieldnames}
            writer.writerow(row_dict)
        
        # 寫入分隔
        writer.writerow({})
        writer.writerow({})
        
        # === 第三個區塊：Q 值較低者（後 20 名）===
        writer.writerow({fieldnames[0]: "=== B版本（雙社群Modularity - NEW 邏輯版本） Q 值較低者（後 20 名）==="})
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
    
    # 建立分析器物件（預設使用並行處理和 6 個工作進程）
    use_parallel = not getattr(args, 'no_parallel', False)  # 預設啟用，除非使用 --no-parallel
    analyzer = YouTubeModularityAnalyzerFull(
        args.backup_dir, 
        args.mongo_uri, 
        args.db_name,
        use_parallel=use_parallel,
        max_workers=args.max_workers
    )
    
    try:
        # ==========================================
        # 🔹 核心改變：只分析一次全網路
        # ==========================================
        print("\n" + "="*60)
        print("步驟 1/3：分析全立委總網路（只做一次）...")
        print("="*60)
        all_network_result = analyzer.analyze_all_legislators_combined(args.targets, args.target_type)
        
        if not all_network_result:
            logger.error("全網路分析失敗，無法繼續")
            print("\n❌ 全網路分析失敗，無法繼續")
            return
        
        # 從全網路結果中提取各立委的統計（不重新計算圖）
        print("\n" + "="*60)
        print("步驟 2/3：從全網路中提取各立委統計...")
        print("="*60)
        legislator_stats = extract_legislator_stats_from_all_network(
            all_network_result, 
            args.targets
        )
        
        # 分析高流量影片（可選）
        print("\n" + "="*60)
        print("步驟 3/3：分析高流量影片（可選）...")
        print("="*60)
        video_results = analyzer.analyze_videos(args.targets, args.target_type) if hasattr(analyzer, 'analyze_videos') else []
        
        logger.info(f"YouTube modularity (full) 計算完成，全網路 Q 值: {all_network_result.get('modularity', 0):.6f}, 統計 {len(legislator_stats)} 位立委，{len(video_results)} 支高流量影片")
        print(f"\n✅ 分析完成，全網路 Q 值: {all_network_result.get('modularity', 0):.6f}")
        print(f"✅ 統計 {len(legislator_stats)} 位立委，{len(video_results)} 支高流量影片")
        
        # 儲存結果（新的輸出結構）
        print("\n" + "="*60)
        print("儲存結果...")
        print("="*60)
        if args.output.endswith('.xlsx') or args.output.endswith('.xls'):
            # 使用新的輸出結構（以用戶為主）
            save_results_to_excel_v2(
                all_network_result=all_network_result,
                legislator_stats=legislator_stats,
                video_results=video_results,
                output_path=args.output
            )
        else:
            # CSV 格式：輸出立委統計（簡化版）
            logger.warning("CSV 格式不支援完整的新結構，建議使用 Excel 格式（.xlsx）")
            # 將 legislator_stats 轉換為簡單的 CSV 格式
            csv_path = args.output.replace('.xlsx', '.csv').replace('.xls', '.csv')
            if not Path(csv_path).is_absolute():
                analytics_dir = Path(__file__).parent.parent
                csv_file = analytics_dir / csv_path
            else:
                csv_file = Path(csv_path)
            csv_file.parent.mkdir(parents=True, exist_ok=True)
            
            import csv as csv_module
            with open(csv_file, 'w', encoding='utf-8-sig', newline='') as f:
                writer = csv_module.DictWriter(f, fieldnames=['立委', 'Q值', '用戶數', '邊數', 'POSITIVE用戶', 'NEGATIVE用戶'])
                writer.writeheader()
                for stat in legislator_stats:
                    writer.writerow({
                        '立委': stat['legislator'],
                        'Q值': f"{stat['modularity']:.6f}",
                        '用戶數': stat['num_users'],
                        '邊數': stat['num_edges'],
                        'POSITIVE用戶': stat['num_positive'],
                        'NEGATIVE用戶': stat['num_negative'],
                    })
            logger.info(f"✅ CSV 檔案已生成：{csv_file.resolve()}")
        
        # 顯示分析摘要
        print("\n=== 分析摘要 ===")
        print(f"全網路 Q 值: {all_network_result.get('modularity', 0):.6f}")
        print(f"總用戶數: {all_network_result.get('num_nodes', 0):,}")
        print(f"總邊數: {all_network_result.get('num_edges', 0):,}")
        print(f"統計 {len(legislator_stats)} 位立委")
        print(f"分析 {len(video_results)} 支高流量影片")
    finally:
        # 確保 MongoDB 連線正確關閉
        analyzer.close()


if __name__ == "__main__":
    main()

