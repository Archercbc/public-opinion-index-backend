#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
YouTube代理系統定時更新腳本 - 整合版
使用整合版代理系統進行定時更新和維護
"""

import os
import sys
import time
import schedule
import logging
from datetime import datetime

# 添加路徑
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('proxy_update_schedule.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

def update_proxy_pool():
    """更新代理池"""
    try:
        from proxy_system_yt import get_proxy_system
        
        proxy_system = get_proxy_system()
        logger.info("🔄 開始定時更新代理池...")
        
        success = proxy_system.update_proxy_pool()
        if success:
            stats = proxy_system.get_proxy_stats()
            logger.info(f"✅ 代理池更新成功: {stats}")
        else:
            logger.warning("⚠️ 代理池更新失敗")
            
    except Exception as e:
        logger.error(f"❌ 更新代理池時出錯: {e}")

def health_check_proxies():
    """健康檢查代理"""
    try:
        from proxy_system_yt import get_proxy_system
        
        proxy_system = get_proxy_system()
        logger.info("🏥 開始定時健康檢查...")
        
        proxy_system.health_check_all()
        stats = proxy_system.get_proxy_stats()
        logger.info(f"✅ 健康檢查完成: {stats}")
        
    except Exception as e:
        logger.error(f"❌ 健康檢查時出錯: {e}")

def show_proxy_stats():
    """顯示代理統計信息"""
    try:
        from proxy_system_yt import get_proxy_system
        
        proxy_system = get_proxy_system()
        stats = proxy_system.get_proxy_stats()
        
        logger.info("📊 代理池統計信息:")
        logger.info(f"   總代理數: {stats['total']}")
        logger.info(f"   健康代理: {stats['healthy']}")
        logger.info(f"   不健康代理: {stats['unhealthy']}")
        logger.info(f"   未知狀態: {stats['unknown']}")
        logger.info(f"   平均響應時間: {stats['avg_response_time']}s")
        logger.info(f"   最後更新: {stats['last_update']}")
        
    except Exception as e:
        logger.error(f"❌ 獲取統計信息時出錯: {e}")

def main():
    """主函數"""
    logger.info("🚀 YouTube代理系統定時更新服務啟動")
    
    # 設置定時任務
    schedule.every(1).hours.do(update_proxy_pool)      # 每小時更新代理池
    schedule.every(30).minutes.do(health_check_proxies) # 每30分鐘健康檢查
    schedule.every(10).minutes.do(show_proxy_stats)     # 每10分鐘顯示統計
    
    # 立即執行一次
    logger.info("🔄 立即執行初始更新...")
    update_proxy_pool()
    health_check_proxies()
    show_proxy_stats()
    
    logger.info("⏰ 定時任務已設置:")
    logger.info("   - 每小時更新代理池")
    logger.info("   - 每30分鐘健康檢查")
    logger.info("   - 每10分鐘顯示統計")
    
    # 主循環
    try:
        while True:
            schedule.run_pending()
            time.sleep(60)  # 每分鐘檢查一次
            
    except KeyboardInterrupt:
        logger.info("⏹️ 收到停止信號，正在關閉服務...")
        
        try:
            from proxy_system_yt import get_proxy_system
            proxy_system = get_proxy_system()
            proxy_system.stop_auto_update()
        except:
            pass
        
        logger.info("✅ 服務已關閉")
    except Exception as e:
        logger.error(f"❌ 服務運行時出錯: {e}")

if __name__ == "__main__":
    main()
