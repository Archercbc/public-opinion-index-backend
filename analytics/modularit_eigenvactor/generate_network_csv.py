#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生成立委回覆網絡圖專用 CSV 檔案

功能：
1. 從 MongoDB 讀取資料並生成 CSV（原有功能）
2. 從 JSON 檔案讀取資料並轉換為標準 CSV 格式（新增功能）

標準 CSV 格式（與 Facebook 版本一致）：
  用戶, 情感標籤, 上文用戶, 留言內容, 標題, 累積發言次數, 立委

舊版 CSV 格式（保留相容性）：
  用戶名稱, 立場, 總留言次數, 對影片留言數, 主要回覆對象, 互動對象列表

使用方式：
  # 從 MongoDB 生成（舊格式）
  python generate_network_csv.py --legislator 徐巧芯
  python generate_network_csv.py --legislator 徐巧芯 --group 剷除黑芯
  python generate_network_csv.py --all  # 為所有立委生成
  
  # 從 JSON 檔案生成（標準格式）
  python generate_network_csv.py --from-json --legislator 徐巧芯
  python generate_network_csv.py --from-json --input-dir backups/data/youtube/legislator
  python generate_network_csv.py --from-json --all  # 處理所有 JSON 檔案
"""

import argparse
import json
import logging
import csv as csv_module
from pathlib import Path
from typing import Dict, List, Any, Optional, Set, Tuple
from collections import defaultdict, Counter

try:
    from pymongo import MongoClient
    MONGO_AVAILABLE = True
except ImportError:
    MONGO_AVAILABLE = False
    logging.warning("pymongo 未安裝，無法從 MongoDB 讀取資料")

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s'
)
logger = logging.getLogger(__name__)

# 項目根目錄
_analytics_dir = Path(__file__).parent.parent
_project_root = _analytics_dir.parent.parent


def normalize_username(username: str) -> str:
    """正規化用戶名（保留 @ 符號）"""
    if not username:
        return ""
    return username.strip()  # 保留 @ 符號


def generate_network_csv(
    legislator_name: str,
    group_filter: Optional[str] = None,
    mongo_uri: str = "mongodb://localhost:27017/",
    db_name: str = "legislator_recall",
    output_dir: Optional[str] = None
) -> str:
    """
    生成立委回覆網絡圖專用 CSV 檔案（標準格式：用戶, 情感標籤, 上文用戶, 留言內容, 標題, 累積發言次數, 立委）
    
    自動處理邏輯：
    1. 優先從 JSON 檔案讀取（backend/backups/data/youtube/legislator/{立委名稱}.json）
    2. 如果沒有 JSON 檔案，才從 MongoDB 讀取
    3. 統一輸出到 legislator_network_yt_data 目錄，使用標準 CSV 格式
    
    參數：
    - legislator_name: 立委名稱
    - group_filter: 群組過濾（例如 "剷除黑芯"），如果指定則只處理該群組的資料（僅適用於 MongoDB 模式）
    - mongo_uri: MongoDB 連線字串
    - db_name: MongoDB 資料庫名稱
    - output_dir: 輸出目錄（預設：backend/analytics/legislator_network_yt_data）
    
    返回：
    - CSV 檔案路徑
    """
    # 確定輸出目錄（統一使用標準格式目錄）
    if output_dir is None:
        output_dir = _analytics_dir / "legislator_network_yt_data"
    else:
        output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # 🔥 自動檢測：優先從 JSON 檔案讀取
    json_dir = _project_root / "backend" / "backups" / "data" / "youtube" / "legislator"
    json_path = json_dir / f"{legislator_name}.json"
    
    if json_path.exists():
        logger.info(f"📂 發現 JSON 檔案：{json_path.name}，使用 JSON 轉換模式")
        # 使用 JSON 轉換功能
        ok, msg = convert_json_to_standard_csv(
            json_path=json_path,
            legislator_name=legislator_name,
            mongo_uri=mongo_uri,
            db_name=db_name,
            output_dir=output_dir,
            overwrite=True  # 自動覆蓋，確保使用最新資料
        )
        if ok:
            output_path = output_dir / f"{legislator_name}.csv"
            logger.info(f"✅ {msg}")
            return str(output_path)
        else:
            logger.warning(f"⚠️ JSON 轉換失敗：{msg}，回退到 MongoDB 模式")
    else:
        logger.info(f"📂 未發現 JSON 檔案：{json_path}，使用 MongoDB 模式")
    
    # 回退到 MongoDB 模式（原有邏輯）
    if not MONGO_AVAILABLE:
        logger.error("pymongo 未安裝，無法從 MongoDB 讀取資料")
        return ""
    
    # 連接 MongoDB
    try:
        client = MongoClient(mongo_uri)
        db = client[db_name]
        coll = db["crawler_data"]
        logger.info(f"✅ 已連接到 MongoDB: {db_name}")
    except Exception as e:
        logger.error(f"❌ 無法連接到 MongoDB: {e}")
        return ""
    
    # 建立查詢條件
    query = {
        "target": legislator_name,
        "target_type": "legislator",
        "platform": "youtube",
        "comments_history": {"$exists": True, "$ne": []}
    }
    
    # 如果指定了 group_filter，加入查詢條件
    if group_filter:
        query["recall_group"] = group_filter
        logger.info(f"📊 過濾群組：{group_filter}")
    
    # 查詢資料
    logger.info(f"📂 查詢 {legislator_name} 的資料...")
    cursor = coll.find(query, {
        "user_name": 1,
        "comments_history": 1,
        "情感標籤": 1,
        "recall_group": 1  # 🔥 加入 recall_group 欄位
    })
    
    # 🔥 建立用戶名映射表（用於查找父用戶）
    user_name_map = {}  # 正規化用戶名 -> 原始用戶名（包含 @）
    
    # 第一次遍歷：建立映射表
    cursor_for_map = coll.find(query, {"user_name": 1})
    for doc_for_map in cursor_for_map:
        user_name_raw = doc_for_map.get("user_name", "").strip()
        if user_name_raw:
            normalized = normalize_username(user_name_raw)
            if normalized:
                user_name_map[normalized] = user_name_raw  # 保留原始格式（包含 @）
            user_name_map[user_name_raw] = user_name_raw  # 也保留原始格式
    cursor_for_map.close()
    
    # 🔥 優化：分離「針對影片的留言」與「回覆他人的留言」
    # 統計用戶資訊
    user_stats = defaultdict(lambda: {
        'total_count': 0,      # 總留言數
        'root_count': 0,       # 針對影片的直接留言（Root Comments，不計入連線）
        'interactions': defaultdict(int),  # 真正的回覆連線（只包含用戶間對話）
        'main_reply_to': None,  # 主要回覆對象（只看 interactions，不看 root_count）
        'sentiment': 'NEUTRAL'  # 主要立場
    })
    
    # 建立回覆關係圖（用於計算 in_degree 和 out_degree）
    reply_graph = defaultdict(lambda: defaultdict(int))  # {user: {target: count}}
    
    processed_docs = 0
    
    # 第二次遍歷：統計用戶資訊和回覆關係
    for doc in cursor:
        processed_docs += 1
        user_name = doc.get("user_name", "").strip()
        if not user_name:
            continue
        
        comments_history = doc.get("comments_history", [])
        if not comments_history:
            continue
        
        doc_sentiment = doc.get("情感標籤", "").strip().upper()
        user_name_clean = user_name.strip()  # 保留 @ 符號
        
        # 🔥 核心優化邏輯：分離「針對影片的留言」與「回覆他人的留言」
        # 
        # 分流規則：
        # 1. 有 reply_path：這是「回覆他人」的留言，計入 interactions（真正的社交互動）
        # 2. 沒有 reply_path：這是「針對影片」的留言（Root Comment），只統計 root_count，不建立連線
        for comment in comments_history:
            content = comment.get("content", "").strip()
            if not content:
                continue
            
            # 統計總留言數
            user_stats[user_name_clean]['total_count'] += 1
            
            # 🔥 嚴格遵守 reply_path 的指示
            reply_path = comment.get("reply_path", [])
            
            if reply_path and len(reply_path) > 0:
                # === 這是「回覆他人」的留言 ===
                # 找出被回覆者
                parent_info = reply_path[0]  # 取最近一層
                parent_user_name_raw = parent_info.get("user_name", "").strip()
                
                if parent_user_name_raw:
                    # 🔥 嘗試從映射表中查找原始用戶名（保留 @ 符號）
                    if parent_user_name_raw in user_name_map:
                        parent_user = user_name_map[parent_user_name_raw]
                    else:
                        parent_normalized = normalize_username(parent_user_name_raw)
                        if parent_normalized and parent_normalized in user_name_map:
                            parent_user = user_name_map[parent_normalized]
                        else:
                            parent_user = parent_user_name_raw
                    
                    # 只有當回覆對象不是自己時，才算互動
                    if parent_user and parent_user != user_name_clean:
                        user_stats[user_name_clean]['interactions'][parent_user] += 1
                        reply_graph[user_name_clean][parent_user] += 1
            else:
                # === 這是「針對影片留言」（Root Comment）===
                # 我們只統計數量，但不建立 "User -> Legislator" 的連線
                # 這樣可以避免星狀圖掩蓋細節
                user_stats[user_name_clean]['root_count'] += 1
    
    cursor.close()
    
    # 確定主要立場和主要回覆對象
    for user, stats in user_stats.items():
        # 🔥 主要回覆對象：只計算「回覆他人」的頻率，排除掉對影片的直接留言
        # 這樣可以找出「最常聊天的網友」，而不是「最常對影片留言」
        if stats['interactions']:
            main_target = max(stats['interactions'].items(), key=lambda x: x[1])[0]
            stats['main_reply_to'] = main_target
    
    # 🔥 統一輸出為標準 CSV 格式（與 JSON 轉換模式一致）
    # 將 MongoDB 資料轉換為標準格式：用戶, 情感標籤, 上文用戶, 留言內容, 標題, 累積發言次數, 立委
    standard_csv_rows = []
    user_comment_counts = Counter()
    
    # 從 MongoDB 載入用戶情感標籤和 recall_group
    user_sentiments = {}
    user_recall_groups = {}  # 🔥 加入 recall_group 映射
    sentiment_cursor = coll.find(query, {"user_name": 1, "情感標籤": 1, "recall_group": 1})
    for doc in sentiment_cursor:
        user_name = doc.get("user_name", "").strip()
        sentiment = doc.get("情感標籤", "").strip().upper()
        recall_group = doc.get("recall_group", "").strip()
        if user_name:
            if sentiment in ["POSITIVE", "NEGATIVE", "NEUTRAL"]:
                user_sentiments[user_name] = sentiment
            if recall_group:
                user_recall_groups[user_name] = recall_group
    sentiment_cursor.close()
    
    # 重新遍歷 MongoDB 資料，建立標準格式
    cursor_for_standard = coll.find(query, {
        "user_name": 1,
        "comments_history": 1,
        "情感標籤": 1,
        "recall_group": 1  # 🔥 加入 recall_group 欄位
    })
    
    for doc in cursor_for_standard:
        user_name = doc.get("user_name", "").strip()
        if not user_name:
            continue
        
        comments_history = doc.get("comments_history", [])
        if not comments_history:
            continue
        
        # 取得情感標籤（優先從 user_sentiments，否則從 doc）
        doc_sentiment = user_sentiments.get(user_name, "")
        if not doc_sentiment:
            doc_sentiment = doc.get("情感標籤", "").strip().upper()
        if doc_sentiment not in ["POSITIVE", "NEGATIVE", "NEUTRAL"]:
            doc_sentiment = "NEUTRAL"
        
        # 🔥 取得 recall_group（優先從 user_recall_groups，否則從 doc）
        doc_recall_group = user_recall_groups.get(user_name, "")
        if not doc_recall_group:
            doc_recall_group = doc.get("recall_group", "").strip()
        
        for comment in comments_history:
            content = comment.get("content", "").strip()
            if not content:
                continue
            
            user_comment_counts[user_name] += 1
            cumulative_count = user_comment_counts[user_name]
            
            # 處理回覆關係
            reply_path = comment.get("reply_path", [])
            parent_user = ""
            if reply_path and len(reply_path) > 0:
                parent_info = reply_path[0]
                parent_user_name_raw = parent_info.get("user_name", "").strip()
                if parent_user_name_raw:
                    if parent_user_name_raw in user_name_map:
                        parent_user = user_name_map[parent_user_name_raw]
                    else:
                        parent_normalized = normalize_username(parent_user_name_raw)
                        if parent_normalized and parent_normalized in user_name_map:
                            parent_user = user_name_map[parent_normalized]
                        else:
                            parent_user = parent_user_name_raw
            
            # 取得標題（從 comments_history 中提取，如果有的話）
            title = comment.get("title", "") or comment.get("video_title", "") or ""
            
            standard_csv_rows.append({
                "用戶": user_name,
                "情感標籤": doc_sentiment,
                "上文用戶": parent_user,
                "留言內容": content,
                "標題": title,
                "累積發言次數": cumulative_count,
                "立委": legislator_name,
                "recall_group": doc_recall_group  # 🔥 加入 recall_group 欄位
            })
    
    cursor_for_standard.close()
    client.close()
    
    # 寫入標準 CSV 格式
    import csv as csv_module
    
    output_filename = f"{legislator_name}.csv"
    if group_filter:
        # 如果有群組過濾，使用群組名稱作為檔名
        output_filename = f"{legislator_name}_{group_filter}.csv"
    
    output_filepath = output_dir / output_filename
    
    fieldnames = ["用戶", "情感標籤", "上文用戶", "留言內容", "標題", "累積發言次數", "立委", "recall_group"]  # 🔥 加入 recall_group 欄位
    
    with open(output_filepath, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv_module.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(standard_csv_rows)
    
    logger.info(f"✅ 成功生成 CSV 檔案: {output_filepath} ({len(standard_csv_rows)} 條記錄)")
    logger.info(f"   處理了 {processed_docs} 筆 MongoDB 文件")
    
    return str(output_filepath)


def extract_recall_groups_from_mongodb(
    mongo_uri: str = "mongodb://localhost:27017/",
    db_name: str = "legislator_recall"
) -> Dict[str, List[str]]:
    """
    從 MongoDB 提取所有立委及其對應的罷團名稱
    
    返回：
    - {立委名稱: [罷團名稱列表]}
    """
    if not MONGO_AVAILABLE:
        logger.error("pymongo 未安裝，無法從 MongoDB 讀取資料")
        return {}
    
    try:
        client = MongoClient(mongo_uri)
        db = client[db_name]
        coll = db["crawler_data"]
    except Exception as e:
        logger.error(f"❌ 無法連接到 MongoDB: {e}")
        return {}
    
    # 查詢所有有 recall_group 的文檔
    logger.info("📂 查詢所有有 recall_group 的資料...")
    cursor = coll.find(
        {
            "target_type": "legislator",
            "platform": "youtube",
            "recall_group": {"$exists": True, "$ne": None, "$ne": ""},
            "comments_history": {"$exists": True, "$ne": []}
        },
        {"target": 1, "recall_group": 1}
    )
    
    # 統計每個立委的罷團
    legislator_groups = defaultdict(set)
    for doc in cursor:
        legislator = doc.get("target", "").strip()
        recall_group = doc.get("recall_group", "").strip()
        if legislator and recall_group:
            legislator_groups[legislator].add(recall_group)
    
    cursor.close()
    client.close()
    
    # 轉換為列表格式
    result = {legislator: sorted(list(groups)) for legislator, groups in legislator_groups.items()}
    
    logger.info(f"✅ 找到 {len(result)} 個立委，共 {sum(len(groups) for groups in result.values())} 個罷團")
    return result


def generate_all_legislators_csv(
    mongo_uri: str = "mongodb://localhost:27017/",
    db_name: str = "legislator_recall",
    output_dir: Optional[str] = None,
    include_groups: bool = True
) -> List[str]:
    """
    為所有立委生成 CSV 檔案（自動檢測 JSON 或 MongoDB）
    
    參數：
    - include_groups: 是否也為每個罷團生成 CSV（僅適用於 MongoDB 模式）
    
    返回：
    - CSV 檔案路徑列表
    """
    # 🔥 自動檢測：優先處理 JSON 檔案
    json_dir = _project_root / "backend" / "backups" / "data" / "youtube" / "legislator"
    json_files = []
    if json_dir.exists():
        json_files = sorted(json_dir.glob("*.json"))
        logger.info(f"📂 發現 {len(json_files)} 個 JSON 檔案，優先處理")
    
    csv_files = []
    
    # 處理 JSON 檔案
    for json_path in json_files:
        legislator_name = json_path.stem
        logger.info(f"\n{'='*60}")
        logger.info(f"處理 JSON: {legislator_name}")
        logger.info(f"{'='*60}")
        
        ok, msg = convert_json_to_standard_csv(
            json_path=json_path,
            legislator_name=legislator_name,
            mongo_uri=mongo_uri,
            db_name=db_name,
            output_dir=output_dir,
            overwrite=True
        )
        if ok:
            output_path = (output_dir or (_analytics_dir / "legislator_network_yt_data")) / f"{legislator_name}.csv"
            csv_files.append(str(output_path))
            logger.info(f"✅ {msg}")
        else:
            logger.warning(f"⚠️ {msg}")
    
    # 如果啟用 MongoDB 模式，處理 MongoDB 中的立委（排除已有 JSON 的）
    if MONGO_AVAILABLE:
        try:
            client = MongoClient(mongo_uri)
            db = client[db_name]
            coll = db["crawler_data"]
    
            
            # 查詢所有立委名稱
            logger.info("\n📂 查詢 MongoDB 中的立委名稱...")
            legislators = coll.distinct("target", {
                "target_type": "legislator",
                "platform": "youtube",
                "comments_history": {"$exists": True, "$ne": []}
            })
            
            # 排除已有 JSON 檔案的立委
            json_legislators = {f.stem for f in json_files}
            legislators_to_process = [l for l in legislators if l not in json_legislators]
            
            if legislators_to_process:
                logger.info(f"✅ 找到 {len(legislators_to_process)} 個僅在 MongoDB 的立委")
                
                # 如果啟用，提取所有罷團
                legislator_groups = {}
                if include_groups:
                    logger.info("📂 提取所有罷團名稱...")
                    legislator_groups = extract_recall_groups_from_mongodb(mongo_uri, db_name)
                
                # 為每個立委生成 CSV（全部資料）
                for i, legislator in enumerate(legislators_to_process, 1):
                    logger.info(f"\n{'='*60}")
                    logger.info(f"[{i}/{len(legislators_to_process)}] 處理立委: {legislator}（MongoDB 模式）")
                    logger.info(f"{'='*60}")
                    
                    csv_path = generate_network_csv(
                        legislator_name=legislator,
                        group_filter=None,
                        mongo_uri=mongo_uri,
                        db_name=db_name,
                        output_dir=output_dir
                    )
                    
                    if csv_path:
                        csv_files.append(csv_path)
                    
                    # 為該立委的每個罷團生成 CSV
                    if include_groups and legislator in legislator_groups:
                        groups = legislator_groups[legislator]
                        logger.info(f"  📊 為 {legislator} 生成 {len(groups)} 個罷團 CSV...")
                        
                        for j, group in enumerate(groups, 1):
                            logger.info(f"    [{j}/{len(groups)}] 處理罷團: {group}")
                            
                            group_csv_path = generate_network_csv(
                                legislator_name=legislator,
                                group_filter=group,
                                mongo_uri=mongo_uri,
                                db_name=db_name,
                                output_dir=output_dir
                            )
                            
                            if group_csv_path:
                                csv_files.append(group_csv_path)
            
        except Exception as e:
            logger.warning(f"⚠️ MongoDB 處理失敗: {e}")
    
    logger.info(f"\n✅ 完成！共生成 {len(csv_files)} 個 CSV 檔案")
    return csv_files


def convert_json_to_standard_csv(
    json_path: Path,
    legislator_name: Optional[str] = None,
    mongo_uri: str = "mongodb://localhost:27017/",
    db_name: str = "legislator_recall",
    output_dir: Optional[Path] = None,
    overwrite: bool = False
) -> Tuple[bool, str]:
    """
    將 YouTube JSON 檔案轉換為標準 CSV 格式（與 Facebook 版本一致）
    
    參數：
    - json_path: JSON 檔案路徑
    - legislator_name: 立委名稱（如果為 None，從檔名推斷）
    - mongo_uri: MongoDB 連線字串（用於取得情感標籤）
    - db_name: MongoDB 資料庫名稱
    - output_dir: 輸出目錄（預設：backend/analytics/legislator_network_yt_data）
    - overwrite: 是否覆蓋已存在的檔案
    
    返回：
    - (成功與否, 訊息)
    """
    if not json_path.exists():
        return False, f"檔案不存在：{json_path}"
    
    # 從檔名推斷立委名稱
    if legislator_name is None:
        legislator_name = json_path.stem
    
    # 確定輸出目錄
    if output_dir is None:
        output_dir = _analytics_dir / "legislator_network_yt_data"
    else:
        output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    
    output_path = output_dir / f"{legislator_name}.csv"
    
    if output_path.exists() and not overwrite:
        return False, f"略過（已存在且未開啟覆蓋）：{output_path.name}"
    
    # 讀取 JSON 檔案
    try:
        with open(json_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except Exception as e:
        return False, f"讀取失敗：{json_path.name}（{type(e).__name__}: {e}）"
    
    if not isinstance(data, list):
        return False, f"JSON 結構不是 list，無法轉換（預期為 list[dict]）"
    
    # 從 MongoDB 載入用戶情感標籤和 recall_group（如果可用）
    user_sentiments = {}
    user_recall_groups = {}  # 🔥 加入 recall_group 映射
    if MONGO_AVAILABLE:
        try:
            client = MongoClient(mongo_uri)
            db = client[db_name]
            coll = db["crawler_data"]
            
            query = {
                "target": legislator_name,
                "target_type": "legislator",
                "platform": "youtube"
            }
            
            cursor = coll.find(query, {"user_name": 1, "情感標籤": 1, "recall_group": 1})  # 🔥 加入 recall_group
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
            client.close()
            logger.info(f"✅ 從 MongoDB 載入 {len(user_sentiments)} 筆情感標籤，{len(user_recall_groups)} 筆 recall_group")
        except Exception as e:
            logger.warning(f"⚠️ 無法從 MongoDB 載入情感標籤: {e}")
    
    # 處理資料並建立 CSV 行
    csv_rows = []
    user_comment_counts = Counter()  # 用於計算累積發言次數
    
    def normalize_sentiment(sentiment: Any) -> str:
        """正規化情感標籤"""
        if sentiment is None:
            return ""
        s = str(sentiment).strip().upper()
        if s in {"", "NAN", "NONE", "NULL"}:
            return ""
        return s
    
    def safe_str(v: Any) -> str:
        """安全轉換為字串"""
        if v is None:
            return ""
        try:
            return str(v).strip()
        except Exception:
            return ""
    
    # 遍歷所有影片資料
    for video_item in data:
        if not isinstance(video_item, dict):
            continue
        
        video_title = safe_str(video_item.get("影片標題", ""))
        comments_data = video_item.get("留言資料", [])
        
        if not isinstance(comments_data, list):
            continue
        
        # 處理每個留言
        for comment_item in comments_data:
            if not isinstance(comment_item, dict):
                continue
            
            # 處理主留言
            main_comment = comment_item.get("主留言", {})
            if main_comment and isinstance(main_comment, dict):
                user_name = safe_str(main_comment.get("用戶名", "")).strip()  # 保留 @ 符號
                content = safe_str(main_comment.get("留言內容", ""))
                
                if user_name and content:
                    user_comment_counts[user_name] += 1
                    cumulative_count = user_comment_counts[user_name]
                    
                    # 取得情感標籤（優先從 MongoDB，否則為空）
                    sentiment = user_sentiments.get(user_name, "")
                    if not sentiment:
                        sentiment = normalize_sentiment(main_comment.get("情感標籤", ""))
                    
                    # 🔥 取得 recall_group（從 MongoDB 載入的映射）
                    recall_group = user_recall_groups.get(user_name, "")
                    
                    csv_rows.append({
                        "用戶": user_name,
                        "情感標籤": sentiment,
                        "上文用戶": "",  # 主留言沒有上文用戶
                        "留言內容": content,
                        "標題": video_title,
                        "累積發言次數": cumulative_count,
                        "立委": legislator_name,
                        "recall_group": recall_group  # 🔥 加入 recall_group 欄位
                    })
            
            # 處理回覆
            replies = comment_item.get("回覆", [])
            if isinstance(replies, list):
                for reply in replies:
                    if not isinstance(reply, dict):
                        continue
                    
                    # 處理回覆（可能是單層或多層結構）
                    reply_user = safe_str(reply.get("回覆留言用戶", "")).strip()  # 保留 @ 符號
                    reply_content = safe_str(reply.get("回覆留言內容", ""))
                    
                    if not reply_user or not reply_content:
                        continue
                    
                    # 找出被回覆的用戶（上文用戶）
                    # 優先從回覆內容中提取 @用戶名（保留 @ 符號）
                    parent_user = ""
                    if reply_content.startswith("@"):
                        # 提取 @ 後的第一個用戶名（保留 @ 符號）
                        parts = reply_content.split(" ", 1)
                        if len(parts) > 0:
                            parent_user = parts[0].strip()  # 保留 @ 符號
                    
                    # 如果無法從內容提取，則假設回覆主留言
                    if not parent_user and main_comment:
                        parent_user = safe_str(main_comment.get("用戶名", "")).strip()  # 保留 @ 符號
                    
                    user_comment_counts[reply_user] += 1
                    cumulative_count = user_comment_counts[reply_user]
                    
                    # 取得情感標籤
                    sentiment = user_sentiments.get(reply_user, "")
                    if not sentiment:
                        sentiment = normalize_sentiment(reply.get("情感標籤", ""))
                    
                    # 🔥 取得 recall_group（從 MongoDB 載入的映射）
                    recall_group = user_recall_groups.get(reply_user, "")
                    
                    csv_rows.append({
                        "用戶": reply_user,
                        "情感標籤": sentiment,
                        "上文用戶": parent_user,
                        "留言內容": reply_content,
                        "標題": video_title,
                        "累積發言次數": cumulative_count,
                        "立委": legislator_name,
                        "recall_group": recall_group  # 🔥 加入 recall_group 欄位
                    })
    
    # 寫入 CSV
    if not csv_rows:
        # 仍然輸出空檔（只有表頭），方便後續流程一致
        output_dir.mkdir(parents=True, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8-sig', newline='') as f:
            writer = csv_module.DictWriter(f, fieldnames=["用戶", "情感標籤", "上文用戶", "留言內容", "標題", "累積發言次數", "立委", "recall_group"])  # 🔥 加入 recall_group
            writer.writeheader()
        return True, f"{legislator_name}: 0 筆（已輸出空 CSV）"
    
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8-sig', newline='') as f:
            fieldnames = ["用戶", "情感標籤", "上文用戶", "留言內容", "標題", "累積發言次數", "立委", "recall_group"]  # 🔥 加入 recall_group
            writer = csv_module.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(csv_rows)
    except Exception as e:
        return False, f"寫入失敗：{output_path.name}（{type(e).__name__}: {e}）"
    
    return True, f"{legislator_name}: {len(csv_rows):,} 筆 → {output_path.name}"


def convert_all_json_to_csv(
    input_dir: Path,
    output_dir: Optional[Path] = None,
    mongo_uri: str = "mongodb://localhost:27017/",
    db_name: str = "legislator_recall",
    overwrite: bool = False
) -> List[str]:
    """
    批次將所有 JSON 檔案轉換為標準 CSV 格式
    
    參數：
    - input_dir: 輸入目錄（包含 *.json 檔案）
    - output_dir: 輸出目錄（預設：backend/analytics/legislator_network_yt_data）
    - mongo_uri: MongoDB 連線字串
    - db_name: MongoDB 資料庫名稱
    - overwrite: 是否覆蓋已存在的檔案
    
    返回：
    - CSV 檔案路徑列表
    """
    if not input_dir.exists():
        logger.error(f"❌ 找不到輸入目錄：{input_dir}")
        return []
    
    json_files = sorted(input_dir.glob("*.json"))
    if not json_files:
        logger.warning("⚠️ 找不到任何 *.json 檔案")
        return []
    
    logger.info(f"📂 找到 {len(json_files)} 個 JSON 檔案")
    
    csv_files = []
    success = 0
    failed = 0
    skipped = 0
    
    for idx, json_path in enumerate(json_files, 1):
        logger.info(f"[{idx}/{len(json_files)}] 處理：{json_path.name}")
        ok, msg = convert_json_to_standard_csv(
            json_path=json_path,
            legislator_name=None,  # 從檔名推斷
            mongo_uri=mongo_uri,
            db_name=db_name,
            output_dir=output_dir,
            overwrite=overwrite
        )
        logger.info(f"  {msg}")
        
        if ok:
            if "略過" in msg:
                skipped += 1
            else:
                success += 1
                # 提取輸出路徑
                legislator_name = json_path.stem
                if output_dir is None:
                    output_dir = _analytics_dir / "legislator_network_yt_data"
                csv_path = output_dir / f"{legislator_name}.csv"
                if csv_path.exists():
                    csv_files.append(str(csv_path))
        else:
            failed += 1
    
    logger.info(f"\n✅ 轉換完成！")
    logger.info(f"成功：{success} 個")
    logger.info(f"略過：{skipped} 個")
    logger.info(f"失敗：{failed} 個")
    
    return csv_files


def main():
    parser = argparse.ArgumentParser(description="生成立委回覆網絡圖專用 CSV 檔案（自動檢測 JSON 或 MongoDB）")
    parser.add_argument("--legislator", default=None, help="立委名稱（例如：徐巧芯）")
    parser.add_argument("--group", default=None, help="群組過濾（例如：剷除黑芯，僅適用於 MongoDB 模式）")
    parser.add_argument("--all", action="store_true", help="為所有立委生成 CSV（自動檢測 JSON 或 MongoDB）")
    parser.add_argument("--no-groups", action="store_true", help="生成時不包含罷團 CSV（僅與 --all 一起使用，僅適用於 MongoDB 模式）")
    parser.add_argument("--output-dir", default=None, help="輸出目錄（預設：backend/analytics/legislator_network_yt_data）")
    parser.add_argument("--mongo-uri", default="mongodb://localhost:27017/", help="MongoDB 連線字串")
    parser.add_argument("--db-name", default="legislator_recall", help="MongoDB 資料庫名稱")
    
    args = parser.parse_args()
    
    if args.all:
        # 為所有立委生成（自動檢測 JSON 或 MongoDB）
        csv_files = generate_all_legislators_csv(
            mongo_uri=args.mongo_uri,
            db_name=args.db_name,
            output_dir=args.output_dir,
            include_groups=not args.no_groups
        )
        print(f"\n✅ 完成！共生成 {len(csv_files)} 個 CSV 檔案")
    else:
        # 為單個立委生成（自動檢測 JSON 或 MongoDB）
        if not args.legislator:
            parser.error("請指定 --legislator 或使用 --all 為所有立委生成")
        
        csv_path = generate_network_csv(
            legislator_name=args.legislator,
            group_filter=args.group,
            mongo_uri=args.mongo_uri,
            db_name=args.db_name,
            output_dir=args.output_dir
        )
        
        if csv_path:
            print(f"\n✅ 完成！CSV 檔案：{csv_path}")
        else:
            print("\n❌ 生成失敗")


if __name__ == "__main__":
    main()


