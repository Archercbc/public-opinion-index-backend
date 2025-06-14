#!/usr/bin/env python3
"""
MongoDB 資料清理與統計腳本

功能：
1. 清理 Crawler_data 中日期不合理的資料（未來日期）
2. 為每位立委生成每月情感統計數據和文字雲
3. 將統計結果直接更新到 legislators 集合中

用法：
python clean_and_analyze_data.py
"""

import os
import sys
import json
import datetime
import re
from collections import Counter, defaultdict
import jieba
import jieba.posseg as pseg
import numpy as np
from pymongo import MongoClient
from dotenv import load_dotenv
import logging

# 停用詞緩存
_stopwords_cache = None
_jieba_initialized = False

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler('data_cleaner.log', encoding='utf-8')  # 只使用文件處理器，指定utf-8編碼
    ]
)
logger = logging.getLogger('data_cleaner')

# 添加控制台處理器，防止編碼錯誤
console_handler = logging.StreamHandler(sys.stdout)  # 使用stdout以避免編碼問題
console_handler.setLevel(logging.INFO)
console_handler.setFormatter(logging.Formatter('%(asctime)s [%(levelname)s] %(message)s'))
logger.addHandler(console_handler)

# 載入環境變數
load_dotenv()

# MongoDB 連接
try:
    MONGODB_URI = os.environ.get('MONGODB_URI')
    MONGODB_URI = 'mongodb://localhost:27017/legislator_recall'
    MONGODB_DBNAME = os.environ.get('MONGODB_DBNAME')
    
    if not MONGODB_URI or not MONGODB_DBNAME:
        raise ValueError("MongoDB 連接資訊未設置")
    
    client = MongoClient(MONGODB_URI)
    db = client[MONGODB_DBNAME]
    crawler_col = db['Crawler_data']
    legislators_col = db['legislators']
    
    logger.info("成功連接到 MongoDB")
except Exception as e:
    logger.error(f"MongoDB 連接失敗: {e}")
    sys.exit(1)

def safe_log_info(message):
    """安全的日誌記錄函數，處理可能的編碼問題"""
    try:
        logger.info(message)
    except UnicodeEncodeError:
        # 嘗試使用替代字符處理
        try:
            # 對於無法編碼的字符使用替代符號
            simplified_message = ''
            for char in message:
                try:
                    # 嘗試將字符編碼為CP950
                    char.encode('cp950')
                    simplified_message += char
                except UnicodeEncodeError:
                    simplified_message += '?'  # 替換為問號
            logger.info(simplified_message)
        except Exception as e:
            # 最後的後備方案
            logger.info(f"[日誌記錄失敗，原始訊息包含無法顯示的字符] - {str(e)}")

def initialize_jieba():
    """初始化jieba，只執行一次"""
    global _jieba_initialized
    if _jieba_initialized:
        return

    try:
        # 載入自定義詞典
        user_dict_file = os.path.join(os.path.dirname(__file__), 'data', 'user_dict.txt')
        if os.path.exists(user_dict_file):
            jieba.load_userdict(user_dict_file)
            logger.info(f"已載入自定義詞典: {user_dict_file}")
        else:
            logger.warning(f"自定義詞典未找到: {user_dict_file}")

        # 設置jieba為精確模式
        try:
            import platform
            if platform.system() != 'Windows':
                jieba.enable_parallel(4)  # 只在非Windows系統啟用並行
                logger.info("已啟用jieba並行模式")
        except Exception as e:
            logger.warning(f"Jieba並行模式啟用失敗: {e}")
    except Exception as e:
        logger.error(f"Jieba初始化失敗: {e}")

    _jieba_initialized = True
    logger.info("Jieba 初始化完成")

def load_stopwords():
    """載入停用詞文件，使用緩存提升效率"""
    global _stopwords_cache
    if _stopwords_cache is not None:
        return _stopwords_cache

    stopwords_file = os.path.join(os.path.dirname(__file__), 'data', 'stopwords.txt')
    stopwords = set()

    try:
        with open(stopwords_file, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#'):  # 忽略空行和註釋
                    stopwords.add(line)
    except FileNotFoundError:
        logger.warning(f"停用詞文件未找到: {stopwords_file}")
        # 使用基本停用詞作為後備
        stopwords = {'的', '了', '是', '我', '也', '和', '就', '都', '不', '在', '會', '要', '很'}
    except Exception as e:
        logger.error(f"載入停用詞失敗: {e}")
        stopwords = set()

    _stopwords_cache = stopwords
    return stopwords

def clean_future_dates(cutoff_date=None):
    """
    清理 Crawler_data 中日期不合理的資料（未來日期）
    
    參數:
        cutoff_date: 截止日期，預設為當天
    """
    if cutoff_date is None:
        cutoff_date = datetime.datetime.now().date()
    elif isinstance(cutoff_date, str):
        cutoff_date = datetime.datetime.strptime(cutoff_date, "%Y-%m-%d").date()
    elif isinstance(cutoff_date, datetime.datetime):
        cutoff_date = cutoff_date.date()
      # 尋找日期欄位中包含不合理日期的文檔
    date_fields = ['日期']
    deleted_count = 0
    processed_count = 0
    
    safe_log_info(f"開始清理 {cutoff_date} 之後的未來日期資料")
    
    # 使用正則表達式尋找日期
    date_pattern = re.compile(r'(\d{4})[/-]?(\d{1,2})[/-]?(\d{1,2})')
    # 查詢所有可能含有日期的文檔
    query = {'日期': {'$exists': True}}  # 存在日期欄位
    safe_log_info(f"查詢包含日期欄位的文檔: {query}")
    try:
        # 使用批次處理以減少內存使用
        batch_size = 1000
        cursor = crawler_col.find(query).batch_size(batch_size)
        total_docs = crawler_col.count_documents(query)
        
        safe_log_info(f"找到 {total_docs} 筆可能包含日期的資料")
        
        for doc in cursor:
            processed_count += 1
            if processed_count % 1000 == 0:
                safe_log_info(f"已處理 {processed_count}/{total_docs} 筆資料")
            
            # 檢查日期欄位
            for field in date_fields:
                if field in doc and doc[field] is not None:  # 確保日期不是None
                    date_val = doc[field]
                    doc_date = None
                    is_future_date = False
                    
                    # 檢查日期是否已經是 datetime 物件
                    if isinstance(date_val, datetime.datetime):
                        doc_date = date_val.date()
                        is_future_date = doc_date > cutoff_date
                    elif isinstance(date_val, datetime.date):
                        doc_date = date_val
                        is_future_date = doc_date > cutoff_date
                    else:
                        # 處理字串日期，先轉換為字串
                        date_str = str(date_val)
                        
                        # 嘗試使用多種日期格式解析
                        date_formats = ["%Y-%m-%d", "%Y/%m/%d", "%Y年%m月%d日", "%Y-%m-%dT%H:%M:%S.000+00:00"]
                        for fmt in date_formats:
                            try:
                                doc_date = datetime.datetime.strptime(date_str, fmt).date()
                                is_future_date = doc_date > cutoff_date
                                break
                            except ValueError:
                                continue
                        
                        # 如果標準格式都失敗，嘗試使用正則表達式
                        if not doc_date:
                            match = date_pattern.search(date_str)
                            if match:
                                year, month, day = map(int, match.groups())
                                  # 確保月份和日期在合理範圍內
                                if month > 12 or day > 31:
                                    logger.warning(f"刪除不合理日期資料: {date_str}, ID: {doc['_id']}")
                                    crawler_col.delete_one({'_id': doc['_id']})
                                    deleted_count += 1
                                    continue
                                
                                try:
                                    doc_date = datetime.date(year, month, day)
                                    is_future_date = doc_date > cutoff_date
                                except ValueError:
                                    # 不合法的日期格式
                                    logger.warning(f"刪除不合法日期格式資料: {date_str}, ID: {doc['_id']}")
                                    crawler_col.delete_one({'_id': doc['_id']})
                                    deleted_count += 1
                                    continue
                    
                    # 檢查是否為未來日期
                    if doc_date and is_future_date:
                        logger.warning(f"刪除未來日期資料: {doc_date}, ID: {doc['_id']}")
                        crawler_col.delete_one({'_id': doc['_id']})
                        deleted_count += 1
    except Exception as e:
        logger.error(f"清理日期時出錯: {e}", exc_info=True)
    
    safe_log_info(f"清理完成，共刪除 {deleted_count} 筆不合理日期資料")
    return deleted_count

def extract_meaningful_keywords(text_content, min_count=2):
    """
    優化的關鍵字提取函數，使用jieba + 詞性標註 + 外部停用詞
    從legislator.py中移植過來的函數，保持一致的文字雲生成邏輯
    """
    if not text_content:
        return []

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

def generate_word_frequency(text_list, max_words=100):
    """生成文字頻率統計，返回高頻詞彙列表 - 調用extract_meaningful_keywords以保持一致性"""
    if not text_list:
        return []
    
    # 合併所有文本
    combined_text = " ".join([text for text in text_list if isinstance(text, str) and len(text) > 2])
    
    # 使用統一的關鍵字提取函數
    meaningful_words = extract_meaningful_keywords(combined_text, min_count=1)
    
    # 取前N個詞
    top_words = meaningful_words[:max_words] if len(meaningful_words) > max_words else meaningful_words
    
    # 返回詞頻統計結果 [{"text": "詞語", "weight": 頻率}, ...]
    return [{"text": word, "weight": count} for word, count in top_words]

def analyze_legislator_data():
    """
    為每位立委生成統計數據和文字雲，並儲存到 legislators 集合
    """
    try:        # 獲取所有立委
        legislators = list(legislators_col.find({}, {'name': 1}))
        logger.info(f"開始處理 {len(legislators)} 位立委的資料")
        
        for legislator in legislators:
            name = legislator.get('name')
            if not name:
                logger.warning(f"立委資料中沒有 name 欄位: {legislator}")
                continue
            
            safe_log_info(f"處理立委 {name} 的資料")
            
            # 獲取該立委的所有社交媒體資料數量
            doc_count = crawler_col.count_documents({'name': name})
            safe_log_info(f"立委 {name} 共有 {doc_count} 筆社交媒體資料")
              # 檢查是否可以增量更新
            existing_data = legislators_col.find_one({'name': name})
            last_updated = None
            if existing_data and 'stats_updated_at' in existing_data:
                last_updated = existing_data.get('stats_updated_at')
                safe_log_info(f"立委 {name} 上次更新時間: {last_updated}")
            
            # 用於存儲統計資料的變數
            monthly_stats = {}
            
            # 如果有現有的月度統計資料，先加載它們
            if existing_data and 'monthly_stats' in existing_data:
                monthly_stats = existing_data['monthly_stats']
                safe_log_info(f"已加載立委 {name} 的現有統計資料，共 {len(monthly_stats)} 個月")
              # 構建查詢條件
            query = {'name': name}
            if last_updated:
                # 只處理上次更新後的新資料
                query['created_at'] = {'$gt': last_updated}
            
            safe_log_info(f"查詢條件: {query}")
            
            # 分批獲取數據以減少記憶體使用
            batch_size = 500
            total_processed = 0
            cursor = crawler_col.find(query).batch_size(batch_size)
            
            # 用於存儲每月情感統計數據
            monthly_sentiment = defaultdict(lambda: {'支持罷免人數': 0, '反對罷免人數': 0, '總人數': 0})
            
            # 用於收集文本，按月分組
            monthly_texts = defaultdict(list)
            all_texts = []
              # 處理每一筆資料
            for doc in cursor:
                total_processed += 1
                if total_processed % 500 == 0:
                    safe_log_info(f"已處理 {total_processed} 筆 {name} 的資料")
                
                # 嘗試獲取日期
                date_val = doc.get('日期')
                if not date_val:
                    continue
                
                # 嘗試解析日期
                try:
                    # 檢查日期是否已經是 datetime 物件
                    if isinstance(date_val, datetime.datetime):
                        doc_date = date_val.date()
                    elif isinstance(date_val, datetime.date):
                        doc_date = date_val
                    else:
                        # 如果是字串，嘗試多種可能的格式
                        date_str = str(date_val)
                        date_formats = ["%Y-%m-%d", "%Y/%m/%d", "%Y年%m月%d日"]
                        doc_date = None
                        
                        for fmt in date_formats:
                            try:
                                doc_date = datetime.datetime.strptime(date_str, fmt).date()
                                break
                            except ValueError:
                                continue
                        
                        # 如果所有格式都失敗，嘗試使用正則表達式
                        if not doc_date:
                            date_pattern = re.compile(r'(\d{4})[/-]?(\d{1,2})[/-]?(\d{1,2})')
                            match = date_pattern.search(date_str)
                            
                            if match:
                                year, month, day = map(int, match.groups())
                                try:
                                    doc_date = datetime.date(year, month, day)
                                except ValueError:
                                    logger.warning(f"不合法的日期: {year}-{month}-{day}, 文檔ID: {doc.get('_id')}")
                                    continue
                            else:
                                continue
                    
                    # 生成月份鍵 (YYYY-MM)
                    month_key = f"{doc_date.year}-{doc_date.month:02d}"
                      # 計算情感統計
                    sentiment = doc.get('情感標籤', '')
                    if isinstance(sentiment, str):
                        sentiment = sentiment.lower()
                    
                    monthly_sentiment[month_key]['總人數'] += 1
                    
                    if sentiment in ['negative']:  # 支持罷免
                        monthly_sentiment[month_key]['支持罷免人數'] += 1
                    elif sentiment in ['positive']:  # 反對罷免
                        monthly_sentiment[month_key]['反對罷免人數'] += 1
                      # 收集文本用於文字雲
                    text_fields = ['留言內容', '標題']  # 增加標題欄位以與legislator.py保持一致
                    for field in text_fields:
                        if field in doc and doc[field]:
                            text = doc[field]
                            if isinstance(text, str) and len(text) > 2:  # 過濾太短的文本
                                all_texts.append(text)
                                monthly_texts[month_key].append(text)
                    
                except Exception as e:                    
                    logger.warning(f"處理文檔時出錯: {e}, doc_id: {doc.get('_id')}")
                    continue
            
            safe_log_info(f"完成處理立委 {name} 的資料，總共處理了 {total_processed} 筆")
            
            # 如果沒有處理新數據，則跳過更新
            if total_processed == 0 and existing_data:
                safe_log_info(f"立委 {name} 沒有新資料，跳過更新")
                continue
              # 生成整體文字雲
            word_cloud = generate_word_frequency(all_texts, max_words=20)
            safe_log_info(f"已生成立委 {name} 的文字雲，共 {len(word_cloud)} 個詞")
            
            
            # 更新立委資料
            update_data = {
                '月份情感統計': dict(monthly_sentiment),
                '文字雲': word_cloud,
                'stats_updated_at': datetime.datetime.now()
            }
            
            # 更新到資料庫
            try:
                result = legislators_col.update_one(
                    {'name': name},
                    {'$set': update_data},
                    upsert=True
                )                
                if result.matched_count > 0:
                    safe_log_info(f"已更新立委 {name} 的統計資料")
                else:
                    safe_log_info(f"已新增立委 {name} 的統計資料")
                
            except Exception as e:
                logger.error(f"更新立委 {name} 的統計資料時出錯: {e}")
            
        logger.info("所有立委資料統計完成")
    except Exception as e:
        logger.error(f"處理立委統計資料時出錯: {e}", exc_info=True)
        raise

def main():
    """主函數"""
    try:
        # 初始化 jieba
        initialize_jieba()
        
        # 獲取當前日期
        today = datetime.datetime.now().date()
        safe_log_info(f"開始執行主函數，當前日期: {today}")
        
        # 1. 清理未來日期資料
        safe_log_info("開始清理未來日期資料...")
        deleted_count = clean_future_dates(today)
        safe_log_info(f"清理完成，共刪除 {deleted_count} 筆資料")
        
        # 2. 為每位立委生成統計數據
        safe_log_info("開始生成立委統計資料...")
        analyze_legislator_data()
        
        safe_log_info("資料清理與統計完成")
        
    except Exception as e:
        logger.error(f"執行過程中發生錯誤: {e}", exc_info=True)
        sys.exit(1)

if __name__ == "__main__":
    main()
