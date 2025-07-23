#!/usr/bin/env python3
"""
模擬爬蟲數據到legislators集合
按照實際爬蟲處理後的數據格式
"""

from pymongo import MongoClient
from datetime import datetime, timedelta
import random
import json

def generate_wordcloud_data():
    """生成模擬的文字雲數據 - 按照實際格式"""
    words = [
        '支持', '加油', '讚', '優秀', '努力', '專業', '認真', '負責', '為民服務', '建設',
        '反對', '不滿', '失望', '抗議', '罷免', '下台', '無能', '貪腐', '不當', '爭議',
        '立委', '議員', '政治', '政策', '法案', '選舉', '民主', '監督', '質詢', '服務'
    ]
    
    wordcloud_data = []
    selected_words = random.sample(words, random.randint(8, 15))
    
    for word in selected_words:
        wordcloud_data.append({
            'text': word,
            'weight': random.randint(10, 100)
        })
    
    return wordcloud_data

def generate_time_series_stats():
    """生成模擬的時間序列統計 - 按照實際格式"""
    time_series_stats = {
        'recent_7_days': {
            'days': 7,
            'interval': 1,
            'description': '最近7天 (一天一個統計點)',
            'stats_points': []
        },
        'recent_14_days': {
            'days': 14,
            'interval': 2,
            'description': '最近2週 (兩天一個統計點)',
            'stats_points': []
        },
        'recent_30_days': {
            'days': 30,
            'interval': 3,
            'description': '最近1個月 (三天一個統計點)',
            'stats_points': []
        },
        'recent_90_days': {
            'days': 90,
            'interval': 7,
            'description': '最近3個月 (一週一個統計點)',
            'stats_points': []
        },
        'recent_180_days': {
            'days': 180,
            'interval': 14,
            'description': '最近6個月 (兩週一個統計點)',
            'stats_points': []
        },
        'recent_365_days': {
            'days': 365,
            'interval': 30,
            'description': '最近1年 (一個月一個統計點)',
            'stats_points': []
        }
    }
    
    # 為每個時間段生成統計點
    for period_name, period_config in time_series_stats.items():
        days = period_config['days']
        interval = period_config['interval']
        
        # 生成統計點
        current_date = datetime.now() - timedelta(days=days)
        stats_points = []
        
        while current_date <= datetime.now():
            stats_point = {
                'date': current_date.strftime('%Y-%m-%d'),
                'comment_count': random.randint(5, 50),
                'emotion_counts': {
                    'joy': random.randint(0, 10),
                    'trust': random.randint(0, 8),
                    'anticipation': random.randint(0, 6),
                    'sadness': random.randint(0, 12),
                    'surprise': random.randint(0, 5),
                    'disgust': random.randint(0, 4),
                    'fear': random.randint(0, 3),
                    'anger': random.randint(0, 7),
                    'neutral': random.randint(0, 15)
                },
                'platform_stats': {
                    'PTT': random.randint(0, 20),
                    'Facebook': random.randint(0, 15),
                    'YouTube': random.randint(0, 10)
                },
                'emotion_ratio': {
                    'joy': round(random.uniform(0, 0.3), 3),
                    'trust': round(random.uniform(0, 0.2), 3),
                    'anticipation': round(random.uniform(0, 0.15), 3),
                    'sadness': round(random.uniform(0, 0.25), 3),
                    'surprise': round(random.uniform(0, 0.1), 3),
                    'disgust': round(random.uniform(0, 0.08), 3),
                    'fear': round(random.uniform(0, 0.06), 3),
                    'anger': round(random.uniform(0, 0.14), 3),
                    'neutral': round(random.uniform(0, 0.3), 3)
                }
            }
            stats_points.append(stats_point)
            current_date += timedelta(days=interval)
        
        time_series_stats[period_name]['stats_points'] = stats_points
    
    return time_series_stats

def generate_emotion_analysis():
    """生成模擬的情緒分析數據 - 按照實際格式"""
    emotions = ['joy', 'anger', 'sadness', 'fear', 'surprise', 'disgust', 'trust', 'anticipation']
    
    # 正面情緒（反對罷免的情緒）
    positive_emotions = {}
    for emotion in emotions:
        positive_emotions[emotion] = random.randint(20, 100)
    
    # 負面情緒（支持罷免的情緒）
    negative_emotions = {}
    for emotion in emotions:
        negative_emotions[emotion] = random.randint(15, 80)
    
    return {
        'positive': positive_emotions,  # 反對罷免的情緒
        'negative': negative_emotions   # 支持罷免的情緒
    }

def generate_total_stats():
    """生成模擬的總統計數據"""
    return {
        'total_comments': random.randint(500, 2000),
        'recent_7_days': random.randint(50, 200),
        'emotion_counts': {
            'joy': random.randint(100, 300),
            'trust': random.randint(80, 250),
            'anticipation': random.randint(60, 200),
            'sadness': random.randint(120, 350),
            'surprise': random.randint(40, 150),
            'disgust': random.randint(30, 120),
            'fear': random.randint(25, 100),
            'anger': random.randint(70, 200),
            'neutral': random.randint(150, 400)
        },
        'emotion_ratio': {
            'joy': round(random.uniform(0.1, 0.25), 3),
            'trust': round(random.uniform(0.08, 0.2), 3),
            'anticipation': round(random.uniform(0.06, 0.15), 3),
            'sadness': round(random.uniform(0.12, 0.3), 3),
            'surprise': round(random.uniform(0.04, 0.12), 3),
            'disgust': round(random.uniform(0.03, 0.1), 3),
            'fear': round(random.uniform(0.02, 0.08), 3),
            'anger': round(random.uniform(0.07, 0.18), 3),
            'neutral': round(random.uniform(0.15, 0.35), 3)
        }
    }

def simulate_legislator_data():
    """為legislators集合中的所有立委模擬爬蟲數據"""
    
    # 連接到本地MongoDB
    client = MongoClient('localhost:27017')
    db = client['legislator_recall']
    legislators_col = db['legislators']
    
    print("🔍 開始為legislators集合模擬爬蟲數據...")
    
    # 獲取所有立委
    legislators = list(legislators_col.find({}))
    print(f"📊 找到 {len(legislators)} 位立委")
    
    for i, legislator in enumerate(legislators):
        name = legislator.get('name', '未知')
        print(f"🔄 處理第 {i+1}/{len(legislators)} 位立委: {name}")
        
        # 生成模擬的爬蟲數據 - 按照實際格式
        crawler_data = {
            'name': name,  # 立委姓名
            'legislator_name': name,  # 立委姓名（重複字段）
            'wordcloud_data': generate_wordcloud_data(),
            'time_series_stats': generate_time_series_stats(),
            'emotion_analysis': generate_emotion_analysis(),
            'total_stats': generate_total_stats(),
            'recall_support': random.randint(50, 300),  # 支持罷免人數
            'recall_oppose': random.randint(100, 500),  # 反對罷免人數
            'last_updated': datetime.now(),
            'analysis_date': datetime.now()
        }
        
        # 更新立委資料 - 使用upsert
        result = legislators_col.update_one(
            {'name': name},
            {'$set': crawler_data},
            upsert=True
        )
        
        if result.modified_count > 0 or result.upserted_id:
            print(f"✅ {name} 爬蟲數據模擬成功")
        else:
            print(f"⚠️ {name} 爬蟲數據模擬失敗")
    
    print("🎉 所有立委爬蟲數據模擬完成！")
    
    # 顯示更新後的統計
    total_legislators = legislators_col.count_documents({})
    legislators_with_crawler_data = legislators_col.count_documents({'wordcloud_data': {'$exists': True}})
    
    print(f"📈 統計結果:")
    print(f"   - 總立委數: {total_legislators}")
    print(f"   - 有爬蟲數據: {legislators_with_crawler_data}")
    print(f"   - 覆蓋率: {legislators_with_crawler_data/total_legislators*100:.1f}%")

def check_simulated_data():
    """檢查模擬數據的格式"""
    client = MongoClient('localhost:27017')
    db = client['legislator_recall']
    legislators_col = db['legislators']
    
    # 檢查洪孟楷的數據
    legislator = legislators_col.find_one({'name': '洪孟楷'})
    
    if legislator:
        print("✅ 洪孟楷模擬數據檢查:")
        print(f"   - 姓名: {legislator.get('name')}")
        
        # 檢查文字雲
        if 'wordcloud_data' in legislator:
            wordcloud = legislator['wordcloud_data']
            print(f"   - 文字雲詞彙數: {len(wordcloud)}")
            print(f"   - 前3個詞彙: {wordcloud[:3]}")
        
        # 檢查時間序列統計
        if 'time_series_stats' in legislator:
            time_series = legislator['time_series_stats']
            print(f"   - 時間序列統計項目: {len(time_series)} 個")
            print(f"   - 時間序列項目: {list(time_series.keys())}")
            
            # 檢查最近7天的統計點
            if 'recent_7_days' in time_series:
                recent_7_days = time_series['recent_7_days']
                stats_points = recent_7_days.get('stats_points', [])
                print(f"   - 最近7天統計點數: {len(stats_points)}")
        
        # 檢查情緒分析
        if 'emotion_analysis' in legislator:
            emotions = legislator['emotion_analysis']
            print(f"   - 情緒分析項目: {len(emotions)} 個")
            print(f"   - 正面情緒項目: {list(emotions.get('positive', {}).keys())}")
            print(f"   - 負面情緒項目: {list(emotions.get('negative', {}).keys())}")
        
        # 檢查總統計
        if 'total_stats' in legislator:
            total_stats = legislator['total_stats']
            print(f"   - 總評論數: {total_stats.get('total_comments', 0)}")
            print(f"   - 最近7天評論數: {total_stats.get('recent_7_days', 0)}")
        
        # 檢查罷免支持度
        print(f"   - 支持罷免人數: {legislator.get('recall_support', 0)}")
        print(f"   - 反對罷免人數: {legislator.get('recall_oppose', 0)}")
        print(f"   - 最後更新時間: {legislator.get('last_updated', 'N/A')}")
        
        print("\n📊 模擬數據格式正確！")
        
    else:
        print("❌ 沒有找到洪孟楷的模擬數據")

if __name__ == "__main__":
    print("🚀 開始模擬爬蟲數據...")
    
    # 模擬爬蟲數據
    simulate_legislator_data()
    
    # 檢查模擬數據
    print("\n🔍 檢查模擬數據格式:")
    check_simulated_data()
    
    print("\n✅ 模擬完成！") 