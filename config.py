import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY', 'your-default-secret-key')
    #MONGODB_URI = os.environ.get('MONGODB_URI', 'mongodb://localhost:27017/yourdb')
    GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY')
    NEWSAPI_KEY = os.environ.get('NEWSAPI_KEY')
    # 其他共用設定

class DevelopmentConfig(Config):
    DEBUG = True
    ENV = 'development'

class ProductionConfig(Config):
    DEBUG = False
    ENV = 'production'

def get_config():
    env = os.environ.get('FLASK_ENV', 'development')
    if env == 'production':
        return ProductionConfig
    return DevelopmentConfig

def get_mongo_config():
    """
    獲取 MongoDB 配置，提供默認值以防環境變數未設置
    優先順序：
    1. 明確設置的 MONGODB_DBNAME 環境變數
    2. 從 MONGODB_URI 中提取的數據庫名稱
    3. 默認數據庫名稱
    """
    mongodb_uri = os.getenv('MONGODB_URI')
    mongodb_dbname = os.getenv('MONGODB_DBNAME')

    # 如果沒有設置 URI，提供默認值
    if not mongodb_uri:
        mongodb_uri = 'mongodb://localhost:27017/social_media_analyze'

    # 數據庫名稱的優先順序處理
    if not mongodb_dbname:
        # 嘗試從 URI 中提取數據庫名稱
        extracted_dbname = None
        if mongodb_uri and '/' in mongodb_uri:
            # 從 URI 中提取數據庫名稱（最後一個 / 後面的部分）
            parts = mongodb_uri.rstrip('/').split('/')
            if len(parts) > 3:  # mongodb://host:port/dbname
                extracted_dbname = parts[-1]
                # 移除查詢參數
                if '?' in extracted_dbname:
                    extracted_dbname = extracted_dbname.split('?')[0]
                # 確保提取的名稱不為空
                if not extracted_dbname:
                    extracted_dbname = None

        # 使用提取的名稱或默認名稱
        mongodb_dbname = extracted_dbname or 'social_media_analyze'

    return {
        'MONGODB_URI': mongodb_uri,
        'MONGODB_DBNAME': mongodb_dbname
    }