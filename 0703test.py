#!/usr/bin/env python3
# -*- coding: utf-8 -*-

from pymongo import MongoClient
import os
from datetime import datetime

# === 1. MongoDB 連接設置 ===
try:
    # 嘗試從環境變量獲取 MongoDB URI，如果沒有則使用本地連接
    mongo_uri = os.getenv('MONGO_URI', 'mongodb://localhost:27017/')
    client = MongoClient(mongo_uri)
    db = client.legislator_recall     # 數據庫名稱
    collection = db.legislators  # 集合名稱
    
    # 測試連接
    client.admin.command('ping')
    print("✅ MongoDB 連接成功")
    print(f"📊 legislators 集合共有 {collection.count_documents({})} 筆記錄")
    
except Exception as e:
    print(f"❌ MongoDB 連接失敗: {e}")
    exit(1)

# === 2. 成案立委名單 ===
july26_names = [
    "傅崐萁", "黃建賓", "鄭正鈐", "林沛祥", "萬美玲", "魯明哲",
    "涂權吉", "牛煦庭", "廖先翔", "羅廷瑋", "黃健豪", "廖偉翔",
    "邱若華", "丁學忠", "葉元之", "王鴻薇", "李彥秀", "徐巧芯",
    "賴士葆", "羅智強", "洪孟楷", "張智倫", "林德福", "呂玉玲"
]
august23_names = ["馬文君", "游顥"]

# === 3. 插入罷免投票日到 recall_data ===
def set_recall_date(name: str, date_str: str, note: str):
    collection.update_one(
        {"name": name},
        {
            "$set": {
                "recall_data.罷免投票日": date_str,
                "recall_data.罷免狀態": "已成案",
                "recall_data.罷免備註": note
            }
        }
    )
    print(f"✅ 已更新：{name} → {date_str}")

# 處理 7/26
for name in july26_names:
    set_recall_date(name, "2025-07-26", "第一次罷免日期")

# 處理 8/23
for name in august23_names:
    set_recall_date(name, "2025-08-23", "第二次罷免投票")

# 處理尚在補件中的人
all_set_names = set(july26_names + august23_names)
pending = collection.find({"name": {"$nin": list(all_set_names)}})

for doc in pending:
    name = doc["name"]
    collection.update_one(
        {"name": name},
        {
            "$set": {
                "recall_data.罷免投票日": None,
                "recall_data.罷免狀態": "補件中",
                "recall_data.罷免備註": "尚在等待中選會審查"
            }
        }
    )
    print(f"📌 補件中：{name}")

print("🎉 全部完成")

# === 4. 驗證更新結果 ===
print("\n=== 更新結果驗證 ===")
print(f"📋 7/26 罷免投票人數: {len(july26_names)} 人")
print(f"📋 8/23 罷免投票人數: {len(august23_names)} 人")

# 統計各種狀態的人數
status_count = {}
for doc in collection.find({}, {"name": 1, "recall_data.罷免狀態": 1}):
    status = doc.get("recall_data", {}).get("罷免狀態", "未設置")
    status_count[status] = status_count.get(status, 0) + 1

print("\n📊 罷免狀態統計:")
for status, count in status_count.items():
    print(f"  {status}: {count} 人")

# 關閉連接
client.close()
print("\n🔐 MongoDB 連接已關閉")