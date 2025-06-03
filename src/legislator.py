from flask import Blueprint, jsonify, request, abort
import os
from collections import Counter 
import jieba 
from asseccerios import get_legislator_by_name, get_Crawler_data, db
from datetime import datetime
from bson.objectid import ObjectId 
from urllib.parse import urlparse, parse_qs 
import re
from datetime import datetime, timedelta

# 創建一個 Flask 藍圖，命名為 'legislator_app'
legislator_app = Blueprint('legislator_app', __name__)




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
        # 判斷是否需要包含分析數據，預設為 false
        include_analysis = request.args.get('include_analysis', 'false').lower() == 'true'
        if db is None:
            return jsonify({"error": "Database connection not available"}), 500
        legislators_col = db['legislators'] # 獲取 legislators 集合的引用
        query = {} # 初始化查詢條件字典
        # 根據縣市篩選：使用正則表達式進行不區分大小寫的部分匹配
        if county:
            query['constituency'] = {'$regex': county, '$options': 'i'}
        # 根據黨派篩選：使用正則表達式進行不區分大小寫的部分匹配
        if party:
            query['party'] = {'$regex': party, '$options': 'i'}
        # 根據 include_analysis 決定要返回哪些欄位 (投影)
        if include_analysis:
            # 如果需要分析數據，則包含所有相關分析欄位
            projection = {
                '_id': 1, 'id': 1, 'name': 1, 'party': 1, 'constituency': 1, 'image_url': 1,
                '情感分析': 1, '情緒分析': 1, '留言數': 1, '用戶數': 1, # 之前 Python 分析腳本新增的字段
                'positive_count': 1, 'negative_count': 1, 'emotion': 1, 'top_words': 1, # 可能用於舊版或其他用途的字段
                'recall_data': 1 # 罷免數據
            }
        else:
            # 否則只返回基本資訊 (姓名、照片、選區資訊、調查數據)
            projection = {'_id': 1, 'id': 1, 'name': 1, 'image_url': 1, 'constituency': 1}

        # 執行 MongoDB 查詢，返回符合條件的立委列表
        legislators = list(legislators_col.find(query, projection))
        print(f"Found {len(legislators)} legislators")

        # 處理每個立委數據，使其可 JSON 序列化，並為列表視圖添加簡化選區資訊
        for legislator in legislators:
            serialize_legislator_data(legislator)
            # 如果不包含分析數據（即用於列表視圖），則提取簡化選區並移除原始選區陣列
            if not include_analysis and 'constituency' in legislator:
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
        legislator_data = None
        # 首先嘗試以姓名查詢 (最常見的查詢方式)
        legislator_data = legislators_col.find_one({'name': identifier})
        if legislator_data:
            # 調用 serialize_legislator_data 進行序列化
            serialized_data = serialize_legislator_data(legislator_data)
            return jsonify(serialized_data)
        else:
            return jsonify({"error": f"Legislator not found with identifier: {identifier}"}), 404


@legislator_app.route('/<identifier>/time-range', methods=['GET'])
def get_legislator_time_range_data(identifier):
    try:
        start_date_str = request.args.get('start_date')
        end_date_str = request.args.get('end_date')
        if not start_date_str or not end_date_str:
            return jsonify({"error": "start_date and end_date parameters are required"}), 400
        if db is None:
            return jsonify({"error": "Database connection not available"}), 500
        crawler_col = db['Crawler_data']
        DATE_FIELD_NAME = '日期'
        # 構建查詢條件
        query = {'name': identifier}
        test_count = crawler_col.count_documents(query)
        if test_count == 0:
            query = {'name': {'$regex': identifier, '$options': 'i'}}
            test_count = crawler_col.count_documents(query)
        if test_count == 0:
            query = {
                '$or': [
                    {'title': {'$regex': identifier, '$options': 'i'}},
                    {'content': {'$regex': identifier, '$options': 'i'}},
                    {'text': {'$regex': identifier, '$options': 'i'}}
                ]
            }
            test_count = crawler_col.count_documents(query)
        # 添加時間範圍過濾
        full_query = query.copy()
        full_query[DATE_FIELD_NAME] = {
            '$gte': start_date_str,
            '$lte': end_date_str
        }
        crawler_data = list(crawler_col.find(full_query)) 
        if not crawler_data:
            return jsonify({
                "message": "No data found for the specified time range and legislator",
                "sentiment_analysis": {"support_count": 0, "oppose_count": 0},
                "emotion_analysis": {},
                "word_cloud": [],
                "time_series": {"labels": [], "datasets": []}
            })
        result = analyze_time_range_data(crawler_data, start_date_str, end_date_str)
        return jsonify(result)

    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"error": f"Internal server error: {str(e)}"}), 500

def analyze_time_range_data(crawler_data, start_date, end_date):
    sentiment_counts = {"support_count": 0, "oppose_count": 0}
    
    # 使用臨時 Counter 來儲存原始數據，以便後續進行篩選和歸一化
    raw_oppose_recall_emotions = Counter()  # 儲存反對罷免情緒的原始計數
    raw_support_recall_emotions = Counter() # 儲存支持罷免情緒的原始計數

    word_counter = Counter()  # 用於詞雲分析的詞頻計數器
    time_series_data = {}     # 用於時間序列分析的數據

    # 定義允許的核心情緒類別，以及可選的 'neutral' (中性) 情緒。
    # 最終雷達圖中只會包含這些標籤。
    allowed_emotions = ['joy', 'anger', 'sadness', 'fear', 'surprise', 'disgust', 'trust', 'anticipation']
    
    # 首先處理所有數據以獲取計數，然後再進行篩選和歸一化
    for data in crawler_data:
        # 情感分析 (Sentiment Analysis)
        sentiment_value = data.get('情感標籤')
        if sentiment_value:
            # 將各種表示「正面/反對罷免」的標籤歸一化
            if sentiment_value.upper() in ['POSITIVE', '正面', '反對', '反對罷免', '1']:
                sentiment_counts['oppose_count'] += 1
            # 將各種表示「負面/支持罷免」的標籤歸一化
            elif sentiment_value.upper() in ['NEGATIVE', '負面', '支持', '支持罷免', '0']:
                sentiment_counts['support_count'] += 1

        # 情緒分析 (Emotion Analysis)
        emotions_data = data.get('情緒')
        if emotions_data:
            if isinstance(emotions_data, str): # 處理單一字串情緒 (例如: "anger")
                emotion_key = emotions_data.lower() # 將情緒標籤標準化為小寫以進行比較
                if sentiment_value and sentiment_value.upper() in ['POSITIVE', '正面', '反對', '反對罷免', '1']:
                    raw_oppose_recall_emotions[emotion_key] += 1
                elif sentiment_value and sentiment_value.upper() in ['NEGATIVE', '負面', '支持', '支持罷免', '0']:
                    raw_support_recall_emotions[emotion_key] += 1
            elif isinstance(emotions_data, dict): # 處理字典格式的情緒 (例如: {'joy': 0.5})
                for emotion, count in emotions_data.items():
                    emotion_key = emotion.lower() # 將情緒標籤標準化為小寫
                    if sentiment_value and sentiment_value.upper() in ['POSITIVE', '正面', '反對', '反對罷免', '1']:
                        raw_oppose_recall_emotions[emotion_key] += count
                    elif sentiment_value and sentiment_value.upper() in ['NEGATIVE', '負面', '支持', '支持罷免', '0']:
                        raw_support_recall_emotions[emotion_key] += count

        # 詞雲分析 (Word Cloud Analysis) - 保持不變
        text_content = ""
        if data.get('標題'):
            text_content += str(data['標題']) + " "
        if data.get('留言內容'):
            text_content += str(data['留言內容']) + " "

        if text_content:
            # 清理文本：只保留中文字符和空格
            cleaned_text = re.sub(r'[^\u4e00-\u9fff\s]', '', text_content)
            # 分割單詞，並篩選出長度至少為 2 的單詞
            words = [word.strip() for word in cleaned_text.split() if len(word.strip()) >= 2]
            word_counter.update(words)

        # 時間序列數據 (Time Series Data) - 保持不變
        date_key = data.get('日期')
        if date_key:
            try:
                # 初始化該日期的計數，如果尚未存在
                if date_key not in time_series_data:
                    time_series_data[date_key] = {"support": 0, "oppose": 0}

                if sentiment_value:
                    if sentiment_value.upper() in ['POSITIVE', '正面', '反對', '反對罷免', '1']:
                        time_series_data[date_key]['oppose'] += 1
                    elif sentiment_value.upper() in ['NEGATIVE', '負面', '支持', '支持罷免', '0']:
                        time_series_data[date_key]['support'] += 1
            except Exception as e:
                print(f"處理日期或時間序列數據時出錯: {e} for data: {date_key}")

    # --- 後處理情緒數據 (Post-processing Emotion Data) ---
    final_oppose_recall_emotions = Counter()  # 最終反對罷免情緒計數
    final_support_recall_emotions = Counter() # 最終支持罷免情緒計數
    
    # 定義所有可能表示「中性」的鍵，用於將不相關的情緒歸一化為 'neutral'
    neutral_keys = ['neutral', 'neutral ', 'unknown', 'n/a', 'none', '無法判斷', 'UNKNOWN', 'NEUTRAL']

    # 處理反對罷免情緒數據
    for emotion, count in raw_oppose_recall_emotions.items():
        if emotion in allowed_emotions:  # 如果是允許的核心情緒
            final_oppose_recall_emotions[emotion] += count
        elif emotion in neutral_keys:    # 如果是中性或需歸一化的情緒
            final_oppose_recall_emotions['neutral'] += count
        # 其他所有未被識別或不相關的標籤將被丟棄

    # 處理支持罷免情緒數據
    for emotion, count in raw_support_recall_emotions.items():
        if emotion in allowed_emotions:  # 如果是允許的核心情緒
            final_support_recall_emotions[emotion] += count
        elif emotion in neutral_keys:    # 如果是中性或需歸一化的情緒
            final_support_recall_emotions['neutral'] += count
        # 其他所有未被識別或不相關的標籤將被丟棄

    # 確定雷達圖的完整標籤集合：包含所有允許的核心情緒，以及在數據中存在時才加入 'neutral'
    # 使用 sorted 確保標籤順序一致
    radar_chart_labels = sorted(list(set(allowed_emotions + (['neutral'] if final_oppose_recall_emotions['neutral'] > 0 or final_support_recall_emotions['neutral'] > 0 else []))))

    # 根據最終的標籤列表準備雷達圖數據
    radar_data_oppose = [final_oppose_recall_emotions.get(label, 0) for label in radar_chart_labels]
    radar_data_support = [final_support_recall_emotions.get(label, 0) for label in radar_chart_labels]

    # 生成詞雲數據 (取詞頻最高的 20 個詞)
    word_cloud = [{"text": word, "weight": count} for word, count in word_counter.most_common(20)]
    # 生成時間序列圖表數據
    time_series_chart = generate_time_series_chart(time_series_data, start_date, end_date) # 傳遞原始的開始/結束日期

    # 返回前端所需的數據結構
    return {
        "sentiment_analysis": sentiment_counts,
        "emotion_analysis": { # 此結構已為前端 Chart.js 雷達圖優化
            "labels": radar_chart_labels,
            "datasets": [
                {"label": "反對罷免情緒", "data": radar_data_oppose},
                {"label": "支持罷免情緒", "data": radar_data_support}
            ]
        },
        # "emotion_analysis_detailed" 可保留用於調試或擴展，但前端主要使用 "emotion_analysis"
        # 為了和前端現有邏輯保持一致，目前先保留這個，但建議將來前端直接使用 emotion_analysis
        "emotion_analysis_detailed": {
            "positive": dict(final_oppose_recall_emotions),  # 反對罷免的情緒
            "negative": dict(final_support_recall_emotions)  # 支持罷免的情緒
        },
        "word_cloud": word_cloud,
        "time_series": time_series_chart,
        "total_records": len(crawler_data) # 返回處理的總記錄數
    }
    
def generate_time_series_chart(time_series_data, start_date, end_date):
    """
    生成時間序列圖表數據
    """
    from datetime import datetime, timedelta

    # 解析日期
    start = datetime.strptime(start_date, '%Y-%m-%d')
    end = datetime.strptime(end_date, '%Y-%m-%d')

    # 計算時間間隔
    total_days = (end - start).days + 1

    # 根據時間範圍決定間隔
    if total_days <= 7:
        # 一週內：每天一個點
        interval_days = 1
    elif total_days <= 30:
        # 一個月內：每3天一個點
        interval_days = 3
    elif total_days <= 90:
        # 三個月內：每週一個點
        interval_days = 7
    else:
        # 超過三個月：每兩週一個點
        interval_days = 14

    labels = []
    support_data = []
    oppose_data = []

    current_date = start
    while current_date <= end:
        # 計算這個時間點的數據
        period_support = 0
        period_oppose = 0

        # 累計這個間隔內的數據
        for i in range(interval_days):
            check_date = current_date + timedelta(days=i)
            if check_date > end:
                break
            date_key = check_date.strftime('%Y-%m-%d')
            if date_key in time_series_data:
                period_support += time_series_data[date_key]['support']
                period_oppose += time_series_data[date_key]['oppose']

        labels.append(current_date.strftime('%m/%d'))
        support_data.append(period_support)
        oppose_data.append(period_oppose)

        current_date += timedelta(days=interval_days)

    return {
        "labels": labels,
        "datasets": [
            {
                "label": "支持罷免",
                "data": support_data,
                "borderColor": "#f87171",
                "backgroundColor": "rgba(248, 113, 113, 0.1)",
                "tension": 0.3,
                "fill": True
            },
            {
                "label": "反對罷免",
                "data": oppose_data,
                "borderColor": "#4f8cff",
                "backgroundColor": "rgba(79, 140, 255, 0.1)",
                "tension": 0.3,
                "fill": True
            }
        ]
    }



@legislator_app.route('/sentiment/<name>', methods=['GET'])
def get_legislator_sentiment(name):
    """
    獲取特定立委的情感分析數據。
    只返回與情感分析相關的欄位。
    路由: /legislators/sentiment/<name>
    """
    legislators_col = db['legislators']

    projection = {
        'name': 1,
        '情感分析': 1,
        '情緒分析': 1,
        '留言數': 1,
        '用戶數': 1,
        'positive_count': 1, # 可能為舊版或冗餘字段
        'negative_count': 1, # 可能為舊版或冗餘字段
        'emotion': 1, # 可能為舊版或冗餘字段
        'top_words': 1 # 關鍵詞數據
    }

    legislator_data = legislators_col.find_one({'name': name}, projection)

    if legislator_data:
        serialized_data = serialize_legislator_data(legislator_data)
        return jsonify(serialized_data)
    else:
        return jsonify({"error": f"Sentiment data not found for legislator: {name}"}), 404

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
        'constituency': 1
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
            recall_list.append(recall_item)

    # 序列化每個項目以便 JSON 響應
    for item in recall_list:
        serialize_legislator_data(item)
    return jsonify(recall_list) # 返回 JSON 格式的罷免列表

@legislator_app.route('/<identifier>/time-series', methods=['GET'])
def get_legislator_time_series(identifier):
    try:

        if db is None:
            return jsonify({"error": "Database connection not available"}), 500

        # 從 Crawler_data 集合中查詢該立委的所有數據
        crawler_col = db['Crawler_data']

        # 查詢該立委的所有數據
        query = {'name': identifier}
        all_data = list(crawler_col.find(query))
        if not all_data:
            return jsonify({
                "message": "No data found for this legislator",
                "word_cloud": [],
                "time_series": {"labels": [], "datasets": []}
            })

        # 分析完整時間序列數據
        result = analyze_full_time_series(all_data, identifier)

        return jsonify(result)

    except Exception as e:
        print(f"Error in get_legislator_time_series: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({"error": f"Internal server error: {str(e)}"}), 500

def analyze_full_time_series(all_data, identifier):
    # 詞雲分析 - 統計所有文本中的關鍵詞
    word_counter = Counter()
    time_series_data = {}

    # 情緒分析統計
    emotion_counts = Counter()
    raw_positive_emotion_counts = Counter()  # 反對罷免的情緒（原始）
    raw_negative_emotion_counts = Counter()  # 支持罷免的情緒（原始）

    # 標準的8大情緒
    allowed_emotions = ['joy', 'anger', 'sadness', 'fear', 'surprise', 'disgust', 'trust', 'anticipation']

    # 找出數據的時間範圍
    dates = []

    for data in all_data:
        # 提取文本內容進行詞雲分析
        text_content = ""
        if '標題' in data:
            text_content += data['標題'] + " "
        elif 'title' in data:
            text_content += data['title'] + " "
        if '留言內容' in data:
            text_content += data['留言內容'] + " "
        elif 'content' in data:
            text_content += data['content'] + " "

        # 提取關鍵詞
        if text_content:
            # 移除標點符號和數字，只保留中文
            cleaned_text = re.sub(r'[^\u4e00-\u9fff\s]', '', text_content)
            # 簡單的詞語分割（可以使用更複雜的中文分詞）
            words = [word.strip() for word in cleaned_text.split() if len(word.strip()) >= 2]
            word_counter.update(words)

        # 收集日期信息
        date_str = None
        if '日期' in data:
            date_str = data['日期']
        elif 'date' in data:
            date_str = data['date']
        elif 'created_at' in data:
            date_str = data['created_at']

        if date_str:
            try:
                # 嘗試解析日期
                if isinstance(date_str, str):
                    if len(date_str) == 10:  # YYYY-MM-DD 格式
                        date_obj = datetime.strptime(date_str, '%Y-%m-%d')
                    else:
                        date_obj = datetime.fromisoformat(date_str.replace('Z', '+00:00'))
                else:
                    date_obj = date_str
                dates.append(date_obj)

                # 統計情感數據用於時間序列
                date_key = date_obj.strftime('%Y-%m-%d')
                if date_key not in time_series_data:
                    time_series_data[date_key] = {"support": 0, "oppose": 0}

                # 分析情感
                sentiment_value = None
                if '情感標籤' in data:
                    sentiment_value = data['情感標籤']
                elif 'sentiment' in data:
                    sentiment_value = data['sentiment']

                if sentiment_value:
                    if sentiment_value in ['POSITIVE', 'positive']:
                        time_series_data[date_key]['oppose'] += 1
                    elif sentiment_value in ['NEGATIVE', 'negative']:
                        time_series_data[date_key]['support'] += 1

            except Exception as e:
                print(f"日期解析錯誤: {date_str}, {e}")
                continue

        # 分析情緒（根據情感標籤分類）
        emotion_value = None
        if '情緒' in data:
            emotion_value = data['情緒']
        elif 'emotion' in data:
            emotion_value = data['emotion']

        sentiment_value = None
        if '情感標籤' in data:
            sentiment_value = data['情感標籤']
        elif 'sentiment' in data:
            sentiment_value = data['sentiment']

        if emotion_value:
            emotion_counts[emotion_value] += 1

            # 根據情感標籤分類情緒
            if sentiment_value in ['POSITIVE', 'positive']:
                # POSITIVE = 反對罷免，所以這個情緒屬於反對罷免
                raw_positive_emotion_counts[emotion_value] += 1
            elif sentiment_value in ['NEGATIVE', 'negative']:
                # NEGATIVE = 支持罷免，所以這個情緒屬於支持罷免
                raw_negative_emotion_counts[emotion_value] += 1

    # 過濾和標準化情緒數據
    final_positive_emotion_counts = Counter()
    final_negative_emotion_counts = Counter()

    # 標準化 neutral 相關的鍵
    neutral_keys = ['neutral', 'neutral ', 'unknown', 'n/a', 'none', '無法判斷', 'UNKNOWN', 'NEUTRAL']

    # 過濾正面情緒
    for emotion, count in raw_positive_emotion_counts.items():
        if emotion in allowed_emotions:
            final_positive_emotion_counts[emotion] += count
        elif emotion in neutral_keys:
            final_positive_emotion_counts['neutral'] += count
        # 其他不在標準情緒中的都丟棄

    # 過濾負面情緒
    for emotion, count in raw_negative_emotion_counts.items():
        if emotion in allowed_emotions:
            final_negative_emotion_counts[emotion] += count
        elif emotion in neutral_keys:
            final_negative_emotion_counts['neutral'] += count
        # 其他不在標準情緒中的都丟棄

    # 生成詞雲數據（取前20個最常見的詞）
    word_cloud = [
        {"text": word, "weight": count}
        for word, count in word_counter.most_common(20)
        if word not in ['的', '是', '在', '了', '和', '與', '或', '但', '也', '都']  # 過濾常見停用詞
    ]

    # 生成3個月間隔的時間序列圖表
    time_series_chart = generate_quarterly_time_series(time_series_data, dates)

    return {
        "word_cloud": word_cloud,
        "time_series": time_series_chart,
        "emotion_analysis": dict(emotion_counts),  # 總情緒分析數據
        "emotion_analysis_detailed": {
            "positive": dict(final_positive_emotion_counts),  # 反對罷免的情緒
            "negative": dict(final_negative_emotion_counts)   # 支持罷免的情緒
        },
        "total_records": len(all_data),
        "date_range": {
            "start": min(dates).strftime('%Y-%m-%d') if dates else None,
            "end": max(dates).strftime('%Y-%m-%d') if dates else None
        }
    }

def generate_quarterly_time_series(time_series_data, dates):
    """
    生成3個月間隔的時間序列圖表
    """
    if not dates:
        return {"labels": [], "datasets": []}

    # 找出數據的時間範圍
    start_date = min(dates)
    end_date = max(dates)

    # 生成3個月間隔的標籤
    labels = []
    support_data = []
    oppose_data = []

    # 從開始月份開始，每3個月一個點
    current_date = start_date.replace(day=1)  # 設為月初

    while current_date <= end_date:
        # 計算3個月期間的結束日期
        if current_date.month <= 9:
            period_end_month = current_date.month + 3
            period_end_year = current_date.year
        else:
            period_end_month = current_date.month + 3 - 12
            period_end_year = current_date.year + 1

        # 計算期間結束日期
        try:
            period_end = current_date.replace(year=period_end_year, month=period_end_month) - timedelta(days=1)
        except:
            # 處理月份邊界問題
            if period_end_month > 12:
                period_end_month = 12
            period_end = current_date.replace(year=period_end_year, month=period_end_month) - timedelta(days=1)

        if period_end > end_date:
            period_end = end_date

        period_support = 0
        period_oppose = 0

        # 累計這3個月內的數據
        check_date = current_date
        while check_date <= period_end:
            date_key = check_date.strftime('%Y-%m-%d')
            if date_key in time_series_data:
                period_support += time_series_data[date_key]['support']
                period_oppose += time_series_data[date_key]['oppose']
            check_date += timedelta(days=1)

        # 生成標籤（顯示年月格式：2023-01, 2023-04）
        month_label = current_date.strftime('%Y-%m')
        labels.append(month_label)
        support_data.append(period_support)
        oppose_data.append(period_oppose)

        # 移動到下一個3個月
        if current_date.month <= 9:
            current_date = current_date.replace(month=current_date.month + 3)
        else:
            current_date = current_date.replace(year=current_date.year + 1, month=current_date.month + 3 - 12)

    return {
        "labels": labels,
        "datasets": [
            {
                "label": "支持罷免",
                "data": support_data,
                "borderColor": "#f87171",
                "backgroundColor": "rgba(248, 113, 113, 0.1)",
                "tension": 0.3,
                "fill": True
            },
            {
                "label": "反對罷免",
                "data": oppose_data,
                "borderColor": "#4f8cff",
                "backgroundColor": "rgba(79, 140, 255, 0.1)",
                "tension": 0.3,
                "fill": True
            }
        ]
    }

@legislator_app.route('/<identifier>/date-range', methods=['GET'])
def get_legislator_date_range(identifier):
    """
    獲取立委的數據時間範圍
    路由: /legislators/<identifier>/date-range
    """
    try:
        print(f"GET /legislators/{identifier}/date-range")

        if db is None:
            return jsonify({"error": "Database connection not available"}), 500

        # 從 Crawler_data 集合中查詢該立委的所有數據
        crawler_col = db['Crawler_data']

        # 查詢該立委的所有數據，只取日期欄位
        query = {'name': identifier}
        projection = {'日期': 1, 'date': 1, 'created_at': 1, '_id': 0}
        all_data = list(crawler_col.find(query, projection))

        if not all_data:
            return jsonify({
                "start_date": None,
                "end_date": None,
                "message": "No data found for this legislator"
            })

        # 收集所有日期
        dates = []
        for data in all_data:
            date_str = None
            if '日期' in data:
                date_str = data['日期']
            elif 'date' in data:
                date_str = data['date']
            elif 'created_at' in data:
                date_str = data['created_at']

            if date_str:
                try:
                    if isinstance(date_str, str):
                        if len(date_str) == 10:  # YYYY-MM-DD 格式
                            date_obj = datetime.strptime(date_str, '%Y-%m-%d')
                        else:
                            date_obj = datetime.fromisoformat(date_str.replace('Z', '+00:00'))
                    else:
                        date_obj = date_str
                    dates.append(date_obj)
                except Exception as e:
                    continue

        if not dates:
            return jsonify({
                "start_date": None,
                "end_date": None,
                "message": "No valid dates found"
            })
        start_date = min(dates).strftime('%Y-%m-%d')
        end_date = max(dates).strftime('%Y-%m-%d')
        return jsonify({
            "start_date": start_date,
            "end_date": end_date,
            "total_records": len(all_data)
        })

    except Exception as e:
        print(f"Error in get_legislator_date_range: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({"error": f"Internal server error: {str(e)}"}), 500