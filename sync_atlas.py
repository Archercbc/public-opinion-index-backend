#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Atlas同步腳本 - 將本地legislators數據同步到Atlas
"""

import os
import sys
import logging
from datetime import datetime

# 添加當前目錄到Python路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)

# 設置日誌
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

def sync_legislators_to_atlas(legislators=None):
    """
    同步legislators集合到Atlas MongoDB
    
    Args:
        legislators: 要同步的立委列表，如果為None則同步所有立委
        
    Returns:
        bool: 同步是否成功
    """
    logger.info("🔄 同步legislators集合到Atlas MongoDB...")
    
    try:
        import config
        from pymongo import MongoClient
        
        # 獲取配置
        config_obj = config.CurrentConfig()
        
        # 連接本地MongoDB
        local_client = MongoClient('mongodb://localhost:27017/')
        local_db = local_client['legislator_recall']
        
        # 連接Atlas MongoDB
        atlas_client = MongoClient(config_obj.MONGODB_URI)
        atlas_db = atlas_client[config_obj.MONGODB_DBNAME]
        
        logger.info("✅ 數據庫連接成功")
        
        # 如果沒有指定立委，則同步所有立委
        if legislators is None:
            legislators = local_db.legislators.distinct('name')
            logger.info(f"📋 將同步 {len(legislators)} 位立委到Atlas")
        
        # 逐個同步立委數據
        success_count = 0
        total_count = len(legislators)
        
        for legislator_name in legislators:
            try:
                logger.info(f"🔄 同步立委 {legislator_name}...")
                
                # 從本地獲取立委數據
                local_legislator = local_db.legislators.find_one({"name": legislator_name})
                
                if local_legislator:
                    # 移除_id字段（避免衝突）
                    if '_id' in local_legislator:
                        del local_legislator['_id']
                    
                    # 使用upsert操作：如果存在則更新，不存在則插入
                    result = atlas_db.legislators.replace_one(
                        {"name": legislator_name},  # 查詢條件
                        local_legislator,           # 要插入/更新的數據
                        upsert=True                 # 如果不存在則插入
                    )
                    
                    if result.modified_count > 0 or result.upserted_id:
                        logger.info(f"✅ 立委 {legislator_name} 同步成功")
                        success_count += 1
                    else:
                        logger.warning(f"⚠️ 立委 {legislator_name} 同步無變化")
                        success_count += 1  # 無變化也算成功
                else:
                    logger.warning(f"⚠️ 本地找不到立委 {legislator_name}")
                    
            except Exception as e:
                logger.error(f"❌ 同步立委 {legislator_name} 失敗: {e}")
        
        # 關閉連接
        local_client.close()
        atlas_client.close()
        
        # 返回結果
        if success_count == total_count:
            logger.info(f"🎉 所有立委同步成功！({success_count}/{total_count})")
            return True
        else:
            logger.warning(f"⚠️ 部分立委同步失敗 ({success_count}/{total_count})")
            return False
            
    except Exception as e:
        logger.error(f"❌ 同步過程中發生錯誤: {e}")
        import traceback
        traceback.print_exc()
        return False

def sync_politicians_to_atlas(politicians=None):
    """
    同步politicians集合到Atlas MongoDB（修正版）
    從crawler_data collection獲取politician類型的資料
    
    Args:
        politicians: 要同步的政治人物列表，如果為None則同步所有政治人物
        
    Returns:
        bool: 同步是否成功
    """
    logger.info("🔄 同步politicians集合到Atlas MongoDB...")
    
    try:
        import config
        from pymongo import MongoClient
        
        # 獲取配置
        config_obj = config.CurrentConfig()
        
        # 連接本地MongoDB
        local_client = MongoClient('mongodb://localhost:27017/')
        local_db = local_client['legislator_recall']
        
        # 連接Atlas MongoDB
        atlas_client = MongoClient(config_obj.MONGODB_URI)
        atlas_db = atlas_client[config_obj.MONGODB_DBNAME]
        
        logger.info("✅ 數據庫連接成功")
        
        # 如果沒有指定政治人物，則從crawler_data collection獲取所有politician類型的資料
        if politicians is None:
            politicians = local_db.crawler_data.distinct('target', {'target_type': 'politician'})
            logger.info(f"📊 將同步所有 {len(politicians)} 位政治人物")
        
        success_count = 0
        total_count = len(politicians)
        
        for politician_name in politicians:
            try:
                # 從本地獲取政治人物數據
                local_politician = local_db.politicians.find_one({'name': politician_name})
                
                if not local_politician:
                    logger.warning(f"⚠️ 本地找不到政治人物: {politician_name}")
                    continue
                
                # 移除_id字段避免衝突
                local_politician.pop('_id', None)
                
                # 同步到Atlas
                atlas_db.politicians.update_one(
                    {'name': politician_name},
                    {'$set': local_politician},
                    upsert=True
                )
                
                success_count += 1
                logger.info(f"✅ 同步政治人物: {politician_name} ({success_count}/{total_count})")
                
            except Exception as e:
                logger.error(f"❌ 同步政治人物 {politician_name} 失敗: {e}")
                continue
        
        logger.info(f"🎉 politicians同步完成: {success_count}/{total_count} 成功")
        return success_count > 0
        
    except Exception as e:
        logger.error(f"❌ 同步politicians到Atlas失敗: {e}")
        return False
    finally:
        if 'local_client' in locals():
            local_client.close()
        if 'atlas_client' in locals():
            atlas_client.close()

def sync_events_to_atlas(events=None):
    """
    同步events集合到Atlas MongoDB
    
    Args:
        events: 要同步的事件列表，如果為None則同步所有事件
        
    Returns:
        bool: 同步是否成功
    """
    logger.info("🔄 同步events集合到Atlas MongoDB...")
    
    try:
        import config
        from pymongo import MongoClient
        
        # 獲取配置
        config_obj = config.CurrentConfig()
        
        # 連接本地MongoDB
        local_client = MongoClient('mongodb://localhost:27017/')
        local_db = local_client['legislator_recall']
        
        # 連接Atlas MongoDB
        atlas_client = MongoClient(config_obj.MONGODB_URI)
        atlas_db = atlas_client[config_obj.MONGODB_DBNAME]
        
        logger.info("✅ 數據庫連接成功")
        
        # 如果沒有指定事件，則同步所有事件
        if events is None:
            events = local_db.events.distinct('name')
            logger.info(f"📊 將同步所有 {len(events)} 個事件")
        
        success_count = 0
        total_count = len(events)
        
        for event_name in events:
            try:
                # 從本地獲取事件數據
                local_event = local_db.events.find_one({'name': event_name})
                
                if not local_event:
                    logger.warning(f"⚠️ 本地找不到事件: {event_name}")
                    continue
                
                # 移除_id字段避免衝突
                local_event.pop('_id', None)
                
                # 同步到Atlas
                atlas_db.events.update_one(
                    {'name': event_name},
                    {'$set': local_event},
                    upsert=True
                )
                
                success_count += 1
                logger.info(f"✅ 同步事件: {event_name} ({success_count}/{total_count})")
                
            except Exception as e:
                logger.error(f"❌ 同步事件 {event_name} 失敗: {e}")
                continue
        
        logger.info(f"🎉 events同步完成: {success_count}/{total_count} 成功")
        return success_count > 0
        
    except Exception as e:
        logger.error(f"❌ 同步events到Atlas失敗: {e}")
        return False
    finally:
        if 'local_client' in locals():
            local_client.close()
        if 'atlas_client' in locals():
            atlas_client.close()

def sync_all_collections_to_atlas():
    """
    同步所有集合到Atlas MongoDB
    
    Returns:
        bool: 同步是否成功
    """
    logger.info("🔄 開始同步所有集合到Atlas MongoDB...")
    
    try:
        # 同步legislators
        legislators_success = sync_legislators_to_atlas()
        
        # 同步politicians
        politicians_success = sync_politicians_to_atlas()
        
        # 同步events
        events_success = sync_events_to_atlas()
        
        all_success = legislators_success and politicians_success and events_success
        
        if all_success:
            logger.info("🎉 所有集合同步完成！")
        else:
            logger.warning("⚠️ 部分集合同步失敗")
        
        return all_success
        
    except Exception as e:
        logger.error(f"❌ 同步所有集合失敗: {e}")
        return False

def main():
    """主函數"""
    print("🚀 Atlas同步腳本")
    print(f"⏰ 開始時間: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    
    try:
        # 同步所有集合
        success = sync_all_collections_to_atlas()
        
        if success:
            print("✅ 所有集合同步成功！")
        else:
            print("❌ 部分集合同步失敗")
            
    except Exception as e:
        print(f"❌ 同步失敗: {e}")
        import traceback
        traceback.print_exc()
        return False
    
    print(f"\n⏰ 結束時間: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    return success

if __name__ == "__main__":
    result = main()
    if result:
        print("🎉 同步完成！")
    else:
        print("❌ 同步失敗")