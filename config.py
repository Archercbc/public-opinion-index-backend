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
    獲取 MongoDB 配置，支持 MongoDB Atlas 和本地 MongoDB
    優先順序：
    1. 環境變數 MONGODB_URI（用於 Atlas 或其他雲端服務）
    2. 本地 MongoDB 連接（開發環境）
    """
    mongodb_uri = os.getenv('MONGODB_URI')
    mongodb_dbname = os.getenv('MONGODB_DBNAME', 'legislator_recall')

    # 如果沒有設置 URI，根據環境提供默認值
    if not mongodb_uri:
        env = os.getenv('FLASK_ENV', 'development')
        if env == 'production':
            # 生產環境必須設置 MONGODB_URI
            raise ValueError("MONGODB_URI environment variable is required in production")
        else:
            # 開發環境使用本地 MongoDB
            mongodb_uri = 'mongodb://localhost:27017'

    # 對於 MongoDB Atlas URI，數據庫名稱通常在 URI 中指定
    if 'mongodb+srv://' in mongodb_uri or 'mongodb://' in mongodb_uri:
        # 檢查 URI 中是否已包含數據庫名稱
        if '/' in mongodb_uri and '?' in mongodb_uri:
            # 格式：mongodb+srv://user:pass@cluster.mongodb.net/dbname?options
            uri_parts = mongodb_uri.split('/')
            if len(uri_parts) > 3:
                db_part = uri_parts[3].split('?')[0]
                if db_part and db_part != '':
                    mongodb_dbname = db_part
        elif not mongodb_uri.endswith('/'):
            # 如果 URI 沒有指定數據庫，添加默認數據庫名稱
            separator = '/' if not mongodb_uri.endswith('/') else ''
            mongodb_uri = f"{mongodb_uri}{separator}{mongodb_dbname}"

    print(f"MongoDB Configuration:")
    print(f"  URI: {mongodb_uri}")
    print(f"  Database: {mongodb_dbname}")

    return {
        'MONGODB_URI': mongodb_uri,
        'MONGODB_DBNAME': mongodb_dbname
    }