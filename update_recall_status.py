"""
批次更新所有立委的罷免案狀態

這個腳本讀取所有立委的罷免資料，根據《公職人員選舉罷免法》自動判斷每個罷免案的狀態，
並更新 MongoDB 資料庫中的罷免狀態欄位。
"""
import os
import sys
import logging
import re
import dotenv
from datetime import datetime
from pymongo import MongoClient

# 設定日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("update_recall_status.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# 確保目錄路徑正確
current_dir = os.path.dirname(os.path.abspath(__file__))
if current_dir not in sys.path:
    sys.path.append(current_dir)

# 導入罷免狀態模組
try:
    from src.recall_status import update_all_recall_statuses
    from config import LEGISLATOR_ELECTORAL_COUNTS
except ImportError as e:
    logger.error(f"無法導入必要的模組: {e}")
    sys.exit(1)

# 載入環境變數
dotenv.load_dotenv()

# 從環境變數獲取 MongoDB 連接資訊
MONGO_URI = os.environ.get('RAILWAY_URI', 'mongodb://localhost:27017')
DB_NAME = os.environ.get('DB_NAME', 'legislator_recall')

def main():
    """主函數"""
    client = None
    try:
        client = MongoClient(MONGO_URI)
        db = client[DB_NAME]
        
        logger.info(f"連接到資料庫: {DB_NAME}")
        
        # 更新所有立委的罷免狀態
        success_count, error_count = update_all_recall_statuses(db)
        
        logger.info(f"批次更新完成：成功更新 {success_count} 筆，失敗 {error_count} 筆")
        
    except Exception as e:
        logger.error(f"執行批次更新時發生錯誤: {str(e)}")
    finally:
        if client:
            client.close()

if __name__ == "__main__":
    main()
