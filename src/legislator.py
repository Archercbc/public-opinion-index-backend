from flask import Blueprint, jsonify, request, abort
import json
import os
from urllib.parse import urlparse, parse_qs
from collections import Counter
import jieba

legislator_app = Blueprint('legislator_app', __name__)

DATA_PATH = os.path.join(os.path.dirname(__file__), '../data/now_legislator_info.json')
RECALL_PATH = os.path.join(os.path.dirname(__file__), '../data/recall_data_selenium.json')

# 載入資料
with open(DATA_PATH, 'r', encoding='utf-8') as f:
    LEGISLATORS = json.load(f)

# 產生簡單 id（用 person_url 最後一段或名字）
def get_legislator_id(legislator):
    url = legislator.get('person_url', '')
    if url and url != '#':
        parsed_url = urlparse(url)
        qs = parse_qs(parsed_url.query)
        return qs.get('nodeid', [None])[0] or legislator.get('name')
    return legislator.get('name')

# 加入 id 欄位
for l in LEGISLATORS:
    l['id'] = get_legislator_id(l)

@legislator_app.route('/', methods=['GET'])
def get_legislators():
    county = request.args.get('county')
    party = request.args.get('party')
    result = LEGISLATORS
    if county:
        result = [l for l in result if any(county in c for c in l.get('constituency', []))]
    if party:
        result = [l for l in result if party in ''.join(l.get('constituency', [])) or party in l.get('constituency', [])]
    return jsonify([
        {
            'id': l['id'],
            'name': l['name'],
            'party': next((c.split('：')[1] for c in l.get('constituency', []) if c.startswith('黨籍：')), ''),
            'constituency': next((c.split('：')[1] for c in l.get('constituency', []) if c.startswith('選區：')), ''),
            'image_url': l.get('image_url'),
        } for l in result
    ])

@legislator_app.route('/<legislator_id>', methods=['GET'])
def get_legislator_detail(legislator_id):
    legislator = next((l for l in LEGISLATORS if l['id'] == legislator_id), None)
    if not legislator:
        abort(404)
    return jsonify(legislator)

@legislator_app.route('/recall', methods=['GET'])
def get_recall_list():
    with open(RECALL_PATH, 'r', encoding='utf-8') as f:
        recall_list = json.load(f)
    return jsonify(recall_list)
@legislator_app.route('/sentiment/<name>', methods=['GET'])
def get_sentiment_data(name):
    try:
        # 處理名字（例如 "葉元之"）
        person_name = name.split(' ')[0]
        filepath = os.path.join(os.path.dirname(__file__), '../data', f"{person_name}.json")
        # 檢查檔案是否存在
        if not os.path.exists(filepath):
            return jsonify({'error': 'Sentiment data not found'}), 404
        with open(filepath, 'r', encoding='utf-8') as f:
            sentiment_data = json.load(f)
        pos_count = 0
        neg_count = 0
        emotion_keywords = []
        all_content_text = ""
        all_title_text = ""
        for item in sentiment_data:
            title = item.get('標題', '')
            label = item.get('情感標籤', '')
            emotion = item.get('情緒', '')
            content = item.get('留言內容', '')
            if label == 'POSITIVE':
                pos_count += 1
            elif label == 'NEGATIVE':
                neg_count += 1
            if emotion:
                emotion_keywords.append(emotion)
            all_content_text += content + " "
            all_title_text += title + " "
        # 統計情緒分佈
        keyword_counter = Counter(emotion_keywords)
        emotion = [{'emotion': kw, 'count': count} for kw, count in keyword_counter.most_common(10)]
        # 中文分詞並統計詞頻（留言內容 + 標題）
        stopwords = {'的', '了', '是', '我', '也', '和', '就', '都', '不','自己','這種','就是'}  # 可擴充
        content_words = jieba.lcut(all_content_text)
        title_words = jieba.lcut(all_title_text)
        filtered_content_words = [w for w in content_words if w.strip() and w not in stopwords and len(w) > 1]
        filtered_title_words = [w for w in title_words if w.strip() and w not in stopwords and len(w) > 1]
        word_counter = Counter(filtered_content_words)
        title_word_counter = Counter(filtered_title_words)
        top_words = [{'word': word, 'count': count} for word, count in word_counter.most_common(20)]
        title_top_words = [{'word': word, 'count': count} for word, count in title_word_counter.most_common(20)]
        result = {
            'name': person_name,
            'positive_count': pos_count,
            'negative_count': neg_count,
            'emotion': emotion,
            'top_words': top_words,
            #'title_top_words': title_top_words
        }
        print(result)
        return jsonify(result)
    except Exception as e:
        print(f"[ERROR] {e}")
        return jsonify({'error': 'Internal server error'}), 500
