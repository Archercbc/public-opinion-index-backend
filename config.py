import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    """基礎配置類"""
    SECRET_KEY = os.environ.get('SECRET_KEY')
    GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY')
    NEWSAPI_KEY = os.environ.get('NEWSAPI_KEY')
    
    # MongoDB 連線優化參數
    MONGODB_MAX_POOL_SIZE = int(os.environ.get('MONGODB_MAX_POOL_SIZE', 10))
    MONGODB_MAX_IDLE_TIME_MS = int(os.environ.get('MONGODB_MAX_IDLE_TIME_MS', 30000))
    MONGODB_CONNECT_TIMEOUT_MS = int(os.environ.get('MONGODB_CONNECT_TIMEOUT_MS', 30000))
    MONGODB_SOCKET_TIMEOUT_MS = int(os.environ.get('MONGODB_SOCKET_TIMEOUT_MS', 45000))
    MONGODB_SERVER_SELECTION_TIMEOUT_MS = int(os.environ.get('MONGODB_SERVER_SELECTION_TIMEOUT_MS', 30000))
    MONGODB_WAIT_QUEUE_TIMEOUT_MS = int(os.environ.get('MONGODB_WAIT_QUEUE_TIMEOUT_MS', 30000))
    MONGODB_HEARTBEAT_FREQUENCY_MS = int(os.environ.get('MONGODB_HEARTBEAT_FREQUENCY_MS', 10000))
    MONGODB_RETRY_WRITES = os.environ.get('MONGODB_RETRY_WRITES', 'true').lower() == 'true'
    MONGODB_RETRY_READS = os.environ.get('MONGODB_RETRY_READS', 'true').lower() == 'true'
    MONGODB_W = int(os.environ.get('MONGODB_W', 1))
    MONGODB_JOURNAL = os.environ.get('MONGODB_JOURNAL', 'true').lower() == 'true'
    MONGODB_APP_NAME = os.environ.get('MONGODB_APP_NAME', 'legislator_recall_backend')

class DevelopmentConfig(Config):
    """本地開發環境配置"""
    DEBUG = True
    ENV = 'development'
    # 開發環境使用本地 MongoDB
    MONGODB_URI = 'mongodb://localhost:27017'
    MONGODB_DBNAME = 'legislator_recall'

class RailwayConfig(Config):
    """Railway MongoDB 生產環境配置"""
    DEBUG = False
    ENV = 'production'
    
    @property
    def MONGODB_URI(self):
        uri = os.environ.get('RAILWAY_URI')
        if not uri:
            # 預設連接字串
            uri = 'mongodb://mongo:KCRGRePkMTLHeJBMUQVSgRoUHFlsxRPE@shortline.proxy.rlwy.net:11709'
            print("警告：使用預設的 Railway MongoDB 連接字串，請確認連接參數是否正確")
        return uri
    
    @property
    def MONGODB_DBNAME(self):
        return os.environ.get('RAILWAY_DBNAME', 'legislator_recall')

def get_config():
    """根據環境變數自動選擇配置
    
    - development: 本地開發環境
    - production: Railway 生產環境
    """
    # 每次重新讀取環境變數，避免使用緩存
    config = os.environ.get('FLASK_CONFIG', 'development').lower()
    
    # 顯示當前使用的配置模式
    print(f"使用配置模式: {config}")
    
    # 在 Render 環境中強制使用 production
    if os.environ.get('IS_RENDER') == 'true':
        print("確認在 Render 環境中，強制使用 production 配置")
        return RailwayConfig
    
    # 判斷是否使用生產環境
    if config == 'production':
        return RailwayConfig
    else:
        # 預設使用開發環境配置
        return DevelopmentConfig

def get_mongo_config():
    """
    根據當前配置獲取 MongoDB 連接資訊
    自動根據環境選擇本地或 Fly.io 數據庫
    並返回優化的連線參數
    """
    config = get_config()()  # 獲取配置實例

    mongodb_uri = config.MONGODB_URI
    mongodb_dbname = config.MONGODB_DBNAME

    # 添加 MongoDB 連線優化參數
    mongo_options = {
        'maxPoolSize': config.MONGODB_MAX_POOL_SIZE,
        'maxIdleTimeMS': config.MONGODB_MAX_IDLE_TIME_MS,
        'connectTimeoutMS': config.MONGODB_CONNECT_TIMEOUT_MS,
        'socketTimeoutMS': config.MONGODB_SOCKET_TIMEOUT_MS,
        'serverSelectionTimeoutMS': config.MONGODB_SERVER_SELECTION_TIMEOUT_MS,
        'waitQueueTimeoutMS': config.MONGODB_WAIT_QUEUE_TIMEOUT_MS,
        'heartbeatFrequencyMS': config.MONGODB_HEARTBEAT_FREQUENCY_MS,
        'retryWrites': config.MONGODB_RETRY_WRITES,
        'retryReads': config.MONGODB_RETRY_READS,
        'w': config.MONGODB_W,
        'journal': config.MONGODB_JOURNAL,
        'appName': config.MONGODB_APP_NAME
    }    # 輸出連接信息（僅在開發環境）
    if config.ENV == 'development':
        print(f"MongoDB 連接: {config.ENV} 環境")
        print(f"MongoDB URI: {mongodb_uri}")
        print(f"MongoDB 資料庫: {mongodb_dbname}")
    else:
        print(f"MongoDB 連接: 正式環境 (Railway)")
        print(f"MongoDB 資料庫: {mongodb_dbname}")

    return {
        'MONGODB_URI': mongodb_uri,
        'MONGODB_DBNAME': mongodb_dbname,
        'MONGODB_OPTIONS': mongo_options
    }