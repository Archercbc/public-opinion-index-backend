#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
測試異步模式修復
"""

import os
import sys
import logging

# 添加當前目錄到路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('test_async_fix.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)

logger = logging.getLogger(__name__)

def test_async_mode():
    """測試異步模式"""
    try:
        from main import IntelligentSocialMediaAnalyzer
        
        logger.info("🚀 開始測試異步模式修復...")
        
        # 創建分析器實例
        analyzer = IntelligentSocialMediaAnalyzer(".")
        
        # 添加測試批次
        batch_id = analyzer.add_batch(
            target_type="legislator",
            targets=["鄭麗文", "張亞中"],
            days=1,
            platforms=["youtube"]
        )
        
        logger.info(f"✅ 添加測試批次: {batch_id}")
        
        # 啟動異步處理
        analyzer.start_async_processing()
        
        # 等待完成（最多等待5分鐘）
        analyzer.wait_for_completion(timeout=300)
        
        # 打印最終狀態
        analyzer.print_batch_status()
        
        # 停止異步處理
        analyzer.stop_async_processing()
        
        logger.info("🎉 異步模式測試完成")
        return True
        
    except Exception as e:
        logger.error(f"❌ 異步模式測試失敗: {e}")
        import traceback
        logger.error(f"詳細錯誤: {traceback.format_exc()}")
        return False

if __name__ == "__main__":
    success = test_async_mode()
    if success:
        print("✅ 測試成功")
        sys.exit(0)
    else:
        print("❌ 測試失敗")
        sys.exit(1)
