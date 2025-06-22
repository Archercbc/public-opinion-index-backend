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
import traceback  # 將 traceback 導入提到前面
from datetime import datetime, timedelta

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
    from crawler.fb_crawler import daily_crawler
    from crawler.thread_crawler import crawl_threads_all_in_one, get_logged_in_cookies as th_get_cookies, set_cookies_to_driver as th_set_cookies, login_to_threads
    from crawler.ptt_crawler import crawl_ptt
    from crawler.yt_crawler import crawl_youtube_comments
    from crawler.crawler_app import LEGISLATORS, import_to_mongodb
except ImportError as e:
    try:
        # 如果在爬蟲目錄內運行
        from fb_crawler import daily_crawler
        from thread_crawler import crawl_threads_all_in_one, get_logged_in_cookies as th_get_cookies, set_cookies_to_driver as th_set_cookies, login_to_threads
        from ptt_crawler import crawl_ptt
        from yt_crawler import crawl_youtube_comments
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
    
    return parser.parse_args()

def main():
    """主函數：爬取前一天的資料並匯入資料庫"""
    args = parse_args()
    
    # 獲取要爬取的日期
    if args.date:
        target_date = args.date
    else:
        # 默認爬取前一天的資料
        target_date = (datetime.now() - timedelta(days=1)).strftime('%Y-%m-%d')
    
    logger.info(f"開始爬取 {target_date} 的社群媒體資料")
    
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
    
    logger.info(f"將爬取以下平台: {', '.join(platforms)}")      # 爬取 Facebook 資料
    if crawl_fb:
        try:
            logger.info(f"開始爬取 {target_date} 的 Facebook 資料")
            # 使用 URL 對照表（如果有提供）
            daily_crawler(target_legislators, target_date, args.url_map)
            logger.info(f"完成爬取 {target_date} 的 Facebook 資料")
        except Exception as e:
            logger.error(f"爬取 Facebook 資料時發生錯誤: {e}")
            logger.error(traceback.format_exc())
    
    # 爬取 YouTube 資料
    if crawl_yt:
        try:
            logger.info(f"開始爬取 {target_date} 的 YouTube 資料")
            for legislator in target_legislators:
                try:
                    logger.info(f"開始爬取 {legislator} 的 YouTube 評論")
                    crawl_youtube_comments(legislator)
                    logger.info(f"{legislator} 的 YouTube 評論爬取完成")
                except Exception as e:
                    logger.error(f"爬取 {legislator} 的 YouTube 評論時發生錯誤: {e}")
                    logger.error(traceback.format_exc())
            logger.info(f"完成爬取 {target_date} 的 YouTube 資料")
        except Exception as e:
            logger.error(f"爬取 YouTube 資料時發生錯誤: {e}")
            logger.error(traceback.format_exc())
    
    # 爬取 PTT 資料
    if crawl_ptt:
        try:
            logger.info(f"開始爬取 {target_date} 的 PTT 資料")
            for legislator in target_legislators:
                try:
                    logger.info(f"開始爬取 {legislator} 的 PTT 資料")
                    crawl_ptt(legislator)
                    logger.info(f"{legislator} 的 PTT 資料爬取完成")
                except Exception as e:
                    logger.error(f"爬取 {legislator} 的 PTT 資料時發生錯誤: {e}")
                    logger.error(traceback.format_exc())
            logger.info(f"完成爬取 {target_date} 的 PTT 資料")
        except Exception as e:
            logger.error(f"爬取 PTT 資料時發生錯誤: {e}")
            logger.error(traceback.format_exc())      # 爬取 Threads 資料
    if crawl_threads:
        try:
            logger.info(f"開始爬取 {target_date} 的 Threads 資料")
            
            if SELENIUM_AVAILABLE:
                try:
                    driver = webdriver.Chrome()
                    logged_in = login_to_threads(driver)
                    
                    if logged_in:
                        for legislator in target_legislators:
                            try:
                                logger.info(f"開始爬取 {legislator} 的 Threads 評論")
                                crawl_threads_all_in_one(legislator, driver)
                                logger.info(f"{legislator} 的 Threads 評論爬取完成")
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
        except Exception as e:
            logger.error(f"爬取 Threads 資料時發生錯誤: {e}")
            logger.error(traceback.format_exc())
    
    # 匯入資料到 MongoDB
    if not args.skip_import:
        try:
            logger.info("開始匯入資料到 MongoDB")
            import_to_mongodb()
            logger.info("完成匯入資料到 MongoDB")
        except Exception as e:
            logger.error(f"匯入資料到 MongoDB 時發生錯誤: {e}")
            logger.error(traceback.format_exc())
    
    logger.info(f"完成所有 {target_date} 的社群媒體資料爬取與匯入")
    return 0

if __name__ == "__main__":
    sys.exit(main())
