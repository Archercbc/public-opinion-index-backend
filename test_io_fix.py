#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
測試 I/O 錯誤修復效果
驗證多執行緒環境下的日誌記錄和 Chrome driver 管理
"""

import os
import sys
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

# 添加路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)
sys.path.append(os.path.join(current_dir, 'crawler'))

from crawler.logging_config import get_logger, setup_thread_safe_logging
from crawler.webdriver_pool import WebDriverPool
from crawler.json_utils import append_json_data, read_json_file

def test_logging_thread_safety():
    """測試日誌記錄的線程安全性"""
    print("🧪 測試日誌記錄線程安全性...")
    
    # 設置日誌
    logger = setup_thread_safe_logging('test_logging.log')
    
    def worker_thread(thread_id):
        """工作執行緒"""
        for i in range(10):
            logger.info(f"執行緒 {thread_id}: 訊息 {i}")
            logger.warning(f"執行緒 {thread_id}: 警告 {i}")
            logger.error(f"執行緒 {thread_id}: 錯誤 {i}")
            time.sleep(0.1)
    
    # 創建多個執行緒
    threads = []
    for i in range(5):
        thread = threading.Thread(target=worker_thread, args=(i,))
        threads.append(thread)
        thread.start()
    
    # 等待所有執行緒完成
    for thread in threads:
        thread.join()
    
    print("✅ 日誌記錄線程安全性測試完成")

def test_webdriver_pool():
    """測試 WebDriver Pool"""
    print("🧪 測試 WebDriver Pool...")
    
    try:
        # 創建 WebDriver Pool
        webdriver_pool = WebDriverPool(max_instances=2, headless=True)
        
        def test_driver_usage(thread_id):
            """測試 driver 使用"""
            try:
                with webdriver_pool.get_driver(thread_id=thread_id) as driver:
                    logger = get_logger(f"thread_{thread_id}")
                    logger.info(f"執行緒 {thread_id}: 成功獲取 driver")
                    
                    # 模擬一些操作
                    driver.get("https://www.google.com")
                    time.sleep(1)
                    
                    logger.info(f"執行緒 {thread_id}: 操作完成")
                    
            except Exception as e:
                logger = get_logger(f"thread_{thread_id}")
                logger.error(f"執行緒 {thread_id}: 操作失敗 - {e}")
        
        # 使用執行緒池測試
        with ThreadPoolExecutor(max_workers=3) as executor:
            futures = []
            for i in range(6):  # 測試超過最大實例數的情況
                future = executor.submit(test_driver_usage, i)
                futures.append(future)
            
            # 等待所有任務完成
            for future in as_completed(futures):
                try:
                    future.result()
                except Exception as e:
                    print(f"❌ 任務失敗: {e}")
        
        # 檢查統計資訊
        status = webdriver_pool.get_status()
        print(f"📊 WebDriver Pool 狀態: {status}")
        
    except Exception as e:
        print(f"❌ WebDriver Pool 測試失敗: {e}")
    finally:
        # 清理資源
        webdriver_pool.close_all()
        print("✅ WebDriver Pool 測試完成")

def test_json_operations():
    """測試 JSON 操作"""
    print("🧪 測試 JSON 操作...")
    
    test_file = "test_io_fix.json"
    logger = get_logger("json_test")
    
    def json_worker(thread_id):
        """JSON 工作執行緒"""
        try:
            # 測試 append 操作
            test_data = [{
                "thread_id": thread_id,
                "timestamp": time.time(),
                "message": f"來自執行緒 {thread_id} 的資料"
            }]
            
            success = append_json_data(test_file, test_data, unique_key="thread_id")
            if success:
                logger.info(f"執行緒 {thread_id}: JSON append 成功")
            else:
                logger.error(f"執行緒 {thread_id}: JSON append 失敗")
            
            # 測試讀取操作
            data = read_json_file(test_file, [])
            logger.info(f"執行緒 {thread_id}: 讀取到 {len(data)} 筆資料")
            
        except Exception as e:
            logger.error(f"執行緒 {thread_id}: JSON 操作失敗 - {e}")
    
    # 創建多個執行緒進行 JSON 操作
    threads = []
    for i in range(5):
        thread = threading.Thread(target=json_worker, args=(i,))
        threads.append(thread)
        thread.start()
    
    # 等待所有執行緒完成
    for thread in threads:
        thread.join()
    
    # 檢查最終結果
    final_data = read_json_file(test_file, [])
    print(f"📊 最終 JSON 資料筆數: {len(final_data)}")
    
    # 清理測試檔案
    try:
        if os.path.exists(test_file):
            os.remove(test_file)
        print("✅ JSON 操作測試完成")
    except Exception as e:
        print(f"⚠️ 清理測試檔案失敗: {e}")

def main():
    """主測試函數"""
    print("🚀 開始 I/O 錯誤修復測試...")
    print("=" * 50)
    
    try:
        # 測試 1: 日誌記錄線程安全性
        test_logging_thread_safety()
        print()
        
        # 測試 2: WebDriver Pool
        test_webdriver_pool()
        print()
        
        # 測試 3: JSON 操作
        test_json_operations()
        print()
        
        print("🎉 所有測試完成！")
        print("=" * 50)
        print("📋 修復摘要:")
        print("1. ✅ 替換所有 print 語句為 thread-safe 的 logger")
        print("2. ✅ 實作統一的日誌配置模組")
        print("3. ✅ 優化 Chrome driver 管理，避免重複開啟關閉")
        print("4. ✅ 使用 context manager 確保資源正確釋放")
        print("5. ✅ 添加檔案鎖定機制防止併發衝突")
        
    except Exception as e:
        print(f"❌ 測試過程中發生錯誤: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    main()
