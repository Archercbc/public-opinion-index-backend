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
            db_name = getattr(config_module.DevelopmentConfig, 'MONGODB_DBNAME', 'social_media_analysis')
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
            cursor = self.db.crawler_data.find({"name": legislator_name})
            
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
                        {"name": legislator_name},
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
                        {"name": legislator_name},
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
                            'support': daily_stats[date_str]['positive'],
                            'oppose': daily_stats[date_str]['negative']
                        },
                        'total_comments': daily_stats[date_str]['total_comments'],
                        'unique_users': daily_stats[date_str]['unique_users']
                    })
                else:
                    # 如果某天沒有數據，添加空數據點
                    stats_points.append({
                        'date': date_str,
                        'sentiment_counts': {
                            'support': 0,
                            'oppose': 0
                        },
                        'total_comments': 0,
                        'unique_users': 0
                    })
                current_date += timedelta(days=1)
            
            return {
                'description': f'最近{days}天 (每日，每天一個統計點)',
                'stats_points': stats_points,
                'total_points': len(stats_points)
            }
            
        except Exception as e:
            logger.error(f"❌ 生成 {days} 天每日統計失敗: {e}")
            return {'description': f'最近{days}天', 'stats_points': [], 'total_points': 0}
    
    def _generate_cumulative_stats(self, sorted_data: List[Dict[str, Any]], days: int) -> Dict[str, Any]:
        """
        生成累計統計數據 - 最終修復版本
        
        Args:
            sorted_data: 按日期排序的數據（最新的在前）
            days: 天數
            
        Returns:
            累計統計數據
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
                # 365天：從數據最早日期開始統計（真正的歷史累積）
                start_date = earliest_date
                logger.info(f"📅 365天統計：從最早日期 {start_date.date()} 開始（歷史累積）")
            else:
                # 其他天數：從今天回推指定天數，但起始點要包含之前的歷史數據
                period_start = latest_date - timedelta(days=days-1)
                # 但不能早於數據最早日期
                if period_start < earliest_date:
                    period_start = earliest_date
                
                # 真正的起始日期是數據的最早日期，這樣第一個統計點就會包含歷史數據
                start_date = earliest_date
                logger.info(f"📅 {days}天統計：期間從 {period_start.date()} 開始，但累積從最早日期 {start_date.date()} 開始（包含歷史數據）")
            
            # 篩選指定日期範圍的數據
            if days == 365:
                # 365天：使用整個數據範圍
                period_data = sorted_data
                logger.info(f"📊 365天統計：使用全部數據，共 {len(period_data)} 條")
            else:
                # 其他天數：只篩選期間內的數據，但累積時會包含歷史數據
                period_data = []
                for item in sorted_data:
                    item_date = item['parsed_date']
                    if period_start <= item_date <= latest_date:
                        period_data.append(item)
                logger.info(f"📊 {days}天期間內有 {len(period_data)} 條數據")
            
            # 按日期分組統計
            daily_totals = defaultdict(lambda: {
                'positive': 0,
                'negative': 0,
                'neutral': 0,
                'total': 0
            })
            
            for item in period_data:
                date_str = item['parsed_date'].strftime('%Y-%m-%d')
                sentiment = item.get('情感標籤', '')
                
                if sentiment == 'POSITIVE':
                    daily_totals[date_str]['positive'] += 1
                elif sentiment == 'NEGATIVE':
                    daily_totals[date_str]['negative'] += 1
                else:
                    daily_totals[date_str]['neutral'] += 1
                    
                daily_totals[date_str]['total'] += 1
            
            # 獲取統計間隔
            interval_days = self._get_interval_and_points(days)
            
            # 生成統計點的日期列表
            point_dates = []
            
            if days == 365:
                # 365天：從最早日期開始，每30天一個點
                # 但為了避免點數過多，我們限制最大點數為12個
                max_points = 20
                interval = max(1, (latest_date - start_date).days // max_points)
                
                current_date = start_date
                while current_date <= latest_date and len(point_dates) < max_points:
                    point_dates.append(current_date)
                    current_date += timedelta(days=interval)
                
                # 確保最後一個點是最新日期
                if not point_dates or point_dates[-1] < latest_date:
                    point_dates.append(latest_date)
                    
            elif days == 180:
                # 180天：每15天一個點，最多12個點
                max_points = 20
                interval = max(1, (latest_date - start_date).days // max_points)
                
                current_date = start_date
                while current_date <= latest_date and len(point_dates) < max_points:
                    point_dates.append(current_date)
                    current_date += timedelta(days=interval)
                
                if not point_dates or point_dates[-1] < latest_date:
                    point_dates.append(latest_date)
                    
            elif days == 90:
                # 90天：每10天一個點，最多9個點
                max_points =15
                interval = max(1, (latest_date - start_date).days // max_points)
                
                current_date = start_date
                while current_date <= latest_date and len(point_dates) < max_points:
                    point_dates.append(current_date)
                    current_date += timedelta(days=interval)
                
                if not point_dates or point_dates[-1] < latest_date:
                    point_dates.append(latest_date)
                    
            elif days == 30:
                # 30天：每5天一個點，最多6個點
                max_points = 12
                interval = max(1, (latest_date - start_date).days // max_points)
                
                current_date = start_date
                while current_date <= latest_date and len(point_dates) < max_points:
                    point_dates.append(current_date)
                    current_date += timedelta(days=interval)
                
                if not point_dates or point_dates[-1] < latest_date:
                    point_dates.append(latest_date)
                    
            else:
                # 14天和7天：每天一個點，從期間開始日期開始
                if days == 365:
                    current_date = start_date
                else:
                    current_date = period_start
                while current_date <= latest_date:
                    point_dates.append(current_date)
                    current_date += timedelta(days=1)
            
            # 確保最後一個點是最新日期
            if not point_dates or point_dates[-1] < latest_date:
                point_dates.append(latest_date)
            
            # 去重並排序（按升序，從舊到新）
            point_dates = sorted(list(set(point_dates)))
            
            logger.info(f"📊 生成 {len(point_dates)} 個統計點，從 {point_dates[0].date()} 到 {point_dates[-1].date()}")
            
            # 將每日統計按日期排序（重要：按升序排列）
            sorted_daily_dates = sorted(daily_totals.keys())
            logger.info(f"📊 有數據的日期: {len(sorted_daily_dates)} 天，從 {sorted_daily_dates[0] if sorted_daily_dates else 'N/A'} 到 {sorted_daily_dates[-1] if sorted_daily_dates else 'N/A'}")
            
            # 生成真正的累積統計
            stats_points = []
            
            for i, point_date in enumerate(point_dates):
                point_date_str = point_date.strftime('%Y-%m-%d')
                
                # 根據天數決定累積邏輯
                if days == 365:
                    # 365天：真正的歷史累積，從最早日期累積到當前統計點
                    period_start = start_date
                    period_end = point_date
                else:
                    # 其他天數：期間內累積，從起始日期累積到當前統計點
                    # 這樣第一個點會是最少的，最後一個點會是最多的
                    period_start = start_date
                    period_end = point_date
                
                # 計算從 period_start 到 period_end 的累積數據
                cumulative_positive = 0
                cumulative_negative = 0
                cumulative_neutral = 0
                cumulative_total = 0
                
                # 遍歷所有日期，累加從起始日期到當前統計點的數據
                for date_key in sorted_daily_dates:
                    date_obj = datetime.strptime(date_key, '%Y-%m-%d')
                    if period_start <= date_obj <= period_end:
                        cumulative_positive += daily_totals[date_key]['positive']
                        cumulative_negative += daily_totals[date_key]['negative']
                        cumulative_neutral += daily_totals[date_key]['neutral']
                        cumulative_total += daily_totals[date_key]['total']
                
                # 記錄當天的數量（如果當天有數據）
                daily_count = daily_totals.get(point_date_str, {}).get('total', 0)
                
                stats_points.append({
                    'date': point_date_str,
                    'daily_count': daily_count,
                    'cumulative_count': cumulative_total,
                    'sentiment_counts': {
                        'support': cumulative_positive,
                        'oppose': cumulative_negative
                    }
                })
                

            # 驗證最終累積數量
            total_in_period = sum(daily['total'] for daily in daily_totals.values())
            total_positive_in_period = sum(daily['positive'] for daily in daily_totals.values())
            total_negative_in_period = sum(daily['negative'] for daily in daily_totals.values())
            
            final_cumulative = stats_points[-1]['cumulative_count'] if stats_points else 0
            final_support = stats_points[-1]['sentiment_counts']['support'] if stats_points else 0
            final_oppose = stats_points[-1]['sentiment_counts']['oppose'] if stats_points else 0
            

            
            # 檢查數據一致性
            errors = []
            if total_in_period != final_cumulative:
                errors.append(f"總數不匹配: {total_in_period} vs {final_cumulative}")
            if total_positive_in_period != final_support:
                errors.append(f"支持數不匹配: {total_positive_in_period} vs {final_support}")
            if total_negative_in_period != final_oppose:
                errors.append(f"反對數不匹配: {total_negative_in_period} vs {final_oppose}")
            
            if errors:
                logger.error(f"❌ {days}天累積統計有錯誤:")
                for error in errors:
                    logger.error(f"   {error}")
            else:
                logger.info(f"✅ {days}天累積統計完全正確")
            
            # 檢查累積是否遞增（新邏輯下應該是遞增的）
            for i in range(1, len(stats_points)):
                if stats_points[i]['cumulative_count'] < stats_points[i-1]['cumulative_count']:
                    logger.warning(f"⚠️ 累積統計在第{i+1}個點 {stats_points[i]['date']} 異常減少: {stats_points[i]['cumulative_count']} < {stats_points[i-1]['cumulative_count']} (應該是遞增)")
            
            # 檢查第一個和最後一個統計點
            if len(stats_points) > 1:
                first_point = stats_points[0]
                last_point = stats_points[-1]


                
                # 新的累積邏輯下，第一個點應該比最後一個點的數據少
                if first_point['cumulative_count'] >= last_point['cumulative_count']:
                    logger.warning(f"⚠️ 注意: 第一個統計點的累積數量應該比最後一個少，但實際: {first_point['cumulative_count']} vs {last_point['cumulative_count']}")
                else:
                    logger.info(f"✅ 累積邏輯正確: 第一個點 ({first_point['cumulative_count']}) < 最後一個點 ({last_point['cumulative_count']})")
            
            # 根據天數決定間隔描述
            if days == 365:
                interval_desc = "動態間隔"
            elif days == 180:
                interval_desc = "動態間隔"
            elif days == 90:
                interval_desc = "動態間隔"
            elif days == 30:
                interval_desc = "動態間隔"
            else:
                interval_desc = "1"
            
            return {
                'description': f'最近{days}天 (累積，每{interval_desc}天一個統計點)',
                'stats_points': stats_points,
                'total_points': len(stats_points),
                'total_comments': final_cumulative
            }
            
        except Exception as e:
            logger.error(f"❌ 生成 {days} 天累計統計失敗: {e}")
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
        try:
            logger.info(f"🔄 開始更新立委 {legislator_name} 的統計數據")
            
            # 生成時間序列統計
            time_series_stats = self.analyze_legislator_time_series(legislator_name)
            if not time_series_stats:
                logger.warning(f"⚠️ 立委 {legislator_name} 沒有時間序列數據")
                return False
            
            # 計算總體統計
            total_stats = self._calculate_total_stats(legislator_name)
            
            # 更新 legislators 集合
            update_result = self.db.legislators.update_one(
                {"name": legislator_name},
                {
                    "$set": {
                        "time_series_stats": time_series_stats,
                        "total_stats": total_stats,
                        "last_updated": datetime.utcnow()
                    }
                }
            )
            
            if update_result.modified_count > 0:
                logger.info(f"✅ 立委 {legislator_name} 統計數據更新成功")
                return True
            else:
                logger.warning(f"⚠️ 立委 {legislator_name} 統計數據沒有變化")
                return False
                
        except Exception as e:
            logger.error(f"❌ 更新立委 {legislator_name} 統計數據失敗: {e}")
            return False
    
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
                {"$match": {"name": legislator_name}},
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
            logger.info("�� MongoDB 連接已關閉")

