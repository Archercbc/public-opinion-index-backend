from flask import Blueprint, jsonify, request, abort
import os
from collections import Counter
import jieba
from .accessories import get_legislator_by_name, db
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


# 創建一個 Flask 藍圖，命名為 'legislator_app'
legislator_app = Blueprint('legislator_app', __name__)

# 全局變量，用於緩存停用詞和jieba設置
_stopwords_cache = None
_jieba_initialized = False


def serialize_legislator_data(legislator_data):
    # 將 MongoDB 的 _id (ObjectId) 轉換為字串，以便 JSON 序列化
    if '_id' in legislator_data:
        legislator_data['_id'] = str(legislator_data['_id'])
    # 處理 datetime 物件，將其轉換為 ISO 格式的字串
    if 'last_updated' in legislator_data and isinstance(legislator_data['last_updated'], datetime):
        legislator_data['last_updated'] = legislator_data['last_updated'].isoformat()

    return legislator_data

# --- API 路由 ---

@legislator_app.route('/', methods=['GET'])
def get_legislators():
    try:
        county = request.args.get('county') # 從查詢參數獲取縣市
        party = request.args.get('party') # 從查詢參數獲取黨派
        legislators_col = db['legislators'] # 獲取 legislators 集合的引用
        query = {} # 初始化查詢條件字典
        # 根據縣市篩選：使用正則表達式進行不區分大小寫的部分匹配
        if county:
            query['constituency'] = {'$regex': county, '$options': 'i'}
        # 根據黨派篩選：使用正則表達式進行不區分大小寫的部分匹配
        if party:
            query['party'] = {'$regex': party, '$options': 'i'}
        projection = {'_id': 1, 'id': 1, 'name': 1, 'image_url': 1, 'constituency': 1}

        # 執行 MongoDB 查詢，返回符合條件的立委列表
        legislators = list(legislators_col.find(query, projection))
        for legislator in legislators:
            serialize_legislator_data(legislator)
            # 如果不包含分析數據（即用於列表視圖），則提取簡化選區並移除原始選區陣列
            if  'constituency' in legislator:
                constituency_list = legislator['constituency']
                district_found = "選區資訊不詳" # 預設值

                if isinstance(constituency_list, list):
                    for item in constituency_list:
                        if isinstance(item, str) and '選區：' in item:
                            district_found = item.replace('選區：', '').strip()
                            break # 找到第一個就跳出
                    else: # 如果循環結束都沒找到 '選區：'
                        if constituency_list:
                            district_found = constituency_list[0] # 使用列表的第一個元素

                legislator['district'] = district_found
                del legislator['constituency'] # 移除完整的 constituency 陣列
        return jsonify(legislators) # 返回 JSON 格式的立委列表

    except Exception as e:
        print(f"Error in get_legislators: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({"error": f"Internal server error: {str(e)}"}), 500

@legislator_app.route('/<identifier>', methods=['GET'])
def get_legislator_detail(identifier):
        legislators_col = db['legislators']
        time_range = request.args.get('time_range', '7')  # 預設7天
        legislator_data = None
        # 首先嘗試以姓名查詢 (最常見的查詢方式)
        legislator_data = legislators_col.find_one({'name': identifier})
        if legislator_data:
            # 確保返回所有模擬的數據字段
            # 檢查並添加模擬的統計數據字段
            if 'wordcloud_data' in legislator_data:
                # 保持原有的wordcloud_data字段
                pass
            elif 'word_cloud' in legislator_data:
                # 如果只有word_cloud字段，複製為wordcloud_data
                legislator_data['wordcloud_data'] = legislator_data['word_cloud']
            
            # 根據時間範圍選擇對應的time_series_stats
            if 'time_series_stats' in legislator_data:
                time_series_stats = legislator_data['time_series_stats']
                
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
                legislator_data['selected_time_series'] = selected_stats
                
                # 直接使用 total_stats 的數據，確保與資料庫一致
                if 'total_stats' in legislator_data:
                    total_stats = legislator_data['total_stats']
                    # 使用 total_stats 中的數據
                    legislator_data['positive'] = total_stats.get('positive', 0)  # 正面聲量 = 反對罷免
                    legislator_data['negative'] = total_stats.get('negative', 0)  # 負面聲量 = 支持罷免
                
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
                            # 使用情感標籤統計：positive = 反對罷免，negative = 支持罷免
                            positive_count = sentiment_counts.get('positive', 0)  # 正面聲量 = 反對罷免
                            negative_count = sentiment_counts.get('negative', 0)  # 負面聲量 = 支持罷免
                        else:
                            positive_count = 0
                            negative_count = 0
                        
                        positive_data.append(positive_count)  # 正面聲量 = 反對罷免
                        negative_data.append(negative_count)  # 負面聲量 = 支持罷免
                    
                    # 創建Chart.js格式的時間序列數據
                    legislator_data['time_series_chart'] = {
                        "labels": labels,
                        "datasets": [
                            {
                                "label": "支持罷免",
                                "data": negative_data,  # 負面聲量 = 支持罷免
                                "borderColor": "#f87171",
                                "backgroundColor": "rgba(248, 113, 113, 0.1)",
                                "tension": 0.3,
                                "fill": True
                            },
                            {
                                "label": "反對罷免",
                                "data": positive_data,  # 正面聲量 = 反對罷免
                                "borderColor": "#4f8cff",
                                "backgroundColor": "rgba(79, 140, 255, 0.1)",
                                "tension": 0.3,
                                "fill": True
                            }
                        ]
                    }
            
            # 確保返回所有模擬的統計數據
            # 這些字段應該已經由模擬腳本添加
            expected_fields = [
                'wordcloud_data', 'time_series_stats', 'emotion_analysis', 
                'total_stats', 'positive', 'negative',
                'last_updated', 'analysis_date'
            ]
            
            # 檢查哪些字段存在
            existing_fields = [field for field in expected_fields if field in legislator_data]
                
            # 調用 serialize_legislator_data 進行序列化
            serialized_data = serialize_legislator_data(legislator_data)
            return jsonify(serialized_data)
        else:
            return jsonify({"error": f"Legislator not found with identifier: {identifier}"}), 404



@legislator_app.route('/recall', methods=['GET'])
def get_recall_list():
    """
    獲取所有有罷免數據的立委列表。
    返回包含罷免相關數據的立委資訊。
    路由: /legislators/recall
    """
    legislators_col = db['legislators']

    # 查詢具有 'recall_data' 欄位且不為空值的立委
    query = {'recall_data': {'$exists': True, '$ne': None}}
    projection = {
        'name': 1,
        'recall_data': 1,
        'image_url': 1,
        'party': 1,
        'constituency': 1,
        'status': 1
    }
    legislators_with_recall = list(legislators_col.find(query, projection))
    # 將數據轉換為預期格式，把立委的基本資訊合併到罷免數據中
    recall_list = []
    for legislator in legislators_with_recall:
        if 'recall_data' in legislator and legislator['recall_data']:
            recall_item = legislator['recall_data'].copy() # 複製罷免數據
            # 添加額外的立委資訊到罷免數據項目中
            recall_item['image_url'] = legislator.get('image_url', '')
            recall_item['party'] = legislator.get('party', '')
            recall_item['constituency'] = legislator.get('constituency', '')
            # 添加 status 字段（優先使用頂層 status，其次是 recall_data.罷免狀態）
            raw_status = legislator.get('status') or recall_item.get('罷免狀態', '網路聲量調查')
            
            # 將舊狀態映射到新的三個狀態
            if raw_status in ['持續收件中', '未達法定門檻']:
                if recall_item.get('罷免狀態') == '罷免失敗':
                    recall_item['status'] = '罷免失敗'
                elif recall_item.get('罷免狀態') == '罷免案不成立':
                    recall_item['status'] = '罷免案不成立'
                elif recall_item.get('罷免狀態') == '民調封關中':
                    recall_item['status'] = '民調封關中'
                else:
                    recall_item['status'] = raw_status
            else:
                recall_item['status'] = raw_status
            # 添加罷免狀態與說明字段
            recall_item['recall_status'] = recall_item.get('罷免狀態', '狀態未知')
            recall_item['recall_description'] = recall_item.get('罷免狀態描述', '')
            recall_list.append(recall_item)

    # 序列化每個項目以便 JSON 響應
    for item in recall_list:
        serialize_legislator_data(item)
    return jsonify(recall_list) # 返回 JSON 格式的罷免列表




@legislator_app.route('/<identifier>/data', methods=['GET'])
def get_legislator_unified_data(identifier):
    """統一的立委數據API端點 - 簡化版本，直接返回全部數據"""
    try:
        # 獲取立委基本數據
        legislator_data = get_legislator_by_name(identifier)
        if not legislator_data:
            return jsonify({"error": "立委不存在"}), 404
        
        # 序列化數據
        serialize_legislator_data(legislator_data)
        
        return jsonify(legislator_data)
        
    except Exception as e:
        print(f"❌ Error in get_legislator_unified_data: {e}")
        return jsonify({"error": f"Internal server error: {str(e)}"}), 500
