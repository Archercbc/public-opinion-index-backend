"""
網站訪問計數器 API
處理網站訪問統計，追蹤使用者數量
"""

from datetime import datetime
from pymongo import MongoClient, DESCENDING
import logging
from config import get_mongo_config
from flask import jsonify, request, Blueprint
import os

# 創建藍圖
visitor_counter_bp = Blueprint('visitor_counter', __name__)

# 初始化 MongoDB 連接
mongo_config = get_mongo_config()
client = MongoClient(mongo_config['MONGODB_URI'], **mongo_config.get('MONGODB_OPTIONS', {}))
db = client[mongo_config['MONGODB_DBNAME']]
visits_col = db['site_visits']

# 確保索引
visits_col.create_index([('date', DESCENDING)])
visits_col.create_index([('page', 1)])

# 設置日誌
logger = logging.getLogger('visitor_counter')

def ensure_visitor_counter_initialized():
    """
    確保訪問計數器已初始化，如果不存在則創建必要的記錄
    每次調用API前自動檢查並初始化site_visits集合和文檔
    
    返回:
        bool: 初始化操作是否成功
    """
    try:
        # 檢查是否已有總訪問記錄
        total_doc = visits_col.find_one({'page': 'total'})
        if not total_doc:
            # 如果沒有，創建一個初始值為1的總訪問記錄
            visits_col.insert_one({
                'page': 'total',
                'count': 1,  # 初始值
                'created_at': datetime.now()
            })
            logger.info('已初始化訪問計數器 - 總訪問記錄')
            
            # 初始化當日訪問記錄
            today = datetime.now().strftime('%Y-%m-%d')
            visits_col.insert_one({
                'date': today,
                'page': 'all',
                'count': 1,  # 初始值為 1，表示至少有一個訪客
                'visitors': [],
                'created_at': datetime.now()
            })
            logger.info(f'已初始化{today}的訪問記錄')
            return True
        else:
            # 確保今日訪問記錄存在
            today = datetime.now().strftime('%Y-%m-%d')
            today_doc = visits_col.find_one({'date': today, 'page': 'all'})
            if not today_doc:
                visits_col.insert_one({
                    'date': today,
                    'page': 'all',
                    'count': 1,  # 初始值為 1，表示至少有一個訪客
                    'visitors': [],
                    'created_at': datetime.now()
                })
                logger.info(f'已初始化{today}的訪問記錄')
                return True
                
            logger.debug('訪問計數器已存在，無需初始化')
            return False
    except Exception as e:
        logger.error(f'初始化訪問計數器時出錯: {e}')
        return False

def _record_visit(page=None, user_agent=None, ip=None):
    """
    記錄一次網站訪問 - 所有頁面共用同一個計數器
    每個用戶每天只計算一次訪問
    
    參數:
        page: 訪問的頁面路徑 (僅用於日誌，不影響計數)
        user_agent: 瀏覽器 User-Agent
        ip: 用戶 IP 地址 (已匿名化)
    
    返回:
        dict: 包含當日訪客數和總訪問數
    """
    # 確保訪問計數器已初始化
    ensure_visitor_counter_initialized()
    
    try:
        # 當前日期 (YYYY-MM-DD 格式)
        today = datetime.now().strftime('%Y-%m-%d')
        
        # 生成用戶指紋 (簡化版)，實際可能需要更複雜的方法
        visitor_id = hash(f"{ip}_{user_agent}")
        
        # 檢查此訪客今天是否已經被計數過
        today_doc = visits_col.find_one({'date': today, 'page': 'all'})
        visitor_already_counted = today_doc and 'visitors' in today_doc and visitor_id in today_doc.get('visitors', [])
        
        # 更新今日訪問記錄 - 使用 'all' 作為頁面標識，確保所有頁面共用相同統計
        update_result = visits_col.update_one(
            {'date': today, 'page': 'all'},
            {
                # 在訪客不存在時增加計數
                '$inc': {'count': 0 if visitor_already_counted else 1},  # 修正：未計數時才增加
                '$addToSet': {'visitors': visitor_id}
            },
            upsert=True
        )
        
        # 只有在用戶今天首次訪問時才增加總計數
        if not visitor_already_counted:
            visits_col.update_one(
                {'page': 'total'},
                {'$inc': {'count': 1}},
                upsert=True
            )
            logger.info(f"記錄新訪客: {ip} - {page}")
        else:
            logger.debug(f"訪客已計數過: {ip} - {page}")
        
        # 獲取今日和總訪問計數 - 確保更新後的數據
        today_stats = visits_col.find_one({'date': today, 'page': 'all'})
        total_stats = visits_col.find_one({'page': 'total'})
        
        # 計算今日訪客數，使用 visitors 陣列長度，確保至少為 1
        today_visitors = len(today_stats.get('visitors', [])) if today_stats and 'visitors' in today_stats else 0
        # 如果當前用戶已訪問但計數為 0，則至少應為 1
        if today_visitors == 0 and visitor_id:
            today_visitors = 1
            
        return {
            'today_visitors': today_visitors,
            'total_visits': total_stats.get('count', 0) if total_stats else 0
        }
    except Exception as e:
        logger.error(f"記錄訪問數據時出錯: {e}")
        return {
            'today_visitors': 0,
            'total_visits': 0
        }

def _get_visit_stats():
    """
    獲取網站訪問統計
    
    返回:
        dict: 包含訪問統計數據
    """
    # 確保訪問計數器已初始化
    ensure_visitor_counter_initialized()
    
    try:
        # 獲取總訪問次數
        total_stats = visits_col.find_one({'page': 'total'})
        total_count = total_stats.get('count', 0) if total_stats else 0
        
        # 獲取當日訪問次數和訪客數
        today = datetime.now().strftime('%Y-%m-%d')
        
        # 獲取今日全站訪客數 (不再累加所有頁面，使用單一 'all' 頁面記錄)
        today_doc = visits_col.find_one({'date': today, 'page': 'all'})
        
        # 如果找不到今日記錄，創建一個
        if not today_doc:
            today_doc = {
                'date': today,
                'page': 'all',
                'count': 1,  # 初始值至少為 1，表示當前用戶
                'visitors': [],
                'created_at': datetime.now()
            }
            visits_col.insert_one(today_doc)
            logger.info(f'自動創建今日({today})訪問記錄')
        
        # 計算今日訪客數，優先使用 visitors 數組長度
        if 'visitors' in today_doc and isinstance(today_doc['visitors'], list):
            today_visitors = len(today_doc['visitors'])
        else:
            # 如果沒有 visitors 字段或格式不正確，使用 count 字段
            today_visitors = today_doc.get('count', 0)
        
        # 如果沒有訪客，但已有人訪問頁面，則至少應該有 1 個訪客
        if today_visitors == 0 and total_count > 0:
            today_visitors = 1
            # 更新數據庫，確保下次獲取時也是正確的
            visits_col.update_one(
                {'date': today, 'page': 'all'},
                {'$set': {'count': 1}},
                upsert=True
            )
            logger.info(f'自動修正今日({today})訪客數為 1')
        
        # 簡化返回的數據
        return {
            'total_visits': total_count,
            'today_visitors': today_visitors,
            'status': 'success',
            'last_updated': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }
    except Exception as e:
        logger.error(f"獲取訪問統計時出錯: {e}")
        return {
            'total_visits': 0,
            'today_visitors': 0,
            'status': 'error',
            'error': str(e)
        }

# 路由處理函數 - 記錄訪問
@visitor_counter_bp.route('/record', methods=['POST'])
def record_visitor():
    """處理記錄訪問請求"""
    data = request.json or {}
    page = data.get('page', 'home')
    user_agent = request.headers.get('User-Agent')
    # 獲取IP但僅保留前兩段，保護隱私
    ip = request.remote_addr
    if ip and '.' in ip:
        parts = ip.split('.')
        if len(parts) >= 2:
            ip = f"{parts[0]}.{parts[1]}.*.*"
    
    # 調用內部記錄函數
    result = _record_visit(page, user_agent, ip)
    return jsonify(result)

# 路由處理函數 - 獲取訪問統計
@visitor_counter_bp.route('/stats', methods=['GET'])
def visitor_stats():
    """處理獲取訪問統計請求"""
    # 調用內部統計函數
    stats = _get_visit_stats()
    return jsonify(stats)

# 路由處理函數 - 初始化訪問計數
@visitor_counter_bp.route('/init', methods=['GET'])
def init_visitor_stats():
    """初始化訪問統計，設置基礎計數"""
    try:
        # 確保訪問統計初始化
        result = ensure_visitor_counter_initialized()
        if result:
            return jsonify({'status': 'success', 'message': '已初始化訪問計數', 'initialized': True})
        else:
            # 檢查是否已有總訪問記錄
            total_doc = visits_col.find_one({'page': 'total'})
            if not total_doc:
                # 如果沒有，創建一個初始值為1的總訪問記錄
                visits_col.insert_one({
                    'page': 'total',
                    'count': 1,  # 初始值
                    'created_at': datetime.now()
                })
                return jsonify({'status': 'success', 'message': '已初始化訪問計數', 'count': 1})
            else:
                return jsonify({'status': 'success', 'message': '訪問計數已存在', 'count': total_doc.get('count', 1)})
    except Exception as e:
        logger.error(f"初始化訪問計數時出錯: {e}")
        return jsonify({'status': 'error', 'message': f'初始化失敗: {str(e)}'})
