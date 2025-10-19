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


politicians_app = Blueprint('politicians_app', __name__)


def serialize_politicians_data(politicians_data):
    # 將 MongoDB 的 _id (ObjectId) 轉換為字串，以便 JSON 序列化
    if '_id' in politicians_data:
        politicians_data['_id'] = str(politicians_data['_id'])
    # 處理 datetime 物件，將其轉換為 ISO 格式的字串
    if 'last_updated' in politicians_data and isinstance(politicians_data['last_updated'], datetime):
        politicians_data['last_updated'] = politicians_data['last_updated'].isoformat()

    return politicians_data

# --- API 路由 ---

@politicians_app.route('/', methods=['GET'])
def get_politicians():
    """獲取所有政治人物數據"""
    politicians_col = db['politicians']
    
    # 使用查詢條件只獲取有 name 字段且不為空的文檔
    query = {
        'name': {'$exists': True, '$ne': '', '$regex': '^.+$'}  # name 存在、不為空、至少一個字符
    }
    projection = {'name': 1, '_id': 0}
    
    politicians = list(politicians_col.find(query, projection))
    
    print(f"🔍 從數據庫獲取到 {len(politicians)} 條有效記錄")
    
    # 為每個政治人物添加 target_type
    for politician in politicians:
        politician['target_type'] = 'politician'
        serialize_politicians_data(politician)
    
    return jsonify(politicians)

@politicians_app.route('/<identifier>', methods=['GET'])
def get_politician_detail(identifier):
    try:
        # 檢查數據庫連接
        if db is None:
            return jsonify({"error": "數據庫連接不可用", "code": "DATABASE_UNAVAILABLE"}), 500
        
        politicians_col = db['politicians']
        time_range = request.args.get('time_range', '7')  # 預設7天
        politicians_data = None
        # 首先嘗試以姓名查詢 (最常見的查詢方式)
        politicians_data = politicians_col.find_one({'name': identifier})
        
        if not politicians_data:
            return jsonify({"error": "政治人物不存在", "code": "POLITICIAN_NOT_FOUND"}), 404
        
        # 處理政治人物數據
        # 根據時間範圍選擇對應的time_series_stats
        if 'time_series_stats' in politicians_data:
                time_series_stats = politicians_data['time_series_stats']
                
                # 根據時間範圍選擇對應的數據
                selected_stats = None
                if time_range == '7' and 'recent_7_days' in time_series_stats:
                    selected_stats = time_series_stats['recent_7_days']
                elif time_range == '14' and 'recent_14_days' in time_series_stats:
                    selected_stats = time_series_stats['recent_14_days']
                elif time_range == '30' and 'recent_30_days' in time_series_stats:
                    selected_stats = time_series_stats['recent_30_days']
                elif time_range == '90' and 'recent_90_days' in time_series_stats:
                    selected_stats = time_series_stats['recent_90_days']
                elif time_range == '180' and 'recent_180_days' in time_series_stats:
                    selected_stats = time_series_stats['recent_180_days']
                elif time_range == '365' and 'recent_365_days' in time_series_stats:
                    selected_stats = time_series_stats['recent_365_days']
                elif time_range == 'all':
                    # 對於 'all'，使用最長的時間範圍，如果沒有則使用365天
                    if 'recent_365_days' in time_series_stats:
                        selected_stats = time_series_stats['recent_365_days']
                    elif 'recent_180_days' in time_series_stats:
                        selected_stats = time_series_stats['recent_180_days']
                    elif 'recent_90_days' in time_series_stats:
                        selected_stats = time_series_stats['recent_90_days']
                    else:
                        selected_stats = time_series_stats.get('recent_7_days', {})
                else:
                    # 如果沒有找到對應的時間範圍，使用預設的7天數據
                    selected_stats = time_series_stats.get('recent_7_days', {})
                
                # 將選中的時間序列數據添加到返回結果中
                politicians_data['selected_time_series'] = selected_stats
                
                # 直接使用 total_stats 的數據，確保與資料庫一致
                if 'total_stats' in politicians_data:
                    total_stats = politicians_data['total_stats']
                    # 使用 total_stats 中的數據
                    politicians_data['positive'] = total_stats.get('positive', 0)  # 正面聲量 = 反對罷免
                    politicians_data['negative'] = total_stats.get('negative', 0)  # 負面聲量 = 支持罷免
                # 轉換為前端需要的格式
                if selected_stats and 'stats_points' in selected_stats:
                    stats_points = selected_stats['stats_points']
                    labels = []
                    negative_data = []  # 負面聲量 = 支持罷免
                    positive_data = []   # 正面聲量 = 反對罷免
                    
                    for point in stats_points:
                        if 'date' in point:
                            # 格式化日期為 MM/DD 格式
                            try:
                                date_obj = datetime.strptime(point['date'], '%Y-%m-%d')
                                # 修改為年/月/日格式
                                labels.append(date_obj.strftime('%Y/%m/%d'))
                            except:
                                labels.append(point['date'])
                        
                        # 從sentiment_counts中提取支持/反對數據
                        if 'sentiment_counts' in point:
                            sentiment_counts = point['sentiment_counts']
                            # 使用情感標籤統計：negative = 支持罷免，positive = 反對罷免
                            negative_count = sentiment_counts.get('negative', 0)  # 負面聲量 = 支持罷免
                            positive_count = sentiment_counts.get('positive', 0)  # 正面聲量 = 反對罷免
                        else:
                            negative_count = 0
                            positive_count = 0
                        
                        negative_data.append(negative_count)  # 負面聲量 = 支持罷免
                        positive_data.append(positive_count)  # 正面聲量 = 反對罷免
                    
                    # 創建Chart.js格式的時間序列數據
                    politicians_data['time_series_chart'] = {
                        "labels": labels,
                        "datasets": [
                            {
                                "label": "負面聲量",
                                "data": negative_data,  # 負面聲量 = 支持罷免
                                "borderColor": "#f87171",
                                "backgroundColor": "rgba(248, 113, 113, 0.1)",
                                "tension": 0.3,
                                "fill": True
                            },
                            {
                                "label": "正面聲量",
                                "data": positive_data,  # 正面聲量 = 反對罷免
                                "borderColor": "#4f8cff",
                                "backgroundColor": "rgba(79, 140, 255, 0.1)",
                                "tension": 0.3,
                                "fill": True
                            }
                        ]
                    }
        
        expected_fields = [
            'wordcloud_data', 'time_series_stats', 'emotion_analysis', 
            'total_stats', 'positive', 'negative',
            'last_updated', 'analysis_date'
        ]
        
        # 檢查哪些字段存在
        existing_fields = [field for field in expected_fields if field in politicians_data]
        serialized_data = serialize_politicians_data(politicians_data)
        return jsonify(serialized_data)
        
    except Exception as e:
        print(f"❌ 獲取政治人物詳情失敗: {e}")
        return jsonify({"error": "獲取政治人物詳情失敗", "code": "INTERNAL_ERROR"}), 500


@politicians_app.route('/<identifier>/data', methods=['GET'])
def get_politician_unified_data(identifier):
    try:
        # 計時開始
        api_start_time = time.time()
        
        # 獲取查詢參數
        days = request.args.get('days', '365')  # 預設365天
        include_pie_chart = request.args.get('include_pie_chart', 'true').lower() == 'true'
        include_time_series = request.args.get('include_time_series', 'true').lower() == 'true'
        include_word_cloud = request.args.get('include_word_cloud', 'true').lower() == 'true'
        include_emotion = request.args.get('include_emotion', 'true').lower() == 'true'

        
        # 驗證數據庫連接
        if db is None:
            return jsonify({"error": "數據庫連接不可用", "code": "DATABASE_UNAVAILABLE"}), 500
        
        # 獲取政治人物基本數據
        politicians_col = db['politicians']
        politicians_data = politicians_col.find_one({'name': identifier})
        if not politicians_data:
            return jsonify({"error": "政治人物不存在", "code": "POLITICIAN_NOT_FOUND"}), 404
        
        # 初始化結果
        result = {
            "politician": {
                "name": politicians_data.get("name", identifier),
                "photo": politicians_data.get("photo", ""),
                "party": politicians_data.get("party", ""),
                "constituency": politicians_data.get("constituency", "")
            },
            "total_records": 0,
            "api_response_time": f"{time.time() - api_start_time:.2f}秒"
        }
        
        # 處理情緒分析數據 - 放在根級別
        if include_emotion and 'emotion_analysis' in politicians_data:
            emotion_data = politicians_data['emotion_analysis']

            
            if isinstance(emotion_data, dict) and emotion_data:
                result["emotion_analysis"] = emotion_data
            else:
                result["emotion_analysis"] = {"joy": 0, "anger": 0, "sadness": 0, "fear": 0, "surprise": 0, "disgust": 0, "trust": 0, "anticipation": 0}
        else:
            result["emotion_analysis"] = {"joy": 0, "anger": 0, "sadness": 0, "fear": 0, "surprise": 0, "disgust": 0, "trust": 0, "anticipation": 0}
        
        
        # 映射天數到time_series_stats的鍵名 - 支持新的daily結構
        days_mapping = {
            '7': 'recent_7_days_daily',
            '14': 'recent_14_days_daily', 
            '30': 'recent_30_days_daily',
            '90': 'recent_90_days_daily',
            '180': 'recent_180_days_daily',
            '365': 'recent_365_days_daily'
        }
        
        # 初始化 time_series_key，確保在函數結尾可以使用
        time_series_key = days_mapping.get(days, 'recent_365_days_daily')
        
        # 處理時間序列數據 - 放在根級別
        if include_time_series and 'time_series_stats' in politicians_data:
            time_series_data = politicians_data['time_series_stats']
            if isinstance(time_series_data, dict) and time_series_data:
                # 轉換為前端期望的格式
                result["time_series_stats"] = time_series_data
                
                # 同時提供前端期望的 time_series 格式
                if time_series_key in time_series_data:
                    selected_stats = time_series_data[time_series_key]
                    if selected_stats and 'stats_points' in selected_stats:
                        # 轉換為前端期望的格式
                        labels = []
                        negative_data = []  # 負面聲量 = 支持罷免
                        positive_data = []   # 正面聲量 = 反對罷免
                        
                        for point in selected_stats['stats_points']:
                            if 'date' in point:
                                try:
                                    date_obj = datetime.strptime(point['date'], '%Y-%m-%d')
                                    labels.append(date_obj.strftime('%Y/%m/%d'))
                                except:
                                    labels.append(point['date'])
                            
                            # 使用 stats_points 中的 sentiment_counts 數據
                            if 'sentiment_counts' in point:
                                sentiment_counts = point['sentiment_counts']
                                # 注意：negative = 支持罷免，positive = 反對罷免
                                negative_count = sentiment_counts.get('negative', 0)  # 負面聲量 = 支持罷免
                                positive_count = sentiment_counts.get('positive', 0)  # 正面聲量 = 反對罷免
                            else:
                                # 如果沒有 sentiment_counts，使用根級別的數據作為累計值
                                negative_count = politicians_data.get('negative', 0)  # 負面聲量 = 支持罷免
                                positive_count = politicians_data.get('positive', 0)  # 正面聲量 = 反對罷免
                            
                            negative_data.append(negative_count)   # 負面聲量 = 支持罷免
                            positive_data.append(positive_count)   # 正面聲量 = 反對罷免
                        
                        # 如果沒有有效的數據，創建一個簡單的時間序列
                        if not labels or (sum(negative_data) == 0 and sum(positive_data) == 0):
                            # 創建最近7天的時間序列
                            today = datetime.now()
                            labels = []
                            negative_data = []
                            positive_data = []
                            
                            for i in range(7):
                                date = today - timedelta(days=6-i)
                                labels.append(date.strftime('%Y/%m/%d'))
                                
                                # 使用根級別數據的平均值
                                avg_negative = politicians_data.get('negative', 0) // 7  # 負面聲量 = 支持罷免
                                avg_positive = politicians_data.get('positive', 0) // 7  # 正面聲量 = 反對罷免
                                
                                negative_data.append(avg_negative)  # 負面聲量 = 支持罷免
                                positive_data.append(avg_positive)   # 正面聲量 = 反對罷免
                        
                        result["time_series"] = {
                            "labels": labels,
                            "datasets": [
                                {
                                    "label": "支持罷免",
                                    "data": negative_data,  # 負面聲量 = 支持罷免
                                    "borderColor": "#f87171",
                                    "backgroundColor": "rgba(248, 113, 113, 0.1)"
                                },
                                {
                                    "label": "反對罷免", 
                                    "data": positive_data,  # 正面聲量 = 反對罷免
                                    "borderColor": "#4f8cff",
                                    "backgroundColor": "rgba(79, 140, 255, 0.1)"
                                }
                            ]
                        }
                        
                    else:
                        result["time_series"] = {"labels": [], "datasets": []}
                else:
                    result["time_series"] = {"labels": [], "datasets": []}
            else:
                result["time_series_stats"] = {}
                result["time_series"] = {"labels": [], "datasets": []}
        else:
            result["time_series_stats"] = {}
            result["time_series"] = {"labels": [], "datasets": []}
        
        # 處理詞雲數據 - 放在根級別
        if include_word_cloud:
            if 'wordcloud_data' in politicians_data and politicians_data['wordcloud_data']:
                result["word_cloud"] = politicians_data['wordcloud_data']
            elif 'word_cloud' in politicians_data and politicians_data['word_cloud']:
                result["word_cloud"] = politicians_data['word_cloud']
            else:
                result["word_cloud"] = []
        
        # 處理圓餅圖數據 - 根據時間篩選顯示對應時段的數據
        if include_pie_chart:
            # 圓餅圖使用 _daily 數據（該時段內的實際數據總和）
            # 時間序列圖表使用 _cumulative 數據（累積趨勢）
            daily_key = days_mapping.get(days, 'recent_365_days_daily')
            
            
            if 'time_series_stats' in politicians_data and daily_key in politicians_data['time_series_stats']:
                daily_stats = politicians_data['time_series_stats'][daily_key]
                if daily_stats and 'stats_points' in daily_stats:
                    # 優先使用 totals 字段（如果有的話）
                    if 'totals' in daily_stats:
                        totals = daily_stats['totals']
                        total_negative = totals.get('total_negative', 0)  # 負面聲量總數 = 支持罷免
                        total_positive = totals.get('total_positive', 0)  # 正面聲量總數 = 反對罷免
                    else:
                        # 如果沒有 totals 字段，手動計算該時段內的總和
                        total_negative = 0  # 負面聲量 = 支持罷免
                        total_positive = 0  # 正面聲量 = 反對罷免
                        
                        for point in daily_stats['stats_points']:
                            if 'sentiment_counts' in point:
                                sentiment_counts = point['sentiment_counts']
                                # 注意：negative = 支持罷免，positive = 反對罷免
                                total_negative += sentiment_counts.get('negative', 0)  # 負面聲量 = 支持罷免
                                total_positive += sentiment_counts.get('positive', 0)  # 正面聲量 = 反對罷免
                        
                    
                    # 計算該時段內的總人數
                    total_people = total_negative + total_positive
                    
                    result["sentiment_analysis"] = {
                        "negative_count": total_negative,  # 負面聲量 = 支持罷免
                        "positive_count": total_positive,  # 正面聲量 = 反對罷免
                        "total_people": total_people,  # 添加總人數，用於圓餅圖標題
                        "time_period": f"{days}天",    # 添加時間週期標識
                        "data_source": daily_key        # 標識數據來源
                    }
                    
                else:
                    # 如果沒有統計點，使用根級別數據
                    total_negative = politicians_data.get('negative', 0)  # 負面聲量 = 支持罷免
                    total_positive = politicians_data.get('positive', 0)  # 正面聲量 = 反對罷免
                    total_people = total_negative + total_positive
                    
                    result["sentiment_analysis"] = {
                        "negative_count": total_negative,  # 負面聲量 = 支持罷免
                        "positive_count": total_positive,  # 正面聲量 = 反對罷免
                        "total_people": total_people,  # 添加總人數，用於圓餅圖標題
                        "time_period": "全部時間",      # 添加時間週期標識
                        "data_source": "root_level"    # 標識數據來源
                    }
            else:
                # 如果沒有時間序列數據，使用根級別數據
                total_negative = politicians_data.get('negative', 0)  # 負面聲量 = 支持罷免
                total_positive = politicians_data.get('positive', 0)  # 正面聲量 = 反對罷免
                total_people = total_negative + total_positive
                
                result["sentiment_analysis"] = {
                    "negative_count": total_negative,  # 負面聲量 = 支持罷免
                    "positive_count": total_positive,  # 正面聲量 = 反對罷免
                    "total_people": total_people,  # 添加總人數，用於圓餅圖標題
                    "time_period": "全部時間",      # 添加時間週期標識
                    "data_source": "root_level"    # 標識數據來源
                }
        
        # 添加日期範圍信息
        result["date_range"] = {
            "days": int(days),
            "time_series_key": time_series_key
        }
        return jsonify(result)
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"error": f"Internal server error: {str(e)}", "code": "INTERNAL_ERROR"}), 500

