#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
用戶統計數據分析腳本
統計所有歷史資料分為PTT、YouTube、Threads、Facebook的用戶統計信息
包含用戶名、留言次數、全部留言內容、總按讚數、情感分析等
支援MongoDB crawler_data數據源
"""

import os
import json
import logging
from datetime import datetime
from collections import defaultdict, Counter
from typing import Dict, List, Any, Tuple
import pandas as pd
from pymongo import MongoClient

# 設置日誌
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class UserStatisticsAnalyzer:
    """用戶統計數據分析器"""
    
    def __init__(self, base_dir: str = ".", mongo_uri: str = "mongodb://localhost:27017/"):
        self.base_dir = base_dir
        self.data_dir = os.path.join(base_dir, "crawler", "processed", "alldata")
        self.user_data_dir = os.path.join(base_dir, "crawler", "processed", "user_data")
        self.raw_data_dir = os.path.join(base_dir, "crawler", "data")
        
        # MongoDB連接
        self.mongo_uri = mongo_uri
        self.mongo_client = None
        self.db = None
        self.crawler_data_collection = None
        
        # 統計結果
        self.platform_stats = {
            'youtube': {},
            'ptt': {},
            'threads': {}
        }
        
        # 總體統計
        self.total_stats = {
            'total_users': 0,
            'total_comments': 0,
            'total_likes': 0,
            'platform_breakdown': {}
        }
    
        # 情感分析統計
        self.emotion_stats = {
            'label_distribution': {},
            'emotion_distribution': {},
            'platform_emotion_breakdown': {}
        }
    
    def _connect_mongodb(self):
        """連接MongoDB"""
        try:
            self.mongo_client = MongoClient(self.mongo_uri)
            self.db = self.mongo_client['legislator_recall']
            self.crawler_data_collection = self.db['crawler_data']
            logger.info("✅ MongoDB連接成功")
        except Exception as e:
            logger.error(f"❌ MongoDB連接失敗: {e}")
            raise
    
    def close_mongodb(self):
        """關閉MongoDB連接"""
        if self.mongo_client:
            self.mongo_client.close()
            logger.info("🔌 MongoDB連接已關閉")
    
    def analyze_all_data(self, use_mongodb: bool = True) -> Dict[str, Any]:
        """分析所有歷史數據"""
        logger.info("🚀 開始分析所有歷史數據...")
        
        # 連接MongoDB
        if use_mongodb:
            self._connect_mongodb()
        
        try:
        # 分析各平台數據
            if use_mongodb:
                self._analyze_mongodb_data()
            else:
        self._analyze_youtube_data()
        self._analyze_ptt_data()
        self._analyze_threads_data()
        
        # 生成總體統計
        self._generate_total_statistics()
            
            # 生成情感分析統計
            self._generate_emotion_statistics()
        
        # 生成報告
        report = self._generate_comprehensive_report()
        
        logger.info("✅ 數據分析完成！")
        return report
        
        finally:
            if use_mongodb:
                self.close_mongodb()
    
    def _analyze_mongodb_data(self, target_name: str = None):
        """從MongoDB分析所有平台數據"""
        if target_name:
            logger.info(f"🗄️ 從MongoDB分析 {target_name} 的數據...")
            query = {"target": target_name}
        else:
            logger.info("🗄️ 從MongoDB分析所有平台數據...")
            query = {}
        
        # 獲取數據
        all_data = list(self.crawler_data_collection.find(query))
        logger.info(f"  從MongoDB獲取 {len(all_data)} 筆記錄")
        
        # 按平台分組處理
        platform_groups = defaultdict(list)
        for record in all_data:
            platform = record.get('platform', 'unknown')
            platform_groups[platform].append(record)
        
        # 處理各平台數據
        for platform, records in platform_groups.items():
            if platform == 'youtube' or platform == 'yt':
                self._process_youtube_records(records)
            elif platform == 'ptt':
                self._process_ptt_records(records)
            elif platform == 'threads':
                self._process_threads_records(records)
            else:
                logger.warning(f"  未知平台: {platform}")
    
    def _process_youtube_records(self, records: List[Dict]):
        """處理YouTube記錄"""
        logger.info("📺 處理YouTube記錄...")
        
        for record in records:
            user = record.get('user_name', '')
            if not user:
                continue
            
            if user not in self.platform_stats['youtube']:
                self.platform_stats['youtube'][user] = {
                    'platform': 'youtube',
                    'comment_count': 0,
                    'total_likes': 0,
                    'comments': [],
                    'videos': set(),
                    'channels': set(),
                    'first_comment_date': None,
                    'last_comment_date': None,
                    'emotion_label': record.get('情感標籤', ''),
                    'emotion': record.get('情緒', ''),
                    'target': record.get('target', '')
                }
            
            # 統計留言
            self.platform_stats['youtube'][user]['comment_count'] += 1
            self.platform_stats['youtube'][user]['comments'].append({
                'content': record.get('留言內容', ''),
                'date': record.get('日期', ''),
                'likes': 0,  # YouTube記錄中沒有按讚數
                'video_url': '',
                'channel_name': ''
            })
            
            # 更新日期範圍
            comment_date = record.get('日期', '')
            if comment_date:
                if not self.platform_stats['youtube'][user]['first_comment_date'] or comment_date < self.platform_stats['youtube'][user]['first_comment_date']:
                    self.platform_stats['youtube'][user]['first_comment_date'] = comment_date
                if not self.platform_stats['youtube'][user]['last_comment_date'] or comment_date > self.platform_stats['youtube'][user]['last_comment_date']:
                    self.platform_stats['youtube'][user]['last_comment_date'] = comment_date
        
        # 轉換set為list
        for user in self.platform_stats['youtube']:
            self.platform_stats['youtube'][user]['videos'] = list(self.platform_stats['youtube'][user]['videos'])
            self.platform_stats['youtube'][user]['channels'] = list(self.platform_stats['youtube'][user]['channels'])
        
        logger.info(f"  ✅ YouTube處理完成，共 {len(self.platform_stats['youtube'])} 位用戶")
    
    def _process_ptt_records(self, records: List[Dict]):
        """處理PTT記錄"""
        logger.info("📰 處理PTT記錄...")
        
        for record in records:
            user = record.get('user_name', '')
            if not user:
                continue
            
            if user not in self.platform_stats['ptt']:
                self.platform_stats['ptt'][user] = {
                    'platform': 'ptt',
                    'comment_count': 0,
                    'total_likes': 0,
                    'comments': [],
                    'posts': set(),
                    'comment_tags': Counter(),
                    'first_comment_date': None,
                    'last_comment_date': None,
                    'emotion_label': record.get('情感標籤', ''),
                    'emotion': record.get('情緒', ''),
                    'target': record.get('target', '')
                }
            
            # 統計留言
            self.platform_stats['ptt'][user]['comment_count'] += 1
            self.platform_stats['ptt'][user]['comments'].append({
                'content': record.get('留言內容', ''),
                'date': record.get('日期', ''),
                'post_title': '',
                'post_author': '',
                'comment_tag': '',
                'url': ''
            })
            
            # 更新日期範圍
            comment_date = record.get('日期', '')
            if comment_date:
                if not self.platform_stats['ptt'][user]['first_comment_date'] or comment_date < self.platform_stats['ptt'][user]['first_comment_date']:
                    self.platform_stats['ptt'][user]['first_comment_date'] = comment_date
                if not self.platform_stats['ptt'][user]['last_comment_date'] or comment_date > self.platform_stats['ptt'][user]['last_comment_date']:
                    self.platform_stats['ptt'][user]['last_comment_date'] = comment_date
        
        # 轉換set為list，Counter為dict
        for user in self.platform_stats['ptt']:
            self.platform_stats['ptt'][user]['posts'] = list(self.platform_stats['ptt'][user]['posts'])
            self.platform_stats['ptt'][user]['comment_tags'] = dict(self.platform_stats['ptt'][user]['comment_tags'])
        
        logger.info(f"  ✅ PTT處理完成，共 {len(self.platform_stats['ptt'])} 位用戶")
    
    def _process_threads_records(self, records: List[Dict]):
        """處理Threads記錄"""
        logger.info("🧵 處理Threads記錄...")
        
        for record in records:
            user = record.get('user_name', '')
            if not user:
                continue
            
            if user not in self.platform_stats['threads']:
                self.platform_stats['threads'][user] = {
                    'platform': 'threads',
                    'comment_count': 0,
                    'total_likes': 0,
                    'total_comments': 0,
                    'total_shares': 0,
                    'comments': [],
                    'posts': set(),
                    'is_reply_count': 0,
                    'first_comment_date': None,
                    'last_comment_date': None,
                    'emotion_label': record.get('情感標籤', ''),
                    'emotion': record.get('情緒', ''),
                    'target': record.get('target', '')
                }
            
            # 統計留言
            self.platform_stats['threads'][user]['comment_count'] += 1
            self.platform_stats['threads'][user]['comments'].append({
                'content': record.get('留言內容', ''),
                'date': record.get('日期', ''),
                'likes': 0,
                'comments': 0,
                'shares': 0,
                'is_reply': False,
                'url': ''
            })
            
            # 更新日期範圍
            comment_date = record.get('日期', '')
            if comment_date:
                if not self.platform_stats['threads'][user]['first_comment_date'] or comment_date < self.platform_stats['threads'][user]['first_comment_date']:
                    self.platform_stats['threads'][user]['first_comment_date'] = comment_date
                if not self.platform_stats['threads'][user]['last_comment_date'] or comment_date > self.platform_stats['threads'][user]['last_comment_date']:
                    self.platform_stats['threads'][user]['last_comment_date'] = comment_date
        
        # 轉換set為list
        for user in self.platform_stats['threads']:
            self.platform_stats['threads'][user]['posts'] = list(self.platform_stats['threads'][user]['posts'])
        
        logger.info(f"  ✅ Threads處理完成，共 {len(self.platform_stats['threads'])} 位用戶")
    
    
    def _generate_emotion_statistics(self):
        """生成情感分析統計"""
        logger.info("😊 生成情感分析統計...")
        
        label_counter = Counter()
        emotion_counter = Counter()
        platform_emotion = defaultdict(lambda: defaultdict(int))
        
        for platform, stats in self.platform_stats.items():
            for user, data in stats.items():
                # 統計情感標籤
                label = data.get('emotion_label', '')
                if label:
                    label_counter[label] += 1
                
                # 統計情緒
                emotion = data.get('emotion', '')
                if emotion:
                    emotion_counter[emotion] += 1
                    platform_emotion[platform][emotion] += 1
        
        self.emotion_stats = {
            'label_distribution': dict(label_counter),
            'emotion_distribution': dict(emotion_counter),
            'platform_emotion_breakdown': {k: dict(v) for k, v in platform_emotion.items()}
        }
        
        logger.info("  ✅ 情感分析統計完成")
    
    def _analyze_youtube_data(self):
        """分析YouTube數據"""
        logger.info("📺 分析YouTube數據...")
        
        youtube_files = self._get_data_files('youtube')
        youtube_stats = {}
        
        for file_path in youtube_files:
            logger.info(f"  處理文件: {os.path.basename(file_path)}")
            
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                
                for item in data:
                    if not isinstance(item, dict):
                        continue
                    
                    user = item.get('user', '')
                    if not user:
                        continue
                    
                    if user not in youtube_stats:
                        youtube_stats[user] = {
                            'platform': 'youtube',
                            'comment_count': 0,
                            'total_likes': 0,
                            'comments': [],
                            'videos': set(),
                            'channels': set(),
                            'first_comment_date': None,
                            'last_comment_date': None
                        }
                    
                    # 統計留言
                    youtube_stats[user]['comment_count'] += 1
                    youtube_stats[user]['comments'].append({
                        'content': item.get('content', ''),
                        'date': item.get('normalized_time', ''),
                        'title': item.get('title', ''),
                        'likes': int(item.get('likes', 0)) if item.get('likes', '').isdigit() else 0,
                        'video_url': item.get('video_url', ''),
                        'channel_name': item.get('channel_name', '')
                    })
                    
                    # 統計按讚數
                    likes = int(item.get('likes', 0)) if item.get('likes', '').isdigit() else 0
                    youtube_stats[user]['total_likes'] += likes
                    
                    # 統計影片和頻道
                    if item.get('video_url'):
                        youtube_stats[user]['videos'].add(item['video_url'])
                    if item.get('channel_name'):
                        youtube_stats[user]['channels'].add(item['channel_name'])
                    
                    # 更新日期範圍
                    comment_date = item.get('normalized_time', '')
                    if comment_date:
                        if not youtube_stats[user]['first_comment_date'] or comment_date < youtube_stats[user]['first_comment_date']:
                            youtube_stats[user]['first_comment_date'] = comment_date
                        if not youtube_stats[user]['last_comment_date'] or comment_date > youtube_stats[user]['last_comment_date']:
                            youtube_stats[user]['last_comment_date'] = comment_date
                
            except Exception as e:
                logger.error(f"  處理YouTube文件失敗 {file_path}: {e}")
        
        # 轉換set為list以便JSON序列化
        for user in youtube_stats:
            youtube_stats[user]['videos'] = list(youtube_stats[user]['videos'])
            youtube_stats[user]['channels'] = list(youtube_stats[user]['channels'])
        
        self.platform_stats['youtube'] = youtube_stats
        logger.info(f"  ✅ YouTube分析完成，共 {len(youtube_stats)} 位用戶")
    
    def _analyze_ptt_data(self):
        """分析PTT數據"""
        logger.info("📰 分析PTT數據...")
        
        ptt_files = self._get_data_files('ptt')
        ptt_stats = {}
        
        for file_path in ptt_files:
            logger.info(f"  處理文件: {os.path.basename(file_path)}")
            
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                
                for item in data:
                    if not isinstance(item, dict):
                        continue
                    
                    user = item.get('comment_author', '')
                    if not user:
                        continue
                    
                    if user not in ptt_stats:
                        ptt_stats[user] = {
                            'platform': 'ptt',
                            'comment_count': 0,
                            'total_likes': 0,
                            'comments': [],
                            'posts': set(),
                            'comment_tags': Counter(),
                            'first_comment_date': None,
                            'last_comment_date': None
                        }
                    
                    # 統計留言
                    ptt_stats[user]['comment_count'] += 1
                    ptt_stats[user]['comments'].append({
                        'content': item.get('comment_content', ''),
                        'date': item.get('comment_date', ''),
                        'post_title': item.get('post_title', ''),
                        'post_author': item.get('post_author', ''),
                        'comment_tag': item.get('comment_tag', ''),
                        'url': item.get('url', '')
                    })
                    
                    # 統計按讚數（PTT的推噓數）
                    comment_tag = item.get('comment_tag', '').strip()
                    if comment_tag == '推 ':
                        ptt_stats[user]['total_likes'] += 1
                    elif comment_tag == '噓 ':
                        ptt_stats[user]['total_likes'] -= 1
                    
                    # 統計標籤
                    ptt_stats[user]['comment_tags'][comment_tag] += 1
                    
                    # 統計文章
                    if item.get('post_id'):
                        ptt_stats[user]['posts'].add(item['post_id'])
                    
                    # 更新日期範圍
                    comment_date = item.get('comment_date', '')
                    if comment_date:
                        if not ptt_stats[user]['first_comment_date'] or comment_date < ptt_stats[user]['first_comment_date']:
                            ptt_stats[user]['first_comment_date'] = comment_date
                        if not ptt_stats[user]['last_comment_date'] or comment_date > ptt_stats[user]['last_comment_date']:
                            ptt_stats[user]['last_comment_date'] = comment_date
                
            except Exception as e:
                logger.error(f"  處理PTT文件失敗 {file_path}: {e}")
        
        # 轉換set為list，Counter為dict
        for user in ptt_stats:
            ptt_stats[user]['posts'] = list(ptt_stats[user]['posts'])
            ptt_stats[user]['comment_tags'] = dict(ptt_stats[user]['comment_tags'])
        
        self.platform_stats['ptt'] = ptt_stats
        logger.info(f"  ✅ PTT分析完成，共 {len(ptt_stats)} 位用戶")
    
    def _analyze_threads_data(self):
        """分析Threads數據"""
        logger.info("🧵 分析Threads數據...")
        
        threads_files = self._get_data_files('threads')
        threads_stats = {}
        
        for file_path in threads_files:
            logger.info(f"  處理文件: {os.path.basename(file_path)}")
            
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                
                for item in data:
                    if not isinstance(item, dict):
                        continue
                    
                    user = item.get('user', '')
                    if not user:
                        continue
                    
                    if user not in threads_stats:
                        threads_stats[user] = {
                            'platform': 'threads',
                            'comment_count': 0,
                            'total_likes': 0,
                            'total_comments': 0,
                            'total_shares': 0,
                            'comments': [],
                            'posts': set(),
                            'is_reply_count': 0,
                            'first_comment_date': None,
                            'last_comment_date': None
                        }
                    
                    # 統計留言
                    threads_stats[user]['comment_count'] += 1
                    threads_stats[user]['comments'].append({
                        'content': item.get('content', ''),
                        'date': item.get('time', ''),
                        'likes': item.get('likes', 0),
                        'comments': item.get('comments', 0),
                        'shares': item.get('shares', 0),
                        'is_reply': item.get('is_reply', False),
                        'url': item.get('url', '')
                    })
                    
                    # 統計互動數據
                    threads_stats[user]['total_likes'] += item.get('likes', 0)
                    threads_stats[user]['total_comments'] += item.get('comments', 0)
                    threads_stats[user]['total_shares'] += item.get('shares', 0)
                    
                    if item.get('is_reply', False):
                        threads_stats[user]['is_reply_count'] += 1
                    
                    # 統計文章
                    if item.get('url'):
                        threads_stats[user]['posts'].add(item['url'])
                    
                    # 更新日期範圍
                    comment_date = item.get('time', '')
                    if comment_date:
                        if not threads_stats[user]['first_comment_date'] or comment_date < threads_stats[user]['first_comment_date']:
                            threads_stats[user]['first_comment_date'] = comment_date
                        if not threads_stats[user]['last_comment_date'] or comment_date > threads_stats[user]['last_comment_date']:
                            threads_stats[user]['last_comment_date'] = comment_date
                
            except Exception as e:
                logger.error(f"  處理Threads文件失敗 {file_path}: {e}")
        
        # 轉換set為list
        for user in threads_stats:
            threads_stats[user]['posts'] = list(threads_stats[user]['posts'])
        
        self.platform_stats['threads'] = threads_stats
        logger.info(f"  ✅ Threads分析完成，共 {len(threads_stats)} 位用戶")
    
    def _get_data_files(self, platform: str) -> List[str]:
        """獲取指定平台的數據文件"""
        files = []
        
        # 檢查alldata目錄
        alldata_files = []
        if os.path.exists(self.data_dir):
            for file in os.listdir(self.data_dir):
                if file.endswith('_alldata.json'):
                    alldata_files.append(os.path.join(self.data_dir, file))
        
        # 檢查原始數據目錄
        raw_files = []
        platform_dir = os.path.join(self.raw_data_dir, platform)
        if os.path.exists(platform_dir):
            for file in os.listdir(platform_dir):
                if file.endswith('.json'):
                    raw_files.append(os.path.join(platform_dir, file))
        
        # 合併文件列表
        files.extend(alldata_files)
        files.extend(raw_files)
        
        return files
    
    def _generate_total_statistics(self):
        """生成總體統計"""
        logger.info("📊 生成總體統計...")
        
        total_users = 0
        total_comments = 0
        total_likes = 0
        platform_breakdown = {}
        
        for platform, stats in self.platform_stats.items():
            platform_users = len(stats)
            platform_comments = sum(user['comment_count'] for user in stats.values())
            platform_likes = sum(user['total_likes'] for user in stats.values())
            
            platform_breakdown[platform] = {
                'users': platform_users,
                'comments': platform_comments,
                'likes': platform_likes
            }
            
            total_users += platform_users
            total_comments += platform_comments
            total_likes += platform_likes
        
        self.total_stats = {
            'total_users': total_users,
            'total_comments': total_comments,
            'total_likes': total_likes,
            'platform_breakdown': platform_breakdown
        }
    
    def _generate_comprehensive_report(self) -> Dict[str, Any]:
        """生成綜合報告"""
        report = {
            'generated_at': datetime.now().isoformat(),
            'total_statistics': self.total_stats,
            'platform_statistics': self.platform_stats,
            'emotion_statistics': self.emotion_stats,
            'top_users': self._get_top_users(),
            'summary': self._generate_summary()
        }
        
        return report
    
    def _get_top_users(self, top_n: int = 20) -> Dict[str, List[Dict]]:
        """獲取各平台前N名用戶"""
        top_users = {}
        
        for platform, stats in self.platform_stats.items():
            # 按留言數排序
            sorted_users = sorted(
                stats.items(),
                key=lambda x: x[1]['comment_count'],
                reverse=True
            )[:top_n]
            
            top_users[platform] = [
                {
                    'user': user,
                    'comment_count': data['comment_count'],
                    'total_likes': data['total_likes'],
                    'first_comment_date': data['first_comment_date'],
                    'last_comment_date': data['last_comment_date']
                }
                for user, data in sorted_users
            ]
        
        return top_users
    
    def _generate_summary(self) -> Dict[str, Any]:
        """生成摘要信息"""
        summary = {
            'data_overview': {
                'total_platforms': len(self.platform_stats),
                'total_users': self.total_stats['total_users'],
                'total_comments': self.total_stats['total_comments'],
                'total_likes': self.total_stats['total_likes']
            },
            'platform_comparison': self.total_stats['platform_breakdown'],
            'data_quality': {
                'users_with_comments': sum(1 for platform_stats in self.platform_stats.values() 
                                         for user_stats in platform_stats.values() 
                                         if user_stats['comment_count'] > 0),
                'average_comments_per_user': self.total_stats['total_comments'] / max(self.total_stats['total_users'], 1),
                'average_likes_per_user': self.total_stats['total_likes'] / max(self.total_stats['total_users'], 1)
            }
        }
        
        return summary
    
    def save_statistics(self, output_file: str = None) -> str:
        """保存統計結果到文件"""
        if output_file is None:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            output_file = os.path.join(self.base_dir, f"user_statistics_{timestamp}.json")
        
        report = self._generate_comprehensive_report()
        
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        
        logger.info(f"📁 統計結果已保存到: {output_file}")
        return output_file
    
    def export_to_excel(self, output_dir: str = None) -> List[str]:
        """導出統計結果到Excel（為每個平台生成兩個Excel檔案）"""
        if output_dir is None:
            output_dir = self.base_dir
        
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        generated_files = []
        
        # 為每個平台生成兩個Excel檔案
        for platform in ['youtube', 'ptt', 'threads']:
            if not self.platform_stats[platform]:
                continue
            
            # 1. 生成 {平台}用戶發言分析.xlsx
            user_analysis_file = os.path.join(output_dir, f"{platform.upper()}用戶發言分析_{timestamp}.xlsx")
            self._export_platform_user_analysis(platform, user_analysis_file)
            generated_files.append(user_analysis_file)
            
            # 2. 生成 {平台}跨立委用戶分析報告.xlsx
            cross_analysis_file = os.path.join(output_dir, f"{platform.upper()}跨立委用戶分析報告_{timestamp}.xlsx")
            self._export_platform_cross_analysis(platform, cross_analysis_file)
            generated_files.append(cross_analysis_file)
        
        logger.info(f"📊 共生成 {len(generated_files)} 個Excel檔案")
        return generated_files
    
    def _export_platform_user_analysis(self, platform: str, output_file: str):
        """導出平台用戶發言分析"""
        with pd.ExcelWriter(output_file, engine='openpyxl') as writer:
            # 1. 總覽統計
            overview_data = self._generate_platform_overview_statistics(platform)
            overview_df = pd.DataFrame(overview_data)
            overview_df.to_excel(writer, sheet_name='總覽統計', index=False)
            
            # 2. 活躍用戶排行
            active_users_data = self._generate_platform_active_users_ranking(platform)
            active_users_df = pd.DataFrame(active_users_data)
            active_users_df.to_excel(writer, sheet_name='活躍用戶排行', index=False)
            
            # 3. 重複留言詳情
            duplicate_comments_data = self._generate_platform_duplicate_comments(platform)
            if duplicate_comments_data:
                duplicate_df = pd.DataFrame(duplicate_comments_data)
                duplicate_df.to_excel(writer, sheet_name='重複留言詳情', index=False)
        
        logger.info(f"📊 {platform.upper()}用戶發言分析已保存到: {output_file}")
    
    def _export_platform_cross_analysis(self, platform: str, output_file: str):
        """導出平台跨立委用戶分析報告"""
        with pd.ExcelWriter(output_file, engine='openpyxl') as writer:
            # 1. 跨立委用戶總覽
            cross_legislator_data = self._generate_platform_cross_legislator_analysis(platform)
            cross_legislator_df = pd.DataFrame(cross_legislator_data)
            cross_legislator_df.to_excel(writer, sheet_name='跨立委用戶總覽', index=False)
            
            # 2. 按參與立委數分組的詳細分析
            legislator_groups = self._get_platform_legislator_count_groups(platform)
            for legislator_count in sorted(legislator_groups.keys(), reverse=True):
                if legislator_count >= 2:  # 只顯示參與2個以上立委的用戶
                    group_data = legislator_groups[legislator_count]
                    if group_data:
                        group_df = pd.DataFrame(group_data)
                        group_df.to_excel(writer, sheet_name=f'參與{legislator_count}個立委', index=False)
            
            # 3. 立委統計
            legislator_stats_data = self._generate_platform_legislator_statistics(platform)
            legislator_stats_df = pd.DataFrame(legislator_stats_data)
            legislator_stats_df.to_excel(writer, sheet_name='立委統計', index=False)
            
            # 4. 跨立委程度統計
            cross_degree_data = self._generate_platform_cross_legislator_degree_stats(platform)
            cross_degree_df = pd.DataFrame(cross_degree_data)
            cross_degree_df.to_excel(writer, sheet_name='跨立委程度統計', index=False)
            
            # 5. 高活躍跨立委用戶
            high_active_data = self._generate_platform_high_active_users(platform)
            high_active_df = pd.DataFrame(high_active_data)
            high_active_df.to_excel(writer, sheet_name='高活躍跨立委用戶', index=False)
            
            # 6. 時間分析
            time_analysis_data = self._generate_platform_time_analysis(platform)
            time_analysis_df = pd.DataFrame(time_analysis_data)
            time_analysis_df.to_excel(writer, sheet_name='時間分析', index=False)
        
        logger.info(f"📊 {platform.upper()}跨立委用戶分析報告已保存到: {output_file}")
    
    def _generate_platform_overview_statistics(self, platform: str) -> List[Dict]:
        """生成平台總覽統計（按立委分組）"""
        legislator_stats = defaultdict(lambda: {
            '立委姓名': '',
            '總留言數': 0,
            '有效留言數': 0,
            '獨特用戶數': 0,
            '用戶平均留言數': 0,
            '用戶留言標準差': 0,
            '用戶留言中位數': 0,
            '最活躍用戶留言數': 0,
            '單次留言用戶數': 0,
            '多次留言用戶數': 0,
            '重度用戶數(≥10次)': 0,
            '超級用戶數(≥50次)': 0,
            '有重複留言用戶數': 0,
            '重複留言比例(%)': 0,
            '跨貼文用戶數': 0
        })
        
        # 統計該平台各立委數據
        platform_data = self.platform_stats[platform]
        for user, data in platform_data.items():
            target = data.get('target', '')
            if not target:
                continue
            
            legislator_stats[target]['立委姓名'] = target
            legislator_stats[target]['總留言數'] += data['comment_count']
            legislator_stats[target]['有效留言數'] += data['comment_count']
            legislator_stats[target]['獨特用戶數'] += 1
            legislator_stats[target]['最活躍用戶留言數'] = max(
                legislator_stats[target]['最活躍用戶留言數'], 
                data['comment_count']
            )
            
            if data['comment_count'] == 1:
                legislator_stats[target]['單次留言用戶數'] += 1
            else:
                legislator_stats[target]['多次留言用戶數'] += 1
            
            if data['comment_count'] >= 10:
                legislator_stats[target]['重度用戶數(≥10次)'] += 1
            
            if data['comment_count'] >= 50:
                legislator_stats[target]['超級用戶數(≥50次)'] += 1
        
        # 計算統計數據
        result = []
        for legislator, stats in legislator_stats.items():
            if stats['獨特用戶數'] > 0:
                stats['用戶平均留言數'] = round(stats['總留言數'] / stats['獨特用戶數'], 2)
                stats['用戶留言標準差'] = 0  # 簡化處理
                stats['用戶留言中位數'] = 1  # 簡化處理
                stats['有重複留言用戶數'] = 0  # 簡化處理
                stats['重複留言比例(%)'] = 0  # 簡化處理
                stats['跨貼文用戶數'] = stats['多次留言用戶數']  # 簡化處理
                result.append(stats)
        
        return result
    
    def _generate_platform_active_users_ranking(self, platform: str) -> List[Dict]:
        """生成平台活躍用戶排行"""
        platform_data = self.platform_stats[platform]
        users = []
        
        for user, data in platform_data.items():
            users.append({
                '立委姓名': data.get('target', ''),
                '排名': 0,  # 稍後排序
                '用戶名稱': user,
                '留言次數': data['comment_count'],
                '跨貼文數': 0  # 簡化處理
            })
        
        # 按留言次數排序
        users.sort(key=lambda x: x['留言次數'], reverse=True)
        
        # 添加排名
        for i, user in enumerate(users, 1):
            user['排名'] = i
        
        return users
    
    def _generate_platform_duplicate_comments(self, platform: str) -> List[Dict]:
        """生成平台重複留言詳情"""
        # 簡化實現，實際需要分析留言內容
        return []
    
    def _generate_platform_cross_legislator_analysis(self, platform: str) -> List[Dict]:
        """生成平台跨立委用戶分析"""
        platform_data = self.platform_stats[platform]
        user_legislator_map = defaultdict(lambda: {
            '用戶名稱': '',
            '參與立委數': 0,
            '總留言數': 0,
            '主要活動立委': '',
            '立委分布': '',
            '參與立委': '',
            '活動日期數': 0,
            '時間資訊': '',
            '最早活動': '',
            '最晚活動': ''
        })
        
        # 統計每個用戶參與的立委
        for user, data in platform_data.items():
            target = data.get('target', '')
            if not target:
                continue
            
            user_legislator_map[user]['用戶名稱'] = user
            user_legislator_map[user]['總留言數'] += data['comment_count']
            user_legislator_map[user]['參與立委數'] += 1
            
            # 簡化處理其他欄位
            user_legislator_map[user]['主要活動立委'] = target
            user_legislator_map[user]['立委分布'] = f"{target}({data['comment_count']}次, 100.0%)"
            user_legislator_map[user]['參與立委'] = target
            user_legislator_map[user]['活動日期數'] = 1
            user_legislator_map[user]['時間資訊'] = f"共1個日期"
            user_legislator_map[user]['最早活動'] = data.get('first_comment_date', '')
            user_legislator_map[user]['最晚活動'] = data.get('last_comment_date', '')
        
        # 只返回參與多個立委的用戶
        cross_users = [data for data in user_legislator_map.values() if data['參與立委數'] > 1]
        cross_users.sort(key=lambda x: x['參與立委數'], reverse=True)
        
        return cross_users
    
    def _get_platform_legislator_count_groups(self, platform: str) -> Dict[int, List[Dict]]:
        """按平台參與立委數分組"""
        groups = defaultdict(list)
        platform_data = self.platform_stats[platform]
        
        for user, data in platform_data.items():
            target = data.get('target', '')
            if target:
                groups[1].append({
                    '用戶名稱': user,
                    '參與立委數': 1,
                    '總留言數': data['comment_count'],
                    '主要活動立委': target,
                    '立委分布': f"{target}({data['comment_count']}次, 100.0%)",
                    '參與立委': target,
                    '活動日期數': 1,
                    '時間資訊': f"共1個日期",
                    '最早活動': data.get('first_comment_date', ''),
                    '最晚活動': data.get('last_comment_date', '')
                })
        
        return groups
    
    def _generate_platform_legislator_statistics(self, platform: str) -> List[Dict]:
        """生成平台立委統計"""
        legislator_stats = defaultdict(lambda: {
            '立委姓名': '',
            '總用戶數': 0,
            '跨立委用戶數': 0,
            '跨立委用戶比例(%)': 0,
            '總留言數': 0
        })
        
        platform_data = self.platform_stats[platform]
        for user, data in platform_data.items():
            target = data.get('target', '')
            if not target:
                continue
            
            legislator_stats[target]['立委姓名'] = target
            legislator_stats[target]['總用戶數'] += 1
            legislator_stats[target]['總留言數'] += data['comment_count']
        
        # 計算跨立委用戶比例（簡化處理）
        for legislator, stats in legislator_stats.items():
            stats['跨立委用戶數'] = 0  # 簡化處理
            stats['跨立委用戶比例(%)'] = 0  # 簡化處理
        
        return list(legislator_stats.values())
    
    def _generate_platform_cross_legislator_degree_stats(self, platform: str) -> List[Dict]:
        """生成平台跨立委程度統計"""
        groups = self._get_platform_legislator_count_groups(platform)
        
        result = []
        for count in sorted(groups.keys(), reverse=True):
            if count >= 2:  # 只統計參與2個以上立委的用戶
                result.append({
                    '參與立委數': count,
                    '用戶數': len(groups[count]),
                    '比例(%)': 0  # 簡化處理
                })
        
        return result
    
    def _generate_platform_high_active_users(self, platform: str) -> List[Dict]:
        """生成平台高活躍跨立委用戶"""
        cross_users = self._generate_platform_cross_legislator_analysis(platform)
        # 按總留言數排序，取前20名
        cross_users.sort(key=lambda x: x['總留言數'], reverse=True)
        return cross_users[:20]
    
    def _generate_platform_time_analysis(self, platform: str) -> List[Dict]:
        """生成平台時間分析"""
        # 簡化實現，返回活躍用戶的時間分析
        return self._generate_platform_high_active_users(platform)
    
    def _generate_overview_statistics(self) -> List[Dict]:
        """生成總覽統計（按立委分組）"""
        legislator_stats = defaultdict(lambda: {
            'legislator_name': '',
            'total_comments': 0,
            'valid_comments': 0,
            'unique_users': 0,
            'avg_comments_per_user': 0,
            'comment_std': 0,
            'comment_median': 0,
            'max_user_comments': 0,
            'single_comment_users': 0,
            'multiple_comment_users': 0,
            'heavy_users_10plus': 0,
            'super_users_50plus': 0,
            'duplicate_comment_users': 0,
            'duplicate_comment_ratio': 0,
            'cross_post_users': 0
        })
        
        # 統計各立委數據
            for platform, stats in self.platform_stats.items():
            for user, data in stats.items():
                target = data.get('target', '')
                if not target:
                    continue
                
                legislator_stats[target]['legislator_name'] = target
                legislator_stats[target]['total_comments'] += data['comment_count']
                legislator_stats[target]['valid_comments'] += data['comment_count']
                legislator_stats[target]['unique_users'] += 1
                legislator_stats[target]['max_user_comments'] = max(
                    legislator_stats[target]['max_user_comments'], 
                    data['comment_count']
                )
                
                if data['comment_count'] == 1:
                    legislator_stats[target]['single_comment_users'] += 1
                else:
                    legislator_stats[target]['multiple_comment_users'] += 1
                
                if data['comment_count'] >= 10:
                    legislator_stats[target]['heavy_users_10plus'] += 1
                
                if data['comment_count'] >= 50:
                    legislator_stats[target]['super_users_50plus'] += 1
        
        # 計算統計數據
        result = []
        for legislator, stats in legislator_stats.items():
            if stats['unique_users'] > 0:
                stats['avg_comments_per_user'] = round(stats['total_comments'] / stats['unique_users'], 2)
                stats['comment_std'] = 0  # 簡化處理
                stats['comment_median'] = 1  # 簡化處理
                stats['duplicate_comment_ratio'] = 0  # 簡化處理
                stats['cross_post_users'] = stats['multiple_comment_users']  # 簡化處理
                result.append(stats)
        
        return result
    
    def _generate_active_users_ranking(self) -> List[Dict]:
        """生成活躍用戶排行"""
        all_users = []
        
        for platform, stats in self.platform_stats.items():
                for user, data in stats.items():
                all_users.append({
                    'legislator_name': data.get('target', ''),
                    'rank': 0,  # 稍後排序
                    'user_name': user,
                    'comment_count': data['comment_count'],
                    'cross_post_count': 0  # 簡化處理
                })
        
        # 按留言次數排序
        all_users.sort(key=lambda x: x['comment_count'], reverse=True)
        
        # 添加排名
        for i, user in enumerate(all_users, 1):
            user['rank'] = i
        
        return all_users[:100]  # 取前100名
    
    def _generate_duplicate_comments(self) -> List[Dict]:
        """生成重複留言詳情"""
        # 簡化實現，實際需要分析留言內容
        return []
    
    def _generate_cross_legislator_analysis(self) -> List[Dict]:
        """生成跨立委用戶分析"""
        user_legislator_map = defaultdict(lambda: {
            'user_name': '',
            'legislator_count': 0,
            'total_comments': 0,
            'main_legislator': '',
            'legislator_distribution': '',
            'participated_legislators': '',
            'activity_days': 0,
            'time_info': '',
            'earliest_activity': '',
            'latest_activity': ''
        })
        
        # 統計每個用戶參與的立委
        for platform, stats in self.platform_stats.items():
            for user, data in stats.items():
                target = data.get('target', '')
                if not target:
                    continue
                
                user_legislator_map[user]['user_name'] = user
                user_legislator_map[user]['total_comments'] += data['comment_count']
                user_legislator_map[user]['legislator_count'] += 1
                
                # 簡化處理其他欄位
                user_legislator_map[user]['main_legislator'] = target
                user_legislator_map[user]['legislator_distribution'] = f"{target}({data['comment_count']}次)"
                user_legislator_map[user]['participated_legislators'] = target
                user_legislator_map[user]['activity_days'] = 1
                user_legislator_map[user]['time_info'] = f"共1個日期"
                user_legislator_map[user]['earliest_activity'] = data.get('first_comment_date', '')
                user_legislator_map[user]['latest_activity'] = data.get('last_comment_date', '')
        
        # 只返回參與多個立委的用戶
        cross_users = [data for data in user_legislator_map.values() if data['legislator_count'] > 1]
        cross_users.sort(key=lambda x: x['legislator_count'], reverse=True)
        
        return cross_users
    
    def _get_legislator_count_groups(self) -> Dict[int, List[Dict]]:
        """按參與立委數分組"""
        groups = defaultdict(list)
        
        for platform, stats in self.platform_stats.items():
            for user, data in stats.items():
                target = data.get('target', '')
                if target:
                    groups[1].append({
                        'user_name': user,
                        'legislator_count': 1,
                        'total_comments': data['comment_count'],
                        'main_legislator': target,
                        'legislator_distribution': f"{target}({data['comment_count']}次)",
                        'participated_legislators': target,
                        'activity_days': 1,
                        'time_info': f"共1個日期",
                        'earliest_activity': data.get('first_comment_date', ''),
                        'latest_activity': data.get('last_comment_date', '')
                    })
        
        return groups
    
    def _get_users_by_legislator_count(self, count: int) -> List[Dict]:
        """獲取指定參與立委數的用戶"""
        groups = self._get_legislator_count_groups()
        return groups.get(count, [])
    
    def _generate_legislator_statistics(self) -> List[Dict]:
        """生成立委統計"""
        legislator_stats = defaultdict(lambda: {
            'legislator_name': '',
            'total_users': 0,
            'cross_legislator_users': 0,
            'cross_legislator_ratio': 0,
            'total_comments': 0
        })
        
        for platform, stats in self.platform_stats.items():
            for user, data in stats.items():
                target = data.get('target', '')
                if not target:
                    continue
                
                legislator_stats[target]['legislator_name'] = target
                legislator_stats[target]['total_users'] += 1
                legislator_stats[target]['total_comments'] += data['comment_count']
        
        # 計算跨立委用戶比例（簡化處理）
        for legislator, stats in legislator_stats.items():
            stats['cross_legislator_users'] = 0  # 簡化處理
            stats['cross_legislator_ratio'] = 0  # 簡化處理
        
        return list(legislator_stats.values())
    
    def _generate_cross_legislator_degree_stats(self) -> List[Dict]:
        """生成跨立委程度統計"""
        groups = self._get_legislator_count_groups()
        
        result = []
        for count in sorted(groups.keys(), reverse=True):
            if count >= 2:  # 只統計參與2個以上立委的用戶
                result.append({
                    'participated_legislator_count': count,
                    'user_count': len(groups[count]),
                    'ratio_percent': 0  # 簡化處理
                })
        
        return result
    
    def _generate_high_active_users(self) -> List[Dict]:
        """生成高活躍跨立委用戶"""
        cross_users = self._generate_cross_legislator_analysis()
        # 按總留言數排序，取前20名
        cross_users.sort(key=lambda x: x['total_comments'], reverse=True)
        return cross_users[:20]
    
    def _generate_time_analysis(self) -> List[Dict]:
        """生成時間分析"""
        # 簡化實現，返回活躍用戶的時間分析
        return self._generate_high_active_users()

def main():
    """主函數"""
    analyzer = UserStatisticsAnalyzer()
    
    # 分析所有數據（使用MongoDB）
    report = analyzer.analyze_all_data(use_mongodb=True)
    
    # 保存統計結果
    json_file = analyzer.save_statistics()
    excel_files = analyzer.export_to_excel()
    
    # 打印摘要
    print("\n" + "="*50)
    print("📊 用戶統計分析摘要")
    print("="*50)
    print(f"總用戶數: {report['total_statistics']['total_users']:,}")
    print(f"總留言數: {report['total_statistics']['total_comments']:,}")
    print(f"總按讚數: {report['total_statistics']['total_likes']:,}")
    print("\n各平台統計:")
    for platform, stats in report['total_statistics']['platform_breakdown'].items():
        print(f"  {platform.upper()}: {stats['users']:,} 用戶, {stats['comments']:,} 留言, {stats['likes']:,} 按讚")
    
    # 打印情感分析統計
    if 'emotion_statistics' in report:
        print("\n情感分析統計:")
        print("情感標籤分布:")
        for label, count in report['emotion_statistics']['label_distribution'].items():
            print(f"  {label}: {count:,}")
        print("情緒分布:")
        for emotion, count in report['emotion_statistics']['emotion_distribution'].items():
            print(f"  {emotion}: {count:,}")
    
    print(f"\n📁 詳細報告已保存到:")
    print(f"  JSON: {json_file}")
    print(f"  Excel檔案:")
    for excel_file in excel_files:
        print(f"    - {excel_file}")

if __name__ == "__main__":
    main()
