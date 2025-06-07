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
import time
from functools import lru_cache

# 創建一個 Flask 藍圖，命名為 'legislator_app'
legislator_app = Blueprint('legislator_app', __name__)

# 全局變量，用於緩存停用詞和jieba設置
_stopwords_cache = None
_jieba_initialized = False

def load_stopwords():
    """載入停用詞文件，使用緩存提升效率"""
    global _stopwords_cache
    if _stopwords_cache is not None:
        return _stopwords_cache

    stopwords_file = os.path.join(os.path.dirname(__file__), '..', 'data', 'stopwords.txt')
    stopwords = set()

    try:
        with open(stopwords_file, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#'):  # 忽略空行和註釋
                    stopwords.add(line)
        print(f"✅ 成功載入 {len(stopwords)} 個停用詞")
    except FileNotFoundError:
        print(f"⚠️ 停用詞文件未找到: {stopwords_file}")
        # 使用基本停用詞作為後備
        stopwords = {'的', '了', '是', '我', '也', '和', '就', '都', '不', '在', '會', '要', '很'}
    except Exception as e:
        print(f"❌ 載入停用詞失敗: {e}")
        stopwords = set()

    _stopwords_cache = stopwords
    return stopwords

def initialize_jieba():
    """初始化jieba，只執行一次"""
    global _jieba_initialized
    if _jieba_initialized:
        return

    try:
        # 載入自定義詞典
        user_dict_file = os.path.join(os.path.dirname(__file__), '..', 'data', 'user_dict.txt')
        if os.path.exists(user_dict_file):
            jieba.load_userdict(user_dict_file)
            print(f"✅ 成功載入自定義詞典: {user_dict_file}")
        else:
            print(f"⚠️ 自定義詞典未找到: {user_dict_file}")

        # 設置jieba為精確模式
        try:
            import platform
            if platform.system() != 'Windows':
                jieba.enable_parallel(4)  # 只在非Windows系統啟用並行
                print("✅ Jieba並行模式已啟用")
        except Exception as e:
            print(f"⚠️ Jieba並行模式啟用失敗: {e}")

        print("✅ Jieba初始化完成")

    except Exception as e:
        print(f"❌ Jieba初始化失敗: {e}")

    _jieba_initialized = True

def extract_meaningful_keywords(text_content, min_count=2):
    """
    優化的關鍵字提取函數，使用jieba + 詞性標註 + 外部停用詞
    """
    if not text_content:
        return []

    # 確保jieba已初始化
    initialize_jieba()

    # 獲取停用詞
    stopwords = load_stopwords()

    # 清理文本：保留中文、英文、數字
    cleaned_text = re.sub(r'[^\u4e00-\u9fff\w\s]', ' ', text_content)

    # 使用jieba詞性標註分詞
    import jieba.posseg as pseg
    words_with_pos = pseg.cut(cleaned_text)

    # 允許的詞性：主要保留名詞類和重要動詞
    allowed_pos = {'n', 'nr', 'ns', 'nt', 'nz', 'nl', 'ng', 'vn'}

    # 過濾詞語
    word_counter = Counter()

    for word, flag in words_with_pos:
        word = word.strip()

        # 基本過濾
        if (len(word) < 2 or len(word) > 5 or  # 限制為2-5字詞
            word.isdigit() or
            word in stopwords):
            continue

        # 詞性過濾
        if flag not in allowed_pos:
            continue

        # 排除純英文（除非是重要詞彙）
        if re.match(r'^[a-zA-Z]+$', word) and len(word) < 3:
            continue

        # 排除明顯無意義的模式
        if any(pattern in word for pattern in ['不是', '不要', '不到', '不出', '案不']):
            continue

        # 排除單純的人名片段
        if len(word) == 2 and flag != 'nr':
            common_surnames = {'王', '李', '張', '劉', '陳', '楊', '黃', '趙', '周', '吳', '林', '郭', '何', '高', '羅', '鄭', '梁', '謝', '宋', '唐', '許', '韓', '馮', '鄧', '曹', '彭', '曾', '蕭', '田', '董', '袁', '潘', '蔣', '蔡', '余', '杜', '葉', '程', '魏', '蘇', '呂', '丁', '任', '沈', '姚', '盧', '姜', '崔', '鐘', '譚', '陸', '汪', '范', '金', '石', '廖', '賈', '夏', '韋', '方', '白', '鄒', '孟', '熊', '秦', '邱', '江', '尹', '薛', '閻', '段', '雷', '侯', '龍', '史', '陶', '黎', '賀', '顧', '毛', '郝', '龔', '邵', '萬', '錢', '嚴', '覃', '武', '戴', '莫', '孔', '向', '湯'}
            if word[0] in common_surnames:
                continue

        word_counter[word] += 1

    # 過濾低頻詞並排序
    meaningful_words = [
        (word, count) for word, count in word_counter.items()
        if count >= min_count
    ]

    meaningful_words.sort(key=lambda x: x[1], reverse=True)
    return meaningful_words

def ensure_database_indexes():
    """確保數據庫有適當的索引以提升查詢效率"""
    try:
        if db is None:
            return

        crawler_col = db['Crawler_data']
        legislators_col = db['legislators']

        # 為Crawler_data集合創建高效索引
        print("🔧 正在創建數據庫索引...")

        # 單字段索引
        crawler_col.create_index([("name", 1)], background=True)
        crawler_col.create_index([("日期", 1)], background=True)

        # 複合索引 - 最重要的查詢優化
        crawler_col.create_index([("name", 1), ("日期", 1)], background=True)
        crawler_col.create_index([("name", 1), ("情感標籤", 1)], background=True)
        crawler_col.create_index([("name", 1), ("情緒", 1)], background=True)

        # 為legislators集合創建索引
        legislators_col.create_index([("name", 1)], background=True)

        print("✅ 數據庫索引創建完成")
    except Exception as e:
        print(f"⚠️ 數據庫索引創建失敗: {e}")

@lru_cache(maxsize=128)
def get_cached_legislator_data(identifier):
    """緩存立委基本數據查詢"""
    try:
        legislators_col = db['legislators']
        return legislators_col.find_one({'name': identifier})
    except Exception as e:
        print(f"❌ 查詢立委數據失敗: {e}")
        return None

def get_crawler_data_optimized(identifier, start_date=None, end_date=None, limit=None):
    """優化的爬蟲數據查詢"""
    try:
        crawler_col = db['Crawler_data']

        # 構建查詢條件
        query = {'name': identifier}

        # 添加日期範圍過濾
        if start_date and end_date:
            query['日期'] = {'$gte': start_date, '$lte': end_date}

        # 只選擇需要的字段，減少數據傳輸
        projection = {
            '標題': 1, 'title': 1,
            '留言內容': 1, 'content': 1,
            '情感標籤': 1, 'sentiment': 1,
            '情緒': 1, 'emotion': 1,
            '日期': 1, 'date': 1, 'created_at': 1
        }

        # 執行查詢
        cursor = crawler_col.find(query, projection)

        # 添加限制以避免內存問題
        if limit:
            cursor = cursor.limit(limit)

        return list(cursor)

    except Exception as e:
        print(f"❌ 查詢爬蟲數據失敗: {e}")
        return []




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
        # 使用優化的查詢函數
        crawler_data = get_crawler_data_optimized(identifier, start_date_str, end_date_str)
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
            # 使用統一的關鍵字提取函數
            meaningful_words = extract_meaningful_keywords(text_content, min_count=1)
            word_counter.update(dict(meaningful_words))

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

    # 生成詞雲數據 (取詞頻最高的 20 個有意義詞語) - 使用統一函數

    # 直接使用word_counter的結果，因為extract_meaningful_keywords已經過濾過了
    word_cloud = [
        {"text": word, "weight": count}
        for word, count in word_counter.most_common(20)
    ]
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
        # 根據情感標籤分類情緒：POSITIVE情感的情緒 = 反對罷免情緒，NEGATIVE情感的情緒 = 支持罷免情緒
        "emotion_analysis_detailed": {
            "positive": dict(final_oppose_recall_emotions),  # POSITIVE情感標籤的情緒 = 反對罷免情緒
            "negative": dict(final_support_recall_emotions)  # NEGATIVE情感標籤的情緒 = 支持罷免情緒
        },
        "word_cloud": word_cloud,
        "time_series": time_series_chart,
        "total_records": len(crawler_data) # 返回處理的總記錄數
    }
    
def generate_time_series_chart(time_series_data, start_date, end_date):
    """
    生成時間序列圖表數據 - 根據時間範圍動態調整數據點數量
    """
    from datetime import datetime, timedelta

    # 解析日期
    if isinstance(start_date, str):
        start = datetime.strptime(start_date, '%Y-%m-%d')
    else:
        start = start_date

    if isinstance(end_date, str):
        end = datetime.strptime(end_date, '%Y-%m-%d')
    else:
        end = end_date

    # 計算時間間隔
    total_days = (end - start).days + 1

    # 動態決定數據點數量和間隔，不使用硬編碼的天數判斷
    def calculate_optimal_points(days):
        """根據天數動態計算最佳數據點數量"""
        if days <= 7:
            return days, 1  # 7天以內：每天一個點
        elif days <= 30:
            return min(15, days), max(1, days // 15)  # 30天以內：最多15個點
        elif days <= 90:
            return min(20, days // 3), max(1, days // 20)  # 90天以內：最多20個點
        elif days <= 365:
            return min(25, days // 7), max(1, days // 25)  # 一年以內：最多25個點
        else:
            return min(30, days // 14), max(1, days // 30)  # 超過一年：最多30個點

    target_points, interval_days = calculate_optimal_points(total_days)

    print(f"📊 時間序列配置: {total_days}天 → {target_points}個點，間隔{interval_days}天")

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
    """API1：初始載入 - 返回全時間範圍數據"""
    try:
        print(f"🚀 GET /legislators/{identifier}/time-series (全時間範圍)")

        if db is None:
            return jsonify({"error": "Database connection not available"}), 500

        # 獲取日期範圍
        date_range = get_legislator_date_range_data(identifier)
        if not date_range:
            return jsonify({
                "word_cloud": [],
                "time_series": {"labels": [], "datasets": []},
                "emotion_analysis_detailed": {"positive": {}, "negative": {}},
                "total_records": 0,
                "date_range": {"start_date": None, "end_date": None}
            })

        # 簡化處理：只返回基本的時間序列和詞雲
        crawler_col = db['Crawler_data']

        # 查詢全部有效數據進行分析
        recent_data = list(crawler_col.find({
            "name": identifier,
            "日期": {"$exists": True, "$ne": None, "$ne": "", "$type": "string"}
        }).sort("日期", 1))  # 按日期正序排列

        print(f"📊 處理全部數據: {len(recent_data)} 筆記錄")

        # 生成詞雲 - 使用改進的中文分詞
        word_cloud = []
        if recent_data:
            from collections import Counter
            word_counter = Counter()

            # 載入停用詞
            stopwords = load_stopwords()

            for record in recent_data[:500]:  # 只處理前500筆
                content = record.get('留言內容', '') or record.get('標題', '')
                if content and len(content) > 2:
                    # 使用改進的中文分詞
                    try:
                        import jieba
                        import jieba.posseg as pseg

                        # 使用詞性標註，只保留名詞、動詞、形容詞
                        words = pseg.cut(content)
                        for word, flag in words:
                            if (len(word) >= 2 and
                                word not in stopwords and
                                flag in ['n', 'v', 'a', 'nr', 'ns', 'nt', 'nz'] and  # 名詞、動詞、形容詞
                                not word.isdigit() and
                                not all(c in '，。！？；：""''（）【】' for c in word)):
                                word_counter[word] += 1
                    except ImportError:
                        # 如果沒有 jieba，使用簡化版本
                        words = [w.strip() for w in content.split() if len(w.strip()) >= 2]
                        for word in words[:5]:
                            if word not in stopwords and len(word) <= 6:  # 限制長度
                                word_counter[word] += 1

            word_cloud = [
                {"text": word, "weight": count}
                for word, count in word_counter.most_common(15)
                if len(word) >= 2 and len(word) <= 6  # 確保是短詞或單字
            ]

        # 生成真實的全時間範圍時間序列
        from datetime import datetime, timedelta

        # 使用實際的數據日期範圍
        start_date_str = date_range['start_date']  # 2020-06-04
        end_date_str = date_range['end_date']      # 2025-09-30

        start_date = datetime.strptime(start_date_str, '%Y-%m-%d')
        end_date = datetime.strptime(end_date_str, '%Y-%m-%d')

        # 計算總天數，動態決定間隔
        total_days = (end_date - start_date).days + 1

        # 動態決定數據點數量，讓圖表可以左右橫移
        def calculate_optimal_interval(days):
            """根據天數動態計算最佳間隔和數據點數量"""
            if days <= 7:
                return 1, days  # 7天：每天一個點，7個點
            elif days <= 30:
                return 2, 15    # 30天：每2天一個點，15個點
            elif days <= 60:
                return 2, 30    # 60天：每2天一個點，30個點
            elif days <= 90:
                return 3, 30    # 90天：每3天一個點，30個點
            elif days <= 180:
                return 6, 30    # 半年：每6天一個點，30個點
            elif days <= 365:
                return 12, 30   # 一年：每12天一個點，30個點
            else:
                return max(15, days // 40), min(50, days // 15)  # 超過一年：更多點，支持橫移

        interval_days, target_points = calculate_optimal_interval(total_days)

        print(f"📊 全時間範圍時間序列: {total_days}天 → 間隔{interval_days}天")

        # 統計實際數據中的情感分布 - 按日期分組
        time_series_data = {}
        actual_dates = set()

        for record in recent_data:
            record_date = record.get('日期', '')
            if record_date:
                actual_dates.add(record_date)
                if record_date not in time_series_data:
                    time_series_data[record_date] = {"support": 0, "oppose": 0}

                sentiment = record.get('情感標籤', '')
                if sentiment in ['NEGATIVE', 'negative']:
                    time_series_data[record_date]['support'] += 1
                elif sentiment in ['POSITIVE', 'positive']:
                    time_series_data[record_date]['oppose'] += 1

        print(f"📅 實際數據日期範圍: {min(actual_dates) if actual_dates else 'None'} ~ {max(actual_dates) if actual_dates else 'None'}")
        print(f"📊 有數據的日期數量: {len(actual_dates)}")

        # 修復：根據時間範圍長短決定統計間隔，避免重複標籤
        if actual_dates:
            sorted_dates = sorted(list(actual_dates))

            # 根據時間範圍長短決定統計方式
            def generate_time_intervals(total_days):
                """根據時間範圍生成不重複的時間間隔"""
                from datetime import datetime, timedelta

                start_dt = datetime.strptime(start_date_str, '%Y-%m-%d')
                end_dt = datetime.strptime(end_date_str, '%Y-%m-%d')

                intervals = []
                labels = []

                if total_days <= 7:
                    # 7天以內：每天統計
                    current = start_dt
                    while current <= end_dt:
                        intervals.append(current.strftime('%Y-%m-%d'))
                        labels.append(current.strftime('%m/%d'))
                        current += timedelta(days=1)

                elif total_days <= 30:
                    # 30天以內：每2-3天統計
                    step = max(1, total_days // 15)
                    current = start_dt
                    while current <= end_dt:
                        intervals.append(current.strftime('%Y-%m-%d'))
                        labels.append(current.strftime('%m/%d'))
                        current += timedelta(days=step)

                elif total_days <= 90:
                    # 90天以內：每週統計，顯示實際日期
                    current = start_dt
                    while current <= end_dt:
                        intervals.append(current.strftime('%Y-%m-%d'))
                        labels.append(current.strftime('%m/%d'))  # 顯示月/日
                        current += timedelta(days=7)

                elif total_days <= 365:
                    # 一年以內：每月統計
                    current = start_dt.replace(day=1)  # 月初
                    while current <= end_dt:
                        intervals.append(current.strftime('%Y-%m-%d'))
                        labels.append(current.strftime('%Y/%m'))
                        # 下個月
                        if current.month == 12:
                            current = current.replace(year=current.year + 1, month=1)
                        else:
                            current = current.replace(month=current.month + 1)
                else:
                    # 超過一年：每月統計，提供更多數據點
                    current = start_dt.replace(day=1)  # 月初
                    while current <= end_dt:
                        intervals.append(current.strftime('%Y-%m-%d'))
                        labels.append(current.strftime('%Y/%m'))  # 年/月格式
                        # 下個月
                        if current.month == 12:
                            current = current.replace(year=current.year + 1, month=1)
                        else:
                            current = current.replace(month=current.month + 1)

                return intervals, labels

            # 生成時間間隔
            intervals, labels = generate_time_intervals(total_days)

            print(f"📊 時間序列統計: {total_days}天 → {len(intervals)}個間隔")

            # 統計每個間隔的數據
            support_data = []
            oppose_data = []

            for i, interval_start in enumerate(intervals):
                # 計算間隔結束日期
                if i < len(intervals) - 1:
                    interval_end = intervals[i + 1]
                else:
                    interval_end = end_date_str

                # 統計該間隔內的數據
                period_support = 0
                period_oppose = 0

                for date_str in sorted_dates:
                    if interval_start <= date_str < interval_end:
                        day_data = time_series_data.get(date_str, {"support": 0, "oppose": 0})
                        period_support += day_data['support']
                        period_oppose += day_data['oppose']

                support_data.append(period_support)
                oppose_data.append(period_oppose)
        else:
            labels = []
            support_data = []
            oppose_data = []

        time_series = {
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

        # 統計情感和情緒數據
        sentiment_stats = {"support_count": 0, "oppose_count": 0}
        emotion_stats = {"positive": {}, "negative": {}}

        # 初始化情緒統計
        emotions = ['joy', 'anger', 'sadness', 'fear', 'surprise', 'disgust', 'trust', 'anticipation']
        for emotion in emotions:
            emotion_stats["positive"][emotion] = 0
            emotion_stats["negative"][emotion] = 0

        # 統計實際數據
        for record in recent_data:
            sentiment = record.get('情感標籤', '')
            emotion = record.get('情緒', '')

            # 統計情感
            if sentiment in ['NEGATIVE', 'negative']:
                sentiment_stats["support_count"] += 1
            elif sentiment in ['POSITIVE', 'positive']:
                sentiment_stats["oppose_count"] += 1

            # 統計情緒
            if emotion in emotions:
                if sentiment in ['NEGATIVE', 'negative']:
                    emotion_stats["negative"][emotion] += 1
                elif sentiment in ['POSITIVE', 'positive']:
                    emotion_stats["positive"][emotion] += 1

        # 按照 before.py 的正確格式返回數據
        result = {
            "word_cloud": word_cloud,
            "time_series": time_series,
            "sentiment_analysis": sentiment_stats,  # 改為 sentiment_analysis
            "emotion_analysis_detailed": {
                "positive": emotion_stats["positive"],  # 反對罷免的情緒
                "negative": emotion_stats["negative"]   # 支持罷免的情緒
            },
            "total_records": len(recent_data),
            "date_range": {
                "start_date": date_range['start_date'],
                "end_date": date_range['end_date']
            }
        }

        print(f"✅ 簡化時間序列數據: {len(recent_data)} 筆記錄, {len(labels)} 個時間點")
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
        #if '標題' in data:
        #    text_content += data['標題'] + " "
        if '留言內容' in data:
            text_content += data['留言內容'] + " "
        # 提取關鍵詞 - 使用統一的關鍵字提取函數
        if text_content:
            meaningful_words = extract_meaningful_keywords(text_content, min_count=1)
            word_counter.update(dict(meaningful_words))
        # 收集日期信息
        date_str = None
        if '日期' in data:
            date_str = data['日期']
        if date_str:
            try:
                # 嘗試解析日期
                if isinstance(date_str, str):
                    date_obj = datetime.strptime(date_str, '%Y-%m-%d')
                dates.append(date_obj)
                # 統計情感數據用於時間序列
                date_key = date_obj.strftime('%Y-%m-%d')
                if date_key not in time_series_data:
                    time_series_data[date_key] = {"support": 0, "oppose": 0}

                # 分析情感
                sentiment_value = None
                if '情感標籤' in data:
                    sentiment_value = data['情感標籤']
                if sentiment_value:
                    if sentiment_value in ['POSITIVE', 'positive']:
                        time_series_data[date_key]['oppose'] += 1
                    elif sentiment_value in ['NEGATIVE', 'negative']:
                        time_series_data[date_key]['support'] += 1
                    #可以加入中立，但我還沒想好
            except Exception as e:
                print(f"日期解析錯誤: {date_str}, {e}")
                continue
        # 分析情緒（根據情感標籤分類）
        emotion_value = data['情緒']
        sentiment_value = data['情感標籤']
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
    for emotion, count in raw_positive_emotion_counts.items():
        if emotion in allowed_emotions:
            final_positive_emotion_counts[emotion] += count
        else: # 任何不在允許情緒中的都歸為 neutral
            final_positive_emotion_counts['neutral'] += count

    # 過濾負面情緒
    for emotion, count in raw_negative_emotion_counts.items():
        if emotion in allowed_emotions:
            final_negative_emotion_counts[emotion] += count
        else: # 任何不在允許情緒中的都歸為 neutral
            final_negative_emotion_counts['neutral'] += count

    # 生成詞雲數據（取前20個最常見的詞）- 使用統一函數
    # 直接使用word_counter的結果，因為extract_meaningful_keywords已經過濾過了
    word_cloud = [
        {"text": word, "weight": count}
        for word, count in word_counter.most_common(20)
    ]
    # 生成動態時間序列圖表
    time_series_chart = generate_time_series_chart(time_series_data, min(dates) if dates else None, max(dates) if dates else None)

    return {
        "word_cloud": word_cloud,
        "time_series": time_series_chart,
        "emotion_analysis": dict(emotion_counts),  # 總情緒分析數據
        "emotion_analysis_detailed": {
            "positive": dict(final_positive_emotion_counts),  # POSITIVE情感標籤的情緒 = 反對罷免情緒
            "negative": dict(final_negative_emotion_counts)   # NEGATIVE情感標籤的情緒 = 支持罷免情緒
        },
        "total_records": len(all_data),
        "date_range": {
            "start": min(dates).strftime('%Y-%m-%d') if dates else None,
            "end": max(dates).strftime('%Y-%m-%d') if dates else None
        }
    }

# 刪除重複的 generate_quarterly_time_series 函數，使用 generate_time_series_chart 替代

# 函數1：獲取立委的日期範圍和基本統計
def get_legislator_date_range_data(identifier):
    """
    獲取指定立委的crawler_data日期範圍和基本統計
    返回：最早日期、最晚日期、總記錄數
    """
    try:
        if db is None:
            return None

        crawler_col = db['Crawler_data']
        # 先檢查數據樣本，了解日期格式 - 只查詢有效日期的記錄
        sample_docs = list(crawler_col.find({
            "name": identifier,
            "日期": {"$exists": True, "$ne": None, "$ne": "", "$type": "string"}
        }).limit(5))
        print(f"📋 有效日期數據樣本 ({len(sample_docs)} 筆):")
        for i, doc in enumerate(sample_docs):
            print(f"  {i+1}. 日期: {doc.get('日期')} (類型: {type(doc.get('日期'))})")

        # 使用聚合查詢快速獲取最小和最大日期，只查詢有效的字符串日期
        pipeline = [
            {"$match": {
                "name": identifier,
                "日期": {"$exists": True, "$ne": None, "$ne": "", "$type": "string"}
            }},
            {"$group": {
                "_id": None,
                "min_date": {"$min": "$日期"},
                "max_date": {"$max": "$日期"},
                "count": {"$sum": 1}
            }}
        ]

        result = list(crawler_col.aggregate(pipeline))

        if not result or result[0]['count'] == 0:
            return None

        data = result[0]
        start_date = data['min_date']
        end_date = data['max_date']
        total_records = data['count']

        # 確保日期格式正確
        if isinstance(start_date, str):
            start_date_str = start_date
        else:
            start_date_str = start_date.strftime('%Y-%m-%d') if start_date else None

        if isinstance(end_date, str):
            end_date_str = end_date
        else:
            end_date_str = end_date.strftime('%Y-%m-%d') if end_date else None

        print(f"✅ 日期範圍查詢完成: {total_records} 筆記錄, {start_date_str} ~ {end_date_str}")

        return {
            "start_date": start_date_str,
            "end_date": end_date_str,
            "total_records": total_records
        }

    except Exception as e:
        print(f"❌ Error in get_legislator_date_range_data: {e}")
        return None

@legislator_app.route('/<identifier>/date-range', methods=['GET'])
def get_legislator_date_range(identifier):
    """API：返回立委的日期範圍"""
    try:
        date_range_data = get_legislator_date_range_data(identifier)

        if not date_range_data:
            return jsonify({
                "start_date": None,
                "end_date": None,
                "total_records": 0,
                "message": "No data found for this legislator"
            })

        return jsonify(date_range_data)

    except Exception as e:
        print(f"❌ Error in get_legislator_date_range: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({"error": f"Internal server error: {str(e)}"}), 500

@legislator_app.route('/<identifier>/time-range', methods=['GET'])
def get_legislator_time_range_data_api(identifier):
    """API2：時間篩選 - 返回指定時間範圍的crawler_data分析"""
    try:
        start_date = request.args.get('start_date')
        end_date = request.args.get('end_date')

        print(f"🚀 GET /legislators/{identifier}/time-range?start_date={start_date}&end_date={end_date}")

        # 簡化：直接返回基本響應，避免複雜處理
        if db is None:
            return jsonify({"error": "Database connection not available"}), 500

        crawler_col = db['Crawler_data']

        # 簡單查詢記錄數
        date_query = {"name": identifier}
        if start_date and end_date:
            date_query["日期"] = {"$gte": start_date, "$lte": end_date}

        total_records = crawler_col.count_documents(date_query)

        # 使用真正的數據處理函數
        result = process_time_range_data(identifier, start_date, end_date)

        if not result:
            result = {
                "word_cloud": [],
                "time_series": {"labels": [], "datasets": []},
                "emotion_analysis_detailed": {"positive": {}, "negative": {}},
                "total_records": 0,
                "date_range": {"start_date": start_date, "end_date": end_date}
            }

        print(f"✅ 時間範圍數據: {total_records} 筆記錄")
        return jsonify(result)

    except Exception as e:
        print(f"❌ Error in get_legislator_time_range_data_api: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({"error": f"Internal server error: {str(e)}"}), 500

# 函數2：處理指定時間範圍的crawler_data
def analyze_time_range_data(filtered_data, start_date, end_date):
    """
    分析時間範圍內的數據，返回統計結果
    參考 before.py 的邏輯
    """
    from collections import Counter

    # 1. 詞雲處理
    word_cloud = []
    if filtered_data:
        word_counter = Counter()
        stopwords = load_stopwords()

        for record in filtered_data[:1000]:  # 限制處理數量
            content = record.get('留言內容', '') or record.get('標題', '')
            if content and len(content) > 2:
                # 簡化的中文分詞
                words = [w.strip() for w in content.split() if len(w.strip()) >= 2]
                for word in words[:3]:
                    if word not in stopwords and len(word) <= 6:
                        word_counter[word] += 1

        word_cloud = [
            {"text": word, "weight": count}
            for word, count in word_counter.most_common(15)
            if len(word) >= 2 and len(word) <= 6
        ]

    # 2. 統計情感和情緒
    sentiment_stats = {"support_count": 0, "oppose_count": 0}
    emotion_stats = {"positive": {}, "negative": {}}

    emotions = ['joy', 'anger', 'sadness', 'fear', 'surprise', 'disgust', 'trust', 'anticipation']
    for emotion in emotions:
        emotion_stats["positive"][emotion] = 0
        emotion_stats["negative"][emotion] = 0

    for record in filtered_data:
        sentiment = record.get('情感標籤', '')
        emotion = record.get('情緒', '')

        if sentiment in ['NEGATIVE', 'negative']:
            sentiment_stats["support_count"] += 1
        elif sentiment in ['POSITIVE', 'positive']:
            sentiment_stats["oppose_count"] += 1

        if emotion in emotions:
            if sentiment in ['NEGATIVE', 'negative']:
                emotion_stats["negative"][emotion] += 1
            elif sentiment in ['POSITIVE', 'positive']:
                emotion_stats["positive"][emotion] += 1

    # 3. 根據時間範圍生成正確的時間序列
    from datetime import datetime, timedelta

    try:
        start_dt = datetime.strptime(start_date, '%Y-%m-%d')
        end_dt = datetime.strptime(end_date, '%Y-%m-%d')
        total_days = (end_dt - start_dt).days + 1

        # 根據天數決定時間序列格式
        labels = []
        support_data = []
        oppose_data = []

        print(f"📊 時間序列決策: {total_days}天")

        if total_days <= 7:
            # 7天以內：每天一個點
            current = start_dt
            while current <= end_dt:
                labels.append(current.strftime('%m/%d'))
                # 統計該天的數據
                day_support = sum(1 for record in filtered_data
                                if record.get('日期') == current.strftime('%Y-%m-%d')
                                and record.get('情感標籤') in ['NEGATIVE', 'negative'])
                day_oppose = sum(1 for record in filtered_data
                               if record.get('日期') == current.strftime('%Y-%m-%d')
                               and record.get('情感標籤') in ['POSITIVE', 'positive'])
                support_data.append(day_support)
                oppose_data.append(day_oppose)
                current += timedelta(days=1)

        elif total_days <= 30:
            # 30天以內：每2-3天一個點
            step = max(1, total_days // 15)
            current = start_dt
            while current <= end_dt:
                labels.append(current.strftime('%m/%d'))
                # 統計該期間的數據
                period_end = min(current + timedelta(days=step-1), end_dt)
                period_support = sum(1 for record in filtered_data
                                   if current.strftime('%Y-%m-%d') <= record.get('日期', '') <= period_end.strftime('%Y-%m-%d')
                                   and record.get('情感標籤') in ['NEGATIVE', 'negative'])
                period_oppose = sum(1 for record in filtered_data
                                  if current.strftime('%Y-%m-%d') <= record.get('日期', '') <= period_end.strftime('%Y-%m-%d')
                                  and record.get('情感標籤') in ['POSITIVE', 'positive'])
                support_data.append(period_support)
                oppose_data.append(period_oppose)
                current += timedelta(days=step)

        elif total_days <= 180:
            # 90天以內：每週統計，顯示實際日期
            current = start_dt
            while current <= end_dt:
                labels.append(current.strftime('%m/%d'))  # 顯示月/日
                # 統計該週的數據
                week_end = min(current + timedelta(days=6), end_dt)
                week_support = sum(1 for record in filtered_data
                                 if current.strftime('%Y-%m-%d') <= record.get('日期', '') <= week_end.strftime('%Y-%m-%d')
                                 and record.get('情感標籤') in ['NEGATIVE', 'negative'])
                week_oppose = sum(1 for record in filtered_data
                                if current.strftime('%Y-%m-%d') <= record.get('日期', '') <= week_end.strftime('%Y-%m-%d')
                                and record.get('情感標籤') in ['POSITIVE', 'positive'])
                support_data.append(week_support)
                oppose_data.append(week_oppose)
                current += timedelta(days=7)
        else:
            # 超過30天：使用月份統計
            current = start_dt.replace(day=1)  # 月初
            while current <= end_dt:
                labels.append(current.strftime('%Y/%m'))
                # 統計該月的數據
                month_start = current.strftime('%Y-%m-01')
                if current.month == 12:
                    next_month = current.replace(year=current.year + 1, month=1)
                else:
                    next_month = current.replace(month=current.month + 1)
                month_end = (next_month - timedelta(days=1)).strftime('%Y-%m-%d')

                month_support = sum(1 for record in filtered_data
                                  if month_start <= record.get('日期', '') <= month_end
                                  and record.get('情感標籤') in ['NEGATIVE', 'negative'])
                month_oppose = sum(1 for record in filtered_data
                                 if month_start <= record.get('日期', '') <= month_end
                                 and record.get('情感標籤') in ['POSITIVE', 'positive'])
                support_data.append(month_support)
                oppose_data.append(month_oppose)

                current = next_month

    except Exception as e:
        print(f"⚠️ 時間序列生成錯誤: {e}")
        labels = [start_date, end_date]
        support_data = [sentiment_stats["support_count"], sentiment_stats["support_count"]]
        oppose_data = [sentiment_stats["oppose_count"], sentiment_stats["oppose_count"]]

    time_series = {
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

    return {
        "word_cloud": word_cloud,
        "time_series": time_series,
        "sentiment_analysis": sentiment_stats,
        "emotion_analysis_detailed": emotion_stats,
        "total_records": len(filtered_data),
        "date_range": {"start_date": start_date, "end_date": end_date}
    }

def process_time_range_data(identifier, start_date=None, end_date=None):
    """
    處理指定時間範圍的crawler_data，返回詞雲、時間序列、情緒分析
    如果start_date或end_date為None，則使用全部時間範圍
    """
    try:
        if db is None:
            return None

        # 如果沒有指定時間範圍，獲取全部範圍
        if not start_date or not end_date:
            date_range = get_legislator_date_range_data(identifier)
            if not date_range:
                return None
            start_date = date_range['start_date']
            end_date = date_range['end_date']

        # 驗證和調整日期範圍
        date_range = get_legislator_date_range_data(identifier)
        if date_range:
            # 確保用戶輸入的日期在有效範圍內
            if start_date < date_range['start_date']:
                start_date = date_range['start_date']
                print(f"⚠️ 開始日期超出範圍，調整為: {start_date}")
            if end_date > date_range['end_date']:
                end_date = date_range['end_date']
                print(f"⚠️ 結束日期超出範圍，調整為: {end_date}")

        print(f"🔍 處理時間範圍數據: {identifier}, {start_date} ~ {end_date}")

        # 使用優化的查詢函數獲取數據
        all_data = get_crawler_data_optimized(identifier, limit=50000)

        if not all_data:
            return None

        # 使用MongoDB查詢直接篩選時間範圍，而不是在Python中篩選
        crawler_col = db['Crawler_data']

        # 構建日期範圍查詢，確保只查詢有效的字符串日期
        date_query = {
            "name": identifier,
            "日期": {"$exists": True, "$ne": None, "$ne": "", "$type": "string"}
        }
        if start_date and end_date:
            date_query["日期"]["$gte"] = start_date
            date_query["日期"]["$lte"] = end_date

        # 直接從數據庫查詢篩選後的數據
        filtered_data = list(crawler_col.find(date_query).limit(50000))

        print(f"📊 篩選後數據量: {len(filtered_data)} 筆")

        if not filtered_data:
            return {
                "word_cloud": [],
                "time_series": {"labels": [], "datasets": []},
                "emotion_analysis_detailed": {"positive": {}, "negative": {}},
                "total_records": 0,
                "date_range": {"start_date": start_date, "end_date": end_date}
            }

        # 簡化處理：直接使用 before.py 的邏輯
        print(f"⚡ 使用 before.py 邏輯處理 {len(filtered_data)} 筆篩選數據")

        # 直接調用 before.py 的分析函數
        result = analyze_time_range_data(filtered_data, start_date, end_date)

        # 直接返回 before.py 分析函數的結果
        print(f"✅ 時間範圍處理完成: {len(filtered_data)} 筆記錄")
        return result

    except Exception as e:
        print(f"❌ Error in process_time_range_data: {e}")
        import traceback
        traceback.print_exc()
        return None

# 在模塊載入時初始化
print("🚀 正在初始化文本處理模塊...")
try:
    initialize_jieba()
    ensure_database_indexes()
    print("✅ 文本處理模塊初始化完成")
except Exception as e:
    print(f"⚠️ 初始化過程中出現警告: {e}")