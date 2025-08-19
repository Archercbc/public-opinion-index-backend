#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
更新罷免狀態腳本
根據114年立委大罷免的最新進度更新MongoDB中的罷免狀態
"""

import sys
import os
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pymongo import MongoClient
from datetime import datetime
import logging

# 設置日誌
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# 罷免狀態更新資料
RECALL_STATUS_UPDATES = {
    # 第一波罷免案 (7月26日投票) - 罷免不通過
    "葉元之": {"status": "罷免失敗", "description": "7月26日投票，罷免不通過", "voting_date": "2024-07-26"},
    "王鴻薇": {"status": "罷免失敗", "description": "7月26日投票，罷免不通過", "voting_date": "2024-07-26"},
    "羅廷瑋": {"status": "罷免失敗", "description": "7月26日投票，罷免不通過", "voting_date": "2024-07-26"},
    "徐巧芯": {"status": "罷免失敗", "description": "7月26日投票，罷免不通過", "voting_date": "2024-07-26"},
    "牛煦庭": {"status": "罷免失敗", "description": "7月26日投票，罷免不通過", "voting_date": "2024-07-26"},
    "廖偉翔": {"status": "罷免失敗", "description": "7月26日投票，罷免不通過", "voting_date": "2024-07-26"},
    "洪孟楷": {"status": "罷免失敗", "description": "7月26日投票，罷免不通過", "voting_date": "2024-07-26"},
    "廖先翔": {"status": "罷免失敗", "description": "7月26日投票，罷免不通過", "voting_date": "2024-07-26"},
    "羅智強": {"status": "罷免失敗", "description": "7月26日投票，罷免不通過", "voting_date": "2024-07-26"},
    "鄭正鈐": {"status": "罷免失敗", "description": "7月26日投票，罷免不通過", "voting_date": "2024-07-26"},
    "傅崐萁": {"status": "罷免失敗", "description": "7月26日投票，罷免不通過", "voting_date": "2024-07-26"},
    "李彥秀": {"status": "罷免失敗", "description": "7月26日投票，罷免不通過", "voting_date": "2024-07-26"},
    "萬美玲": {"status": "罷免失敗", "description": "7月26日投票，罷免不通過", "voting_date": "2024-07-26"},
    "黃建豪": {"status": "罷免失敗", "description": "7月26日投票，罷免不通過", "voting_date": "2024-07-26"},
    "丁學忠": {"status": "罷免失敗", "description": "7月26日投票，罷免不通過", "voting_date": "2024-07-26"},
    "張智倫": {"status": "罷免失敗", "description": "7月26日投票，罷免不通過", "voting_date": "2024-07-26"},
    "涂權吉": {"status": "罷免失敗", "description": "7月26日投票，罷免不通過", "voting_date": "2024-07-26"},
    "林沛祥": {"status": "罷免失敗", "description": "7月26日投票，罷免不通過", "voting_date": "2024-07-26"},
    "邱若華": {"status": "罷免失敗", "description": "7月26日投票，罷免不通過", "voting_date": "2024-07-26"},
    "魯明哲": {"status": "罷免失敗", "description": "7月26日投票，罷免不通過", "voting_date": "2024-07-26"},
    "呂玉玲": {"status": "罷免失敗", "description": "7月26日投票，罷免不通過", "voting_date": "2024-07-26"},
    
    # 第二波罷免案 (8月23日投票) - 民調封關中
    "林思銘": {"status": "民調封關中", "description": "罷免案成立，將於8月23日投票", "voting_date": "2024-08-23"},
    "陳超明": {"status": "民調封關中", "description": "罷免案成立，將於8月23日投票", "voting_date": "2024-08-23"},
    "邱鎮軍": {"status": "民調封關中", "description": "罷免案成立，將於8月23日投票", "voting_date": "2024-08-23"},
    "顏寬恒": {"status": "民調封關中", "description": "罷免案成立，將於8月23日投票", "voting_date": "2024-08-23"},
    "楊瓊瓔": {"status": "民調封關中", "description": "罷免案成立，將於8月23日投票", "voting_date": "2024-08-23"},
    "江啟臣": {"status": "民調封關中", "description": "罷免案成立，將於8月23日投票", "voting_date": "2024-08-23"},
    "馬文君": {"status": "民調封關中", "description": "罷免案成立，將於8月23日投票", "voting_date": "2024-08-23"},
    "游顥": {"status": "民調封關中", "description": "罷免案成立，將於8月23日投票", "voting_date": "2024-08-23"},
    
    # 罷免案不成立
    "謝衣鳳": {"status": "罷免案不成立", "description": "連署人數不足，罷免案不成立", "voting_date": None},
    "黃建賓": {"status": "罷免案不成立", "description": "連署人數不足，罷免案不成立", "voting_date": None},
    "徐欣瑩": {"status": "罷免案不成立", "description": "連署人數不足，罷免案不成立", "voting_date": None}
}

def connect_mongodb():
    """連接到MongoDB"""
    try:
        # 嘗試連接到本地MongoDB
        client = MongoClient('mongodb://localhost:27017/')
        db = client['legislator_recall']
        logger.info("✅ 成功連接到本地MongoDB (legislator_recall)")
        return client, db
    except Exception as e:
        logger.error(f"❌ 連接到本地MongoDB失敗: {e}")
        try:
            # 嘗試連接到MongoDB Atlas
            from config import MONGODB_URI
            client = MongoClient(MONGODB_URI)
            db = client['legislator_recall']
            logger.info("✅ 成功連接到MongoDB Atlas (legislator_recall)")
            return client, db
        except Exception as e2:
            logger.error(f"❌ MongoDB Atlas 連接也失敗: {e2}")
            return None, None

def update_recall_status(db):
    """更新罷免狀態"""
    try:
        legislators_col = db['legislators']
        updated_count = 0
        not_found_count = 0
        
        for name, status_info in RECALL_STATUS_UPDATES.items():
            # 查找立委
            result = legislators_col.update_one(
                {"name": name},
                {
                    "$set": {
                        "recall_data.罷免狀態": status_info["status"],
                        "recall_data.罷免狀態描述": status_info["description"],
                        "recall_data.投票日期": status_info["voting_date"],
                        "recall_data.最後更新時間": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "status": status_info["status"]  # 同時更新主status欄位
                    }
                }
            )
            
            if result.matched_count > 0:
                if result.modified_count > 0:
                    logger.info(f"✅ 已更新 {name} 的罷免狀態為: {status_info['status']}")
                else:
                    logger.info(f"ℹ️ {name} 的罷免狀態無需更新")
                updated_count += 1
            else:
                logger.warning(f"⚠️ 未找到立委: {name}")
                not_found_count += 1
        
        logger.info(f"📊 更新完成統計:")
        logger.info(f"   - 成功更新: {updated_count} 人")
        logger.info(f"   - 未找到: {not_found_count} 人")
        
        return updated_count, not_found_count
        
    except Exception as e:
        logger.error(f"❌ 更新罷免狀態時發生錯誤: {e}")
        return 0, 0

def show_current_status(db):
    """顯示當前罷免狀態統計"""
    try:
        legislators_col = db['legislators']
        
        # 統計各狀態的數量
        pipeline = [
            {"$match": {"recall_data": {"$exists": True}}},
            {"$group": {
                "_id": "$recall_data.罷免狀態",
                "count": {"$sum": 1},
                "names": {"$push": "$name"}
            }},
            {"$sort": {"count": -1}}
        ]
        
        status_stats = list(legislators_col.aggregate(pipeline))
        
        logger.info(f"📊 當前罷免狀態統計:")
        for stat in status_stats:
            status = stat["_id"] or "未設定"
            count = stat["count"]
            names = stat["names"][:5]  # 只顯示前5個名字
            logger.info(f"   - {status}: {count} 人")
            if names:
                logger.info(f"     範例: {', '.join(names)}")
        
        # 總計
        total = legislators_col.count_documents({"recall_data": {"$exists": True}})
        logger.info(f"   - 總計: {total} 人")
        
    except Exception as e:
        logger.error(f"❌ 顯示統計時發生錯誤: {e}")

def main():
    """主函數"""
    logger.info("🚀 開始更新罷免狀態...")
    
    # 連接資料庫
    client, db = connect_mongodb()
    if db is None:
        logger.error("❌ 無法連接到資料庫")
        return
    
    try:
        # 顯示更新前的狀態
        logger.info("📊 更新前的狀態:")
        show_current_status(db)
        
        # 更新罷免狀態
        logger.info("\n🔄 開始更新罷免狀態...")
        updated_count, not_found_count = update_recall_status(db)
        
        # 顯示更新後的狀態
        logger.info("\n📊 更新後的狀態:")
        show_current_status(db)
        
        logger.info(f"\n✅ 更新完成！成功更新 {updated_count} 人，未找到 {not_found_count} 人")
        
    except Exception as e:
        logger.error(f"❌ 更新過程中發生錯誤: {e}")
    finally:
        if client:
            client.close()
            logger.info("🔌 已關閉資料庫連接")

if __name__ == "__main__":
    main()
