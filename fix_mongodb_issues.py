#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
修復 MongoDB 問題
1. 移除重複數據
2. 為沒有日期的記錄添加日期
"""

from pymongo import MongoClient
from pymongo.operations import UpdateOne
from datetime import datetime, timedelta
import logging
import os
import json

# 設置日誌
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def fix_mongodb_issues():
    """修復 MongoDB 問題"""
    client = MongoClient('mongodb://localhost:27017/')
    db = client.legislator_recall
    collection = db.crawler_data
    
    logger.info("=== 開始修復 MongoDB 問題 ===")
    
    # 0. 載入備份數據
    logger.info("載入備份數據以獲取正確的日期...")
    backup_data = load_backup_data()
    logger.info(f"載入了 {len(backup_data)} 個立委的備份數據")
    
    # 統計備份數據總量
    total_backup_records = sum(len(records) for records in backup_data.values())
    logger.info(f"備份數據總記錄數: {total_backup_records:,}")
    
    # 1. 檢查當前狀態
    total = collection.count_documents({})
    has_date = collection.count_documents({'日期': {'$exists': True, '$ne': None, '$ne': ''}})
    no_date = total - has_date
    
    logger.info(f"修復前狀態:")
    logger.info(f"  總記錄數: {total:,}")
    logger.info(f"  有日期的記錄: {has_date:,} ({has_date/total*100:.1f}%)")
    logger.info(f"  沒有日期的記錄: {no_date:,} ({no_date/total*100:.1f}%)")
    
    # 2. 移除重複數據
    logger.info("\n=== 步驟1: 移除重複數據 ===")
    
    # 使用聚合管道找到重複數據
    pipeline = [
        {'$group': {
            '_id': {'user_name': '$user_name', '留言內容': '$留言內容', 'target': '$target'},
            'count': {'$sum': 1},
            'records': {'$push': {
                'id': '$_id',
                'last_updated': '$last_updated'
            }}
        }},
        {'$match': {'count': {'$gt': 1}}}
    ]
    
    duplicates = list(collection.aggregate(pipeline, allowDiskUse=True))
    logger.info(f"找到 {len(duplicates)} 組重複數據")
    
    removed_count = 0
    for group in duplicates:
        records = group['records']
        # 按 last_updated 排序，保留最新的
        def get_sort_key(record):
            last_updated = record.get('last_updated')
            if last_updated is None:
                return datetime.min
            if isinstance(last_updated, str):
                try:
                    return datetime.fromisoformat(last_updated.replace('Z', '+00:00'))
                except:
                    return datetime.min
            return last_updated
        
        records.sort(key=get_sort_key, reverse=True)
        
        # 要刪除的記錄ID
        ids_to_remove = [r['id'] for r in records[1:]]
        
        if ids_to_remove:
            result = collection.delete_many({'_id': {'$in': ids_to_remove}})
            removed_count += result.deleted_count
            logger.info(f"  移除 {result.deleted_count} 條重複記錄 (用戶: {group['_id']['user_name']})")
    
    logger.info(f"重複數據清理完成！總共刪除 {removed_count} 條重複記錄")
    
    # 3. 更新缺失的日期
    logger.info("\n=== 步驟2: 更新缺失的日期 ===")
    
    # 找到沒有日期的記錄
    no_date_query = {'日期': {'$exists': False}}
    no_date_count = collection.count_documents(no_date_query)
    logger.info(f"需要更新日期的記錄: {no_date_count:,}")
    
    if no_date_count > 0:
        # 批次更新
        batch_size = 1000
        updated_count = 0
        skip = 0
        match_stats = {'found': 0, 'not_found': 0}
        
        while skip < no_date_count:
            records = list(collection.find(no_date_query).skip(skip).limit(batch_size))
            
            if not records:
                break
            
            # 準備批次更新
            bulk_operations = []
            current_time = datetime.now()
            
            for record in records:
                # 從備份數據中推斷正確的日期
                date_value = infer_date_from_backup(record, backup_data, current_time, match_stats)
                
                # 使用與 fast_mongodb_updater.py 相同的更新邏輯
                bulk_operations.append(
                    UpdateOne(
                        {'_id': record['_id']},
                        {
                            '$set': {
                                '日期': date_value,
                                'last_updated': current_time.isoformat()
                            },
                            '$unset': {
                                'normalized_date': 1,
                                'original_date': 1,
                                'source': 1,
                                'data_source': 1,
                                'stance': 1,
                                '標題': 1
                            }
                        }
                    )
                )
            
            # 執行批次更新
            if bulk_operations:
                result = collection.bulk_write(bulk_operations)
                updated_count += result.modified_count
                logger.info(f"  已更新 {result.modified_count} 條記錄 (進度: {skip + len(records)}/{no_date_count})")
            
            skip += batch_size
        
        logger.info(f"日期更新完成！總共更新了 {updated_count} 條記錄")
        logger.info(f"匹配統計: 找到 {match_stats['found']:,} 條，未找到 {match_stats['not_found']:,} 條")
    else:
        logger.info("沒有需要更新日期的記錄")
    
    # 4. 顯示修復後狀態
    total_after = collection.count_documents({})
    has_date_after = collection.count_documents({'日期': {'$exists': True, '$ne': None, '$ne': ''}})
    no_date_after = total_after - has_date_after
    
    logger.info(f"\n=== 修復後狀態 ===")
    logger.info(f"  總記錄數: {total_after:,}")
    logger.info(f"  有日期的記錄: {has_date_after:,} ({has_date_after/total_after*100:.1f}%)")
    logger.info(f"  沒有日期的記錄: {no_date_after:,} ({no_date_after/total_after*100:.1f}%)")
    logger.info(f"  移除重複記錄: {removed_count:,}")
    logger.info(f"  更新日期記錄: {no_date_count - no_date_after:,}")
    
    # 跳過索引創建
    logger.info("\n=== 跳過索引創建 ===")
    
    client.close()
    logger.info("\n🎉 MongoDB 修復完成！")

def load_backup_data():
    """載入備份數據以獲取正確的日期"""
    backup_data = {}
    
    # 載入 alldata 備份
    alldata_dir = "backups/alldata_history/alldata"
    if os.path.exists(alldata_dir):
        for filename in os.listdir(alldata_dir):
            if filename.endswith('.json'):
                legislator_name = filename.replace('.json', '')
                filepath = os.path.join(alldata_dir, filename)
                try:
                    with open(filepath, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                        backup_data[legislator_name] = data
                except Exception as e:
                    logger.warning(f"無法載入備份數據 {filepath}: {e}")
    
    # 載入 processed_history 備份
    processed_dir = "backups/CRAWLER_HISTORY/processed_history"
    if os.path.exists(processed_dir):
        for filename in os.listdir(processed_dir):
            if filename.endswith('_gemini_format.json'):
                legislator_name = filename.replace('_gemini_format.json', '')
                filepath = os.path.join(processed_dir, filename)
                try:
                    with open(filepath, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                        if legislator_name not in backup_data:
                            backup_data[legislator_name] = []
                        # 將 gemini_format 轉換為 alldata 格式
                        for user_id, user_data in data.items():
                            for comment in user_data.get('comments', []):
                                backup_data[legislator_name].append({
                                    '用戶': user_id,
                                    '留言內容': comment.get('留言內容', ''),
                                    '日期': comment.get('日期', ''),
                                    'source': comment.get('source', ''),
                                    '標題': comment.get('標題', '')
                                })
                except Exception as e:
                    logger.warning(f"無法載入備份數據 {filepath}: {e}")
    
    return backup_data

def infer_date_from_backup(record, backup_data, current_time, match_stats=None):
    """從備份數據中推斷正確的日期"""
    user_name = record.get('user_name', '')
    target = record.get('target', '')
    content = record.get('留言內容', '')
    platform = record.get('platform', '')
    
    # 在備份數據中查找匹配的記錄
    if target in backup_data:
        for backup_record in backup_data[target]:
            # 只匹配用戶名和留言內容，不匹配平台
            if (backup_record.get('用戶', '') == user_name and 
                backup_record.get('留言內容', '') == content):
                backup_date = backup_record.get('日期', '')
                if backup_date and backup_date != '':
                    if match_stats:
                        match_stats['found'] += 1
                    return backup_date
    
    if match_stats:
        match_stats['not_found'] += 1
    
    # 如果找不到匹配的備份記錄，使用原有邏輯
    last_updated = record.get('last_updated')
    
    # 如果有 last_updated，使用它作為基準
    if last_updated:
        if isinstance(last_updated, str):
            try:
                last_updated = datetime.fromisoformat(last_updated.replace('Z', '+00:00'))
            except:
                pass
        
        if isinstance(last_updated, datetime):
            return last_updated.strftime('%Y-%m-%d')
    
    # 根據平台推斷
    if platform == 'threads':
        return current_time.strftime('%Y-%m-%d')
    elif platform == 'ptt':
        estimated_date = current_time - timedelta(days=30)
        return estimated_date.strftime('%Y-%m-%d')
    elif platform == 'yt':
        estimated_date = current_time - timedelta(days=60)
        return estimated_date.strftime('%Y-%m-%d')
    elif platform in ['fb', 'facebook']:
        estimated_date = current_time - timedelta(days=45)
        return estimated_date.strftime('%Y-%m-%d')
    else:
        return current_time.strftime('%Y-%m-%d')

if __name__ == "__main__":
    fix_mongodb_issues()
