#!/usr/bin/env python3
"""
立委統計數據 API 查詢接口
供前端調用的統計數據服務
"""

import os
import sys
from datetime import datetime
from typing import Dict, List, Optional
from pymongo import MongoClient

# 添加路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)

from legislator_stats import LegislatorStatsUpdater

class LegislatorStatsAPI:
    """立委統計數據 API"""
    
    def __init__(self, mongodb_uri=None, database_name=None):
        self.mongodb_uri = mongodb_uri or "mongodb://localhost:27017/"
        self.database_name = database_name or "legislator_recall"
        
        try:
            self.client = MongoClient(self.mongodb_uri)
            self.db = self.client[self.database_name]
            self.legislators_collection = self.db.legislators
            self.stats_updater = LegislatorStatsUpdater(self.client)
            print("✅ 統計API連接成功")
        except Exception as e:
            print(f"❌ 統計API連接失敗: {e}")
            self.client = None
            self.db = None
            self.legislators_collection = None
            self.stats_updater = None
    
    def get_legislator_chart_data(self, legislator_name: str, period: str = '1m') -> Optional[Dict]:
        """
        獲取立委的圖表數據（前端直接使用）
        
        Args:
            legislator_name: 立委姓名
            period: 時間週期 ('1y', '6m', '3m', '1m', '2w', '1w')
            
        Returns:
            前端圖表所需的數據格式
        """
        if not self.legislators_collection:
            return None
        
        try:
            stats = self.legislators_collection.find_one({
                'legislator_name': legislator_name
            })
            
            if not stats or 'time_periods' not in stats:
                return None
            
            period_data = stats['time_periods'].get(period)
            if not period_data:
                return None
            
            # 轉換為前端圖表格式
            chart_data = {
                'legislator_name': legislator_name,
                'period': period,
                'period_name': period_data.get('period_name', period),
                'last_updated': stats.get('last_updated'),
                'summary': period_data.get('summary', {}),
                'chart_points': []
            }
            
            # 轉換數據點格式
            for point in period_data.get('data_points', []):
                chart_point = {
                    'date': point['date'],
                    'timestamp': point['timestamp'],
                    'comments': point['cumulative_comments'],
                    'users': point['cumulative_users'],
                    'platforms': point.get('platform_breakdown', {}),
                    'sentiments': point.get('sentiment_breakdown', {}),
                    'progress': point.get('period_progress', 0)
                }
                chart_data['chart_points'].append(chart_point)
            
            return chart_data
            
        except Exception as e:
            print(f"❌ 獲取 {legislator_name} 圖表數據時出錯: {e}")
            return None
    
    def get_all_legislators_overview(self) -> List[Dict]:
        """
        獲取所有立委的概覽數據
        
        Returns:
            所有立委的摘要列表
        """
        if not self.legislators_collection:
            return []
        
        try:
            pipeline = [
                {
                    '$project': {
                        'legislator_name': 1,
                        'last_updated': 1,
                        'total_comments': 1,
                        'total_users': 1,
                        'date_range': 1,
                        # 提取一個月期間的成長率
                        'monthly_growth': '$time_periods.1m.summary.growth_rate',
                        'monthly_comments': '$time_periods.1m.summary.final_comments',
                        'monthly_users': '$time_periods.1m.summary.final_users'
                    }
                },
                {
                    '$sort': {'total_comments': -1}
                }
            ]
            
            return list(self.legislators_collection.aggregate(pipeline))
            
        except Exception as e:
            print(f"❌ 獲取立委概覽時出錯: {e}")
            return []
    
    def get_period_comparison(self, legislator_name: str) -> Optional[Dict]:
        """
        獲取立委在不同時間週期的比較數據
        
        Args:
            legislator_name: 立委姓名
            
        Returns:
            各時間週期的比較數據
        """
        if not self.legislators_collection:
            return None
        
        try:
            stats = self.legislators_collection.find_one({
                'legislator_name': legislator_name
            })
            
            if not stats or 'time_periods' not in stats:
                return None
            
            comparison = {
                'legislator_name': legislator_name,
                'last_updated': stats.get('last_updated'),
                'periods': {}
            }
            
            # 提取各週期的摘要數據
            for period, data in stats['time_periods'].items():
                if 'summary' in data:
                    comparison['periods'][period] = {
                        'period_name': data.get('period_name', period),
                        'final_comments': data['summary'].get('final_comments', 0),
                        'final_users': data['summary'].get('final_users', 0),
                        'growth_rate': data['summary'].get('growth_rate', 0),
                        'total_points': data.get('total_points', 0)
                    }
            
            return comparison
            
        except Exception as e:
            print(f"❌ 獲取 {legislator_name} 週期比較時出錯: {e}")
            return None
    
    def get_platform_breakdown(self, legislator_name: str, period: str = '1m') -> Optional[Dict]:
        """
        獲取立委在各平台的數據分布
        
        Args:
            legislator_name: 立委姓名
            period: 時間週期
            
        Returns:
            平台分布數據
        """
        chart_data = self.get_legislator_chart_data(legislator_name, period)
        if not chart_data or not chart_data['chart_points']:
            return None
        
        # 獲取最新的平台分布
        latest_point = chart_data['chart_points'][-1]
        platforms = latest_point.get('platforms', {})
        
        platform_breakdown = {
            'legislator_name': legislator_name,
            'period': period,
            'total_comments': latest_point['comments'],
            'platforms': []
        }
        
        # 計算平台比例
        total_comments = sum(platforms.values())
        for platform, count in platforms.items():
            percentage = (count / total_comments * 100) if total_comments > 0 else 0
            platform_breakdown['platforms'].append({
                'name': platform,
                'count': count,
                'percentage': round(percentage, 1)
            })
        
        # 按數量排序
        platform_breakdown['platforms'].sort(key=lambda x: x['count'], reverse=True)
        
        return platform_breakdown
    
    def get_sentiment_breakdown(self, legislator_name: str, period: str = '1m') -> Optional[Dict]:
        """
        獲取立委的情感分析分布
        
        Args:
            legislator_name: 立委姓名
            period: 時間週期
            
        Returns:
            情感分布數據
        """
        chart_data = self.get_legislator_chart_data(legislator_name, period)
        if not chart_data or not chart_data['chart_points']:
            return None
        
        # 獲取最新的情感分布
        latest_point = chart_data['chart_points'][-1]
        sentiments = latest_point.get('sentiments', {})
        
        sentiment_breakdown = {
            'legislator_name': legislator_name,
            'period': period,
            'total_comments': latest_point['comments'],
            'sentiments': []
        }
        
        # 情感標籤中文映射
        sentiment_labels = {
            'positive': '正面',
            'negative': '負面',
            'neutral': '中性',
            'unknown': '未知'
        }
        
        # 計算情感比例
        total_comments = sum(sentiments.values())
        for sentiment, count in sentiments.items():
            percentage = (count / total_comments * 100) if total_comments > 0 else 0
            sentiment_breakdown['sentiments'].append({
                'name': sentiment_labels.get(sentiment, sentiment),
                'value': sentiment,
                'count': count,
                'percentage': round(percentage, 1)
            })
        
        # 按數量排序
        sentiment_breakdown['sentiments'].sort(key=lambda x: x['count'], reverse=True)
        
        return sentiment_breakdown
    
    def refresh_legislator_stats(self, legislator_name: str) -> bool:
        """
        刷新立委統計數據
        
        Args:
            legislator_name: 立委姓名
            
        Returns:
            是否成功刷新
        """
        if not self.stats_updater:
            return False
        
        return self.stats_updater.update_legislator_stats(legislator_name, force_recalculate=True)
    
    def get_stats_last_updated(self, legislator_name: str) -> Optional[str]:
        """
        獲取統計數據最後更新時間
        
        Args:
            legislator_name: 立委姓名
            
        Returns:
            最後更新時間（ISO格式）
        """
        if not self.legislators_collection:
            return None
        
        try:
            stats = self.legislators_collection.find_one(
                {'legislator_name': legislator_name},
                {'last_updated': 1}
            )
            
            return stats.get('last_updated') if stats else None
            
        except Exception as e:
            print(f"❌ 獲取更新時間時出錯: {e}")
            return None

def test_api():
    """測試 API 功能"""
    api = LegislatorStatsAPI()
    
    # 測試獲取立委列表
    legislators = api.get_all_legislators_overview()
    print(f"找到 {len(legislators)} 位立委")
    
    if legislators:
        # 測試第一位立委的數據
        first_legislator = legislators[0]['legislator_name']
        print(f"\n測試立委: {first_legislator}")
        
        # 測試各種查詢
        chart_data = api.get_legislator_chart_data(first_legislator, '1m')
        if chart_data:
            print(f"圖表數據點數: {len(chart_data['chart_points'])}")
        
        platform_data = api.get_platform_breakdown(first_legislator)
        if platform_data:
            print(f"平台數量: {len(platform_data['platforms'])}")
        
        comparison = api.get_period_comparison(first_legislator)
        if comparison:
            print(f"週期比較: {list(comparison['periods'].keys())}")

if __name__ == "__main__":
    test_api()
