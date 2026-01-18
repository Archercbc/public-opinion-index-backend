#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模式2：從備份檔案還原情感標籤

功能：
1. 掃描 backend/backups/final_data/ 目錄下的所有 JSON 檔案
2. 合併重複資料（_使用者分析.json + _使用者分析_final_data.json → _使用者分析_final_data.json）
3. 合併重複資料（_alldata_alldata.json + _alldata.json → _alldata.json）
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
        logging.FileHandler('restore_sentiment_labels_mode2.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# MongoDB 配置
MONGO_URI = os.getenv('MONGO_URI', 'mongodb://localhost:27017/')
DB_NAME = os.getenv('DB_NAME', 'legislator_recall')
COLLECTION_NAME = 'crawler_data'

# 備份目錄
BACKUP_DIR = Path(__file__).parent.parent / 'backups' / 'final_data'


class SentimentLabelRestorer:
    """情感標籤還原器"""
    
    def __init__(self, mongo_uri: str = MONGO_URI, db_name: str = DB_NAME):
        """初始化還原器"""
        self.client = MongoClient(mongo_uri)
        self.db = self.client[db_name]
        self.collection = self.db[COLLECTION_NAME]
        logger.info(f"✅ 連接 MongoDB: {db_name}")
    
    def load_json_file(self, file_path: Path) -> Optional[Dict]:
        """載入 JSON 檔案"""
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return data
        except Exception as e:
            logger.error(f"  ❌ 載入檔案失敗 {file_path}: {e}")
            return None
    
    def merge_user_data(self, data1: Dict, data2: Dict) -> Dict:
        """
        合併兩個用戶資料
        
        Args:
            data1: 第一個資料（優先保留）
            data2: 第二個資料（補充）
            
        Returns:
            Dict: 合併後的資料
        """
        merged = data1.copy()
        
        # 合併 users 資料
        if 'users' in data1 and 'users' in data2:
            merged_users = data1['users'].copy()
            for user_name, user_data in data2['users'].items():
                if user_name not in merged_users:
                    merged_users[user_name] = user_data
                else:
                    # 如果用戶已存在，優先保留 data1 的資料，但補充缺失的欄位
                    existing = merged_users[user_name]
                    for key, value in user_data.items():
                        if key not in existing or not existing[key]:
                            existing[key] = value
            
            merged['users'] = merged_users
            merged['total_users'] = len(merged_users)
        
        # 更新分析日期為最新的
        date1 = data1.get('analysis_date', '')
        date2 = data2.get('analysis_date', '')
        if date2 > date1:
            merged['analysis_date'] = date2
        
        return merged
    
    def merge_duplicate_files(self, dry_run: bool = False) -> Dict[str, Any]:
        """
        合併重複的備份檔案
        
        Args:
            dry_run: 是否為試運行
            
        Returns:
            Dict[str, Any]: 合併結果統計
        """
        logger.info("🔄 開始掃描並合併重複檔案...")
        
        # 掃描所有 JSON 檔案
        json_files = list(BACKUP_DIR.glob('*.json'))
        logger.info(f"  📊 找到 {len(json_files)} 個 JSON 檔案")
        
        merged_count = 0
        deleted_count = 0
        error_count = 0
        
        # 處理重複檔案
        processed_files = set()
        
        for file_path in json_files:
            filename = file_path.name
            
            # 跳過已處理的檔案
            if file_path in processed_files:
                continue
            
            try:
                # 處理 _使用者分析_final_data.json 和 _使用者分析.json
                if filename.endswith('_使用者分析_final_data.json'):
                    base_name = filename.replace('_使用者分析_final_data.json', '')
                    old_file = BACKUP_DIR / f"{base_name}_使用者分析.json"
                    
                    if old_file.exists():
                        logger.info(f"  🔄 合併 {base_name}: {old_file.name} + {file_path.name}")
                        
                        data1 = self.load_json_file(file_path)
                        data2 = self.load_json_file(old_file)
                        
                        if data1 and data2:
                            # 如果 data1 是陣列，取第一個元素
                            if isinstance(data1, list):
                                data1 = data1[0] if data1 else {}
                            if isinstance(data2, list):
                                data2 = data2[0] if data2 else {}
                            
                            merged_data = self.merge_user_data(data1, data2)
                            
                            if not dry_run:
                                # 寫入合併後的資料
                                with open(file_path, 'w', encoding='utf-8') as f:
                                    json.dump(merged_data, f, ensure_ascii=False, indent=2)
                                
                                # 刪除舊檔案
                                old_file.unlink()
                                logger.info(f"    ✅ 已合併並刪除 {old_file.name}")
                            
                            processed_files.add(old_file)
                            merged_count += 1
                
                # 處理 _alldata.json 和 _alldata_alldata.json
                elif filename.endswith('_alldata.json') and not filename.endswith('_alldata_alldata.json'):
                    base_name = filename.replace('_alldata.json', '')
                    old_file = BACKUP_DIR / f"{base_name}_alldata_alldata.json"
                    
                    if old_file.exists():
                        logger.info(f"  🔄 合併 {base_name}: {old_file.name} + {file_path.name}")
                        
                        data1 = self.load_json_file(file_path)
                        data2 = self.load_json_file(old_file)
                        
                        if data1 and data2:
                            # 如果 data1 是陣列，轉換為物件格式
                            if isinstance(data1, list):
                                data1 = data1[0] if data1 else {}
                            if isinstance(data2, list):
                                data2 = data2[0] if data2 else {}
                            
                            merged_data = self.merge_user_data(data1, data2)
                            
                            if not dry_run:
                                # 寫入合併後的資料
                                with open(file_path, 'w', encoding='utf-8') as f:
                                    json.dump(merged_data, f, ensure_ascii=False, indent=2)
                                
                                # 刪除舊檔案
                                old_file.unlink()
                                logger.info(f"    ✅ 已合併並刪除 {old_file.name}")
                            
                            processed_files.add(old_file)
                            merged_count += 1
                
            except Exception as e:
                logger.error(f"  ❌ 處理 {filename} 失敗: {e}")
                import traceback
                logger.error(traceback.format_exc())
                error_count += 1
                continue
        
        result = {
            'merged': merged_count,
            'deleted': deleted_count,
            'errors': error_count
        }
        
        logger.info(f"  ✅ 合併完成: 合併={merged_count}, 刪除={deleted_count}, 錯誤={error_count}")
        
        return result
    
    def extract_sentiment_from_backup(self, backup_data: Any, file_path: Path = None) -> Dict[str, Dict]:
        """
        從備份資料中提取情感標籤
        
        Args:
            backup_data: 備份資料（可能是 Dict 或 List）
            file_path: 檔案路徑（用於判斷格式）
            
        Returns:
            Dict[str, Dict]: {user_name: {情感標籤: ..., 情緒: ..., record_id: ...}}
        """
        sentiment_map = {}
        
        # 處理不同格式
        if isinstance(backup_data, list):
            # 如果是陣列，取第一個元素（通常是物件）
            if backup_data:
                backup_data = backup_data[0]
            else:
                return sentiment_map
        
        # 檢查是否有 users 欄位（使用者分析格式）
        if isinstance(backup_data, dict) and 'users' in backup_data:
            users = backup_data.get('users', {})
            
            for user_name, user_data in users.items():
                emotion_analysis = user_data.get('emotion_analysis', {})
                
                if emotion_analysis:
                    label = emotion_analysis.get('Label', '')
                    emotion = emotion_analysis.get('Emotion', '')
                    record_id = user_data.get('record_id', '')
                    
                    if label:  # 只有當有 Label 時才記錄
                        sentiment_map[user_name] = {
                            '情感標籤': label,
                            '情緒': emotion,
                            'record_id': record_id,
                            'legislator': user_data.get('legislator', ''),
                            'platform': user_data.get('platform', '')
                        }
        
        return sentiment_map
    
    def restore_sentiment_labels(self, dry_run: bool = False) -> Dict[str, Any]:
        """
        從備份檔案還原情感標籤到 MongoDB
        
        Args:
            dry_run: 是否為試運行
            
        Returns:
            Dict[str, Any]: 還原結果統計
        """
        logger.info("🔄 開始還原情感標籤...")
        
        # 掃描所有 JSON 檔案
        json_files = list(BACKUP_DIR.glob('*.json'))
        
        # 過濾出包含用戶分析的檔案
        # 優先使用 _使用者分析_final_data.json（合併後的完整檔案）
        # 其次使用 _alldata.json（如果沒有 _使用者分析_final_data.json）
        analysis_files = []
        processed_bases = set()
        
        # 先收集 _使用者分析_final_data.json
        for f in json_files:
            if '_使用者分析_final_data.json' in f.name:
                base_name = f.name.replace('_使用者分析_final_data.json', '')
                analysis_files.append(f)
                processed_bases.add(base_name)
        
        # 再收集 _alldata.json（如果沒有對應的 _使用者分析_final_data.json）
        for f in json_files:
            if '_alldata.json' in f.name and not f.name.endswith('_alldata_alldata.json'):
                base_name = f.name.replace('_alldata.json', '')
                if base_name not in processed_bases:
                    analysis_files.append(f)
        
        logger.info(f"  📊 找到 {len(analysis_files)} 個分析檔案")
        logger.info(f"    其中 {len([f for f in analysis_files if '_使用者分析_final_data.json' in f.name])} 個是 _使用者分析_final_data.json")
        logger.info(f"    其中 {len([f for f in analysis_files if '_alldata.json' in f.name])} 個是 _alldata.json")
        
        # 收集所有情感標籤
        all_sentiments = {}
        
        for file_path in analysis_files:
            logger.info(f"  📄 處理檔案: {file_path.name}")
            backup_data = self.load_json_file(file_path)
            
            if backup_data:
                sentiments = self.extract_sentiment_from_backup(backup_data, file_path)
                if sentiments:
                    logger.info(f"    ✅ 提取 {len(sentiments)} 個用戶的情感標籤")
                    
                    # 合併到總表（後面的檔案優先）
                    for user_name, sentiment_data in sentiments.items():
                        all_sentiments[user_name] = sentiment_data
                else:
                    logger.warning(f"    ⚠️ 未找到情感標籤資料")
        
        logger.info(f"  📊 總共收集 {len(all_sentiments)} 個用戶的情感標籤")
        
        # 更新 MongoDB
        updates = []
        updated_count = 0
        skipped_count = 0
        skipped_not_found = 0  # 找不到文檔
        skipped_has_label = 0  # 已有標籤
        error_count = 0
        
        for user_name, sentiment_data in all_sentiments.items():
            try:
                # 查找 MongoDB 中的用戶（使用多種方式）
                record_id = sentiment_data.get('record_id')
                legislator = sentiment_data.get('legislator', '')
                existing_doc = None
                
                # 方式1: 使用 record_id（優先）
                if record_id:
                    from bson import ObjectId
                    try:
                        existing_doc = self.collection.find_one({'_id': ObjectId(record_id)})
                    except:
                        try:
                            existing_doc = self.collection.find_one({'_id': record_id})
                        except:
                            pass
                
                # 方式2: 使用 user_name + target（如果方式1失敗）
                if not existing_doc:
                    query = {'user_name': user_name}
                    if legislator:
                        query['target'] = legislator
                    existing_doc = self.collection.find_one(query)
                
                # 方式3: 只使用 user_name（如果方式2失敗）
                if not existing_doc:
                    existing_doc = self.collection.find_one({'user_name': user_name})
                
                if not existing_doc:
                    skipped_count += 1
                    skipped_not_found += 1
                    if skipped_not_found <= 20:  # 記錄前20個
                        logger.warning(f"  ⚠️ {user_name}: MongoDB 中找不到對應文檔 (record_id={record_id}, legislator={legislator})")
                    continue
                
                existing_label = existing_doc.get('情感標籤', '').strip()
                existing_emotion = existing_doc.get('情緒', '').strip()
                
                # 如果已有標籤，跳過
                if existing_label and existing_label not in ['', 'UNKNOWN', 'unknown']:
                    skipped_count += 1
                    skipped_has_label += 1
                    if skipped_has_label <= 10:  # 只記錄前10個
                        logger.debug(f"  ⚠️ {user_name}: 已有情感標籤 '{existing_label}'，跳過")
                    continue
                
                # 準備更新
                new_label = sentiment_data.get('情感標籤', '')
                new_emotion = sentiment_data.get('情緒', '')
                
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
        
        logger.info(f"  📊 還原完成:")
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
    
    parser = argparse.ArgumentParser(description='模式2：從備份檔案還原情感標籤')
    parser.add_argument('--dry-run', action='store_true', help='試運行模式（不實際更新資料庫）')
    parser.add_argument('--merge-only', action='store_true', help='只合併重複檔案，不更新 MongoDB')
    parser.add_argument('--restore-only', action='store_true', help='只還原標籤，不合併檔案')
    parser.add_argument('--mongo-uri', type=str, default=MONGO_URI,
                       help=f'MongoDB 連接 URI（預設: {MONGO_URI}）')
    parser.add_argument('--db-name', type=str, default=DB_NAME,
                       help=f'資料庫名稱（預設: {DB_NAME}）')
    
    args = parser.parse_args()
    
    restorer = SentimentLabelRestorer(args.mongo_uri, args.db_name)
    
    try:
        results = {}
        
        # 合併重複檔案
        if not args.restore_only:
            merge_result = restorer.merge_duplicate_files(args.dry_run)
            results['merge'] = merge_result
        
        # 還原情感標籤
        if not args.merge_only:
            restore_result = restorer.restore_sentiment_labels(args.dry_run)
            results['restore'] = restore_result
        
        # 輸出結果
        import json as json_lib
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        output_file = f'restore_sentiment_labels_mode2_result_{timestamp}.json'
        
        with open(output_file, 'w', encoding='utf-8') as f:
            json_lib.dump(results, f, ensure_ascii=False, indent=2, default=str)
        
        logger.info(f"📄 結果已保存到: {output_file}")
        
        return 0
        
    except Exception as e:
        logger.error(f"❌ 執行失敗: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return 1
    
    finally:
        restorer.close()


if __name__ == '__main__':
    import sys
    sys.exit(main())

