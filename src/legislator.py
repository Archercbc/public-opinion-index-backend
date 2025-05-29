from flask import Blueprint, jsonify, request, abort
import os
from collections import Counter # 用於計數，目前程式碼中未使用到，但可能是歷史遺留或未來用途
import jieba # 結巴分詞，目前程式碼中未使用到，但可能是歷史遺留或未來用途
from asseccerios import get_legislator_by_name, get_legislator_data, db # 導入自 asseccerios 模組的輔助函數和 MongoDB 連接實例
from datetime import datetime # 用於處理日期時間物件，以便 JSON 序列化
from bson.objectid import ObjectId # 從 pymongo 導入 ObjectId，用於查詢 MongoDB 的 _id
from urllib.parse import urlparse, parse_qs # 用於解析 URL 參數

# 創建一個 Flask 藍圖，命名為 'legislator_app'
legislator_app = Blueprint('legislator_app', __name__)

# --- 輔助函數 ---

def get_legislator_id(legislator):
    """
    產生立委的簡單 ID。
    優先使用 person_url 中的 nodeid，如果沒有則使用立委姓名。
    """
    url = legislator.get('person_url', '')
    if url and url != '#':
        parsed_url = urlparse(url) # 解析 URL
        qs = parse_qs(parsed_url.query) # 解析查詢字符串（例如：?nodeid=abc）
        # 嘗試從 'nodeid' 參數中獲取 ID，如果沒有則回退到立委姓名
        return qs.get('nodeid', [None])[0] or legislator.get('name')
    return legislator.get('name') # 如果沒有 URL 或 URL 無效，直接返回姓名

def extract_district_from_constituency(constituency):
    """
    從選區陣列中提取簡化的選區資訊。
    例如：從 ["選區：臺北市第2選舉區"] 提取 "臺北市第2選舉區"。
    """
    if not constituency or not isinstance(constituency, list):
        return "選區資訊不詳"

    for item in constituency:
        if isinstance(item, str) and '選區：' in item:
            # 提取選區資訊，並去除 "選區：" 字樣及前後空白
            district = item.replace('選區：', '').strip()
            return district

    # 如果沒有找到帶有 "選區：" 的字串，則返回陣列中的第一個項目，或預設值
    return constituency[0] if constituency else "選區資訊不詳"

def serialize_legislator_data(legislator_data):
    """
    將 MongoDB 文件轉換為 JSON 可序列化的格式。
    處理 ObjectId 和 datetime 物件。
    """
    if not legislator_data:
        return None

    # 將 MongoDB 的 _id (ObjectId) 轉換為字串，以便 JSON 序列化
    if '_id' in legislator_data:
        legislator_data['_id'] = str(legislator_data['_id'])

    # 確保自訂的 'id' 欄位（如果存在）也是字串
    if 'id' in legislator_data:
        legislator_data['id'] = str(legislator_data['id'])

    # 處理 datetime 物件，將其轉換為 ISO 格式的字串
    if 'last_updated' in legislator_data and isinstance(legislator_data['last_updated'], datetime):
        legislator_data['last_updated'] = legislator_data['last_updated'].isoformat()

    return legislator_data

# --- API 路由 ---

@legislator_app.route('/', methods=['GET'])
def get_legislators():
    """
    獲取立委列表，可根據縣市 (county) 和黨派 (party) 進行篩選。
    可選擇是否包含情感分析數據。
    路由: /legislators?county=xxx&party=yyy&include_analysis=true
    """
    try:
        print(f"GET /legislators - Query params: {request.args}")

        county = request.args.get('county') # 從查詢參數獲取縣市
        party = request.args.get('party') # 從查詢參數獲取黨派
        # 判斷是否需要包含分析數據，預設為 false
        include_analysis = request.args.get('include_analysis', 'false').lower() == 'true'

        if db is None:
            print("Database connection is None")
            return jsonify({"error": "Database connection not available"}), 500

        legislators_col = db['legislators'] # 獲取 legislators 集合的引用
        query = {} # 初始化查詢條件字典

        print(f"County filter: {county}, Party filter: {party}, Include analysis: {include_analysis}")

        # 根據縣市篩選：使用正則表達式進行不區分大小寫的部分匹配
        if county:
            query['constituency'] = {'$regex': county, '$options': 'i'}
        # 根據黨派篩選：使用正則表達式進行不區分大小寫的部分匹配
        if party:
            query['party'] = {'$regex': party, '$options': 'i'}

        print(f"MongoDB query: {query}")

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
                legislator['district'] = extract_district_from_constituency(legislator['constituency'])
                del legislator['constituency'] # 移除完整的 constituency 陣列以保持響應簡潔

        return jsonify(legislators) # 返回 JSON 格式的立委列表

    except Exception as e:
        print(f"Error in get_legislators: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({"error": f"Internal server error: {str(e)}"}), 500

@legislator_app.route('/<identifier>', methods=['GET'])
def get_legislator_detail(identifier):
    """
    根據立委的名稱、自訂 ID 或 MongoDB 的 ObjectId 獲取立委詳細資訊。
    優先順序：姓名 -> 自訂 ID -> MongoDB _id。
    路由: /legislators/<identifier>
    """
    try:
        print(f"GET /legislators/{identifier}")

        if db is None:
            print("Database connection is None")
            return jsonify({"error": "Database connection not available"}), 500

        legislators_col = db['legislators']
        legislator_data = None

        # 首先嘗試以姓名查詢 (最常見的查詢方式)
        legislator_data = legislators_col.find_one({'name': identifier})
        print(f"Found legislator data: {legislator_data is not None}")

        if legislator_data:
            # 序列化數據以便 JSON 響應
            serialized_data = serialize_legislator_data(legislator_data)
            print(f"Returning data for {identifier}")
            return jsonify(serialized_data)
        else:
            # 如果找不到立委，返回 404 錯誤
            print(f"Legislator not found: {identifier}")
            return jsonify({"error": f"Legislator not found with identifier: {identifier}"}), 404

    except Exception as e:
        print(f"Error in get_legislator_detail: {e}")
        import traceback
        traceback.print_exc()
        return jsonify({"error": f"Internal server error: {str(e)}"}), 500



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