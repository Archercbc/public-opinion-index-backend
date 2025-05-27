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
    return {
        'MONGODB_URI': os.getenv('MONGODB_URI'),
        'MONGODB_DBNAME': os.getenv('MONGODB_DBNAME')
    } 