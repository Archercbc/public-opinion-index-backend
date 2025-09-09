#!/usr/bin/env python3
"""
時間序列分析器 - 修復版本
修復累積統計的計算邏輯錯誤
"""

import os
import sys
import logging
from datetime import datetime, timedelta
from typing import Dict, List, Any, Optional
from collections import defaultdict
import json

# 添加項目根目錄到 Python 路徑
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, project_root)

def get_mongo_connection_string(base_dir: str) -> str:
    """獲取 MongoDB 連接字符串"""
    try:
        # 嘗試從 backend/config.py 讀取
        config_file = os.path.join(base_dir, "config", "config.py")
        if os.path.exists(config_file):
            import importlib.util
            spec = importlib.util.spec_from_file_location("config", config_file)
            config_module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(config_module)
            
            # 使用 DevelopmentConfig
            mongo_uri = getattr(config_module.DevelopmentConfig, 'MONGODB_URI', 'mongodb://localhost:27017/')
            db_name = getattr(config_module.DevelopmentConfig, 'MONGODB_DBNAME', 'legislator_recall')
            return f"{mongo_uri}{db_name}"
        else:
            # 默認連接字符串
            return "mongodb://localhost:27017/social_media_analysis"
    except Exception as e:
        print(f"⚠️ 配置文件讀取失敗，使用默認連接: {e}")
        return "mongodb://localhost:27017/social_media_analysis"

# 配置日誌
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

class TimeSeriesAnalyzer:
    """時間序列分析器 - 修復版本"""
    
    def __init__(self, base_dir: str):
        """
        初始化時間序列分析器
        
        Args:
            base_dir: 項目基礎目錄
        """
        self.base_dir = base_dir
        self.mongo_uri = get_mongo_connection_string(base_dir)
        
        try:
            from pymongo import MongoClient
            self.mongo_client = MongoClient(self.mongo_uri)
            self.db = self.mongo_client.legislator_recall
            logger.info("✅ MongoDB 連接成功")
        except Exception as e:
            logger.error(f"❌ MongoDB 連接失敗: {e}")
            raise
    
    def analyze_legislator_time_series(self, legislator_name: str) -> Dict[str, Any]:
        """
        分析單個立委的時間序列數據
        
        Args:
            legislator_name: 立委姓名
            
        Returns:
            包含時間序列統計的字典
        """
        logger.info(f"📊 開始分析立委 {legislator_name} 的時間序列數據")
        
        try:
            # 1. 從 crawler_data 撈出該立委所有資料
            crawler_data = self._get_legislator_crawler_data(legislator_name)
            if not crawler_data:
                logger.warning(f"⚠️ 立委 {legislator_name} 沒有 crawler_data")
                return {}
            
            # 2. 按日期降序排列 
            sorted_data = self._sort_data_by_date(crawler_data)
            if sorted_data:
                logger.info(f"📅 獲取到 {len(sorted_data)} 條數據，日期範圍: {sorted_data[0]['parsed_date'].date()} 到 {sorted_data[-1]['parsed_date'].date()}")
            else:
                logger.warning("⚠️ 沒有有效的排序數據")
                return {}
            
            # 3. 生成時間序列統計
            time_series_stats = self._generate_time_series_stats(sorted_data)
            
            return time_series_stats
            
        except Exception as e:
            logger.error(f"❌ 分析立委 {legislator_name} 時間序列失敗: {e}")
            return {}
    
    def _get_legislator_crawler_data(self, legislator_name: str) -> List[Dict[str, Any]]:
        """
        從 crawler_data 獲取立委的所有數據
        
        Args:
            legislator_name: 立委姓名
            
        Returns:
            立委的 crawler_data 列表
        """
        try:
            # 先檢查資料庫中有哪些集合
            collections = self.db.list_collection_names()
            logger.info(f"📊 資料庫中的集合: {collections}")
            
            # 查詢該立委的所有 crawler_data，先不限制欄位，看看完整結構
            cursor = self.db.crawler_data.find({"target": legislator_name})
            
            data = list(cursor)
            logger.info(f"📊 從 crawler_data 獲取到 {len(data)} 條記錄")
            
            # 檢查數據結構
            if data:
                sample_item = data[0]
                logger.info(f"📋 數據範例: {list(sample_item.keys())}")
                logger.info(f"📋 完整數據範例: {sample_item}")
                if '日期' in sample_item:
                    logger.info(f"📅 日期欄位範例: {sample_item['日期']}")
                else:
                    logger.warning(f"⚠️ 數據中沒有 '日期' 欄位")
                    # 檢查是否有其他可能的日期欄位
                    for key, value in sample_item.items():
                        if 'date' in key.lower() or 'time' in key.lower():
                            logger.info(f"🔍 發現可能的日期欄位: {key} = {value}")
            
            # 如果沒有找到數據，嘗試其他可能的集合
            if not data:
                logger.info(f"🔍 嘗試在其他集合中查找 {legislator_name} 的數據...")
                
                # 檢查 processed 集合
                if 'processed' in collections:
                    processed_cursor = self.db.processed.find(
                        {"target": legislator_name},
                        {
                            "日期": 1,
                            "情感標籤": 1,
                            "情緒": 1,
                            "user_name": 1,
                            "留言內容": 1,
                            "platform": 1
                        }
                    )
                    processed_data = list(processed_cursor)
                    if processed_data:
                        logger.info(f"📊 從 processed 集合獲取到 {len(processed_data)} 條記錄")
                        return processed_data
                
                # 檢查 final_data 集合
                if 'final_data' in collections:
                    final_cursor = self.db.final_data.find(
                        {"target": legislator_name},
                        {
                            "日期": 1,
                            "情感標籤": 1,
                            "情緒": 1,
                            "user_name": 1,
                            "留言內容": 1,
                            "platform": 1
                        }
                    )
                    final_data = list(final_cursor)
                    if final_data:
                        logger.info(f"📊 從 final_data 集合獲取到 {len(final_data)} 條記錄")
                        return final_data
            
            return data
            
        except Exception as e:
            logger.error(f"❌ 獲取 crawler_data 失敗: {e}")
            return []
    
    def _sort_data_by_date(self, data: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        按日期降序排列數據
        
        Args:
            data: 原始數據列表
            
        Returns:
            按日期降序排列的數據列表
        """
        try:
            # 檢查數據結構，尋找日期欄位
            if not data:
                logger.warning("⚠️ 沒有數據可以排序")
                return []
            
            sample_item = data[0]
            date_field = None
            
            # 檢查是否有 日期 欄位
            if '日期' not in sample_item or not sample_item['日期']:
                logger.warning("⚠️ 找不到有效的 '日期' 欄位")
                return []
            
            date_field = '日期'
            logger.info("📅 使用 '日期' 欄位")
            
            # 過濾掉沒有日期的數據
            valid_data = []
            for item in data:
                if item.get(date_field):
                    # 處理不同的日期格式
                    date_value = item[date_field]
                    if isinstance(date_value, str):
                        # 如果是字符串，嘗試解析
                        try:
                            # 嘗試不同的日期格式
                            if 'T' in date_value:  # ISO 格式
                                parsed_date = datetime.fromisoformat(date_value.replace('Z', '+00:00'))
                                item['parsed_date'] = parsed_date
                                valid_data.append(item)
                            elif len(date_value) == 10:  # YYYY-MM-DD 格式
                                parsed_date = datetime.strptime(date_value, '%Y-%m-%d')
                                item['parsed_date'] = parsed_date
                                valid_data.append(item)
                            else:
                                logger.warning(f"⚠️ 無法解析日期格式: {date_value}")
                        except Exception as e:
                            logger.warning(f"⚠️ 日期解析失敗: {date_value}, 錯誤: {e}")
                    elif isinstance(date_value, datetime):
                        # 如果已經是 datetime 對象
                        item['parsed_date'] = date_value
                        valid_data.append(item)
            
            logger.info(f"📅 找到 {len(valid_data)} 條有效日期記錄")
            
            if not valid_data:
                logger.warning("⚠️ 沒有有效的日期數據")
                return []
            
            # 按解析後的日期降序排列（最新的在前）
            sorted_data = sorted(valid_data, key=lambda x: x['parsed_date'], reverse=True)
            
            logger.info(f"📅 數據排序完成，共 {len(sorted_data)} 條有效記錄")
            logger.info(f"📅 日期範圍: {sorted_data[0]['parsed_date'].date()} 到 {sorted_data[-1]['parsed_date'].date()}")
            
            return sorted_data
            
        except Exception as e:
            logger.error(f"❌ 數據排序失敗: {e}")
            return []
    
    def _generate_time_series_stats(self, sorted_data: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        生成時間序列統計數據
        
        Args:
            sorted_data: 按日期排序的數據
            
        Returns:
            時間序列統計數據
        """
        try:
            # 獲取日期範圍
            if not sorted_data:
                return {}
            
            # 使用解析後的日期
            earliest_date = sorted_data[-1]['parsed_date']
            latest_date = sorted_data[0]['parsed_date']
            
            logger.info(f"📅 數據日期範圍: {earliest_date.date()} 到 {latest_date.date()}")
            
            # 生成時間序列統計
            time_series_stats = {
                "recent_7_days_daily": self._generate_daily_stats(sorted_data, 7),
                "recent_7_days_cumulative": self._generate_cumulative_stats(sorted_data, 7),
                "recent_14_days_daily": self._generate_daily_stats(sorted_data, 14),
                "recent_14_days_cumulative": self._generate_cumulative_stats(sorted_data, 14),
                "recent_30_days_daily": self._generate_daily_stats(sorted_data, 30),
                "recent_30_days_cumulative": self._generate_cumulative_stats(sorted_data, 30),
                "recent_90_days_daily": self._generate_daily_stats(sorted_data, 90),
                "recent_90_days_cumulative": self._generate_cumulative_stats(sorted_data, 90),
                "recent_180_days_daily": self._generate_daily_stats(sorted_data, 180),
                "recent_180_days_cumulative": self._generate_cumulative_stats(sorted_data, 180),
                "recent_365_days_daily": self._generate_daily_stats(sorted_data, 365),
                "recent_365_days_cumulative": self._generate_cumulative_stats(sorted_data, 365)
            }
            
            return time_series_stats
            
        except Exception as e:
            logger.error(f"❌ 生成時間序列統計失敗: {e}")
            return {}
    
    def _generate_daily_stats(self, sorted_data: List[Dict[str, Any]], days: int) -> Dict[str, Any]:
        """
        生成每日統計數據
        
        Args:
            sorted_data: 按日期排序的數據
            days: 天數
            
        Returns:
            每日統計數據
        """
        try:
            # 獲取日期範圍
            if not sorted_data:
                return {'description': f'最近{days}天', 'stats_points': [], 'total_points': 0}
            
            # 使用解析後的日期
            earliest_date = sorted_data[-1]['parsed_date']
            latest_date = sorted_data[0]['parsed_date']
            
            # 根據天數決定統計起點
            if days == 365:
                # 365天：從數據最早日期開始統計
                start_date = earliest_date
            else:
                # 其他天數：從今天回推指定天數
                start_date = latest_date - timedelta(days=days-1)
                # 但不能早於數據最早日期
                if start_date < earliest_date:
                    start_date = earliest_date
            
            # 篩選指定日期範圍的數據
            daily_data = []
            for item in sorted_data:
                item_date = item['parsed_date']
                if item_date >= start_date:
                    daily_data.append(item)
            
            # 按日期分組統計
            daily_stats = defaultdict(lambda: {
                'positive': 0,
                'negative': 0,
                'neutral': 0,
                'total_comments': 0,
                'unique_users': set()
            })
            
            for item in daily_data:
                date_str = item['parsed_date'].strftime('%Y-%m-%d')
                sentiment = item.get('情感標籤', '')
                user_name = item.get('user_name', '')
                
                # 統計情感標籤
                if sentiment == 'POSITIVE':
                    daily_stats[date_str]['positive'] += 1
                elif sentiment == 'NEGATIVE':
                    daily_stats[date_str]['negative'] += 1
                else:
                    daily_stats[date_str]['neutral'] += 1
                
                daily_stats[date_str]['total_comments'] += 1
                if user_name:
                    daily_stats[date_str]['unique_users'].add(user_name)
            
            # 轉換 unique_users 為數量
            for date in daily_stats:
                daily_stats[date]['unique_users'] = len(daily_stats[date]['unique_users'])
            
            # 生成統計點
            stats_points = []
            current_date = start_date
            while current_date <= latest_date:
                date_str = current_date.strftime('%Y-%m-%d')
                if date_str in daily_stats:
                    stats_points.append({
                        'date': date_str,
                        'sentiment_counts': {
                            'negative': daily_stats[date_str]['negative'],  # 支持罷免 = negative
                            'positive': daily_stats[date_str]['positive']   # 反對罷免 = positive
                        },
                        'total_comments': daily_stats[date_str]['total_comments'],
                        'unique_users': daily_stats[date_str]['unique_users']
                    })
                else:
                    # 如果某天沒有數據，添加空數據點
                    stats_points.append({
                        'date': date_str,
                        'sentiment_counts': {
                            'negative': 0,
                            'positive': 0
                        },
                        'total_comments': 0,
                        'unique_users': 0
                    })
                current_date += timedelta(days=1)
            
            # 計算該時段內的總和
            total_support = sum(point['sentiment_counts']['negative'] for point in stats_points)
            total_oppose = sum(point['sentiment_counts']['positive'] for point in stats_points)
            total_comments = sum(point['total_comments'] for point in stats_points)
            total_users = sum(point['unique_users'] for point in stats_points)
            
            return {
                'description': f'最近{days}天 (每日，每天一個統計點)',
                'stats_points': stats_points,
                'total_points': len(stats_points),
                'totals': {
                    'total_support': total_support,      # 支持罷免總數
                    'total_oppose': total_oppose,        # 反對罷免總數
                    'total_comments': total_comments,    # 總留言數
                    'total_users': total_users           # 總用戶數
                }
            }
            
        except Exception as e:
            logger.error(f"❌ 生成 {days} 天每日統計失敗: {e}")
            return {'description': f'最近{days}天', 'stats_points': [], 'total_points': 0}
    
    def _generate_cumulative_stats(self, sorted_data: List[Dict[str, Any]], days: int) -> Dict[str, Any]:
        """
        生成累計統計數據 - 正確的邏輯實現
        
        累積邏輯：
        1. 最後統計點：昨天
        2. 開始日期：今天回推X天
        3. 起始數據：開始日期當天數據 + 開始日期以前的所有歷史數據
        4. 累積方式：從起始數據開始，逐天加上開始日期之後的數據
        5. 最後統計點的數據必須等於該立委總體情緒數據
        
        Args:
            sorted_data: 按日期排序的數據（最新的在前）
            days: 天數
            
        Returns:
            累計統計數據
        """
        try:
            if not sorted_data:
                return {'description': f'最近{days}天', 'stats_points': [], 'total_points': 0}
            
            # 使用解析後的日期
            earliest_date = sorted_data[-1]['parsed_date']
            latest_date = sorted_data[0]['parsed_date']
            
            # 設定統計範圍
            # 最後統計點：今天 - 1 = 昨天
            from datetime import date
            today = date.today()
            end_date = datetime.combine(today, datetime.min.time()) - timedelta(days=1)
            
            # 開始日期：昨天回推X天
            start_date = end_date - timedelta(days=days-1)
            
            # 保持完整的統計期間，即使某些日期沒有數據
            # 這樣可以確保365天統計從一年前開始，有完整的時間序列
            logger.info(f"📅 {days}天累積統計邏輯：")
            logger.info(f"   今天: {today}")
            logger.info(f"   開始日期: {start_date.date()} (昨天回推{days}天)")
            logger.info(f"   結束日期: {end_date.date()} (昨天)")
            logger.info(f"   數據最早日期: {earliest_date.date()}")
            logger.info(f"   數據最晚日期: {latest_date.date()}")
            
            # 如果開始日期早於數據最早日期，這是正常的
            # 我們會為沒有數據的日期設置0值，保持完整的時間序列
            if start_date < earliest_date:
                logger.info(f"ℹ️ 開始日期 {start_date.date()} 早於數據最早日期 {earliest_date.date()}")
                logger.info(f"   這表示統計期間包含一些沒有數據的日期，這是正常的")
                logger.info(f"   我們會為這些日期設置0值，保持完整的時間序列")
            
            logger.info(f"📅 {days}天累積統計邏輯：")
            logger.info(f"   今天: {today}")
            logger.info(f"   開始日期: {start_date.date()} (昨天回推{days}天)")
            logger.info(f"   結束日期: {end_date.date()} (昨天)")
            
            # 按日期分組所有數據
            daily_totals = defaultdict(lambda: {
                'positive': 0,
                'negative': 0,
                'neutral': 0,
                'total': 0
            })
            
            for item in sorted_data:
                date_str = item['parsed_date'].strftime('%Y-%m-%d')
                sentiment = item.get('情感標籤', '')
                
                if sentiment == 'POSITIVE':
                    daily_totals[date_str]['positive'] += 1
                elif sentiment == 'NEGATIVE':
                    daily_totals[date_str]['negative'] += 1
                elif sentiment == 'NEUTRAL':
                    daily_totals[date_str]['neutral'] += 1
                else:
                    # Unknown 或其他標籤歸類為 neutral
                    daily_totals[date_str]['positive'] += 1
                    
                daily_totals[date_str]['total'] += 1
            
            # 計算起始值：起始點當日數據 + 起始點前面數據總和
            historical_positive = 0
            historical_negative = 0
            historical_neutral = 0
            historical_total = 0
            
            # 檢查起始點之前是否有數據
            has_historical_data = False
            for date_str, counts in daily_totals.items():
                date_obj = datetime.strptime(date_str, '%Y-%m-%d')
                if date_obj < start_date:
                    has_historical_data = True
                    historical_positive += counts['positive']
                    historical_negative += counts['negative']
                    historical_neutral += counts['neutral']
                    historical_total += counts['total']
            
            # 加上起始點當日的數據
            start_date_str = start_date.strftime('%Y-%m-%d')
            if start_date_str in daily_totals:
                start_counts = daily_totals[start_date_str]
                historical_positive += start_counts['positive']
                historical_negative += start_counts['negative']
                historical_neutral += start_counts['neutral']
                historical_total += start_counts['total']
            
            if has_historical_data:
                logger.info(f"📊 起始值設定：從 {start_date.date()} 開始")
                logger.info(f"   起始點當日 + 前面數據總和：正面 {historical_positive}，負面 {historical_negative}，中性 {historical_neutral}")
            else:
                logger.info(f"📊 起始值設定：從 {start_date.date()} 開始，起始點之前無數據，起始值 = 0")
                logger.info(f"   正面：{historical_positive}，負面：{historical_negative}，中性：{historical_neutral}")
            
            # 生成統計點日期列表
            point_dates = self._generate_point_dates_for_cumulative(start_date, end_date, days)
            
            # 生成累積統計
            stats_points = []
            
            for i, point_date in enumerate(point_dates):
                point_date_str = point_date.strftime('%Y-%m-%d')
                
                if i == 0:
                    # 第一個統計點（起始點）：使用計算好的起始值
                    cumulative_positive = historical_positive
                    cumulative_negative = historical_negative
                    cumulative_neutral = historical_neutral
                    cumulative_total = historical_total
                else:
                    # 後續統計點：從起始點的下一天開始累加
                    cumulative_positive = historical_positive
                    cumulative_negative = historical_negative
                    cumulative_neutral = historical_neutral
                    cumulative_total = historical_total
                    
                    # 累加從起始點下一天到當前統計點的數據
                    for date_str, counts in daily_totals.items():
                        date_obj = datetime.strptime(date_str, '%Y-%m-%d')
                        
                        if start_date < date_obj <= point_date:
                            # 從起始點下一天開始累加
                            cumulative_positive += counts['positive']
                            cumulative_negative += counts['negative']
                            cumulative_neutral += counts['neutral']
                            cumulative_total += counts['total']
                
                # 當天的新增數據（如果有的話）
                # 如果該日期沒有數據，設置為0
                daily_count = daily_totals.get(point_date_str, {}).get('total', 0)
                
                # 記錄每個統計點的詳細信息
                logger.debug(f"📊 統計點 {i+1}: {point_date_str}")
                logger.debug(f"   當日數據: {daily_count}")
                logger.debug(f"   累積總數: {cumulative_total}")
                logger.debug(f"   累積正面: {cumulative_positive}")
                logger.debug(f"   累積負面: {cumulative_negative}")
                
                stats_points.append({
                    'date': point_date_str,
                    'daily_count': daily_count,
                    'cumulative_count': cumulative_total,
                    'sentiment_counts': {
                        'negative': cumulative_negative,
                        'positive': cumulative_positive,
                        'neutral': cumulative_neutral
                    }
                })
            
            # 驗證最後統計點是否等於期間內數據總和
            if stats_points:
                final_point = stats_points[-1]
                
                # 計算期間內的數據總和（從起始日到結束日）
                period_positive = 0
                period_negative = 0
                period_neutral = 0
                period_total = 0
                
                for date_str, counts in daily_totals.items():
                    date_obj = datetime.strptime(date_str, '%Y-%m-%d')
                    if start_date <= date_obj <= end_date:
                        period_positive += counts['positive']
                        period_negative += counts['negative']
                        period_neutral += counts['neutral']
                        period_total += counts['total']
                
                logger.info(f"📊 驗證最後統計點：")
                logger.info(f"   最後統計點總數：{final_point['cumulative_count']}")
                logger.info(f"   期間內數據總數：{period_total}")
                logger.info(f"   最後統計點正面：{final_point['sentiment_counts']['positive']}")
                logger.info(f"   期間內正面：{period_positive}")
                logger.info(f"   最後統計點負面：{final_point['sentiment_counts']['negative']}")
                logger.info(f"   期間內負面：{period_negative}")
                
                # 檢查是否一致
                if (final_point['cumulative_count'] != period_total or
                    final_point['sentiment_counts']['positive'] != period_positive or
                    final_point['sentiment_counts']['negative'] != period_negative):
                    logger.error(f"❌ {days}天累積統計最後統計點與期間內數據不一致！")
                else:
                    logger.info(f"✅ {days}天累積統計最後統計點與期間內數據一致")
            
            # 計算該時段內的總和（從起始日到結束日）
            period_positive = 0
            period_negative = 0
            period_neutral = 0
            period_total = 0
            
            for date_str, counts in daily_totals.items():
                date_obj = datetime.strptime(date_str, '%Y-%m-%d')
                if start_date <= date_obj <= end_date:
                    period_positive += counts['positive']
                    period_negative += counts['negative']
                    period_neutral += counts['neutral']
                    period_total += counts['total']
            
            return {
                'description': f'最近{days}天累積統計（到昨天）',
                'stats_points': stats_points,
                'total_points': len(stats_points),
                'total_comments': cumulative_total if stats_points else 0,
                'totals': {
                    'total_support': period_negative,      # 支持罷免總數
                    'total_oppose': period_positive,       # 反對罷免總數
                    'total_neutral': period_neutral,       # 中性總數
                    'total_comments': period_total         # 總留言數
                }
            }
            
        except Exception as e:
            logger.error(f"❌ 生成 {days} 天累積統計失敗: {e}")
            import traceback
            logger.error(f"詳細錯誤: {traceback.format_exc()}")
            return {'description': f'最近{days}天', 'stats_points': [], 'total_points': 0}
    
    def _get_interval_and_points(self, days: int) -> int:
        """
        根據天數獲取間隔天數
        
        Args:
            days: 總天數
            
        Returns:
            int: 間隔天數
        """
        if days == 365:
            return 30  # 每30天一個點
        elif days == 180:
            return 10  # 每10天一個點
        elif days == 90:
            return 5   # 每5天一個點
        elif days == 30:
            return 2   # 每2天一個點
        elif days == 14:
            return 1   # 每天一個點
        elif days == 7:
            return 1   # 每天一個點
        else:
            return 1   # 默認每天一個點
    
    def update_legislator_statistics(self, legislator_name: str) -> bool:
        """
        更新立委的統計數據
        
        Args:
            legislator_name: 立委姓名
            
        Returns:
            更新是否成功
        """
        return self.update_target_statistics(legislator_name, "legislators")
    
    def update_event_statistics(self, event_name: str) -> bool:
        """
        更新事件的統計數據
        
        Args:
            event_name: 事件名稱
            
        Returns:
            更新是否成功
        """
        return self.update_target_statistics(event_name, "events")
    
    def update_target_statistics(self, target_name: str, mode: str = "legislators") -> bool:
        """
        更新目標的統計數據（立委或事件）
        
        Args:
            target_name: 目標名稱
            mode: 模式，"legislators" 或 "events"
            
        Returns:
            更新是否成功
        """
        try:
            target_type = "立委" if mode == "legislators" else "事件"
            logger.info(f"🔄 開始更新{target_type} {target_name} 的統計數據")
            
            # 生成時間序列統計
            time_series_stats = self.analyze_legislator_time_series(target_name)
            if not time_series_stats:
                logger.warning(f"⚠️ {target_type} {target_name} 沒有時間序列數據")
                return False
            
            # 計算總體統計
            total_stats = self._calculate_total_stats(target_name)
            
            # 計算recall_support和recall_oppose（與src/legislator.py的邏輯一致）
            recall_stats = self._calculate_recall_stats(target_name, time_series_stats)
            
            # 根據模式選擇集合
            collection_name = "legislators" if mode == "legislators" else "events"
            
            # 更新對應的集合
            update_data = {
                        "time_series_stats": time_series_stats,
                        "total_stats": total_stats,
                        "negative": recall_stats["negative"],
                        "positive": recall_stats["positive"],
                        "last_updated": datetime.utcnow()
                    }
            
            logger.info(f"📝 準備更新 MongoDB 數據:")
            logger.info(f"  - 集合: {collection_name}")
            logger.info(f"  - time_series_stats: {len(time_series_stats)} 個統計項目")
            logger.info(f"  - total_stats: {total_stats}")
            logger.info(f"  - negative: {recall_stats['negative']}")
            logger.info(f"  - positive: {recall_stats['positive']}")
            
            update_result = getattr(self.db, collection_name).update_one(
                {"target": target_name},
                {"$set": update_data}
            )
            
            if update_result.modified_count > 0:
                logger.info(f"✅ {target_type} {target_name} 統計數據更新成功")
                logger.info(f"  - negative: {recall_stats['negative']}")
                logger.info(f"  - positive: {recall_stats['positive']}")
                
                # 驗證更新是否成功
                updated_doc = getattr(self.db, collection_name).find_one({"target": target_name})
                if updated_doc:
                    logger.info(f"✅ MongoDB 驗證成功:")
                    logger.info(f"  - 更新後的 negative: {updated_doc.get('negative')}")
                    logger.info(f"  - 更新後的 positive: {updated_doc.get('positive')}")
                    logger.info(f"  - 更新後的 last_updated: {updated_doc.get('last_updated')}")
                else:
                    logger.error(f"❌ MongoDB 驗證失敗: 找不到更新後的文檔")
                
                return True
            else:
                logger.warning(f"⚠️ {target_type} {target_name} 統計數據沒有變化")
                return False
                
        except Exception as e:
            logger.error(f"❌ 更新{target_type} {target_name} 統計數據失敗: {e}")
            return False
    
    def _calculate_recall_stats(self, legislator_name: str, time_series_stats: Dict[str, Any]) -> Dict[str, int]:
        """
        計算立委的罷免支持/反對統計（與情感標籤命名保持一致）
        
        Args:
            legislator_name: 立委姓名
            time_series_stats: 時間序列統計數據
            
        Returns:
            Dict: 包含negative和positive的統計數據
        """
        try:
            # 優先使用365天累積統計，確保包含所有數據
            selected_stats = None
            period_desc = ""
            
            if 'recent_365_days_cumulative' in time_series_stats:
                selected_stats = time_series_stats['recent_365_days_cumulative']
                period_desc = "365天"
            elif 'recent_90_days_cumulative' in time_series_stats:
                selected_stats = time_series_stats['recent_90_days_cumulative']
                period_desc = "90天"
            elif 'recent_30_days_cumulative' in time_series_stats:
                selected_stats = time_series_stats['recent_30_days_cumulative']
                period_desc = "30天"
            elif 'recent_7_days_cumulative' in time_series_stats:
                selected_stats = time_series_stats['recent_7_days_cumulative']
                period_desc = "7天"
            else:
                logger.warning(f"⚠️ {legislator_name}: 沒有找到可用的時間序列統計數據")
                return {"negative": 0, "positive": 0}
            
            # 對於累積統計，使用最後一個統計點的數值
            if selected_stats and 'stats_points' in selected_stats and selected_stats['stats_points']:
                last_point = selected_stats['stats_points'][-1]
                sentiment_counts = last_point.get('sentiment_counts', {})
                
                # 直接使用negative/positive結構
                negative_count = sentiment_counts.get('negative', 0)
                positive_count = sentiment_counts.get('positive', 0)
                
                logger.info(f"📊 {legislator_name}: 使用{period_desc}累積統計最後一點")
                logger.info(f"  支持罷免(negative): {negative_count}")
                logger.info(f"  反對罷免(positive): {positive_count}")
                logger.info(f"  最後統計點總數: {last_point.get('cumulative_count', 0)}")
            else:
                logger.warning(f"⚠️ {legislator_name}: 時間序列統計數據結構不完整")
                negative_count = 0
                positive_count = 0
            
            return {
                "negative": negative_count,
                "positive": positive_count
            }
            
        except Exception as e:
            logger.error(f"❌ 計算立委 {legislator_name} 罷免統計失敗: {e}")
            return {"negative": 0, "positive": 0}
    
    def _calculate_total_stats(self, legislator_name: str) -> Dict[str, Any]:
        """
        計算立委的總體統計數據
        
        Args:
            legislator_name: 立委姓名
            
        Returns:
            總體統計數據
        """
        try:
            # 使用 MongoDB 聚合管道計算總體統計
            pipeline = [
                {"$match": {"target": legislator_name}},
                {"$group": {
                    "_id": None,
                    "total_comments": {"$sum": 1},
                    "total_users": {"$addToSet": "$user_name"},
                    "positive_count": {
                        "$sum": {"$cond": [{"$eq": ["$情感標籤", "POSITIVE"]}, 1, 0]}
                    },
                    "negative_count": {
                        "$sum": {"$cond": [{"$eq": ["$情感標籤", "NEGATIVE"]}, 1, 0]}
                    },
                    "neutral_count": {
                        "$sum": {"$cond": [{"$eq": ["$情感標籤", "NEUTRAL"]}, 1, 0]}
                    }
                }},
                {"$project": {
                    "_id": 0,
                    "total_comments": 1,
                    "total_users": {"$size": "$total_users"},
                    "positive_count": 1,
                    "negative_count": 1,
                    "neutral_count": 1
                }}
            ]
            
            result = list(self.db.crawler_data.aggregate(pipeline))
            if result:
                stats = result[0]
                logger.info(f"📊 立委 {legislator_name} 總體統計: {stats}")
                return stats
            else:
                logger.warning(f"⚠️ 立委 {legislator_name} 沒有總體統計數據")
                return {}
                
        except Exception as e:
            logger.error(f"❌ 計算立委 {legislator_name} 總體統計失敗: {e}")
            return {}
    
    def update_all_legislators(self, legislator_names: List[str] = None) -> bool:
        """
        更新所有立委的統計數據
        
        Args:
            legislator_names: 要更新的立委姓名列表，如果為 None 則更新所有立委
            
        Returns:
            更新是否成功
        """
        try:
            if legislator_names is None:
                # 獲取所有立委姓名
                legislators = self.db.legislators.find({}, {"name": 1})
                legislator_names = [leg["name"] for leg in legislators]
            
            logger.info(f"🔄 開始更新 {len(legislator_names)} 個立委的統計數據")
            
            success_count = 0
            for legislator_name in legislator_names:
                if self.update_legislator_statistics(legislator_name):
                    success_count += 1
                else:
                    logger.warning(f"⚠️ 立委 {legislator_name} 更新失敗")
            
            logger.info(f"✅ 統計數據更新完成: {success_count}/{len(legislator_names)} 成功")
            return success_count == len(legislator_names)
            
        except Exception as e:
            logger.error(f"❌ 批量更新立委統計數據失敗: {e}")
            return False
    
    def close(self):
        """關閉 MongoDB 連接"""
        if hasattr(self, 'mongo_client'):
            self.mongo_client.close()
            logger.info("🔌 MongoDB 連接已關閉")

    def _generate_point_dates_for_cumulative(self, start_date: datetime, end_date: datetime, days: int) -> List[datetime]:
        """
        為累積統計生成統計點日期列表
        
        Args:
            start_date: 開始日期
            end_date: 結束日期  
            days: 天數
            
        Returns:
            統計點日期列表
        """
        point_dates = []
        
        # 第一個統計點：開始日期
        point_dates.append(start_date)
        
        if start_date >= end_date:
            return point_dates
        
        total_days = (end_date - start_date).days
        
        if days <= 14:
            # 14天以下：每天一個點
            current_date = start_date + timedelta(days=1)
            while current_date <= end_date:
                point_dates.append(current_date)
                current_date += timedelta(days=1)
        elif days == 365:
            # 365天：固定12個點
            target_points = 12
            # 計算間隔，確保點數固定
            if total_days >= target_points - 1:
                interval = total_days // (target_points - 1)
                remainder = total_days % (target_points - 1)
            else:
                # 如果天數不足，每天一個點
                interval = 1
                remainder = 0
            
            current_date = start_date
            for i in range(target_points - 1):  # 除了起始點，還有30個點
                # 動態調整間隔，讓點分佈更均勻
                step = interval + (1 if i < remainder else 0)
                current_date += timedelta(days=step)
                if current_date <= end_date:
                    point_dates.append(current_date)
                else:
                    break
            
            # 確保最後一個點是結束日期
            if not point_dates or point_dates[-1] != end_date:
                point_dates.append(end_date)
                
        elif days == 180:
            # 180天：固定15個點
            target_points = 15
            if total_days >= target_points - 1:
                interval = total_days // (target_points - 1)
                remainder = total_days % (target_points - 1)
            else:
                interval = 1
                remainder = 0
            
            current_date = start_date
            for i in range(target_points - 1):  # 除了起始點，還有19個點
                step = interval + (1 if i < remainder else 0)
                current_date += timedelta(days=step)
                if current_date <= end_date:
                    point_dates.append(current_date)
                else:
                    break
            
            # 確保最後一個點是結束日期
            if not point_dates or point_dates[-1] != end_date:
                point_dates.append(end_date)
                
        elif days == 90:
            # 90天：固定18個點
            target_points = 18
            if total_days >= target_points - 1:
                interval = total_days // (target_points - 1)
                remainder = total_days % (target_points - 1)
            else:
                interval = 1
                remainder = 0
            
            current_date = start_date
            for i in range(target_points - 1):  # 除了起始點，還有17個點
                step = interval + (1 if i < remainder else 0)
                current_date += timedelta(days=step)
                if current_date <= end_date:
                    point_dates.append(current_date)
                else:
                    break
            
            # 確保最後一個點是結束日期
            if not point_dates or point_dates[-1] != end_date:
                point_dates.append(end_date)
                
        elif days == 30:
            # 30天：固定15個點
            target_points = 15
            if total_days >= target_points - 1:
                interval = total_days // (target_points - 1)
                remainder = total_days % (target_points - 1)
            else:
                interval = 1
                remainder = 0
            
            current_date = start_date
            for i in range(target_points - 1):  # 除了起始點，還有14個點
                step = interval + (1 if i < remainder else 0)
                current_date += timedelta(days=step)
                if current_date <= end_date:
                    point_dates.append(current_date)
                else:
                    break
            
            # 確保最後一個點是結束日期
            if not point_dates or point_dates[-1] != end_date:
                point_dates.append(end_date)
        else:
            # 其他天數：動態間隔，最多20個點
            max_points = 19  # 除了起始點外，最多19個點
            if total_days <= max_points:
                # 如果總天數不超過19天，每天一個點
                current_date = start_date + timedelta(days=1)
                while current_date <= end_date:
                    point_dates.append(current_date)
                    current_date += timedelta(days=1)
            else:
                # 動態計算間隔
                interval = total_days // max_points
                remainder = total_days % max_points
                
                current_date = start_date
                for i in range(max_points):
                    # 動態調整間隔，讓點分佈更均勻
                    step = interval + (1 if i < remainder else 0)
                    current_date += timedelta(days=step)
                    if current_date <= end_date:
                        point_dates.append(current_date)
                    else:
                        break
        
        return point_dates

    def _calculate_recall_stats_fixed(self, legislator_name: str, time_series_stats: Dict[str, Any]) -> Dict[str, int]:
        """
        修正後的罷免支持/反對統計計算
        直接使用最後統計點的數據，確保與總體數據一致
        """
        try:
            # 使用90天的累積數據
            if 'recent_90_days_cumulative' in time_series_stats:
                selected_stats = time_series_stats['recent_90_days_cumulative']
                period_desc = "90天"
            elif 'recent_30_days_cumulative' in time_series_stats:
                selected_stats = time_series_stats['recent_30_days_cumulative']
                period_desc = "30天"
            elif 'recent_7_days_cumulative' in time_series_stats:
                selected_stats = time_series_stats['recent_7_days_cumulative']
                period_desc = "7天"
            else:
                logger.warning(f"⚠️ {legislator_name}: 沒有找到可用的累積統計數據")
                return {"negative": 0, "positive": 0}
            
            # 使用最後一個統計點的數值
            if selected_stats and 'stats_points' in selected_stats and selected_stats['stats_points']:
                last_point = selected_stats['stats_points'][-1]
                sentiment_counts = last_point.get('sentiment_counts', {})
                
                negative_count = sentiment_counts.get('negative', 0)
                positive_count = sentiment_counts.get('positive', 0)
                
                logger.info(f"📊 {legislator_name}: 使用{period_desc}累積統計最後一點")
                logger.info(f"   支持罷免(negative): {negative_count}")
                logger.info(f"   反對罷免(positive): {positive_count}")
                
                return {
                    "negative": negative_count,
                    "positive": positive_count
                }
            else:
                logger.warning(f"⚠️ {legislator_name}: 累積統計數據結構不完整")
                return {"negative": 0, "positive": 0}
                
        except Exception as e:
            logger.error(f"❌ 計算立委 {legislator_name} 罷免統計失敗: {e}")
            return {"negative": 0, "positive": 0}

