#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
URL收集器模块
提供统一的URL收集接口，支持YouTube、PTT、Threads等平台
"""

import os
import sys
import logging
from datetime import datetime, timedelta
from typing import List
import json

# Ensure platform modules resolve after crawler split.
current_dir = os.path.dirname(os.path.abspath(__file__))
CRAWLER_ROOT = os.path.dirname(current_dir)
backend_dir = os.path.dirname(CRAWLER_ROOT)
for path in (backend_dir, CRAWLER_ROOT, current_dir):
    if path not in sys.path:
        sys.path.insert(0, path)

from crawler.yt.yt_crawler import search_youtube_videos
from crawler.ptt.ptt_crawler import fetch_ptt_links, setup_driver
from crawler.threads.thread_crawler import crawl_threads_all_in_one
logger = logging.getLogger(__name__)

def collect_urls_for_legislator(legislator: str, platform: str, days: int = None, keywords: List[str] = None, target_type: str = "legislator") -> int:
    """
    为指定立委和平台收集URL，支持多关键字搜索
    
    Args:
        legislator: 立委姓名或事件名称
        platform: 平台名称 (youtube, ptt, threads)
        days: 收集天数（None 表示爬取所有天數）
        keywords: 额外的搜索关键字列表
        target_type: 目标类型 (legislator, politician, event)
        
    Returns:
        收集到的URL数量
    """
    try:
        if platform == 'youtube':
            return collect_youtube_urls(legislator, days, keywords, target_type)
        elif platform == 'ptt':
            return collect_ptt_urls(legislator, days, keywords, target_type)
        elif platform == 'threads':
            return collect_threads_urls(legislator, days, keywords, target_type)
        else:
            logger.warning(f"⚠️ 不支持的平台: {platform}")
            return 0
            
    except Exception as e:
        logger.error(f"❌ 收集URL失败 {legislator}-{platform}: {e}")
        return 0

def collect_youtube_urls(legislator: str, days: int = None, keywords: List[str] = None, target_type: str = "legislator") -> int:
    """收集YouTube URL，支持多关键字搜索"""
    try:
        # 计算截止日期
        cutoff_date = None
        if days is not None and days > 0:
            cutoff_date = (datetime.now() - timedelta(days=days)).strftime('%Y-%m-%d')
        else:
            logger.info(f"📅 YouTube URL收集: {legislator}, 爬取所有天數")
        
        # 设置输出目录
        current_dir = os.path.dirname(os.path.abspath(__file__))
        output_dir = os.path.join(current_dir, "href", "youtube", target_type)
        
        # 调用YouTube搜索函数，支持多关键字（headless=False 以便看到畫面）
        result = search_youtube_videos(legislator, output_dir=output_dir, headless=False, cutoff_date=cutoff_date, keywords=keywords)
        
        if isinstance(result, tuple) and len(result) == 2:
            filename, video_data = result
            url_count = len(video_data) if video_data else 0
            return url_count
        else:
            logger.warning(f"⚠️ YouTube URL收集异常: {legislator}")
            return 0
            
    except Exception as e:
        logger.error(f"❌ YouTube URL收集失败: {legislator} - {e}")
        return 0

def collect_ptt_urls(legislator: str, days: int = None, keywords: List[str] = None, target_type: str = "legislator") -> int:
    """收集PTT URL，支持多关键字搜索"""
    try:
        logger.info(f"📰 PTT URL收集: {legislator}")
        
        # 设置Chrome驱动
        driver = setup_driver(headless=True)
        
        try:
            # 准备搜索关键字列表
            # 如果有提供關鍵字（例如罷團名稱），優先使用關鍵字，否則使用立委名稱
            if keywords and len(keywords) > 0:
                search_keywords = keywords  # 只使用關鍵字（罷團名稱）
                logger.info(f"🔍 PTT: 使用關鍵字搜尋（不使用立委名稱）: {search_keywords}")
            else:
                search_keywords = [legislator]  # 沒有關鍵字時才使用立委名稱
                logger.info(f"🔍 PTT: 使用立委名稱搜尋: {search_keywords}")
            
            all_urls = set()  # 使用set避免重复URL
            
            # 多关键字搜索循环
            for keyword_index, current_keyword in enumerate(search_keywords):
                logger.info(f"🔄 使用关键字 {keyword_index + 1}/{len(search_keywords)}: {current_keyword}")
                
                # 调用PTT链接获取函数
                result = fetch_ptt_links(driver, current_keyword)
                
                if isinstance(result, tuple):
                    keyword_urls = result[1]  # 第二个元素是URL列表
                    if keyword_urls:
                        all_urls.update(keyword_urls)  # 使用update避免重复
                        logger.info(f"✅ 关键字 '{current_keyword}' 收集到 {len(keyword_urls)} 个URL，累计: {len(all_urls)} 个")
                    else:
                        logger.info(f"⚠️ 关键字 '{current_keyword}' 没有收集到URL")
                else:
                    logger.info(f"⚠️ 关键字 '{current_keyword}' 搜索失败")
            
            # 将set转换为list
            url_count = len(all_urls)
            logger.info(f"✅ PTT多关键字URL收集完成: {legislator}, 总共收集到 {url_count} 个唯一URL")
            return url_count
            
        finally:
            try:
                driver.quit()
            except:
                pass
                
    except Exception as e:
        logger.error(f"❌ PTT URL收集失败: {legislator} - {e}")
        return 0

def collect_threads_urls(legislator: str, days: int = None, keywords: List[str] = None, target_type: str = "legislator") -> int:
    """收集Threads URL - 只收集URL，不爬取內容，支持多关键字搜索"""
    try:
        logger.info(f"🧵 Threads URL收集: {legislator}")
        cutoff_date = None
        if days is not None and days > 0:
            cutoff_date = (datetime.now() - timedelta(days=days)).strftime('%Y-%m-%d')
            logger.info(f"📅 Threads URL收集: {legislator}, 截止日期: {cutoff_date}")
        else:
            logger.info(f"📅 Threads URL收集: {legislator}, 爬取所有天數")
        
        # 只收集URL，不爬取內容
        from crawler.threads.thread_crawler import initialize_driver, login_to_threads, search_in_threads, scrape_post_urls_with_time, THREADS_EMAIL, THREADS_PASSWORD
        
        driver = None
        try:
            # 建立WebDriver
            driver = initialize_driver(headless=True, thread_id=1)
            
            # 登入Threads
            cookies = login_to_threads(driver, THREADS_EMAIL, THREADS_PASSWORD)
            
            # 准备搜索关键字列表
            # 如果有提供關鍵字（例如罷團名稱），優先使用關鍵字，否則使用立委名稱
            if keywords and len(keywords) > 0:
                search_keywords = keywords  # 只使用關鍵字（罷團名稱）
                logger.info(f"🔍 Threads: 使用關鍵字搜尋（不使用立委名稱）: {search_keywords}")
            else:
                search_keywords = [legislator]  # 沒有關鍵字時才使用立委名稱
                logger.info(f"🔍 Threads: 使用立委名稱搜尋: {search_keywords}")
            
            all_post_urls = set()  # 使用set避免重复URL
            
            # 多关键字搜索循环
            for keyword_index, current_keyword in enumerate(search_keywords):
                logger.info(f"🔄 使用关键字 {keyword_index + 1}/{len(search_keywords)}: {current_keyword}")
                
                # 搜尋關鍵字
                search_in_threads(driver, current_keyword)
                
                # 收集URL - 優化滾動次數和時間
                keyword_urls = scrape_post_urls_with_time(driver, max_scroll_attempts=50, cutoff_date=cutoff_date)
                if keyword_urls:
                    all_post_urls.update(keyword_urls)  # 使用update避免重复
                    logger.info(f"✅ 关键字 '{current_keyword}' 收集到 {len(keyword_urls)} 个URL，累计: {len(all_post_urls)} 个")
                else:
                    logger.info(f"⚠️ 关键字 '{current_keyword}' 没有收集到URL")
            
            # 将set转换为list
            post_urls = list(all_post_urls)
            
            # 保存URL到href目錄
            # 注意：需要包含 target_type 子目錄，與 _save_threads_urls_to_files 的保存路徑一致
            current_dir = os.path.dirname(os.path.abspath(__file__))
            href_dir = os.path.join(current_dir, "href", "threads", target_type)
            os.makedirs(href_dir, exist_ok=True)
            href_file_path = os.path.join(href_dir, f"{legislator}.json")
            
            print(f"📁 使用路徑: href_dir={href_dir}")
            
            with open(href_file_path, 'w', encoding='utf-8') as f:
                json.dump(post_urls, f, ensure_ascii=False, indent=2)
            
            url_count = len(post_urls) if post_urls else 0
            logger.info(f"✅ Threads URL收集完成: {legislator}, 收集到 {url_count} 个URL")
            return url_count
            
        finally:
            if driver:
                try:
                    driver.quit()
                except:
                    pass
                    
    except Exception as e:
        logger.error(f"❌ Threads URL收集失败: {legislator} - {e}")
        return 0

def get_available_platforms():
    """获取支持的平台列表"""
    return ['youtube', 'ptt', 'threads']

def validate_platform(platform: str) -> bool:
    """验证平台是否支持"""
    return platform in get_available_platforms()

if __name__ == "__main__":
    # 测试用例
    test_legislator = "高虹安"
    test_days = 30
    
    print("🧪 测试URL收集器...")
    
    for platform in get_available_platforms():
        print(f"\n测试 {platform} 平台...")
        count = collect_urls_for_legislator(test_legislator, platform, test_days)
        print(f"结果: {count} 个URL") 