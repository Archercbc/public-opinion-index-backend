#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
測試分析功能
"""

from user_statistics_analyzer import UserStatisticsAnalyzer

def test_analysis():
    """測試分析功能"""
    print("=== 測試分析功能 ===")
    
    analyzer = UserStatisticsAnalyzer()
    
    try:
        analyzer._connect_mongodb()
        print("✅ MongoDB連接成功")
    except Exception as e:
        print(f"❌ MongoDB連接失敗: {e}")
        return
    
    # 測試普發10000事件
    print("🔄 測試普發10000事件...")
    analyzer._analyze_mongodb_data('普發10000')
    
    print("普發10000平台統計:")
    for platform, stats in analyzer.platform_stats.items():
        print(f"  {platform}: {len(stats)} 位用戶")
    
    # 測試丁學忠立委
    print("\n🔄 測試丁學忠立委...")
    analyzer.platform_stats = {'youtube': {}, 'ptt': {}, 'threads': {}}
    analyzer._analyze_mongodb_data('丁學忠')
    
    print("丁學忠平台統計:")
    for platform, stats in analyzer.platform_stats.items():
        print(f"  {platform}: {len(stats)} 位用戶")
    
    analyzer.close_mongodb()
    print("\n✅ 測試完成！")

if __name__ == "__main__":
    test_analysis()
