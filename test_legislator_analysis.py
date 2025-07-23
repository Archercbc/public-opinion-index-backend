#!/usr/bin/env python3
"""
測試立委情感分析和文字雲數據
為legislators集合中的所有立委模擬爬蟲抓下來的數據
"""

from pymongo import MongoClient
from datetime import datetime, timedelta
import random
import json

def generate_sentiment_analysis():
    """生成模擬的情感分析數據"""
    sentiments = ['positive', 'negative', 'neutral']
    weights = [0.4, 0.3, 0.3]  # 40%正面, 30%負面, 30%中性
    
    return {
        'positive': random.randint(30, 60),
        'negative': random.randint(20, 50),
        'neutral': random.randint(10, 30),
        'overall_sentiment': random.choices(sentiments, weights=weights)[0],
        'sentiment_score': round(random.uniform(-1.0, 1.0), 2)
    }

def generate_word_cloud():
    """生成模擬的文字雲數據"""
    positive_words = ['支持', '加油', '讚', '優秀', '努力', '專業', '認真', '負責', '為民服務', '建設']
    negative_words = ['反對', '不滿', '失望', '抗議', '罷免', '下台', '無能', '貪腐', '不當', '爭議']
    neutral_words = ['立委', '議員', '政治', '政策', '法案', '選舉', '民主', '監督', '質詢', '服務']
    
    word_cloud = {}
    
    # 生成正面詞彙
    for word in random.sample(positive_words, random.randint(3, 6)):
        word_cloud[word] = random.randint(10, 50)
    
    # 生成負面詞彙
    for word in random.sample(negative_words, random.randint(2, 5)):
        word_cloud[word] = random.randint(8, 40)
    
    # 生成中性詞彙
    for word in random.sample(neutral_words, random.randint(2, 4)):
        word_cloud[word] = random.randint(5, 25)
    
    return word_cloud

def generate_social_media_data():
    """生成模擬的社群媒體數據"""
    platforms = ['facebook', 'youtube', 'instagram', 'twitter']
    
    social_data = {}
    for platform in platforms:
        social_data[platform] = {
            'posts_count': random.randint(50, 200),
            'comments_count': random.randint(100, 1000),
            'likes_count': random.randint(500, 5000),
            'shares_count': random.randint(20, 200),
            'sentiment_analysis': generate_sentiment_analysis(),
            'word_cloud': generate_word_cloud(),
            'last_updated': datetime.now().isoformat()
        }
    
    return social_data

def generate_time_series_data():
    """生成模擬的時間序列數據"""
    days = 30
    time_series = []
    
    for i in range(days):
        date = datetime.now() - timedelta(days=days-i-1)
        time_series.append({
            'date': date.strftime('%Y-%m-%d'),
            'posts_count': random.randint(1, 10),
            'comments_count': random.randint(5, 50),
            'sentiment_score': round(random.uniform(-1.0, 1.0), 2),
            'engagement_rate': round(random.uniform(0.01, 0.15), 3)
        })
    
    return time_series

def update_legislators_with_analysis():
    """為legislators集合中的所有立委添加情感分析和文字雲數據"""
    
    # 連接到本地MongoDB
    client = MongoClient('localhost:27017')
    db = client['legislator_recall']
    legislators_col = db['legislators']
    
    print("🔍 開始為legislators集合添加情感分析數據...")
    
    # 獲取所有立委
    legislators = list(legislators_col.find({}))
    print(f"📊 找到 {len(legislators)} 位立委")
    
    for i, legislator in enumerate(legislators):
        name = legislator.get('name', '未知')
        print(f"🔄 處理第 {i+1}/{len(legislators)} 位立委: {name}")
        
        # 生成模擬數據
        analysis_data = {
            'social_media_analysis': generate_social_media_data(),
            'overall_sentiment': generate_sentiment_analysis(),
            'overall_word_cloud': generate_word_cloud(),
            'time_series_data': generate_time_series_data(),
            'analysis_metadata': {
                'last_analyzed': datetime.now().isoformat(),
                'data_source': 'simulated_crawler',
                'analysis_version': '1.0'
            }
        }
        
        # 更新立委資料
        result = legislators_col.update_one(
            {'_id': legislator['_id']},
            {'$set': analysis_data}
        )
        
        if result.modified_count > 0:
            print(f"✅ {name} 數據更新成功")
        else:
            print(f"⚠️ {name} 數據更新失敗")
    
    print("🎉 所有立委數據更新完成！")
    
    # 顯示更新後的統計
    total_legislators = legislators_col.count_documents({})
    legislators_with_analysis = legislators_col.count_documents({'social_media_analysis': {'$exists': True}})
    
    print(f"📈 統計結果:")
    print(f"   - 總立委數: {total_legislators}")
    print(f"   - 有分析數據: {legislators_with_analysis}")
    print(f"   - 覆蓋率: {legislators_with_analysis/total_legislators*100:.1f}%")

def test_single_legislator():
    """測試單個立委的數據格式"""
    client = MongoClient('localhost:27017')
    db = client['legislator_recall']
    legislators_col = db['legislators']
    
    # 獲取第一個立委作為範例
    legislator = legislators_col.find_one({})
    if legislator:
        print("📋 範例立委數據結構:")
        print(json.dumps(legislator, indent=2, ensure_ascii=False, default=str))
    else:
        print("❌ 沒有找到立委數據")

if __name__ == "__main__":
    print("🚀 開始測試立委情感分析數據生成...")
    
    # 測試單個立委數據格式
    print("\n1. 測試單個立委數據格式:")
    test_single_legislator()
    
    # 為所有立委添加分析數據
    print("\n2. 為所有立委添加情感分析數據:")
    update_legislators_with_analysis()
    
    print("\n✅ 測試完成！") 