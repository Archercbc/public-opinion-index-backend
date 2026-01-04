import matplotlib.pyplot as plt
import pandas as pd
from pymongo import MongoClient
import os
import json

# Configuration
MONGO_URI = "mongodb://localhost:27017/"
DB_NAME = "test_recall"
COLLECTION_NAME = "comments"

def connect_db():
    client = MongoClient(MONGO_URI)
    db = client[DB_NAME]
    return db[COLLECTION_NAME]

def visualize(target_name="黃國昌"):
    processed_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "processed", "final_data", f"{target_name}_使用者分析.json")
    
    if os.path.exists(processed_file):
        print(f"📊 Reading analyzed data from {processed_file}")
        with open(processed_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
        label_counts = {}; emotion_counts = {}
        for item in data:
            label = item.get("情感標籤", item.get("label", "Unknown"))
            emotion = item.get("情緒", item.get("emotion", "Unknown"))
            if label not in ['Failed', 'Unknown']: label_counts[label] = label_counts.get(label, 0) + 1
            if emotion not in ['Failed', 'Unknown']: emotion_counts[emotion] = emotion_counts.get(emotion, 0) + 1
        label_results = [{"_id": k, "count": v} for k, v in label_counts.items()]
        emotion_results = [{"_id": k, "count": v} for k, v in emotion_counts.items()]
    else:
        print("ℹ️ JSON file not found, falling back to MongoDB...")
        collection = connect_db()
        label_results = list(collection.aggregate([{"$match": {"analysis.label": {"$exists": True}}}, {"$group": {"_id": "$analysis.label", "count": {"$sum": 1}}}] ))
        emotion_results = list(collection.aggregate([{"$match": {"analysis.emotion": {"$exists": True}}}, {"$group": {"_id": "$analysis.emotion", "count": {"$sum": 1}}}] ))
    
    if not label_results:
        print("No analyzed data found."); return

    df_label = pd.DataFrame(label_results).rename(columns={"_id": "Label", "count": "Count"})
    df_emotion = pd.DataFrame(emotion_results).rename(columns={"_id": "Emotion", "count": "Count"})
    
    plt.rcParams['font.sans-serif'] = ['Microsoft JhengHei', 'SimHei', 'Arial'] 
    plt.rcParams['axes.unicode_minus'] = False
    stats_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "processed", "stats")
    os.makedirs(stats_dir, exist_ok=True)
    
    plt.figure(figsize=(8, 6))
    plt.bar(df_label['Label'], df_label['Count'], color=['green', 'red'])
    plt.title('Support/Recall Position Distribution')
    plt.savefig(os.path.join(stats_dir, 'stats_label.png'))
    
    plt.figure(figsize=(10, 6))
    plt.bar(df_emotion['Emotion'], df_emotion['Count'], color='skyblue')
    plt.xticks(rotation=45); plt.tight_layout()
    plt.savefig(os.path.join(stats_dir, 'stats_emotion.png'))
    print(f"Saved charts to {stats_dir}")

if __name__ == "__main__":
    visualize()
