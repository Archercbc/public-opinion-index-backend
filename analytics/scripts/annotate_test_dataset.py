#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import csv
import logging
import random
from pathlib import Path
from datetime import datetime
from pymongo import MongoClient

# --- 設置 ---
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

# 輸出路徑
OUTPUT_DIR = Path("./outputs/train_data")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

class MongoDataExtractor:
    def __init__(self, uri='mongodb://localhost:27017/', db_name='legislator_recall', coll_name='crawler_data'):
        self.client = MongoClient(uri)
        self.db = self.client[db_name]
        self.collection = self.db[coll_name]
        logger.info(f"✅ 已連接 MongoDB: {db_name}.{coll_name}")

    def fetch_parent_content(self, parent_comment_id=None, parent_user_name=None):
        """從 MongoDB 追蹤回覆的上一層內容"""
        try:
            if parent_comment_id:
                doc = self.collection.find_one({'comments_history.comment_id': parent_comment_id})
                if doc:
                    for c in doc.get('comments_history', []):
                        if c.get('comment_id') == parent_comment_id:
                            return f"{doc.get('user_name', '未知')}: {c.get('content', '').strip()}"
            
            if parent_user_name:
                doc = self.collection.find_one({'user_name': parent_user_name})
                if doc and doc.get('comments_history'):
                    latest = doc['comments_history'][-1]
                    return f"{parent_user_name}: {latest.get('content', '').strip()}"
        except Exception as e:
            logger.debug(f"上下文查詢失敗: {e}")
        return ""

    def extract_and_save(self, target_labels=['POSITIVE'], count_per_label=1000):
        """提取數據並直接存成 CSV"""
        all_data = []
        
        for label in target_labels:
            logger.info(f"🔍 正在抓取 {label} 標籤 (目標 {count_per_label} 筆)...")
            
            # 過濾條件
            query = {
                '情感標籤': label,
                'platform': {'$in': ['yt', 'youtube', 'facebook', 'fb']},
                'comments_history': {'$exists': True, '$ne': []}
            }
            
            # 抓取並隨機化
            cursor = self.collection.find(query).limit(count_per_label * 3)
            candidates = list(cursor)
            random.shuffle(candidates)

            current_count = 0
            for doc in candidates:
                if current_count >= count_per_label:
                    break
                
                user_name = doc.get('user_name', 'anonymous')
                for comment in doc.get('comments_history', []):
                    content = comment.get('content', '').strip()
                    if len(content) < 4: continue # 跳過過短留言
                    
                    # 抓取上下文
                    context_str = ""
                    reply_path = comment.get('reply_path', [])
                    if reply_path:
                        context_str = self.fetch_parent_content(
                            reply_path[0].get('comment_id'), 
                            reply_path[0].get('user_name')
                        )

                    all_results = [user_name, content, context_str, label]
                    all_data.append(all_results)
                    
                    current_count += 1
                    if current_count >= count_per_label: break
            
            logger.info(f"   ✅ {label} 完成，共抓取 {current_count} 筆")

        # 保存 CSV
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        file_path = OUTPUT_DIR / f"recall_data_{timestamp}.csv"
        
        with open(file_path, 'w', encoding='utf-8-sig', newline='') as f:
            writer = csv.writer(f)
            # 只有四個欄位，中間沒有多餘逗號
            writer.writerow(["用戶名稱", "留言內容", "上下文", "人工修正後情感標籤"])
            writer.writerows(all_data)
        
        return file_path

if __name__ == "__main__":
    # 在這裡設定你要抓的 標籤 和 數量
    # 既然你關注國民黨與反對罷免相關數據，這裡可以針對性抓取
    extractor = MongoDataExtractor()
    path = extractor.extract_and_save(
        target_labels=['NEGATIVE'], 
        count_per_label=1000
    )
    print(f"\n✨ 數據提取完成！檔案位於: {path}")