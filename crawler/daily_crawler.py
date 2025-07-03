#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
每日爬蟲腳本，在凌晨1點執行，爬取前一天的社群媒體資料
支援 Facebook、YouTube、PTT、Threads 平台
"""

import sys
import os
import logging
import argparse
import time
import traceback  # 將 traceback 導入提到前面
import subprocess
from datetime import datetime, timedelta
from dotenv import load_dotenv

# 載入環境變數
load_dotenv()

# 從環境變數讀取 Threads 帳號密碼
THREADS_EMAIL = os.environ.get('THREADS_EMAIL')
THREADS_PASSWORD = os.environ.get('THREADS_PASSWORD')

# 設置相對導入
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(current_dir)
sys.path.append(parent_dir)

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler('daily_crawler.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger('daily_crawler')

# 嘗試導入 selenium (供 Threads 爬蟲使用)
try:
    from selenium import webdriver
    from selenium.webdriver.chrome.service import Service
    from selenium.webdriver.chrome.options import Options
    SELENIUM_AVAILABLE = True
except ImportError:
    logger.warning("無法導入 selenium 模組，Threads 爬蟲將不可用")
    SELENIUM_AVAILABLE = False

# 載入相關模組
try:
    # 優先嘗試相對導入（當作為模組運行時）
    from crawler.crawler_app import LEGISLATORS, import_to_mongodb
except ImportError as e:
    try:
        # 如果在爬蟲目錄內運行
        from crawler_app import LEGISLATORS, import_to_mongodb
    except ImportError as e2:
        logger.error(f"無法導入所需模組: {e2}")
        raise

def parse_args():
    """解析命令行參數"""
    parser = argparse.ArgumentParser(description='每日爬蟲腳本')
    parser.add_argument('--date', help='要爬取的日期，格式為 YYYY-MM-DD，默認為前一天')
    parser.add_argument('--fb', action='store_true', help='只爬取 Facebook')
    parser.add_argument('--yt', action='store_true', help='只爬取 YouTube')
    parser.add_argument('--ptt', action='store_true', help='只爬取 PTT')
    parser.add_argument('--threads', action='store_true', help='只爬取 Threads')
    parser.add_argument('--skip-fb', action='store_true', help='跳過 Facebook 爬蟲')
    parser.add_argument('--skip-yt', action='store_true', help='跳過 YouTube 爬蟲')
    parser.add_argument('--skip-ptt', action='store_true', help='跳過 PTT 爬蟲')
    parser.add_argument('--skip-threads', action='store_true', help='跳過 Threads 爬蟲')
    parser.add_argument('--skip-import', action='store_true', help='跳過 MongoDB 匯入')
    parser.add_argument('--legislators', nargs='+', help='只爬取指定的立委')
    parser.add_argument('--url-map', help='立委 Facebook URL 對照表文件路徑')
    parser.add_argument('--yesterday-only', action='store_true', help='只爬取昨天的資料')
    parser.add_argument('--merge-after-each', action='store_true', help='在每個平台爬蟲完成後執行合併')
    parser.add_argument('--skip-merge', action='store_true', help='跳過資料合併')
    parser.add_argument('--merge-source', choices=['all', 'ptt', 'youtube', 'threads', 'fb'], 
                        default='all', help='要合併的資料來源 (預設: all)')
    
    return parser.parse_args()

def merge_data(source='all'):
    """合併資料，可以選擇只合併特定來源"""
    try:
        logger.info(f"開始合併資料 (來源: {source})")
        merge_script_path = os.path.join(current_dir, 'merge_all_data.py')
        
        if os.path.exists(merge_script_path):
            cmd = [sys.executable, merge_script_path]
            if source != 'all':
                cmd.extend(['--source', source])
            
            process = subprocess.run(cmd, capture_output=True, text=True)
            if process.returncode == 0:
                logger.info(f"資料合併成功 (來源: {source})")
                logger.info(process.stdout)
            else:
                logger.error(f"資料合併失敗 (來源: {source})")
                logger.error(process.stderr)
        else:
            logger.error(f"找不到合併腳本: {merge_script_path}")
    except Exception as e:
        logger.error(f"執行資料合併時發生錯誤: {e}")
        logger.error(traceback.format_exc())

def main():
    """主函數：爬取前一天的資料並匯入資料庫"""
    args = parse_args()
    
    # 獲取要爬取的日期
    if args.date:
        target_date = args.date
    else:
        # 默認爬取前一天的資料
        target_date = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d')
    
    # 獲取昨天的日期（用於增量更新）
    yesterday = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d')
    yesterday_dt = datetime.strptime(yesterday, '%Y-%m-%d')
    
    # 如果指定了多天爬取（例如60天），則計算起始日期
    crawl_days = int(os.environ.get('CRAWL_DAYS', '1'))  # 預設為1天
    if crawl_days > 1:
        start_date = (datetime.now() - timedelta(days=crawl_days)).strftime('%Y-%m-%d')
        logger.info(f"多天爬取模式: 從 {start_date} 到 {yesterday} (共 {crawl_days} 天)")
        target_date = start_date  # 使用最早的日期作為過濾條件
    
    logger.info(f"開始爬取 {target_date} 的社群媒體資料")
    if args.yesterday_only:
        logger.info("設置為只爬取昨天的資料（增量更新模式）")
        
    # 確定要爬取的立委列表
    if args.legislators:
        target_legislators = args.legislators
        logger.info(f"只爬取指定的 {len(target_legislators)} 位立委: {', '.join(target_legislators)}")
    else:
        target_legislators = LEGISLATORS
        logger.info(f"爬取所有 {len(target_legislators)} 位立委")
    
    # 確定要爬取的平台
    crawl_fb = True
    crawl_yt = True
    crawl_ptt = True
    crawl_threads = True
    
    # 如果指定了只爬取某些平台
    if args.fb or args.yt or args.ptt or args.threads:
        crawl_fb = args.fb
        crawl_yt = args.yt
        crawl_ptt = args.ptt
        crawl_threads = args.threads
    
    # 處理跳過參數
    if args.skip_fb:
        crawl_fb = False
    if args.skip_yt:
        crawl_yt = False
    if args.skip_ptt:
        crawl_ptt = False
    if args.skip_threads:
        crawl_threads = False
    
    # 輸出爬蟲配置
    platforms = []
    if crawl_fb:
        platforms.append("Facebook")
    if crawl_yt:
        platforms.append("YouTube")
    if crawl_ptt:
        platforms.append("PTT")
    if crawl_threads:
        platforms.append("Threads")
    
    if not platforms:
        logger.error("未指定要爬取的平台，退出爬蟲")
        return 1
    
    logger.info(f"將爬取以下平台: {', '.join(platforms)}")
    
    # 依序爬取各平台，一次只執行一種平台爬蟲
    
    # 爬取 PTT 資料
    if crawl_ptt:
        try:
            logger.info(f"開始爬取 {target_date} 的 PTT 資料")
            for legislator in target_legislators:
                try:
                    logger.info(f"開始爬取 {legislator} 的 PTT 資料")
                    
                    # 從模組中獲取 ptt_crawler 函數
                    from ptt_crawler import crawl_ptt as ptt_crawler_func
                    
                    # 使用目標日期作為篩選條件
                    ptt_crawler_func(legislator, last_crawled_time=target_date, headless=True)
                    logger.info(f"{legislator} 的 PTT 資料爬取完成")
                    # 每位立委處理後暫停5秒，避免過於頻繁的請求
                    logger.info(f"暫停5秒後繼續處理下一位立委...")
                    time.sleep(1.5)
                except Exception as e:
                    logger.error(f"爬取 {legislator} 的 PTT 資料時發生錯誤: {e}")
                    logger.error(traceback.format_exc())
            logger.info(f"完成爬取 {target_date} 的 PTT 資料")
            
            # 每個平台爬取完成後進行合併
            if args.merge_after_each and not args.skip_merge:
                merge_data('ptt')
        except Exception as e:
            logger.error(f"爬取 PTT 資料時發生錯誤: {e}")
            logger.error(traceback.format_exc())
    
    # 爬取 YouTube 資料
    if crawl_yt:
        try:
            logger.info(f"開始爬取 {target_date} 的 YouTube 資料")
            for legislator in target_legislators:
                try:
                    logger.info(f"開始爬取 {legislator} 的 YouTube 評論")
                    
                    # 從模組中獲取 YouTube 爬蟲函數
                    from yt_crawler import crawl_youtube_comments as yt_crawler_func
                    
                    # 根據指定的日期參數設置爬取行為
                    if args.yesterday_only:
                        logger.info(f"使用昨天日期作為篩選條件: {yesterday}")
                        yt_crawler_func(legislator, headless=True, last_crawled_time=yesterday)
                    else:
                        logger.info(f"使用目標日期作為篩選條件: {target_date}")
                        yt_crawler_func(legislator, headless=True, last_crawled_time=target_date)
                    
                    logger.info(f"{legislator} 的 YouTube 評論爬取完成")
                    # 每位立委處理後暫停5秒，避免過於頻繁的請求
                    logger.info(f"暫停5秒後繼續處理下一位立委...")
                    time.sleep(1.5)
                except Exception as e:
                    logger.error(f"爬取 {legislator} 的 YouTube 評論時發生錯誤: {e}")
                    logger.error(traceback.format_exc())
            logger.info(f"完成爬取 {target_date} 的 YouTube 資料")
            
            # 每個平台爬取完成後進行合併
            if args.merge_after_each and not args.skip_merge:
                merge_data('youtube')
        except Exception as e:
            logger.error(f"爬取 YouTube 資料時發生錯誤: {e}")
            logger.error(traceback.format_exc())
            
    # 爬取 Facebook 資料
    if crawl_fb:
        try:
            logger.info(f"開始爬取 {target_date} 的 Facebook 資料")
            # 從模組中獲取 Facebook 爬蟲函數
            from fb_crawler import daily_crawler as fb_crawler_func
            
            # 使用 URL 對照表（如果有提供）
            fb_crawler_func(target_legislators, target_date, args.url_map)
            logger.info(f"完成爬取 {target_date} 的 Facebook 資料")
            
            # 每個平台爬取完成後進行合併
            if args.merge_after_each and not args.skip_merge:
                merge_data('fb')
        except Exception as e:
            logger.error(f"爬取 Facebook 資料時發生錯誤: {e}")
            logger.error(traceback.format_exc())    # 爬取 Threads 資料
    if crawl_threads:
        try:
            logger.info(f"開始爬取 {target_date} 的 Threads 資料")
            
            if SELENIUM_AVAILABLE:
                try:
                    # 使用優化的initialize_driver函數來創建headless模式的Chrome驅動
                    from thread_crawler import initialize_driver
                    
                    driver = initialize_driver(headless=True)
                    
                    if THREADS_EMAIL and THREADS_PASSWORD:
                        # 從模組中獲取 login_to_threads 函數
                        from thread_crawler import login_to_threads as threads_login_func
                        
                        # 登入到Threads
                        threads_login_func(driver, THREADS_EMAIL, THREADS_PASSWORD)
                        # 登入成功與否需要基於觀察頁面元素來判斷，這裡假設登入已嘗試
                        logged_in = True
                    else:
                        logger.error("缺少 Threads 帳號密碼，請檢查 .env 文件")
                        logged_in = False
                    
                    if logged_in:
                        for legislator in target_legislators:
                            try:
                                logger.info(f"開始爬取 {legislator} 的 Threads 評論")
                                # 從模組中獲取 Threads 爬蟲函數
                                from thread_crawler import crawl_threads_all_in_one as threads_crawler_func
                                
                                # 使用目標日期作為篩選條件
                                if args.yesterday_only:
                                    try:
                                        # 轉換日期字符串為 datetime 對象
                                        dt_yesterday = datetime.strptime(yesterday, '%Y-%m-%d')
                                        logger.info(f"使用昨天日期作為篩選條件: {yesterday}")
                                        threads_crawler_func(legislator, ext_driver=driver, last_crawled_time=dt_yesterday, headless=True)
                                    except ValueError as e:
                                        logger.error(f"日期格式轉換錯誤: {e}, 將使用不過濾模式")
                                        threads_crawler_func(legislator, ext_driver=driver, headless=True)
                                else:
                                    try:
                                        # 轉換日期字符串為 datetime 對象
                                        dt_target = datetime.strptime(target_date, '%Y-%m-%d')
                                        logger.info(f"使用目標日期作為篩選條件: {target_date}")
                                        threads_crawler_func(legislator, ext_driver=driver, last_crawled_time=dt_target, headless=True)
                                    except ValueError as e:
                                        logger.error(f"日期格式轉換錯誤: {e}, 將使用不過濾模式")
                                        threads_crawler_func(legislator, ext_driver=driver, headless=True)
                                        
                                logger.info(f"{legislator} 的 Threads 評論爬取完成")
                                # 每位立委處理後暫停5秒，避免過於頻繁的請求
                                logger.info(f"暫停5秒後繼續處理下一位立委...")
                                time.sleep(1.5)
                            except Exception as e:
                                logger.error(f"爬取 {legislator} 的 Threads 評論時發生錯誤: {e}")
                                logger.error(traceback.format_exc())
                    else:
                        logger.error("無法登入 Threads，跳過 Threads 爬取")
                    
                    driver.quit()
                except Exception as e:
                    logger.error(f"啟動 Chrome 瀏覽器時發生錯誤: {e}")
                    logger.error(traceback.format_exc())
            else:
                logger.error("Selenium 模組不可用，跳過 Threads 爬取")
                
            logger.info(f"完成爬取 {target_date} 的 Threads 資料")
            
            # 每個平台爬取完成後進行合併
            if args.merge_after_each and not args.skip_merge:
                merge_data('threads')
        except Exception as e:
            logger.error(f"爬取 Threads 資料時發生錯誤: {e}")
            logger.error(traceback.format_exc())
    
    # 最後進行一次完整合併（如果沒有設置為每個平台後合併或沒有設置跳過合併）
    if not args.merge_after_each and not args.skip_merge:
        merge_data(args.merge_source)
    
    # 匯入資料到 MongoDB
    if not args.skip_import:
        try:
            logger.info("開始匯入資料到 MongoDB")
            import_to_mongodb()
            logger.info("完成匯入資料到 MongoDB")
        except Exception as e:
            logger.error(f"匯入資料到 MongoDB 時發生錯誤: {e}")
            logger.error(traceback.format_exc())
    
    # 運行資料清理與統計
    try:
        logger.info("開始運行資料清理與統計...")
        clean_script_path = os.path.join(parent_dir, 'clean_and_upddate_legislators_data_local.py')
        if os.path.exists(clean_script_path):
            import subprocess
            subprocess.run([sys.executable, clean_script_path])
            logger.info("資料清理與統計完成")
        else:
            logger.error(f"找不到資料清理腳本: {clean_script_path}")
    except Exception as e:
        logger.error(f"執行資料清理與統計時發生錯誤: {e}")
        logger.error(traceback.format_exc())
    
    logger.info(f"完成所有 {target_date} 的社群媒體資料爬取與匯入")
    return 0

if __name__ == "__main__":
    sys.exit(main())
