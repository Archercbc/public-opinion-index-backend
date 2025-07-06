#!/usr/bin/env python3
"""
立委聲量動態時間統計模組
支援智能時間篩選和累積統計
"""

import os
import json
import logging
from datetime import datetime, timedelta
from collections import defaultdict
from typing import Dict, List, Tuple, Optional
import math

class LegislatorStatsCalculator:
    """立委聲量統計計算器"""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        
    def calculate_dynamic_time_points(self, end_date: datetime, period_type: str) -> List[datetime]:
        """
        計算動態時間點
        
        Args:
            end_date: 結束日期
            period_type: 時間週期類型 ('1y', '6m', '3m', '1m', '2w', '1w')
            
        Returns:
            時間點列表
        """
        time_points = []
        
        if period_type == '1y':  # 一年
            # 計算起始日期
            start_date = end_date - timedelta(days=365)
            
            # 1-4月：一個月一個點 (4個點)
            for month in range(4):
                point_date = start_date + timedelta(days=30 * month)
                time_points.append(point_date)
            
            # 4-7月：一個月兩個點 (6個點)
            for month in range(3):
                base_date = start_date + timedelta(days=30 * (3 + month))
                time_points.append(base_date)
                time_points.append(base_date + timedelta(days=15))
            
            # 7-10月：一個月三個點 (9個點)
            for month in range(3):
                base_date = start_date + timedelta(days=30 * (6 + month))
                time_points.append(base_date)
                time_points.append(base_date + timedelta(days=10))
                time_points.append(base_date + timedelta(days=20))
            
            # 10-11月：一個月四個點 (8個點)
            for month in range(2):
                base_date = start_date + timedelta(days=30 * (9 + month))
                for week in range(4):
                    time_points.append(base_date + timedelta(days=7 * week))
            
            # 12月：漸進式密度
            dec_start = start_date + timedelta(days=30 * 11)
            
            # 1-15號：3天一點 (5個點)
            for i in range(5):
                time_points.append(dec_start + timedelta(days=3 * i))
            
            # 15-24號：2天一點 (5個點)
            for i in range(5):
                time_points.append(dec_start + timedelta(days=15 + 2 * i))
            
            # 24-31號：1天一點 (7個點)
            for i in range(7):
                time_points.append(dec_start + timedelta(days=24 + i))
                
        elif period_type == '6m':  # 六個月
            start_date = end_date - timedelta(days=180)
            
            # 前3個月：一週一個點
            for week in range(12):
                time_points.append(start_date + timedelta(days=7 * week))
            
            # 後3個月：3天一個點
            for day in range(0, 90, 3):
                time_points.append(start_date + timedelta(days=84 + day))
                
        elif period_type == '3m':  # 三個月
            start_date = end_date - timedelta(days=90)
            
            # 前2個月：5天一個點
            for day in range(0, 60, 5):
                time_points.append(start_date + timedelta(days=day))
            
            # 最後1個月：2天一個點
            for day in range(0, 30, 2):
                time_points.append(start_date + timedelta(days=60 + day))
                
        elif period_type == '1m':  # 一個月
            start_date = end_date - timedelta(days=30)
            
            # 前20天：2天一個點
            for day in range(0, 20, 2):
                time_points.append(start_date + timedelta(days=day))
            
            # 後10天：1天一個點
            for day in range(10):
                time_points.append(start_date + timedelta(days=20 + day))
                
        elif period_type == '2w':  # 兩週
            start_date = end_date - timedelta(days=14)
            
            # 每天一個點
            for day in range(14):
                time_points.append(start_date + timedelta(days=day))
                
        elif period_type == '1w':  # 一週
            start_date = end_date - timedelta(days=7)
            
            # 每12小時一個點
            for hour in range(0, 168, 12):  # 7天 = 168小時
                time_points.append(start_date + timedelta(hours=hour))
        
        # 確保時間點排序並去重
        time_points = sorted(list(set(time_points)))
        
        # 添加結束時間點
        if not time_points or time_points[-1] < end_date:
            time_points.append(end_date)
            
        return time_points
    
    def calculate_cumulative_stats(self, comments_data: List[Dict], time_points: List[datetime]) -> List[Dict]:
        """
        計算累積統計數據
        
        Args:
            comments_data: 留言數據
            time_points: 時間點列表
            
        Returns:
            累積統計結果
        """
        stats_result = []
        
        # 按時間排序留言
        sorted_comments = []
        for comment in comments_data:
            comment_date = None
            
            # 嘗試解析各種日期格式
            for date_field in ['timestamp', 'date', '日期']:
                if date_field in comment:
                    try:
                        if isinstance(comment[date_field], (int, float)):
                            comment_date = datetime.fromtimestamp(comment[date_field])
                        elif isinstance(comment[date_field], str):
                            # 嘗試解析各種字符串格式
                            for fmt in ['%Y-%m-%d %H:%M:%S', '%Y/%m/%d %H:%M', '%Y-%m-%d']:
                                try:
                                    comment_date = datetime.strptime(comment[date_field], fmt)
                                    break
                                except:
                                    continue
                        break
                    except:
                        continue
            
            if comment_date:
                sorted_comments.append((comment_date, comment))
        
        # 按日期排序
        sorted_comments.sort(key=lambda x: x[0])
        
        # 計算每個時間點的累積數據
        comment_index = 0
        total_comments = 0
        total_users = set()
        platform_stats = defaultdict(int)
        sentiment_stats = defaultdict(int)
        
        for i, time_point in enumerate(time_points):
            # 累積到當前時間點的所有留言
            while comment_index < len(sorted_comments) and sorted_comments[comment_index][0] <= time_point:
                comment_date, comment = sorted_comments[comment_index]
                total_comments += 1
                
                # 用戶統計
                if '用戶' in comment:
                    total_users.add(comment['用戶'])
                elif 'user' in comment:
                    total_users.add(comment['user'])
                
                # 平台統計
                platform = 'unknown'
                if 'ptt_post_id' in comment:
                    platform = 'ptt'
                elif 'youtube_video_id' in comment:
                    platform = 'youtube'
                elif 'thread_id' in comment:
                    platform = 'threads'
                elif 'facebook_post_id' in comment:
                    platform = 'facebook'
                platform_stats[platform] += 1
                
                # 情感統計
                if 'sentiment_label' in comment:
                    sentiment_stats[comment['sentiment_label']] += 1
                elif '情感標籤' in comment:
                    sentiment_stats[comment['情感標籤']] += 1
                
                comment_index += 1
            
            # 記錄當前時間點的累積統計
            stats_result.append({
                'date': time_point.isoformat(),
                'timestamp': time_point.timestamp(),
                'cumulative_comments': total_comments,
                'cumulative_users': len(total_users),
                'platform_breakdown': dict(platform_stats),
                'sentiment_breakdown': dict(sentiment_stats),
                'point_index': i,
                'period_progress': (i + 1) / len(time_points)
            })
        
        return stats_result
    
    def generate_legislator_stats(self, legislator_name: str, all_comments: List[Dict], 
                                update_date: datetime = None) -> Dict:
        """
        生成單個立委的完整統計數據
        
        Args:
            legislator_name: 立委姓名
            all_comments: 所有留言數據
            update_date: 更新日期（預設為當前時間）
            
        Returns:
            完整的統計數據
        """
        if update_date is None:
            update_date = datetime.now()
        
        stats = {
            'legislator_name': legislator_name,
            'last_updated': update_date.isoformat(),
            'total_comments': len(all_comments),
            'total_users': len(set(c.get('用戶', c.get('user', '')) for c in all_comments if c.get('用戶', c.get('user', '')))),
            'date_range': {
                'start': None,
                'end': None
            },
            'time_periods': {}
        }
        
        # 計算日期範圍
        if all_comments:
            dates = []
            for comment in all_comments:
                for date_field in ['timestamp', 'date', '日期']:
                    if date_field in comment:
                        try:
                            if isinstance(comment[date_field], (int, float)):
                                dates.append(datetime.fromtimestamp(comment[date_field]))
                            elif isinstance(comment[date_field], str):
                                for fmt in ['%Y-%m-%d %H:%M:%S', '%Y/%m/%d %H:%M', '%Y-%m-%d']:
                                    try:
                                        dates.append(datetime.strptime(comment[date_field], fmt))
                                        break
                                    except:
                                        continue
                            break
                        except:
                            continue
            
            if dates:
                stats['date_range']['start'] = min(dates).isoformat()
                stats['date_range']['end'] = max(dates).isoformat()
        
        # 為每個時間週期生成統計
        periods = ['1y', '6m', '3m', '1m', '2w', '1w']
        
        for period in periods:
            try:
                time_points = self.calculate_dynamic_time_points(update_date, period)
                period_stats = self.calculate_cumulative_stats(all_comments, time_points)
                
                stats['time_periods'][period] = {
                    'period_name': self._get_period_name(period),
                    'total_points': len(time_points),
                    'data_points': period_stats,
                    'summary': {
                        'final_comments': period_stats[-1]['cumulative_comments'] if period_stats else 0,
                        'final_users': period_stats[-1]['cumulative_users'] if period_stats else 0,
                        'growth_rate': self._calculate_growth_rate(period_stats)
                    }
                }
            except Exception as e:
                self.logger.error(f"計算 {period} 週期統計時出錯: {e}")
                stats['time_periods'][period] = {
                    'error': str(e),
                    'data_points': []
                }
        
        return stats
    
    def _get_period_name(self, period: str) -> str:
        """獲取週期中文名稱"""
        names = {
            '1y': '一年',
            '6m': '六個月',
            '3m': '三個月',
            '1m': '一個月',
            '2w': '兩週',
            '1w': '一週'
        }
        return names.get(period, period)
    
    def _calculate_growth_rate(self, period_stats: List[Dict]) -> float:
        """計算成長率"""
        if len(period_stats) < 2:
            return 0.0
        
        start_comments = period_stats[0]['cumulative_comments']
        end_comments = period_stats[-1]['cumulative_comments']
        
        if start_comments == 0:
            return 100.0 if end_comments > 0 else 0.0
        
        growth_rate = ((end_comments - start_comments) / start_comments) * 100
        return round(growth_rate, 2)

class LegislatorStatsUpdater:
    """立委統計數據更新器"""
    
    def __init__(self, database):
        """
        初始化統計更新器
        
        Args:
            database: MongoDB 資料庫實例（不是client）
        """
        self.db = database
        self.legislators_collection = self.db.legislators
        self.crawler_data_collection = self.db.crawler_data
        self.calculator = LegislatorStatsCalculator()
        self.logger = logging.getLogger(__name__)
    
    def update_legislator_stats(self, legislator_name: str, force_recalculate: bool = False) -> bool:
        """
        更新單個立委的統計數據
        
        Args:
            legislator_name: 立委姓名
            force_recalculate: 是否強制重新計算
            
        Returns:
            是否更新成功
        """
        try:
            self.logger.info(f"🔄 更新立委統計: {legislator_name}")
            
            # 獲取立委的所有留言數據
            crawler_data = list(self.crawler_data_collection.find({
                'legislator_name': legislator_name
            }))
            
            if not crawler_data:
                self.logger.warning(f"⚠️  沒有找到 {legislator_name} 的留言數據")
                return False
            
            # 檢查是否需要更新
            existing_stats = self.legislators_collection.find_one({
                'legislator_name': legislator_name
            })
            
            # 計算最新的留言時間
            latest_comment_time = datetime.min
            for user_data in crawler_data:
                if 'latest_comment_time' in user_data:
                    try:
                        if isinstance(user_data['latest_comment_time'], str):
                            comment_time = datetime.fromisoformat(user_data['latest_comment_time'])
                        else:
                            comment_time = user_data['latest_comment_time']
                        latest_comment_time = max(latest_comment_time, comment_time)
                    except:
                        continue
            
            # 檢查是否需要更新
            if not force_recalculate and existing_stats:
                last_updated = datetime.fromisoformat(existing_stats['last_updated'])
                if latest_comment_time <= last_updated:
                    self.logger.info(f"✅ {legislator_name} 統計數據已是最新，跳過更新")
                    return True
            
            # 收集所有留言數據
            all_comments = []
            for user_data in crawler_data:
                if 'crawler_data' in user_data:
                    if isinstance(user_data['crawler_data'], list):
                        all_comments.extend(user_data['crawler_data'])
                    elif isinstance(user_data['crawler_data'], dict):
                        all_comments.append(user_data['crawler_data'])
            
            if not all_comments:
                self.logger.warning(f"⚠️  {legislator_name} 沒有可用的留言數據")
                return False
            
            # 生成統計數據
            stats = self.calculator.generate_legislator_stats(
                legislator_name, 
                all_comments,
                datetime.now()
            )
            
            # 更新到 MongoDB
            self.legislators_collection.update_one(
                {'legislator_name': legislator_name},
                {'$set': stats},
                upsert=True
            )
            
            self.logger.info(f"✅ {legislator_name} 統計更新完成")
            self.logger.info(f"   總留言數: {stats['total_comments']}")
            self.logger.info(f"   總用戶數: {stats['total_users']}")
            
            return True
            
        except Exception as e:
            self.logger.error(f"❌ 更新 {legislator_name} 統計時出錯: {e}")
            return False
    
    def update_all_legislators_stats(self, force_recalculate: bool = False) -> Dict[str, bool]:
        """
        更新所有立委的統計數據
        
        Args:
            force_recalculate: 是否強制重新計算所有數據
            
        Returns:
            各立委的更新結果
        """
        results = {}
        
        # 獲取所有有數據的立委
        legislators = self.crawler_data_collection.distinct('legislator_name')
        
        self.logger.info(f"🚀 開始更新 {len(legislators)} 位立委的統計數據")
        
        for legislator in legislators:
            if legislator:  # 確保不是空值
                results[legislator] = self.update_legislator_stats(
                    legislator, 
                    force_recalculate
                )
        
        successful = sum(1 for success in results.values() if success)
        self.logger.info(f"✅ 統計更新完成: {successful}/{len(legislators)} 成功")
        
        return results
    
    def get_legislator_stats(self, legislator_name: str, period: str = '1m') -> Optional[Dict]:
        """
        獲取立委的統計數據
        
        Args:
            legislator_name: 立委姓名
            period: 時間週期 ('1y', '6m', '3m', '1m', '2w', '1w')
            
        Returns:
            統計數據
        """
        stats = self.legislators_collection.find_one({
            'legislator_name': legislator_name
        })
        
        if not stats:
            return None
        
        if period in stats.get('time_periods', {}):
            return stats['time_periods'][period]
        else:
            return None
    
    def get_all_legislators_summary(self) -> List[Dict]:
        """
        獲取所有立委的統計摘要
        
        Returns:
            所有立委的摘要數據
        """
        pipeline = [
            {
                '$project': {
                    'legislator_name': 1,
                    'last_updated': 1,
                    'total_comments': 1,
                    'total_users': 1,
                    'date_range': 1,
                    # 提取一個月期間的摘要數據
                    'monthly_summary': '$time_periods.1m.summary'
                }
            },
            {
                '$sort': {'total_comments': -1}
            }
        ]
        
        return list(self.legislators_collection.aggregate(pipeline))

def test_stats_calculator():
    """測試統計計算器"""
    calculator = LegislatorStatsCalculator()
    
    # 測試時間點計算
    end_date = datetime.now()
    periods = ['1y', '6m', '3m', '1m', '2w', '1w']
    
    for period in periods:
        time_points = calculator.calculate_dynamic_time_points(end_date, period)
        print(f"\n{period} 期間:")
        print(f"  時間點數量: {len(time_points)}")
        print(f"  開始時間: {time_points[0].strftime('%Y-%m-%d %H:%M')}")
        print(f"  結束時間: {time_points[-1].strftime('%Y-%m-%d %H:%M')}")
        
        # 顯示前5個和後5個時間點
        print("  前5個時間點:")
        for i, tp in enumerate(time_points[:5]):
            print(f"    {i+1}. {tp.strftime('%Y-%m-%d %H:%M')}")
        
        if len(time_points) > 10:
            print("  後5個時間點:")
            for i, tp in enumerate(time_points[-5:]):
                print(f"    {len(time_points)-4+i}. {tp.strftime('%Y-%m-%d %H:%M')}")

if __name__ == "__main__":
    test_stats_calculator()
