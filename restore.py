#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
統一的backup還原工具
流程：backup → temp/alldata → MongoDB智能更新
"""

import os
import sys
import json
import logging
import re
from typing import Dict, List, Any, Optional
from datetime import datetime, timedelta

# 添加當前目錄到路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)

# 導入功能模組
try:
    from smart_processor import SmartDataProcessor
    from pymongo import MongoClient
except ImportError as e:
    print(f"❌ 模組導入失敗: {e}")
    sys.exit(1)

def get_mongo_connection_string(base_dir: str) -> str:
    """獲取 MongoDB 連接字符串"""
    try:
        # 嘗試從 backend/config.py 讀取
        config_file = os.path.join(base_dir, "config.py")
        if os.path.exists(config_file):
            import importlib.util
            spec = importlib.util.spec_from_file_location("config", config_file)
            config_module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(config_module)
            
            # 使用 DevelopmentConfig
            mongo_uri = getattr(config_module.Config, 'MONGODB_URI', 'mongodb://localhost:27017/')
            db_name = getattr(config_module.Config, 'MONGODB_DBNAME', 'legislator_recall')
            return f"{mongo_uri}/{db_name}"
        else:
            # 默認連接字符串
            return "mongodb://localhost:27017/legislator_recall"
    except Exception as e:
        print(f"⚠️ 配置文件讀取失敗，使用默認連接: {e}")
        return "mongodb://localhost:27017/legislator_recall"

# 設置日誌
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

class BackupRestorer:
    """統一的backup還原器"""
    
    def __init__(self, base_dir: str = "."):
        self.base_dir = base_dir
        self.backup_dir = os.path.join(base_dir, "backups")
        self.temp_dir = os.path.join(base_dir, "temp")
        self.alldata_dir = os.path.join(self.temp_dir, "alldata")
        
        # 確保目錄存在
        os.makedirs(self.alldata_dir, exist_ok=True)
        
        # 初始化處理器
        self.smart_processor = SmartDataProcessor(base_dir)
        
        # MongoDB連接
        self.mongo_uri = get_mongo_connection_string(base_dir)
        try:
            self.mongo_client = MongoClient(self.mongo_uri)
            self.db = self.mongo_client.legislator_recall
            logger.info("✅ MongoDB 連接成功")
        except Exception as e:
            logger.error(f"❌ MongoDB 連接失敗: {e}")
            raise
        
        logger.info(f"🔧 Backup還原器初始化完成")
    
    def _is_event_target(self, target: str) -> bool:
        """
        檢查target是否為事件
        
        Args:
            target: 目標名稱
            
        Returns:
            bool: 是否為事件
        """
        try:
            # 檢查events集合中是否存在該target
            events_collection = self.db.events
            event = events_collection.find_one({"name": target})
            return event is not None
            
        except Exception as e:
            logger.warning(f"檢查事件目標失敗: {e}")
            return False
    
    def _convert_relative_date_to_absolute(self, relative_date: str) -> str:
        """
        將相對日期轉換為絕對日期
        
        Args:
            relative_date: 相對日期字符串，如"1 個月前"、"2 週前"等
            
        Returns:
            str: 絕對日期字符串，格式為"YYYY-MM-DD"
        """
        try:
            # 移除可能的編輯標記和空格
            clean_date = re.sub(r'\s*\(已編輯\)', '', relative_date.strip())
            
            # 獲取當前日期
            now = datetime.now()
            
            # 處理不同的相對時間格式
            if '小時前' in clean_date or '小時' in clean_date:
                hours = int(re.search(r'(\d+)', clean_date).group(1))
                target_date = now - timedelta(hours=hours)
            elif '天前' in clean_date or '天' in clean_date:
                days = int(re.search(r'(\d+)', clean_date).group(1))
                target_date = now - timedelta(days=days)
            elif '週前' in clean_date or '週' in clean_date:
                weeks = int(re.search(r'(\d+)', clean_date).group(1))
                target_date = now - timedelta(weeks=weeks)
            elif '個月前' in clean_date or '個月' in clean_date:
                months = int(re.search(r'(\d+)', clean_date).group(1))
                # 簡化處理：1個月約等於30天
                target_date = now - timedelta(days=months * 30)
            elif '年前' in clean_date or '年' in clean_date:
                years = int(re.search(r'(\d+)', clean_date).group(1))
                target_date = now - timedelta(days=years * 365)
            elif ' 小時前' in clean_date or '小時' in clean_date:
                hours = int(re.search(r'(\d+)', clean_date).group(1))
                target_date = now - timedelta(hours=hours)
            elif ' 天前' in clean_date or '天' in clean_date:
                days = int(re.search(r'(\d+)', clean_date).group(1))
                target_date = now - timedelta(days=days)
            elif ' 週前' in clean_date or '週' in clean_date:
                weeks = int(re.search(r'(\d+)', clean_date).group(1))
                target_date = now - timedelta(weeks=weeks)
            elif ' 個月前' in clean_date or '個月' in clean_date:
                months = int(re.search(r'(\d+)', clean_date).group(1))
                # 簡化處理：1個月約等於30天
                target_date = now - timedelta(days=months * 30)
            elif ' 年前' in clean_date or '年' in clean_date:
                years = int(re.search(r'(\d+)', clean_date).group(1))
                target_date = now - timedelta(days=years * 365)
            else:
                # 如果無法解析，使用當前日期
                logger.warning(f"無法解析日期格式: {relative_date}，使用當前日期")
                target_date = now
            
            return target_date.strftime('%Y-%m-%d')
            
        except Exception as e:
            logger.warning(f"日期轉換失敗: {relative_date}，錯誤: {e}，使用當前日期")
            return datetime.now().strftime('%Y-%m-%d')
    
    def _is_relative_date(self, date_str: str) -> bool:
        """
        檢查是否為相對日期格式
        
        Args:
            date_str: 日期字符串
            
        Returns:
            bool: 是否為相對日期格式
        """
        if not date_str or not isinstance(date_str, str):
            return False
        
        # 檢查是否包含相對時間關鍵詞
        relative_keywords = ['前', '小時', '天', '週', '個月', '年']
        return any(keyword in date_str for keyword in relative_keywords)
    
    def restore_legislator(self, legislator_name: str, platforms: List[str] = None) -> bool:
        """
        還原特定立委的資料
        
        Args:
            legislator_name: 立委姓名
            platforms: 平台列表，None表示所有平台
            
        Returns:
            bool: 還原是否成功
        """
        try:
            logger.info(f"🔄 開始還原立委: {legislator_name}")
            
            # 確定要處理的平台
            if platforms is None:
                platforms = ['ptt', 'youtube', 'threads']
            
            # 整合backup資料
            alldata = self._integrate_legislator_backup(legislator_name, platforms)
            if not alldata:
                logger.warning(f"⚠️ {legislator_name} 沒有可用的backup資料")
                return False
            
            # 保存alldata
            alldata_file = os.path.join(self.alldata_dir, f"{legislator_name}_alldata.json")
            with open(alldata_file, 'w', encoding='utf-8') as f:
                json.dump(alldata, f, ensure_ascii=False, indent=2)
            
            logger.info(f"✅ 整合完成: {len(alldata)} 筆資料")
            
            # 轉換為gemini格式
            gemini_data = self._convert_alldata_to_gemini_format(alldata, legislator_name)
            if not gemini_data:
                logger.warning(f"⚠️ {legislator_name} 轉換為gemini格式失敗")
                return False
            
            # 保存gemini格式資料到SmartDataProcessor期望的路徑
            gemini_dir = os.path.join(self.base_dir, "crawler", "processed", "user_data")
            os.makedirs(gemini_dir, exist_ok=True)
            gemini_file = os.path.join(gemini_dir, f"{legislator_name}_gemini_format.json")
            with open(gemini_file, 'w', encoding='utf-8') as f:
                json.dump(gemini_data, f, ensure_ascii=False, indent=2)
            
            logger.info(f"✅ gemini格式轉換完成: {len(gemini_data)} 位用戶")
            
            # 智能更新MongoDB
            logger.info(f"🔄 開始智能更新MongoDB: {legislator_name}")
            success = self.smart_processor.update_mongodb_crawler_data_smart([legislator_name], self.base_dir)
            logger.info(f"📊 智能更新結果: {success}")
            
            if success:
                logger.info(f"✅ {legislator_name} 還原成功")
                return True
            else:
                logger.error(f"❌ {legislator_name} 還原失敗")
                return False
                
        except Exception as e:
            logger.error(f"❌ 還原 {legislator_name} 失敗: {e}")
            return False
    
    def _integrate_legislator_backup(self, legislator_name: str, platforms: List[str]) -> List[Dict]:
        """整合立委的backup資料（支援新的資料夾結構）"""
        alldata = []
        
        for platform in platforms:
            try:
                # 支援新的資料夾結構：platform/target_type/*.json
                backup_file = None
                for target_type in ['legislator', 'politician', 'event']:
                    potential_file = os.path.join(self.backup_dir, "data", platform, target_type, f"{legislator_name}.json")
                    if os.path.exists(potential_file):
                        backup_file = potential_file
                        break
                
                # 如果新結構沒找到，嘗試舊結構
                if backup_file is None:
                    backup_file = os.path.join(self.backup_dir, "data", platform, f"{legislator_name}.json")
                
                if not os.path.exists(backup_file):
                    logger.warning(f"⚠️ 備份檔案不存在: {backup_file}")
                    continue
                
                with open(backup_file, 'r', encoding='utf-8') as f:
                    backup_data = json.load(f)
                
                # 轉換為alldata格式
                platform_alldata = self._convert_to_alldata_format(backup_data, platform, legislator_name)
                alldata.extend(platform_alldata)
                
                logger.info(f"📄 {platform}: {len(platform_alldata)} 筆資料")
                
            except Exception as e:
                logger.error(f"❌ 處理 {platform} 失敗: {e}")
                continue
        
        return alldata
    
    def _convert_to_alldata_format(self, backup_data: List[Dict], platform: str, legislator_name: str) -> List[Dict]:
        """將backup資料轉換為alldata格式，參考data_integrator.py的標準化邏輯"""
        alldata = []
        
        if platform == 'youtube':
            # YouTube格式：處理影片和留言資料
            for video in backup_data:
                if isinstance(video, dict):
                    video_title = video.get('影片標題', '')
                    video_url = video.get('影片網址', '')
                    channel_name = video.get('頻道名稱', '')
                    publish_time = video.get('發布時間', '')
                    view_count = video.get('觀看次數', '0')
                    
                    # 處理留言資料
                    comments_data = video.get('留言資料', [])
                    for comment in comments_data:
                        if isinstance(comment, dict):
                            # 處理主留言
                            main_comment = comment.get('主留言', {})
                            if main_comment:
                                # 處理日期：如果是相對時間格式，轉換為標準日期
                                comment_date = main_comment.get('留言時間', '')
                                if comment_date and self._is_relative_date(comment_date):
                                    comment_date = self._convert_relative_date_to_absolute(comment_date)
                                alldata_item = {
                                    'user_name': main_comment.get('用戶名', ''),
                                    'target': legislator_name,
                                    'platform': 'youtube',
                                    '日期': comment_date,
                                    '內容': main_comment.get('留言內容', ''),
                                    'url': video_url,
                                    '標題': video_title,
                                    '觀看數': view_count,
                                    '按讚數': main_comment.get('按讚數', '0'),
                                    '留言數': str(len(comments_data)),
                                    '頻道名稱': channel_name,
                                    '發布時間': publish_time,
                                    'need_reRun': True  # 新資料標記為需要重新處理
                                }
                                alldata.append(alldata_item)
                            
                            # 處理回覆
                            replies = comment.get('回覆', [])
                            for reply in replies:
                                if isinstance(reply, dict):
                                    # 處理回覆日期：如果是相對時間格式，轉換為標準日期
                                    reply_date = reply.get('回覆留言時間', '')
                                    if reply_date and self._is_relative_date(reply_date):
                                        reply_date = self._convert_relative_date_to_absolute(reply_date)
                                        logger.info(f"轉換回覆相對日期: '{reply.get('回覆留言時間', '')}' -> '{reply_date}'")
                                    
                                    alldata_item = {
                                        'user_name': reply.get('回覆留言用戶', ''),
                                        'target': legislator_name,
                                        'platform': 'youtube',
                                        '日期': reply_date,
                                        '內容': reply.get('回覆留言內容', ''),
                                        'url': video_url,
                                        '標題': video_title,
                                        '觀看數': view_count,
                                        '按讚數': reply.get('回覆留言按讚數', '0'),
                                        '留言數': str(len(comments_data)),
                                        '頻道名稱': channel_name,
                                        '發布時間': publish_time,
                                        'is_reply': True,
                                        'need_reRun': True  # 新資料標記為需要重新處理
                                    }
                                    alldata.append(alldata_item)
        
        elif platform == 'ptt':
            # PTT格式：處理文章和留言
            for comment in backup_data:
                if isinstance(comment, dict):
                    # 處理不同的欄位名稱
                    user_name = comment.get('comment_author', '') or comment.get('user_name', '')
                    date = comment.get('comment_date', '') or comment.get('post_date', '') or comment.get('時間', '')
                    content = comment.get('comment_content', '') or comment.get('內容', '')
                    title = comment.get('post_title', '') or comment.get('標題', '')
                    
                    # 處理日期：如果是相對時間格式，轉換為標準日期
                    if date and self._is_relative_date(date):
                        original_date = date
                        date = self._convert_relative_date_to_absolute(date)
                        logger.info(f"轉換PTT相對日期: '{original_date}' -> '{date}'")
                    
                    alldata_item = {
                        'user_name': user_name,
                        'target': legislator_name,
                        'platform': 'ptt',
                        '日期': date,
                        '內容': content,
                        'url': comment.get('url', ''),
                        '標題': title,
                        '推文數': comment.get('推文數', 0),
                        '噓文數': comment.get('噓文數', 0),
                        '回應數': comment.get('回應數', 0),
                        '看板': comment.get('看板', ''),
                        'comment_tag': comment.get('comment_tag', ''),
                        'post_id': comment.get('post_id', ''),
                        'need_reRun': True  # 新資料標記為需要重新處理
                    }
                    alldata.append(alldata_item)
        
        elif platform == 'threads':
            # Threads格式：處理貼文和回覆
            for post in backup_data:
                if isinstance(post, dict):
                    # 檢查是否為新格式（直接包含content和user）
                    if 'content' in post and 'user' in post:
                        # 處理日期：如果是相對時間格式，轉換為標準日期
                        post_date = post.get('time', '')
                        if post_date and self._is_relative_date(post_date):
                            original_date = post_date
                            post_date = self._convert_relative_date_to_absolute(post_date)
                            logger.info(f"轉換Threads相對日期: '{original_date}' -> '{post_date}'")
                        
                        # 新格式：直接處理
                        alldata_item = {
                            'user_name': post.get('user', ''),
                            'target': legislator_name,
                            'platform': 'threads',
                            '日期': post_date,
                            '內容': post.get('content', ''),
                            'url': post.get('url', ''),
                            '按讚數': post.get('likes', 0),
                            '回應數': post.get('comments', 0),
                            '分享數': post.get('shares', 0),
                            'is_reply': post.get('is_reply', False),
                            'need_reRun': True  # 新資料標記為需要重新處理
                        }
                        alldata.append(alldata_item)
                    else:
                        # 舊格式：處理主貼文
                        main_post = post.get('主貼文', {})
                        if main_post:
                            # 處理日期：如果是相對時間格式，轉換為標準日期
                            main_post_date = main_post.get('時間', '')
                            if main_post_date and self._is_relative_date(main_post_date):
                                original_date = main_post_date
                                main_post_date = self._convert_relative_date_to_absolute(main_post_date)
                                logger.info(f"轉換Threads主貼文相對日期: '{original_date}' -> '{main_post_date}'")
                            
                            alldata_item = {
                                'user_name': main_post.get('用戶', ''),
                                'target': legislator_name,
                                'platform': 'threads',
                                '日期': main_post_date,
                                '內容': main_post.get('內容', ''),
                                'url': post.get('threads_post_url', ''),
                                '按讚數': 0,  # 主貼文沒有按讚數
                                '回應數': 0,
                                '分享數': 0,
                                'post_id': post.get('threads_post_id', ''),
                                'need_reRun': True  # 新資料標記為需要重新處理
                            }
                            alldata.append(alldata_item)
                        
                        # 處理回覆
                        replies = post.get('回覆', [])
                        for reply in replies:
                            if isinstance(reply, dict):
                                # 處理回覆日期：如果是相對時間格式，轉換為標準日期
                                reply_date = reply.get('時間', '')
                                if reply_date and self._is_relative_date(reply_date):
                                    original_date = reply_date
                                    reply_date = self._convert_relative_date_to_absolute(reply_date)
                                    logger.info(f"轉換Threads回覆相對日期: '{original_date}' -> '{reply_date}'")
                                
                                alldata_item = {
                                    'user_name': reply.get('用戶', ''),
                                    'target': legislator_name,
                                    'platform': 'threads',
                                    '日期': reply_date,
                                    '內容': reply.get('留言', ''),
                                    'url': post.get('threads_post_url', ''),
                                    '按讚數': reply.get('按讚數', 0),
                                    '回應數': 0,
                                    '分享數': 0,
                                    'post_id': post.get('threads_post_id', ''),
                                    'comment_id': reply.get('threads_comment_id', ''),
                                    'need_reRun': True  # 新資料標記為需要重新處理
                                }
                                alldata.append(alldata_item)
        
        return alldata
    
    def _convert_alldata_to_gemini_format(self, alldata: List[Dict], target_name: str) -> Dict:
        """將alldata格式轉換為gemini格式"""
        try:
            logger.info(f"🔄 轉換 {target_name} 為gemini格式...")
            
            gemini_data = {}
            
            # 按用戶分組處理資料
            for item in alldata:
                user_name = item.get('user_name', '').strip()
                if not user_name:
                    continue
                
                # 如果用戶不存在，創建新用戶
                if user_name not in gemini_data:
                    target_type = 'event' if self._is_event_target(target_name) else 'legislator'
                    gemini_data[user_name] = {
                        'platform': item.get('platform', ''),
                        'comments': [],
                        'target_type': target_type
                    }
                
                # 添加留言資料
                comment_data = {
                    '標題': item.get('標題', ''),
                    '留言內容': item.get('內容', ''),
                    '日期': item.get('日期', ''),
                    'url': item.get('url', ''),
                    'platform': item.get('platform', '')
                }
                
                # 添加平台特定欄位
                if item.get('platform') == 'ptt':
                    comment_data.update({
                        '推文數': item.get('推文數', 0),
                        '噓文數': item.get('噓文數', 0),
                        '回應數': item.get('回應數', 0),
                        '看板': item.get('看板', ''),
                        'comment_tag': item.get('comment_tag', ''),
                        'post_id': item.get('post_id', '')
                    })
                elif item.get('platform') == 'youtube':
                    comment_data.update({
                        '觀看數': item.get('觀看數', 0),
                        '按讚數': item.get('按讚數', 0),
                        '留言數': item.get('留言數', 0),
                        '頻道名稱': item.get('頻道名稱', ''),
                        '發布時間': item.get('發布時間', '')
                    })
                elif item.get('platform') == 'threads':
                    comment_data.update({
                        '按讚數': item.get('按讚數', 0),
                        '回應數': item.get('回應數', 0),
                        '分享數': item.get('分享數', 0),
                        'post_id': item.get('post_id', ''),
                        'comment_id': item.get('comment_id', '')
                    })
                
                gemini_data[user_name]['comments'].append(comment_data)
            
            # 為每個用戶添加平台信息
            for user_name, user_data in gemini_data.items():
                if isinstance(user_data, dict) and 'comments' in user_data:
                    # 提取平台信息
                    platforms = set()
                    for comment in user_data['comments']:
                        if 'platform' in comment:
                            platforms.add(comment['platform'])
                    
                    # 設置用戶層級的 platform
                    user_data['platform'] = ','.join(sorted(platforms)) if platforms else 'unknown'
            
            logger.info(f"✅ gemini格式轉換完成: {len(gemini_data)} 位用戶")
            return gemini_data
            
        except Exception as e:
            logger.error(f"❌ 轉換gemini格式失敗: {e}")
            return {}
    
    def _update_mongodb_with_alldata(self, target_name: str, alldata: List[Dict]) -> bool:
        """使用alldata格式直接更新MongoDB"""
        try:
            logger.info(f"🔄 開始更新MongoDB: {target_name}")
            
            success_count = 0
            for item in alldata:
                try:
                    # 構建用戶記錄
                    user_record = {
                        'user_name': item.get('user_name', ''),
                        'target': target_name,
                        'platform': item.get('platform', ''),
                        '留言內容': item.get('內容', ''),
                        '日期': item.get('日期', ''),
                        'url': item.get('url', ''),
                        'last_updated': datetime.now(),
                        'need_reRun': True  # 新資料標記為需要重新處理
                    }
                    
                    # 添加平台特定欄位
                    if item.get('platform') == 'ptt':
                        user_record.update({
                            '標題': item.get('標題', ''),
                            '推文數': item.get('推文數', 0),
                            '噓文數': item.get('噓文數', 0),
                            '回應數': item.get('回應數', 0),
                            '看板': item.get('看板', ''),
                            'comment_tag': item.get('comment_tag', ''),
                            'post_id': item.get('post_id', '')
                        })
                    elif item.get('platform') == 'youtube':
                        user_record.update({
                            '標題': item.get('標題', ''),
                            '觀看數': item.get('觀看數', 0),
                            '按讚數': item.get('按讚數', 0),
                            '留言數': item.get('留言數', 0),
                            '頻道名稱': item.get('頻道名稱', ''),
                            '發布時間': item.get('發布時間', '')
                        })
                    elif item.get('platform') == 'threads':
                        user_record.update({
                            '按讚數': item.get('按讚數', 0),
                            '回應數': item.get('回應數', 0),
                            '分享數': item.get('分享數', 0),
                            'post_id': item.get('post_id', ''),
                            'comment_id': item.get('comment_id', '')
                        })
                    
                    # 智能更新MongoDB
                    if self._smart_update_user_record(user_record):
                        success_count += 1
                    
                except Exception as e:
                    logger.error(f"❌ 處理資料失敗: {e}")
                    continue
            
            logger.info(f"✅ {target_name}: 更新 {success_count}/{len(alldata)} 筆資料")
            return success_count > 0
            
        except Exception as e:
            logger.error(f"❌ 更新MongoDB失敗: {e}")
            return False
    
    def _smart_update_user_record(self, user_record: Dict) -> bool:
        """智能更新用戶記錄"""
        try:
            # 查找現有記錄
            existing_record = self.db.crawler_data.find_one({
                "target": user_record["target"],
                "user_name": user_record["user_name"],
                "platform": user_record["platform"]
            })
            
            if existing_record:
                # 檢查現有記錄的情感標籤和情緒狀態
                existing_sentiment = existing_record.get("情感標籤", "")
                existing_emotion = existing_record.get("情緒", "")
                has_sentiment = existing_sentiment and existing_sentiment.strip() and existing_sentiment not in ["", "null", None]
                has_emotion = existing_emotion and existing_emotion.strip() and existing_emotion not in ["", "null", None]
                
                # 更新現有記錄
                update_data = {
                    "$set": {
                        "留言內容": user_record["留言內容"],
                        "日期": user_record["日期"],
                        "last_updated": user_record["last_updated"],
                        "need_reRun": not (has_sentiment and has_emotion)  # 如果已有情感標籤和情緒就設為false
                    }
                }
                
                # 添加平台特定欄位
                for key, value in user_record.items():
                    if key not in ["user_name", "target", "platform", "留言內容", "日期", "last_updated", "need_reRun"]:
                        update_data["$set"][key] = value
                
                result = self.db.crawler_data.update_one(
                    {"_id": existing_record["_id"]},
                    update_data
                )
                
                return result.modified_count > 0
            else:
                # 插入新記錄
                result = self.db.crawler_data.insert_one(user_record)
                return result.inserted_id is not None
                
        except Exception as e:
            logger.error(f"❌ 智能更新用戶記錄失敗: {e}")
            return False
    
    def get_mongodb_targets(self) -> List[str]:
        """從MongoDB獲取實際存在的立委和事件"""
        try:
            all_targets = []
            
            # 從legislators集合獲取立委名稱
            legislators_collection = self.db.legislators
            legislators = legislators_collection.find({}, {"name": 1})
            legislator_names = [leg["name"] for leg in legislators if "name" in leg]
            all_targets.extend(legislator_names)
            
            # 從events集合獲取事件名稱
            events_collection = self.db.events
            events = events_collection.find({}, {"name": 1})
            event_names = [event["name"] for event in events if "name" in event]
            all_targets.extend(event_names)
            
            return all_targets
            
        except Exception as e:
            logger.error(f"❌ 從MongoDB獲取目標失敗: {e}")
            return []
    
    def list_available_legislators(self) -> List[str]:
        """列出可用的立委（只顯示MongoDB中存在且有backup資料的）"""
        mongodb_targets = self.get_mongodb_targets()
        available_legislators = []
        
        for target in mongodb_targets:
            # 檢查是否有任何平台的backup資料
            has_backup = False
            for platform in ['ptt', 'youtube', 'threads']:
                backup_file = os.path.join(self.backup_dir, "data", platform, f"{target}.json")
                if os.path.exists(backup_file):
                    has_backup = True
                    break
            
            if has_backup:
                available_legislators.append(target)
        
        return available_legislators
    
    def restore_all_legislators(self, platforms: List[str] = None) -> bool:
        """還原所有立委的資料"""
        try:
            legislators = self.list_available_legislators()
            logger.info(f"📋 找到 {len(legislators)} 個目標的backup資料")
            
            success_count = 0
            for target_name in legislators:
                logger.info(f"🔄 還原目標: {target_name}")
                if self.restore_legislator(target_name, platforms):
                    success_count += 1
                else:
                    logger.error(f"❌ {target_name} 還原失敗")
            
            logger.info(f"✅ 還原完成: {success_count}/{len(legislators)} 個目標成功")
            return success_count > 0
            
        except Exception as e:
            logger.error(f"❌ 還原所有目標失敗: {e}")
            return False

def main():
    """主函數"""
    if len(sys.argv) < 2:
        print("使用方法:")
        print("  python restore.py <立委姓名> [平台1,平台2,...]")
        print("  python restore.py --all [平台1,平台2,...]")
        print("  python restore.py --list")
        print("")
        print("範例:")
        print("  python restore.py 洪孟楷")
        print("  python restore.py 徐巧芯 ptt,youtube")
        print("  python restore.py --all")
        print("  python restore.py --all ptt")
        print("  python restore.py --list")
        sys.exit(1)
    
    # 初始化還原器
    restorer = BackupRestorer()
    
    if sys.argv[1] == "--list":
        # 列出可用立委
        legislators = restorer.list_available_legislators()
        print(f"📋 可用立委 ({len(legislators)} 個):")
        for i, legislator in enumerate(legislators, 1):
            print(f"  {i:2d}. {legislator}")
        return
    
    elif sys.argv[1] == "--all":
        # 還原所有立委
        platforms = None
        if len(sys.argv) > 2:
            platforms = [p.strip() for p in sys.argv[2].split(',')]
        
        print(f"🔄 還原所有立委")
        if platforms:
            print(f"📱 平台: {', '.join(platforms)}")
        else:
            print("📱 平台: 所有平台")
        
        success = restorer.restore_all_legislators(platforms)
        if success:
            print("✅ 還原完成！")
        else:
            print("❌ 還原失敗！")
    
    else:
        # 還原單一立委
        legislator_name = sys.argv[1]
        platforms = None
        
        if len(sys.argv) > 2:
            platforms = [p.strip() for p in sys.argv[2].split(',')]
        
        print(f"🔄 還原立委: {legislator_name}")
        if platforms:
            print(f"📱 平台: {', '.join(platforms)}")
        else:
            print("📱 平台: 所有平台")
        
        success = restorer.restore_legislator(legislator_name, platforms)
        if success:
            print("✅ 還原完成！")
        else:
            print("❌ 還原失敗！")

if __name__ == "__main__":
    main()
