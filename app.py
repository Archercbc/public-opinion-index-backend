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

load_dotenv()

# 檢測是否在 Render 環境中運行
if 'RENDER' in os.environ or 'IS_RENDER' in os.environ:
    os.environ['IS_RENDER'] = 'true'
    print("🚀 檢測到 Render 環境")

app = Flask(__name__)
config_class = get_config()
app.config.from_object(config_class)

# 在 Render 環境中顯示環境信息
if os.environ.get('IS_RENDER') == 'true':
    print(f"📂 當前工作目錄: {os.getcwd()}")
    print(f"🌐 環境: {app.config.get('ENV')}")
    
    # 檢查 alldata 目錄是否存在於各種可能的路徑
    possible_paths = [
        os.path.join(os.getcwd(), 'backend', 'crawler', 'alldata'),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), 'crawler', 'alldata'),
        '/opt/render/project/src/backend/crawler/alldata'
    ]
    for path in possible_paths:
        if os.path.exists(path):
            print(f"✅ alldata 目錄存在: {path}")
            os.environ['ALLDATA_DIR'] = path
            break
        else:
            print(f"❌ alldata 目錄不存在: {path}")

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

# 新增檢查MongoDB使用情況的端點
@app.route('/api/db-stats')
def db_stats():
    """檢查MongoDB使用情況的API端點"""
    try:
       
        import io
        import sys
        
        # 捕獲輸出
        old_stdout = sys.stdout
        new_stdout = io.StringIO()
        sys.stdout = new_stdout
        

        
        # 恢復標準輸出
        sys.stdout = old_stdout
        output = new_stdout.getvalue()
        
        # 將輸出轉換為HTML格式
        html_output = output.replace('\n', '<br>').replace('✅', '✅ ').replace('❌', '❌ ').replace('⚠️', '⚠️ ')
        
        return f"""
        <html>
        <head>
            <title>MongoDB Atlas 診斷結果</title>
            <style>
                body {{ font-family: Arial, sans-serif; margin: 20px; line-height: 1.6; }}
                h1 {{ color: #336699; }}
                pre {{ background-color: #f8f8f8; padding: 15px; border-radius: 5px; overflow-x: auto; }}
                .warning {{ color: #e65100; }}
                .error {{ color: #d32f2f; }}
                .success {{ color: #388e3c; }}
            </style>
        </head>
        <body>
            <h1>MongoDB Atlas 診斷結果</h1>
            <pre>{html_output}</pre>
        </body>
        </html>
        """
    except Exception as e:
        return jsonify({"error": f"檢查MongoDB使用情況失敗: {str(e)}"}), 500

# 添加 MongoDB Atlas 雲端診斷端點
@app.route('/api/atlas-stats')
def atlas_stats():
    """MongoDB Atlas 雲端診斷API端點"""
    try:
        # 設置環境變數確保使用生產配置連接到 Atlas
        os.environ['FLASK_ENV'] = 'production'
        
        # 導入檢查工具
        import io
        import sys

        
        # 捕獲輸出
        old_stdout = sys.stdout
        new_stdout = io.StringIO()
        sys.stdout = new_stdout
        

        
        # 恢復標準輸出
        sys.stdout = old_stdout
        output = new_stdout.getvalue()
        
        # 將輸出轉換為HTML格式
        html_output = output.replace('\n', '<br>').replace('✅', '✅ ').replace('❌', '❌ ').replace('⚠️', '⚠️ ')
        
        return f"""
        <html>
        <head>
            <title>MongoDB Atlas 雲端診斷結果</title>
            <style>
                body {{ font-family: Arial, sans-serif; margin: 20px; line-height: 1.6; }}
                h1 {{ color: #336699; }}
                pre {{ background-color: #f8f8f8; padding: 15px; border-radius: 5px; overflow-x: auto; }}
                .warning {{ color: #e65100; }}
                .error {{ color: #d32f2f; }}
                .success {{ color: #388e3c; }}
                .info {{ font-weight: bold; margin-top: 20px; }}
            </style>
        </head>
        <body>
            <h1>MongoDB Atlas 雲端診斷結果</h1>
            <pre>{html_output}</pre>
            
            <div class="info">
                <p>如果看到 "Usage data unavailable out of 512mb" 錯誤:</p>
                <ol>
                    <li>這表示您的 MongoDB Atlas 已超出免費版 512MB 的限制</li>
                    <li>請執行 <code>python optimize_atlas_cloud.py</code> 清理部分舊數據</li>
                    <li>如果仍然遇到問題，請考慮升級到 MongoDB Atlas 付費版</li>
                </ol>
            </div>
        </body>
        </html>
        """
    except Exception as e:
        return jsonify({"error": f"檢查 MongoDB Atlas 雲端使用情況失敗: {str(e)}"}), 500

@app.route('/api/system/check-alldata')
def check_alldata_status():
    """檢查 alldata 目錄的狀態"""
    import os
    import platform
    
    # 系統信息
    system_info = {
        "platform": platform.system(),
        "python_version": platform.python_version(),
        "working_directory": os.getcwd(),
        "is_render": os.environ.get('IS_RENDER') == 'true'
    }
    
    # 檢查各種可能的 alldata 路徑
    possible_paths = [
        os.path.join(os.getcwd(), 'backend', 'crawler', 'alldata'),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), 'crawler', 'alldata'),
        '/opt/render/project/src/backend/crawler/alldata'
    ]
    
    # 如果有設置環境變數，也添加它
    if os.environ.get('ALLDATA_DIR'):
        possible_paths.insert(0, os.environ.get('ALLDATA_DIR'))
    
    # 檢查各路徑狀態
    path_status = []
    for path in possible_paths:
        exists = os.path.exists(path)
        status = {
            "path": path,
            "exists": exists
        }
        
        # 如果路徑存在，列出內容
        if exists:
            try:
                files = os.listdir(path)
                status["files_count"] = len(files)
                status["files"] = files[:10]  # 只顯示前10個文件
                
                # 檢查JSON文件
                json_files = [f for f in files if f.endswith('.json')]
                if json_files:
                    # 檢查第一個JSON文件的大小
                    first_json = os.path.join(path, json_files[0])
                    status["first_json_size"] = os.path.getsize(first_json) // 1024  # KB
            except Exception as e:
                status["error"] = str(e)
        
        path_status.append(status)
    
    # 返回結果
    return jsonify({
        "system_info": system_info,
        "path_status": path_status,
        "alldata_env_var": os.environ.get('ALLDATA_DIR')
    })

if __name__ == '__main__':
    app.run(debug=app.config['DEBUG'], port=5001)
