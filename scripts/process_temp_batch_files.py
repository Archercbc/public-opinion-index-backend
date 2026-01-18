#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
處理 temp 目錄下的 batch 檔案，更新 MongoDB 並合併到 final_data

功能：
1. 掃描 backend/temp/ 目錄下的所有 *_batch_*.json 檔案
2. 按目標（legislator）分組
3. 轉換格式並合併到對應的 final_data 檔案
4. 更新 MongoDB 中沒有情感標籤的用戶
"""

import os
import json
import logging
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
        logging.FileHandler('process_temp_batch_files.log', encoding='utf-8'),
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


class TempBatchProcessor:
    """Temp batch 檔案處理器"""
    
    def __init__(self, mongo_uri: str = MONGO_URI, db_name: str = DB_NAME):
        """初始化處理器"""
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
        # 格式: 丁學忠_batch_0.json -> 丁學忠
        parts = filename.replace('_batch_', '|').split('|')
        return parts[0] if parts else ''
    
    def process_batch_files(self) -> Dict[str, List[Dict]]:
        """處理所有 batch 檔案，按目標分組"""
        logger.info("🔄 開始掃描 temp 目錄下的 batch 檔案...")
        
        # 掃描所有 batch 檔案
        batch_files = list(TEMP_DIR.glob('*_batch_*.json'))
        logger.info(f"  📊 找到 {len(batch_files)} 個 batch 檔案")
        
        # 按目標分組
        legislator_batches = defaultdict(list)
        for file_path in batch_files:
            legislator = self.extract_legislator_from_filename(file_path.name)
            if legislator:
                legislator_batches[legislator].append(file_path)
        
        logger.info(f"  📊 找到 {len(legislator_batches)} 個目標")
        
        # 處理每個目標的 batch 檔案
        all_sentiments = {}  # {user_name: {情感標籤, 情緒, legislator}}
        
        for legislator, files in legislator_batches.items():
            logger.info(f"  📄 處理 {legislator}: {len(files)} 個 batch 檔案")
            
            for file_path in sorted(files):  # 按檔案名稱排序
                batch_data = self.load_json_file(file_path)
                if not batch_data:
                    continue
                
                for item in batch_data:
                    if not isinstance(item, dict):
                        continue
                    
                    user_name = item.get('user_name', '')
                    label = item.get('Label', '')
                    emotion = item.get('Emotion', '')
                    error = item.get('error')
                    
                    # 跳過有錯誤或沒有標籤的項目
                    if error or not label:
                        continue
                    
                    # 如果用戶已存在，保留最新的（後面的檔案優先）
                    if user_name not in all_sentiments:
                        all_sentiments[user_name] = {
                            '情感標籤': label,
                            '情緒': emotion,
                            'legislator': legislator
                        }
            
            logger.info(f"    ✅ {legislator}: 提取了 {len([u for u, d in all_sentiments.items() if d['legislator'] == legislator])} 個用戶的情感標籤")
        
        logger.info(f"  📊 總共提取 {len(all_sentiments)} 個用戶的情感標籤")
        
        return all_sentiments
    
    def merge_to_final_data(self, all_sentiments: Dict[str, Dict], dry_run: bool = False) -> Dict[str, Any]:
        """將情感標籤合併到對應的 final_data 檔案"""
        logger.info("🔄 開始合併到 final_data 檔案...")
        
        # 按目標分組
        legislator_sentiments = defaultdict(dict)
        for user_name, sentiment_data in all_sentiments.items():
            legislator = sentiment_data['legislator']
            legislator_sentiments[legislator][user_name] = sentiment_data
        
        merged_count = 0
        created_count = 0
        error_count = 0
        
        for legislator, users_data in legislator_sentiments.items():
            try:
                final_data_file = BACKUP_DIR / f"{legislator}_使用者分析_final_data.json"
                
                # 載入現有的 final_data 檔案
                existing_data = None
                if final_data_file.exists():
                    existing_data = self.load_json_file(final_data_file)
                    if existing_data and isinstance(existing_data, list) and existing_data:
                        existing_data = existing_data[0]
                
                # 建立或更新資料結構
                if existing_data and isinstance(existing_data, dict):
                    # 更新現有檔案
                    if 'users' not in existing_data:
                        existing_data['users'] = {}
                    
                    # 合併新的用戶資料
                    for user_name, sentiment_data in users_data.items():
                        if user_name not in existing_data['users']:
                            existing_data['users'][user_name] = {}
                        
                        user_data = existing_data['users'][user_name]
                        
                        # 更新或添加情感標籤
                        if 'emotion_analysis' not in user_data:
                            user_data['emotion_analysis'] = {}
                        
                        user_data['emotion_analysis']['Label'] = sentiment_data['情感標籤']
                        user_data['emotion_analysis']['Emotion'] = sentiment_data['情緒']
                        user_data['legislator'] = legislator
                        if 'platform' not in user_data:
                            user_data['platform'] = ''  # 稍後可以從 MongoDB 補充
                    
                    existing_data['total_users'] = len(existing_data['users'])
                    existing_data['analysis_date'] = datetime.now().isoformat()
                    
                    if not dry_run:
                        with open(final_data_file, 'w', encoding='utf-8') as f:
                            json.dump([existing_data], f, ensure_ascii=False, indent=2)
                    
                    merged_count += 1
                    logger.info(f"    ✅ {legislator}: 已合併 {len(users_data)} 個用戶到現有檔案")
                else:
                    # 建立新檔案
                    new_data = {
                        'legislator': legislator,
                        'analysis_date': datetime.now().isoformat(),
                        'total_users': len(users_data),
                        'users': {}
                    }
                    
                    for user_name, sentiment_data in users_data.items():
                        new_data['users'][user_name] = {
                            'emotion_analysis': {
                                'Label': sentiment_data['情感標籤'],
                                'Emotion': sentiment_data['情緒']
                            },
                            'legislator': legislator,
                            'platform': ''
                        }
                    
                    if not dry_run:
                        with open(final_data_file, 'w', encoding='utf-8') as f:
                            json.dump([new_data], f, ensure_ascii=False, indent=2)
                    
                    created_count += 1
                    logger.info(f"    ✅ {legislator}: 已建立新檔案，包含 {len(users_data)} 個用戶")
                    
            except Exception as e:
                logger.error(f"  ❌ 處理 {legislator} 失敗: {e}")
                import traceback
                logger.error(traceback.format_exc())
                error_count += 1
        
        result = {
            'merged': merged_count,
            'created': created_count,
            'errors': error_count
        }
        
        logger.info(f"  ✅ 合併完成: 合併={merged_count}, 新建={created_count}, 錯誤={error_count}")
        
        return result
    
    def update_mongodb(self, all_sentiments: Dict[str, Dict], dry_run: bool = False) -> Dict[str, Any]:
        """更新 MongoDB 中沒有情感標籤的用戶（優化版本：批量查詢）"""
        logger.info("🔄 開始更新 MongoDB...")
        
        # 🔥 優化：先批量查詢所有沒有情感標籤的用戶
        logger.info("  📊 步驟1: 批量查詢 MongoDB 中沒有情感標籤的用戶...")
        
        # 建立查詢條件：找出所有沒有情感標籤或標籤為空的用戶
        query_no_label = {
            "$or": [
                {"情感標籤": {"$exists": False}},
                {"情感標籤": ""},
                {"情感標籤": {"$in": ["UNKNOWN", "unknown"]}}
            ]
        }
        
        # 批量查詢所有沒有標籤的文檔
        docs_without_label = list(self.collection.find(
            query_no_label,
            {"_id": 1, "user_name": 1, "target": 1, "情感標籤": 1, "情緒": 1}
        ))
        
        logger.info(f"  📊 找到 {len(docs_without_label)} 個沒有情感標籤的文檔")
        
        # 建立索引：{user_name: {target: doc}} 和 {user_name: doc}（用於快速查找）
        docs_by_user_target = {}  # {(user_name, target): doc}
        docs_by_user = {}  # {user_name: [doc1, doc2, ...]}
        
        for doc in docs_without_label:
            user_name = doc.get('user_name', '')
            target = doc.get('target', '')
            
            if user_name:
                # 建立 (user_name, target) 索引
                if target:
                    key = (user_name, target)
                    docs_by_user_target[key] = doc
                
                # 建立 user_name 索引（用於後備查找）
                if user_name not in docs_by_user:
                    docs_by_user[user_name] = []
                docs_by_user[user_name].append(doc)
        
        logger.info(f"  📊 建立索引完成: {len(docs_by_user_target)} 個 (user_name, target) 組合, {len(docs_by_user)} 個唯一 user_name")
        
        # 🔥 步驟2: 只處理備份中有標籤且 MongoDB 中沒有標籤的用戶
        logger.info("  📊 步驟2: 匹配備份標籤與 MongoDB 文檔...")
        
        updates = []
        updated_count = 0
        skipped_count = 0
        skipped_not_found = 0
        skipped_has_label = 0
        error_count = 0
        
        total_users = len(all_sentiments)
        processed = 0
        
        for user_name, sentiment_data in all_sentiments.items():
            processed += 1
            
            # 每處理 10000 個用戶輸出一次進度
            if processed % 10000 == 0:
                logger.info(f"  📊 進度: {processed}/{total_users} ({processed*100//total_users}%) - 已準備 {len(updates)} 個更新")
            
            try:
                legislator = sentiment_data.get('legislator', '')
                new_label = sentiment_data.get('情感標籤', '')
                new_emotion = sentiment_data.get('情緒', '')
                
                if not new_label:
                    continue
                
                # 🔥 優化：使用索引快速查找
                existing_doc = None
                
                # 方式1: 使用 (user_name, target) 索引
                if legislator:
                    key = (user_name, legislator)
                    existing_doc = docs_by_user_target.get(key)
                
                # 方式2: 使用 user_name 索引（如果方式1失敗）
                if not existing_doc and user_name in docs_by_user:
                    # 如果有多個文檔，優先選擇 target 匹配的
                    matching_docs = [d for d in docs_by_user[user_name] if d.get('target') == legislator]
                    if matching_docs:
                        existing_doc = matching_docs[0]
                    else:
                        # 如果沒有匹配的 target，使用第一個
                        existing_doc = docs_by_user[user_name][0]
                
                if not existing_doc:
                    skipped_count += 1
                    skipped_not_found += 1
                    continue
                
                # 再次確認標籤為空（雖然已經查詢過，但為了安全）
                existing_label = existing_doc.get('情感標籤', '').strip()
                if existing_label and existing_label not in ['', 'UNKNOWN', 'unknown']:
                    skipped_count += 1
                    skipped_has_label += 1
                    continue
                
                # 準備更新
                if not dry_run:
                    updates.append(UpdateOne(
                        {"_id": existing_doc["_id"]},
                        {
                            "$set": {
                                "情感標籤": new_label,
                                "情緒": new_emotion,
                                "last_updated": datetime.utcnow()
                            }
                        }
                    ))
                else:
                    if updated_count < 20:  # dry-run 時只顯示前20個
                        logger.info(f"  🔍 {user_name}: 將更新 情感標籤={new_label}, 情緒={new_emotion}")
                
                updated_count += 1
                
            except Exception as e:
                logger.error(f"  ❌ 處理用戶 {user_name} 失敗: {e}")
                error_count += 1
                continue
        
        # 批量寫入
        if updates and not dry_run:
            logger.info(f"  💾 正在寫入 {len(updates)} 筆更新...")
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
                logger.error(f"  ❌ 寫入失敗: {e}")
                error_count += len(updates)
        
        result = {
            'total_sentiments': len(all_sentiments),
            'updated': updated_count,
            'skipped': skipped_count,
            'skipped_not_found': skipped_not_found,
            'skipped_has_label': skipped_has_label,
            'errors': error_count,
            'updates_queued': len(updates) if not dry_run else 0
        }
        
        logger.info(f"  📊 更新完成:")
        logger.info(f"    總標籤: {result['total_sentiments']}")
        logger.info(f"    已更新: {result['updated']}")
        logger.info(f"    跳過: {result['skipped']} (找不到文檔: {skipped_not_found}, 已有標籤: {skipped_has_label})")
        logger.info(f"    錯誤: {result['errors']}")
        
        return result
    
    def close(self):
        """關閉 MongoDB 連接"""
        if self.client:
            self.client.close()
            logger.info("🔌 MongoDB連接已關閉")


def main():
    """主函數"""
    import argparse
    
    parser = argparse.ArgumentParser(description='處理 temp 目錄下的 batch 檔案')
    parser.add_argument('--dry-run', action='store_true', help='試運行模式（不實際更新資料庫和檔案）')
    parser.add_argument('--merge-only', action='store_true', help='只合併到 final_data，不更新 MongoDB')
    parser.add_argument('--update-only', action='store_true', help='只更新 MongoDB，不合併到 final_data')
    parser.add_argument('--mongo-uri', type=str, default=MONGO_URI,
                       help=f'MongoDB 連接 URI（預設: {MONGO_URI}）')
    parser.add_argument('--db-name', type=str, default=DB_NAME,
                       help=f'資料庫名稱（預設: {DB_NAME}）')
    
    args = parser.parse_args()
    
    processor = TempBatchProcessor(args.mongo_uri, args.db_name)
    
    try:
        # 處理 batch 檔案
        all_sentiments = processor.process_batch_files()
        
        results = {}
        
        # 合併到 final_data
        if not args.update_only:
            merge_result = processor.merge_to_final_data(all_sentiments, args.dry_run)
            results['merge'] = merge_result
        
        # 更新 MongoDB
        if not args.merge_only:
            update_result = processor.update_mongodb(all_sentiments, args.dry_run)
            results['update'] = update_result
        
        # 輸出結果
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        output_file = f'process_temp_batch_files_result_{timestamp}.json'
        
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(results, f, ensure_ascii=False, indent=2, default=str)
        
        logger.info(f"📄 結果已保存到: {output_file}")
        
        return 0
        
    except Exception as e:
        logger.error(f"❌ 執行失敗: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return 1
    
    finally:
        processor.close()


if __name__ == '__main__':
    import sys
    sys.exit(main())

