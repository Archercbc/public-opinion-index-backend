#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
增量更新模組

負責每日增量更新流程：
1. 檢測新用戶和現有用戶
2. 只對新用戶進行情感分析
3. 更新 MongoDB 兩個 collection
4. 重新計算立委統計資料

用法：
- 首次運行：完整分析所有用戶
- 每日運行：只分析新用戶，更新現有用戶的留言時間
"""

import os
import sys
import json
import logging
from datetime import datetime, date
from collections import defaultdict, Counter
from pymongo import MongoClient

# 設定路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)

# 導入現有模組
from gemini_emo_user import analyze_user_comments, load_api_keys
from user_data_processor import process_legislators_data

# 設置日誌
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger('incremental_updater')

class IncrementalUpdater:
    """增量更新管理器"""
    
    def __init__(self, mongodb_uri=None, database_name=None):
        # MongoDB 連接
        self.mongodb_uri = mongodb_uri or "mongodb://localhost:27017/"
        self.database_name = database_name or "legislator_recall"
        
        try:
            self.client = MongoClient(self.mongodb_uri)
            self.db = self.client[self.database_name]
            self.crawler_data = self.db.crawler_data
            self.legislators = self.db.legislators
            # 測試連接
            self.client.admin.command('ping')
            logger.info("MongoDB 連接成功")
        except Exception as e:
            logger.error(f"MongoDB 連接失敗: {e}")
            self.client = None
            self.db = None
    
    def process_legislator_incremental(self, legislator_name, is_first_run=False):
        """
        增量處理單個立委的資料
        
        Args:
            legislator_name: 立委姓名
            is_first_run: 是否為首次運行（True=完整分析，False=增量分析）
        
        Returns:
            dict: 處理結果統計
        """
        logger.info(f"開始增量處理立委: {legislator_name} (首次運行: {is_first_run})")
        
        # 1. 讀取最新的用戶統計資料
        user_data_path = os.path.join(
            current_dir, 'processed', 'user_data', f'{legislator_name}_user.json'
        )
        
        if not os.path.exists(user_data_path):
            logger.warning(f"找不到 {legislator_name} 的用戶資料: {user_data_path}")
            return {'success': False, 'reason': '用戶資料不存在'}
        
        # 讀取用戶資料 - 支援新的簡化格式
        with open(user_data_path, 'r', encoding='utf-8') as f:
            user_data_dict = json.load(f)
        
        # 轉換為舊格式以便相容
        current_users = []
        for user_name, user_info in user_data_dict.items():
            if isinstance(user_info, dict) and 'comments' in user_info:
                # 計算留言數量
                comment_count = len(user_info.get('comments', []))
                current_users.append({
                    'user_name': user_name,
                    'comment_count': comment_count,
                    'comments': user_info['comments']
                })
        
        # 2. 獲取 MongoDB 中現有的用戶
        existing_users = {}
        if self.crawler_data and not is_first_run:
            cursor = self.crawler_data.find({'留言立委': legislator_name}, {'用戶名': 1, 'updated_at': 1})
            for doc in cursor:
                existing_users[doc.get('用戶名', '')] = doc.get('updated_at')
        
        logger.info(f"📊 {legislator_name}: 當前用戶 {len(current_users)} 位，已存在 {len(existing_users)} 位")
        
        # 3. 識別新用戶和需要更新的用戶
        new_users = []
        update_users = []
        
        for user_info in current_users:
            user_name = user_info.get('user_name', '')
            if not user_name:
                continue
                
            if user_name in existing_users:
                # 現有用戶 - 只更新留言時間
                update_users.append(user_info)
            else:
                # 新用戶 - 需要情感分析
                new_users.append(user_info)
        
        logger.info(f"   🆕 新用戶: {len(new_users)} 位")
        logger.info(f"   🔄 更新用戶: {len(update_users)} 位")
        
        # 4. 處理新用戶的情感分析
        analyzed_new_users = []
        if new_users:
            analyzed_new_users = self._analyze_new_users(new_users, legislator_name)
        
        # 5. 更新 MongoDB crawler_data collection
        update_stats = self._update_crawler_data(
            legislator_name, analyzed_new_users, update_users
        )
        
        # 6. 重新計算並更新 legislators collection 統計
        self._update_legislator_statistics(legislator_name)
        
        result = {
            'success': True,
            'legislator': legislator_name,
            'new_users': len(new_users),
            'updated_users': len(update_users),
            'total_users': len(current_users),
            'mongodb_updates': update_stats
        }
        
        logger.info(f"✅ {legislator_name} 增量處理完成: {result}")
        return result
    
    def _analyze_new_users(self, new_users, legislator_name):
        """
        對新用戶進行情感分析
        
        Args:
            new_users: 新用戶列表
            legislator_name: 立委姓名
        
        Returns:
            list: 分析後的用戶資料
        """
        logger.info(f"🎯 開始分析 {legislator_name} 的 {len(new_users)} 位新用戶...")
        
        analyzed_users = []
        api_keys = load_api_keys()
        
        if not api_keys:
            logger.error("無法載入 Gemini API 金鑰")
            return analyzed_users
        
        # 模擬立委政黨資訊（實際使用時需要從配置檔讀取）
        party_mapping = {
            '葉元之': ('國民黨', '民進黨'),
            '高虹安': ('民眾黨', '民進黨'),
            # 可以根據需要擴展
        }
        
        positive_party, negative_party = party_mapping.get(legislator_name, ('國民黨', '民進黨'))
        
        # 簡化的情感分析流程
        import google.generativeai as genai
        client = genai.Client(api_key=api_keys[0])  # 使用第一個 API 金鑰
        
        for i, user_info in enumerate(new_users):
            user_name = user_info.get('user_name', '')
            all_comments = user_info.get('all_comments', [])
            
            if not all_comments:
                continue
                
            # 整合所有留言內容
            combined_content = ""
            for comment in all_comments:
                title = comment.get('標題', '')
                content = comment.get('留言內容', '')
                combined_content += f"標題：{title}\n留言內容：{content}\n\n"
            
            try:
                # 使用現有的分析函式
                temp_dir = f'temp/{legislator_name}'
                os.makedirs(temp_dir, exist_ok=True)
                
                result = analyze_user_comments(
                    client, user_name, combined_content.strip(), 
                    legislator_name, positive_party, negative_party,
                    f'{temp_dir}/temp_new_users.json',
                    f'{temp_dir}/temp_new_users.txt'
                )
                
                if result:
                    analyzed_user = {
                        'user_name': user_name,
                        'sentiment_label': result.get('情感標籤', '中性'),
                        'emotion_label': result.get('情緒', '無'),
                        'last_comment_time': user_info.get('latest_comment_time', ''),
                        'source_platforms': user_info.get('source_platforms', []),
                        'comment_count': len(all_comments)
                    }
                    analyzed_users.append(analyzed_user)
                    
                logger.info(f"   分析進度: {i+1}/{len(new_users)} - {user_name}")
                
            except Exception as e:
                logger.error(f"分析用戶 {user_name} 時出錯: {e}")
                continue
        
        logger.info(f"✅ 新用戶情感分析完成，成功分析 {len(analyzed_users)} 位")
        return analyzed_users
    
    def _update_crawler_data(self, legislator_name, new_users, update_users):
        """
        更新 MongoDB crawler_data collection
        
        Args:
            legislator_name: 立委姓名
            new_users: 新用戶分析結果
            update_users: 需要更新的現有用戶
        
        Returns:
            dict: 更新統計
        """
        if not self.crawler_data:
            logger.warning("MongoDB 未連接，跳過資料更新")
            return {'inserted': 0, 'updated': 0}
        
        inserted_count = 0
        updated_count = 0
        
        # 插入新用戶
        if new_users:
            new_records = []
            for user in new_users:
                record = {
                    '用戶名': user['user_name'],
                    '情感分析': self._convert_sentiment_label(user['sentiment_label']),
                    '情緒分析': user['emotion_label'],
                    '最後留言時間': user['last_comment_time'],
                    '留言立委': legislator_name,
                    '來源平台': ','.join(user.get('source_platforms', [])),
                    'updated_at': datetime.now()
                }
                new_records.append(record)
            
            if new_records:
                self.crawler_data.insert_many(new_records)
                inserted_count = len(new_records)
                logger.info(f"   💾 插入 {inserted_count} 位新用戶")
        
        # 更新現有用戶（只更新最後留言時間）
        for user_info in update_users:
            user_name = user_info.get('user_name', '')
            new_last_time = user_info.get('latest_comment_time', '')
            
            if user_name and new_last_time:
                result = self.crawler_data.update_one(
                    {'用戶名': user_name, '留言立委': legislator_name},
                    {
                        '$set': {
                            '最後留言時間': new_last_time,
                            'updated_at': datetime.now()
                        }
                    }
                )
                if result.modified_count > 0:
                    updated_count += 1
        
        if updated_count > 0:
            logger.info(f"   🔄 更新 {updated_count} 位現有用戶")
        
        return {'inserted': inserted_count, 'updated': updated_count}
    
    def _convert_sentiment_label(self, sentiment):
        """轉換情感標籤格式"""
        if sentiment == 'POSITIVE':
            return '反對罷免'
        elif sentiment == 'NEGATIVE':
            return '支持罷免'
        else:
            return '中性'
    
    def _update_legislator_statistics(self, legislator_name):
        """
        重新計算並更新立委統計資料
        參考 clean_and_upddate_legislators_data_local.py 的邏輯
        """
        if not self.crawler_data or not self.legislators:
            logger.warning("MongoDB 未連接，跳過統計更新")
            return
        
        logger.info(f"📊 重新計算 {legislator_name} 的統計資料...")
        
        # 獲取該立委的所有用戶資料
        user_docs = list(self.crawler_data.find({'留言立委': legislator_name}))
        
        if not user_docs:
            logger.warning(f"   ⚠️  {legislator_name} 沒有用戶資料")
            return
        
        # 基本統計
        total_users = len(user_docs)
        support_recall = len([u for u in user_docs if u.get('情感分析') == '支持罷免'])
        oppose_recall = len([u for u in user_docs if u.get('情感分析') == '反對罷免'])
        neutral = total_users - support_recall - oppose_recall
        
        # 情緒統計（分正面和負面情感）
        emotion_stats = {
            'positive': defaultdict(int),  # 反對罷免用戶的情緒
            'negative': defaultdict(int),  # 支持罷免用戶的情緒
            'neutral': defaultdict(int)    # 中性用戶的情緒
        }
        
        # 月份統計
        monthly_stats = defaultdict(lambda: {
            '總人數': 0,
            '支持罷免人數': 0,
            '反對罷免人數': 0
        })
        
        # 文字雲資料（暫時簡化）
        word_freq = []
        
        for doc in user_docs:
            sentiment = doc.get('情感分析', '中性')
            emotion = doc.get('情緒分析', 'neutral')
            
            # 情緒統計
            if sentiment == '支持罷免':
                emotion_stats['negative'][emotion] += 1
            elif sentiment == '反對罷免':
                emotion_stats['positive'][emotion] += 1
            else:
                emotion_stats['neutral'][emotion] += 1
            
            # 月份統計
            last_time = doc.get('最後留言時間', '')
            if last_time:
                try:
                    if isinstance(last_time, str):
                        date_obj = datetime.strptime(last_time, '%Y-%m-%d').date()
                    else:
                        date_obj = last_time
                    
                    month_key = f"{date_obj.year}-{date_obj.month:02d}"
                    monthly_stats[month_key]['總人數'] += 1
                    
                    if sentiment == '支持罷免':
                        monthly_stats[month_key]['支持罷免人數'] += 1
                    elif sentiment == '反對罷免':
                        monthly_stats[month_key]['反對罷免人數'] += 1
                        
                except Exception as e:
                    logger.warning(f"解析日期失敗: {last_time} - {e}")
        
        # 準備更新文檔
        update_doc = {
            'name': legislator_name,
            '情感分析': {
                '支持罷免人數': support_recall,
                '反對罷免人數': oppose_recall
            },
            '情緒分析': {
                'positive': dict(emotion_stats['positive']),
                'negative': dict(emotion_stats['negative']),
                'neutral': dict(emotion_stats['neutral'])
            },
            '文字雲': word_freq,  # 暫時為空，可以後續擴展
            '月份情感統計': dict(monthly_stats),
            '用戶數': total_users,
            '留言數': total_users,  # 簡化為用戶數
            'updated_at': datetime.now(),
            'stats_updated_at': datetime.now()
        }
        
        # 更新或插入
        self.legislators.replace_one(
            {'name': legislator_name},
            update_doc,
            upsert=True
        )
        
        logger.info(f"   ✅ 統計更新完成: 用戶 {total_users}, 支持 {support_recall}, 反對 {oppose_recall}")
    
    def close(self):
        """關閉 MongoDB 連接"""
        if self.client:
            self.client.close()

def main():
    """主函數 - 用於測試"""
    import argparse
    
    parser = argparse.ArgumentParser(description='增量更新工具')
    parser.add_argument('--legislators', nargs='+', help='指定立委')
    parser.add_argument('--first-run', action='store_true', help='首次運行模式')
    args = parser.parse_args()
    
    updater = IncrementalUpdater()
    
    legislators = args.legislators or ['葉元之']  # 預設測試立委
    
    for legislator in legislators:
        result = updater.process_legislator_incremental(
            legislator, is_first_run=args.first_run
        )
        print(f"處理結果: {result}")
    
    updater.close()

if __name__ == '__main__':
    main()
