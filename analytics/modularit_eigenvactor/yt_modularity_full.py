#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
YouTube Modularity 計算模組（選項 B：真正的雙社群 Modularity - NEW 邏輯版本）

專注於 Modularity（Q 值）計算。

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

2.2 過濾語義相似的留言（極速版：使用 TF-IDF + 稀疏矩陣）
    - 使用 scikit-learn 的 TfidfVectorizer 計算文本特徵（速度快 100-500 倍）
    - 字元級 N-gram (2-3 字元) 特徵提取，對中文容錯率高
    - 使用稀疏矩陣運算，記憶體佔用極低
    - 計算所有留言之間的餘弦相似度
    - 相似度 ≥ 0.85 的留言視為相似留言群組
    - 保留每個群組中最早出現的留言，過濾其他相似留言
    - 可檢測不同用戶但內容相似的留言（例如：「加油」、「市場加油」、「要加油」）
    - 統計資訊：過濾的相似留言數

【階段 3：建立回覆網路圖（Reply Network）】
3.1 建圖規則：
    - 節點類型：
      * 用戶節點（user）：所有留言和回覆的用戶
      * ❌ 不包含影片節點（影片作為「議題場域」，不作為節點）
      * ❌ 不包含立委節點（立委只是分類標籤）
    - 邊的類型：
      * user → user：用戶 A 回覆用戶 B（有向邊）
      * 權重 = 回覆次數（不管在哪個影片）
      * 轉換為無向圖：A_ij = A_ji = (A→B 的次數 + B→A 的次數)

3.2 圖的意義：
    - 反映真實的用戶間互動關係
    - 可以看到 POSITIVE 內部的回覆互動（同立場用戶是否傾向互相回覆）
    - 可以看到 NEGATIVE 內部的回覆互動（同立場用戶是否傾向互相回覆）
    - 可以看到跨社群的回覆互動（對立陣營是否互相回覆）
    - Q 值只分群用戶，不包含立委或影片節點
    
3.3 為何使用回覆網路：
    - 回覆關係是真實的用戶間互動，更能反映社群結構
    - 符合 Modularity 的理論假設（人與人之間的互動）
    - 共現網路保留作為對照（可選）

【階段 4：計算雙社群 Modularity（Q 值）】
4.1 公式：Q = (1/2m) × Σ [A_uv - (k_u × k_v)/(2m)] × δ(c_u, c_v)

4.2 參數說明：
    - m：總邊權重（所有回覆邊的權重總和）
    - A_uv：邊 (u, v) 的實際權重（用戶 u 和 v 的回覆次數總和）
    - k_u, k_v：節點 u 和 v 的度數（k_u = Σ_v A_uv，用戶 u 與所有其他用戶互動的總量）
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
   - 相似留言過濾：使用 TF-IDF + 稀疏矩陣（需安裝 scikit-learn）
   - 如果 scikit-learn 未安裝，會跳過相似留言檢測，不影響其他功能

5. 依賴套件：
   - 必需：networkx, pymongo
   - 可選：scikit-learn（用於文本相似度檢測，TF-IDF 版本）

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

# 嘗試導入 scikit-learn（用於文本相似度檢測，TF-IDF 版本）
try:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import linear_kernel
    import numpy as np
    SKLEARN_AVAILABLE = True
except ImportError:
    SKLEARN_AVAILABLE = False
    # logger 尚未初始化，稍後在類別中處理

# 取得專案根目錄（backend 的上一層）
_current_file = Path(__file__).resolve()
# 從 backend/analytics/modularit_eigenvactor/yt_modularity_full.py 往上 4 層到專案根目錄
_project_root = _current_file.parent.parent.parent.parent
# 0215 資料源：backend/labeled/yt（立委.json，格式：使用者、情感標籤、立委）
DATA_0215_YT = _project_root / "backend" / "labeled" / "yt"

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
        use_parallel: bool = True,
        max_workers: Optional[int] = 6,
        use_0215_yt_data: bool = True,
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
        
        # 🔥 效能優化：建議在 MongoDB 上建立以下索引以加速查詢：
        # db.crawler_data.createIndex({ platform: 1, target: 1, target_type: 1 })
        # db.crawler_data.createIndex({ user_name: 1 })
        # 這會大幅加速 _load_user_sentiments 和資料讀取的速度
        
        # 用戶情感標籤快取：{用戶名: 情感標籤}
        # 例如：{"@user123": "POSITIVE", "@user456": "NEGATIVE"}
        self.user_sentiments: Dict[str, str] = {}
        
        # 並行處理設定
        self.use_parallel = use_parallel
        self.max_workers = max_workers

        # 0215 模式：從 backend/labeled/yt 載入用戶與情感，僅以此用戶集與 MongoDB 比對建圖
        self.use_0215_yt_data = use_0215_yt_data
        self._allowed_users: Set[str] = set()
        
        # 文本相似度檢測（使用 TF-IDF，不需要預載模型）
        if SKLEARN_AVAILABLE:
            logger.info("scikit-learn 已安裝，將使用 TF-IDF 進行相似留言檢測")
        else:
            logger.warning("scikit-learn 未安裝，將跳過文本相似度檢測功能。"
                          "安裝方式：pip install scikit-learn")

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
                # 🔥 關鍵修正：使用正規化後的用戶名作為 key，與 _get_user_sentiment 保持一致
                normalized_user = self._normalize_username(user_name)
                if normalized_user:
                    self.user_sentiments[normalized_user] = sentiment
                count += 1

        logger.info(f"載入 {count} 個用戶的情感標籤")

    def _load_0215_yt_data(
        self,
        targets: Optional[List[str]] = None,
    ) -> Tuple[Dict[str, str], Dict[str, Dict[str, Any]], Set[str]]:
        """
        從 backend/labeled/yt/*.json 載入用戶與情感標籤。
        格式：每筆為 {使用者, 情感標籤, 立委, 總留言數, ...}
        
        回傳：(user_sentiments, user_attributes, legislators)
        """
        data_dir = DATA_0215_YT
        if not data_dir.exists():
            logger.warning(f"0215 資料目錄不存在: {data_dir}")
            return {}, {}, set()

        user_sentiments: Dict[str, str] = {}
        user_attributes: Dict[str, Dict[str, Any]] = {}
        legislators: Set[str] = set()

        json_files = list(data_dir.glob("*.json"))
        if targets:
            json_files = [f for f in json_files if f.stem in targets]
        if not json_files:
            json_files = list(data_dir.glob("*.json"))

        for json_file in json_files:
            legislator_name = json_file.stem
            if legislator_name in {"excel_structure", "final_analysis_events"}:
                continue
            try:
                with open(json_file, "r", encoding="utf-8") as f:
                    records = json.load(f)
                if not isinstance(records, list):
                    records = [records] if records else []
                for r in records:
                    if not isinstance(r, dict):
                        continue
                    user_raw = (r.get("使用者") or "").strip()
                    user = self._normalize_username(user_raw)
                    if not user:
                        continue
                    sentiment = (r.get("情感標籤") or "").strip().upper()
                    if sentiment not in ("POSITIVE", "NEGATIVE", "NEUTRAL"):
                        continue
                    user_sentiments[user] = sentiment
                    legislators.add(legislator_name)
                    if user not in user_attributes:
                        user_attributes[user] = {"legislators": set(), "sentiment": sentiment}
                    user_attributes[user]["legislators"].add(legislator_name)
            except Exception as e:
                logger.error(f"讀取 {json_file} 失敗: {e}")

        for ua in user_attributes.values():
            ua["legislators"] = list(ua["legislators"])

        self._allowed_users = set(user_sentiments.keys())
        logger.info(f"0215 載入完成: {len(user_sentiments)} 用戶, {len(legislators)} 立委")
        return user_sentiments, user_attributes, legislators

    def _normalize_username(self, username: str) -> str:
        """
        正規化用戶名
        
        參數：
        - username: 原始用戶名字串
        
        返回值：
        - 正規化後的用戶名（去除前後空白，保留 @ 符號）
        
        🔥 關鍵：統一保留 @ 符號，確保所有地方使用相同的格式
        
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
        video_to_legislator: Optional[Dict[str, str]] = None,
    ) -> Tuple[Set[Tuple[str, int]], List[Dict[str, Any]]]:
        """
        [分組極速版 - 按影片/立委分組] 檢測語義相似留言
        
        優化策略：
        1. 分組比對 (Partitioning): 僅在「同一個影片」或「同一位立委」內比對相似度。
           跨立委比對通常無意義（A立委的機器人很少跑去貼B立委一模一樣的文），且極度耗時。
           理論加速：10~50 倍（取決於分組數量）
        2. 特徵限制: 限制 TF-IDF 最大特徵數，加速運算。
        3. 組內文本去重: 先按組去重，再進行向量化，大幅減少計算量。
        4. 嚴格模式: 如果組內唯一文本量過大（>5萬），只比對長留言（>10字）。
        
        參數：
        - youtube_data: YouTube 影片資料列表
        - similarity_threshold: 相似度閾值（0-1），超過此值視為相似留言
        - video_to_legislator: 影片網址 -> 立委名稱 的映射（可選，用於按立委分組）
        
        返回值：
        - (需要過濾的留言集合, 被過濾留言的詳細資訊列表)
        """
        if not SKLEARN_AVAILABLE:
            logger.debug("scikit-learn 未安裝，跳過相似留言檢測")
            return set(), []
        
        # 1. 按影片/立委分組收集留言
        # 結構: {group_key: [{"text": str, "url": str, "idx": int, "user": str, "global_idx": int}, ...]}
        grouped_data = defaultdict(list)
        all_raw_data = []  # 全局索引對應表，用於最後轉換結果
        
        logger.info("正在準備留言資料 (按影片/立委分組極速版)...")
        for video in youtube_data:
            video_url = video.get("影片網址", "")
            
            # 決定分組鍵：優先使用影片網址（最細粒度），如果沒有則使用立委名稱
            if video_to_legislator and video_url in video_to_legislator:
                group_key = video_to_legislator[video_url]  # 按立委分組（更粗粒度，更快）
            else:
                group_key = video_url  # 按影片分組（最細粒度，最準確）
            
            for idx, comment_item in enumerate(video.get("留言資料", [])):
                main_comment = comment_item.get("主留言", {})
                if not main_comment:
                    continue
                
                text = main_comment.get("留言內容", "").strip()
                user = main_comment.get("用戶名", "").strip()
                
                # 過濾太短的留言 (例如 "好"、"加油")
                if len(text) < 4:
                    continue
                
                global_idx = len(all_raw_data)
                item = {
                    "text": text,
                    "url": video_url,
                    "idx": idx,
                    "user": user,
                    "group_key": group_key,
                    "global_idx": global_idx  # 直接保存全局索引，方便後續轉換
                }
                all_raw_data.append(item)
                grouped_data[group_key].append(item)
        
        total_comments = len(all_raw_data)
        if total_comments < 2:
            return set(), []
        
        logger.info(f"資料分組完成：共 {len(grouped_data)} 個組，總留言數 {total_comments}")
        
        # 2. 對每個組分別進行相似度檢測
        filtered_indices = set()
        filtered_details = []
        total_groups = len(grouped_data)
        processed_groups = 0
        
        import gc
        
        for group_key, group_items in grouped_data.items():
            if len(group_items) < 2:
                continue  # 單個留言不需要比對
            
            processed_groups += 1
            if processed_groups % 100 == 0:
                logger.info(f"  處理進度：{processed_groups}/{total_groups} 個組...")
            
            # 2.1 組內文本去重
            # 結構: {text: [item1, item2, ...]}，每個 item 包含全局索引
            group_unique_text_map = defaultdict(list)
            for item in group_items:
                group_unique_text_map[item['text']].append(item)
            
            group_unique_texts = list(group_unique_text_map.keys())
            n_group_unique = len(group_unique_texts)
            
            # 如果組內唯一文本量過大，啟用嚴格模式
            if n_group_unique > 50000:
                logger.debug(f"  組 '{group_key}' 唯一文本量 ({n_group_unique}) 過大，啟用嚴格模式")
                filtered_group_texts = [t for t in group_unique_texts if len(t) > 10]
                filtered_group_map = {text: indices for text, indices in group_unique_text_map.items() if len(text) > 10}
                group_unique_texts = filtered_group_texts
                group_unique_text_map = filtered_group_map
                n_group_unique = len(group_unique_texts)
            
            if n_group_unique < 2:
                continue  # 去重後只剩一個，不需要比對
            
            # 2.2 組內 TF-IDF 向量化
            try:
                vectorizer = TfidfVectorizer(analyzer='char', ngram_range=(2, 3), min_df=2, max_features=10000)
                group_tfidf_matrix = vectorizer.fit_transform(group_unique_texts)
            except ValueError:
                continue  # 該組資料不足以進行向量化，跳過
            
            # 2.3 組內相似度比對（只比對同組內的文本）
            # 使用分塊計算，但因為是組內比對，計算量已經大幅減少
            CHUNK_SIZE = 2000  # 組內比對可以用較小的 chunk
            
            for i in range(0, n_group_unique, CHUNK_SIZE):
                end = min(i + CHUNK_SIZE, n_group_unique)
                
                # 只計算這個 chunk 與同組內所有文本的相似度
                cosine_similarities = linear_kernel(group_tfidf_matrix[i:end], group_tfidf_matrix)
                
                # 找出相似度高的配對
                rows, cols = np.where(cosine_similarities >= similarity_threshold)
                
                for r, c in zip(rows, cols):
                    global_row = i + r
                    
                    # 只處理下三角
                    if c >= global_row:
                        continue
                    
                    text_to_remove = group_unique_texts[global_row]
                    text_to_keep = group_unique_texts[c]
                    
                    if text_to_remove not in group_unique_text_map:
                        continue
                    
                    # 取得所有包含該文本的項目（每個項目都包含全局索引）
                    items_to_remove = group_unique_text_map[text_to_remove]
                    
                    # 直接使用全局索引記錄
                    for item_to_remove in items_to_remove:
                        global_idx = item_to_remove['global_idx']
                        
                        if global_idx not in filtered_indices:
                            filtered_indices.add(global_idx)
                            
                            # 記錄詳細資訊（只記一次）
                            if len(filtered_details) < 1000:  # 限制詳細資訊數量，避免記憶體爆炸
                                item = all_raw_data[global_idx]
                                filtered_details.append({
                                    "用戶名": item['user'],
                                    "留言內容": item['text'][:30] + "...",
                                    "過濾原因": "相似留言（組內）",
                                    "相似度": f"{cosine_similarities[r, c]:.2f}",
                                    "代表留言": text_to_keep[:30] + "...",
                                    "影片網址": item['url'],
                                    "分組": group_key
                                })
                
                # 釋放記憶體
                del cosine_similarities
            
            # 釋放組內 TF-IDF 矩陣
            del group_tfidf_matrix
            if processed_groups % 50 == 0:
                gc.collect()
        
        # 3. 轉換結果
        result_set = set()
        for idx in filtered_indices:
            item = all_raw_data[idx]
            result_set.add((item['url'], item['idx']))
        
        logger.info(f"TF-IDF 檢測完成（按組比對）：共標記 {len(result_set)} 條，處理了 {processed_groups} 個組")
        
        # 🔥 記憶體優化：顯式釋放記憶體
        gc.collect()
        
        return result_set, filtered_details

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
        # 🔥 優化：傳入 video_to_legislator，讓函數按立委分組比對，加速 10~50 倍
        similar_comments_to_filter, similar_comments_details = self._detect_similar_comments(
            youtube_data, 
            similarity_threshold=0.85,
            video_to_legislator=video_to_legislator
        )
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

    def _build_reply_graph_from_mongodb(
        self,
        digraph: nx.DiGraph,
        node_sentiments: Dict[str, str],
        user_comment_stats: Dict[str, Dict[str, Any]],
        video_to_legislator: Dict[str, str],
        allowed_users: Optional[Set[str]] = None,
        node_sentiments_override: Optional[Dict[str, str]] = None,
    ) -> None:
        """
        從 MongoDB comments_history 建立回復圖（有向圖）
        
        Args:
            digraph: 有向圖對象（會修改）
            node_sentiments: 情感標籤字典（會修改）
            user_comment_stats: 用戶統計字典（會修改）
            video_to_legislator: 影片到立委的映射（用於過濾）
            allowed_users: 若提供，僅加入此集合內的用戶作為節點與邊的端點
            node_sentiments_override: 若提供（通常來自 0215），優先使用此情感，不從 MongoDB 取
        """
        if self.db is None:
            return
        
        coll = self.db["crawler_data"]
        use_allowed = allowed_users is not None and len(allowed_users) > 0
        use_override = node_sentiments_override is not None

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
                if use_allowed and current_user not in allowed_users:
                    continue

                # 載入情感標籤：優先使用 0215 覆寫
                if use_override and current_user in node_sentiments_override:
                    sentiment = node_sentiments_override[current_user]
                else:
                    sentiment = doc.get("情感標籤", "").strip().upper()
                    if sentiment not in ["POSITIVE", "NEGATIVE", "NEUTRAL"]:
                        sentiment = self._get_user_sentiment(user_name) or "未知"
                node_sentiments[current_user] = sentiment

                if not digraph.has_node(current_user):
                    digraph.add_node(current_user)
                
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
                                    if use_allowed and parent_user not in allowed_users:
                                        continue
                                    if parent_user not in node_sentiments:
                                        if use_override and parent_user in node_sentiments_override:
                                            node_sentiments[parent_user] = node_sentiments_override[parent_user]
                                        else:
                                            node_sentiments[parent_user] = self._get_user_sentiment(parent_user_name) or "未知"
                                    if not digraph.has_node(parent_user):
                                        digraph.add_node(parent_user)
                                    if i == 0:
                                        if digraph.has_edge(current_user, parent_user):
                                            digraph[current_user][parent_user]["weight"] += 1
                                        else:
                                            digraph.add_edge(current_user, parent_user, weight=1)
                                        user_comment_stats[current_user]["comment_targets"].add(parent_user)
                                        user_comment_stats[current_user]["comment_count"] += 1
                                        user_comment_stats[current_user]["valid_comment_count"] += 1

    def _build_reply_graph_mongodb_only(
        self,
        legislators: Set[str],
        allowed_users: Set[str],
        node_sentiments_from_0215: Dict[str, str],
    ) -> Tuple[nx.Graph, Dict[str, str], Dict[str, Dict[str, Any]]]:
        """
        僅從 MongoDB 建立回覆圖，節點與邊限於 allowed_users（來自 0215）。
        情感標籤使用 0215 的 node_sentiments_from_0215。
        """
        from collections import defaultdict
        digraph = nx.DiGraph()
        node_sentiments: Dict[str, str] = {}
        user_comment_stats: Dict[str, Dict[str, Any]] = defaultdict(
            lambda: {"comment_targets": set(), "comment_count": 0, "valid_comment_count": 0}
        )
        video_to_legislator = {f"_{l}": l for l in legislators} if legislators else {}
        self._build_reply_graph_from_mongodb(
            digraph, node_sentiments, user_comment_stats, video_to_legislator,
            allowed_users=allowed_users,
            node_sentiments_override=node_sentiments_from_0215,
        )
        graph = nx.Graph()
        for u, v, data in digraph.edges(data=True):
            weight = data.get("weight", 1)
            if graph.has_edge(u, v):
                graph[u][v]["weight"] += weight
            else:
                graph.add_edge(u, v, weight=weight)
        graph.add_nodes_from(digraph.nodes())
        for user, stats in user_comment_stats.items():
            stats["comment_targets"] = list(stats["comment_targets"])
        logger.info(f"MongoDB 回覆圖（0215 用戶篩選）：{graph.number_of_nodes()} 節點，{graph.number_of_edges()} 邊")
        return graph, node_sentiments, dict(user_comment_stats)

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

    def _build_reply_graph(
        self,
        youtube_data: List[Dict[str, Any]],
        video_to_legislator: Dict[str, str],
    ) -> Tuple[nx.Graph, Dict[str, str], Dict[str, Dict[str, Any]]]:
        """
        建立回覆網路（Reply Network）- 主要分析用
        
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
           - 先建立有向圖記錄回覆關係（A → B：用戶 A 回覆用戶 B）
           - 轉換為無向圖：A_ij = A_ji = (A→B 的次數 + B→A 的次數)
           - 權重 = 回覆次數（不管在哪個影片）
        
        3. 意義：
           - 僅保留真實的用戶間回覆關係
           - 用於計算 Modularity（符合理論假設）
        """
        from collections import defaultdict
        
        # 先建立有向圖（DiGraph）來記錄回覆關係
        digraph = nx.DiGraph()
        # 儲存每個用戶節點的情感標籤
        node_sentiments: Dict[str, str] = {}
        # 儲存每個用戶的留言統計
        user_comment_stats: Dict[str, Dict[str, Any]] = defaultdict(lambda: {
            "comment_targets": set(),
            "comment_count": 0,
            "valid_comment_count": 0
        })

        # 🔥 優先從 MongoDB 讀取 comments_history
        if self.db is not None:
            self._build_reply_graph_from_mongodb(digraph, node_sentiments, user_comment_stats, video_to_legislator)
        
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
                if not digraph.has_node(main_user):
                    digraph.add_node(main_user)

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
                    if not digraph.has_node(reply_user):
                        digraph.add_node(reply_user)
                    
                    # 建立回覆邊（有向：user → user）
                    # 如果 parent_user 存在，回復 parent_user；否則回復主留言者
                    target_user = parent_user if parent_user else main_user
                    
                    if reply_user != target_user:
                        # 如果邊已存在，權重加 1；否則建立新邊，權重為 1
                        if digraph.has_edge(reply_user, target_user):
                            digraph[reply_user][target_user]["weight"] += 1
                        else:
                            digraph.add_edge(reply_user, target_user, weight=1)

                        # 統計回覆對象和次數
                        user_comment_stats[reply_user]["comment_targets"].add(target_user)
                        user_comment_stats[reply_user]["comment_count"] += 1
                        user_comment_stats[reply_user]["valid_comment_count"] += 1
                
                self._process_nested_replies(replies, process_reply_for_reply_graph)

        # 將有向圖轉換為無向圖（用於 Modularity 計算）
        # A_ij = A_ji = (A→B 的次數 + B→A 的次數)
        graph = nx.Graph()
        for u, v, data in digraph.edges(data=True):
            weight = data.get('weight', 1)
            if graph.has_edge(u, v):
                graph[u][v]['weight'] += weight
            else:
                graph.add_edge(u, v, weight=weight)
        
        # 添加所有節點（確保孤立節點也被包含）
        graph.add_nodes_from(digraph.nodes())

        # 將 set 轉換為 list（用於 JSON 序列化）
        for user, stats in user_comment_stats.items():
            stats["comment_targets"] = list(stats["comment_targets"])
        
        logger.info(f"建立回覆圖：{graph.number_of_nodes()} 個用戶節點，"
                    f"{graph.number_of_edges()} 條回覆邊（無向圖，權重 = 回覆次數總和）")
        
        return graph, node_sentiments, dict(user_comment_stats)

    # 注意：Eigenvector 計算已移至 yt_eigenvector.py
    # 此模組專注於 Modularity（Q 值）計算
    
    @staticmethod
    def _compute_internal_fragmentation_q(
        graph: nx.Graph,
        min_nodes: int = 3  # 🔥 降到 3，保留更多互動結構
    ) -> Tuple[float, List[set], int]:
        """
        計算「內部碎片化 Q 值」（使用 Louvain 演算法，過濾極小群體）
        
        🔥 關鍵修正：確保社群名單與圖節點完全匹配，避免 "not a valid partition" 錯誤
        
        參數：
        - graph: NetworkX 無向圖（只包含單一立場的用戶）
        - min_nodes: 最小節點數閾值（過濾極小群體，建議從 3 開始，排除兩人對即可）
        
        返回值：
        - (Q 值, 社群列表, 使用的節點數)
        """
        if graph.number_of_nodes() == 0 or graph.number_of_edges() == 0:
            return 0.0, [], 0
        
        # 1. 取得連通分量，過濾掉太小的群體（路人）
        components = [c for c in nx.connected_components(graph) if len(c) >= min_nodes]
        if not components:
            return 0.0, [], 0
        
        # 2. 🔥 關鍵：建立一個「只包含這些符合條件節點」的子圖
        # 這樣 Louvain 算出來的社群才會剛好等於圖中的總節點數
        meaningful_nodes = set().union(*components)
        G_filtered = graph.subgraph(meaningful_nodes).copy()
        
        if G_filtered.number_of_edges() == 0:
            return 0.0, [], 0
            
        try:
            # 3. 在這個子圖上跑 Louvain
            if hasattr(nx.community, 'louvain_communities'):
                communities_list = list(nx.community.louvain_communities(G_filtered, weight='weight', seed=42))
            else:
                communities_list = list(nx.community.greedy_modularity_communities(G_filtered, weight='weight'))
            
            # 4. 驗證分區是否完整
            if len(communities_list) < 2:
                # 只有 1 個社群，Q 是 0，這是正常的凝聚現象
                return 0.0, communities_list, G_filtered.number_of_nodes()
            
            # 5. 計算 Q 值
            modularity_value = nx.community.modularity(G_filtered, communities_list, weight='weight')
            return float(modularity_value), communities_list, G_filtered.number_of_nodes()
            
        except Exception as e:
            logger.error(f"❌ 內部分化 Q 值計算崩潰: {e}")
            import traceback
            logger.debug(traceback.format_exc())
            return 0.0, [], 0

    @staticmethod
    def _compute_modularity_by_sentiment(
        graph: nx.Graph,
        node_sentiments: Dict[str, str],
        sentiment_filter: Optional[str] = None
    ) -> Tuple[float, float, float, Dict[str, List[str]], Dict[str, int]]:
        """
        [重構版] 計算結構化 Modularity - 統一邏輯版本
        
        🔥 核心設計原則：
        1. 整體 Q 值（sentiment_filter=None）：使用標籤法，衡量「正反對立度」
        2. 正面/負面 Q 值（sentiment_filter="POSITIVE"/"NEGATIVE"）：使用 Louvain + 過濾，衡量「內部分化度」
        
        參數：
        - graph: NetworkX 無向圖（回覆圖，只有用戶節點，邊是回覆關係）
        - node_sentiments: 用戶節點 -> 情感標籤 的映射
        - sentiment_filter: 情感過濾（"POSITIVE" 只計算正面，"NEGATIVE" 只計算負面，None 計算總體）
        
        返回值：
        - (modularity 值, 矩陣密度, 按社群分組的節點列表, 邊分佈統計)
        
        研究意義：
        - 整體 Q（標籤法）：衡量該立委的討論中，支持者與反對者是否分離（對立程度）
          * Q 低（0.05-0.2）：大混戰，正反雙方頻繁交火
          * Q 高（0.3-0.6）：同溫層效應明顯，正反雙方各自聚集
        - 正面/負面 Q（Louvain）：衡量該立場用戶內部的組織化程度
          * Q 極高（>0.9）：通常是無效數據（網路不連通，形成很多 Dyads）
          * Q 適中（0.4-0.6）：有明確的核心領袖或討論群
          * Q 低（<0.3）：散兵游勇，各自為政
        """
        # 0. 基礎檢查
        if graph.number_of_nodes() == 0 or graph.number_of_edges() == 0:
            return 0.0, 0.0, 0.0, {}, {}

        # 1. 建立分析用的子圖
        if sentiment_filter:
            # 只保留特定立場的節點（資料篩選層）
            # 🔥 關鍵修正：使用正規化後的用戶名進行匹配
            filtered_nodes = set()
            for n in graph.nodes():
                # 確保節點名稱和 node_sentiments 的 key 格式一致
                sentiment = node_sentiments.get(n)
                if sentiment == sentiment_filter:
                    filtered_nodes.add(n)
            
            # 🔥 調試：檢查匹配情況
            if len(filtered_nodes) == 0:
                logger.warning(f"⚠️  {sentiment_filter} 過濾後沒有節點：圖中有 {graph.number_of_nodes()} 個節點，但 node_sentiments 中沒有匹配的 {sentiment_filter} 節點")
                # 輸出樣本節點名稱和標籤，幫助診斷
                sample_nodes = list(graph.nodes())[:10]
                sample_sentiments = {n: node_sentiments.get(n) for n in sample_nodes}
                logger.warning(f"    樣本節點（前10個）：{sample_nodes}")
                logger.warning(f"    樣本標籤：{sample_sentiments}")
                
                # 🔥 關鍵診斷：檢查 node_sentiments 中該立場的節點
                sentiment_counts = {}
                for s in node_sentiments.values():
                    sentiment_counts[s] = sentiment_counts.get(s, 0) + 1
                logger.warning(f"    node_sentiments 中的立場分佈：{sentiment_counts}")
                logger.warning(f"    圖中的節點總數：{graph.number_of_nodes()}, node_sentiments 總數：{len(node_sentiments)}")
                
                # 🔥 檢查是否有節點名稱格式不一致的問題
                graph_nodes_set = set(graph.nodes())
                sentiments_nodes_set = set(node_sentiments.keys())
                common_nodes = graph_nodes_set & sentiments_nodes_set
                logger.warning(f"    圖和 node_sentiments 的共同節點數：{len(common_nodes)}/{len(graph_nodes_set)}")
                if len(common_nodes) < len(graph_nodes_set) * 0.5:
                    logger.warning(f"    ⚠️  節點名稱匹配率低於 50%，可能存在格式不一致問題")
                    # 輸出不匹配的樣本
                    unmatched_graph = list(graph_nodes_set - sentiments_nodes_set)[:5]
                    unmatched_sentiments = list(sentiments_nodes_set - graph_nodes_set)[:5]
                    logger.warning(f"    圖中但不在 node_sentiments 的樣本：{unmatched_graph}")
                    logger.warning(f"    node_sentiments 中但不在圖中的樣本：{unmatched_sentiments}")
                
                return 0.0, 0.0, 0.0, {}, {}
            
            if len(filtered_nodes) < 2:
                logger.warning(f"⚠️  {sentiment_filter} 過濾後只有 {len(filtered_nodes)} 個節點，無法計算 Q 值（需要至少 2 個節點）")
                return 0.0, 0.0, 0.0, {}, {}
            
            G_analyze = graph.subgraph(filtered_nodes).copy()
            logger.debug(f"  {sentiment_filter} 過濾後：{len(filtered_nodes)} 個節點")
        else:
            # 分析全圖
            G_analyze = graph

        # 移除孤立點（這很重要，孤立點沒意義且會干擾計算）
        G_analyze = G_analyze.copy()
        G_analyze.remove_nodes_from(list(nx.isolates(G_analyze)))
        
        if G_analyze.number_of_nodes() == 0:
            return 0.0, 0.0, 0.0, {}, {}
        
        if G_analyze.number_of_edges() == 0:
            return 0.0, 0.0, 0.0, {}, {}

        try:
            # === 路徑 A：計算正面/負面內部分化 Q ===
            if sentiment_filter:
                # 🔥 關鍵：這裡的 node_sentiments key 必須與 graph nodes 完全匹配
                target_nodes = {n for n in G_analyze.nodes() if node_sentiments.get(n) == sentiment_filter}
                if len(target_nodes) < 2:
                    return 0.0, 0.0, 0.0, {}, {}
                
                G_sub = G_analyze.subgraph(target_nodes).copy()
                q, comms, n_used = YouTubeModularityAnalyzerFull._compute_internal_fragmentation_q(G_sub, min_nodes=3)
                
                # 計算最大社群佔比
                lcr = max([len(c) for c in comms]) / n_used if (comms and n_used > 0) else 0.0
                
                # 建立邊統計（用於回傳格式一致）
                total_w = sum(d.get('weight', 1) for u, v, d in G_sub.edges(data=True))
                total_edges = G_sub.number_of_edges()
                edge_stats = {
                    f"{sentiment_filter.lower()}_internal": total_w,
                    f"{sentiment_filter.lower()}_internal_count": total_edges,
                    "positive_internal": total_w if sentiment_filter == "POSITIVE" else 0,
                    "positive_internal_count": total_edges if sentiment_filter == "POSITIVE" else 0,
                    "negative_internal": total_w if sentiment_filter == "NEGATIVE" else 0,
                    "negative_internal_count": total_edges if sentiment_filter == "NEGATIVE" else 0,
                    "cross_community": 0,
                    "neutral_involved": 0,
                }
                
                # 計算 density
                n = G_sub.number_of_nodes()
                max_edges = n * (n - 1) / 2
                density = total_edges / max_edges if max_edges > 0 else 0.0
                
                # 🔥 直接返回，不要往下跑！
                logger.info(f"{sentiment_filter} 內部碎片化 Q 值計算：使用 {n_used} 個節點，偵測到 {len(comms)} 個社群，Q = {q:.6f}")
                return q, density, lcr, {}, edge_stats
            
            # === 路徑 B：計算整體對立 Q (標籤劃分法) ===
            nodes = set(G_analyze.nodes())
            pos_c = {n for n in nodes if node_sentiments.get(n) == "POSITIVE"}
            neg_c = {n for n in nodes if node_sentiments.get(n) == "NEGATIVE"}
            oth_c = nodes - pos_c - neg_c
            
            partition = [c for c in [pos_c, neg_c, oth_c] if len(c) > 0]
            if len(partition) < 2:
                return 0.0, 0.0, 1.0, {}, {}
            
            q_val = nx.community.modularity(G_analyze, partition, weight='weight')
            lcr = max([len(c) for c in partition]) / len(nodes) if nodes else 0.0

            # 統計邊分佈
            edge_stats = {"positive_internal": 0, "negative_internal": 0, "cross_community": 0, "neutral_involved": 0}
            for u, v, data in G_analyze.edges(data=True):
                weight = data.get('weight', 1)
                u_sent = node_sentiments.get(u)
                v_sent = node_sentiments.get(v)
                
                if u_sent == "POSITIVE" and v_sent == "POSITIVE":
                    edge_stats["positive_internal"] += weight
                elif u_sent == "NEGATIVE" and v_sent == "NEGATIVE":
                    edge_stats["negative_internal"] += weight
                elif u_sent == "NEUTRAL" or v_sent == "NEUTRAL":
                    edge_stats["neutral_involved"] += weight
                elif u_sent and v_sent and u_sent != v_sent:
                    edge_stats["cross_community"] += weight
                else:
                    edge_stats["neutral_involved"] += weight
            
            # 計算 density
            n = G_analyze.number_of_nodes()
            max_edges = n * (n - 1) / 2
            density = G_analyze.number_of_edges() / max_edges if max_edges > 0 else 0.0
            
            logger.info(f"正反對立 Q 值計算：節點數={n}, 邊數={G_analyze.number_of_edges()}, Q={q_val:.6f}")

            return float(q_val), density, float(lcr), {}, edge_stats

        except Exception as e:
            logger.warning(f"Modularity 計算異常: {e}")
            import traceback
            logger.debug(traceback.format_exc())
            return 0.0, 0.0, 0.0, {}, {}

    def _analyze_all_legislators_0215_mode(
        self,
        targets: Optional[List[str]] = None,
        target_type: str = "legislator",
    ) -> Optional[Dict[str, Any]]:
        """
        0215 模式：從 backend/labeled/yt 載入用戶與情感，
        僅以此用戶集與 MongoDB comments_history 比對建回覆圖。
        """
        logger.info("使用 0215 資料源：backend/labeled/yt")
        user_sentiments, user_attributes, legislators = self._load_0215_yt_data(targets)
        if not user_sentiments or not self._allowed_users:
            logger.warning("0215 無用戶資料，無法分析")
            return None

        self.user_sentiments = user_sentiments
        self.connect()
        logger.info("從 MongoDB 建立回覆圖（僅 0215 用戶）...")
        reply_graph, node_sentiments_reply, user_comment_stats = self._build_reply_graph_mongodb_only(
            legislators, self._allowed_users, user_sentiments
        )
        if reply_graph.number_of_nodes() == 0 or reply_graph.number_of_edges() == 0:
            logger.warning("MongoDB 回覆圖無邊，無法計算 Q 值")
            return None

        modularity_value, matrix_density, _, communities, edge_distribution = self._compute_modularity_by_sentiment(
            reply_graph, node_sentiments_reply
        )
        logger.info(f"0215 模式 Q 值 = {modularity_value:.6f}")

        cocomment_graph = nx.Graph()
        cocomment_graph.add_nodes_from(reply_graph.nodes())
        for ua in user_attributes.values():
            ua["legislators"] = list(ua["legislators"]) if isinstance(ua.get("legislators"), set) else ua.get("legislators", [])

        return {
            "modularity": modularity_value,
            "modularity_no_filter": modularity_value,
            "num_nodes": reply_graph.number_of_nodes(),
            "num_edges": reply_graph.number_of_edges(),
            "total_weight_m": sum(d.get("weight", 1) for _, _, d in reply_graph.edges(data=True)),
            "matrix_density": matrix_density,
            "matrix_density_no_filter": matrix_density,
            "communities": communities,
            "communities_no_filter": communities,
            "edge_distribution": edge_distribution,
            "edge_distribution_no_filter": edge_distribution,
            "user_attributes": user_attributes,
            "node_sentiments": node_sentiments_reply,
            "node_sentiments_no_filter": node_sentiments_reply,
            "user_comment_stats": user_comment_stats,
            "cocomment_graph": cocomment_graph,
            "reply_graph": reply_graph,
            "reply_graph_no_filter": reply_graph,
            "spam_stats": {
                "total_comments": 0, "valid_comments": 0, "total_replies": 0, "valid_replies": 0,
                "total_users": len(self._allowed_users), "valid_users": len(self._allowed_users),
                "filtered_users": 0, "filtered_similar_comments": 0,
            },
        }

    def analyze_all_legislators_combined(
        self,
        targets: Optional[List[str]] = None,
        target_type: str = "legislator",
    ) -> Optional[Dict[str, Any]]:
        """
        全立委總網路分析：整合所有立委的資料 + 「大罷免」事件，建立一張大網路
        
        參數：
        - targets: 目標立委名稱列表
        - target_type: 目標類型
        
        返回：
        - 包含全網路分析結果的字典
        """
        logger.info("="*60)
        logger.info("開始全立委總網路分析（包含「大罷免」事件）...")
        logger.info("="*60)

        if self.use_0215_yt_data:
            return self._analyze_all_legislators_0215_mode(targets, target_type)

        # 1. 自動包含「大罷免」事件
        include_events = ["大罷免"]
        self._load_user_sentiments(targets, include_events)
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
        
        # 4. 先建立未過濾的回覆圖（用於計算過濾前的 Q 值）
        logger.info("建立未過濾的回覆圖（用於計算過濾前的 Q 值）...")
        reply_graph_no_filter, node_sentiments_no_filter, user_comment_stats_no_filter = self._build_reply_graph(
            all_data, video_to_legislator
        )
        logger.info(f"未過濾回覆圖建圖完成 - {reply_graph_no_filter.number_of_nodes()} 個用戶節點，{reply_graph_no_filter.number_of_edges()} 條回覆邊")
        
        # 計算未過濾的總 Q 值
        logger.info("計算未過濾網路的總 Q 值...")
        modularity_no_filter, matrix_density_no_filter, _, communities_no_filter, edge_distribution_no_filter = self._compute_modularity_by_sentiment(
            reply_graph_no_filter, node_sentiments_no_filter
        )
        logger.info(f"未過濾網路總 Q 值 = {modularity_no_filter:.6f}")
        
        # 5. 過濾資料（使用與單立委分析相同的過濾邏輯）
        logger.info("開始過濾機器人和相似留言...")
        filtered_videos, spam_stats = self._detect_and_filter_spam(all_data, video_to_legislator)
        
        logger.info(f"過濾前總留言數={spam_stats['total_comments']}, "
                   f"過濾後有效留言數={spam_stats['valid_comments']}, "
                   f"過濾用戶數={spam_stats['filtered_users']}, "
                   f"過濾相似留言數={spam_stats.get('filtered_similar_comments', 0)}")
        
        if not filtered_videos:
            logger.warning("過濾後沒有資料")
            return None
        
        # 6. 建立 User-Video 二分圖（整合所有立委，過濾後）
        logger.info("建立整合所有立委的 User-Video 二分圖（過濾後）...")
        bipartite_graph, node_sentiments, user_nodes, video_nodes = self._build_bipartite_graph(
            filtered_videos, video_to_legislator
        )
        
        if len(user_nodes) == 0:
            logger.warning("整合網路中沒有用戶節點")
            return None
        
        logger.info(f"整合二分圖建圖完成 - {len(user_nodes)} 個用戶節點，{len(video_nodes)} 個影片節點，{bipartite_graph.number_of_edges()} 條邊")
        
        # 6. 從二分圖投影生成共現圖（整合所有立委）- 可選，僅作為對照
        # 🔥 效能優化：如果研究核心是回覆網路，可以註解掉這一步以節省時間和記憶體
        # weighted_projected_graph 在大規模資料下會非常耗時且吃記憶體（會產生 1.8 億條邊）
        # ⚠️ 強烈建議直接跳過，或者只對小圖做
        logger.info("跳過共現圖投影（因為會產生 1.8 億條邊，導致效能低落且非本次分析重點）...")
        # cocomment_graph = self._build_cocomment_graph_from_bipartite(bipartite_graph, user_nodes, node_sentiments)
        # 為了讓後面程式不壞掉，手動把節點加進去，但不加邊
        cocomment_graph = nx.Graph()
        cocomment_graph.add_nodes_from(user_nodes)
        logger.info(f"整合共現圖建圖完成（空圖，僅節點）- {cocomment_graph.number_of_nodes()} 個用戶節點，{cocomment_graph.number_of_edges()} 條共現邊（已跳過投影）")
        
        # 7. 建立回覆網路（整合所有立委，過濾後）- 主要分析用
        logger.info("建立整合回覆網路（過濾後）...")
        reply_graph, node_sentiments_reply, user_comment_stats = self._build_reply_graph(filtered_videos, video_to_legislator)
        logger.info(f"整合回覆圖建圖完成 - {reply_graph.number_of_nodes()} 個用戶節點，{reply_graph.number_of_edges()} 條回覆邊")
        
        # 8. 計算總 Q 值（基於回覆圖，過濾後）
        # 🔥 關鍵修正：使用回覆圖而非共現圖，以反映真實的用戶間互動關係
        logger.info("計算整合網路的總 Q 值（基於回覆關係，過濾後）...")
        modularity_value, matrix_density, _, communities, edge_distribution = self._compute_modularity_by_sentiment(
            reply_graph, node_sentiments_reply
        )
        logger.info(f"整合網路總 Q 值（回覆圖，過濾後） = {modularity_value:.6f}")
        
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
        # 🔥 關鍵修正：統計資訊基於回覆圖（主要分析用），共現圖保留作為對照
        result = {
            "modularity": modularity_value,  # 過濾後的 Q 值
            "modularity_no_filter": modularity_no_filter,  # 過濾前的 Q 值
            "num_nodes": reply_graph.number_of_nodes(),  # 基於回覆圖（過濾後）
            "num_edges": reply_graph.number_of_edges(),  # 基於回覆圖（過濾後）
            "total_weight_m": sum(data.get('weight', 1) for _, _, data in reply_graph.edges(data=True)),  # 基於回覆圖（過濾後）
            "matrix_density": matrix_density,  # 過濾後的矩陣密度
            "matrix_density_no_filter": matrix_density_no_filter,  # 過濾前的矩陣密度
            "communities": communities,  # 過濾後的社群分佈
            "communities_no_filter": communities_no_filter,  # 過濾前的社群分佈
            "edge_distribution": edge_distribution,  # 過濾後的邊分佈
            "edge_distribution_no_filter": edge_distribution_no_filter,  # 過濾前的邊分佈
            "user_attributes": user_attributes,  # {用戶名: {"legislators": List[str], "sentiment": str}}
            "node_sentiments": node_sentiments_reply,  # 使用回覆圖的情感標籤（過濾後）
            "node_sentiments_no_filter": node_sentiments_no_filter,  # 過濾前的情感標籤
            "user_comment_stats": user_comment_stats,  # 用戶留言統計（過濾後）
            "cocomment_graph": cocomment_graph,  # 保留圖結構，供對照使用
            "reply_graph": reply_graph,  # 保留圖結構，主要分析用（過濾後）
            "reply_graph_no_filter": reply_graph_no_filter,  # 保留圖結構，用於計算過濾前的 Q 值
            "spam_stats": spam_stats,
        }
        
        logger.info("✅ 全立委總網路分析完成")
        return result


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
    parser.add_argument("--no-0215", action="store_true", help="不使用 0215 資料源（預設：使用 backend/labeled/yt）")
    return parser.parse_args()


def calculate_concentration(user_comment_counts: List[int], target_ratio: float = 0.5) -> Tuple[int, float]:
    """
    計算需要多少前幾名用戶才能達到總聲量的 X%
    
    參數：
    - user_comment_counts: 用戶留言數列表
    - target_ratio: 目標比例（例如 0.5 表示 50%）
    
    返回：
    - (達成目標所需人數, 佔總人數比例)
    """
    if not user_comment_counts:
        return 0, 0.0
    
    # 由大到小排序留言數
    sorted_counts = sorted(user_comment_counts, reverse=True)
    total_comments = sum(sorted_counts)
    target_val = total_comments * target_ratio
    
    current_sum = 0
    user_count = 0
    for count in sorted_counts:
        current_sum += count
        user_count += 1
        if current_sum >= target_val:
            break
    
    # 回傳：(達成目標所需人數, 佔總人數比例)
    user_ratio = user_count / len(user_comment_counts) if user_comment_counts else 0.0
    return user_count, user_ratio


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
    user_comment_stats = all_network_result.get("user_comment_stats", {})
    # 🔥 關鍵修正：使用回覆圖而非共現圖，以反映真實的用戶間互動關係
    reply_graph = all_network_result.get("reply_graph")
    
    if not reply_graph:
        logger.warning("全網路結果中沒有回覆圖，無法提取立委統計")
        return []
    
    # 按立委分組用戶（排除「大罷免」事件，只保留立委專屬的用戶）
    # 🔥 關鍵：確保 user_attributes 中的用戶名與 reply_graph 中的節點名稱格式一致
    legislator_users = defaultdict(set)
    for user, attrs in user_attributes.items():
        legislators = attrs.get("legislators", [])
        # 過濾掉「大罷免」事件，只保留立委名稱
        legislators_only = [l for l in legislators if l != "大罷免"]
        for legislator in legislators_only:
            # 🔥 關鍵：user 必須與 reply_graph 中的節點名稱完全一致（包括是否有 @）
            # user_attributes 中的 user 已經通過 _normalize_username 正規化，應該與圖中的節點名稱一致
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
        # 🔥 關鍵修正：使用回覆圖的子圖，以反映真實的用戶間互動關係
        try:
            # 🔥 關鍵診斷：檢查 users 中的節點是否在 reply_graph 中
            users_in_graph = [u for u in users if u in reply_graph.nodes()]
            if len(users_in_graph) != len(users):
                missing = len(users) - len(users_in_graph)
                logger.warning(f"⚠️  {legislator}: {missing} 個用戶不在 reply_graph 中（總數：{len(users)}，在圖中：{len(users_in_graph)}）")
                # 輸出樣本幫助診斷
                missing_users = [u for u in users if u not in reply_graph.nodes()][:5]
                graph_nodes_sample = list(reply_graph.nodes())[:5]
                logger.warning(f"    不在圖中的用戶樣本：{missing_users}")
                logger.warning(f"    圖中節點樣本：{graph_nodes_sample}")
            
            # 🔥 關鍵診斷：檢查全圖的邊數和節點名稱格式
            logger.info(f"  {legislator}: 全圖邊數={reply_graph.number_of_edges():,}, 節點數={reply_graph.number_of_nodes():,}")
            
            # 🔥 關鍵診斷：檢查節點名稱格式是否一致（約在 Line 2025 附近）
            logger.info(f"DEBUG: 圖中節點樣本: {list(reply_graph.nodes())[:5]}")
            logger.info(f"DEBUG: 標籤字典樣本: {list(node_sentiments.keys())[:5]}")
            
            if len(users_in_graph) < len(users):
                logger.warning(f"⚠️  {legislator}: {len(users) - len(users_in_graph)} 個用戶不在 reply_graph 中")
                # 輸出樣本幫助診斷
                missing_users = [u for u in users if u not in reply_graph.nodes()][:5]
                graph_nodes_sample = list(reply_graph.nodes())[:5]
                logger.warning(f"    不在圖中的用戶樣本：{missing_users}")
                logger.warning(f"    圖中節點樣本：{graph_nodes_sample}")
                # 🔥 關鍵：檢查是否有 @ 符號不一致的問題
                missing_with_at = [u for u in missing_users if not u.startswith('@')]
                graph_with_at = [n for n in graph_nodes_sample if n.startswith('@')]
                if missing_with_at and graph_with_at:
                    logger.warning(f"    ⚠️  發現 @ 符號不一致：users 中有些沒有 @，但圖中的節點有 @")
                    logger.warning(f"    建議：確保 _normalize_username 在所有地方都保留 @ 符號")
            
            # 只使用在圖中的用戶建立子圖
            subgraph = reply_graph.subgraph(users_in_graph).copy()
            
            # 🔥 關鍵診斷：檢查子圖的邊數
            logger.info(f"  {legislator}: 子圖邊數={subgraph.number_of_edges():,}, 節點數={subgraph.number_of_nodes():,}")
            
            if subgraph.number_of_edges() == 0 and subgraph.number_of_nodes() > 0:
                logger.warning(f"⚠️  {legislator}: 子圖有 {subgraph.number_of_nodes()} 個節點，但沒有邊！")
                logger.warning(f"    這表示該立委的用戶之間沒有互相回覆，或者用戶名格式不一致")
                # 檢查是否有邊的兩端都在 users 中
                edges_in_subgraph = 0
                for u, v in reply_graph.edges():
                    if u in users_in_graph and v in users_in_graph:
                        edges_in_subgraph += 1
                logger.warning(f"    手動檢查：應該有 {edges_in_subgraph} 條邊的兩端都在 users 中")
                if edges_in_subgraph > 0:
                    logger.warning(f"    ⚠️  發現 {edges_in_subgraph} 條邊應該在子圖中，但實際為 0")
                    logger.warning(f"    這表示節點名稱格式不一致，導致 subgraph() 無法找到邊")
            
            # 計算該子圖的 Q 值
            # 🔥 關鍵修正：確保用戶名格式一致
            subgraph_sentiments = {}
            missing_sentiments = []
            for u in users:
                # 🔥 關鍵修正：直接使用用戶名匹配，因為 users 集合中的用戶名已經與圖中的節點名稱一致
                # 如果匹配失敗，嘗試正規化（去除前後空白）
                sentiment = node_sentiments.get(u)
                if not sentiment:
                    # 嘗試正規化後的用戶名
                    normalized_u = u.strip() if isinstance(u, str) else u
                    sentiment = node_sentiments.get(normalized_u)
                
                if sentiment:
                    subgraph_sentiments[u] = sentiment
                else:
                    missing_sentiments.append(u)
            
            # 🔥 調試：如果有很多用戶沒有標籤，輸出警告
            if len(missing_sentiments) > len(users) * 0.5:  # 如果超過 50% 的用戶沒有標籤
                logger.warning(f"⚠️  {legislator} 有 {len(missing_sentiments)}/{len(users)} 個用戶沒有情感標籤（{len(missing_sentiments)/len(users)*100:.1f}%）")
                logger.warning(f"    樣本缺失用戶：{missing_sentiments[:5]}")
                logger.warning(f"    樣本節點名稱：{list(users)[:5]}")
                logger.warning(f"    樣本 node_sentiments keys：{list(node_sentiments.keys())[:5]}")
            
            if not subgraph_sentiments:
                logger.warning(f"⚠️  {legislator} 沒有有效的情感標籤，跳過")
                continue
            
            # 計算總體 Q 值
            modularity, _, largest_community_ratio, communities, edge_distribution = YouTubeModularityAnalyzerFull._compute_modularity_by_sentiment(
                subgraph, 
                subgraph_sentiments,
                sentiment_filter=None
            )
            
            # 計算正面（反對罷免）Q 值
            # 🔥 調試：檢查正面用戶的圖結構
            positive_users = [u for u in users if subgraph_sentiments.get(u) == "POSITIVE"]
            
            # 🔥 關鍵修正：確保 positive_users 中的用戶都在 subgraph 中
            positive_users_in_graph = [u for u in positive_users if u in subgraph.nodes()]
            if len(positive_users_in_graph) != len(positive_users):
                missing = len(positive_users) - len(positive_users_in_graph)
                logger.warning(f"⚠️  {legislator} 正面用戶：{missing} 個用戶不在 subgraph 中（總數：{len(positive_users)}，在圖中：{len(positive_users_in_graph)}）")
                positive_users = positive_users_in_graph
            
            if len(positive_users) == 0:
                logger.warning(f"⚠️  {legislator} 沒有正面用戶在圖中，正面 Q 值 = 0")
                modularity_positive = 0.0
                largest_community_ratio_positive = 0.0
                edge_stats_positive = {"positive_internal": 0, "positive_internal_count": 0, "negative_internal": 0, "negative_internal_count": 0, "cross_community": 0, "neutral_involved": 0}
            else:
                positive_subgraph = subgraph.subgraph(positive_users).copy()
                positive_subgraph.remove_nodes_from(list(nx.isolates(positive_subgraph)))
                logger.info(f"  {legislator} 正面用戶：{len(positive_users)} 人，有邊的節點：{positive_subgraph.number_of_nodes()} 人，邊數：{positive_subgraph.number_of_edges()}")
                
                modularity_positive, _, largest_community_ratio_positive, _, edge_stats_positive = YouTubeModularityAnalyzerFull._compute_modularity_by_sentiment(
                subgraph, 
                subgraph_sentiments,
                sentiment_filter="POSITIVE"
            )
            
            # 計算負面（支持罷免）Q 值
            # 🔥 調試：檢查負面用戶的圖結構
            negative_users = [u for u in users if subgraph_sentiments.get(u) == "NEGATIVE"]
            
            # 🔥 關鍵修正：確保 negative_users 中的用戶都在 subgraph 中
            negative_users_in_graph = [u for u in negative_users if u in subgraph.nodes()]
            if len(negative_users_in_graph) != len(negative_users):
                missing = len(negative_users) - len(negative_users_in_graph)
                logger.warning(f"⚠️  {legislator} 負面用戶：{missing} 個用戶不在 subgraph 中（總數：{len(negative_users)}，在圖中：{len(negative_users_in_graph)}）")
                negative_users = negative_users_in_graph
            
            if len(negative_users) == 0:
                logger.warning(f"⚠️  {legislator} 沒有負面用戶在圖中，負面 Q 值 = 0")
                modularity_negative = 0.0
                largest_community_ratio_negative = 0.0
                edge_stats_negative = {"positive_internal": 0, "positive_internal_count": 0, "negative_internal": 0, "negative_internal_count": 0, "cross_community": 0, "neutral_involved": 0}
            else:
                negative_subgraph = subgraph.subgraph(negative_users).copy()
                negative_subgraph.remove_nodes_from(list(nx.isolates(negative_subgraph)))
                logger.info(f"  {legislator} 負面用戶：{len(negative_users)} 人，有邊的節點：{negative_subgraph.number_of_nodes()} 人，邊數：{negative_subgraph.number_of_edges()}")
                
                modularity_negative, _, largest_community_ratio_negative, _, edge_stats_negative = YouTubeModularityAnalyzerFull._compute_modularity_by_sentiment(
                subgraph, 
                subgraph_sentiments,
                sentiment_filter="NEGATIVE"
            )
            
            # 🔥 調試：如果 Q 值為 0，輸出詳細資訊
            if modularity_positive == 0.0 and len(positive_users) > 0:
                logger.warning(f"⚠️  {legislator} 正面 Q 值為 0：正面用戶 {len(positive_users)} 人，有邊的節點 {positive_subgraph.number_of_nodes()} 人，邊數 {positive_subgraph.number_of_edges()}")
                if positive_subgraph.number_of_edges() > 0:
                    # 檢查連通分量
                    components = list(nx.connected_components(positive_subgraph))
                    component_sizes = [len(c) for c in components]
                    logger.warning(f"    連通分量：{len(components)} 個，大小：{component_sizes[:10]}（只顯示前10個）")
                    large_components = [c for c in components if len(c) >= 5]
                    logger.warning(f"    >= 5 人的連通分量：{len(large_components)} 個")
            
            if modularity_negative == 0.0 and len(negative_users) > 0:
                logger.warning(f"⚠️  {legislator} 負面 Q 值為 0：負面用戶 {len(negative_users)} 人，有邊的節點 {negative_subgraph.number_of_nodes()} 人，邊數 {negative_subgraph.number_of_edges()}")
                if negative_subgraph.number_of_edges() > 0:
                    # 檢查連通分量
                    components = list(nx.connected_components(negative_subgraph))
                    component_sizes = [len(c) for c in components]
                    logger.warning(f"    連通分量：{len(components)} 個，大小：{component_sizes[:10]}（只顯示前10個）")
                    large_components = [c for c in components if len(c) >= 5]
                    logger.warning(f"    >= 5 人的連通分量：{len(large_components)} 個")
            
            # 統計
            # 🔥 關鍵修正：直接從 subgraph_sentiments 統計，而不是從 communities_output
            # 因為 communities_output 只包含通過過濾條件的社群，可能遺漏很多用戶
            num_positive = sum(1 for u in users if subgraph_sentiments.get(u) == "POSITIVE")
            num_negative = sum(1 for u in users if subgraph_sentiments.get(u) == "NEGATIVE")
            num_neutral = sum(1 for u in users if subgraph_sentiments.get(u) == "NEUTRAL")
            num_unknown = sum(1 for u in users if subgraph_sentiments.get(u) not in ["POSITIVE", "NEGATIVE", "NEUTRAL"])
            total_users = len(users)
            
            # 🔥 調試資訊：檢查統計是否正確
            if total_users > 0 and num_positive == 0 and num_negative == 0:
                logger.warning(f"⚠️  {legislator}: 總用戶數={total_users}, POSITIVE={num_positive}, NEGATIVE={num_negative}, NEUTRAL={num_neutral}, 未知={num_unknown}")
                logger.warning(f"   subgraph_sentiments 樣本（前5個）: {dict(list(subgraph_sentiments.items())[:5])}")
                logger.warning(f"   node_sentiments 總數: {len(node_sentiments)}, 樣本（前5個）: {dict(list(node_sentiments.items())[:5])}")
                logger.warning(f"   users 總數: {len(users)}, 樣本（前5個）: {list(users)[:5]}")
            
            # 計算 50% 聲量集中度（使用過濾後的 valid_comment_count）
            # 取得該立委子圖中每個用戶的留言數
            sub_user_comment_counts = []
            for user in users:
                if user in user_comment_stats:
                    valid_count = user_comment_stats[user].get("valid_comment_count", 0)
                    if valid_count > 0:
                        sub_user_comment_counts.append(valid_count)
            
            # 計算 50% 聲量集中度
            top_user_count_50, top_user_ratio_50 = calculate_concentration(sub_user_comment_counts, 0.5)
            
            # 計算過濾前的 Q 值（從未過濾的圖中提取）
            reply_graph_no_filter = all_network_result.get("reply_graph_no_filter")
            node_sentiments_no_filter = all_network_result.get("node_sentiments_no_filter", {})
            
            modularity_no_filter = 0.0
            modularity_positive_no_filter = 0.0
            modularity_negative_no_filter = 0.0
            
            if reply_graph_no_filter:
                try:
                    # 從未過濾的圖中提取子圖
                    subgraph_no_filter = reply_graph_no_filter.subgraph(users).copy()
                    subgraph_sentiments_no_filter = {u: node_sentiments_no_filter[u] for u in users if u in node_sentiments_no_filter}
                    
                    if subgraph_sentiments_no_filter:
                        # 計算未過濾的總體 Q 值
                        modularity_no_filter, _, _, _, _ = YouTubeModularityAnalyzerFull._compute_modularity_by_sentiment(
                            subgraph_no_filter, 
                            subgraph_sentiments_no_filter,
                            sentiment_filter=None
                        )
                        
                        # 計算未過濾的正面 Q 值
                        modularity_positive_no_filter, _, _, _, _ = YouTubeModularityAnalyzerFull._compute_modularity_by_sentiment(
                            subgraph_no_filter, 
                            subgraph_sentiments_no_filter,
                            sentiment_filter="POSITIVE"
                        )
                        
                        # 計算未過濾的負面 Q 值
                        modularity_negative_no_filter, _, _, _, _ = YouTubeModularityAnalyzerFull._compute_modularity_by_sentiment(
                            subgraph_no_filter, 
                            subgraph_sentiments_no_filter,
                            sentiment_filter="NEGATIVE"
                        )
                except Exception as e:
                    logger.warning(f"⚠️  計算 {legislator} 未過濾 Q 值時發生錯誤: {e}")
            
            legislator_stats.append({
                "legislator": legislator,
                "modularity": modularity,  # 總體 Q 值（有過濾）
                "modularity_positive": modularity_positive,  # 正面 Q 值（有過濾）
                "modularity_negative": modularity_negative,  # 負面 Q 值（有過濾）
                "modularity_no_filter": modularity_no_filter,  # 總體 Q 值（沒過濾）
                "modularity_positive_no_filter": modularity_positive_no_filter,  # 正面 Q 值（沒過濾）
                "modularity_negative_no_filter": modularity_negative_no_filter,  # 負面 Q 值（沒過濾）
                "largest_community_ratio": largest_community_ratio,  # 整體最大社群人數佔比
                "largest_community_ratio_positive": largest_community_ratio_positive,  # 正面最大社群人數佔比
                "largest_community_ratio_negative": largest_community_ratio_negative,  # 負面最大社群人數佔比
                "concentration_50_user_count": top_user_count_50,  # 50% 聲量集中度：所需人數
                "concentration_50_user_ratio": top_user_ratio_50,  # 50% 聲量集中度：佔總人數比例
                "num_users": total_users,
                "num_edges": subgraph.number_of_edges(),
                "num_positive": num_positive,
                "num_negative": num_negative,
                "num_neutral": num_neutral,
                "positive_ratio": (num_positive / total_users * 100) if total_users > 0 else 0.0,
                "negative_ratio": (num_negative / total_users * 100) if total_users > 0 else 0.0,
                "edge_distribution": edge_distribution,  # 整體邊分佈
                "edge_distribution_positive": edge_stats_positive,  # 🔥 新增：正面邊分佈
                "edge_distribution_negative": edge_stats_negative,  # 🔥 新增：負面邊分佈
            })
            
            logger.info(f"✅ {legislator}: Q={modularity:.6f}, 用戶={total_users}, 邊={subgraph.number_of_edges()}")
        except Exception as e:
            logger.error(f"❌ 提取 {legislator} 統計時發生錯誤: {e}")
            import traceback
            logger.error(traceback.format_exc())
            continue
    
    return legislator_stats


def save_results_to_excel_v2(
    all_network_result: Dict[str, Any],
    legislator_stats: List[Dict[str, Any]],
    output_path: str
) -> None:
    """
    將結果儲存為 Excel（Modularity 專用結構）
    
    分頁結構：
    0. 說明
    1. 全網路統計（1個Q值）
    2. 各立委Q值表（31-35行，每個立委1行，含排名）
    3. 整體Q值表（Raw/Clean x All/Positive/Negative）
    4. 正面Q值表（Raw/Clean x All/Positive/Negative）
    5. 負面Q值表（Raw/Clean x All/Positive/Negative）
    
    注意：Eigenvector 相關輸出已移至 yt_eigenvector.py
    """
    if not PANDAS_AVAILABLE:
        logger.warning("pandas 未安裝，無法創建 Excel 檔案")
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
                {
                    "名詞": "整體 Q 值（Q_polar）",
                    "定義": "正反對立度，使用標籤法計算",
                    "說明": "衡量該立委的討論中，支持者與反對者是否分離（對立程度）。計算方式：強制按 POSITIVE vs NEGATIVE vs NEUTRAL 標籤分組，不跑演算法。Q 值範圍通常在 0.05-0.6 之間。Q 低（0.05-0.2）：大混戰，正反雙方頻繁交火。Q 高（0.3-0.6）：同溫層效應明顯，正反雙方各自聚集。"
                },
                {
                    "名詞": "正面 Q 值（Q_frag_pos）",
                    "定義": "支持者內部分化度，使用 Louvain 演算法計算",
                    "說明": "衡量支持者（POSITIVE）內部的組織化程度。計算方式：在支持者子圖上使用 Louvain 演算法偵測社群結構，過濾掉小於 5 人的連通分量（排除路人、兩人對）。Q 值範圍通常在 0.3-0.7 之間。Q 極高（>0.9）：通常是無效數據（網路不連通，形成很多 Dyads）。Q 適中（0.4-0.6）：有明確的核心領袖或討論群。Q 低（<0.3）：散兵游勇，各自為政。"
                },
                {
                    "名詞": "負面 Q 值（Q_frag_neg）",
                    "定義": "反對者內部分化度，使用 Louvain 演算法計算",
                    "說明": "衡量反對者（NEGATIVE，支持罷免）內部的組織化程度。計算方式：在反對者子圖上使用 Louvain 演算法偵測社群結構，過濾掉小於 5 人的連通分量（排除路人、兩人對）。Q 值範圍通常在 0.3-0.7 之間。Q 極高（>0.9）：通常是無效數據（網路不連通，形成很多 Dyads）。Q 適中（0.4-0.6）：有明確的核心領袖或討論群（例如：罷免團體是否已經整合出核心組織）。Q 低（<0.3）：散兵游勇，各自為政。"
                },
                {
                    "名詞": "最大社群人數佔比（LCR - Largest Community Ratio）",
                    "定義": "最大社群人數佔該立場總人數的比例",
                    "說明": "衡量「誰在主導這個分離」以及社群結構的集中程度。計算方式：最大社群人數 / 該立場總人數。LCR > 30%：【核心領軍型】。支持者（或反對者）中有一個明顯的「意見場域」，大家的互動圍繞著同一個圈子轉。LCR < 5%：【孤立散戶型】。雖然 Q 值可能很高（0.98），但那只是因為大家都沒在講話。這不是分離，而是「原子化（Atomization）」。整體 LCR：POSITIVE 和 NEGATIVE 社群中較大者的佔比。正面/負面 LCR：該立場內部最大社群的佔比。"
                },
                {
                    "名詞": "50% 聲量集中度（Concentration）",
                    "定義": "需要多少前幾名用戶才能達到總聲量的 50%",
                    "說明": "衡量「結構的韌性」以及社群是否由少數人驅動。計算方式：將用戶按留言數（valid_comment_count，過濾後）由大到小排序，累加留言數直到達到總聲量的 50%，計算所需人數和佔總人數比例。人數比例 < 1%：【高寡占型】。代表這個立委的討論聲量主要是由極少數的「狂粉」或「網軍」在撐場。人數比例 > 10%：【群眾參與型】。代表討論是由廣大的普通用戶自發構成，結構非常穩固。注意：使用過濾後的 valid_comment_count，避免機器人干擾。"
                },
                {
                    "名詞": "研究模式解讀",
                    "定義": "結合 Q 值、LCR、Concentration 的深度分析框架",
                    "說明": "模式 A【組織化戰鬥群】：整體 Q 高、正面 Q 適中（0.4-0.6）、最大社群佔比高（>40%）、50% 聲量集中度人數極少。解讀：支持者並非散兵游勇，而是圍繞著一個巨大的核心（可能是某個粉專或核心領袖）進行有組織的互動。模式 B【原子化混戰】：整體 Q 極低、內部 Q 極高（>0.9）、最大社群佔比極低（<5%）。解讀：雖然有很多人留言，但大家都是各說各話（Island Effect）。雖然內部 Q 看起來很高（數學上的分離），但因為「最大社群」很小，代表根本沒有形成力量，只是一堆路人在吵架。模式 C【少數網軍驅動】：Q 值普通，但 50% 聲量集中度只需 1-2 個人。解讀：該立委的討論區看似熱烈，但其實一半以上的內容是由極少數幾個人洗出來的，社群結構其實很脆弱。"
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
            
            # ========== Sheet 2_each_legislator_Q: 各立委 Q 值 + 排名 ==========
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
            
            # ========== Sheet 3_user_attributes: 每個用戶參與哪些立委、立場 pos/neg ==========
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
                        "reply_in_degree": reply_in_degree,
                        "reply_out_degree": reply_out_degree,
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
                    "reply_in_degree": "",
                    "reply_out_degree": "",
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
                            "pagerank": centrality.get("pagerank_cocomment", 0.0),
                        })
            
            if cocomment_nodes_data:
                df_co_nodes = pd.DataFrame(cocomment_nodes_data)
                description_row = pd.DataFrame([{
                    "user": "【說明】此分頁包含共現網路的節點中心性指標",
                    "legislator": "",
                    "sentiment": "",
                    "weighted_degree": "",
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
                    # 中心性指標統計（回覆圖）
                    "平均 PageRank (Reply)": _calculate_avg_centrality(result.get("user_centrality_values", {}), "pagerank_reply"),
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
                    "平均 PageRank (Reply)": "",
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
                    "立委名稱": "【說明】此分頁包含所有用戶的詳細統計，每個用戶都有 PageRank 等網路指標",
                    "PageRank排名": "",
                    "用戶名稱": "",
                    "情感標籤": "",
                    "PageRank (Co-comment)": "",
                    "PageRank (Reply)": "",
                    "留言影片數": "",
                    "最常留言的影片": "",
                    "留言對象列表": "",
                    "留言對象數量": "",
                    "留言次數（總）": "",
                    "有效留言數": "",
                }])
                df_user = pd.concat([description_row, df_user], ignore_index=True)
                df_user.to_excel(writer, sheet_name='用戶詳細統計', index=False)
        
        # 確認檔案是否真的生成
        if output_file.exists():
            file_size = output_file.stat().st_size
            logger.info(f"✅ 結果已儲存至 Excel: {output_file.resolve()}")
            logger.info(f"📊 共 {len(results)} 位立委，3 個分頁（名詞解釋、總覽、用戶詳細統計）")
            logger.info(f"📁 檔案大小: {file_size / 1024 / 1024:.2f} MB")
            print(f"\n✅ Excel 檔案已生成：{output_file.resolve()}")
            print(f"📊 共 {len(results)} 位立委，3 個分頁（名詞解釋、總覽、用戶詳細統計）")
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
                        "說明": "YouTube 用戶名，是網路圖中的節點。所有網路指標（PageRank、Degree 等）都是作用在用戶上。"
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


def save_results_to_excel_v2(
    all_network_result: Dict[str, Any],
    legislator_stats: List[Dict[str, Any]],
    output_path: str
) -> None:
    """
    將結果儲存為 Excel（Modularity 專用結構）
    
    分頁結構：
    0. 說明
    1. 全網路統計（1個Q值）
    2. 各立委Q值表（31-35行，每個立委1行，含排名）
    3. 整體Q值表（Raw/Clean x All/Positive/Negative）
    4. 正面Q值表（Raw/Clean x All/Positive/Negative）
    5. 負面Q值表（Raw/Clean x All/Positive/Negative）
    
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
            # 🔥 關鍵修正：直接從 node_sentiments 統計，而不是從 communities_output
            # 因為 communities_output 只包含通過過濾條件的社群，可能遺漏很多用戶
            node_sentiments = all_network_result.get('node_sentiments', {})
            num_positive_all = sum(1 for s in node_sentiments.values() if s == "POSITIVE")
            num_negative_all = sum(1 for s in node_sentiments.values() if s == "NEGATIVE")
            num_neutral_all = sum(1 for s in node_sentiments.values() if s == "NEUTRAL")
            
            # 🔥 調試資訊：檢查統計是否正確
            if len(node_sentiments) > 0 and num_positive_all == 0 and num_negative_all == 0:
                logger.warning(f"⚠️  全網路統計: node_sentiments 總數={len(node_sentiments)}, POSITIVE={num_positive_all}, NEGATIVE={num_negative_all}, NEUTRAL={num_neutral_all}")
                sentiment_counts = {}
                for s in node_sentiments.values():
                    sentiment_counts[s] = sentiment_counts.get(s, 0) + 1
                logger.warning(f"   情感標籤分佈: {sentiment_counts}")
                logger.warning(f"   node_sentiments 樣本（前10個）: {dict(list(node_sentiments.items())[:10])}")
            
            all_network_data = [{
                "全網路 Q 值": f"{all_network_result.get('modularity', 0):.6f}",
                "總用戶數": all_network_result.get('num_nodes', 0),
                "總邊數": all_network_result.get('num_edges', 0),
                "總邊權重": all_network_result.get('total_weight_m', 0),
                "POSITIVE用戶數": num_positive_all,
                "NEGATIVE用戶數": num_negative_all,
                "NEUTRAL用戶數": num_neutral_all,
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
                    "最大社群人數佔比": stat.get("largest_community_ratio", 0.0),
                    "50%聲量集中度_所需人數": stat.get("concentration_50_user_count", 0),
                    "50%聲量集中度_佔總人數比例": stat.get("concentration_50_user_ratio", 0.0),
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
                columns = ["排名", "立委", "Q值（過濾後）", "Q值（過濾前）", "最大社群人數佔比", 
                          "50%聲量集中度_所需人數", "50%聲量集中度_佔總人數比例",
                          "用戶數", "邊數", 
                          "POSITIVE用戶", "NEGATIVE用戶", "NEUTRAL用戶", 
                          "POSITIVE內部邊", "NEGATIVE內部邊", "跨社群邊"]
                df_overall = df_overall[columns]
                description_row = pd.DataFrame([{
                    "排名": "【說明】此分頁包含各立委的整體 Q 值（所有用戶，不分立場）。Q 值越高，表示該立委的討論中，同立場用戶傾向聚集在一起（同溫層效應）。",
                    "立委": "",
                    "Q值（過濾後）": "過濾機器人用戶後的 Q 值（推薦使用此值）",
                    "Q值（過濾前）": "未過濾機器人用戶的 Q 值（參考用）",
                    "最大社群人數佔比": "POSITIVE 和 NEGATIVE 社群中較大者的佔比。>30%：核心領軍型；<5%：孤立散戶型",
                    "50%聲量集中度_所需人數": "需要多少前幾名用戶才能達到總聲量的 50%",
                    "50%聲量集中度_佔總人數比例": "50% 聲量集中度所需人數佔總人數的比例。<1%：高寡占型；>10%：群眾參與型",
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
                # 🔥 關鍵修正：使用正面專屬的邊分佈統計，而不是整體的 edge_distribution
                edge_dist_positive = stat.get("edge_distribution_positive", {})
                legislator_name = stat["legislator"]
                
                q_positive_filtered = stat.get('modularity_positive', 0)
                q_positive_no_filter = stat.get('modularity_positive_no_filter', 0)
                
                # 🔥 正面內部邊數和權重：從正面邊分佈統計中獲取
                positive_internal_edges_count = edge_dist_positive.get("positive_internal_count", 0)  # 邊的數量
                positive_internal_edges_weight = edge_dist_positive.get("positive_internal", 0)  # 邊的權重總和
                
                positive_data.append({
                    "立委": legislator_name,
                    "Q值（過濾後）": q_positive_filtered,
                    "Q值（過濾前）": q_positive_no_filter,
                    "最大社群人數佔比": stat.get("largest_community_ratio_positive", 0.0),
                    "用戶數": stat["num_positive"],  # 只統計正面用戶
                    "邊數": positive_internal_edges_count,  # 🔥 邊的數量（不考慮權重）
                    "邊數權重": positive_internal_edges_weight,  # 🔥 新增：邊的權重總和
                    "POSITIVE用戶": stat["num_positive"],
                    "NEGATIVE用戶": 0,
                    "NEUTRAL用戶": 0,
                    "POSITIVE內部邊": positive_internal_edges_count,  # 邊的數量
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
                columns = ["排名", "立委", "Q值（過濾後）", "Q值（過濾前）", "最大社群人數佔比",
                          "用戶數", "邊數", "邊數權重",  # 🔥 新增：邊數權重欄位
                          "POSITIVE用戶", "NEGATIVE用戶", "NEUTRAL用戶", 
                          "POSITIVE內部邊", "NEGATIVE內部邊", "跨社群邊"]
                df_positive = df_positive[columns]
                description_row = pd.DataFrame([{
                    "排名": "【說明】此分頁包含各立委的正面 Q 值（只計算 POSITIVE 用戶，即反對罷免的用戶）。Q 值越高，表示反對罷免的用戶越傾向聚集在一起（護衛隊效應）。",
                    "立委": "",
                    "Q值（過濾後）": "過濾機器人用戶後的 Q 值（推薦使用此值）",
                    "Q值（過濾前）": "未過濾機器人用戶的 Q 值（參考用）",
                    "最大社群人數佔比": "支持者內部最大社群的佔比。>30%：核心領軍型；<5%：孤立散戶型",
                    "用戶數": "正面（反對罷免）用戶數",
                    "邊數": "正面用戶內部的邊數（邊的數量，不考慮權重）",
                    "邊數權重": "正面用戶內部的邊數權重（所有邊的權重總和，反映互動頻率）",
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
                # 🔥 關鍵修正：使用負面專屬的邊分佈統計，而不是整體的 edge_distribution
                edge_dist_negative = stat.get("edge_distribution_negative", {})
                legislator_name = stat["legislator"]
                
                q_negative_filtered = stat.get('modularity_negative', 0)
                q_negative_no_filter = stat.get('modularity_negative_no_filter', 0)
                
                # 🔥 負面內部邊數和權重：從負面邊分佈統計中獲取
                negative_internal_edges_count = edge_dist_negative.get("negative_internal_count", 0)  # 邊的數量
                negative_internal_edges_weight = edge_dist_negative.get("negative_internal", 0)  # 邊的權重總和
                
                negative_data.append({
                    "立委": legislator_name,
                    "Q值（過濾後）": q_negative_filtered,
                    "Q值（過濾前）": q_negative_no_filter,
                    "最大社群人數佔比": stat.get("largest_community_ratio_negative", 0.0),
                    "用戶數": stat["num_negative"],  # 只統計負面用戶
                    "邊數": negative_internal_edges_count,  # 🔥 邊的數量（不考慮權重）
                    "邊數權重": negative_internal_edges_weight,  # 🔥 新增：邊的權重總和
                    "POSITIVE用戶": 0,
                    "NEGATIVE用戶": stat["num_negative"],
                    "NEUTRAL用戶": 0,
                    "POSITIVE內部邊": 0,
                    "NEGATIVE內部邊": negative_internal_edges_count,  # 邊的數量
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
                columns = ["排名", "立委", "Q值（過濾後）", "Q值（過濾前）", "最大社群人數佔比",
                          "用戶數", "邊數", "邊數權重",  # 🔥 新增：邊數權重欄位
                          "POSITIVE用戶", "NEGATIVE用戶", "NEUTRAL用戶", 
                          "POSITIVE內部邊", "NEGATIVE內部邊", "跨社群邊"]
                df_negative = df_negative[columns]
                description_row = pd.DataFrame([{
                    "排名": "【說明】此分頁包含各立委的負面 Q 值（只計算 NEGATIVE 用戶，即支持罷免的用戶，包含罷團）。Q 值越高，表示支持罷免的用戶越傾向聚集在一起（黑粉/罷團效應）。",
                    "立委": "",
                    "Q值（過濾後）": "過濾機器人用戶後的 Q 值（推薦使用此值）",
                    "Q值（過濾前）": "未過濾機器人用戶的 Q 值（參考用）",
                    "最大社群人數佔比": "反對者內部最大社群的佔比。>30%：核心領軍型；<5%：孤立散戶型",
                    "用戶數": "負面（支持罷免）用戶數",
                    "邊數": "負面用戶內部的邊數（邊的數量，不考慮權重）",
                    "邊數權重": "負面用戶內部的邊數權重（所有邊的權重總和，反映互動頻率）",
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
    
    use_parallel = not getattr(args, 'no_parallel', False)
    use_0215 = not getattr(args, 'no_0215', False)
    analyzer = YouTubeModularityAnalyzerFull(
        args.backup_dir,
        args.mongo_uri,
        args.db_name,
        use_parallel=use_parallel,
        max_workers=args.max_workers,
        use_0215_yt_data=use_0215,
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
        
        logger.info(f"YouTube modularity (full) 計算完成，全網路 Q 值: {all_network_result.get('modularity', 0):.6f}, 統計 {len(legislator_stats)} 位立委")
        print(f"\n✅ 分析完成，全網路 Q 值: {all_network_result.get('modularity', 0):.6f}")
        print(f"✅ 統計 {len(legislator_stats)} 位立委")
        
        # 儲存結果（新的輸出結構）
        print("\n" + "="*60)
        print("儲存結果...")
        print("="*60)
        if args.output.endswith('.xlsx') or args.output.endswith('.xls'):
            # 使用新的輸出結構（以用戶為主）
            save_results_to_excel_v2(
                all_network_result=all_network_result,
                legislator_stats=legislator_stats,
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
    finally:
        # 確保 MongoDB 連線正確關閉
        analyzer.close()


if __name__ == "__main__":
    main()

