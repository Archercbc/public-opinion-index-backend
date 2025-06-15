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
    """開發環境配置"""
    DEBUG = True
    ENV = 'development'
    # 開發環境使用本地 MongoDB
    MONGODB_URI = 'mongodb://localhost:27017'
    MONGODB_DBNAME = 'legislator_recall'

class RailwayConfig(Config):
    """Railway 環境配置"""
    DEBUG = False
    ENV = 'railway'

    @property
    def MONGODB_URI(self):
        uri = os.environ.get('RAILWAY_URI')
        if not uri:
            uri = os.environ.get('MONGODB_URI')  # 備用選項
        if not uri:
            raise ValueError("RAILWAY_URI or MONGODB_URI environment variable is required for Railway deployment")
        return uri

    @property
    def MONGODB_DBNAME(self):
        return os.environ.get('RAILWAY_DBNAME', os.environ.get('MONGODB_DBNAME', 'legislator_recall'))

class ProductionConfig(Config):
    """生產環境配置 (Atlas)"""
    DEBUG = False
    ENV = 'production'

    @property
    def MONGODB_URI(self):
        uri = os.environ.get('MONGODB_URI')
        if not uri:
            raise ValueError("MONGODB_URI environment variable is required in production")
        return uri

    @property
    def MONGODB_DBNAME(self):
        return os.environ.get('MONGODB_DBNAME', 'legislator_recall')

def get_config():
    """根據環境變數自動選擇配置"""
    env = os.environ.get('FLASK_ENV', 'development').lower()

    # 檢查是否在 Railway 環境中
    if os.environ.get('RAILWAY_URI'):
        return RailwayConfig
    elif env == 'production':
        return ProductionConfig
    else:
        # 預設使用開發環境配置
        return DevelopmentConfig

def get_mongo_config():
    """
    根據當前配置獲取 MongoDB 連接資訊
    自動根據環境選擇本地、Railway 或 Atlas 數據庫
    並返回優化的連線參數
    """
    config = get_config()()  # 獲取配置實例

    mongodb_uri = config.MONGODB_URI
    mongodb_dbname = config.MONGODB_DBNAME

    # 對於 Atlas URI，確保包含數據庫名稱
    if mongodb_uri and 'mongodb+srv://' in mongodb_uri:
        if not mongodb_uri.count('/') >= 3 or '?' in mongodb_uri.split('/')[-1]:
            # 如果 URI 沒有指定數據庫名稱，添加它
            if '?' in mongodb_uri:
                base_uri, params = mongodb_uri.split('?', 1)
                if not base_uri.endswith('/'):
                    base_uri += '/'
                mongodb_uri = f"{base_uri}{mongodb_dbname}?{params}"
            else:
                if not mongodb_uri.endswith('/'):
                    mongodb_uri += '/'
                mongodb_uri += mongodb_dbname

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
    }

    return {
        'MONGODB_URI': mongodb_uri,
        'MONGODB_DBNAME': mongodb_dbname,
        'MONGODB_OPTIONS': mongo_options
    }