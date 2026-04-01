#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
將 final_data/legislator/*.json 的情感標籤推送到 MongoDB crawler_data
支援格式：[{使用者, 情感標籤, 平台, 立委, ...}]
"""

import os
import sys
import json
import argparse
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pymongo import MongoClient
from pymongo import UpdateOne
from pymongo.errors import ServerSelectionTimeoutError
from datetime import datetime

MONGO_URI = "mongodb://localhost:27017/"
DB_NAME = "legislator_recall"
BULK_BATCH_SIZE = 500

def get_final_data_dir(base_dir):
    return Path(base_dir) / "crawler" / "processed" / "final_data"


def push_final_data_to_mongodb(base_dir: str = ".", target_type: str = "legislator", targets: list = None) -> dict:
    """
    讀取 final_data/{target_type}/*.json，將情感標籤更新到 MongoDB crawler_data
    優化：每個 target 一次 find 預載 + bulk_write 批次更新，取代逐筆 update_one
    """
    base_dir = Path(base_dir).resolve()
    data_dir = get_final_data_dir(base_dir) / target_type
    if not data_dir.exists():
        return {"error": f"目錄不存在: {data_dir}"}

    print("連線 MongoDB...", flush=True)
    try:
        client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=3000)
        client.admin.command("ping")
    except ServerSelectionTimeoutError:
        return {"error": "無法連線 MongoDB（localhost:27017），請確認已啟動 mongod"}
    print("MongoDB 連線成功，開始處理...", flush=True)

    coll = client[DB_NAME]["crawler_data"]
    stats = {"files": 0, "records": 0, "updated": 0, "not_found": 0, "errors": []}
    json_files = sorted(data_dir.glob("*.json"))
    if targets:
        json_files = [f for f in json_files if f.stem in targets]

    now = datetime.utcnow()

    for json_path in json_files:
        target_name = json_path.stem
        try:
            with open(json_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            stats["errors"].append(f"{target_name}: 讀取失敗 {e}")
            continue

        if not isinstance(data, list):
            stats["errors"].append(f"{target_name}: 格式錯誤（應為陣列）")
            continue

        stats["files"] += 1
        existing = list(coll.find({"target": target_name}, {"_id": 1, "user_name": 1, "platform": 1}))
        by_user_platform = {(d["user_name"], (d.get("platform") or "").lower()): d["_id"] for d in existing}
        by_user = {d["user_name"]: d["_id"] for d in existing}

        ops = []
        for item in data:
            user_name = item.get("使用者", "").strip()
            sentiment = item.get("情感標籤", "").strip()
            platform = (item.get("平台", "ptt") or "ptt").strip().lower()

            if not user_name or not sentiment:
                continue
            stats["records"] += 1

            doc_id = by_user_platform.get((user_name, platform)) or by_user.get(user_name)
            if doc_id is None:
                stats["not_found"] += 1
                continue

            ops.append(UpdateOne(
                {"_id": doc_id},
                {"$set": {"情感標籤": sentiment, "need_reRun": False, "last_updated": now}},
            ))

        if ops:
            for i in range(0, len(ops), BULK_BATCH_SIZE):
                batch = ops[i : i + BULK_BATCH_SIZE]
                result = coll.bulk_write(batch, ordered=False)
                stats["updated"] += result.modified_count

    client.close()
    return stats


def main():
    print("push_final_data_to_mongodb 啟動中...", flush=True)
    parser = argparse.ArgumentParser(description="將 final_data 情感標籤推送到 MongoDB")
    parser.add_argument("--base-dir", default=".", help="backend 根目錄")
    parser.add_argument("--target-type", default="legislator", choices=["legislator", "politician", "event"])
    parser.add_argument("targets", nargs="*", help="指定立委（不指定則處理全部）")
    args = parser.parse_args()
    base_dir = Path(args.base_dir).resolve()
    if base_dir.name == "scripts":
        base_dir = base_dir.parent

    stats = push_final_data_to_mongodb(str(base_dir), args.target_type, args.targets or None)
    if "error" in stats:
        print(f"❌ {stats['error']}")
        sys.exit(1)
    print(f"📁 處理檔案: {stats['files']}")
    print(f"📝 紀錄數: {stats['records']}")
    print(f"✅ 更新數: {stats['updated']}")
    if stats["not_found"] > 0:
        print(f"⚠️ 找不到匹配: {stats['not_found']}")
    for e in stats["errors"][:10]:
        print(f"  ❌ {e}")
    if len(stats["errors"]) > 10:
        print(f"  ... 共 {len(stats['errors'])} 個錯誤")


if __name__ == "__main__":
    main()
