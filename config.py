import os

# Flask 相關設定
#SECRET_KEY = os.environ.get('SECRET_KEY', 'your-default-secret-key')

# MongoDB 設定（未來可用）
#MONGODB_URI = os.environ.get('MONGODB_URI', 'mongodb://localhost:27017/yourdb')  # 若未來要用 MongoDB，請在 .env 設定 MONGODB_URI

# 其他 API 金鑰、第三方服務設定
GEMINI_API_KEY = os.environ.get('GEMINI_API_KEY')
NEWSAPI_KEY = os.environ.get('NEWSAPI_KEY')

# 請將所有敏感設定都集中於此檔案，並於 .env 設定對應值 