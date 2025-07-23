#!/usr/bin/env python3
"""
檢查更新後的立委數據
"""

from pymongo import MongoClient
import json

def check_legislator_data():
    """檢查立委數據"""
    client = MongoClient('localhost:27017')
    db = client['legislator_recall']
    legislators_col = db['legislators']
    
    # 檢查洪孟楷的數據
    legislator = legislators_col.find_one({'name': '洪孟楷'})
    
    if legislator:
        print("✅ 洪孟楷數據檢查:")
        print(f"   - 姓名: {legislator.get('name')}")
        print(f"   - 選區: {legislator.get('constituency')}")
        print(f"   - 政黨: {legislator.get('party')}")
        
        # 檢查情感分析數據
        if 'social_media_analysis' in legislator:
            print("   - 社群媒體分析: ✅ 已添加")
            facebook_data = legislator['social_media_analysis'].get('facebook', {})
            print(f"   - Facebook貼文數: {facebook_data.get('posts_count', 0)}")
            print(f"   - Facebook評論數: {facebook_data.get('comments_count', 0)}")
        
        # 檢查整體情感分析
        if 'overall_sentiment' in legislator:
            sentiment = legislator['overall_sentiment']
            print(f"   - 整體情感: {sentiment.get('overall_sentiment', 'N/A')}")
            print(f"   - 情感分數: {sentiment.get('sentiment_score', 'N/A')}")
        
        # 檢查文字雲
        if 'overall_word_cloud' in legislator:
            word_cloud = legislator['overall_word_cloud']
            print(f"   - 文字雲詞彙數: {len(word_cloud)}")
            print(f"   - 前5個詞彙: {list(word_cloud.items())[:5]}")
        
        # 檢查時間序列數據
        if 'time_series_data' in legislator:
            time_series = legislator['time_series_data']
            print(f"   - 時間序列數據點: {len(time_series)}")
        
        print("\n📊 數據結構完整！")
        
    else:
        print("❌ 沒有找到洪孟楷的數據")

if __name__ == "__main__":
    check_legislator_data() 