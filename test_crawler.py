#!/usr/bin/env python3
"""
測試優化後的爬蟲系統
建議先用少量立委和短時間測試，確認系統穩定後再執行完整爬取
"""

import os
import sys
import logging
import time
from datetime import datetime, timedelta

# 添加路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, current_dir)

from crawler.simple_crawler_manager import SimpleCrawlerManager

def setup_logging():
    """設置日誌系統"""
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler('test_crawler.log', encoding='utf-8')
        ]
    )
    return logging.getLogger(__name__)

def test_small_batch():
    """測試小批次爬蟲 - 建議首次使用"""
    logger = setup_logging()
    logger.info("🧪 開始小批次測試...")
    
    # 測試配置
    test_legislators = ['高虹安', '牛煦庭', '王鴻薇']  # 3個立委
    test_days = 7  # 7天
    test_platforms = ['youtube', 'ptt']
    
    logger.info(f"📋 測試配置:")
    logger.info(f"   立委: {test_legislators}")
    logger.info(f"   天數: {test_days}")
    logger.info(f"   平台: {test_platforms}")
    
    try:
        manager = SimpleCrawlerManager()
        
        start_time = time.time()
        result = manager.crawl_all_legislators(
            legislators=test_legislators,
            days=test_days,
            platforms=test_platforms
        )
        end_time = time.time()
        
        # 輸出結果
        logger.info(f"🎉 測試完成！")
        logger.info(f"⏱️ 執行時間: {end_time - start_time:.2f} 秒")
        logger.info(f"✅ 成功處理: {result.get('processed_legislators', 0)}/{result.get('total_legislators', 0)} 位立委")
        logger.info(f"❌ 失敗處理: {result.get('failed_legislators', 0)} 位立委")
        logger.info(f"📊 總記錄數: {result.get('total_records', 0)}")
        
        if result.get('errors'):
            logger.warning(f"⚠️ 發現錯誤: {result['errors']}")
        
        return result
        
    except Exception as e:
        logger.error(f"❌ 測試失敗: {e}")
        return None

def test_single_legislator():
    """測試單一立委爬蟲 - 最小測試"""
    logger = setup_logging()
    logger.info("🧪 開始單一立委測試...")
    
    # 測試配置
    test_legislators = ['高虹安']  # 1個立委
    test_days = 3  # 3天
    test_platforms = ['youtube']  # 只測試YouTube
    
    logger.info(f"📋 測試配置:")
    logger.info(f"   立委: {test_legislators}")
    logger.info(f"   天數: {test_days}")
    logger.info(f"   平台: {test_platforms}")
    
    try:
        manager = SimpleCrawlerManager()
        
        start_time = time.time()
        result = manager.crawl_all_legislators(
            legislators=test_legislators,
            days=test_days,
            platforms=test_platforms
        )
        end_time = time.time()
        
        # 輸出結果
        logger.info(f"🎉 測試完成！")
        logger.info(f"⏱️ 執行時間: {end_time - start_time:.2f} 秒")
        logger.info(f"✅ 成功處理: {result.get('processed_legislators', 0)}/{result.get('total_legislators', 0)} 位立委")
        logger.info(f"❌ 失敗處理: {result.get('failed_legislators', 0)} 位立委")
        logger.info(f"📊 總記錄數: {result.get('total_records', 0)}")
        
        if result.get('errors'):
            logger.warning(f"⚠️ 發現錯誤: {result['errors']}")
        
        return result
        
    except Exception as e:
        logger.error(f"❌ 測試失敗: {e}")
        return None

def test_process_only():
    """測試僅數據處理模式 - 跳過爬蟲"""
    logger = setup_logging()
    logger.info("🧪 開始數據處理測試...")
    
    # 測試配置
    test_legislators = ['高虹安', '牛煦庭']  # 2個立委（假設已有數據）
    
    logger.info(f"📋 測試配置:")
    logger.info(f"   立委: {test_legislators}")
    logger.info(f"   模式: 僅數據處理")
    
    try:
        manager = SimpleCrawlerManager()
        
        start_time = time.time()
        result = manager.crawl_all_legislators(
            legislators=test_legislators,
            days=0,  # 不影響處理
            platforms=['youtube', 'ptt'],
            process_only=True  # 跳過爬蟲階段
        )
        end_time = time.time()
        
        # 輸出結果
        logger.info(f"🎉 測試完成！")
        logger.info(f"⏱️ 執行時間: {end_time - start_time:.2f} 秒")
        logger.info(f"✅ 成功處理: {result.get('processed_legislators', 0)}/{result.get('total_legislators', 0)} 位立委")
        
        if result.get('errors'):
            logger.warning(f"⚠️ 發現錯誤: {result['errors']}")
        
        return result
        
    except Exception as e:
        logger.error(f"❌ 測試失敗: {e}")
        return None

def test_url_collection_only():
    """測試僅URL收集功能 - 診斷超時問題"""
    logger = setup_logging()
    logger.info("🧪 開始URL收集測試...")
    
    # 測試配置
    test_legislators = ['高虹安', '牛煦庭']  # 2個立委
    test_days = 7  # 7天
    test_platforms = ['youtube']  # 只測試YouTube
    
    logger.info(f"📋 測試配置:")
    logger.info(f"   立委: {test_legislators}")
    logger.info(f"   天數: {test_days}")
    logger.info(f"   平台: {test_platforms}")
    
    try:
        manager = SimpleCrawlerManager()
        
        start_time = time.time()
        # 只測試URL收集階段
        url_results = manager._parallel_url_collection(test_legislators, test_days, test_platforms)
        end_time = time.time()
        
        # 輸出結果
        logger.info(f"🎉 URL收集測試完成！")
        logger.info(f"⏱️ 執行時間: {end_time - start_time:.2f} 秒")
        logger.info(f"📊 收集結果: {len(url_results)} 個任務")
        
        for result in url_results:
            logger.info(f"   {result['legislator']}-{result['platform']}: {result['url_count']} 個URL")
        
        return url_results
        
    except Exception as e:
        logger.error(f"❌ URL收集測試失敗: {e}")
        return None

def main():
    """主函數"""
    print("🧪 爬蟲系統測試工具")
    print("=" * 50)
    print("選擇測試模式:")
    print("1. 單一立委測試 (最小測試，建議首次使用)")
    print("2. 小批次測試 (3個立委，7天)")
    print("3. 數據處理測試 (跳過爬蟲，僅處理現有數據)")
    print("4. URL收集測試 (僅測試URL收集功能)")
    print("5. 退出")
    
    while True:
        choice = input("\n請選擇 (1-5): ").strip()
        
        if choice == '1':
            print("\n🚀 開始單一立委測試...")
            result = test_single_legislator()
            break
        elif choice == '2':
            print("\n🚀 開始小批次測試...")
            result = test_small_batch()
            break
        elif choice == '3':
            print("\n🚀 開始數據處理測試...")
            result = test_process_only()
            break
        elif choice == '4':
            print("\n🚀 開始URL收集測試...")
            result = test_url_collection_only()
            break
        elif choice == '5':
            print("👋 退出測試")
            return
        else:
            print("❌ 無效選擇，請重新選擇")
    
    # 輸出最終結果
    if result:
        print("\n" + "=" * 50)
        print("📊 測試結果摘要:")
        print(f"✅ 成功: {result.get('success', False)}")
        print(f"📋 處理立委: {result.get('processed_legislators', 0)}/{result.get('total_legislators', 0)}")
        print(f"📊 總記錄: {result.get('total_records', 0)}")
        if result.get('errors'):
            print(f"⚠️ 錯誤: {len(result['errors'])} 個")
        
        if result.get('success'):
            print("\n🎉 測試成功！系統運行正常")
            print("💡 建議：可以嘗試更大批次或更長時間的測試")
        else:
            print("\n❌ 測試失敗，請檢查日誌")
    else:
        print("\n❌ 測試失敗，請檢查錯誤信息")

if __name__ == "__main__":
    main() 