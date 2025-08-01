#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
本地MongoDB更新器 - 優化版
實現本地優先更新，然後比對差異部分更新到Atlas
加入優化功能：使用現有停用詞文件、結合停用詞和詞性判斷、保持留言內容完整性
"""

import os
import json
import sys
import traceback
import re
import jieba
import jieba.posseg as pseg
from datetime import datetime, timedelta
from collections import defaultdict, Counter
from pymongo import MongoClient
from typing import Dict, List, Any, Optional
import logging

# 添加路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)

# 設置日誌
logger = logging.getLogger(__name__)

class LocalMongoUpdater:
    """本地MongoDB更新器 - 優化版"""
    
    def __init__(self):
        # 連接到本地MongoDB
        self.local_client = MongoClient('mongodb://localhost:27017')
        self.local_db = self.local_client['legislator_recall']
        self.local_crawler_data = self.local_db.crawler_data
        self.local_legislators = self.local_db.legislators
        
        # 連接到Atlas MongoDB
        atlas_uri = os.getenv('MONGODB_ATLAS_URI')
        atlas_dbname = os.getenv('MONGODB_ATLAS_DBNAME', 'legislator_recall')
        
        if atlas_uri:
            try:
                # 清理URI，移除可能的空格
                atlas_uri = atlas_uri.strip()
                self.atlas_client = MongoClient(atlas_uri)
                self.atlas_db = self.atlas_client[atlas_dbname]
                self.atlas_crawler_data = self.atlas_db.crawler_data
                self.atlas_legislators = self.atlas_db.legislators
                self.atlas_connected = True
                logger.info("✅ Atlas MongoDB連接成功")
            except Exception as e:
                logger.warning(f"⚠️ Atlas MongoDB連接失敗: {e}")
                self.atlas_connected = False
        else:
            logger.warning("⚠️ 未設置MONGODB_ATLAS_URI，跳過Atlas更新")
            self.atlas_connected = False
        
        logger.info("✅ 本地MongoDB連接成功")
        
        # 初始化優化功能
        self._initialize_optimization()
    
    def _initialize_optimization(self):
        """初始化優化功能"""
        # 載入停用詞
        self.stopwords = self._load_stopwords()
        
        # 載入人名詞典
        self.person_names = self._load_person_names()
        
        # 初始化jieba
        self._initialize_jieba()
        
        logger.info("✅ 優化功能初始化完成")
    
    def _load_stopwords(self) -> set:
        """載入停用詞"""
        stopwords = set()
        
        # 從文件載入停用詞
        stopwords_file = os.path.join(current_dir, "data", "stopwords.txt")
        if os.path.exists(stopwords_file):
            try:
                with open(stopwords_file, 'r', encoding='utf-8') as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith('#'):
                            stopwords.add(line)
                logger.info(f"✅ 從文件載入 {len(stopwords)} 個停用詞")
            except Exception as e:
                logger.warning(f"⚠️ 載入停用詞文件失敗: {e}")
        
        return stopwords
    
    def _load_person_names(self) -> set:
        """載入人名詞典"""
        person_names = set()
        
        # 從user_dict.txt載入人名
        user_dict_file = os.path.join(current_dir, "data", "user_dict.txt")
        if os.path.exists(user_dict_file):
            try:
                with open(user_dict_file, 'r', encoding='utf-8') as f:
                    for line in f:
                        line = line.strip()
                        if line and not line.startswith('#'):
                            # 解析格式: "姓名 詞頻 詞性"
                            parts = line.split()
                            if len(parts) >= 1:
                                name = parts[0]
                                person_names.add(name)
                logger.info(f"✅ 從文件載入 {len(person_names)} 個人名")
            except Exception as e:
                logger.warning(f"⚠️ 載入人名文件失敗: {e}")
        
        return person_names
    
    def _initialize_jieba(self):
        """初始化jieba分詞"""
        # 添加人名到詞典
        for name in self.person_names:
            jieba.add_word(name)
    
    def _should_keep_word(self, word: str, flag: str) -> bool:
        """結合停用詞和詞性判斷是否保留詞彙"""
        # 基本長度檢查
        if len(word) < 2 or len(word) > 8:
            return False
        
        # 停用詞檢查
        if word in self.stopwords:
            return False
        
        # 人名檢查
        if word in self.person_names:
            return False
        
        # 純數字檢查
        if word.isdigit():
            return False
        
        # 純英文檢查（除非是重要縮寫）
        if re.match(r'^[a-zA-Z]+$', word) and len(word) < 3:
            return False
        
        # 詞性檢查 - 只保留有意義的詞性
        meaningful_flags = {
            'n', 'nr', 'ns', 'nt', 'nz',  # 名詞類
            'v', 'vd', 'vn',              # 動詞類
            'a', 'ad', 'an',              # 形容詞類
            'i',                          # 成語
            'l',                          # 習用語
        }
        
        if flag not in meaningful_flags:
            return False
        
        # 特殊字符檢查
        if re.search(r'[^\u4e00-\u9fff\w]', word):
            return False
        
        return True
    
    def _clean_text(self, text: str) -> str:
        """清理文本"""
        # 移除URL
        text = re.sub(r'http[s]?://(?:[a-zA-Z]|[0-9]|[$-_@.&+]|[!*\\(\\),]|(?:%[0-9a-fA-F][0-9a-fA-F]))+', '', text)
        
        # 移除email
        text = re.sub(r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b', '', text)
        
        # 移除特殊符號，但保留中文標點
        text = re.sub(r'[^\u4e00-\u9fff\u3000-\u303f\uff00-\uffef\w\s，。！？；：「」『』（）【】]', ' ', text)
        
        # 移除多餘空白
        text = re.sub(r'\s+', ' ', text)
        
        return text.strip()
    
    def _generate_wordcloud_optimized(self, comments: List[str]) -> List[Dict[str, Any]]:
        """優化生成文字雲"""
        all_text = " ".join(comments)
        
        # 使用jieba進行詞性標註
        words = pseg.cut(all_text)
        word_freq = Counter()
        
        # 統計詞頻，結合停用詞和詞性判斷
        for word, flag in words:
            word = word.strip()
            
            if self._should_keep_word(word, flag):
                word_freq[word] += 1
        
        # 獲取前50個關鍵詞
        top_words = word_freq.most_common(50)
        
        return [
            {
                'text': word,
                'weight': freq
            }
            for word, freq in top_words
        ]
    
    def update_legislator_data(self, legislator_name: str) -> Dict[str, Any]:
        """
        更新單個立委的數據
        
        Args:
            legislator_name: 立委姓名
            
        Returns:
            Dict: 更新結果
        """
        try:
            logger.info(f"🔄 正在更新 {legislator_name} 的數據...")
            
            # 1. 從final_data讀取分析結果
            final_data_file = os.path.join(current_dir, "crawler", "processed", "final_data", f"{legislator_name}_使用者分析.json")
            
            if not os.path.exists(final_data_file):
                return {'success': False, 'error': f'找不到final_data文件: {final_data_file}'}
            
            with open(final_data_file, 'r', encoding='utf-8') as f:
                analysis_data = json.load(f)
            
            # 2. 更新crawler_data
            crawler_result = self._update_crawler_data(legislator_name, analysis_data)
            
            if not crawler_result['success']:
                return crawler_result
            
            # 3. 生成統計數據
            stats_result = self._generate_legislator_stats(legislator_name)
            
            if not stats_result['success']:
                return stats_result
            
            # 4. 更新legislators collection
            legislators_result = self._update_legislators_collection(legislator_name, stats_result['data'])
            
            return {
                'success': True,
                'crawler_updated': crawler_result['processed_count'],
                'stats_generated': True,
                'legislators_updated': True
            }
            
        except Exception as e:
            logger.error(f"❌ 更新 {legislator_name} 時出錯: {e}")
            logger.error(traceback.format_exc())
            return {'success': False, 'error': str(e)}
    
    def _update_crawler_data(self, legislator_name: str, analysis_data: List[Dict]) -> Dict[str, Any]:
        """更新crawler_data collection（保持留言內容完整性）"""
        try:
            processed_count = 0
            
            # 處理分析數據（保持完整性）
            for item in analysis_data:
                if not isinstance(item, dict) or '使用者' not in item:
                    continue
                
                user_name = item['使用者']
                comments = item.get('整合留言內容', [])
                
                # 保持留言內容的完整性，不切開
                if isinstance(comments, str):
                    comments = [comments]
                
                for comment in comments:
                    if not comment:
                        continue
                    
                    # 創建文檔（保持完整性）
                    document = {
                        'name': legislator_name,
                        'user_name': user_name,
                        '留言內容': comment,  # 保持完整
                        '情感標籤': item.get('情感標籤', ''),
                        '情緒': item.get('情緒', ''),
                        '日期': item.get('日期', datetime.now().strftime('%Y-%m-%d')),
                        'source': item.get('source', ''),
                        'platform': item.get('平台', 'fb'),  # 統一為fb
                        'stance': item.get('stance', ''),
                        'last_updated': datetime.now(),
                        'data_source': 'final_data_analysis_optimized'
                    }
                    
                    # 檢查是否已存在
                    existing = self.local_crawler_data.find_one({
                        'name': legislator_name,
                        'user_name': user_name,
                        '留言內容': comment
                    })
                    
                    if existing:
                        # 更新現有記錄
                        self.local_crawler_data.update_one(
                            {'_id': existing['_id']},
                            {'$set': document}
                        )
                    else:
                        # 插入新記錄
                        self.local_crawler_data.insert_one(document)
                    
                    processed_count += 1
            
            return {'success': True, 'processed_count': processed_count}
            
        except Exception as e:
            return {'success': False, 'error': str(e)}
    
    def _generate_legislator_stats(self, legislator_name: str) -> Dict[str, Any]:
        """
        生成立委統計數據
        
        數據處理流程：
        1. 從 crawler_data 讀取原始留言數據
        2. 根據情感標籤分類：NEGATIVE/負面=支持罷免，POSITIVE/正面=反對罷免
        3. 按日期分組統計每日的支持/反對/中性數量
        4. 生成累積和非累積時間序列數據
        5. 生成改進的文字雲、情感統計等
        
        最終輸出格式：
        {
            'name': '立委姓名',
            'recall_support': 支持罷免總數,
            'recall_oppose': 反對罷免總數,
            'wordcloud_data': [{'text': '關鍵詞', 'weight': 權重}],
            'time_series_stats': {
                'recent_7_days': {
                    'description': '最近7天 (累積)',
                    'stats_points': [
                        {
                            'date': '2025-07-23',
                            'sentiment_counts': {
                                'support': 支持罷免累計數,  # NEGATIVE 情感標籤
                                'oppose': 反對罷免累計數   # POSITIVE 情感標籤
                            },
                            'comment_count': 累積總評論數
                        }
                    ],
                    'total_points': 統計點數量,
                    'total_comments': 總評論數
                },
                'recent_7_days_daily': {
                    'description': '最近7天 (每日)',
                    'stats_points': [
                        {
                            'date': '2025-07-23',
                            'sentiment_counts': {
                                'support': 支持罷免當日數,
                                'oppose': 反對罷免當日數
                            },
                            'comment_count': 當日評論數
                        }
                    ],
                    'total_points': 統計點數量,
                    'total_comments': 總評論數
                }
            },
            'emotion_analysis': {'joy': 數, 'sadness': 數, ...},
            'total_stats': {'total_comments': 總數, 'total_users': 用戶數},
            'last_updated': 更新時間,
            'analysis_date': 分析時間
        }
        """
        try:
            # 步驟1: 從crawler_data獲取原始數據
            data = list(self.local_crawler_data.find({'name': legislator_name}))
            
            if not data:
                return {'success': False, 'error': '沒有crawler_data'}
            
            logger.info(f"📊 處理 {len(data)} 筆原始數據")
            
            # 步驟2: 按日期分組統計情感標籤
            date_stats = defaultdict(lambda: {'support': 0, 'oppose': 0, 'neutral': 0, 'total': 0})
            
            missing_date_count = 0
            for record in data:
                # 確保所有記錄都有日期字段
                date = record.get('日期', '')
                if not date:
                    # 如果沒有日期，使用默認日期（今天）
                    date = datetime.now().strftime('%Y-%m-%d')
                    missing_date_count += 1
                
                sentiment = record.get('情感標籤', '').upper()
                if sentiment in ['NEGATIVE', '負面']:
                    date_stats[date]['support'] += 1  # 支持罷免
                elif sentiment in ['POSITIVE', '正面']:
                    date_stats[date]['oppose'] += 1   # 反對罷免
                else:
                    date_stats[date]['neutral'] += 1  # 中性
                date_stats[date]['total'] += 1
            
            if missing_date_count > 0:
                logger.warning(f"⚠️ 發現 {missing_date_count} 條記錄缺少日期字段，已使用默認日期")
            
            logger.info(f"📅 統計了 {len(date_stats)} 個日期")
            
            # 驗證數據完整性
            total_in_date_stats = sum(stats['total'] for stats in date_stats.values())
            logger.info(f"📊 日期統計中的總記錄數: {total_in_date_stats}")
            logger.info(f"📊 原始數據總記錄數: {len(data)}")
            
            if total_in_date_stats != len(data):
                logger.warning(f"⚠️ 數據不匹配！日期統計: {total_in_date_stats}, 原始數據: {len(data)}")
                # 強制修正：將缺失的數據分配到今天
                missing_count = len(data) - total_in_date_stats
                if missing_count > 0:
                    today = datetime.now().strftime('%Y-%m-%d')
                    date_stats[today]['total'] += missing_count
                    logger.info(f"📝 將 {missing_count} 條缺失數據分配到今天: {today}")
            
            # 步驟3: 生成時間序列統計（累積和非累積格式）
            def generate_enhanced_stats(date_stats):
                """
                增強的時間序列統計：提供累積和非累積兩種格式
                
                Args:
                    date_stats: 按日期分組的統計數據
                
                Returns:
                    包含所有時間範圍統計的字典
                """
                # 按日期排序
                sorted_dates = sorted(date_stats.keys())
                
                if not sorted_dates:
                    logger.warning("⚠️ 沒有日期數據")
                    return {}
                
                logger.info(f"📅 開始建立時間序列，共 {len(sorted_dates)} 個日期")
                
                # 建立每日數據（非累積）
                daily_series = []
                for date_str in sorted_dates:
                    stats = date_stats[date_str]
                    daily_series.append({
                        'date': date_str,
                        'support': stats['support'],
                        'oppose': stats['oppose'],
                        'neutral': stats['neutral'],
                        'total': stats['total']
                    })
                
                # 建立累積數據
                cumulative_series = []
                total_support = 0
                total_oppose = 0
                total_neutral = 0
                
                for date_str in sorted_dates:
                    stats = date_stats[date_str]
                    total_support += stats['support']
                    total_oppose += stats['oppose']
                    total_neutral += stats['neutral']
                    
                    cumulative_series.append({
                        'date': date_str,
                        'support': total_support,
                        'oppose': total_oppose,
                        'neutral': total_neutral,
                        'total': total_support + total_oppose + total_neutral
                    })
                
                logger.info(f"📈 時間序列建立完成，總計: 支持={total_support}, 反對={total_oppose}, 中性={total_neutral}")
                
                # 定義時間範圍和對應的點數
                periods_config = {
                    7: {'points': 7, 'interval': 1},      # 7天，7個點，每天一個
                    14: {'points': 7, 'interval': 2},     # 14天，7個點，每2天一個
                    30: {'points': 10, 'interval': 3},    # 30天，10個點，每3天一個
                    90: {'points': 13, 'interval': 7},    # 90天，13個點，每週一個
                    180: {'points': 13, 'interval': 14},  # 180天，13個點，每2週一個
                    365: {'points': 12, 'interval': 30}   # 365天，12個點，每月一個
                }
                
                time_series_stats = {}
                
                for days, config in periods_config.items():
                    points_needed = config['points']
                    interval = config['interval']
                    
                    # 計算最近N天的日期範圍
                    end_date = datetime.now()
                    start_date = end_date - timedelta(days=days-1)  # 包含今天
                    
                    logger.info(f"📊 {days}天統計，日期範圍: {start_date.strftime('%Y-%m-%d')} 到 {end_date.strftime('%Y-%m-%d')}")
                    
                    # 篩選最近N天的數據
                    recent_daily = []
                    recent_cumulative = []
                    
                    # 從每日數據中篩選最近N天
                    for daily_point in daily_series:
                        point_date = datetime.strptime(daily_point['date'], '%Y-%m-%d')
                        if start_date <= point_date <= end_date:
                            recent_daily.append(daily_point)
                    
                    # 從累積數據中篩選最近N天
                    for cumulative_point in cumulative_series:
                        point_date = datetime.strptime(cumulative_point['date'], '%Y-%m-%d')
                        if start_date <= point_date <= end_date:
                            recent_cumulative.append(cumulative_point)
                    
                    logger.info(f"📊 篩選到 {len(recent_daily)} 個每日數據點，{len(recent_cumulative)} 個累積數據點")
                    
                    # 生成累積統計點（用於時間圖）
                    cumulative_stats_points = []
                    
                    # 生成完整的N天數據點，顯示累積過程
                    for i in range(days):
                        current_date = end_date - timedelta(days=days-1-i)
                        date_str = current_date.strftime('%Y-%m-%d')
                        
                        # 查找該日期的累積數據
                        matching_point = None
                        for point in cumulative_series:
                            point_date = datetime.strptime(point['date'], '%Y-%m-%d')
                            if point_date <= current_date:
                                matching_point = point
                        
                        # 如果找到該日期或之前的累積數據，使用它
                        if matching_point:
                            cumulative_stats_points.append({
                                'date': date_str,
                                'sentiment_counts': {
                                    'support': matching_point['support'],
                                    'oppose': matching_point['oppose']
                                },
                                'comment_count': matching_point['total']
                            })
                        else:
                            # 如果沒有數據，使用0
                            cumulative_stats_points.append({
                                'date': date_str,
                                'sentiment_counts': {
                                    'support': 0,
                                    'oppose': 0
                                },
                                'comment_count': 0
                            })
                    
                    # 生成每日統計點（用於圓餅圖，只需要一個總統計）
                    daily_total_support = sum(point['support'] for point in recent_daily)
                    daily_total_oppose = sum(point['oppose'] for point in recent_daily)
                    daily_total_comments = sum(point['total'] for point in recent_daily)
                    
                    # 計算該時間範圍內的總評論數
                    cumulative_total = 0
                    if cumulative_stats_points:
                        try:
                            cumulative_total = cumulative_stats_points[-1]['comment_count']
                        except (IndexError, KeyError):
                            cumulative_total = 0
                    
                    # 累積格式（用於時間圖）
                    time_series_stats[f'recent_{days}_days'] = {
                        'description': f'最近{days}天 (累積)',
                        'stats_points': cumulative_stats_points,
                        'total_points': len(cumulative_stats_points),
                        'total_comments': cumulative_total
                    }
                    
                    # 每日格式（用於圓餅圖，只有一個總統計）
                    time_series_stats[f'recent_{days}_days_daily'] = {
                        'description': f'最近{days}天 (每日)',
                        'stats_points': [{
                            'date': end_date.strftime('%Y-%m-%d'),
                            'sentiment_counts': {
                                'support': daily_total_support,
                                'oppose': daily_total_oppose
                            },
                            'comment_count': daily_total_comments
                        }],
                        'total_points': 1,
                        'total_comments': daily_total_comments
                    }
                
                return time_series_stats
            
            # 使用增強的邏輯生成統計
            time_series_stats = generate_enhanced_stats(date_stats)
            
            logger.info(f"📊 生成 {len(time_series_stats)} 個時間範圍統計")
            
            # 步驟4: 生成總體情感統計
            sentiment_stats = {'support': 0, 'oppose': 0, 'neutral': 0}
            emotion_stats = {}
            
            for record in data:
                sentiment = record.get('情感標籤', '').upper()
                emotion = record.get('情緒', '')
                
                if sentiment in ['NEGATIVE', '負面']:
                    sentiment_stats['support'] += 1
                elif sentiment in ['POSITIVE', '正面']:
                    sentiment_stats['oppose'] += 1
                else:
                    sentiment_stats['neutral'] += 1
                
                if emotion:
                    emotion_stats[emotion] = emotion_stats.get(emotion, 0) + 1
            
            logger.info(f"📈 總體統計: 支持={sentiment_stats['support']}, 反對={sentiment_stats['oppose']}, 中性={sentiment_stats['neutral']}")
            
            # 驗證統計結果
            total_sentiment = sentiment_stats['support'] + sentiment_stats['oppose'] + sentiment_stats['neutral']
            logger.info(f"📊 情感統計總計: {total_sentiment}, 原始數據總計: {len(data)}")
            
            if total_sentiment != len(data):
                logger.warning(f"⚠️ 情感統計與原始數據不匹配！")
                # 重新計算，確保所有數據都被統計
                sentiment_stats = {'support': 0, 'oppose': 0, 'neutral': 0}
                for record in data:
                    sentiment = record.get('情感標籤', '').upper()
                    if sentiment in ['NEGATIVE', '負面']:
                        sentiment_stats['support'] += 1
                    elif sentiment in ['POSITIVE', '正面']:
                        sentiment_stats['oppose'] += 1
                    else:
                        sentiment_stats['neutral'] += 1
                logger.info(f"📈 重新計算後: 支持={sentiment_stats['support']}, 反對={sentiment_stats['oppose']}, 中性={sentiment_stats['neutral']}")
            
            # 步驟5: 生成文字雲（使用優化方法）
            logger.info("☁️ 開始生成優化文字雲...")
            
            # 收集所有留言內容
            all_comments = []
            for record in data:
                comment = record.get('留言內容', '')
                if comment:
                    all_comments.append(comment)
            
            # 使用優化方法生成文字雲
            wordcloud_data = self._generate_wordcloud_optimized(all_comments)
            
            logger.info(f"☁️ 生成 {len(wordcloud_data)} 個優化文字雲關鍵詞")
            
            # 步驟6: 組合最終輸出數據
            stats_data = {
                'name': legislator_name,
                'recall_support': sentiment_stats['support'],
                'recall_oppose': sentiment_stats['oppose'],
                'wordcloud_data': wordcloud_data,
                'time_series_stats': time_series_stats,
                'emotion_analysis': emotion_stats,
                'total_stats': {
                    'total_comments': len(data),
                    'total_users': len(set(r.get('user_name', '') for r in data))
                },
                'last_updated': datetime.now(),
                'analysis_date': datetime.now()
            }
            
            logger.info(f"✅ {legislator_name} 統計數據生成完成")
            return {'success': True, 'data': stats_data}
            
        except Exception as e:
            return {'success': False, 'error': str(e)}
    
    def _update_legislators_collection(self, legislator_name: str, stats_data: Dict) -> Dict[str, Any]:
        """更新legislators collection"""
        try:
            # 更新本地legislators
            self.local_legislators.update_one(
                {'name': legislator_name},
                {'$set': stats_data},
                upsert=True
            )
            
            # 如果Atlas連接成功，也更新Atlas
            if self.atlas_connected:
                self.atlas_legislators.update_one(
                    {'name': legislator_name},
                    {'$set': stats_data},
                    upsert=True
                )
            
            return {'success': True}
            
        except Exception as e:
            return {'success': False, 'error': str(e)}
    
    def sync_to_atlas(self, legislator_names: Optional[List[str]] = None) -> Dict[str, Any]:
        """
        同步本地數據到Atlas，強制更新所有數據
        
        Args:
            legislator_names: 指定立委名稱列表，如果為None則同步所有立委
            
        Returns:
            Dict: 同步結果
        """
        if not self.atlas_connected:
            return {'success': False, 'error': 'Atlas未連接'}
        
        try:
            # 獲取要同步的立委列表
            if legislator_names is None:
                # 獲取本地所有立委
                local_legislators = list(self.local_legislators.find({}, {'name': 1}))
                legislator_names = [doc['name'] for doc in local_legislators]
            
            synced_count = 0
            failed_count = 0
            
            for legislator_name in legislator_names:
                try:
                    # 獲取本地數據
                    local_data = self.local_legislators.find_one({'name': legislator_name})
                    if not local_data:
                        logger.warning(f"⚠️ 本地沒有 {legislator_name} 的數據")
                        continue
                    
                    # 強制更新Atlas（不檢查差異）
                    # 移除_id字段，避免更新錯誤
                    local_data_copy = local_data.copy()
                    if '_id' in local_data_copy:
                        del local_data_copy['_id']
                    
                    self.atlas_legislators.update_one(
                        {'name': legislator_name},
                        {'$set': local_data_copy},
                        upsert=True
                    )
                    logger.info(f"✅ {legislator_name} 已同步到Atlas")
                    synced_count += 1
                        
                except Exception as e:
                    logger.error(f"❌ 同步 {legislator_name} 失敗: {e}")
                    failed_count += 1
            
            return {
                'success': True,
                'synced_count': synced_count,
                'failed_count': failed_count,
                'total_count': len(legislator_names)
            }
            
        except Exception as e:
            return {'success': False, 'error': str(e)}
    
    def _has_differences(self, local_data: Dict, atlas_data: Optional[Dict]) -> bool:
        """比較本地和Atlas數據是否有差異"""
        if not atlas_data:
            logger.warning(f"    - Atlas沒有數據，需要同步")
            return True
        
        differences_found = []
        
        # 1. 比較 recall_support 和 recall_oppose
        local_support = local_data.get('recall_support', 0)
        atlas_support = atlas_data.get('recall_support', 0)
        local_oppose = local_data.get('recall_oppose', 0)
        atlas_oppose = atlas_data.get('recall_oppose', 0)
        
        if local_support != atlas_support or local_oppose != atlas_oppose:
            logger.warning(f"    - recall 數據差異:")
            logger.warning(f"      本地 support: {local_support}, oppose: {local_oppose}")
            logger.warning(f"      Atlas support: {atlas_support}, oppose: {atlas_oppose}")
            differences_found.append('recall_data')
        
        # 2. 比較 time_series_stats
        local_time_series = local_data.get('time_series_stats', {})
        atlas_time_series = atlas_data.get('time_series_stats', {})
        
        if local_time_series != atlas_time_series:
            logger.warning(f"    - time_series_stats 差異:")
            # 比較每個時間範圍的總評論數
            for period in ['recent_7_days', 'recent_14_days', 'recent_30_days', 'recent_90_days', 'recent_180_days', 'recent_365_days']:
                local_total = local_time_series.get(period, {}).get('total_comments', 0)
                atlas_total = atlas_time_series.get(period, {}).get('total_comments', 0)
                if local_total != atlas_total:
                    logger.warning(f"      {period}: 本地={local_total}, Atlas={atlas_total}")
            differences_found.append('time_series_stats')
        
        # 3. 比較 total_stats
        local_total = local_data.get('total_stats', {})
        atlas_total = atlas_data.get('total_stats', {})
        
        if local_total != atlas_total:
            logger.warning(f"    - total_stats 差異:")
            logger.warning(f"      本地: {local_total}")
            logger.warning(f"      Atlas: {atlas_total}")
            differences_found.append('total_stats')
        
        # 4. 比較 wordcloud_data
        local_wordcloud = local_data.get('wordcloud_data', [])
        atlas_wordcloud = atlas_data.get('wordcloud_data', [])
        
        if local_wordcloud != atlas_wordcloud:
            logger.warning(f"    - wordcloud_data 差異:")
            logger.warning(f"      本地詞數: {len(local_wordcloud)}")
            logger.warning(f"      Atlas詞數: {len(atlas_wordcloud)}")
            if len(local_wordcloud) > 0 and len(atlas_wordcloud) > 0:
                logger.warning(f"      本地前3詞: {local_wordcloud[:3]}")
                logger.warning(f"      Atlas前3詞: {atlas_wordcloud[:3]}")
            differences_found.append('wordcloud_data')
        
        # 5. 比較 emotion_analysis
        local_emotion = local_data.get('emotion_analysis', {})
        atlas_emotion = atlas_data.get('emotion_analysis', {})
        
        if local_emotion != atlas_emotion:
            logger.warning(f"    - emotion_analysis 差異:")
            logger.warning(f"      本地: {local_emotion}")
            logger.warning(f"      Atlas: {atlas_emotion}")
            differences_found.append('emotion_analysis')
        
        # 6. 比較時間戳（更寬鬆的比較）
        local_updated = local_data.get('last_updated')
        atlas_updated = atlas_data.get('last_updated')
        
        # 如果本地數據比Atlas數據新超過1小時，認為有差異
        if local_updated and atlas_updated:
            try:
                if isinstance(local_updated, str):
                    local_updated = datetime.fromisoformat(local_updated.replace('Z', '+00:00'))
                if isinstance(atlas_updated, str):
                    atlas_updated = datetime.fromisoformat(atlas_updated.replace('Z', '+00:00'))
                
                if isinstance(local_updated, datetime) and isinstance(atlas_updated, datetime):
                    time_diff = local_updated - atlas_updated
                    if time_diff.total_seconds() > 3600:  # 1小時
                        logger.warning(f"    - 時間戳差異: 本地比Atlas新 {time_diff}")
                        differences_found.append('last_updated')
            except Exception as e:
                logger.warning(f"    - 時間戳比較失敗: {e}")
        
        if differences_found:
            logger.warning(f"    - 發現差異字段: {', '.join(differences_found)}")
            return True
        else:
            logger.info(f"    - 所有字段都相同")
            return False
    
    def close(self):
        """關閉連接"""
        if hasattr(self, 'local_client'):
            self.local_client.close()
        if hasattr(self, 'atlas_client'):
            self.atlas_client.close()


if __name__ == "__main__":
    # 測試用
    updater = LocalMongoUpdater()
    
    # 測試更新葉元之
    result = updater.update_legislator_data("葉元之")
    print(f"葉元之更新結果: {result}")
    
    # 測試同步到Atlas
    sync_result = updater.sync_to_atlas(["葉元之"])
    print(f"葉元之同步結果: {sync_result}")
    
    updater.close() 