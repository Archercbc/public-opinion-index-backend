from flask import Blueprint, jsonify, request, abort
import os
from collections import Counter
import jieba
from .accessories import  db
from datetime import datetime
from bson.objectid import ObjectId
from urllib.parse import urlparse, parse_qs, unquote
import re
from datetime import datetime, timedelta
import time
from functools import lru_cache
import multiprocessing
from multiprocessing import Pool
import math
import sys
import os

# 添加當前目錄到路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
if current_dir not in sys.path:
    sys.path.append(current_dir)

# 創建一個 Flask 藍圖，命名為 'events_app'
events_app = Blueprint('events_app', __name__)

def get_event_by_name(event_name: str):
    """根據事件名稱獲取事件資料"""
    try:
        # Flask 已經自動解碼 URL，直接使用事件名稱
        print(f"🔍 查詢事件: '{event_name}' (type: {type(event_name)})")
        
        event = db.events.find_one({"name": event_name})
        if not event:
            print(f"❌ 找不到事件: '{event_name}'")
            # 列出所有事件名稱以供調試
            all_events = list(db.events.find({}, {"name": 1, "_id": 0}).limit(10))
            print(f"📋 資料庫中的事件列表 (前10個):")
            for e in all_events:
                name = e.get('name', '')
                print(f"  - '{name}' (長度: {len(name)}, 類型: {type(name)})")
            return None
        
        # 轉換ObjectId為字符串
        if '_id' in event:
            event['_id'] = str(event['_id'])
        
        print(f"✅ 成功找到事件: '{event_name}'")
        return event
    except Exception as e:
        print(f"❌ 獲取事件資料失敗: {e}")
        import traceback
        traceback.print_exc()
        return None

@events_app.route('/', methods=['GET'])
def get_all_events():
    """獲取所有事件列表"""
    try:
        events = list(db.events.find({}, {
            'name': 1,
            'total_posts': 1,
            'total_stats': 1,
            'emotion_analysis': 1,
            'last_updated': 1,
            'positive': 1,  # 正面聲量
            'negative': 1   # 負面聲量
        }).sort('last_updated', -1))
        
        # 轉換ObjectId為字符串
        for event in events:
            if '_id' in event:
                event['_id'] = str(event['_id'])
        
        print(f"✅ 找到 {len(events)} 個事件")
        for event in events:
            print(f"  - {event.get('name')}: {event.get('total_posts', 0)} 則貼文")
        
        return jsonify({
            'success': True,
            'data': events,
            'count': len(events)
        })
    except Exception as e:
        print(f"❌ 獲取事件列表失敗: {e}")
        return jsonify({
            'success': False,
            'error': f'獲取事件列表失敗: {str(e)}'
        }), 500

@events_app.route('/<event_name>', methods=['GET'])
def get_event_details(event_name: str):
    """獲取特定事件的詳細資料"""
    try:
        event = get_event_by_name(event_name)
        if not event:
            return jsonify({
                'success': False,
                'error': f'找不到事件: {event_name}'
            }), 404
        
        return jsonify({
            'success': True,
            'data': event
        })
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'獲取事件詳情失敗: {str(e)}'
        }), 500

@events_app.route('/<event_name>/comments', methods=['GET'])
def get_event_comments(event_name: str):
    """獲取特定事件的留言資料"""
    try:
        # 獲取查詢參數
        page = int(request.args.get('page', 1))
        per_page = int(request.args.get('per_page', 20))
        platform = request.args.get('platform', '')
        emotion = request.args.get('emotion', '')
        
        # 構建查詢條件
        query = {
            'target': event_name,
            'target_type': 'event'
        }
        
        if platform:
            query['platform'] = platform
        
        if emotion:
            query['情緒'] = emotion
        
        # 計算跳過數量
        skip = (page - 1) * per_page
        
        # 查詢留言資料
        comments = list(db.crawler_data.find(
            query,
            {
                'user_name': 1,
                '留言內容': 1,
                'platform': 1,
                '日期': 1,
                '情感標籤': 1,
                '情緒': 1,
                'last_updated': 1
            }
        ).sort('last_updated', -1).skip(skip).limit(per_page))
        
        # 轉換ObjectId為字符串
        for comment in comments:
            if '_id' in comment:
                comment['_id'] = str(comment['_id'])
        
        # 獲取總數
        total_count = db.crawler_data.count_documents(query)
        
        return jsonify({
            'success': True,
            'data': comments,
            'pagination': {
                'page': page,
                'per_page': per_page,
                'total': total_count,
                'pages': math.ceil(total_count / per_page)
            }
        })
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'獲取事件留言失敗: {str(e)}'
        }), 500

@events_app.route('/<event_name>/statistics', methods=['GET'])
def get_event_statistics(event_name: str):
    """獲取特定事件的統計資料"""
    try:
        # 獲取事件基本資料
        event = get_event_by_name(event_name)
        if not event:
            return jsonify({
                'success': False,
                'error': f'找不到事件: {event_name}'
            }), 404
        
        # 獲取平台統計
        platform_stats = {}
        platforms = db.crawler_data.distinct('platform', {'target': event_name, 'target_type': 'event'})
        
        for platform in platforms:
            platform_data = db.crawler_data.find({'target': event_name, 'target_type': 'event', 'platform': platform})
            platform_stats[platform] = {
                'total_comments': platform_data.count(),
                'unique_users': len(db.crawler_data.distinct('user_name', {'target': event_name, 'target_type': 'event', 'platform': platform}))
            }
        
        # 獲取情感分析統計
        emotion_stats = {}
        emotions = db.crawler_data.distinct('情緒', {'target': event_name, 'target_type': 'event'})
        for emotion in emotions:
            if emotion:
                emotion_stats[emotion] = db.crawler_data.count_documents({
                    'target': event_name,
                    'target_type': 'event',
                    '情緒': emotion
                })
        
        # 獲取情感標籤統計
        sentiment_stats = {}
        sentiments = db.crawler_data.distinct('情感標籤', {'target': event_name, 'target_type': 'event'})
        for sentiment in sentiments:
            if sentiment:
                sentiment_stats[sentiment] = db.crawler_data.count_documents({
                    'target': event_name,
                    'target_type': 'event',
                    '情感標籤': sentiment
                })
        
        return jsonify({
            'success': True,
            'data': {
                'event_info': event,
                'platform_statistics': platform_stats,
                'emotion_statistics': emotion_stats,
                'sentiment_statistics': sentiment_stats
            }
        })
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'獲取事件統計失敗: {str(e)}'
        }), 500

@events_app.route('/<event_name>/wordcloud', methods=['GET'])
def get_event_wordcloud(event_name: str):
    """獲取特定事件的文字雲資料"""
    try:
        event = get_event_by_name(event_name)
        if not event:
            return jsonify({
                'success': False,
                'error': f'找不到事件: {event_name}'
            }), 404
        
        # 從事件資料中獲取文字雲資料
        wordcloud_data = event.get('wordcloud_data', [])
        
        return jsonify({
            'success': True,
            'data': wordcloud_data
        })
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'獲取事件文字雲失敗: {str(e)}'
        }), 500

@events_app.route('/<event_name>/timeline', methods=['GET'])
def get_event_timeline(event_name: str):
    """獲取特定事件的時間軸資料"""
    try:
        # 獲取查詢參數
        days = int(request.args.get('days', 30))
        
        # 計算日期範圍
        end_date = datetime.now()
        start_date = end_date - timedelta(days=days)
        
        # 查詢時間軸資料
        pipeline = [
            {
                '$match': {
                    'target': event_name,
                    'target_type': 'event',
                    '日期': {
                        '$gte': start_date.strftime('%Y-%m-%d'),
                        '$lte': end_date.strftime('%Y-%m-%d')
                    }
                }
            },
            {
                '$group': {
                    '_id': '$日期',
                    'comment_count': {'$sum': 1},
                    'unique_users': {'$addToSet': '$user_name'},
                    'platforms': {'$addToSet': '$platform'}
                }
            },
            {
                '$project': {
                    'date': '$_id',
                    'comment_count': 1,
                    'unique_user_count': {'$size': '$unique_users'},
                    'platforms': 1
                }
            },
            {
                '$sort': {'date': 1}
            }
        ]
        
        timeline_data = list(db.crawler_data.aggregate(pipeline))
        
        return jsonify({
            'success': True,
            'data': timeline_data
        })
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'獲取事件時間軸失敗: {str(e)}'
        }), 500

@events_app.route('/<event_name>/data', methods=['GET'])
def get_event_unified_data(event_name: str):
    """統一的事件數據API - 支持時間篩選和數據類型選擇"""
    try:
        api_start_time = time.time()
        
        # 獲取查詢參數
        days = int(request.args.get('days', '30'))
        include_time_series = request.args.get('include_time_series', 'true').lower() == 'true'
        include_word_cloud = request.args.get('include_word_cloud', 'true').lower() == 'true'
        include_emotion = request.args.get('include_emotion', 'true').lower() == 'true'
        include_platform = request.args.get('include_platform', 'true').lower() == 'true'
        
        # 獲取事件基本資料
        event = get_event_by_name(event_name)
        if not event:
            return jsonify({
                "error": "事件不存在",
                "code": "EVENT_NOT_FOUND"
            }), 404
        
        # 初始化結果
        result = {
            "event": {
                "name": event.get("name", event_name),
                "target_type": event.get("target_type", "event")
            },
            "total_posts": event.get("total_posts", 0),
            "total_comments": event.get("total_comments", 0),
            "api_response_time": ""
        }
        
        # 處理情緒分析數據（只有正面和負面）
        positive = event.get('positive', 0)
        negative = event.get('negative', 0)
        total_count = event.get('total_posts', 0)
        
        result["sentiment_analysis"] = {
            "positive": positive,
            "negative": negative,
            "total": total_count,
            "data": [positive, negative],
            "labels": ["正面", "負面"]
        }
        
        print(f"✓ 情緒分析: 正面={positive}, 負面={negative}, 總計={total_count}")
        
        # 處理平台統計
        if include_platform:
            platform_stats = event.get('platform_stats', {})
            sorted_platforms = sorted(platform_stats.items(), key=lambda x: x[1], reverse=True)
            result["platform_distribution"] = {
                "data": [count for _, count in sorted_platforms],
                "labels": [platform for platform, _ in sorted_platforms]
            }
        
        # 處理文字雲數據
        if include_word_cloud:
            wordcloud_data = event.get('wordcloud_data', [])
            result["word_cloud"] = [
                {
                    "text": item.get('word', ''),
                    "weight": item.get('weight', 0)
                }
                for item in wordcloud_data[:50]
            ]
        
        # 處理情緒分析（八種基本情緒）
        if include_emotion:
            emotion_analysis = event.get('emotion_analysis', {})
            result["emotion_analysis"] = emotion_analysis
        
        # 處理時間序列數據（與legislator/politician API一致，直接返回完整的time_series_stats）
        # 同時也返回處理過的time_series以便兼容舊代碼
        if include_time_series:
            time_series_stats = event.get('time_series_stats', {})
            
            # 🔥 直接返回完整的 time_series_stats，與legislator/politician API一致
            result["time_series_stats"] = time_series_stats
            
            # 根據天數選擇對應的資料（使用累積數據）
            if days <= 7:
                time_data = time_series_stats.get('recent_7_days_cumulative', {})
            elif days <= 14:
                time_data = time_series_stats.get('recent_14_days_cumulative', {})
            elif days <= 30:
                time_data = time_series_stats.get('recent_30_days_cumulative', {})
            elif days <= 90:
                time_data = time_series_stats.get('recent_90_days_cumulative', {})
            elif days <= 180:
                time_data = time_series_stats.get('recent_180_days_cumulative', {})
            else:
                time_data = time_series_stats.get('recent_365_days_cumulative', {})
            
            # 處理時間序列資料（兼容舊代碼）
            if time_data and 'stats_points' in time_data:
                stats_points = time_data.get('stats_points', [])
                
                # 提取日期和數據
                labels = []
                data = []
                
                for point in stats_points:
                    date = point.get('date', '')
                    if date:
                        labels.append(date)
                        # 獲取累積討論數
                        totals = point.get('totals', {})
                        total_comments = totals.get('total_comments', 0)
                        data.append(total_comments)
                
                result["time_series"] = {
                    "labels": labels,
                    "datasets": [{
                        "label": "累積討論數",
                        "data": data
                    }],
                    "description": time_data.get('description', ''),
                    "total_points": time_data.get('total_points', 0)
                }
                
                print(f"✓ 時間序列: {len(labels)} 個數據點, 最大值: {max(data) if data else 0}")
            else:
                result["time_series"] = {
                    "labels": [],
                    "datasets": [{"label": "累積討論數", "data": []}],
                    "description": "無時間序列資料",
                    "total_points": 0
                }
                print(f"⚠ 沒有時間序列數據")
        
        # 計算API響應時間
        result["api_response_time"] = f"{time.time() - api_start_time:.2f}秒"
        
        return jsonify(result)
        
    except Exception as e:
        return jsonify({
            "error": f"獲取事件數據失敗: {str(e)}",
            "code": "INTERNAL_ERROR"
        }), 500

@events_app.route('/search', methods=['GET'])
def search_events():
    """搜尋事件"""
    try:
        query = request.args.get('q', '')
        if not query:
            return jsonify({
                'success': False,
                'error': '請提供搜尋關鍵字'
            }), 400
        
        # 搜尋事件
        events = list(db.events.find(
            {'name': {'$regex': query, '$options': 'i'}},
            {
                'name': 1,
                'total_stats': 1,
                'emotion_analysis': 1,
                'last_updated': 1
            }
        ).sort('last_updated', -1))
        
        # 轉換ObjectId為字符串
        for event in events:
            if '_id' in event:
                event['_id'] = str(event['_id'])
        
        return jsonify({
            'success': True,
            'data': events,
            'count': len(events)
        })
    except Exception as e:
        return jsonify({
            'success': False,
            'error': f'搜尋事件失敗: {str(e)}'
        }), 500
