#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import json
from pymongo import MongoClient, UpdateMany

# Configuration
MONGO_URI = "mongodb://localhost:27017/"
DB_NAME = "test_recall"
COLLECTION_NAME = "comments"
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
FINAL_DATA_DIR = os.path.join(CURRENT_DIR, 'processed', 'final_data')

def sync_results_to_mongo(target_name):
    """
    將分析後的標籤與情緒同步回 MongoDB 的 comments 集合
    """
    analysis_file = os.path.join(FINAL_DATA_DIR, f"{target_name}_使用者分析.json")
    
    if not os.path.exists(analysis_file):
        print(f"⚠️ 找不到分析檔案: {analysis_file}")
        return False
        
    try:
        with open(analysis_file, 'r', encoding='utf-8') as f:
            analysis_results = json.load(f)
            
        if not analysis_results:
            print(f"⚠️ 分析檔案為空: {analysis_file}")
            return False
            
        print(f"🔗 連接 MongoDB: {MONGO_URI}...")
        client = MongoClient(MONGO_URI)
        db = client[DB_NAME]
        collection = db[COLLECTION_NAME]
        
        print(f"🔄 開始同步 {len(analysis_results)} 位用戶的分析數據到 {COLLECTION_NAME}...")
        
        total_updated = 0
        for result in analysis_results:
            # 支援英文字段 (來自新版 Ollama 分析器) 或中文字段
            user_id = result.get('user') or result.get('使用者')
            label = result.get('label') or result.get('情感標籤')
            emotion = result.get('emotion') or result.get('情緒')
            
            if not user_id or label == "Failed":
                continue
                
            # 更新該用戶的所有留言
            update_result = collection.update_many(
                {"comment_user": user_id},
                {"$set": {
                    "analysis": {
                        "label": label,
                        "emotion": emotion,
                        "sync_time": json.dumps(True)
                    },
                    "情感標籤": label,
                    "情緒": emotion
                }}
            )
            total_updated += update_result.modified_count
            
        print(f"✅ 同步完成！共更新 {total_updated} 條留言記錄。")
        client.close()
        return True
        
    except Exception as e:
        print(f"❌ 同步失敗: {e}")
        return False

if __name__ == "__main__":
    sync_results_to_mongo("黃國昌")
