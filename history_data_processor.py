#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
歷史數據處理器 - 重新處理CRAWLER_HISTORY數據並修正MongoDB日期
"""

import os
import json
import logging
from datetime import datetime
from typing import Dict, List, Any, Optional
import pymongo
from pymongo import MongoClient
import re
from config import CurrentConfig

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler('history_data_processor.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

class HistoryDataProcessor:
    """歷史數據處理器"""
    
    def __init__(self, base_dir: str = ".", mongo_uri: str = None):
        self.base_dir = base_dir
        self.history_dir = os.path.join(base_dir, "backups", "CRAWLER_HISTORY", "data_history")
        self.mongo_uri = mongo_uri or CurrentConfig.MONGODB_URI
        self.mongo_dbname = CurrentConfig.MONGODB_DBNAME
        self.client = None
        self.db = None
        
        # 立委姓名映射
        self.legislator_mapping = {
            "丁學忠": "丁學忠",
            "傅崐萁": "傅崐萁", 
            "黃建賓": "黃建賓",
            "洪孟楷": "洪孟楷",
            "葉元之": "葉元之",
            "張智倫": "張智倫",
            "林德福": "林德福",
            "羅明才": "羅明才",
            "廖先翔": "廖先翔",
            "王鴻薇": "王鴻薇",
            "李彥秀": "李彥秀",
            "羅智強": "羅智強",
            "林沛祥": "林沛祥",
            "牛煦庭": "牛煦庭",
            "涂權吉": "涂權吉",
            "魯明哲": "魯明哲",
            "萬美玲": "萬美玲",
            "徐巧芯": "徐巧芯",
            "賴士葆": "賴士葆"
        }
    
    def connect_mongodb(self):
        """連接MongoDB"""
        try:
            self.client = MongoClient(self.mongo_uri)
            self.db = self.client[self.mongo_dbname]
            logger.info(f"✅ MongoDB連接成功: {self.mongo_uri}/{self.mongo_dbname}")
            return True
        except Exception as e:
            logger.error(f"❌ MongoDB連接失敗: {e}")
            return False
    
    def close_mongodb(self):
        """關閉MongoDB連接"""
        if self.client:
            self.client.close()
            logger.info("🔌 MongoDB連接已關閉")
    
    def scan_history_files(self) -> Dict[str, List[str]]:
        """掃描歷史數據文件"""
        logger.info("🔍 開始掃描歷史數據文件...")
        
        files_by_platform = {
            'ptt': [],
            'threads': [],
            'youtube': []
        }
        
        if not os.path.exists(self.history_dir):
            logger.error(f"❌ 歷史數據目錄不存在: {self.history_dir}")
            return files_by_platform
        
        for filename in os.listdir(self.history_dir):
            if filename.endswith('.json'):
                if filename.startswith('ptt_'):
                    files_by_platform['ptt'].append(filename)
                elif filename.startswith('threads_'):
                    files_by_platform['threads'].append(filename)
                elif filename.startswith('youtube_'):
                    files_by_platform['youtube'].append(filename)
        
        logger.info(f"📊 掃描完成:")
        logger.info(f"  - PTT文件: {len(files_by_platform['ptt'])} 個")
        logger.info(f"  - Threads文件: {len(files_by_platform['threads'])} 個")
        logger.info(f"  - YouTube文件: {len(files_by_platform['youtube'])} 個")
        
        return files_by_platform
    
    def extract_legislator_from_filename(self, filename: str) -> Optional[str]:
        """從文件名提取立委姓名"""
        # 文件名格式: platform_日期_立委名.json
        parts = filename.replace('.json', '').split('_')
        if len(parts) >= 3:
            legislator_name = parts[2]
            return self.legislator_mapping.get(legislator_name, legislator_name)
        return None
    
    def process_ptt_data(self, filepath: str, legislator_name: str) -> List[Dict]:
        """處理PTT數據"""
        logger.info(f"  🔄 處理PTT數據: {os.path.basename(filepath)}")
        
        try:
            # 檢查文件大小，避免處理過大的文件
            file_size = os.path.getsize(filepath)
            if file_size > 100 * 1024 * 1024:  # 100MB
                logger.warning(f"  ⚠️ 文件過大 ({file_size / 1024 / 1024:.1f}MB)，跳過處理")
                return []
            
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            processed_data = []
            filename = os.path.basename(filepath)
            
            for item in data:
                # 提取主留言數據
                date_str = item.get('日期', '')
                normalized_date = self.normalize_date(date_str, 'ptt', filename)
                
                main_comment = {
                    'platform': 'ptt',
                    'legislator_name': legislator_name,
                    'user_name': item.get('用戶', ''),
                    'content': item.get('留言', ''),
                    'date': date_str,
                    'normalized_date': normalized_date,
                    'post_date': item.get('post_date', ''),
                    'timestamp': item.get('timestamp', 0),
                    'title': item.get('標題', ''),
                    'url': item.get('url', ''),
                    'ptt_post_id': item.get('ptt_post_id', ''),
                    'ptt_comment_id': item.get('ptt_comment_id', ''),
                    'ip_address': item.get('IP地址', ''),
                    'label': item.get('標籤', ''),
                    'author': item.get('author', ''),
                    'is_reply': False
                }
                
                if main_comment['user_name'] and main_comment['content']:
                    processed_data.append(main_comment)
                
                # 處理回覆
                replies = item.get('回覆', [])
                for reply in replies:
                    reply_date_str = reply.get('日期', '')
                    reply_normalized_date = self.normalize_date(reply_date_str, 'ptt', filename)
                    
                    reply_data = {
                        'platform': 'ptt',
                        'legislator_name': legislator_name,
                        'user_name': reply.get('用戶', ''),
                        'content': reply.get('留言', ''),
                        'date': reply_date_str,
                        'normalized_date': reply_normalized_date,
                        'timestamp': reply.get('timestamp', 0),
                        'ptt_comment_id': reply.get('ptt_comment_id', ''),
                        'ip_address': reply.get('IP地址', ''),
                        'is_reply': True
                    }
                    
                    if reply_data['user_name'] and reply_data['content']:
                        processed_data.append(reply_data)
            
            logger.info(f"  ✅ PTT數據處理完成: {len(processed_data)} 條記錄")
            return processed_data
            
        except Exception as e:
            logger.error(f"  ❌ PTT數據處理失敗: {e}")
            return []
    
    def process_threads_data(self, filepath: str, legislator_name: str) -> List[Dict]:
        """處理Threads數據"""
        logger.info(f"  🔄 處理Threads數據: {os.path.basename(filepath)}")
        
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            processed_data = []
            filename = os.path.basename(filepath)
            
            for item in data:
                # 處理主貼文
                main_post = item.get('主貼文', {})
                if main_post:
                    date_str = main_post.get('時間', '')
                    normalized_date = self.normalize_date(date_str, 'threads', filename)
                    
                    main_data = {
                        'platform': 'threads',
                        'legislator_name': legislator_name,
                        'user_name': main_post.get('用戶', ''),
                        'content': main_post.get('內容', ''),
                        'date': date_str,
                        'normalized_date': normalized_date,
                        'relative_time': main_post.get('相對時間', ''),
                        'threads_post_id': item.get('threads_post_id', ''),
                        'threads_post_url': item.get('threads_post_url', ''),
                        'is_reply': False
                    }
                    
                    if main_data['user_name'] and main_data['content']:
                        processed_data.append(main_data)
                
                # 處理回覆
                replies = item.get('回覆', [])
                for reply in replies:
                    date_str = reply.get('時間', '')
                    normalized_date = self.normalize_date(date_str, 'threads', filename)
                    
                    reply_data = {
                        'platform': 'threads',
                        'legislator_name': legislator_name,
                        'user_name': reply.get('用戶', ''),
                        'content': reply.get('留言', ''),
                        'date': date_str,
                        'normalized_date': normalized_date,
                        'threads_comment_id': reply.get('threads_comment_id', ''),
                        'likes': reply.get('按讚數', 0),
                        'is_reply': True
                    }
                    
                    if reply_data['user_name'] and reply_data['content']:
                        processed_data.append(reply_data)
            
            logger.info(f"  ✅ Threads數據處理完成: {len(processed_data)} 條記錄")
            return processed_data
            
        except Exception as e:
            logger.error(f"  ❌ Threads數據處理失敗: {e}")
            return []
    
    def process_youtube_data(self, filepath: str, legislator_name: str) -> List[Dict]:
        """處理YouTube數據"""
        logger.info(f"  🔄 處理YouTube數據: {os.path.basename(filepath)}")
        
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            processed_data = []
            filename = os.path.basename(filepath)
            
            for item in data:
                comments_data = item.get('留言資料', [])
                
                for comment_item in comments_data:
                    # 處理主留言
                    main_comment = comment_item.get('主留言', {})
                    if main_comment:
                        date_str = main_comment.get('留言時間', '')
                        normalized_date = self.normalize_date(date_str, 'youtube', filename)
                        
                        main_data = {
                            'platform': 'youtube',
                            'legislator_name': legislator_name,
                            'user_name': main_comment.get('用戶名', '').replace('@', ''),
                            'content': main_comment.get('留言內容', ''),
                            'date': date_str,
                            'normalized_date': normalized_date,
                            'likes': main_comment.get('按讚數', 0),
                            'video_title': item.get('影片標題', ''),
                            'video_url': item.get('影片網址', ''),
                            'channel_name': item.get('頻道名稱', ''),
                            'view_count': item.get('觀看次數', ''),
                            'is_reply': False
                        }
                        
                        if main_data['user_name'] and main_data['content']:
                            processed_data.append(main_data)
                    
                    # 處理回覆
                    replies = comment_item.get('回覆', [])
                    for reply in replies:
                        date_str = reply.get('留言時間', '')
                        normalized_date = self.normalize_date(date_str, 'youtube', filename)
                        
                        reply_data = {
                            'platform': 'youtube',
                            'legislator_name': legislator_name,
                            'user_name': reply.get('用戶名', '').replace('@', ''),
                            'content': reply.get('留言內容', ''),
                            'date': date_str,
                            'normalized_date': normalized_date,
                            'likes': reply.get('按讚數', 0),
                            'video_title': item.get('影片標題', ''),
                            'video_url': item.get('影片網址', ''),
                            'channel_name': item.get('頻道名稱', ''),
                            'view_count': item.get('觀看次數', ''),
                            'is_reply': True
                        }
                        
                        if reply_data['user_name'] and reply_data['content']:
                            processed_data.append(reply_data)
            
            logger.info(f"  ✅ YouTube數據處理完成: {len(processed_data)} 條記錄")
            return processed_data
            
        except Exception as e:
            logger.error(f"  ❌ YouTube數據處理失敗: {e}")
            return []
    
    def normalize_date(self, date_str: str, platform: str, filename: str = "") -> Optional[str]:
        """標準化日期格式"""
        if not date_str:
            return None
        
        try:
            # PTT日期格式: "2025/01/07 01:00"
            if platform == 'ptt':
                if '/' in date_str and ' ' in date_str:
                    date_part, time_part = date_str.split(' ', 1)
                    year, month, day = date_part.split('/')
                    return f"{year}-{month.zfill(2)}-{day.zfill(2)} {time_part}"
            
            # Threads日期格式: "2025-07-21"
            elif platform == 'threads':
                if '-' in date_str and len(date_str) == 10:
                    return date_str
            
            # YouTube日期格式: "3 週前", "4 天前" 等相對時間
            elif platform == 'youtube':
                # 從文件名提取實際日期
                if filename:
                    # 文件名格式: youtube_20250822_洪孟楷.json
                    parts = filename.replace('.json', '').split('_')
                    if len(parts) >= 2:
                        file_date = parts[1]  # 20250822
                        try:
                            # 轉換為標準格式
                            year = file_date[:4]
                            month = file_date[4:6]
                            day = file_date[6:8]
                            return f"{year}-{month}-{day}"
                        except:
                            pass
                
                # 如果無法從文件名提取，嘗試解析相對時間
                return self.parse_relative_time(date_str)
            
            return date_str
            
        except Exception as e:
            logger.warning(f"⚠️ 日期標準化失敗: {date_str} - {e}")
            return date_str
    
    def parse_relative_time(self, relative_time: str) -> Optional[str]:
        """解析相對時間為絕對日期"""
        if not relative_time:
            return None
        
        try:
            from datetime import datetime, timedelta
            
            now = datetime.now()
            
            if '週前' in relative_time or '周前' in relative_time:
                weeks = int(re.findall(r'\d+', relative_time)[0])
                return (now - timedelta(weeks=weeks)).strftime('%Y-%m-%d')
            elif '天前' in relative_time:
                days = int(re.findall(r'\d+', relative_time)[0])
                return (now - timedelta(days=days)).strftime('%Y-%m-%d')
            elif '小時前' in relative_time:
                hours = int(re.findall(r'\d+', relative_time)[0])
                return (now - timedelta(hours=hours)).strftime('%Y-%m-%d')
            elif '分鐘前' in relative_time:
                minutes = int(re.findall(r'\d+', relative_time)[0])
                return (now - timedelta(minutes=minutes)).strftime('%Y-%m-%d')
            else:
                # 如果無法解析，返回當前日期
                return now.strftime('%Y-%m-%d')
                
        except Exception as e:
            logger.warning(f"⚠️ 相對時間解析失敗: {relative_time} - {e}")
            return None
    
    def update_mongodb_dates(self, processed_data: List[Dict], filename: str = ""):
        """更新MongoDB中的日期 - 直接更新date欄位"""
        if self.db is None:
            logger.error("❌ MongoDB未連接")
            return
        
        logger.info(f"🔄 開始更新MongoDB日期，共 {len(processed_data)} 條記錄...")
        
        collection = self.db.crawler_data
        updated_count = 0
        
        for item in processed_data:
            try:
                user_name = item.get('user_name', '')
                legislator_name = item.get('legislator_name', '')
                platform = item.get('platform', '')
                normalized_date = item.get('normalized_date', '')
                
                if not user_name or not legislator_name or not normalized_date:
                    logger.debug(f"  ⚠️ 跳過記錄: user_name={user_name}, legislator_name={legislator_name}, normalized_date={normalized_date}")
                    continue
                
                # 查找匹配的記錄 - 更精確的匹配
                query = {
                    'user_name': user_name,
                    'target': legislator_name,
                    'platform': platform
                }
                
                # 更新日期 - 直接更新date欄位
                update_data = {
                    '$set': {
                        'date': normalized_date,
                        'last_updated': datetime.now().isoformat()
                    },
                    '$unset': {
                        '日期': 1,  # 刪除中文日期欄位
                        'normalized_date': 1,  # 刪除標準化日期欄位
                        'original_date': 1,  # 刪除原始日期欄位
                        'source': 1,  # 刪除source欄位
                        'data_source': 1,  # 刪除data_source欄位
                        'stance': 1  # 刪除stance欄位
                    }
                }
                
                result = collection.update_many(query, update_data)
                if result.modified_count > 0:
                    updated_count += result.modified_count
                    logger.debug(f"  ✅ 更新 {user_name} ({legislator_name}) - {platform}: {normalized_date}")
                else:
                    logger.debug(f"  ⚠️ 未找到匹配記錄: {user_name} ({legislator_name}) - {platform}")
                
            except Exception as e:
                logger.error(f"  ❌ 更新失敗 {item.get('user_name', '')}: {e}")
                continue
        
        logger.info(f"🎉 MongoDB更新完成: 共更新 {updated_count} 條記錄")
    
    def save_processed_data(self, processed_data: List[Dict]):
        """保存處理後的數據到文件"""
        try:
            # 創建輸出目錄
            output_dir = os.path.join(self.base_dir, "processed_history_data")
            os.makedirs(output_dir, exist_ok=True)
            
            # 按平台分組保存
            platforms = ['ptt', 'threads', 'youtube']
            
            for platform in platforms:
                platform_data = [item for item in processed_data if item.get('platform') == platform]
                
                if platform_data:
                    output_file = os.path.join(output_dir, f"processed_{platform}_data.json")
                    
                    with open(output_file, 'w', encoding='utf-8') as f:
                        json.dump(platform_data, f, ensure_ascii=False, indent=2)
                    
                    logger.info(f"💾 {platform} 數據已保存: {output_file} ({len(platform_data)} 條記錄)")
            
            # 保存所有數據的統計報告
            stats_file = os.path.join(output_dir, "processing_statistics.json")
            statistics = {
                'total_records': len(processed_data),
                'platform_breakdown': {},
                'legislator_breakdown': {},
                'processing_time': datetime.now().isoformat()
            }
            
            # 按平台統計
            for platform in platforms:
                platform_count = len([item for item in processed_data if item.get('platform') == platform])
                statistics['platform_breakdown'][platform] = platform_count
            
            # 按立委統計
            legislators = set(item.get('legislator_name', '') for item in processed_data)
            for legislator in legislators:
                if legislator:
                    legislator_count = len([item for item in processed_data if item.get('legislator_name') == legislator])
                    statistics['legislator_breakdown'][legislator] = legislator_count
            
            with open(stats_file, 'w', encoding='utf-8') as f:
                json.dump(statistics, f, ensure_ascii=False, indent=2)
            
            logger.info(f"📊 統計報告已保存: {stats_file}")
            logger.info(f"📁 所有處理後的數據保存在: {output_dir}")
            
        except Exception as e:
            logger.error(f"❌ 保存處理後數據失敗: {e}")
    
    def process_all_history_data(self):
        """處理所有歷史數據"""
        logger.info("🚀 開始處理所有歷史數據...")
        
        # 連接MongoDB
        if not self.connect_mongodb():
            return False
        
        try:
            # 掃描文件
            files_by_platform = self.scan_history_files()
            
            all_processed_data = []
            
            # 處理PTT數據
            for filename in files_by_platform['ptt']:
                legislator_name = self.extract_legislator_from_filename(filename)
                if legislator_name:
                    filepath = os.path.join(self.history_dir, filename)
                    data = self.process_ptt_data(filepath, legislator_name)
                    # 為每條記錄添加文件名信息
                    for item in data:
                        item['source_filename'] = filename
                    all_processed_data.extend(data)
            
            # 處理Threads數據
            for filename in files_by_platform['threads']:
                legislator_name = self.extract_legislator_from_filename(filename)
                if legislator_name:
                    filepath = os.path.join(self.history_dir, filename)
                    data = self.process_threads_data(filepath, legislator_name)
                    # 為每條記錄添加文件名信息
                    for item in data:
                        item['source_filename'] = filename
                    all_processed_data.extend(data)
            
            # 處理YouTube數據
            for filename in files_by_platform['youtube']:
                legislator_name = self.extract_legislator_from_filename(filename)
                if legislator_name:
                    filepath = os.path.join(self.history_dir, filename)
                    data = self.process_youtube_data(filepath, legislator_name)
                    # 為每條記錄添加文件名信息
                    for item in data:
                        item['source_filename'] = filename
                    all_processed_data.extend(data)
            
            logger.info(f"📊 數據處理完成: 共 {len(all_processed_data)} 條記錄")
            
            # 保存處理後的數據到文件
            self.save_processed_data(all_processed_data)
            
            # 更新MongoDB
            self.update_mongodb_dates(all_processed_data)
            
            return True
            
        except Exception as e:
            logger.error(f"❌ 處理失敗: {e}")
            return False
        
        finally:
            self.close_mongodb()

def main():
    """主函數"""
    processor = HistoryDataProcessor()
    
    logger.info("=" * 60)
    logger.info("🔄 歷史數據處理器啟動")
    logger.info("=" * 60)
    
    success = processor.process_all_history_data()
    
    if success:
        logger.info("🎉 歷史數據處理完成！")
    else:
        logger.error("❌ 歷史數據處理失敗！")

if __name__ == "__main__":
    main()
