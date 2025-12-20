#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
從臨時檔案更新 MongoDB

讀取 backend/temp 目錄中的批次結果檔案，將分析結果更新到 MongoDB

用法：
    python update_mongodb_from_temp_files.py [--target TARGET] [--dry-run]
"""

import os
import sys
import json
import argparse
import logging
import re
from pathlib import Path
from typing import Dict, List, Any
from datetime import datetime
from pymongo import MongoClient
from pymongo.errors import BulkWriteError

# 添加當前目錄到路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
backend_dir = os.path.dirname(current_dir)
sys.path.insert(0, backend_dir)

# 直接實現 read_json_file，避免依賴複雜的導入鏈
def read_json_file(file_path: str, default: List = None) -> List[Dict]:
    """
    安全讀取JSON檔案
    
    Args:
        file_path: 檔案路徑
        default: 檔案不存在時的預設值
        
    Returns:
        JSON數據列表
    """
    if default is None:
        default = []
    
    if not os.path.exists(file_path):
        return default
    
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            if isinstance(data, list):
                return data
            elif isinstance(data, dict):
                return [data]
            else:
                return default
    except (json.JSONDecodeError, IOError) as e:
        logger.warning(f"⚠️  讀取 {file_path} 失敗: {e}")
        return default

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s'
)
logger = logging.getLogger(__name__)


def parse_batch_filename(filename: str) -> tuple[str, int]:
    """
    解析批次檔案名稱，提取 target 和 batch_index
    
    範例：丁學忠_batch_0.json -> ("丁學忠", 0)
    """
    match = re.match(r'(.+?)_batch_(\d+)\.json', filename)
    if match:
        return match.group(1), int(match.group(2))
    return None, None


def update_mongodb_from_temp_files(
    temp_dir: str,
    mongo_uri: str = 'mongodb://localhost:27017/',
    db_name: str = 'legislator_recall',
    collection_name: str = 'crawler_data',
    target: str = None,
    dry_run: bool = False
) -> Dict[str, Any]:
    """
    從臨時檔案更新 MongoDB
    
    Args:
        temp_dir: 臨時檔案目錄
        mongo_uri: MongoDB 連線字串
        db_name: 資料庫名稱
        collection_name: Collection 名稱
        target: 目標名稱（可選，如果指定則只處理該目標的檔案）
        dry_run: 是否為試運行模式（不實際寫入）
        
    Returns:
        Dict: 更新結果統計
    """
    try:
        client = MongoClient(mongo_uri)
        db = client[db_name]
        collection = db[collection_name]
        
        # 讀取所有批次檔案
        temp_files = []
        for filename in os.listdir(temp_dir):
            if not filename.endswith('.json'):
                continue
            if '_batch_' not in filename:
                continue
            
            parsed_target, batch_index = parse_batch_filename(filename)
            if not parsed_target:
                continue
            
            # 如果指定了 target，只處理該目標的檔案
            if target and parsed_target != target:
                continue
            
            temp_files.append((filename, parsed_target, batch_index))
        
        # 按 target 和 batch_index 排序
        temp_files.sort(key=lambda x: (x[1], x[2]))
        
        logger.info(f"📋 找到 {len(temp_files)} 個批次檔案")
        
        total_updated = 0
        total_failed = 0
        target_stats = {}
        
        # 處理每個批次檔案
        for filename, parsed_target, batch_index in temp_files:
            file_path = os.path.join(temp_dir, filename)
            
            try:
                results = read_json_file(file_path)
                if not results:
                    logger.warning(f"⚠️  {filename} 為空或無法讀取")
                    continue
                
                logger.info(f"📄 處理 {filename}: {len(results)} 筆結果")
                
                # 統計該 target 的結果
                if parsed_target not in target_stats:
                    target_stats[parsed_target] = {
                        'total': 0,
                        'updated': 0,
                        'failed': 0
                    }
                
                target_stats[parsed_target]['total'] += len(results)
                
                # 更新 MongoDB
                for result in results:
                    user_name = result.get('user_name', '')
                    label = result.get('Label', '')
                    emotion = result.get('Emotion', '')
                    error = result.get('error')
                    
                    if not user_name or not label or error:
                        target_stats[parsed_target]['failed'] += 1
                        total_failed += 1
                        continue
                    
                    # 查詢該用戶在該 target 下的所有記錄
                    query = {
                        "user_name": user_name,
                        "target": parsed_target
                    }
                    
                    if not dry_run:
                        update_result = collection.update_many(
                            query,
                            {
                                "$set": {
                                    "情感標籤": label,
                                    "情緒": emotion,
                                    "need_reRun": False,
                                    "updated_at": datetime.now()
                                }
                            }
                        )
                        
                        if update_result.modified_count > 0:
                            target_stats[parsed_target]['updated'] += update_result.modified_count
                            total_updated += update_result.modified_count
                            logger.debug(f"  ✅ 更新 {user_name} ({parsed_target}): {update_result.modified_count} 筆記錄")
                        else:
                            # 沒有找到記錄
                            logger.debug(f"  ⚠️  用戶 {user_name} 在 {parsed_target} 下沒有找到記錄")
                            target_stats[parsed_target]['failed'] += 1
                            total_failed += 1
                    else:
                        # 試運行模式，只統計
                        count = collection.count_documents(query)
                        if count > 0:
                            target_stats[parsed_target]['updated'] += count
                            total_updated += count
                        else:
                            target_stats[parsed_target]['failed'] += 1
                            total_failed += 1
                
                logger.info(f"  ✅ {filename}: 更新完成")
                
            except Exception as e:
                logger.error(f"  ❌ {filename} 處理失敗: {e}")
                total_failed += 1
        
        # 輸出統計
        logger.info("=" * 60)
        logger.info("📊 更新結果統計:")
        logger.info(f"  總更新記錄數: {total_updated}")
        logger.info(f"  總失敗記錄數: {total_failed}")
        logger.info("")
        logger.info("按目標統計:")
        for target_name, stats in sorted(target_stats.items()):
            logger.info(f"  {target_name}:")
            logger.info(f"    總結果數: {stats['total']}")
            logger.info(f"    更新成功: {stats['updated']}")
            logger.info(f"    更新失敗: {stats['failed']}")
        logger.info("=" * 60)
        
        return {
            'total_updated': total_updated,
            'total_failed': total_failed,
            'target_stats': target_stats
        }
        
    except Exception as e:
        logger.error(f"❌ 更新失敗: {e}")
        raise
    finally:
        if 'client' in locals():
            client.close()


def main():
    parser = argparse.ArgumentParser(description='從臨時檔案更新 MongoDB')
    parser.add_argument('--target', type=str, help='目標名稱（可選，只處理該目標的檔案）')
    parser.add_argument('--dry-run', action='store_true', help='試運行模式（不實際寫入）')
    parser.add_argument('--temp-dir', type=str, default=None, help='臨時檔案目錄（預設: backend/temp）')
    parser.add_argument('--mongo-uri', type=str, default='mongodb://localhost:27017/', help='MongoDB 連線字串')
    parser.add_argument('--db-name', type=str, default='legislator_recall', help='資料庫名稱')
    parser.add_argument('--collection', type=str, default='crawler_data', help='Collection 名稱')
    
    args = parser.parse_args()
    
    # 確定臨時檔案目錄
    if args.temp_dir:
        temp_dir = args.temp_dir
    else:
        current_dir = os.path.dirname(os.path.abspath(__file__))
        backend_dir = os.path.dirname(current_dir)
        temp_dir = os.path.join(backend_dir, 'temp')
    
    if not os.path.exists(temp_dir):
        logger.error(f"❌ 臨時檔案目錄不存在: {temp_dir}")
        sys.exit(1)
    
    logger.info("🚀 開始從臨時檔案更新 MongoDB...")
    if args.dry_run:
        logger.info("🔍 [試運行模式] 不會實際寫入資料庫")
    
    logger.info(f"📁 臨時檔案目錄: {temp_dir}")
    
    try:
        result = update_mongodb_from_temp_files(
            temp_dir=temp_dir,
            mongo_uri=args.mongo_uri,
            db_name=args.db_name,
            collection_name=args.collection,
            target=args.target,
            dry_run=args.dry_run
        )
        
        if args.dry_run:
            logger.info(f"🔍 [試運行模式] 預計更新 {result['total_updated']} 筆記錄")
        else:
            logger.info(f"✅ 完成！更新了 {result['total_updated']} 筆記錄")
        
    except Exception as e:
        logger.error(f"❌ 執行失敗: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == '__main__':
    main()

