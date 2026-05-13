#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
數據整合模組
整合所有平台的爬取資料並整理成gemini格式
"""

import os
import json
import logging
import re
from datetime import datetime, timedelta
from collections import defaultdict
from typing import Dict, List, Any, Optional
try:
    from crawler.pipeline.paths import resolve_crawler_layout
except ImportError:
    from pipeline.paths import resolve_crawler_layout

# 設置日誌
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

class DataIntegrator:
    """數據整合器，整合所有平台的爬取資料"""
    
    def __init__(self, base_dir="."):
        # 🔥 修正 base_dir 路徑：如果 base_dir 是 scripts 目錄，自動調整為上一層（backend 目錄）
        base_dir = os.path.abspath(base_dir)
        if os.path.basename(base_dir) == "scripts":
            # 如果 base_dir 是 scripts 目錄，調整為上一層
            base_dir = os.path.dirname(base_dir)
            logger.info(f"🔧 DataIntegrator: 檢測到 base_dir 是 scripts 目錄，自動調整為: {base_dir}")
        
        self.base_dir, self.crawler_dir, _ = resolve_crawler_layout(base_dir)
        self.data_dir = os.path.join(self.crawler_dir, "data")
        self.processed_dir = os.path.join(self.crawler_dir, "processed")
        self.user_data_dir = os.path.join(self.processed_dir, "user_data")
        
        # 驗證 crawler 目錄是否存在
        if not os.path.exists(self.crawler_dir):
            logger.warning(f"⚠️ DataIntegrator: 找不到 crawler 目錄: {self.crawler_dir}")
            logger.warning(f"💡 請確認 base_dir 設置正確（應該是 backend 目錄）")
        
        # 確保目錄存在
        os.makedirs(self.user_data_dir, exist_ok=True)

    
    def get_existing_mongodb_data(self, target_name: str, target_type: str) -> List[Dict]:
        """
        從MongoDB獲取現有資料
        
        Args:
            target_name: 目標名稱
            target_type: 目標類型
            
        Returns:
            List[Dict]: 現有資料列表
        """
        try:
            from pymongo import MongoClient
            client = MongoClient('mongodb://localhost:27017/')
            db = client['legislator_recall']
            collection = db['crawler_data']
            
            # 查詢現有資料
            query = {
                'target': target_name,
                'target_type': target_type
            }
            
            existing_data = list(collection.find(query))
            logger.info(f"🔍 從MongoDB找到 {len(existing_data)} 條 {target_type} 資料")
            
            return existing_data
            
        except Exception as e:
            logger.error(f"❌ 獲取MongoDB資料失敗: {e}")
            return []
    
    def copy_to_politicians_collection(self, legislator_data: List[Dict], target_name: str) -> bool:
        """
        將legislator資料複製到crawler_data collection（修正：統一儲存在crawler_data）
        
        Args:
            legislator_data: legislator資料列表
            target_name: 目標名稱
            
        Returns:
            bool: 複製是否成功
        """
        try:
            from pymongo import MongoClient
            client = MongoClient('mongodb://localhost:27017/')
            db = client['legislator_recall']
            crawler_data_collection = db['crawler_data']  # 修正：使用crawler_data collection
            
            # 準備複製的資料
            politician_data = []
            for item in legislator_data:
                # 創建副本，修改target_type
                politician_item = item.copy()
                politician_item['target_type'] = 'politician'
                politician_item['original_target_type'] = 'legislator'  # 記錄原始類型
                politician_item['copied_at'] = datetime.now().isoformat()
                politician_data.append(politician_item)
            
            # 批量插入到crawler_data collection（修正：統一儲存）
            if politician_data:
                crawler_data_collection.insert_many(politician_data)
                logger.info(f"✅ 成功複製 {len(politician_data)} 條資料到crawler_data collection (target_type: politician)")
                return True
            else:
                logger.warning(f"⚠️ 沒有資料需要複製")
                return False
                
        except Exception as e:
            logger.error(f"❌ 複製到crawler_data collection失敗: {e}")
            return False
    
    def normalize_date_properly(self, date_str: str, platform: str, filename: str = "", crawl_date: str = None) -> Optional[str]:
        """
        正確的日期標準化函數 - 不使用今天日期作為預設值
        
        Args:
            date_str: 原始日期字串
            platform: 平台名稱
            filename: 檔案名稱（用於提取日期）
            crawl_date: 爬取日期（用於相對時間計算）
            
        Returns:
            標準化的日期字串，如果無法解析則返回 None
        """
        if not date_str or date_str.strip() == '':
            return None
        
        try:
            # PTT日期格式處理
            if platform == 'ptt':
                # 處理 ISO 格式: "2025-06-14T11:06:00"
                if 'T' in date_str and ':' in date_str:
                    try:
                        dt = datetime.fromisoformat(date_str.replace('Z', '+00:00'))
                        return dt.strftime('%Y-%m-%d')
                    except:
                        pass
                
                # 處理舊格式: "2025/01/07 01:00"
                if '/' in date_str and ' ' in date_str:
                    date_part, time_part = date_str.split(' ', 1)
                    year, month, day = date_part.split('/')
                    return f"{year}-{month.zfill(2)}-{day.zfill(2)}"
                elif '/' in date_str:
                    year, month, day = date_str.split('/')
                    return f"{year}-{month.zfill(2)}-{day.zfill(2)}"
            
            # Threads日期格式處理
            elif platform == 'threads':
                # 處理 ISO 格式: "2025-09-09T06:25:20.000Z"
                if 'T' in date_str and 'Z' in date_str:
                    try:
                        dt = datetime.fromisoformat(date_str.replace('Z', '+00:00'))
                        return dt.strftime('%Y-%m-%d')
                    except:
                        pass
                
                # 處理 ISO 格式: "2025-09-09T06:25:20"
                if 'T' in date_str and ':' in date_str:
                    try:
                        dt = datetime.fromisoformat(date_str)
                        return dt.strftime('%Y-%m-%d')
                    except:
                        pass
                
                # 處理 "now" 相對時間
                if date_str.lower() == 'now' and crawl_date:
                    return self._parse_relative_time_with_base(date_str, crawl_date)
                
                # 處理標準格式: "2025-07-21"
                if '-' in date_str and len(date_str) == 10:
                    return date_str
            
            # YouTube日期格式處理
            elif platform == 'youtube':
                # 首先處理 ISO 8601 格式: "2025-08-24T04:01:16Z" 或 "2025-08-24T04:01:16"
                if 'T' in date_str and (':' in date_str or 'Z' in date_str):
                    try:
                        # 處理帶 Z 的格式: "2025-08-24T04:01:16Z"
                        if date_str.endswith('Z'):
                            dt = datetime.fromisoformat(date_str.replace('Z', '+00:00'))
                        # 處理不帶時區的格式: "2025-08-24T04:01:16"
                        else:
                            dt = datetime.fromisoformat(date_str)
                        return dt.strftime('%Y-%m-%d')
                    except Exception as e:
                        logger.debug(f"ISO 格式解析失敗: {date_str} - {e}")
                        pass
                
                # 其次嘗試從文件名提取實際日期
                if filename:
                    parts = filename.replace('.json', '').split('_')
                    if len(parts) >= 2:
                        file_date = parts[1]  # 20250822
                        try:
                            year = file_date[:4]
                            month = file_date[4:6]
                            day = file_date[6:8]
                            return f"{year}-{month}-{day}"
                        except:
                            pass
                
                # 如果有爬取日期，使用爬取日期作為基準計算相對時間
                if crawl_date:
                    return self._parse_relative_time_with_base(date_str, crawl_date)
                else:
                    # 如果沒有爬取日期，嘗試解析相對時間但不使用今天日期
                    return self._parse_relative_time_safe(date_str)
            
            return date_str
            
        except Exception as e:
            logger.warning(f"⚠️ 日期標準化失敗: {date_str} - {e}")
            return None
    
    def _parse_relative_time_with_base(self, relative_time: str, base_date: str) -> Optional[str]:
        """使用指定基準日期解析相對時間"""
        if not relative_time or not base_date:
            return None
        
        try:
            # 解析基準日期 - 支援多種格式
            if 'T' in base_date and '.' in base_date:
                # 格式: "2025-08-05T17:21:41.888104"
                base_datetime = datetime.fromisoformat(base_date.split('.')[0])
            elif ' ' in base_date and ':' in base_date:
                # 格式: "2025-09-05 17:53:00"
                base_datetime = datetime.strptime(base_date, '%Y-%m-%d %H:%M:%S')
            else:
                # 格式: "2025-09-05"
                base_datetime = datetime.strptime(base_date, '%Y-%m-%d')
            
            # 清理相對時間字串
            cleaned_time = relative_time.strip()
            if '：' in cleaned_time:
                cleaned_time = cleaned_time.split('：')[-1].strip()
            if ':' in cleaned_time:
                cleaned_time = cleaned_time.split(':')[-1].strip()
            
            # 解析相對時間
            if cleaned_time.lower() == 'now':
                # "now" 表示爬取時間當天
                return base_datetime.strftime('%Y-%m-%d')
            elif "天前" in cleaned_time:
                match = re.search(r'(\d+)\s*天前', cleaned_time)
                if match:
                    days = int(match.group(1))
                    return (base_datetime - timedelta(days=days)).strftime('%Y-%m-%d')
            elif "小時前" in cleaned_time:
                match = re.search(r'(\d+)\s*小時前', cleaned_time)
                if match:
                    hours = int(match.group(1))
                    return (base_datetime - timedelta(hours=hours)).strftime('%Y-%m-%d')
            elif "分鐘前" in cleaned_time:
                match = re.search(r'(\d+)\s*分鐘前', cleaned_time)
                if match:
                    minutes = int(match.group(1))
                    return (base_datetime - timedelta(minutes=minutes)).strftime('%Y-%m-%d')
            elif "週前" in cleaned_time or "周前" in cleaned_time:
                match = re.search(r'(\d+)\s*[週周]前', cleaned_time)
                if match:
                    weeks = int(match.group(1))
                    return (base_datetime - timedelta(weeks=weeks)).strftime('%Y-%m-%d')
            elif "個月前" in cleaned_time:
                match = re.search(r'(\d+)\s*個月前', cleaned_time)
                if match:
                    months = int(match.group(1))
                    return (base_datetime - timedelta(days=months*30)).strftime('%Y-%m-%d')
            if " 天前" in cleaned_time:
                match = re.search(r'(\d+)\s*天前', cleaned_time)
                if match:
                    days = int(match.group(1))
                    return (base_datetime - timedelta(days=days)).strftime('%Y-%m-%d')
            elif " 小時前" in cleaned_time:
                match = re.search(r'(\d+)\s*小時前', cleaned_time)
                if match:
                    hours = int(match.group(1))
                    return (base_datetime - timedelta(hours=hours)).strftime('%Y-%m-%d')
            elif " 分鐘前" in cleaned_time:
                match = re.search(r'(\d+)\s*分鐘前', cleaned_time)
                if match:
                    minutes = int(match.group(1))
                    return (base_datetime - timedelta(minutes=minutes)).strftime('%Y-%m-%d')
            elif " 週前" in cleaned_time or " 周前" in cleaned_time:
                match = re.search(r'(\d+)\s*[週周]前', cleaned_time)
                if match:
                    weeks = int(match.group(1))
                    return (base_datetime - timedelta(weeks=weeks)).strftime('%Y-%m-%d')
            elif " 個月前" in cleaned_time:
                match = re.search(r'(\d+)\s*個月前', cleaned_time)
                if match:
                    months = int(match.group(1))
                    return (base_datetime - timedelta(days=months*30)).strftime('%Y-%m-%d')
            
            return None
            
        except Exception as e:
            logger.warning(f"⚠️ 相對時間解析失敗: {relative_time} - {e}")
            return None
    
    def _parse_relative_time_safe(self, relative_time: str) -> Optional[str]:
        """安全的相對時間解析 - 不返回今天日期"""
        if not relative_time:
            return None
        
        # 如果無法解析相對時間，返回 None 而不是今天日期
        # 這樣可以避免錯誤地將無法解析的日期標記為今天
        logger.warning(f"⚠️ 無法解析相對時間且無基準日期: {relative_time}")
        return None
    
    def integrate_all_platform_data(self, legislator_name: str, target_type: str = "legislator") -> List[Dict]:
        """
        整合所有平台的數據
        
        Args:
            legislator_name: 立委或政治人物姓名
            target_type: 目標類型，"legislator" 或 "politician"
            
        Returns:
            List[Dict]: 整合後的標準化數據列表
        """
        logger.info(f"🔄 開始整合 {legislator_name} 的所有平台數據...")
        logger.info(f"  📁 數據目錄: {self.data_dir}")
        
        all_data = []
        
        # 整合各平台數據
        platforms = ['youtube', 'ptt', 'threads', 'facebook']
        
        for platform in platforms:
            platform_data = self.load_platform_data(legislator_name, platform, target_type)
            if platform_data:
                all_data.extend(platform_data)
                logger.info(f"  ✅ {platform}: {len(platform_data)} 筆數據")
            else:
                logger.debug(f"  ⚠️ {platform}: 無數據")
        
        # 生成整合報告
        if all_data:
            logger.info(f"📊 整合完成: {legislator_name} 共 {len(all_data)} 筆數據")
            # 保存整合後的數據到 alldata 文件
            self.save_integrated_data(legislator_name, all_data, target_type)
        else:
            logger.warning(f"⚠️ {legislator_name} 整合完成，但沒有找到任何數據")
            logger.warning(f"  💡 請檢查數據文件是否存在於: {self.data_dir}")
        
        return all_data
    
    def save_integrated_data(self, legislator_name: str, integrated_data: List[Dict], target_type: str = "legislator") -> None:
        """
        保存整合後的數據到 alldata 文件
        
        Args:
            legislator_name: 立委姓名
            integrated_data: 整合後的數據
            target_type: 目標類型 (legislator/politician/event)
        """
        try:
            # 創建 alldata 目錄（支援新的資料夾結構）
            alldata_dir = os.path.join(self.processed_dir, 'alldata', target_type)
            os.makedirs(alldata_dir, exist_ok=True)
            
            # 保存整合後的數據
            alldata_file = os.path.join(alldata_dir, f"{legislator_name}_alldata.json")
            with open(alldata_file, 'w', encoding='utf-8') as f:
                json.dump(integrated_data, f, ensure_ascii=False, indent=2)
            
            logger.info(f"💾 整合數據已保存: {alldata_file} (target_type: {target_type})")
            
        except Exception as e:
            logger.error(f"❌ 保存整合數據失敗: {e}")
    
    def load_platform_data(self, legislator_name: str, platform: str, target_type: str = "legislator") -> List[Dict]:
        """載入並標準化特定平台的數據"""
        platform_dir = os.path.join(self.data_dir, platform)
        if not os.path.exists(platform_dir):
            logger.debug(f"  ⚠️ {platform} 平台目錄不存在: {platform_dir}")
            return []
        
        # 支援新的資料夾結構
        target_type_dir = os.path.join(platform_dir, target_type)
        if os.path.exists(target_type_dir):
            # 新結構：platform/target_type/*.json
            data_file = os.path.join(target_type_dir, f"{legislator_name}.json")
        else:
            # 舊結構：platform/*.json（向後兼容）
            data_file = os.path.join(platform_dir, f"{legislator_name}.json")
        
        if not os.path.exists(data_file):
            logger.debug(f"  ⚠️ {platform} 數據文件不存在: {data_file}")
            return []
        
        logger.info(f"  📂 找到 {platform} 數據文件: {data_file}")
        
        try:
            with open(data_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            # 標準化數據格式
            normalized_data = self.normalize_platform_data(data, platform, target_type)
            return normalized_data
        except Exception as e:
            logger.error(f"❌ 載入 {platform} 數據失敗: {e}")
            return []
    
    def normalize_platform_data(self, data: Any, platform: str, target_type: str = "legislator") -> List[Dict]:
        """標準化平台數據格式"""
        try:
            normalized = []
            
            if platform == 'youtube':
                if isinstance(data, list):
                    for video in data:
                        if isinstance(video, dict):
                            # 修復：使用實際的YouTube數據結構
                            video_title = video.get('影片標題', '')
                            video_url = video.get('影片網址', '')
                            channel_name = video.get('頻道名稱', '')
                            publish_time = video.get('發布時間', '')
                            view_count = video.get('觀看次數', '0')
                            
                            # 提取爬取日期用於相對時間計算
                            crawl_date = video.get('爬取時間', '')  # 爬取日期
                            if not crawl_date:
                                crawl_date = video.get('added_time', '')  # 備用日期
                            if not crawl_date:
                                crawl_date = video.get('post_time', '')  # 備用日期
                            
                            # 處理留言資料
                            comments_data = video.get('留言資料', [])
                            for comment in comments_data:
                                if isinstance(comment, dict):
                                    # 處理主留言
                                    main_comment = comment.get('主留言', {})
                                    if main_comment:
                                        # 使用正確的日期標準化
                                        comment_time = main_comment.get('留言時間', '')
                                        normalized_time = self.normalize_date_properly(
                                            comment_time, 'youtube', '', crawl_date
                                        )
                                        
                                        if normalized_time:  # 只有當日期可以正確解析時才添加
                                            normalized_item = {
                                                'platform': 'youtube',
                                                'title': video_title,
                                                'user': main_comment.get('用戶名', ''),
                                                'content': main_comment.get('留言內容', ''),
                                                'time': comment_time,  # 保留原始時間
                                                'normalized_time': normalized_time,  # 添加標準化時間
                                                'likes': main_comment.get('按讚數', '0'),
                                                'video_url': video_url,
                                                'channel_name': channel_name,
                                                'publish_time': publish_time,
                                                'view_count': view_count,
                                                'target_type': target_type
                                            }
                                            # 保留 recall_group（如果有的話）
                                            if comment.get('recall_group'):
                                                normalized_item['recall_group'] = comment.get('recall_group')
                                            elif video.get('recall_group'):
                                                normalized_item['recall_group'] = video.get('recall_group')
                                            normalized.append(normalized_item)
                                    
                                    # 處理回覆
                                    replies = comment.get('回覆', [])
                                    for reply in replies:
                                        if isinstance(reply, dict):
                                            # 使用正確的日期標準化
                                            reply_time = reply.get('回覆留言時間', '')
                                            normalized_reply_time = self.normalize_date_properly(
                                                reply_time, 'youtube', '', crawl_date
                                            )
                                            
                                            if normalized_reply_time:  # 只有當日期可以正確解析時才添加
                                                normalized_reply_item = {
                                                    'platform': 'youtube',
                                                    'title': video_title,
                                                    'user': reply.get('回覆留言用戶', ''),
                                                    'content': reply.get('回覆留言內容', ''),
                                                    'time': reply_time,  # 保留原始時間
                                                    'normalized_time': normalized_reply_time,  # 添加標準化時間
                                                    'likes': reply.get('回覆留言按讚數', '0'),
                                                    'video_url': video_url,
                                                    'channel_name': channel_name,
                                                    'publish_time': publish_time,
                                                    'view_count': view_count,
                                                    'is_reply': True
                                                }
                                                # 保留 recall_group（如果有的話）
                                                if reply.get('recall_group'):
                                                    normalized_reply_item['recall_group'] = reply.get('recall_group')
                                                elif comment.get('recall_group'):
                                                    normalized_reply_item['recall_group'] = comment.get('recall_group')
                                                elif video.get('recall_group'):
                                                    normalized_reply_item['recall_group'] = video.get('recall_group')
                                                normalized.append(normalized_reply_item)
            
            elif platform == 'ptt':
                if isinstance(data, list):
                    for comment in data:
                        if isinstance(comment, dict):
                            # 提取爬取時間用於相對時間計算
                            crawl_time = comment.get('crawl_time', '')
                            
                            # 處理評論時間（優先使用 comment_date）
                            comment_time = comment.get('comment_date', '')
                            if not comment_time:
                                comment_time = comment.get('post_date', '')
                            if not comment_time:
                                comment_time = comment.get('時間', '')
                            
                            normalized_comment_time = self.normalize_date_properly(
                                comment_time, 'ptt', '', crawl_time
                            )
                            
                            if normalized_comment_time:  # 只有當日期可以正確解析時才添加
                                normalized_item = {
                                    'platform': 'ptt',
                                    'title': comment.get('post_title', ''),
                                    'user': comment.get('comment_author', ''),
                                    'content': comment.get('comment_content', ''),
                                    'time': comment_time,  # 保留原始時間
                                    'normalized_time': normalized_comment_time,  # 添加標準化時間
                                    'url': comment.get('url', ''),
                                    'board': comment.get('看板', ''),
                                    'comment_tag': comment.get('comment_tag', ''),
                                    'post_id': comment.get('post_id', ''),
                                    'target_type': target_type
                                }
                                # 保留 recall_group（如果有的話）
                                if comment.get('recall_group'):
                                    normalized_item['recall_group'] = comment.get('recall_group')
                                normalized.append(normalized_item)
            
            elif platform == 'threads':
                # Threads數據格式處理 - 支援新格式
                if isinstance(data, list):
                    for post in data:
                        if isinstance(post, dict):
                            # 檢查是否為新格式（直接包含內容）
                            if 'content' in post and 'user' in post:
                                # 新格式：直接處理
                                post_time = post.get('time', '')
                                normalized_post_time = self.normalize_date_properly(
                                    post_time, 'threads', '', ''
                                )
                                
                                if normalized_post_time:  # 只有當日期可以正確解析時才添加
                                    normalized_item = {
                                        'platform': 'threads',
                                        'title': post.get('content', '')[:100] + '...' if len(post.get('content', '')) > 100 else post.get('content', ''),
                                        'user': post.get('user', ''),
                                        'content': post.get('content', ''),
                                        'time': post_time,
                                        'normalized_time': normalized_post_time,
                                        'url': post.get('url', ''),
                                        'likes': post.get('likes', 0),
                                        'comments': post.get('comments', 0),
                                        'shares': post.get('shares', 0),
                                        'is_reply': post.get('is_reply', False),
                                        'target_type': target_type
                                    }
                                    # 保留 recall_group（如果有的話）
                                    if post.get('recall_group'):
                                        normalized_item['recall_group'] = post.get('recall_group')
                                    normalized.append(normalized_item)
                            else:
                                # 舊格式：處理主貼文
                                crawl_time = post.get('抓取時間', '')
                                main_post = post.get('主貼文', {})
                                if main_post:
                                    post_time = main_post.get('時間', '')
                                    normalized_post_time = self.normalize_date_properly(
                                        post_time, 'threads', '', crawl_time
                                    )
                                    
                                    if normalized_post_time:  # 只有當日期可以正確解析時才添加
                                        normalized_item = {
                                            'platform': 'threads',
                                            'title': main_post.get('內容', ''),
                                            'user': main_post.get('用戶', ''),
                                            'content': main_post.get('內容', ''),
                                            'time': post_time,  # 保留原始時間
                                            'normalized_time': normalized_post_time,  # 添加標準化時間
                                            'likes': '0',  # 主貼文沒有按讚數
                                            'url': post.get('threads_post_url', ''),
                                            'post_id': post.get('threads_post_id', ''),
                                            'crawl_time': crawl_time
                                        }
                                        # 保留 recall_group（如果有的話）
                                        if main_post.get('recall_group'):
                                            normalized_item['recall_group'] = main_post.get('recall_group')
                                        elif post.get('recall_group'):
                                            normalized_item['recall_group'] = post.get('recall_group')
                                        normalized.append(normalized_item)
                                
                                # 處理回覆
                                replies = post.get('回覆', [])
                                for reply in replies:
                                    if isinstance(reply, dict):
                                        reply_time = reply.get('時間', '')
                                        normalized_reply_time = self.normalize_date_properly(
                                            reply_time, 'threads', '', crawl_time
                                        )
                                        
                                        if normalized_reply_time:  # 只有當日期可以正確解析時才添加
                                            normalized_reply_item = {
                                                'platform': 'threads',
                                                'title': main_post.get('內容', ''),
                                                'user': reply.get('用戶', ''),
                                                'content': reply.get('留言', ''),
                                                'time': reply_time,  # 保留原始時間
                                                'normalized_time': normalized_reply_time,  # 添加標準化時間
                                                'likes': str(reply.get('按讚數', 0)),
                                                'url': post.get('threads_post_url', ''),
                                                'post_id': post.get('threads_post_id', ''),
                                                'comment_id': reply.get('threads_comment_id', ''),
                                                'crawl_time': crawl_time
                                            }
                                            # 保留 recall_group（如果有的話）
                                            if reply.get('recall_group'):
                                                normalized_reply_item['recall_group'] = reply.get('recall_group')
                                            elif main_post.get('recall_group'):
                                                normalized_reply_item['recall_group'] = main_post.get('recall_group')
                                            elif post.get('recall_group'):
                                                normalized_reply_item['recall_group'] = post.get('recall_group')
                                            normalized.append(normalized_reply_item)
            
            return normalized
            
        except Exception as e:
            logger.error(f"❌ 標準化 {platform} 數據失敗: {e}")
            return []
    
    def process_to_gemini_format(self, integrated_data: List[Dict], legislator_name: str, target_type: str = "legislator") -> Dict[str, Any]:
        """
        將整合數據處理成Gemini分析格式
        
        Args:
            integrated_data: 整合後的標準化數據列表
            legislator_name: 立委姓名
            
        Returns:
            Dict: Gemini格式的數據
        """
        logger.info(f"🧠 開始處理 {legislator_name} 的數據為Gemini格式...")
        
        gemini_data = {}
        
        # 按平台分組處理數據
        platform_data = {}
        for item in integrated_data:
            platform = item.get('platform', 'unknown')
            if platform not in platform_data:
                platform_data[platform] = []
            platform_data[platform].append(item)
        
        for platform, data in platform_data.items():
            logger.info(f"  🔄 處理 {platform} 平台數據... (共 {len(data)} 筆)")
            
            # 直接處理已標準化的數據
            try:
                processed_users = self.process_normalized_data(data, platform, target_type)
                gemini_data.update(processed_users)
                logger.info(f"  ✅ {platform} 平台處理完成，處理了 {len(processed_users)} 位用戶")
            except Exception as e:
                logger.error(f"  ❌ {platform} 平台處理失敗: {e}")
                import traceback
                logger.error(traceback.format_exc())
                continue
        
        # 為每個用戶添加平台信息（統一使用 platform 欄位）
        # 同時提取 recall_group（如果有的話）
        recall_group = None
        
        # 從 integrated_data 中提取 recall_group
        for item in integrated_data:
            if item.get('recall_group'):
                recall_group = item.get('recall_group')
                break
        
        for user_name, user_data in gemini_data.items():
            if isinstance(user_data, dict) and 'comments' in user_data:
                # 提取平台信息
                platforms = set()
                for comment in user_data['comments']:
                    if 'platform' in comment:
                        platforms.add(comment['platform'])
                
                # 設置用戶層級的 platform
                final_platform = ','.join(sorted(platforms)) if platforms else 'unknown'
                user_data['platform'] = final_platform
                logger.debug(f"🔍 用戶 {user_name} 的平台信息: platforms={platforms}, final_platform={final_platform}")
                
                # 添加 recall_group（如果有的話）
                if recall_group:
                    user_data['recall_group'] = recall_group
        
        # 保存Gemini格式數據（支援新的資料夾結構）
        user_data_target_dir = os.path.join(self.user_data_dir, target_type)
        os.makedirs(user_data_target_dir, exist_ok=True)
        gemini_file = os.path.join(user_data_target_dir, f"{legislator_name}_gemini_format.json")
        logger.info(f"💾 保存Gemini格式數據到: {gemini_file} (共 {len(gemini_data)} 位用戶)")
        with open(gemini_file, 'w', encoding='utf-8') as f:
            json.dump(gemini_data, f, ensure_ascii=False, indent=2)
        logger.info(f"✅ Gemini格式數據保存完成")
        # 計算總用戶數
        total_users = 0
        for platform_data in gemini_data.values():
            if isinstance(platform_data, dict):
                total_users += len(platform_data)
        
        logger.info(f"📊 共處理 {total_users} 位用戶")
        
        return gemini_data
    
    def process_normalized_data(self, data: List[Dict], platform: str, target_type: str = "legislator") -> Dict[str, Any]:
        """處理已標準化的數據為Gemini格式"""
        processed_users = {}
        
        for item in data:
            try:
                user_id = item.get('user', '').strip()
                if not user_id:
                    continue
                
                comment_text = item.get('content', '').strip()
                if not comment_text:
                    continue
                
                # 使用標準化後的時間
                comment_time = item.get('normalized_time', item.get('time', ''))
                
                # 構建留言數據
                comment_data = {
                    '標題': item.get('title', ''),
                    '留言內容': comment_text,
                    '日期': comment_time,  # 使用標準化後的時間
                    'platform': platform,
                    'target_type': item.get('target_type', target_type)  # 使用傳入的 target_type
                }
                logger.debug(f"🔍 設置 comment_data platform: {platform} for user {user_id}")
                
                # 添加到用戶數據
                if user_id not in processed_users:
                    processed_users[user_id] = {
                        'comments': [],
                        'latest_date': comment_time,
                        'comment_count': 0,
                        'platform': platform  # 添加平台欄位
                    }
                
                processed_users[user_id]['comments'].append(comment_data)
                processed_users[user_id]['comment_count'] += 1
                
                # 更新最新日期
                if comment_time and (not processed_users[user_id]['latest_date'] or comment_time > processed_users[user_id]['latest_date']):
                    processed_users[user_id]['latest_date'] = comment_time
                        
            except Exception as e:
                logger.warning(f"⚠️ 處理{platform}數據項目失敗: {e}")
                continue
        return processed_users
    
    def process_youtube_data(self, data: List[Dict], platform: str) -> Dict[str, Any]:
        """
        處理YouTube數據為Gemini格式 - 支援多層回覆結構
        
        結構：
        - 主留言：第一層
        - 回覆：第二層（直接回覆主留言）
        - 回覆的回覆：第三層（回覆第二層，回覆內容開頭是 @第二層用戶名）
        - 以此類推...
        
        儲存方式：
        - 主留言：儲存在用戶的 '主留言' 欄位
        - 第一層回覆：儲存在用戶的 '第一層回覆' 欄位
        - 第二層回覆：儲存在用戶的 '第二層回覆' 欄位
        - 以此類推...
        """
        processed_users = {}
        for item in data:
            try:
                # 🔥 修復：使用實際的YouTube數據結構
                comments_data = item.get('留言資料', [])
                if not comments_data:
                    logger.debug(f"  ⚠️ 項目無留言資料: {item.get('影片標題', 'Unknown')}")
                    continue
                
                logger.debug(f"  📝 處理 {len(comments_data)} 條留言...")
                
                # 處理每個留言
                for comment_item in comments_data:
                    # 處理主留言
                    main_comment = comment_item.get('主留言', {})
                    if main_comment:
                        # 添加影片信息到主留言
                        main_comment_with_video = main_comment.copy()
                        main_comment_with_video['標題'] = item.get('video_title', '')
                        main_comment_with_video['video_url'] = item.get('video_url', '')
                        main_comment_with_video['view_count'] = item.get('view_count', '0')
                        self._process_single_comment_with_layers(
                            main_comment_with_video, 
                            platform, 
                            processed_users,
                            layer=1,  # 主留言是第一層
                            parent_comment=None
                        )
                    
                    # 處理回覆（遞迴處理多層回覆）
                    replies = comment_item.get('回覆', [])
                    for reply in replies:
                        # 添加影片信息到回覆
                        reply_with_video = reply.copy()
                        reply_with_video['標題'] = item.get('video_title', '')
                        reply_with_video['video_url'] = item.get('video_url', '')
                        reply_with_video['view_count'] = item.get('view_count', '0')
                        
                        # 構建回覆鏈路：包含主留言
                        reply_chain = []
                        if main_comment:
                            main_user = main_comment.get('用戶名', '').strip()
                            main_content = main_comment.get('留言內容', '').strip()
                            main_time = main_comment.get('留言時間', '')
                            if main_user and main_content:
                                reply_chain.append({
                                    '用戶': main_user,
                                    '內容': main_content,
                                    '日期': main_time,
                                    '層級': 1  # 主留言
                                })
                        
                        self._process_single_comment_with_layers(
                            reply_with_video, 
                            platform, 
                            processed_users,
                            layer=2,  # 第一層回覆是第二層
                            parent_comment=main_comment,
                            reply_chain=reply_chain  # 傳遞回覆鏈路
                        )
                        
            except Exception as e:
                logger.warning(f"⚠️ 處理YouTube數據項目失敗: {e}")
                continue
        
        logger.info(f"  ✅ YouTube數據處理完成，共處理 {len(processed_users)} 位用戶")
        return processed_users
    
    def _process_single_comment_with_layers(self, comment: Dict, platform: str, 
                                           processed_users: Dict[str, Any],
                                           layer: int = 1, parent_comment: Dict = None,
                                           reply_chain: List[Dict] = None):
        """
        處理單個留言（支援多層回覆結構）
        
        Args:
            comment: 留言數據
            platform: 平台名稱
            processed_users: 已處理的用戶數據
            layer: 層級（1=主留言, 2=第一層回覆, 3=第二層回覆, ...）
            parent_comment: 父留言（用於判斷回覆關係）
            reply_chain: 回覆鏈路（包含所有前序留言，用於構建完整的分層結構）
        """
        try:
            # 提取用戶信息
            user_id = comment.get('用戶名', '').strip() or comment.get('回覆留言用戶', '').replace('@', '').strip()
            if not user_id or user_id == '':
                logger.debug(f"  ⚠️ 用戶名為空: {comment}")
                return
            
            # 提取留言內容
            comment_text = comment.get('留言內容', '').strip() or comment.get('回覆留言內容', '').strip()
            if not comment_text:
                logger.debug(f"  ⚠️ 留言內容為空: {comment}")
                return
            
            # 提取標題（從父級獲取）
            title = comment.get('標題', '')
            
            # 提取時間
            comment_time = comment.get('留言時間', '') or comment.get('回覆留言時間', '')
            
            # 初始化用戶數據
            if user_id not in processed_users:
                processed_users[user_id] = {
                    'comments': [],
                    'latest_date': comment_time,
                    'comment_count': 0,
                    '主留言': [],  # 第一層：主留言
                    '第一層回覆': [],  # 第二層：回覆主留言
                    '第二層回覆': [],  # 第三層：回覆第一層回覆
                    '第三層回覆': [],  # 第四層：回覆第二層回覆
                    # 可以繼續擴展更多層級
                }
            
            # 🔥 構建回覆鏈路：如果當前留言是回覆，將父留言鏈路加入
            if reply_chain is None:
                reply_chain = []
            
            # 如果有父留言，將父留言加入鏈路
            if parent_comment:
                parent_user = parent_comment.get('用戶名', '').strip() or parent_comment.get('回覆留言用戶', '').replace('@', '').strip()
                parent_content = parent_comment.get('留言內容', '').strip() or parent_comment.get('回覆留言內容', '').strip()
                if parent_user and parent_content:
                    # 將父留言加入鏈路（如果還沒有的話）
                    parent_comment_data = {
                        '用戶': parent_user,
                        '內容': parent_content,
                        '日期': parent_comment.get('留言時間', '') or parent_comment.get('回覆留言時間', ''),
                        '層級': layer - 1  # 父留言的層級
                    }
                    # 檢查是否已在鏈路中（避免重複）
                    if not any(c.get('用戶') == parent_user and c.get('內容') == parent_content for c in reply_chain):
                        reply_chain.append(parent_comment_data)
            
            # 🔥 將回覆鏈路中的所有前序留言加入到當前用戶的分層結構中
            for chain_item in reply_chain:
                chain_layer = chain_item.get('層級', 1)
                chain_layer_key = self._get_layer_key(chain_layer)
                chain_user = chain_item.get('用戶', '')
                chain_content = chain_item.get('內容', '')
                chain_date = chain_item.get('日期', '')
                
                # 檢查該層級是否已有該留言（避免重複）
                existing = False
                for existing_comment in processed_users[user_id][chain_layer_key]:
                    if (existing_comment.get('留言內容', '') == chain_content and 
                        existing_comment.get('用戶', '') == chain_user):
                        existing = True
                        break
                
                if not existing:
                    chain_comment_data = {
                        '標題': title,
                        '留言內容': chain_content,
                        '日期': chain_date,
                        'platform': platform,
                        '層級': chain_layer,
                        '用戶': chain_user,  # 標記這是其他用戶的留言
                        '父留言': None
                    }
                    processed_users[user_id][chain_layer_key].append(chain_comment_data)
            
            # 根據層級儲存到對應欄位
            layer_key = self._get_layer_key(layer)
            
            # 構建當前留言數據（包含層級信息和父留言信息）
            comment_data = {
                '標題': title,
                '留言內容': comment_text,
                '日期': comment_time,
                'platform': platform,
                '層級': layer,
                '父留言': None  # 預設為 None
            }
            
            # 如果有父留言，記錄父留言信息
            if parent_comment:
                parent_user = parent_comment.get('用戶名', '').strip() or parent_comment.get('回覆留言用戶', '').replace('@', '').strip()
                parent_content = parent_comment.get('留言內容', '').strip() or parent_comment.get('回覆留言內容', '').strip()
                if parent_user and parent_content:
                    comment_data['父留言'] = {
                        '用戶': parent_user,
                        '內容': parent_content[:100]  # 只保留前100字元作為參考
                    }
            
            # 儲存當前留言到對應層級的欄位
            processed_users[user_id][layer_key].append(comment_data)
            
            # 將當前留言加入回覆鏈路（用於遞迴處理下一層回覆）
            current_reply_chain = reply_chain + [{
                '用戶': user_id,
                '內容': comment_text,
                '日期': comment_time,
                '層級': layer
            }]
            
            # 同時保留舊的 comments 欄位（向後兼容）
            processed_users[user_id]['comments'].append({
                '標題': title,
                '留言內容': comment_text,
                '日期': comment_time,
                'platform': platform
            })
            
            processed_users[user_id]['comment_count'] += 1
            
            # 更新最新日期
            if comment_time and (not processed_users[user_id]['latest_date'] or comment_time > processed_users[user_id]['latest_date']):
                processed_users[user_id]['latest_date'] = comment_time
            
            # 🔥 遞迴處理嵌套回覆（如果有的話）
            nested_replies = comment.get('回覆', [])
            if nested_replies and isinstance(nested_replies, list):
                for nested_reply in nested_replies:
                    nested_reply_with_video = nested_reply.copy()
                    nested_reply_with_video['標題'] = title
                    nested_reply_with_video['video_url'] = comment.get('video_url', '')
                    nested_reply_with_video['view_count'] = comment.get('view_count', '0')
                    # 遞迴處理下一層回覆，傳遞完整的回覆鏈路
                    self._process_single_comment_with_layers(
                        nested_reply_with_video,
                        platform,
                        processed_users,
                        layer=layer + 1,  # 下一層
                        parent_comment=comment,
                        reply_chain=current_reply_chain  # 傳遞完整的回覆鏈路
                    )
                
        except Exception as e:
            logger.warning(f"⚠️ 處理單個留言失敗: {e}")
            return
    
    def _get_layer_key(self, layer: int) -> str:
        """根據層級獲取對應的欄位名稱"""
        layer_map = {
            1: '主留言',
            2: '第一層回覆',
            3: '第二層回覆',
            4: '第三層回覆',
            5: '第四層回覆',
            6: '第五層回覆',
        }
        return layer_map.get(layer, f'第{layer}層回覆')
    
    def _process_single_comment(self, comment: Dict, platform: str, processed_users: Dict[str, Any]):
        """處理單個留言"""
        try:
            # 提取用戶信息
            user_id = comment.get('用戶名', '').strip()
            if not user_id or user_id == '':
                logger.debug(f"  ⚠️ 用戶名為空: {comment}")
                return
            
            # 提取留言內容
            comment_text = comment.get('留言內容', '').strip()
            if not comment_text:
                logger.debug(f"  ⚠️ 留言內容為空: {comment}")
                return
            
            # 提取標題（從父級獲取）
            title = comment.get('標題', '')
            
            # 提取時間
            comment_time = comment.get('留言時間', '')
            
            # 構建留言數據
            comment_data = {
                '標題': title,
                '留言內容': comment_text,
                '日期': comment_time,
                'platform': platform
            }
            
            # 添加到用戶數據
            if user_id not in processed_users:
                processed_users[user_id] = {
                    'comments': [],
                    'latest_date': comment_time,
                    'comment_count': 0
                }
            
            processed_users[user_id]['comments'].append(comment_data)
            processed_users[user_id]['comment_count'] += 1
            
            # 更新最新日期
            if comment_time and (not processed_users[user_id]['latest_date'] or comment_time > processed_users[user_id]['latest_date']):
                processed_users[user_id]['latest_date'] = comment_time
                
        except Exception as e:
            logger.warning(f"⚠️ 處理單個留言失敗: {e}")
            return
    
    def process_ptt_data(self, data: List[Dict], platform: str) -> Dict[str, Any]:
        """處理PTT數據為Gemini格式"""
        processed_users = {}
        
        for item in data:
            try:
                # 提取用戶信息
                user_id = item.get('comment_author', '').strip()
                if not user_id or user_id == '':
                    continue
                
                # 提取留言內容
                comment_text = item.get('comment_content', '').strip()
                if not comment_text:
                    continue
                
                # 提取標題
                title = item.get('post_title', '')
                
                # 提取時間
                comment_time = item.get('comment_date', '')
                
                # 構建留言數據
                comment_data = {
                    '標題': title,
                    '留言內容': comment_text,
                    '日期': comment_time,
                    'platform': platform
                }
                
                # 添加到用戶數據
                if user_id not in processed_users:
                    processed_users[user_id] = {
                        'comments': [],
                        'latest_date': comment_time,
                        'comment_count': 0,
                        'platform': platform  # 添加平台欄位
                    }
                
                processed_users[user_id]['comments'].append(comment_data)
                processed_users[user_id]['comment_count'] += 1
                
                # 更新最新日期
                if comment_time and (not processed_users[user_id]['latest_date'] or comment_time > processed_users[user_id]['latest_date']):
                    processed_users[user_id]['latest_date'] = comment_time
                    
            except Exception as e:
                logger.warning(f"⚠️ 處理PTT數據項目失敗: {e}")
                continue
        
        return processed_users
    
    def process_threads_data(self, data: List[Dict], platform: str) -> Dict[str, Any]:
        """處理Threads數據為Gemini格式"""
        processed_users = {}
        
        for item in data:
            try:
                # 提取用戶信息（使用標準化後的欄位）
                user_id = item.get('user', 'unknown')
                if not user_id or user_id == 'unknown':
                    continue
                
                # 提取留言內容
                comment_text = item.get('content', '')
                if not comment_text.strip():
                    continue
                
                # 提取標題
                title = item.get('title', '')
                
                # 提取時間
                comment_time = item.get('time', '')
                
                # 構建留言數據
                comment_data = {
                    '標題': title,
                    '留言內容': comment_text,
                    '日期': comment_time,
                    'platform': platform
                }
                
                # 添加到用戶數據
                if user_id not in processed_users:
                    processed_users[user_id] = {
                        'comments': [],
                        'latest_date': comment_time,
                        'comment_count': 0,
                        'platform': platform  # 添加平台欄位
                    }
                
                processed_users[user_id]['comments'].append(comment_data)
                processed_users[user_id]['comment_count'] += 1
                
                # 更新最新日期
                if comment_time and (not processed_users[user_id]['latest_date'] or comment_time > processed_users[user_id]['latest_date']):
                    processed_users[user_id]['latest_date'] = comment_time
                    
            except Exception as e:
                logger.warning(f"⚠️ 處理Threads數據項目失敗: {e}")
                continue
        
        return processed_users
    
    def process_facebook_data(self, data: List[Dict], platform: str) -> Dict[str, Any]:
        """處理Facebook數據為Gemini格式"""
        processed_users = {}
        
        for item in data:
            try:
                # 提取用戶信息
                user_id = item.get('username') or item.get('user_id') or item.get('author', 'unknown')
                if not user_id or user_id == 'unknown':
                    continue
                
                # 提取留言內容
                comment_text = item.get('content') or item.get('text') or item.get('comment_text', '')
                if not comment_text.strip():
                    continue
                
                # 提取標題（Facebook貼文通常沒有標題）
                title = item.get('title', '')
                
                # 提取時間
                comment_time = item.get('time') or item.get('comment_time') or item.get('published_time', '')
                
                # 構建留言數據
                comment_data = {
                    '標題': title,
                    '留言內容': comment_text,
                    '日期': comment_time,
                    'platform': platform
                }
                
                # 添加到用戶數據
                if user_id not in processed_users:
                    processed_users[user_id] = {
                        'comments': [],
                        'latest_date': comment_time,
                        'comment_count': 0,
                        'platform': platform  # 添加平台欄位
                    }
                
                processed_users[user_id]['comments'].append(comment_data)
                processed_users[user_id]['comment_count'] += 1
                
                # 更新最新日期
                if comment_time and (not processed_users[user_id]['latest_date'] or comment_time > processed_users[user_id]['latest_date']):
                    processed_users[user_id]['latest_date'] = comment_time
                    
            except Exception as e:
                logger.warning(f"⚠️ 處理Facebook數據項目失敗: {e}")
                continue
        
        return processed_users
    
    def merge_user_data(self, user_data_dicts: List[Dict[str, Any]]) -> Dict[str, Any]:
        """合併多個用戶數據字典"""
        merged_users = {}
        
        for user_dict in user_data_dicts:
            for user_id, user_info in user_dict.items():
                if user_id not in merged_users:
                    merged_users[user_id] = user_info
                else:
                    # 合併留言
                    merged_users[user_id]['comments'].extend(user_info['comments'])
                    merged_users[user_id]['comment_count'] += user_info['comment_count']
                    
                    # 更新最新日期
                    if user_info['latest_date'] and (not merged_users[user_id]['latest_date'] or user_info['latest_date'] > merged_users[user_id]['latest_date']):
                        merged_users[user_id]['latest_date'] = user_info['latest_date']
        
        return merged_users
    
    def generate_statistics(self, gemini_data: Dict[str, Any], legislator_name: str) -> Dict[str, Any]:
        """生成數據統計報告"""
        total_users = len(gemini_data)
        total_comments = sum(user_info['comment_count'] for user_info in gemini_data.values())
        
        # 平台統計
        platform_stats = defaultdict(int)
        for user_info in gemini_data.values():
            for comment in user_info['comments']:
                platform = comment.get('platform', 'unknown')
                platform_stats[platform] += 1
        
        # 日期統計
        date_stats = defaultdict(int)
        for user_info in gemini_data.values():
            latest_date = user_info.get('latest_date', '')
            if latest_date:
                try:
                    # 簡化日期格式
                    date_part = latest_date.split(' ')[0] if ' ' in latest_date else latest_date
                    date_stats[date_part] += 1
                except:
                    pass
        
        statistics = {
            'legislator_name': legislator_name,
            'total_users': total_users,
            'total_comments': total_comments,
            'platform_distribution': dict(platform_stats),
            'date_distribution': dict(date_stats),
            'generated_at': datetime.now().isoformat()
        }
        

        return statistics
    
    def integrate_all_legislators(self, legislators: List[str], platforms: List[str] = None, target_type: str = "legislator") -> Dict[str, Any]:
        """
        整合所有立委的數據
        
        Args:
            legislators: 立委姓名列表
            platforms: 平台列表，預設為所有平台
            
        Returns:
            Dict: 整合結果
        """
        logger.info(f"🔄 開始整合所有立委數據...")
        logger.info(f"  - 立委數量: {len(legislators)}")
        logger.info(f"  - 平台: {platforms or ['youtube', 'ptt', 'threads', 'facebook']}")
        
        if platforms is None:
            platforms = ['youtube', 'ptt', 'threads', 'facebook']
        
        success_count = 0
        failed_legislators = []
        
        for legislator_name in legislators:
            try:
                # logger.info(f"🔄 整合 {legislator_name} 的數據...")
                
                # 整合所有平台數據
                integrated_data = self.integrate_all_platform_data(legislator_name, target_type)
                
                if not integrated_data:
                    failed_legislators.append(legislator_name)
                    continue
                
                # 處理為Gemini格式
                gemini_data = self.process_to_gemini_format(integrated_data, legislator_name, target_type)
                
                # 生成統計報告
                statistics = self.generate_statistics(gemini_data, legislator_name)
                
                logger.info(f"✅ {legislator_name} 數據整合完成")
                success_count += 1
                
            except Exception as e:
                logger.error(f"❌ {legislator_name} 數據整合失敗: {e}")
                failed_legislators.append(legislator_name)
        
        result = {
            'success': success_count > 0,
            'total_legislators': len(legislators),
            'success_count': success_count,
            'failed_count': len(failed_legislators),
            'failed_legislators': failed_legislators
        }
        return result

def integrate_legislator_data(legislator_name: str, base_dir: str = ".", target_type: str = "legislator") -> Dict[str, Any]:
    """整合特定立委或政治人物的所有數據"""
    integrator = DataIntegrator(base_dir)
    
    try:
        # 整合所有平台數據
        integrated_data = integrator.integrate_all_platform_data(legislator_name, target_type=target_type)
        
        # 如果是politician類型，同時處理MongoDB中現有的legislator資料
        if target_type == "politician":
            existing_legislator_data = integrator.get_existing_mongodb_data(legislator_name, "legislator")
            if existing_legislator_data:
                # 複製legislator資料到crawler_data collection（修正：統一儲存在crawler_data，不修改原始資料）
                integrator.copy_to_politicians_collection(existing_legislator_data, legislator_name)
        
        if not integrated_data:
            return {}
        
        # 為每個數據項目添加 target_type 字段
        for item in integrated_data:
            if 'target_type' not in item:
                item['target_type'] = target_type
        
        # 處理為Gemini格式
        gemini_data = integrator.process_to_gemini_format(integrated_data, legislator_name, target_type)
        
        # 生成統計報告
        statistics = integrator.generate_statistics(gemini_data, legislator_name)
        
        # 注意：final_data 文件應該由 final_processor.py 生成，這裡只生成 gemini_format
        
        logger.info(f"✅ {legislator_name} 數據整合完成")
        return gemini_data
        
    except Exception as e:
        logger.error(f"❌ {legislator_name} 數據整合失敗: {e}")
        return {}

def integrate_event_data(event_name: str, base_dir: str = ".") -> Dict[str, Any]:
    """整合特定事件的所有數據"""
    integrator = DataIntegrator(base_dir)
    
    try:
        # 整合所有平台數據
        integrated_data = integrator.integrate_all_platform_data(event_name, "event")
        
        if not integrated_data:
            logger.warning(f"⚠️ {event_name} 沒有找到任何平台數據")
            return {}
        
        # 為每個數據項目添加 target_type 字段（如果沒有則設為 event）
        for item in integrated_data:
            if 'target_type' not in item:
                item['target_type'] = 'event'
        
        # 處理為Gemini格式
        logger.info(f"🔄 {event_name} 開始處理為Gemini格式...")
        gemini_data = integrator.process_to_gemini_format(integrated_data, event_name, "event")
        logger.info(f"✅ {event_name} Gemini格式處理完成，共 {len(gemini_data)} 位用戶")
        
        # 生成統計報告
        logger.info(f"📊 {event_name} 開始生成統計報告...")
        statistics = integrator.generate_statistics(gemini_data, event_name)
        logger.info(f"✅ {event_name} 統計報告生成完成")
        
        # 注意：final_data 文件應該由 final_processor.py 生成，這裡只生成 gemini_format
        
        logger.info(f"✅ {event_name} 數據整合完成")
        return gemini_data
        
    except Exception as e:
        logger.error(f"❌ {event_name} 數據整合失敗: {e}")
        return {}

if __name__ == "__main__":
    # 測試數據整合
    test_legislator = "測試立委"
    print(f"🧪 測試數據整合: {test_legislator}")
    
    try:
        result = integrate_legislator_data(test_legislator)
        if result:
            print(f"✅ 測試成功，整合了 {len(result)} 位用戶的數據")
        else:
            print("⚠️ 測試完成，但沒有找到數據")
    except Exception as e:
        print(f"❌ 測試失敗: {e}") 
