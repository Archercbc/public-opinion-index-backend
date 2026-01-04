import os
import json
import glob
from datetime import datetime
from pymongo import MongoClient, UpdateOne

# Configuration
MONGO_URI = "mongodb://localhost:27017/"
DB_NAME = "test_recall"
COLLECTION_NAME = "comments"
DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "ptt")

def connect_db():
    client = MongoClient(MONGO_URI)
    db = client[DB_NAME]
    collection = db[COLLECTION_NAME]
    # Ensure unique index on ptt_comment_id
    collection.create_index("ptt_comment_id", unique=True)
    return collection

def parse_date(date_str):
    if not date_str:
        return None
    try:
        # Try ISO format first
        return datetime.fromisoformat(date_str)
    except ValueError:
        pass
    return None

def import_data():
    collection = connect_db()
    # Use recursive glob to find JSON files in subdirectories
    json_files = glob.glob(os.path.join(DATA_DIR, "**", "*.json"), recursive=True)
    
    if not json_files:
        print(f"⚠️  No JSON files found in {DATA_DIR}")
        return

    total_imported = 0
    
    for file_path in json_files:
        filename = os.path.basename(file_path)
        print(f"📄 Processing {filename}...")
        
        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                
            if not isinstance(data, list):
                print(f"⚠️  Skipping {filename}: content is not a list")
                continue
                
            batch_ops = []
            for item in data:
                if 'ptt_comment_id' not in item:
                    continue
                    
                # Data cleaning / Type conversion
                if 'post_date' in item and isinstance(item['post_date'], str):
                    try:
                        item['post_date'] = datetime.fromisoformat(item['post_date'])
                    except:
                        pass
                
                # Prepare Upsert
                batch_ops.append(
                    UpdateOne(
                        {"ptt_comment_id": item['ptt_comment_id']},
                        {"$set": item},
                        upsert=True
                    )
                )
            
            if batch_ops:
                result = collection.bulk_write(batch_ops)
                print(f"   ✅ Upserted {result.upserted_count + result.modified_count} records from {filename}")
                total_imported += (result.upserted_count + result.modified_count)
            else:
                print(f"   ℹ️  No valid records to import in {filename}")
                
        except Exception as e:
            print(f"❌ Error processing {filename}: {e}")
            
    print(f"🚀 Import finished. Total records processed: {total_imported}")

if __name__ == "__main__":
    import_data()
