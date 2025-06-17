"""
MongoDB 資料清理工具
用於清理本地 MongoDB 中的無用資料和欄位
"""

import os
import sys
import pymongo
from pymongo import MongoClient
from dotenv import load_dotenv
from datetime import datetime

# 載入環境變數
load_dotenv()

# 本地 MongoDB 資訊
LOCAL_URI = 'mongodb://localhost:27017'
LOCAL_DBNAME = 'legislator_recall'

def connect_to_mongodb():
    """連接到本地 MongoDB"""
    try:
        # 連接到本地 MongoDB
        client = MongoClient(LOCAL_URI)
        db = client[LOCAL_DBNAME]
        
        # 測試連接
        client.admin.command('ping')
        print(f"✅ 成功連接到本地 MongoDB: {LOCAL_URI}")
        print(f"✅ 使用資料庫: {LOCAL_DBNAME}")
        
        return client, db
    except Exception as e:
        print(f"❌ 本地 MongoDB 連接失敗: {str(e)}")
        return None, None

def cleanup_legislators_collection(db):
    """清理 legislators 集合中的無用欄位"""
    print("\n清理 legislators 集合...")
    
    # 檢查集合是否存在
    if 'legislators' not in db.list_collection_names():
        print("❌ legislators 集合不存在")
        return
    
    # 獲取集合
    legislators_col = db['legislators']
    total_docs = legislators_col.count_documents({})
    print(f"總共有 {total_docs} 個立委資料")
    
    # 要移除的欄位 - 整個欄位直接刪除
    fields_to_remove = [
        'constituencyaddress',
        'education',
        'experience',
        'fax',
        'phone'
    ]
    
    # 建立更新操作
    update_op = {
        '$unset': {field: "" for field in fields_to_remove}
    }
    
    # 執行更新
    try:
        result = legislators_col.update_many({}, update_op)
        print(f"✅ 已更新 {result.modified_count} 個立委資料，移除無用欄位")
    except Exception as e:
        print(f"❌ 更新立委資料時發生錯誤: {str(e)}")

def cleanup_crawler_data(db):
    """清理 Crawler_data 集合中的無用資料 - 刪除 legislator_id 欄位及留言內容為空或圖片的整筆資料"""
    print("\n清理 Crawler_data 集合...")
    
    # 檢查集合是否存在
    if 'Crawler_data' not in db.list_collection_names():
        print("❌ Crawler_data 集合不存在")
        return
    
    # 獲取集合
    crawler_col = db['Crawler_data']
    total_docs = crawler_col.count_documents({})
    print(f"總共有 {total_docs} 個爬蟲資料")
    
    # 1. 從所有文檔中刪除 legislator_id 欄位
    try:
        result = crawler_col.update_many({}, {"$unset": {"legislator_id": ""}})
        print(f"✅ 已從 {result.modified_count} 個文檔中刪除 legislator_id 欄位")
    except Exception as e:
        print(f"❌ 刪除 legislator_id 欄位時發生錯誤: {str(e)}")
    
    # 檢查留言內容欄位名稱
    content_field_name = None
    possible_content_fields = ["content", "message", "comment", "text", "留言內容", "內容"]
    
    for field in possible_content_fields:
        field_exists_count = crawler_col.count_documents({field: {"$exists": True}})
        if field_exists_count > 0:
            content_field_name = field
            print(f"✅ 找到留言內容欄位: '{content_field_name}' (存在於 {field_exists_count} 個文檔中)")
            break
    
    if not content_field_name:
        print("❌ 無法確定留言內容欄位名稱，跳過留言內容相關的清理")
        return
    
    # 2. 刪除留言內容為空的整筆資料
    try:
        result = crawler_col.delete_many({
            content_field_name: {"$in": ["", None]}
        })
        print(f"✅ 已刪除 {result.deleted_count} 個留言內容為空的整筆資料")
    except Exception as e:
        print(f"❌ 刪除空留言時發生錯誤: {str(e)}")
    
    # 3. 刪除留言內容只包含圖片檔名的整筆資料
    try:
        result = crawler_col.delete_many({
            "$or": [
                {content_field_name: {"$regex": r"\.jpg$", "$options": "i"}},
                {content_field_name: {"$regex": r"\.gif$", "$options": "i"}},
                {content_field_name: {"$regex": r"\.png$", "$options": "i"}},
                {content_field_name: {"$regex": r"\.jpeg$", "$options": "i"}}
            ]
        })
        print(f"✅ 已刪除 {result.deleted_count} 個只包含圖片檔名的整筆資料")
    except Exception as e:
        print(f"❌ 刪除圖片檔名留言時發生錯誤: {str(e)}")

def cleanup_invalid_legislators(db):
    """清理不在 legislators 集合中的立委資料（刪除整筆資料）"""
    print("\n清理不在立委名單中的資料...")
    
    # 檢查集合是否存在
    if 'legislators' not in db.list_collection_names() or 'Crawler_data' not in db.list_collection_names():
        print("❌ legislators 或 Crawler_data 集合不存在")
        return
    
    # 獲取所有有效立委名稱
    valid_names = set()
    legislators_col = db['legislators']
    for legislator in legislators_col.find({}, {"name": 1}):
        if "name" in legislator:
            valid_names.add(legislator["name"])
    
    print(f"找到 {len(valid_names)} 個有效立委名稱")
    
    # 刪除不在有效名單中的立委資料（整筆資料）
    crawler_col = db['Crawler_data']
    try:
        result = crawler_col.delete_many({
            "name": {"$nin": list(valid_names)}
        })
        print(f"✅ 已刪除 {result.deleted_count} 個不在立委名單中的整筆資料")
    except Exception as e:
        print(f"❌ 刪除無效立委資料時發生錯誤: {str(e)}")
        
    # 顯示無效的立委名稱
    try:
        invalid_names = set()
        for doc in crawler_col.find({}, {"name": 1}):
            if "name" in doc and doc["name"] not in valid_names:
                invalid_names.add(doc["name"])
        
        if invalid_names:
            print(f"以下 {len(invalid_names)} 個名稱不在立委名單中:")
            for name in sorted(invalid_names):
                print(f"  - {name}")
    except Exception as e:
        print(f"❌ 列出無效立委名稱時發生錯誤: {str(e)}")

def inspect_crawler_data(db):
    """檢查 Crawler_data 集合中的資料結構，不進行任何刪除操作"""
    print("\n檢查 Crawler_data 集合的資料結構...")
    
    # 檢查集合是否存在
    if 'Crawler_data' not in db.list_collection_names():
        print("❌ Crawler_data 集合不存在")
        return
    
    # 獲取集合
    crawler_col = db['Crawler_data']
    total_docs = crawler_col.count_documents({})
    print(f"總共有 {total_docs} 個爬蟲資料")
    
    # 檢查一筆完整的文檔
    if total_docs > 0:
        sample_doc = crawler_col.find_one({})
        print("\n文檔結構樣本:")
        for key, value in sample_doc.items():
            value_str = str(value)
            if len(value_str) > 100:
                value_str = value_str[:100] + "..."

            print(f"  {key}: {value_str}")
    
    # 檢查留言內容欄位
    content_field_name = None
    possible_content_fields = ["content", "message", "comment", "text", "留言內容", "內容"]
    
    print("\n檢查可能的留言內容欄位:")
    for field in possible_content_fields:
        field_exists_count = crawler_col.count_documents({field: {"$exists": True}})
        print(f"  '{field}' 欄位存在於 {field_exists_count} 個文檔中")
        if field_exists_count > 0 and content_field_name is None:
            content_field_name = field
    
    if content_field_name:
        print(f"\n使用 '{content_field_name}' 作為留言內容欄位")
        
        # 檢查留言內容為空的數量
        empty_count = crawler_col.count_documents({content_field_name: {"$in": ["", None]}})
        print(f"發現 {empty_count} 個留言內容為空的資料")
        
        # 檢查留言內容包含圖片檔名的數量
        image_count = crawler_col.count_documents({
            "$or": [
                {content_field_name: {"$regex": r"\.jpg$", "$options": "i"}},
                {content_field_name: {"$regex": r"\.gif$", "$options": "i"}},
                {content_field_name: {"$regex": r"\.png$", "$options": "i"}},
                {content_field_name: {"$regex": r"\.jpeg$", "$options": "i"}}
            ]
        })
        print(f"發現 {image_count} 個只包含圖片檔名的資料")
        
        # 顯示一些留言內容樣本
        print("\n留言內容樣本:")
        for i, doc in enumerate(crawler_col.find({content_field_name: {"$exists": True}}).limit(5)):
            content = doc.get(content_field_name, "")
            print(f"  樣本 {i+1}: {content[:100]}{'...' if len(str(content)) > 100 else ''}")
    else:
        print("\n❌ 無法確定留言內容欄位名稱")

def display_collection_stats(db):
    """顯示集合統計資訊"""
    print("\n資料庫統計資訊:")
    
    # 顯示所有集合
    collections = db.list_collection_names()
    print(f"總共有 {len(collections)} 個集合")
    
    for coll_name in collections:
        doc_count = db[coll_name].count_documents({})
        print(f"- {coll_name}: {doc_count} 個文檔")
        
        # 顯示集合大小
        stats = db.command("collStats", coll_name)
        size_mb = stats["size"] / (1024 * 1024)
        print(f"  大小: {size_mb:.2f} MB")
        
        # 顯示集合中的欄位
        if doc_count > 0:
            sample = db[coll_name].find_one()
            print(f"  欄位: {', '.join(sample.keys())}")

def main():
    """主函數"""
    print("=" * 60)
    print("本地 MongoDB 資料清理工具".center(60))
    print("=" * 60)
    
    # 連接到本地 MongoDB
    client, db = connect_to_mongodb()
    if client is None or db is None:
        print("❌ 無法連接到本地 MongoDB，請確保 MongoDB 服務已啟動")
        return
    
    try:
        # 顯示清理前的統計資訊
        print("\n清理前的資料庫統計:")
        display_collection_stats(db)
        
        # 清理選項選單
        print("\n選項:")
        print("1. 清理 legislators 集合中的無用欄位")
        print("2. 清理 Crawler_data 集合中的無用資料")
        print("3. 刪除不在立委名單中的資料")
        print("4. 執行所有清理操作")
        print("5. 僅檢查 Crawler_data 集合的資料結構（不刪除任何資料）")
        
        choice = input("\n請選擇選項 (1-5): ").strip()
        
        # 如果選擇檢查資料結構，則不需要確認
        if choice == '5':
            inspect_crawler_data(db)
            return
        
        # 確認是否繼續
        print("\n⚠️ 此操作將永久刪除部分資料，且無法恢復！")
        confirm = input("是否繼續? (y/n): ").strip().lower()
        if confirm != 'y':
            print("已取消操作")
            return
        
        # 執行清理操作
        if choice == '1':
            cleanup_legislators_collection(db)
        elif choice == '2':
            cleanup_crawler_data(db)
        elif choice == '3':
            cleanup_invalid_legislators(db)
        elif choice == '4':
            cleanup_legislators_collection(db)
            cleanup_crawler_data(db)
            cleanup_invalid_legislators(db)
        else:
            print("❌ 無效選項")
            return
        
        # 顯示清理後的統計資訊
        print("\n清理後的資料庫統計:")
        display_collection_stats(db)
        
        print("\n✅ 資料清理完成!")
        
        # 詢問是否要遷移到 Railway
        print("\n是否要將清理後的資料遷移到 Railway? (y/n)")
        migrate_choice = input().strip().lower()
        if migrate_choice == 'y':
            print("\n請執行 migrate_to_railway.py 腳本進行資料遷移")
            print("命令: python migrate_to_railway.py")
    
    except Exception as e:
        print(f"\n❌ 清理過程中發生錯誤: {str(e)}")
    
    finally:
        # 關閉連接
        if client:
            client.close()
            print("\n已關閉 MongoDB 連接")

if __name__ == "__main__":
    main()
