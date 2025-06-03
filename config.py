import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    """基礎配置類"""
    SECRET_KEY = os.environ.get('SECRET_KEY')
    GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY')
    NEWSAPI_KEY = os.environ.get('NEWSAPI_KEY')

class DevelopmentConfig(Config):
    """開發環境配置"""
    DEBUG = True
    ENV = 'development'
    # 開發環境使用本地 MongoDB
    MONGODB_URI = 'mongodb://localhost:27017'
    MONGODB_DBNAME = 'legislator_recall'

class ProductionConfig(Config):
    """生產環境配置"""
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
    """根據環境變數自動選擇配置 - 只有開發和生產兩種環境"""
    env = os.environ.get('FLASK_ENV', 'development').lower()

    if env == 'production':
        config_class = ProductionConfig
    else:
        # 預設使用開發環境配置
        config_class = DevelopmentConfig

    return config_class

def get_mongo_config():
    """
    根據當前配置獲取 MongoDB 連接資訊
    自動根據環境選擇本地或雲端數據庫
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

    return {
        'MONGODB_URI': mongodb_uri,
        'MONGODB_DBNAME': mongodb_dbname
    }