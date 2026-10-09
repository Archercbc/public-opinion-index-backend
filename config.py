import os
from dotenv import load_dotenv
import logging

load_dotenv()

logger = logging.getLogger(__name__)

class Config:
    """基礎配置類"""
    SECRET_KEY = os.environ.get('SECRET_KEY', 'dev-secret-key')
    GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY')
    NEWSAPI_KEY = os.environ.get('NEWSAPI_KEY')
    
    # MongoDB 基本配置
    MONGODB_URI = "mongodb://localhost:27017"
    MONGODB_DBNAME = "legislator_recall"
    
    # MongoDB 連線優化參數
    MONGODB_MAX_POOL_SIZE = 10
    MONGODB_MAX_IDLE_TIME_MS = 30000
    MONGODB_CONNECT_TIMEOUT_MS = 30000
    MONGODB_SOCKET_TIMEOUT_MS = 45000
    MONGODB_SERVER_SELECTION_TIMEOUT_MS = 30000
    MONGODB_WAIT_QUEUE_TIMEOUT_MS = 30000
    MONGODB_HEARTBEAT_FREQUENCY_MS = 10000
    MONGODB_RETRY_WRITES = True
    MONGODB_RETRY_READS = True
    MONGODB_W = 1
    MONGODB_JOURNAL = True
    MONGODB_APP_NAME = 'legislator_recall_backend'

    # 立委選舉區選舉人總數字典 (第11屆)
    ELECTORAL_COUNT = {
    "丁學忠": {"district": "台北市第三選舉區", "electoral_count": 235845},
    "牛煦庭": {"district": "台北市第六選舉區", "electoral_count": 235790},
    "王鴻薇": {"district": "台北市第一選舉區", "electoral_count": 224816},
    "江啟臣": {"district": "台中市第八選舉區", "electoral_count": 334956},
    "呂玉玲": {"district": "雲林縣第二選舉區", "electoral_count": 330024},
    "李彥秀": {"district": "台北市第四選舉區", "electoral_count": 261330},
    "林沛祥": {"district": "基隆市選舉區", "electoral_count": 308092},
    "林思銘": {"district": "苗栗縣第一選舉區", "electoral_count": 251050},
    "林德福": {"district": "新北市第九選舉區", "electoral_count": 263332},
    "邱若華": {"district": "桃園市第六選舉區", "electoral_count": 254778},
    "邱鎮軍": {"district": "彰化縣第二選舉區", "electoral_count": 333779},
    "洪孟楷": {"district": "新北市第一選舉區", "electoral_count": 357901},
    "徐巧芯": {"district": "台北市第七選舉區", "electoral_count": 238822},
    "徐欣瑩": {"district": "新竹縣第一選舉區", "electoral_count": 367078},
    "馬文君": {"district": "南投縣第一選舉區", "electoral_count": 297894},
    "張其祿": {"district": "台南市第五選舉區", "electoral_count": 315522},
    "張嘉郡": {"district": "雲林縣第一選舉區", "electoral_count": 314455},
    "梁文傑": {"district": "台北市第二選舉區", "electoral_count": 233936},
    "莊瑞雄": {"district": "屏東縣第二選舉區", "electoral_count": 309438},
    "陳玉珍": {"district": "金門縣選舉區", "electoral_count": 134063},
    "陳建仁": {"district": "台北市第九選舉區", "electoral_count": 240533},
    "陳昭姿": {"district": "台北市第十選舉區", "electoral_count": 245423},
    "陳椒華": {"district": "台南市第六選舉區", "electoral_count": 318095},
    "陳雪生": {"district": "苗栗縣第二選舉區", "electoral_count": 324881},
    "陳學聖": {"district": "桃園市第五選舉區", "electoral_count": 302133},
    "曾銘宗": {"district": "新北市第六選舉區", "electoral_count": 290412},
    "游毓蘭": {"district": "台北市第八選舉區", "electoral_count": 281424},
    "黃仁": {"district": "台中市第五選舉區", "electoral_count": 328423},
    "黃國書": {"district": "台中市第七選舉區", "electoral_count": 339084},
    "黃健豪": {"district": "新竹市選舉區", "electoral_count": 356870},
    "楊瓊瓔": {"district": "台中市第四選舉區", "electoral_count": 334423},
    "萬美玲": {"district": "桃園市第四選舉區", "electoral_count": 282373},
    "葉元之": {"district": "新北市第十選舉區", "electoral_count": 279889},
    "廖先翔": {"district": "台中市第六選舉區", "electoral_count": 320956},
    "廖偉翔": {"district": "新北市第七選舉區", "electoral_count": 354567},
    "劉建國": {"district": "雲林縣第二選舉區", "electoral_count": 330024},
    "歐陽立委": {"district": "台北市第十一選舉區", "electoral_count": 245000},
    "蔡培慧": {"district": "南投縣第二選舉區", "electoral_count": 280423},
    "蔡適應": {"district": "基隆市選舉區", "electoral_count": 308092},
    "賴士葆": {"district": "台北市第八選舉區", "electoral_count": 281424},
    "賴惠員": {"district": "嘉義縣第二選舉區", "electoral_count": 265678},
    "鄭正鈐": {"district": "新竹市選舉區", "electoral_count": 356870},
    "魯明哲": {"district": "桃園市第三選舉區", "electoral_count": 326940},
    "顏寬恒": {"district": "台中市第二選舉區", "electoral_count": 354123},
    "羅廷瑋": {"district": "南投縣第一選舉區", "electoral_count": 297894},
    "羅明才": {"district": "台中市第一選舉區", "electoral_count": 345678},
    "羅智強": {"district": "台北市第五選舉區", "electoral_count": 240496},
    "謝衣鳳": {"district": "花蓮縣選舉區", "electoral_count": 267894},
    "高虹安": {"district": "新竹市選舉區", "electoral_count": 356870}
}

class DevelopmentConfig(Config):
    """本地開發環境配置"""
    DEBUG = True
    ENV = 'development'
    
    MONGODB_URI = os.environ.get('MONGODB_ATLAS_URI', os.environ.get('MONGODB_URI', 'mongodb://localhost:27017'))
    MONGODB_DBNAME = os.environ.get('MONGODB_ATLAS_DBNAME', 'legislator_recall')

class AtlasConfig(Config):
    """MongoDB Atlas 雲端生產環境配置"""
    DEBUG = False
    ENV = 'production'
    # 生產環境使用 MongoDB Atlas
    MONGODB_URI = os.environ.get('MONGODB_ATLAS_URI', 'mongodb://localhost:27017')
    MONGODB_DBNAME = os.environ.get('MONGODB_ATLAS_DBNAME', 'legislator_recall')

# 根據環境變數選擇配置
FLASK_CONFIG = os.environ.get('FLASK_CONFIG', 'development').lower()

if FLASK_CONFIG == 'production':
    CurrentConfig = AtlasConfig
else:
    CurrentConfig = DevelopmentConfig