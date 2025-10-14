from flask import Blueprint, jsonify, request, abort
import os
from collections import Counter
import jieba
from .accessories import  db
from datetime import datetime
from bson.objectid import ObjectId
from urllib.parse import urlparse, parse_qs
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
        event = db.events.find_one({"name": event_name})
        if not event:
            return None
        
        # 轉換ObjectId為字符串
        if '_id' in event:
            event['_id'] = str(event['_id'])
        
        return event
    except Exception as e:
        print(f"❌ 獲取事件資料失敗: {e}")
        return None

@events_app.route('/events', methods=['GET'])
def get_all_events():
    """獲取所有事件列表"""
    try:
        events = list(db.events.find({}, {
            'name': 1,
            'total_stats': 1,
            'emotion_analysis': 1,
            'last_updated': 1,
            'positive': 1,  # 正面聲量 = 反對罷免
            'negative': 1   # 負面聲量 = 支持罷免
        }).sort('last_updated', -1))
        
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
            'error': f'獲取事件列表失敗: {str(e)}'
        }), 500

@events_app.route('/events/<event_name>', methods=['GET'])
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

@events_app.route('/events/<event_name>/comments', methods=['GET'])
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

@events_app.route('/events/<event_name>/statistics', methods=['GET'])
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

@events_app.route('/events/<event_name>/wordcloud', methods=['GET'])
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

@events_app.route('/events/<event_name>/timeline', methods=['GET'])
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

@events_app.route('/events/search', methods=['GET'])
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
