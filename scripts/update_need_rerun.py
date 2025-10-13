#!/usr/bin/env python3
# -*- coding: utf-8 -*-

"""
更新 MongoDB crawler_data 集合中 need_reRun 字段
將有情感標籤和情緒的記錄的 need_reRun 設為 False
"""

import pymongo
from datetime import datetime
import logging

# 設定日誌
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def update_need_rerun():
    """更新 need_reRun 字段"""
    
    # MongoDB 連接設定
    MONGODB_URI = "mongodb://localhost:27017/"
    DATABASE_NAME = "legislator_recall"
    COLLECTION_NAME = "crawler_data"
    
    try:
        # 連接 MongoDB
        logger.info("🔗 連接 MongoDB...")
        client = pymongo.MongoClient(MONGODB_URI)
        db = client[DATABASE_NAME]
        collection = db[COLLECTION_NAME]
        
        # 查詢有情感標籤和情緒的記錄
        query = {
            "$and": [
                {
                    "$or": [
                        {"情感標籤": {"$exists": True, "$ne": None, "$ne": ""}},
                        {"情緒": {"$exists": True, "$ne": None, "$ne": ""}}
                    ]
                },
                {
                    "$or": [
                        {"need_reRun": True},
                        {"need_reRun": {"$exists": False}},
                        {"need_reRun": None},
                        {"need_reRun": ""}
                    ]
                }
            ]
        }
        
        # 先查詢符合條件的記錄數量
        count = collection.count_documents(query)
        logger.info(f"📊 找到 {count} 筆需要更新的記錄")
        
        if count == 0:
            logger.info("✅ 沒有需要更新的記錄")
            return
        
        # 更新 need_reRun 為 False
        update_result = collection.update_many(
            query,
            {
                "$set": {
                    "need_reRun": False,
                    "updated_at": datetime.now().isoformat()
                }
            }
        )
        
        logger.info(f"✅ 成功更新 {update_result.modified_count} 筆記錄")
        logger.info(f"📝 匹配到 {update_result.matched_count} 筆記錄")
        
        # 驗證更新結果
        remaining_count = collection.count_documents({
            "$and": [
                {
                    "$or": [
                        {"情感標籤": {"$exists": True, "$ne": None, "$ne": ""}},
                        {"情緒": {"$exists": True, "$ne": None, "$ne": ""}}
                    ]
                },
                {
                    "$or": [
                        {"need_reRun": True},
                        {"need_reRun": {"$exists": False}},
                        {"need_reRun": None},
                        {"need_reRun": ""}
                    ]
                }
            ]
        })
        
        logger.info(f"🔍 更新後仍有 {remaining_count} 筆記錄需要重新分析")
        
        # 顯示一些統計信息
        total_with_sentiment = collection.count_documents({
            "$or": [
                {"情感標籤": {"$exists": True, "$ne": None, "$ne": ""}},
                {"情緒": {"$exists": True, "$ne": None, "$ne": ""}}
            ]
        })
        
        total_with_need_rerun_false = collection.count_documents({
            "need_reRun": False
        })
        
        logger.info(f"📈 總計有情感標籤或情緒的記錄: {total_with_sentiment}")
        logger.info(f"📈 總計 need_reRun=False 的記錄: {total_with_need_rerun_false}")
        
    except Exception as e:
        logger.error(f"❌ 更新失敗: {e}")
        import traceback
        traceback.print_exc()
    
    finally:
        # 關閉連接
        if 'client' in locals():
            client.close()
            logger.info("🔌 MongoDB 連接已關閉")

if __name__ == "__main__":
    print("🚀 開始更新 need_reRun 字段...")
    update_need_rerun()
    print("✅ 更新完成！")
