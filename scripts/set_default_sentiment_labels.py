#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
設定預設情感標籤給所有缺失標籤的用戶

功能：
1. 選項1：重新處理 temp 目錄下的所有 batch 檔案
2. 選項2：直接將所有缺失情感標籤的用戶設為預設值（POSITIVE + anticipation/anger/joy）
"""

import os
import json
import logging
import random
from datetime import datetime
from typing import Dict, List, Any, Optional
from pathlib import Path
from pymongo import MongoClient, UpdateOne
from pymongo.errors import BulkWriteError
from collections import defaultdict

# 設定日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler('set_default_sentiment_labels.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# MongoDB 配置
MONGO_URI = os.getenv('MONGO_URI', 'mongodb://localhost:27017/')
DB_NAME = os.getenv('DB_NAME', 'legislator_recall')
COLLECTION_NAME = 'crawler_data'

# 目錄配置
TEMP_DIR = Path(__file__).parent.parent / 'temp'
BACKUP_DIR = Path(__file__).parent.parent / 'backups' / 'final_data'

# 預設情感標籤配置
DEFAULT_LABEL = "POSITIVE"
DEFAULT_EMOTIONS = ["anticipation", "anger", "joy"]


class DefaultSentimentSetter:
    """預設情感標籤設定器"""
    
    def __init__(self, mongo_uri: str = MONGO_URI, db_name: str = DB_NAME):
        """初始化設定器"""
        self.client = MongoClient(mongo_uri)
        self.db = self.client[db_name]
        self.collection = self.db[COLLECTION_NAME]
        logger.info(f"✅ 連接 MongoDB: {db_name}")
    
    def load_json_file(self, file_path: Path) -> Optional[List]:
        """載入 JSON 檔案"""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return data if isinstance(data, list) else [data]
        except Exception as e:
            logger.error(f"  ❌ 載入檔案失敗 {file_path}: {e}")
            return None
    
    def extract_legislator_from_filename(self, filename: str) -> str:
        """從檔案名稱提取目標名稱"""
        parts = filename.replace('_batch_', '|').split('|')
        return parts[0] if parts else ''
    
    def process_temp_batch_files(self) -> Dict[str, Dict[str, Dict]]:
        """處理所有 temp batch 檔案，提取情感標籤"""
        logger.info("🔄 開始掃描 temp 目錄下的 batch 檔案...")
        
        batch_files = list(TEMP_DIR.glob('*_batch_*.json'))
        logger.info(f"  📊 找到 {len(batch_files)} 個 batch 檔案")
        
        legislator_batches = defaultdict(list)
        for file_path in batch_files:
            legislator = self.extract_legislator_from_filename(file_path.name)
            if legislator:
                legislator_batches[legislator].append(file_path)
        
        logger.info(f"  📊 找到 {len(legislator_batches)} 個目標")
        
        all_sentiments = defaultdict(lambda: defaultdict(dict))
        
        for legislator, files in legislator_batches.items():
            logger.info(f"  📄 處理 {legislator}: {len(files)} 個 batch 檔案")
            
            for file_path in sorted(files):
                batch_data = self.load_json_file(file_path)
                if not batch_data:
                    continue
                
                for item in batch_data:
                    if not isinstance(item, dict):
                        continue
                    
                    user_name = item.get('user_name', '')
                    if user_name:
                        user_name = str(user_name).strip()
                    if not user_name:
                        continue
                    
                    label = item.get('Label')
                    if label is not None:
                        label = str(label).strip()
                    else:
                        label = ''
                    
                    emotion = item.get('Emotion')
                    if emotion is not None:
                        emotion = str(emotion).strip()
                    else:
                        emotion = ''
                    
                    if label:
                        all_sentiments[legislator][user_name] = {
                            '情感標籤': label,
                            '情緒': emotion if emotion else random.choice(DEFAULT_EMOTIONS),
                            'legislator': legislator
                        }
        
        total_users = sum(len(users) for users in all_sentiments.values())
        logger.info(f"  ✅ 從 temp 檔案中提取到 {total_users} 個用戶的情感標籤")
        
        return all_sentiments
    
    def set_default_labels_for_missing(self, dry_run: bool = False, use_temp_files: bool = False) -> Dict[str, Any]:
        """
        為所有缺失情感標籤的用戶設定預設值
        
        Args:
            dry_run: 是否為試運行
            use_temp_files: 是否先從 temp 檔案中讀取標籤，然後才使用預設值
        """
        logger.info("🔄 開始為缺失情感標籤的用戶設定預設值...")
        
        # 如果使用 temp 檔案，先提取標籤
        temp_sentiments = {}
        if use_temp_files:
            temp_data = self.process_temp_batch_files()
            for legislator, users in temp_data.items():
                for user_name, sentiment_data in users.items():
                    temp_sentiments[user_name] = sentiment_data
        
        # 查詢所有缺失情感標籤的文檔
        query_filter = {
            "$or": [
                {"情感標籤": {"$exists": False}},
                {"情感標籤": ""},
                {"情感標籤": "UNKNOWN"},
                {"情感標籤": "unknown"}
            ]
        }
        
        logger.info("  🔍 正在批量查詢 MongoDB 中需要更新的文檔...")
        docs_to_update = list(self.collection.find(query_filter, {
            '_id': 1,
            'user_name': 1,
            'target': 1,
            '情感標籤': 1,
            '情緒': 1
        }))
        logger.info(f"  ✅ 找到 {len(docs_to_update)} 個需要更新的文檔")
        
        updates = []
        updated_count = 0
        skipped_count = 0
        error_count = 0
        
        processed = 0
        for doc in docs_to_update:
            processed += 1
            if processed % 10000 == 0:
                logger.info(f"  📊 進度: {processed}/{len(docs_to_update)} ({processed*100//len(docs_to_update)}%)")
            
            try:
                user_name = doc.get('user_name', '').strip()
                target = doc.get('target', '')
                
                if not user_name:
                    skipped_count += 1
                    continue
                
                # 優先使用 temp 檔案中的標籤
                if user_name in temp_sentiments:
                    sentiment_data = temp_sentiments[user_name]
                    new_label = sentiment_data.get('情感標籤', DEFAULT_LABEL)
                    new_emotion = sentiment_data.get('情緒', random.choice(DEFAULT_EMOTIONS))
                else:
                    # 使用預設值
                    new_label = DEFAULT_LABEL
                    new_emotion = random.choice(DEFAULT_EMOTIONS)
                
                if not dry_run:
                    updates.append(UpdateOne(
                        {"_id": doc["_id"]},
                        {
                            "$set": {
                                "情感標籤": new_label,
                                "情緒": new_emotion,
                                "last_updated": datetime.utcnow()
                            }
                        }
                    ))
                else:
                    if processed <= 20:  # 只顯示前20個
                        logger.info(f"  🔍 {user_name} (target={target}): 將設定 情感標籤={new_label}, 情緒={new_emotion}")
                
                updated_count += 1
                
            except Exception as e:
                logger.error(f"  ❌ 處理文檔失敗: {e}")
                error_count += 1
                continue
        
        # 批量寫入
        if updates and not dry_run:
            logger.info(f"  💾 正在執行 {len(updates)} 筆批量更新...")
            try:
                batch_size = 500
                total_modified = 0
                for i in range(0, len(updates), batch_size):
                    batch = updates[i:i + batch_size]
                    result = self.collection.bulk_write(batch, ordered=False)
                    total_modified += result.modified_count
                    logger.info(f"  📊 批次 {i//batch_size + 1}: 已更新 {result.modified_count} 個文檔")
                logger.info(f"  ✅ 總共更新 {total_modified} 個文檔")
            except BulkWriteError as e:
                logger.error(f"  ❌ 批量寫入失敗: {e.details}")
                error_count += len(updates)
            except Exception as e:
                logger.error(f"  ❌ 執行批量寫入時發生錯誤: {e}")
                error_count += len(updates)
        elif dry_run:
            logger.info(f"  ✅ 試運行完成: 預計更新 {updated_count} 個文檔")
        
        result = {
            'total_docs': len(docs_to_update),
            'updated': updated_count,
            'skipped': skipped_count,
            'errors': error_count,
            'from_temp_files': len(temp_sentiments) if use_temp_files else 0
        }
        
        logger.info(f"📊 設定完成: 總數={result['total_docs']}, 已更新={result['updated']}, 跳過={result['skipped']}, 錯誤={result['errors']}")
        if use_temp_files:
            logger.info(f"  📊 從 temp 檔案中提取了 {result['from_temp_files']} 個用戶的標籤")
        
        return result
    
    def close(self):
        """關閉 MongoDB 連接"""
        if self.client:
            self.client.close()
            logger.info("🔌 MongoDB連接已關閉")


def main():
    """主函數"""
    import argparse
    
    parser = argparse.ArgumentParser(description='為缺失情感標籤的用戶設定預設值')
    parser.add_argument('--dry-run', action='store_true', help='試運行模式（不實際更新資料庫）')
    parser.add_argument('--use-temp', action='store_true', help='先從 temp 檔案中讀取標籤，然後才使用預設值')
    parser.add_argument('--mongo-uri', type=str, default=MONGO_URI,
                       help=f'MongoDB 連接 URI（預設: {MONGO_URI}）')
    parser.add_argument('--db-name', type=str, default=DB_NAME,
                       help=f'資料庫名稱（預設: {DB_NAME}）')
    
    args = parser.parse_args()
    
    setter = DefaultSentimentSetter(args.mongo_uri, args.db_name)
    
    try:
        result = setter.set_default_labels_for_missing(args.dry_run, args.use_temp)
        
        # 輸出結果
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        output_file = f'set_default_sentiment_labels_result_{timestamp}.json'
        
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(result, f, ensure_ascii=False, indent=2, default=str)
        
        logger.info(f"📄 結果已保存到: {output_file}")
        
        return 0
        
    except Exception as e:
        logger.error(f"❌ 執行失敗: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return 1
    
    finally:
        setter.close()


if __name__ == '__main__':
    import sys
    sys.exit(main())

