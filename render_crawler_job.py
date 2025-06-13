#!/usr/bin/env python3
"""
Render Cron Job 執行檔
執行社群媒體爬蟲並匯入到 MongoDB
"""
import os
import sys
import logging
from datetime import datetime

# 設置日誌格式
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[logging.StreamHandler()]
)

# 獲取目前腳本所在目錄
current_dir = os.path.dirname(os.path.abspath(__file__))
backend_dir = os.path.join(current_dir, 'backend')

# 將 backend 目錄添加到 sys.path
sys.path.append(backend_dir)

# 導入爬蟲主函數
try:
    from crawler.crawler_app import main, import_to_mongo, db
    
    # 從 MongoDB 獲取立委名單
    legislators_col = db['legislators']
    legislators_cursor = legislators_col.find({}, {'name': 1})
    names = [legislator['name'] for legislator in legislators_cursor if 'name' in legislator]
    
    if not names:
        logging.warning('未從數據庫找到任何立委名稱，請確保 legislators 集合中有數據')
        sys.exit(1)
    
    logging.info(f'從數據庫獲取到 {len(names)} 位立委姓名：{", ".join(names)}')
    
    # 執行爬蟲
    logging.info(f'開始執行社群媒體爬蟲 - {datetime.now()}')
    main(names)
    
    # 匯入資料到 MongoDB
    logging.info('開始匯入資料到 MongoDB')
    result = import_to_mongo()
    logging.info(f'匯入結果: 新增 {result["imported"]} 筆，更新 {result["updated"]} 筆')
    
    logging.info(f'爬蟲執行完成 - {datetime.now()}')

except Exception as e:
    logging.error(f'執行過程中發生錯誤: {e}', exc_info=True)
    sys.exit(1)
