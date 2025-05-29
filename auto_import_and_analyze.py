import json
import os
from asseccerios import db, get_legislator_data, update_legislator_analysis
from datetime import datetime
from collections import Counter
import jieba
# from urllib.parse import urlparse, parse_qs # No longer needed for generating ID

# Define file paths
LEGISLATOR_INFO_PATH = os.path.join(os.path.dirname(__file__), 'data/now_legislator_info.json')
RECALL_DATA_PATH = os.path.join(os.path.dirname(__file__), 'data/recall_data_selenium.json')

# MongoDB collections
legislators_col = db['legislators']
crawler_col = db['Crawler_data']

# Helper function to generate simple id - MODIFIED to use name as ID
def get_legislator_id(legislator):
    # Use name directly as the ID
    return legislator.get('name')

# Helper function to analyze sentiment and emotion
EMOTION_LABELS = ["快樂", "生氣", "悲傷", "驚訝", "厭惡", "恐懼", "信任", "期待"]

def analyze_sentiment_emotion_topwords(data_list):
    pos_count = 0
    neg_count = 0
    emotion_keywords = []
    all_content_text = ""
    all_title_text = ""

    for item in data_list:
        title = item.get('標題', '')
        label = item.get('情感標籤', '')
        emotion = item.get('情緒', '')
        content = item.get('留言內容', '')

        # Count sentiment
        if label == 'POSITIVE':
            pos_count += 1
        elif label == 'NEGATIVE':
            neg_count += 1

        # Collect emotions
        if emotion:
            emotion_keywords.append(emotion)

        # Concatenate text for top words analysis
        all_content_text += content + " "
        all_title_text += title + " "

    # Calculate user sentiment and count (simplified for now - based on majority of messages)
    user_sentiments = {}
    user_messages = {}
    for item in data_list:
        user = item.get('用戶')
        label = item.get('情感標籤')
        if user:
            if user not in user_messages:
                user_messages[user] = {'POSITIVE': 0, 'NEGATIVE': 0, 'OTHER': 0}
            if label == 'POSITIVE':
                user_messages[user]['POSITIVE'] += 1
            elif label == 'NEGATIVE':
                user_messages[user]['NEGATIVE'] += 1
            else:
                 user_messages[user]['OTHER'] += 1

    support_recall_users = 0
    oppose_recall_users = 0

    for user, counts in user_messages.items():
        if counts['POSITIVE'] > counts['NEGATIVE']:
            support_recall_users += 1
        elif counts['NEGATIVE'] > counts['POSITIVE']:
            oppose_recall_users += 1

    unique_users = set(item.get('用戶') for item in data_list if item.get('用戶'))
    user_count = len(unique_users)

    # Statistics based on messages
    sentiment_stats_message_based = {
        "正面留言數": pos_count,
        "負面留言數": neg_count,
        "總留言數": len(data_list)
    }

    # Statistics based on users
    sentiment_stats_user_based = {
         "支持罷免用戶數": support_recall_users,
         "反對罷免用戶數": oppose_recall_users,
         "總參與討論用戶數": user_count
    }


    # Emotion distribution
    keyword_counter = Counter(emotion_keywords)
    emotion_stats = [{'emotion': kw, 'count': count} for kw, count in keyword_counter.most_common(10)]

    # Top words analysis
    stopwords = {'的', '了', '是', '我', '也', '和', '就', '都', '不', '自己', '這種', '就是', '可以', '會', '覺得', '沒有', '這個', '什麼', '一個', '那種', '如果', '表示', '因為', '所以', '可是', '但是', '還有', '還是', '已經', '一定', '比較', '非常', '這樣', '那樣', '如何', '為什麼', '而且', '再', '更', '最', '很', '大', '小', '多', '少', '上', '下', '前', '後', '左', '右', '內', '外', '這裡', '那裡', '哪裡', '大家', '你們', '他們', '我們', '是否', '是否', '不能', '不用', '必須', '不用說', '不管', '不然', '或者', '以及', '以及', '除非', '雖然', '但是', '然而', '因此', '於是', '既然', '就', '以便', '以免', '免得', '何況', '反而', '況且', '再說', '等等', '等等', '之類', '之類的', '等等等'} # Expanded stopwords list
    content_words = jieba.lcut(all_content_text)
    title_words = jieba.lcut(all_title_text)

    filtered_content_words = [w for w in content_words if w.strip() and w not in stopwords and len(w) > 1]
    filtered_title_words = [w for w in title_words if w.strip() and w not in stopwords and len(w) > 1]

    word_counter = Counter(filtered_content_words + filtered_title_words)
    top_words = [{'word': word, 'count': count} for word, count in word_counter.most_common(50)]

    return {
        "情感分析_留言": sentiment_stats_message_based,
        "情感分析_用戶": sentiment_stats_user_based,
        "情緒分析": emotion_stats,
        "top_words": top_words,
        "last_analysis_updated": datetime.now()
    }

# Main function to import and analyze data
def auto_import_and_analyze_main():
    print("Starting auto import and analysis...")

    # 1. Import/Update basic legislator info and recall data into legislators collection
    try:
        with open(LEGISLATOR_INFO_PATH, 'r', encoding='utf-8') as f:
            legislator_info_list = json.load(f)

        with open(RECALL_DATA_PATH, 'r', encoding='utf-8') as f:
            recall_list = json.load(f)

        recall_dict = {item.get('姓名'): item for item in recall_list if item.get('姓名')}

        for legislator_info in legislator_info_list:
            name = legislator_info.get('name')
            if not name:
                print(f"Skipping legislator with no name: {legislator_info.get('person_url')}")
                continue

            # Use name as the ID
            legislator_info['id'] = name

            # Merge recall data if available
            recall_data = recall_dict.get(name, {})
            if recall_data:
                 legislator_info['recall_data'] = recall_data

            # Use name as the query key for updating/inserting
            update_document = {"$set": legislator_info}
            legislators_col.update_one({'name': name}, update_document, upsert=True)
            print(f"Imported/Updated basic info for {name}")

    except FileNotFoundError as e:
        print(f"Error loading initial data files: {e}")
        # Continue analysis step even if initial files are missing, if Crawler_data exists
    except Exception as e:
        print(f"Error during initial data import/update: {e}")
        # Continue analysis step


    # 2. Analyze Crawler_data and update analysis results in legislators collection
    print("Starting analysis and updating legislators collection...")
    # Get all legislator names from the newly updated legislators collection
    legislator_names_in_db = [doc.get('name') for doc in legislators_col.find({}, {'name': 1}) if doc.get('name')]

    if not legislator_names_in_db:
        print("No legislators found in the database to analyze. Please ensure initial data import ran correctly.")
        return {"status": "failed", "message": "No legislators found for analysis"}

    analyzed_count = 0
    for name in legislator_names_in_db:
        print(f"Analyzing data for {name}...")
        # Get all raw data for this legislator from Crawler_data
        raw_data = get_legislator_data(name)

        if raw_data:
            # Perform analysis
            analysis_results = analyze_sentiment_emotion_topwords(raw_data)

            # Update the legislator document with analysis results
            update_legislator_analysis(name, analysis_results)
            print(f"Updated analysis for {name}")
            analyzed_count += 1
        else:
            print(f"No raw data found in Crawler_data for {name}. Skipping analysis.")

    print(f"Finished auto import and analysis. Analyzed {analyzed_count} legislators.")
    return {"status": "success", "analyzed_count": analyzed_count}

# Example usage (can be called from a scheduled task or another script)
# if __name__ == '__main__':
#     auto_import_and_analyze_main() 