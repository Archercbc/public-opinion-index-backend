from pymongo import MongoClient
from datetime import datetime, timedelta
import re

def clean_mongodb_date_fields(db_name: str, collection_name: str, date_field: str, mongo_uri: str = "mongodb://localhost:27017/"):
    try:
        client = MongoClient(mongo_uri)
        db = client[db_name]
        collection = db[collection_name]

        print(f"開始清洗資料庫: {db_name}, 集合: {collection_name}, 欄位: {date_field}")

        # 查詢所有指定日期欄位中包含非標準字串的文檔
        query = {
            date_field: {
                "$type": "string",  # 確保是字串類型
                "$regex": "前|小時|分鐘|天|週|月|年|已\s*編輯" # 考慮 "已 編輯" 這種情況
            }
        }
        
        documents_to_update = collection.find(query)
        update_count = 0

        for doc in documents_to_update:
            original_date_str = doc[date_field]
            cleaned_date_str = original_date_str
            
            # 移除 "(已編輯)"，包括多個空格的情況
            cleaned_date_str = re.sub(r' \(已\s*編輯\)', '', cleaned_date_str).strip()

            new_date = None
            try:
                now = datetime.now() # 以當前時間作為基準

                match_years = re.match(r'(\d+)\s*年前', cleaned_date_str)
                match_months = re.match(r'(\d+)\s*個月前', cleaned_date_str)
                match_weeks = re.match(r'(\d+)\s*週前', cleaned_date_str) # 新增週前
                match_days = re.match(r'(\d+)\s*天前', cleaned_date_str)
                match_hours = re.match(r'(\d+)\s*小時前', cleaned_date_str)
                match_minutes = re.match(r'(\d+)\s*分鐘前', cleaned_date_str)
                match_seconds = re.match(r'(\d+)\s*秒前', cleaned_date_str)
                match_days2 = re.match(r'(\d+)\s*天', cleaned_date_str)
                match_hours2 = re.match(r'(\d+)\s*小時', cleaned_date_str)
                match_minutes2 = re.match(r'(\d+)\s*分鐘', cleaned_date_str)
                match_seconds2 = re.match(r'(\d+)\s*秒', cleaned_date_str)
                

                if match_years:
                    years_ago = int(match_years.group(1))
                    new_date = now - timedelta(days=years_ago * 365) # 簡化處理，不考慮閏年
                elif match_months:
                    months_ago = int(match_months.group(1))
                    new_date = now - timedelta(days=months_ago * 30) # 簡化處理
                elif match_weeks: # 優先於天數處理，因為週數是天數的倍數
                    weeks_ago = int(match_weeks.group(1))
                    new_date = now - timedelta(weeks=weeks_ago)
                elif match_days:
                    days_ago = int(match_days.group(1))
                    new_date = now - timedelta(days=days_ago)
                elif match_hours:
                    hours_ago = int(match_hours.group(1))
                    new_date = now - timedelta(hours=hours_ago)
                elif match_minutes:
                    minutes_ago = int(match_minutes.group(1))
                    new_date = now - timedelta(minutes=minutes_ago)
                elif match_seconds:
                    seconds_ago = int(match_seconds.group(1))
                    new_date = now - timedelta(seconds=seconds_ago)
                elif match_days2:
                    days_ago = int(match_days2.group(1))
                    new_date = now - timedelta(days=days_ago)
                elif match_hours2:
                    hours_ago = int(match_hours2.group(1))
                    new_date = now - timedelta(hours=hours_ago)
                elif match_minutes2:
                    minutes_ago = int(match_minutes2.group(1))
                    new_date = now - timedelta(minutes=minutes_ago)
                elif match_seconds2:
                    seconds_ago = int(match_seconds2.group(1))
                    new_date = now - timedelta(seconds=seconds_ago)

                else:
                    # 如果不是相對時間描述，並且沒有被上面的 regex 捕獲，可以嘗試直接解析
                    # 例如，如果有些是正常的日期字串，但一開始被 regex 誤捕獲了
                    try:
                        new_date = datetime.fromisoformat(cleaned_date_str)
                    except ValueError:
                        new_date = None # 確實無法解析
                        
            except Exception as e:
                print(f"警告: 無法解析相對時間 '{cleaned_date_str}' (源: '{original_date_str}') - {e}")
                new_date = None

            if new_date:
                # 將新日期格式化為 YYYY-MM-DD 字串，
                # 這是你後端查詢時間範圍時所期待的格式
                updated_value = new_date.strftime('%Y-%m-%d')
                
                # 如果希望儲存為 MongoDB 的 BSON Date 類型，可以使用：
                # updated_value = new_date 

                collection.update_one(
                    {'_id': doc['_id']},
                    {'$set': {date_field: updated_value}}
                )
                update_count += 1
                print(f"已更新文檔 ID: {doc['_id']}，將 '{original_date_str}' 轉換為 '{updated_value}'")
            else:
                # 如果無法解析，印出警告但不修改，以便手動檢查
                print(f"跳過文檔 ID: {doc['_id']}，無法處理日期字串: '{original_date_str}'。請檢查數據源。")


        print(f"清洗完成。總共更新了 {update_count} 筆記錄。")

    except Exception as e:
        print(f"清洗過程中發生錯誤: {e}")
    finally:
        if 'client' in locals() and client:
            client.close()
            print("MongoDB 連接已關閉。")

# --- 使用範例 ---
if __name__ == "__main__":
    # 請根據你的實際 MongoDB 設定修改以下參數
    DATABASE_NAME = 'legislator_recall' # 替換為你的資料庫名稱
    COLLECTION_NAME = 'Crawler_data'    # 替換為你的集合名稱
    DATE_FIELD = '日期'                  # 替換為你的日期欄位名稱

    # 如果你的 MongoDB 在遠端或有驗證，請修改 URI
    # 例如：mongo_uri = "mongodb://username:password@host:port/admin"
    MONGO_URI = "mongodb://localhost:27017/"

    print("請確認以下設定是否正確後再執行此腳本：")
    print(f"  資料庫名稱: {DATABASE_NAME}")
    print(f"  集合名稱: {COLLECTION_NAME}")
    print(f"  日期欄位: {DATE_FIELD}")
    print(f"  MongoDB URI: {MONGO_URI}")
    input("按 Enter 鍵繼續執行，或按 Ctrl+C 取消...")

    clean_mongodb_date_fields(DATABASE_NAME, COLLECTION_NAME, DATE_FIELD, MONGO_URI)