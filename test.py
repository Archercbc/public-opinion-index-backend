from pymongo import MongoClient
import os

# 請將此處替換為你在 Render 上使用的實際連線字串
# 或者從環境變數讀取 os.environ.get("MONGO_URI")
MONGO_URI = "mongodb+srv://a111223013:AEpZcQNA9kjqM3vn@legislator-recall.root88g.mongodb.net/legislator_recall?retryWrites=true&w=majority&appName=legislator-recall"

try:
    client = MongoClient(MONGO_URI)
    # 嘗試訪問一個數據庫，例如 'legislator_recall'
    db = client.legislator_recall
    # 嘗試列出集合，這會觸發實際連線
    print(db.list_collection_names())
    print("✅ 成功連線到 MongoDB Atlas！")
    client.close()
except Exception as e:
    print(f"❌ 連線到 MongoDB Atlas 失敗: {e}")