#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
解除被鎖定的記錄
移除 analyzing_by 和 analyzing_started 欄位
"""

import os
import sys
import logging
from datetime import datetime
from pymongo import MongoClient

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s'
)
logger = logging.getLogger(__name__)

class RecordUnlocker:
    """記錄解鎖器"""
    
    def __init__(self):
        self.mongo_client = None
        self.db = None
        self.crawler_data_collection = None
        self.init_mongodb()
    
    def init_mongodb(self):
        """初始化MongoDB連接 - 強制使用本地MongoDB"""
        try:
            # 強制使用本地MongoDB，不使用Atlas
            mongo_uri = 'mongodb://localhost:27017/'
            db_name = 'legislator_recall'
            
            logger.info(f"🔗 UnlockRecords連接本地MongoDB: {mongo_uri}")
            
            self.mongo_client = MongoClient(mongo_uri)
            self.db = self.mongo_client[db_name]
            self.crawler_data_collection = self.db['crawler_data']
            
            logger.info(f"✅ MongoDB連接成功: {db_name}")
            
        except Exception as e:
            logger.error(f"❌ MongoDB連接失敗: {e}")
            self.mongo_client = None
    
    def check_locked_records(self) -> dict:
        """檢查被鎖定的記錄"""
        if not self.mongo_client:
            logger.error("❌ MongoDB未連接，無法檢查")
            return {}
        
        logger.info("🔍 檢查被鎖定的記錄...")
        
        try:
            # 查詢被鎖定的記錄
            locked_query = {
                "analyzing_by": {"$exists": True, "$ne": ""}
            }
            
            locked_count = self.crawler_data_collection.count_documents(locked_query)
            logger.info(f"📊 被鎖定的記錄數: {locked_count:,}")
            
            if locked_count > 0:
                # 按分析批次分組
                pipeline = [
                    {"$match": locked_query},
                    {
                        "$group": {
                            "_id": "$analyzing_by",
                            "count": {"$sum": 1},
                            "sample": {"$first": "$$ROOT"}
                        }
                    },
                    {"$sort": {"count": -1}}
                ]
                
                batch_groups = list(self.crawler_data_collection.aggregate(pipeline))
                
                logger.info(f"📊 分析批次數: {len(batch_groups)}")
                
                for group in batch_groups:
                    batch_id = group['_id']
                    count = group['count']
                    sample = group['sample']
                    started = sample.get('analyzing_started', 'N/A')
                    
                    logger.info(f"  🔒 批次 {batch_id}: {count:,} 條記錄 (開始時間: {started})")
            
            return {
                "locked_count": locked_count,
                "batch_groups": batch_groups if locked_count > 0 else []
            }
            
        except Exception as e:
            logger.error(f"❌ 檢查被鎖定記錄失敗: {e}")
            return {}
    
    def unlock_all_records(self, dry_run: bool = True) -> dict:
        """解除所有被鎖定的記錄"""
        if not self.mongo_client:
            logger.error("❌ MongoDB未連接，無法解鎖")
            return {}
        
        logger.info(f"🔓 開始{'試運行' if dry_run else '實際'}解除所有被鎖定的記錄...")
        
        try:
            # 查詢被鎖定的記錄
            locked_query = {
                "analyzing_by": {"$exists": True, "$ne": ""}
            }
            
            locked_count = self.crawler_data_collection.count_documents(locked_query)
            logger.info(f"📊 被鎖定的記錄數: {locked_count:,}")
            
            if locked_count == 0:
                logger.info("✅ 沒有被鎖定的記錄")
                return {"unlocked_count": 0}
            
            if not dry_run:
                # 實際解除鎖定
                result = self.crawler_data_collection.update_many(
                    locked_query,
                    {
                        "$unset": {
                            "analyzing_by": "",
                            "analyzing_started": ""
                        }
                    }
                )
                
                unlocked_count = result.modified_count
                logger.info(f"✅ 成功解除 {unlocked_count:,} 條記錄的鎖定")
                
                return {
                    "unlocked_count": unlocked_count,
                    "total_locked": locked_count
                }
            else:
                # 試運行
                logger.info(f"🔍 試運行：將解除 {locked_count:,} 條記錄的鎖定")
                return {
                    "unlocked_count": locked_count,
                    "total_locked": locked_count,
                    "dry_run": True
                }
                
        except Exception as e:
            logger.error(f"❌ 解除鎖定失敗: {e}")
            return {}
    
    def unlock_specific_records(self, record_ids: list, dry_run: bool = True) -> dict:
        """解除特定記錄的鎖定"""
        if not self.mongo_client:
            logger.error("❌ MongoDB未連接，無法解鎖")
            return {}
        
        logger.info(f"🔓 開始{'試運行' if dry_run else '實際'}解除特定記錄的鎖定...")
        logger.info(f"📊 目標記錄數: {len(record_ids)}")
        
        try:
            from bson import ObjectId
            
            # 轉換為 ObjectId
            object_ids = []
            for record_id in record_ids:
                try:
                    object_ids.append(ObjectId(record_id))
                except Exception as e:
                    logger.warning(f"⚠️ 無效的記錄ID: {record_id} - {e}")
            
            if not object_ids:
                logger.error("❌ 沒有有效的記錄ID")
                return {"unlocked_count": 0}
            
            # 查詢這些記錄的鎖定狀態
            query = {"_id": {"$in": object_ids}}
            locked_query = {
                "_id": {"$in": object_ids},
                "analyzing_by": {"$exists": True, "$ne": None}
            }
            
            total_count = self.crawler_data_collection.count_documents(query)
            locked_count = self.crawler_data_collection.count_documents(locked_query)
            
            logger.info(f"📊 找到 {total_count} 條記錄，其中 {locked_count} 條被鎖定")
            
            if locked_count == 0:
                logger.info("✅ 沒有被鎖定的記錄")
                return {"unlocked_count": 0}
            
            if not dry_run:
                # 實際解除鎖定
                result = self.crawler_data_collection.update_many(
                    locked_query,
                    {
                        "$unset": {
                            "analyzing_by": "",
                            "analyzing_started": ""
                        }
                    }
                )
                
                unlocked_count = result.modified_count
                logger.info(f"✅ 成功解除 {unlocked_count:,} 條記錄的鎖定")
                
                return {
                    "unlocked_count": unlocked_count,
                    "total_locked": locked_count
                }
            else:
                # 試運行
                logger.info(f"🔍 試運行：將解除 {locked_count:,} 條記錄的鎖定")
                return {
                    "unlocked_count": locked_count,
                    "total_locked": locked_count,
                    "dry_run": True
                }
                
        except Exception as e:
            logger.error(f"❌ 解除特定記錄鎖定失敗: {e}")
            return {}
    
    def unlock_by_batch(self, batch_id: str, dry_run: bool = True) -> dict:
        """按批次解除鎖定"""
        if not self.mongo_client:
            logger.error("❌ MongoDB未連接，無法解鎖")
            return {}
        
        logger.info(f"🔓 開始{'試運行' if dry_run else '實際'}解除批次 {batch_id} 的鎖定...")
        
        try:
            # 查詢該批次的記錄
            batch_query = {"analyzing_by": batch_id}
            locked_count = self.crawler_data_collection.count_documents(batch_query)
            
            logger.info(f"📊 批次 {batch_id} 的記錄數: {locked_count:,}")
            
            if locked_count == 0:
                logger.info("✅ 該批次沒有被鎖定的記錄")
                return {"unlocked_count": 0}
            
            if not dry_run:
                # 實際解除鎖定
                result = self.crawler_data_collection.update_many(
                    batch_query,
                    {
                        "$unset": {
                            "analyzing_by": "",
                            "analyzing_started": ""
                        }
                    }
                )
                
                unlocked_count = result.modified_count
                logger.info(f"✅ 成功解除批次 {batch_id} 的 {unlocked_count:,} 條記錄鎖定")
                
                return {
                    "unlocked_count": unlocked_count,
                    "batch_id": batch_id
                }
            else:
                # 試運行
                logger.info(f"🔍 試運行：將解除批次 {batch_id} 的 {locked_count:,} 條記錄鎖定")
                return {
                    "unlocked_count": locked_count,
                    "batch_id": batch_id,
                    "dry_run": True
                }
                
        except Exception as e:
            logger.error(f"❌ 解除批次鎖定失敗: {e}")
            return {}
    
    def close(self):
        """關閉MongoDB連接"""
        if self.mongo_client:
            self.mongo_client.close()
            logger.info("🔌 MongoDB連接已關閉")

def main():
    """主函數"""
    import argparse
    
    parser = argparse.ArgumentParser(description="解除被鎖定的記錄")
    parser.add_argument('--check', action='store_true', help='檢查被鎖定的記錄')
    parser.add_argument('--unlock-all', action='store_true', help='解除所有被鎖定的記錄')
    parser.add_argument('--unlock-all-dry-run', action='store_true', help='試運行解除所有被鎖定的記錄')
    parser.add_argument('--unlock-ids', nargs='+', help='解除特定記錄ID的鎖定')
    parser.add_argument('--unlock-ids-dry-run', nargs='+', help='試運行解除特定記錄ID的鎖定')
    parser.add_argument('--unlock-batch', type=str, help='解除特定批次的鎖定')
    parser.add_argument('--unlock-batch-dry-run', type=str, help='試運行解除特定批次的鎖定')
    
    args = parser.parse_args()
    
    unlocker = RecordUnlocker()
    
    try:
        if args.check:
            logger.info("🔍 檢查被鎖定的記錄...")
            result = unlocker.check_locked_records()
            
            if result:
                logger.info("=" * 60)
                logger.info("📊 被鎖定記錄檢查結果")
                logger.info("=" * 60)
                logger.info(f"被鎖定記錄數: {result['locked_count']:,}")
                
                if result['batch_groups']:
                    logger.info("📊 按批次統計:")
                    for group in result['batch_groups']:
                        batch_id = group['_id']
                        count = group['count']
                        logger.info(f"  {batch_id}: {count:,} 條記錄")
        
        elif args.unlock_all:
            logger.info("🔓 解除所有被鎖定的記錄...")
            result = unlocker.unlock_all_records(dry_run=False)
            if result:
                logger.info(f"解鎖結果: 已解除 {result['unlocked_count']:,} 條記錄的鎖定")
        
        elif args.unlock_all_dry_run:
            logger.info("🔍 試運行解除所有被鎖定的記錄...")
            result = unlocker.unlock_all_records(dry_run=True)
            if result:
                logger.info(f"試運行結果: 將解除 {result['unlocked_count']:,} 條記錄的鎖定")
        
        elif args.unlock_ids:
            logger.info(f"🔓 解除特定記錄的鎖定: {args.unlock_ids}")
            result = unlocker.unlock_specific_records(args.unlock_ids, dry_run=False)
            if result:
                logger.info(f"解鎖結果: 已解除 {result['unlocked_count']:,} 條記錄的鎖定")
        
        elif args.unlock_ids_dry_run:
            logger.info(f"🔍 試運行解除特定記錄的鎖定: {args.unlock_ids_dry_run}")
            result = unlocker.unlock_specific_records(args.unlock_ids_dry_run, dry_run=True)
            if result:
                logger.info(f"試運行結果: 將解除 {result['unlocked_count']:,} 條記錄的鎖定")
        
        elif args.unlock_batch:
            logger.info(f"🔓 解除批次 {args.unlock_batch} 的鎖定...")
            result = unlocker.unlock_by_batch(args.unlock_batch, dry_run=False)
            if result:
                logger.info(f"解鎖結果: 已解除 {result['unlocked_count']:,} 條記錄的鎖定")
        
        elif args.unlock_batch_dry_run:
            logger.info(f"🔍 試運行解除批次 {args.unlock_batch_dry_run} 的鎖定...")
            result = unlocker.unlock_by_batch(args.unlock_batch_dry_run, dry_run=True)
            if result:
                logger.info(f"試運行結果: 將解除 {result['unlocked_count']:,} 條記錄的鎖定")
        
        else:
            logger.info("請指定操作：")
            logger.info("  --check                          檢查被鎖定的記錄")
            logger.info("  --unlock-all-dry-run            試運行解除所有被鎖定的記錄")
            logger.info("  --unlock-all                    解除所有被鎖定的記錄")
            logger.info("  --unlock-ids-dry-run ID1 ID2    試運行解除特定記錄ID的鎖定")
            logger.info("  --unlock-ids ID1 ID2            解除特定記錄ID的鎖定")
            logger.info("  --unlock-batch-dry-run BATCH_ID 試運行解除特定批次的鎖定")
            logger.info("  --unlock-batch BATCH_ID         解除特定批次的鎖定")
            logger.info("")
            logger.info("範例：")
            logger.info("  python unlock_records.py --check")
            logger.info("  python unlock_records.py --unlock-all-dry-run")
            logger.info("  python unlock_records.py --unlock-all")
            logger.info("  python unlock_records.py --unlock-ids 6886f2a52614cb4a87de8332 6886f5142614cb4a87df66b2")
            logger.info("  python unlock_records.py --unlock-batch 1760504188_37508_legislator")
    
    finally:
        unlocker.close()

if __name__ == "__main__":
    main()
