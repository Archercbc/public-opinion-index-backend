#!/usr/bin/env python3
"""
測試修復後的累積統計邏輯
"""
import os
import sys
import logging

# 添加項目根目錄到 Python 路徑
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, project_root)

from time_series_analyzer import TimeSeriesAnalyzer

# 配置日誌
logging.basicConfig(level=logging.INFO, format='%(message)s')
logger = logging.getLogger(__name__)

def test_fixed_cumulative():
    """測試修復後的累積統計邏輯"""
    try:
        logger.info("🔧 開始測試修復後的累積統計邏輯...")
        
        # 初始化分析器
        analyzer = TimeSeriesAnalyzer(os.path.dirname(__file__))
        
        # 測試一個立委的數據
        test_legislator = "徐巧芯"
        logger.info(f"📊 測試立委: {test_legislator}")
        
        # 分析時間序列數據
        result = analyzer.analyze_legislator_time_series(test_legislator)
        
        if result:
            logger.info("✅ 累積統計分析完成")
            
            # 檢查7天累積統計
            cumulative_7 = result.get('recent_7_days_cumulative', {})
            stats_points_7 = cumulative_7.get('stats_points', [])
            
            if len(stats_points_7) > 1:
                first_point_7 = stats_points_7[0]
                last_point_7 = stats_points_7[-1]
                
                logger.info("📊 7天累積統計檢查:")
                logger.info(f"   第一個點 {first_point_7['date']}: 累積={first_point_7['cumulative_count']}")
                logger.info(f"   最後一個點 {last_point_7['date']}: 累積={last_point_7['cumulative_count']}")
                
                if first_point_7['cumulative_count'] < last_point_7['cumulative_count']:
                    logger.info("✅ 累積邏輯正確: 第一個點 < 最後一個點 (遞增趨勢)")
                else:
                    logger.warning("⚠️ 累積邏輯可能有問題")
                    
                # 檢查中間點
                if len(stats_points_7) > 3:
                    middle_point_7 = stats_points_7[len(stats_points_7) // 2]
                    logger.info(f"   中間點 {middle_point_7['date']}: 累積={middle_point_7['cumulative_count']}")
                    
                    # 檢查是否遞增
                    if (first_point_7['cumulative_count'] <= middle_point_7['cumulative_count'] <= last_point_7['cumulative_count']):
                        logger.info("✅ 累積趨勢正確: 遞增趨勢")
                    else:
                        logger.warning("⚠️ 累積趨勢有問題")
            
            # 檢查30天累積統計
            cumulative_30 = result.get('recent_30_days_cumulative', {})
            stats_points_30 = cumulative_30.get('stats_points', [])
            
            if len(stats_points_30) > 1:
                first_point_30 = stats_points_30[0]
                last_point_30 = stats_points_30[-1]
                
                logger.info("📊 30天累積統計檢查:")
                logger.info(f"   第一個點 {first_point_30['date']}: 累積={first_point_30['cumulative_count']}")
                logger.info(f"   最後一個點 {last_point_30['date']}: 累積={last_point_30['cumulative_count']}")
                
                if first_point_30['cumulative_count'] < last_point_30['cumulative_count']:
                    logger.info("✅ 累積邏輯正確: 第一個點 < 最後一個點 (遞增趨勢)")
                else:
                    logger.warning("⚠️ 累積邏輯可能有問題")
            
            # 檢查365天累積統計
            cumulative_365 = result.get('recent_365_days_cumulative', {})
            stats_points_365 = cumulative_365.get('stats_points', [])
            
            if len(stats_points_365) > 1:
                first_point_365 = stats_points_365[0]
                last_point_365 = stats_points_365[-1]
                
                logger.info("📊 365天累積統計檢查:")
                logger.info(f"   第一個點 {first_point_365['date']}: 累積={first_point_365['cumulative_count']}")
                logger.info(f"   最後一個點 {last_point_365['date']}: 累積={last_point_365['cumulative_count']}")
                
                if first_point_365['cumulative_count'] < last_point_365['cumulative_count']:
                    logger.info("✅ 累積邏輯正確: 第一個點 < 最後一個點 (遞增趨勢)")
                else:
                    logger.warning("⚠️ 累積邏輯可能有問題")
                    
                # 檢查中間點
                if len(stats_points_365) > 3:
                    middle_point_365 = stats_points_365[len(stats_points_365) // 2]
                    logger.info(f"   中間點 {middle_point_365['date']}: 累積={middle_point_365['cumulative_count']}")
                    
                    # 檢查是否遞增
                    if (first_point_365['cumulative_count'] <= middle_point_365['cumulative_count'] <= last_point_365['cumulative_count']):
                        logger.info("✅ 累積趨勢正確: 遞增趨勢")
                    else:
                        logger.warning("⚠️ 累積趨勢有問題")
        
        else:
            logger.error("❌ 無法獲取分析結果")
            
    except Exception as e:
        logger.error(f"❌ 測試失敗: {e}")
        import traceback
        logger.error(f"詳細錯誤: {traceback.format_exc()}")

if __name__ == "__main__":
    test_fixed_cumulative()
