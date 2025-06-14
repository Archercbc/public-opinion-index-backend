from flask import Flask, jsonify, request, abort
import json
import os
import requests
import threading
import time
from flask_cors import CORS
from src.legislator import legislator_app
from dotenv import load_dotenv
from config import get_config
from cls_data_to_mongo import main as cls_data_to_mongo
import logging
from datetime import datetime
from apscheduler.schedulers.background import BackgroundScheduler
from apscheduler.triggers.cron import CronTrigger

# 設定爬蟲排程的日誌
logging.basicConfig(level=logging.INFO)
scheduler_logger = logging.getLogger('scheduler')

load_dotenv()

app = Flask(__name__)
config_class = get_config()
app.config.from_object(config_class)

CORS(app,
     origins=[
         "http://localhost:4200",
         "https://legislative-recall-frontend.netlify.app"
     ],
     methods=['GET', 'POST', 'PUT', 'DELETE', 'OPTIONS'],
     allow_headers=['Content-Type', 'Authorization'],
     supports_credentials=True)

app.register_blueprint(legislator_app, url_prefix='/api/legislators')

@app.route('/')
def health_check():
    return jsonify({
        "status": "healthy",
        "message": "Legislative Recall Backend API is running",
        "endpoints": {
            "legislators": "/api/legislators",
            "legislator_detail": "/api/legislators/<name>",
            "recall_list": "/api/legislators/recall"
        }
    })

@app.route('/health')
def health():
    return jsonify({"status": "healthy"})

@app.route('/api/trigger-crawler', methods=['POST'])
def trigger_crawler():
    """手動觸發爬蟲任務的API端點（僅供測試使用）"""
    try:
        run_crawler_job()
        return jsonify({"status": "success", "message": "爬蟲任務已觸發"})
    except Exception as e:
        app.logger.error(f"手動觸發爬蟲失敗: {e}", exc_info=True)
        return jsonify({"status": "error", "message": str(e)}), 500

# 定義爬蟲排程任務
def run_crawler_job():
    try:
        scheduler_logger.info(f"開始執行排程爬蟲任務 - {datetime.now()}")
        # 導入爬蟲模塊 (在任務內部導入避免循環引用)
        from crawler.crawler_app import main as crawler_main, import_to_mongo, db
        import shutil
        import os
        
        # 從 MongoDB 獲取立委名單
        legislators_col = db['legislators']
        legislators_cursor = legislators_col.find({}, {'name': 1})
        names = [legislator['name'] for legislator in legislators_cursor if 'name' in legislator]
        
        if not names:
            scheduler_logger.warning('未從數據庫找到任何立委名稱')
            return
        
        scheduler_logger.info(f'從數據庫獲取到 {len(names)} 位立委姓名')
        
        # 執行爬蟲
        crawler_main(names)
        
        # 匯入資料到 MongoDB
        result = import_to_mongo()
        scheduler_logger.info(f'匯入結果: 新增 {result["imported"]} 筆，更新 {result["updated"]} 筆')
              
        # 清理臨時文件
        temp_dirs = ['./threads', './href', './ptt', './youtube']
        for temp_dir in temp_dirs:
            if os.path.exists(temp_dir):
                try:
                    # 如果是目錄，刪除整個目錄及其內容
                    if os.path.isdir(temp_dir):
                        shutil.rmtree(temp_dir)
                    # 如果是文件，直接刪除
                    else:
                        os.remove(temp_dir)
                    scheduler_logger.info(f"已清理臨時目錄/文件: {temp_dir}")
                except Exception as e:
                    scheduler_logger.warning(f"清理臨時目錄/文件時出錯: {e}")
        
        scheduler_logger.info(f"排程爬蟲任務完成 - {datetime.now()}")
    except Exception as e:
        scheduler_logger.error(f"排程爬蟲任務執行錯誤: {e}", exc_info=True)

# 初始化排程器
scheduler = BackgroundScheduler()
# 每三天執行一次爬蟲，設置為凌晨3點執行
scheduler.add_job(
    run_crawler_job, 
    trigger=CronTrigger(day='*/3', hour=3, minute=0),
    id='crawler_job',
    name='Social Media Crawler Job',
    max_instances=1,
    replace_existing=True
)

# 自我 ping 機制，防止 Render 免費版休眠
def self_ping():
    """定期訪問自己的 /health 端點，避免 Render 休眠"""
    app_url = os.environ.get('APP_URL')
    if app_url:
        # 只在非凌晨時間進行 ping (以減少不必要的請求)
        current_hour = datetime.now().hour
        if 6 <= current_hour <= 23:  # 早上6點到晚上11點
            try:
                scheduler_logger.info(f"自我 ping: {app_url}/health")
                response = requests.get(f"{app_url}/health", timeout=10)
                scheduler_logger.info(f"Ping 結果: {response.status_code}")
            except Exception as e:
                scheduler_logger.error(f"自我 ping 失敗: {e}")
        else:
            scheduler_logger.debug("凌晨時間跳過 ping")

# 添加自我 ping 任務，每 13 分鐘執行一次
scheduler.add_job(
    self_ping,
    'interval',
    minutes=13,
    id='self_ping_job',
    name='Self Ping Job',
    replace_existing=True
)

# 只在生產環境啟動排程器
if not app.config.get('DEBUG', False):
    scheduler.start()
    scheduler_logger.info("已啟動排程任務，包括爬蟲和自我 ping")

if __name__ == '__main__':
    app.run(debug=app.config['DEBUG'], port=5001)
