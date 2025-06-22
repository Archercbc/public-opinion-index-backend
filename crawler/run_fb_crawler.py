#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
Facebook URL 爬蟲測試腳本
使用方法：
1. 爬取單一立委：python run_fb_crawler.py [立委姓名]
2. 爬取多位立委：python run_fb_crawler.py --multi [立委1] [立委2] ...
3. 爬取預設列表：python run_fb_crawler.py --list
"""

import sys
import os
import logging
import argparse
from datetime import datetime

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler('fb_crawler_test.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger('fb_crawler_test')

# 載入 Facebook 爬蟲函數
try:
    from fb_crawler import crawl_facebook_with_urls, crawl_multiple_legislators
    from crawler_app import LEGISLATORS
except ImportError:
    logger.error("無法導入爬蟲函數，請確保當前目錄是爬蟲目錄")
    sys.exit(1)

def parse_args():
    """解析命令行參數"""
    parser = argparse.ArgumentParser(description='Facebook URL 爬蟲測試腳本')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('name', nargs='?', help='要爬取的立委姓名')
    group.add_argument('--multi', nargs='+', help='要連續爬取的多位立委姓名')
    group.add_argument('--list', action='store_true', help='爬取預設立委列表')
    parser.add_argument('--max', type=int, default=20, help='每位立委最大爬取的貼文數量')
    parser.add_argument('--headless', action='store_true', help='使用無頭模式')
    parser.add_argument('--url-map', help='立委 URL 對照表文件路徑')
    
    return parser.parse_args()

def main():
    """主函數"""
    args = parse_args()
      # 爬取預設立委列表
    if args.list:
        logger.info(f"開始爬取預設立委列表（{len(LEGISLATORS)} 位立委）")
        results = crawl_multiple_legislators(LEGISLATORS, max_posts=args.max, headless=args.headless, url_map_file=args.url_map)
        
        success_count = sum(1 for result in results.values() if result["success"])
        logger.info(f"爬取完成：成功 {success_count}/{len(LEGISLATORS)} 位立委")
        
        # 顯示每位立委的結果
        for name, result in results.items():
            if result["success"]:
                logger.info(f"{name}: 成功處理 {result['processed']} 個貼文")
            else:
                logger.info(f"{name}: 失敗 - {result.get('reason', '未知原因')}")
        
        return 0
    
    # 爬取多位立委
    elif args.multi:
        logger.info(f"開始連續爬取 {len(args.multi)} 位立委")
        results = crawl_multiple_legislators(args.multi, max_posts=args.max, headless=args.headless, url_map_file=args.url_map)
        
        success_count = sum(1 for result in results.values() if result["success"])
        logger.info(f"爬取完成：成功 {success_count}/{len(args.multi)} 位立委")
        
        # 顯示每位立委的結果
        for name, result in results.items():
            if result["success"]:
                logger.info(f"{name}: 成功處理 {result['processed']} 個貼文")
            else:
                logger.info(f"{name}: 失敗 - {result.get('reason', '未知原因')}")
        
        return 0    # 爬取單一立委
    else:
        name = args.name or "馬文君"  # 默認爬取馬文君
        logger.info(f"開始爬取 {name} 的 Facebook 資料")
        
        # 如果提供了 URL 對照表，則加載
        url_map = None
        if args.url_map:
            try:
                from fb_crawler import load_legislator_urls
                url_map = load_legislator_urls(args.url_map)
                logger.info(f"已載入立委 URL 對照表，包含 {len(url_map)} 位立委")
            except Exception as e:
                logger.error(f"載入 URL 對照表失敗: {e}")
        
        try:
            result = crawl_facebook_with_urls(name, headless=args.headless, max_posts=args.max, url_map=url_map)
            if result.get("success", False):
                logger.info(f"成功完成 {name} 的 Facebook 爬蟲測試，處理了 {result.get('processed', 0)} 個貼文")
            else:
                logger.error(f"爬蟲測試失敗: {result.get('reason', '未知原因')}")
                return 1
        except Exception as e:
            logger.error(f"爬蟲測試失敗: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return 1
        
        return 0

if __name__ == "__main__":
    sys.exit(main())
