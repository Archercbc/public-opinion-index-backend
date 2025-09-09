#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
檢查 MongoDB 日期數據狀態
"""

from pymongo import MongoClient
from collections import Counter
import re

def check_mongodb_dates():
    """檢查 MongoDB 日期數據"""
    client = MongoClient('mongodb://localhost:27017/')
    db = client.legislator_recall
    collection = db.crawler_data
    
    print("=== MongoDB 日期數據檢查 ===")
    
    # 基本統計
    total = collection.count_documents({})
    has_date = collection.count_documents({'日期': {'$exists': True, '$ne': None, '$ne': ''}})
    no_date = total - has_date
    
    print(f"總記錄數: {total:,}")
    print(f"有日期的記錄: {has_date:,} ({has_date/total*100:.1f}%)")
    print(f"沒有日期的記錄: {no_date:,} ({no_date/total*100:.1f}%)")
    print()
    
    # 日期格式分析
    print("日期格式分析 (取樣前20筆):")
    sample = list(collection.find({'日期': {'$exists': True}}, {'日期': 1, 'platform': 1, 'user_name': 1}).limit(20))
    
    for i, record in enumerate(sample, 1):
        user_name = record.get('user_name', 'N/A')
        platform = record.get('platform', 'N/A')
        date = record.get('日期', 'N/A')
        print(f"  {i:2d}. 用戶: {user_name[:20]:<20} 平台: {platform:<8} 日期: {date}")
    
    print()
    
    # 平台分布
    print("各平台日期覆蓋率:")
    platforms = ['yt', 'ptt', 'threads', 'fb', 'facebook', 'youtube']
    for platform in platforms:
        platform_total = collection.count_documents({'platform': platform})
        platform_has_date = collection.count_documents({
            'platform': platform, 
            '日期': {'$exists': True, '$ne': None, '$ne': ''}
        })
        if platform_total > 0:
            print(f"  {platform:<8}: {platform_has_date:>6,}/{platform_total:>6,} ({platform_has_date/platform_total*100:5.1f}%)")
    
    print()
    
    # 日期格式統計
    print("日期格式統計 (取樣1000筆):")
    date_samples = list(collection.find({'日期': {'$exists': True}}, {'日期': 1}).limit(1000))
    
    date_patterns = Counter()
    for record in date_samples:
        date_str = record.get('日期', '')
        if isinstance(date_str, str):
            if re.match(r'^\d{4}-\d{2}-\d{2}$', date_str):
                date_patterns['YYYY-MM-DD'] += 1
            elif re.match(r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}', date_str):
                date_patterns['YYYY-MM-DD HH:MM:SS'] += 1
            elif re.match(r'^\d{4}-\d{2}-\d{2} \d{2}:\d{2}', date_str):
                date_patterns['YYYY-MM-DD HH:MM'] += 1
            elif re.match(r'^\d{4}/\d{2}/\d{2}', date_str):
                date_patterns['YYYY/MM/DD'] += 1
            elif '週前' in date_str or '天前' in date_str or '小時前' in date_str:
                date_patterns['相對時間'] += 1
            else:
                date_patterns['其他格式'] += 1
    
    for pattern, count in date_patterns.most_common():
        print(f"  {pattern:<20}: {count:>4} ({count/len(date_samples)*100:5.1f}%)")
    
    client.close()

if __name__ == "__main__":
    check_mongodb_dates()
