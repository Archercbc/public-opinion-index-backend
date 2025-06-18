from flask import Flask, jsonify, request, abort
import json
import os
import requests
import threading
import time
from flask_cors import CORS
from src.legislator import legislator_app, ensure_database_indexes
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

# 先載入環境變數
load_dotenv()

# 檢測是否在 Render 環境中運行，並在創建 Flask 應用前設置環境
if 'RENDER' in os.environ or 'IS_RENDER' in os.environ:
    os.environ['IS_RENDER'] = 'true'
    # 在 Render 環境中強制使用 production 配置
    os.environ['FLASK_CONFIG'] = 'production'
    print("🚀 檢測到 Render 環境，強制設置為 production 配置")
else:
    print(f"使用 {os.environ.get('FLASK_CONFIG', 'development')} 配置")

# 確保生產環境使用正確的 MongoDB URI
if os.environ.get('FLASK_CONFIG') == 'production' and not os.environ.get('RAILWAY_URI'):
    print("⚠️ 警告: 生產環境未設置 RAILWAY_URI 環境變數")

# 創建 Flask 應用並載入配置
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

# 確保數據庫索引存在（伺服器啟動時只執行一次）
print("🚀 伺服器啟動：初始化數據庫索引...")
# 將函數移到專門的地方執行，不要在其他模塊中調用
from src.legislator import _indexes_initialized, ensure_database_indexes
ensure_database_indexes(is_server_startup=True)  # 添加標記表示這是服務器啟動時的調用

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


# 定義爬蟲排程任務
def run_crawler_job():
    try:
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
                response = requests.get(f"{app_url}/health", timeout=10)
            except Exception as e:
                scheduler_logger.error(f"自我 ping 失敗: {e}")
        else:
            scheduler_logger.debug("凌晨時間跳過 ping")

# 定期檢查索引是否正確初始化的函數
def check_database_indexes():
    """檢查索引是否正確初始化，如果沒有則初始化它們"""
    try:
        from src.legislator import _indexes_initialized, ensure_database_indexes
        
        if not _indexes_initialized:
            print("🔄 定期檢查：索引尚未初始化，進行初始化...")
            # 明確標記這不是伺服器啟動時的調用
            ensure_database_indexes(is_server_startup=False)
        else:
            print("✅ 定期檢查：索引已正確初始化，無需重複創建")
    except Exception as e:
        print(f"❌ 索引檢查失敗: {e}")

# 添加索引檢查任務，每天執行一次，確保索引始終存在
scheduler.add_job(
    check_database_indexes,
    'interval',
    days=1,
    id='check_indexes_job',
    name='Check Database Indexes Job',
    replace_existing=True
)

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




if __name__ == '__main__':
    app.run(debug=app.config['DEBUG'], port=5001)
