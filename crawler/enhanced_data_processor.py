#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
增強數據處理器 - 階段6實現
功能：
1. 合併Gemini分析結果到final_data
2. 增量更新MongoDB (crawler_data + legislators)
3. 改進的詞頻統計和時間序列分析
4. 智能停用詞過濾和詞性分析
"""

import os
import json
import sys
import logging
import traceback
from datetime import datetime, timedelta
from collections import Counter, defaultdict
from typing import List, Dict, Any, Tuple
import jieba
import jieba.posseg as pseg
from pymongo import MongoClient

# 設置日誌
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# 路徑設置
current_dir = os.path.dirname(os.path.abspath(__file__))
project_root = os.path.dirname(current_dir)
data_dir = os.path.join(project_root, 'data')
processed_dir = os.path.join(current_dir, 'processed')
temp_dir = os.path.join(current_dir, '..', 'temp')

class EnhancedDataProcessor:
    """增強的數據處理器 - 支援 Atlas 和本地環境"""
    
    def __init__(self, mongodb_uri=None, database_name=None):
        """初始化數據處理器"""
        # 優先使用 Atlas 環境變數
        self.mongodb_uri = (mongodb_uri or 
                           os.getenv('MONGODB_ATLAS_URI') or 
                           os.getenv('MONGODB_URI') or 
                           'mongodb://localhost:27017/')
        self.database_name = (database_name or 
                             os.getenv('MONGODB_ATLAS_DBNAME') or 
                             os.getenv('MONGODB_DBNAME') or 
                             'legislator_recall')
        
        try:
            self.mongo_client = MongoClient(self.mongodb_uri)
            self.db = self.mongo_client[self.database_name]
            
            # 測試連接
            self.mongo_client.admin.command('ping')
            
            if self.mongodb_uri.startswith('mongodb+srv://'):
                print(f"✅ MongoDB Atlas 連接成功: {self.database_name}")
            else:
                print(f"✅ MongoDB 連接成功: {self.database_name}")
                
        except Exception as e:
            print(f"❌ MongoDB 連接失敗: {e}")
            self.mongo_client = None
            self.db = None
        
        # 加載配置文件
        self._load_configurations()
        
        # 初始化jieba
        self._initialize_jieba()
    
    def _load_configurations(self):
        """加載停用詞和用戶詞典"""
        try:
            # 加載停用詞
            stopwords_file = os.path.join(data_dir, 'stopwords.txt')
            self.stopwords = set()
            if os.path.exists(stopwords_file):
                with open(stopwords_file, 'r', encoding='utf-8') as f:
                    self.stopwords = set(line.strip() for line in f if line.strip() and not line.startswith('#'))
                self.logger.info(f"✅ 加載停用詞: {len(self.stopwords)} 個")
            
            # 加載立委信息
            legislator_info_file = os.path.join(data_dir, 'now_legislator_info.json')
            self.legislator_info = {}
            if os.path.exists(legislator_info_file):
                with open(legislator_info_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    self.legislator_info = {item['name']: item for item in data}
                self.logger.info(f"✅ 加載立委信息: {len(self.legislator_info)} 位")
                
        except Exception as e:
            self.logger.error(f"❌ 加載配置文件失敗: {e}")
            self.stopwords = set()
            self.legislator_info = {}
    
    def _initialize_jieba(self):
        """初始化jieba分詞器"""
        try:
            # 加載用戶詞典
            user_dict_file = os.path.join(data_dir, 'user_dict.txt')
            if os.path.exists(user_dict_file):
                jieba.load_userdict(user_dict_file)
                self.logger.info("✅ jieba用戶詞典加載完成")
            
            # 添加立委姓名到停用詞
            for name in self.legislator_info.keys():
                self.stopwords.add(name)
                
        except Exception as e:
            self.logger.error(f"❌ 初始化jieba失敗: {e}")
    
    def merge_and_update_all(self, legislators: List[str]) -> Dict:
        """合併所有立委的分析結果並更新數據庫"""
        results = {
            'success': True,
            'processed_legislators': [],
            'failed_legislators': [],
            'total_users_processed': 0,
            'total_comments_processed': 0
        }
        
        for legislator in legislators:
            try:
                self.logger.info(f"🔄 處理立委: {legislator}")
                
                # 步驟1: 合併臨時結果到final_data
                merge_result = self._merge_temp_results(legislator)
                if not merge_result['success']:
                    results['failed_legislators'].append(legislator)
                    continue
                
                # 步驟2: 增量更新MongoDB
                update_result = self._incremental_update_mongodb(legislator)
                if not update_result['success']:
                    results['failed_legislators'].append(legislator)
                    continue
                
                # 統計結果
                results['processed_legislators'].append(legislator)
                results['total_users_processed'] += merge_result.get('users_count', 0)
                results['total_comments_processed'] += merge_result.get('comments_count', 0)
                
                self.logger.info(f"✅ {legislator} 處理完成")
                
            except Exception as e:
                self.logger.error(f"❌ 處理 {legislator} 失敗: {e}")
                results['failed_legislators'].append(legislator)
                results['success'] = False
        
        # 最終統計
        self.logger.info(f"📊 階段6完成統計:")
        self.logger.info(f"   ✅ 成功: {len(results['processed_legislators'])} 位立委")
        self.logger.info(f"   ❌ 失敗: {len(results['failed_legislators'])} 位立委")
        self.logger.info(f"   👥 處理用戶: {results['total_users_processed']} 位")
        self.logger.info(f"   💬 處理留言: {results['total_comments_processed']} 條")
        
        return results
    
    def _merge_temp_results(self, legislator: str) -> Dict:
        """合併臨時結果到final_data"""
        try:
            # 檢查臨時文件
            temp_legislator_dir = os.path.join(temp_dir, legislator)
            if not os.path.exists(temp_legislator_dir):
                self.logger.warning(f"⚠️ {legislator} 沒有臨時文件，跳過合併")
                return {'success': True, 'users_count': 0, 'comments_count': 0}
            
            # 使用現有的merge_temp_results函數
            from .gemini_emo_user import merge_temp_results
            merge_temp_results(legislator)
            
            # 統計合併結果
            final_data_file = os.path.join(processed_dir, 'final_data', f'{legislator}_使用者分析.json')
            users_count = 0
            comments_count = 0
            
            if os.path.exists(final_data_file):
                with open(final_data_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    users_count = len(data)
                    comments_count = sum(len(user_data.get('comments', [])) for user_data in data.values())
            
            self.logger.info(f"📋 {legislator} 合併完成: {users_count} 位用戶, {comments_count} 條留言")
            return {
                'success': True,
                'users_count': users_count,
                'comments_count': comments_count
            }
            
        except Exception as e:
            self.logger.error(f"❌ 合併 {legislator} 臨時結果失敗: {e}")
            return {'success': False, 'error': str(e)}
    
    def _incremental_update_mongodb(self, legislator: str) -> Dict:
        """增量更新MongoDB數據"""
        try:
            # 讀取final_data
            final_data_file = os.path.join(processed_dir, 'final_data', f'{legislator}_使用者分析.json')
            if not os.path.exists(final_data_file):
                self.logger.warning(f"⚠️ {legislator} final_data文件不存在")
                return {'success': True}
            
            with open(final_data_file, 'r', encoding='utf-8') as f:
                final_data = json.load(f)
            
            # 更新crawler_data集合
            crawler_result = self._update_crawler_data(legislator, final_data)
            
            # 更新legislators集合
            legislators_result = self._update_legislators_collection(legislator, final_data)
            
            return {
                'success': crawler_result['success'] and legislators_result['success'],
                'crawler_updated': crawler_result.get('updated_count', 0),
                'legislators_updated': legislators_result.get('success', False)
            }
            
        except Exception as e:
            self.logger.error(f"❌ 增量更新 {legislator} MongoDB失敗: {e}")
            return {'success': False, 'error': str(e)}

    def _update_crawler_data(self, legislator: str, final_data: Dict) -> Dict:
        """更新crawler_data集合 - 增量更新策略"""
        try:
            collection = self.db['crawler_data']
            updated_count = 0
            new_count = 0

            # 獲取現有用戶列表，用於增量判斷
            existing_users = set()
            for doc in collection.find({'name': legislator}, {'user_name': 1}):
                existing_users.add(doc.get('user_name', ''))

            self.logger.info(f"📊 {legislator} 現有用戶: {len(existing_users)} 位")

            # 批量處理用戶數據
            batch_operations = []

            for user_name, user_data in final_data.items():
                is_new_user = user_name not in existing_users
                comments = user_data.get('comments', [])

                # 為每個評論創建文檔
                for comment in comments:
                    doc = {
                        'name': legislator,
                        'user_name': user_name,
                        '情感標籤': comment.get('情感標籤', 'NEUTRAL'),
                        '情緒': comment.get('情緒', 'neutral'),
                        '標題': comment.get('標題', ''),
                        '留言內容': comment.get('留言內容', ''),
                        '日期': comment.get('日期', ''),
                        'source': comment.get('source', ''),
                        'stance': user_data.get('stance', ''),
                        'last_updated': datetime.now(),
                        'data_source': 'enhanced_gemini_analysis'
                    }

                    # 檢查重複的查詢條件
                    query = {
                        'name': legislator,
                        'user_name': user_name,
                        '留言內容': doc['留言內容'],
                        'source': doc['source']
                    }

                    # 如果是新用戶或者是增量更新，直接插入/更新
                    if is_new_user:
                        batch_operations.append({
                            'updateOne': {
                                'filter': query,
                                'update': {'$set': doc},
                                'upsert': True
                            }
                        })
                        new_count += 1
                    else:
                        # 舊用戶：檢查是否有新留言
                        existing_comment = collection.find_one(query)
                        if not existing_comment:
                            batch_operations.append({
                                'updateOne': {
                                    'filter': query,
                                    'update': {'$set': doc},
                                    'upsert': True
                                }
                            })
                            updated_count += 1

            # 執行批量操作
            if batch_operations:
                # 分批執行，避免單次操作過大
                batch_size = 1000
                for i in range(0, len(batch_operations), batch_size):
                    batch = batch_operations[i:i + batch_size]
                    collection.bulk_write(batch)
                    self.logger.info(f"📝 {legislator} 批量更新進度: {min(i + batch_size, len(batch_operations))}/{len(batch_operations)}")

            self.logger.info(f"✅ {legislator} crawler_data更新完成: 新增 {new_count}, 更新 {updated_count}")
            return {
                'success': True,
                'updated_count': updated_count + new_count,
                'new_users': new_count,
                'updated_users': updated_count
            }

        except Exception as e:
            self.logger.error(f"❌ 更新 {legislator} crawler_data失敗: {e}")
            return {'success': False, 'error': str(e)}

    def _update_legislators_collection(self, legislator: str, final_data: Dict) -> Dict:
        """更新legislators集合 - 包含改進的詞頻統計和時間序列分析"""
        try:
            collection = self.db['legislators']

            # 統計基本數據
            total_users = len(final_data)
            total_comments = sum(len(user_data.get('comments', [])) for user_data in final_data.values())

            # 情感情緒統計
            sentiment_stats = {'POSITIVE': 0, 'NEGATIVE': 0, 'NEUTRAL': 0}
            emotion_stats = defaultdict(int)

            # 時間序列數據
            time_series_data = defaultdict(lambda: {
                'sentiment': {'POSITIVE': 0, 'NEGATIVE': 0, 'NEUTRAL': 0},
                'emotion': defaultdict(int),
                'comments': 0,
                'users': set()
            })

            # 詞頻統計
            word_counter = Counter()

            # 處理每個用戶的數據
            for user_name, user_data in final_data.items():
                comments = user_data.get('comments', [])

                for comment in comments:
                    # 情感統計
                    sentiment = comment.get('情感標籤', 'NEUTRAL')
                    if sentiment in sentiment_stats:
                        sentiment_stats[sentiment] += 1

                    # 情緒統計
                    emotion = comment.get('情緒', 'neutral')
                    emotion_stats[emotion] += 1

                    # 時間序列統計
                    date_str = comment.get('日期', '')
                    if date_str:
                        try:
                            date_obj = datetime.strptime(date_str, '%Y-%m-%d')
                            date_key = date_obj.strftime('%Y-%m-%d')

                            time_series_data[date_key]['sentiment'][sentiment] += 1
                            time_series_data[date_key]['emotion'][emotion] += 1
                            time_series_data[date_key]['comments'] += 1
                            time_series_data[date_key]['users'].add(user_name)
                        except:
                            pass

                    # 詞頻統計 - 使用改進的分詞
                    content = comment.get('留言內容', '')
                    if content:
                        keywords = self._extract_enhanced_keywords(content)
                        word_counter.update(keywords)

            # 生成詞雲數據
            wordcloud_data = [
                {"text": word, "weight": count}
                for word, count in word_counter.most_common(50)
                if count > 1
            ]

            # 計算時間範圍統計
            time_periods = self._calculate_time_periods(time_series_data)

            # 準備更新文檔
            update_doc = {
                'name': legislator,
                '情感分析': {
                    '反對罷免人數': sentiment_stats['POSITIVE'],
                    '支持罷免人數': sentiment_stats['NEGATIVE'],
                    '中性人數': sentiment_stats['NEUTRAL']
                },
                '情緒分析': dict(emotion_stats),
                'word_cloud': wordcloud_data,
                '用戶數': total_users,
                '留言數': total_comments,
                'time_periods': time_periods,
                '最後更新時間': datetime.now(),
                'data_source': 'enhanced_processor_v2'
            }

            # 更新數據庫
            result = collection.update_one(
                {'name': legislator},
                {'$set': update_doc},
                upsert=True
            )

            self.logger.info(f"✅ {legislator} legislators集合更新完成")
            self.logger.info(f"   👥 用戶: {total_users}, 💬 留言: {total_comments}")
            self.logger.info(f"   📊 情感: +{sentiment_stats['POSITIVE']} -{sentiment_stats['NEGATIVE']} ={sentiment_stats['NEUTRAL']}")
            self.logger.info(f"   🏷️ 詞雲: {len(wordcloud_data)} 個關鍵詞")

            return {'success': True, 'updated': result.modified_count > 0 or result.upserted_id is not None}

        except Exception as e:
            self.logger.error(f"❌ 更新 {legislator} legislators集合失敗: {e}")
            return {'success': False, 'error': str(e)}

    def _extract_enhanced_keywords(self, text: str, max_words: int = 100) -> List[str]:
        """改進的關鍵詞提取 - 使用詞性標註和智能過濾"""
        if not text or len(text.strip()) < 3:
            return []

        try:
            # 清理文本
            text = text.strip()

            # 使用詞性標註分詞
            words = pseg.cut(text)

            # 有效詞性列表 - 只保留有意義的詞性
            valid_pos = {
                'n', 'nr', 'ns', 'nt', 'nz',  # 名詞類
                'v', 'vd', 'vn',               # 動詞類
                'a', 'ad', 'an',               # 形容詞類
                'i',                           # 成語
                'l'                            # 習用語
            }

            # 過濾和統計
            filtered_words = []
            for word, pos in words:
                word = word.strip()

                # 多重過濾條件
                if (len(word) >= 2 and len(word) <= 8 and  # 長度合理
                    pos in valid_pos and                   # 詞性有效
                    word not in self.stopwords and         # 不在停用詞中
                    not word.isdigit() and                 # 不是純數字
                    not self._is_meaningless_word(word)):  # 不是無意義詞
                    filtered_words.append(word)

            return filtered_words[:max_words]

        except Exception as e:
            self.logger.warning(f"⚠️ 關鍵詞提取失敗: {e}")
            return []

    def _is_meaningless_word(self, word: str) -> bool:
        """判斷是否為無意義詞"""
        # 標點符號和特殊字符
        if all(c in '，。！？；：""''（）【】〈〉《》「」『』…—' for c in word):
            return True

        # 單字母或數字組合
        if len(word) == 1 or word.isalnum():
            return True

        # 常見無意義詞
        meaningless_patterns = {
            '哈哈', '呵呵', '嗯嗯', '喔喔', '啊啊', '唉唉',
            '真的', '就是', '這樣', '那樣', '什麼', '怎麼',
            '可能', '應該', '或許', '大概', '感覺', '覺得'
        }

        return word in meaningless_patterns

    def _calculate_time_periods(self, time_series_data: Dict) -> Dict:
        """計算不同時間範圍的統計數據"""
        now = datetime.now()
        periods = {
            '1w': now - timedelta(weeks=1),
            '2w': now - timedelta(weeks=2),
            '1m': now - timedelta(days=30),
            '3m': now - timedelta(days=90),
            '6m': now - timedelta(days=180),
            '1y': now - timedelta(days=365)
        }

        result = {}

        for period_name, start_date in periods.items():
            period_stats = {
                'sentiment': {'POSITIVE': 0, 'NEGATIVE': 0, 'NEUTRAL': 0},
                'emotion': defaultdict(int),
                'comments': 0,
                'users': set()
            }

            # 統計該時間範圍內的數據
            for date_str, day_data in time_series_data.items():
                try:
                    date_obj = datetime.strptime(date_str, '%Y-%m-%d')
                    if date_obj >= start_date:
                        # 累加統計
                        for sentiment, count in day_data['sentiment'].items():
                            period_stats['sentiment'][sentiment] += count

                        for emotion, count in day_data['emotion'].items():
                            period_stats['emotion'][emotion] += count

                        period_stats['comments'] += day_data['comments']
                        period_stats['users'].update(day_data['users'])

                except:
                    continue

            # 轉換用戶集合為數量
            period_stats['users'] = len(period_stats['users'])
            period_stats['emotion'] = dict(period_stats['emotion'])

            result[period_name] = period_stats

        return result

    def __del__(self):
        """清理資源"""
        if hasattr(self, 'mongo_client'):
            self.mongo_client.close()
