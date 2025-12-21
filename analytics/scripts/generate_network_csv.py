#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生成立委回覆網絡圖專用 CSV 檔案

CSV 結構設計：
1. 基礎節點資訊：
   - 用戶名稱 (username)
   - 立場 (label): POSITIVE/NEGATIVE/NEUTRAL
   - 總留言次數 (comment_count)

2. 關係與連結（只記錄直接上一層）：
   - 主要回覆對象 (main_reply_to): 最常回覆的用戶（直接上一層）
   - 互動對象列表 (interaction_list): JSON 格式 {"用戶A": 3, "用戶B": 1}，記錄與直接上一層用戶的互動頻率（用於線的粗細）
     * 例如：第四層回覆只記錄與第三層的連線，不記錄與第一層、第二層的連線

3. 網絡指標（可選，可在生成圖時計算）：
   - Eigenvector Centrality（在生成圖時計算）

使用方式：
  python generate_network_csv.py --legislator 徐巧芯
  python generate_network_csv.py --legislator 徐巧芯 --group 剷除黑芯
  python generate_network_csv.py --all  # 為所有立委生成
"""

import argparse
import json
import logging
from pathlib import Path
from typing import Dict, List, Any, Optional, Set
from collections import defaultdict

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
    生成立委回覆網絡圖專用 CSV 檔案
    
    參數：
    - legislator_name: 立委名稱
    - group_filter: 群組過濾（例如 "剷除黑芯"），如果指定則只處理該群組的資料
    - mongo_uri: MongoDB 連線字串
    - db_name: MongoDB 資料庫名稱
    - output_dir: 輸出目錄（預設：backend/analytics/data_from_alldata_enriched）
    
    返回：
    - CSV 檔案路徑
    """
    if not MONGO_AVAILABLE:
        logger.error("pymongo 未安裝，無法從 MongoDB 讀取資料")
        return ""
    
    # 確定輸出目錄
    if output_dir is None:
        output_dir = _analytics_dir / "legislator_network_yt_data"
    else:
        output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    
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
        "情感標籤": 1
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
    
    # 建立 CSV 資料
    csv_rows = []
    
    # 添加立委節點（如果不存在，作為參考點）
    if legislator_name not in user_stats:
        user_stats[legislator_name] = {
            'total_count': 0,
            'root_count': 0,
            'interactions': defaultdict(int),
            'main_reply_to': None,
            'sentiment': 'NEUTRAL'
        }
    
    # 從 MongoDB 載入用戶情感標籤（覆蓋統計結果）
    sentiment_cursor = coll.find(query, {"user_name": 1, "情感標籤": 1})
    for doc in sentiment_cursor:
        user_name = doc.get("user_name", "").strip()
        sentiment = doc.get("情感標籤", "").strip().upper()
        if user_name and sentiment in ["POSITIVE", "NEGATIVE", "NEUTRAL"]:
            if user_name in user_stats:
                user_stats[user_name]['sentiment'] = sentiment
    sentiment_cursor.close()
    
    # 為所有用戶生成 CSV 行
    for user, stats in user_stats.items():
        # 將互動對象列表轉換為 JSON 字串（只包含真正的用戶間對話）
        interaction_dict = dict(stats['interactions'])
        interaction_json = json.dumps(interaction_dict, ensure_ascii=False) if interaction_dict else ""
        
        csv_rows.append({
            '用戶名稱': user,
            '立場': stats['sentiment'],
            '總留言次數': stats['total_count'],
            '對影片留言數': stats['root_count'],  # 🔥 新增欄位：針對影片的直接留言數
            '主要回覆對象': stats['main_reply_to'] or "",  # 🔥 現在這代表「最常聊天的網友」
            '互動對象列表': interaction_json  # 🔥 這裡面不再包含立委（除非是回覆立委的留言）
        })
    
    # 🔥 排序：優先顯示互動多的人，其次是總留言多的人
    csv_rows.sort(key=lambda x: (len(json.loads(x['互動對象列表']) if x['互動對象列表'] else {}), x['總留言次數']), reverse=True)
    
    # 寫入 CSV
    import csv as csv_module
    
    output_filename = f"{legislator_name}_network"
    if group_filter:
        output_filename += f"_{group_filter}"
    output_filename += ".csv"
    
    output_filepath = output_dir / output_filename
    
    fieldnames = [
        '用戶名稱',
        '立場',
        '總留言次數',
        '對影片留言數',  # 🔥 新增欄位：針對影片的直接留言數（Root Comments）
        '主要回覆對象',
        '互動對象列表'
    ]
    
    with open(output_filepath, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv_module.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(csv_rows)
    
    logger.info(f"✅ 成功生成 CSV 檔案: {output_filepath} ({len(csv_rows)} 條記錄)")
    logger.info(f"   處理了 {processed_docs} 筆 MongoDB 文件")
    
    client.close()
    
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
    為所有立委生成 CSV 檔案（包括罷團）
    
    參數：
    - include_groups: 是否也為每個罷團生成 CSV
    
    返回：
    - CSV 檔案路徑列表
    """
    if not MONGO_AVAILABLE:
        logger.error("pymongo 未安裝，無法從 MongoDB 讀取資料")
        return []
    
    try:
        client = MongoClient(mongo_uri)
        db = client[db_name]
        coll = db["crawler_data"]
    except Exception as e:
        logger.error(f"❌ 無法連接到 MongoDB: {e}")
        return []
    
    # 查詢所有立委名稱
    logger.info("📂 查詢所有立委名稱...")
    legislators = coll.distinct("target", {
        "target_type": "legislator",
        "platform": "youtube",
        "comments_history": {"$exists": True, "$ne": []}
    })
    
    logger.info(f"✅ 找到 {len(legislators)} 個立委")
    
    # 如果啟用，提取所有罷團
    legislator_groups = {}
    if include_groups:
        logger.info("📂 提取所有罷團名稱...")
        legislator_groups = extract_recall_groups_from_mongodb(mongo_uri, db_name)
    
    csv_files = []
    
    # 為每個立委生成 CSV（全部資料）
    for i, legislator in enumerate(legislators, 1):
        logger.info(f"\n{'='*60}")
        logger.info(f"[{i}/{len(legislators)}] 處理立委: {legislator}（全部資料）")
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
    
    client.close()
    
    logger.info(f"\n✅ 完成！共生成 {len(csv_files)} 個 CSV 檔案")
    return csv_files


def main():
    parser = argparse.ArgumentParser(description="生成立委回覆網絡圖專用 CSV 檔案")
    parser.add_argument("--legislator", default=None, help="立委名稱（例如：徐巧芯）")
    parser.add_argument("--group", default=None, help="群組過濾（例如：剷除黑芯）")
    parser.add_argument("--all", action="store_true", help="為所有立委生成 CSV（包括罷團）")
    parser.add_argument("--no-groups", action="store_true", help="生成時不包含罷團 CSV（僅與 --all 一起使用）")
    parser.add_argument("--output-dir", default=None, help="輸出目錄（預設：backend/analytics/legislator_network_yt_data）")
    parser.add_argument("--mongo-uri", default="mongodb://localhost:27017/", help="MongoDB 連線字串")
    parser.add_argument("--db-name", default="legislator_recall", help="MongoDB 資料庫名稱")
    
    args = parser.parse_args()
    
    if args.all:
        # 為所有立委生成（包括罷團）
        csv_files = generate_all_legislators_csv(
            mongo_uri=args.mongo_uri,
            db_name=args.db_name,
            output_dir=args.output_dir,
            include_groups=not args.no_groups
        )
        print(f"\n✅ 完成！共生成 {len(csv_files)} 個 CSV 檔案")
    else:
        # 為單個立委生成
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


