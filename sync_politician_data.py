#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
同步政治人物數據腳本
將立法委員的完整數據同步到政治人物集合
"""

import logging
from src.accessories import db
from datetime import datetime

# 設置日誌
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

def sync_politician_data():
    """同步政治人物數據"""
    
    # 獲取所有政治人物
    politicians = list(db.politicians.find({}, {"name": 1}))
    logger.info(f"發現 {len(politicians)} 個政治人物")
    
    synced_count = 0
    
    for politician in politicians:
        politician_name = politician['name']
        logger.info(f"處理政治人物: {politician_name}")
        
        # 檢查是否在立法委員集合中存在
        legislator_data = db.legislators.find_one({"name": politician_name})
        
        if legislator_data:
            logger.info(f"  ✅ 在立法委員集合中找到 {politician_name}")
            
            # 檢查政治人物集合中是否缺少關鍵數據
            politician_data = db.politicians.find_one({"name": politician_name})
            
            # 檢查缺少的字段
            missing_fields = []
            if 'time_series_stats' not in politician_data:
                missing_fields.append('time_series_stats')
            if 'negative' not in politician_data:
                missing_fields.append('negative')
            if 'positive' not in politician_data:
                missing_fields.append('positive')
            if 'emotion_analysis' not in politician_data:
                missing_fields.append('emotion_analysis')
            # 注意：wordcloud_data 可能已經存在，所以不強制同步
            
            if missing_fields:
                logger.info(f"  📝 缺少字段: {', '.join(missing_fields)}")
                
                # 準備更新數據
                update_data = {}
                for field in missing_fields:
                    if field in legislator_data:
                        update_data[field] = legislator_data[field]
                        logger.info(f"    📋 準備同步 {field}")
                
                # 添加更新時間
                update_data['last_updated'] = datetime.utcnow()
                
                # 更新政治人物集合
                result = db.politicians.update_one(
                    {"name": politician_name},
                    {"$set": update_data}
                )
                
                if result.modified_count > 0:
                    logger.info(f"  ✅ {politician_name} 數據同步成功")
                    synced_count += 1
                else:
                    logger.warning(f"  ⚠️ {politician_name} 數據同步失敗")
            else:
                logger.info(f"  ℹ️ {politician_name} 數據已完整，無需同步")
        else:
            logger.warning(f"  ❌ 在立法委員集合中未找到 {politician_name}")
    
    logger.info(f"🎉 同步完成！成功同步 {synced_count} 個政治人物的數據")
    return synced_count

def verify_sync():
    """驗證同步結果"""
    logger.info("\n驗證同步結果...")
    
    politicians = list(db.politicians.find({}, {"name": 1}))
    
    complete_count = 0
    incomplete_count = 0
    
    for politician in politicians:
        politician_name = politician['name']
        politician_data = db.politicians.find_one({"name": politician_name})
        
        has_time_series = 'time_series_stats' in politician_data
        has_negative = 'negative' in politician_data
        has_positive = 'positive' in politician_data
        
        if has_time_series and has_negative and has_positive:
            complete_count += 1
        else:
            incomplete_count += 1
            missing = []
            if not has_time_series:
                missing.append('time_series_stats')
            if not has_negative:
                missing.append('negative')
            if not has_positive:
                missing.append('positive')
            logger.warning(f"  ❌ {politician_name} 仍缺少: {', '.join(missing)}")
    
    logger.info(f"✅ 完整數據: {complete_count} 個政治人物")
    logger.info(f"❌ 不完整數據: {incomplete_count} 個政治人物")
    
    return complete_count, incomplete_count

if __name__ == "__main__":
    try:
        logger.info("開始同步政治人物數據...")
        synced_count = sync_politician_data()
        complete_count, incomplete_count = verify_sync()
        
        if incomplete_count == 0:
            logger.info("🎉 所有政治人物數據同步完成！")
        else:
            logger.warning(f"⚠️ 仍有 {incomplete_count} 個政治人物數據不完整")
        
    except Exception as e:
        logger.error(f"❌ 同步過程中發生錯誤: {e}")
        raise
