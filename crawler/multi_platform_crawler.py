#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import sys
import json
import time
import threading
import importlib.util
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

# 導入 WebDriver 池
try:
    from .webdriver_pool import get_global_pool, close_global_pool
except ImportError:
    # 如果相對導入失敗，嘗試直接導入
    sys.path.append(os.path.dirname(__file__))
    from webdriver_pool import get_global_pool, close_global_pool

class MultiPlatformCrawler:
    """多平台爬蟲管理器 - 使用 WebDriver 池優化資源管理"""
    
    def __init__(self, base_dir=None, max_webdrivers=3):
        self.base_dir = base_dir or os.path.dirname(os.path.abspath(__file__))
        self.platforms = ['youtube', 'ptt', 'threads', 'facebook']
        self.max_webdrivers = max_webdrivers
        self.webdriver_pool = None
    
    def crawl_politician_all_platforms(self, politician_name, cutoff_date_str=None, platforms=None, max_workers=3, headless=True):
        """
        使用現有爬蟲邏輯同步爬取立委在指定平台的資料
        
        Args:
            politician_name: 立委姓名
            cutoff_date_str: 截止日期字串 (YYYY-MM-DD)
            platforms: 要爬取的平台列表，預設為全部平台
            max_workers: 最大並行數
            headless: 是否使用無頭模式 (預設: True)
        
        Returns:
            dict: 包含結果的字典
        """
        print(f"\n{'='*80}")
        print(f"開始爬取立委: {politician_name}")
        print(f"截止日期: {cutoff_date_str}")
        print(f"平台: {platforms or self.platforms}")
        print(f"{'='*80}")
        
        # 初始化 WebDriver 池
        self.webdriver_pool = get_global_pool(max_instances=self.max_webdrivers, headless=headless)
        print(f"🏊 WebDriver 池狀態: {self.webdriver_pool.get_status()}")
        
        # 解析截止日期為 datetime 對象
        cutoff_datetime = None
        if cutoff_date_str:
            try:
                cutoff_datetime = datetime.strptime(cutoff_date_str, '%Y-%m-%d')
            except:
                print(f"⚠️  無法解析日期: {cutoff_date_str}")
        
        # 使用指定的平台或所有平台
        target_platforms = platforms or self.platforms
        results = {}
        
        try:
            # 強制使用並行處理來測試（如果平台數量合理）
            if len(target_platforms) <= self.max_webdrivers and len(target_platforms) > 1:
                # 並行處理，充分利用 WebDriver 池的優勢
                print(f"⚡ 啟動並行處理 {len(target_platforms)} 個平台...")
                print(f"📋 平台清單: {', '.join(target_platforms)}")
                print(f"🏊 WebDriver池容量: {self.max_webdrivers}")
                print(f"🚀 預期同時執行 {min(len(target_platforms), self.max_webdrivers)} 個爬蟲")
                results = self._parallel_crawl(politician_name, cutoff_datetime, target_platforms, headless)
            else:
                # 單平台或平台數量超過池大小，使用串行處理
                if len(target_platforms) == 1:
                    print(f"🔄 單平台處理: {target_platforms[0]}")
                else:
                    print(f"🔄 串行處理 {len(target_platforms)} 個平台，避免資源衝突...")
                results = self._serial_crawl(politician_name, cutoff_datetime, target_platforms, headless)
            
        finally:
            # 顯示最終池狀態
            if self.webdriver_pool:
                print(f"🏊 最終池狀態: {self.webdriver_pool.get_status()}")
        
        # 統計結果
        successful_platforms = sum(1 for result in results.values() if result)
        total_platforms = len(target_platforms)
        
        print(f"\n📊 爬取結果統計:")
        print(f"   成功平台: {successful_platforms}/{total_platforms}")
        for platform, result in results.items():
            status = "✅ 成功" if result else "❌ 失敗"
            print(f"   {platform}: {status}")
        
        return {
            'results': results,
            'summary': {
                'politician_name': politician_name,
                'successful_platforms': successful_platforms,
                'total_platforms': total_platforms,
                'success_rate': successful_platforms / total_platforms if total_platforms > 0 else 0
            }
        }
    
    def _parallel_crawl(self, politician_name, cutoff_datetime, target_platforms, headless):
        """並行爬取多個平台"""
        results = {}
        
        print(f"🚀 開始並行爬取 - 立委: {politician_name}")
        print(f"📅 截止日期: {cutoff_datetime.strftime('%Y-%m-%d') if cutoff_datetime else '無限制'}")
        
        with ThreadPoolExecutor(max_workers=min(len(target_platforms), self.max_webdrivers)) as executor:
            # 提交所有任務
            future_to_platform = {}
            for platform in target_platforms:
                print(f"📤 提交 {platform.upper()} 爬蟲任務...")
                future = executor.submit(self._crawl_platform, platform, politician_name, cutoff_datetime, headless)
                future_to_platform[future] = platform
            
            print(f"⚡ 所有 {len(target_platforms)} 個平台爬蟲已同時啟動！")
            
            # 等待結果
            completed_count = 0
            for future in as_completed(future_to_platform):
                platform = future_to_platform[future]
                completed_count += 1
                try:
                    result = future.result()
                    results[platform] = result
                    if result:
                        print(f"✅ [{completed_count}/{len(target_platforms)}] {platform.upper()} 並行爬取完成")
                    else:
                        print(f"⚠️  [{completed_count}/{len(target_platforms)}] {platform.upper()} 並行爬取無結果")
                except Exception as e:
                    print(f"❌ [{completed_count}/{len(target_platforms)}] {platform.upper()} 並行爬取失敗: {e}")
                    results[platform] = None
        
        print(f"🏁 並行爬取完成！成功: {sum(1 for r in results.values() if r)}/{len(target_platforms)}")
        return results
    
    def _serial_crawl(self, politician_name, cutoff_datetime, target_platforms, headless):
        """串行爬取多個平台"""
        results = {}
        
        for platform in target_platforms:
            try:
                print(f"\n📍 開始處理平台: {platform.upper()}")
                result = self._crawl_platform(platform, politician_name, cutoff_datetime, headless)
                
                results[platform] = result
                if result:
                    print(f"✅ {platform.upper()} 爬取完成")
                else:
                    print(f"⚠️  {platform.upper()} 爬取無結果")
                    
                # 平台間暫停，讓系統資源恢復並確保瀏覽器完全關閉
                print(f"⏳ 等待瀏覽器資源釋放...")
                time.sleep(3)
                
            except Exception as e:
                print(f"❌ {platform.upper()} 爬取失敗: {e}")
                results[platform] = None
        
        return results
    
    def _crawl_platform(self, platform, politician_name, cutoff_datetime, headless):
        """爬取單一平台的資料"""
        try:
            if platform == 'youtube':
                return self._crawl_youtube(politician_name, cutoff_datetime, headless)
            elif platform == 'ptt':
                return self._crawl_ptt(politician_name, cutoff_datetime, headless)
            elif platform == 'threads':
                return self._crawl_threads(politician_name, cutoff_datetime, headless)
            elif platform == 'facebook':
                return self._crawl_facebook(politician_name, cutoff_datetime, headless)
            else:
                print(f"⚠️  不支援的平台: {platform}")
                return None
                
        except Exception as e:
            print(f"❌ 爬取 {platform} 時發生錯誤: {e}")
            return None
    
    def _crawl_youtube(self, politician_name, cutoff_datetime, headless):
        """爬取 YouTube 資料 - 兩階段：URL收集 + 內容爬取"""
        try:
            # 導入 YouTube 爬蟲功能
            from yt_crawler import search_youtube_videos, crawl_youtube_comments_with_pool
            
            print(f"🎬 開始爬取 YouTube: {politician_name}")
            
            # 處理日期格式
            cutoff_date_str = None
            if cutoff_datetime:
                if hasattr(cutoff_datetime, 'strftime'):
                    cutoff_date_str = cutoff_datetime.strftime('%Y-%m-%d')
                elif isinstance(cutoff_datetime, str):
                    cutoff_date_str = cutoff_datetime
            
            # 階段1：搜尋並收集影片URL（帶日期篩選）
            output_dir = os.path.join(os.path.dirname(__file__), 'href', 'youtube')
            url_file, video_data = search_youtube_videos(
                name=politician_name,
                output_dir=output_dir,
                headless=headless,
                cutoff_date=cutoff_date_str  # 傳遞日期篩選參數
            )
            
            if not url_file or not video_data:
                print(f"⚠️  YouTube URL收集無結果")
                return None
                
            print(f"✅ YouTube URL收集成功: 找到 {len(video_data)} 個影片")
            print(f"📄 URL檔案: {url_file}")
            
            # 階段2：爬取影片留言內容（使用已篩選的URL）
            print(f"🔍 開始爬取 YouTube 留言內容...")
            content_result = crawl_youtube_comments_with_pool(
                name=politician_name,
                webdriver_pool=self.webdriver_pool,
                last_crawled_time=cutoff_date_str,  # 使用字串格式的日期
                max_threads=3  # 使用適中的線程數
            )
            
            if content_result:
                print(f"✅ YouTube 內容爬取完成")
                return content_result
            else:
                print(f"⚠️  YouTube 內容爬取無結果，但URL收集成功")
                return url_file  # 至少返回URL檔案
                
        except Exception as e:
            print(f"❌ YouTube 爬取失敗: {e}")
            return None
    
    def _crawl_ptt(self, politician_name, cutoff_datetime, headless):
        """爬取 PTT 資料 - 使用 WebDriver 池版本"""
        try:
            # 導入 PTT 爬蟲
            from ptt_crawler import crawl_ptt_with_pool
            
            print(f"📝 開始爬取 PTT: {politician_name}")
            
            # 處理日期格式
            cutoff_date_str = None
            if cutoff_datetime:
                if hasattr(cutoff_datetime, 'strftime'):
                    cutoff_date_str = cutoff_datetime.strftime('%Y-%m-%d')
                elif isinstance(cutoff_datetime, str):
                    cutoff_date_str = cutoff_datetime
            
            result = crawl_ptt_with_pool(
                name=politician_name,
                webdriver_pool=self.webdriver_pool,
                last_crawled_time=cutoff_date_str,  # 使用字串格式的日期
                max_threads=2  # PTT 使用適中線程數
            )
            
            if result:
                print(f"✅ PTT 爬取成功: {result}")
                return result
            else:
                print(f"⚠️  PTT 爬取無結果")
                return None
                
        except Exception as e:
            print(f"❌ PTT 爬取失敗: {e}")
            return None
    
    def _crawl_threads(self, politician_name, cutoff_datetime, headless):
        """爬取 Threads 資料 - 使用 WebDriver 池版本"""
        try:
            # 導入 Threads 爬蟲
            from thread_crawler import crawl_threads_with_pool
            
            print(f"🧵 開始爬取 Threads: {politician_name}")
            
            # 設定輸出目錄
            current_dir = os.path.dirname(os.path.abspath(__file__))
            output_dir = os.path.join(current_dir, 'data', 'threads')
            
            # 處理日期格式
            cutoff_date_str = None
            if cutoff_datetime:
                if hasattr(cutoff_datetime, 'strftime'):
                    cutoff_date_str = cutoff_datetime.strftime('%Y-%m-%d')
                elif isinstance(cutoff_datetime, str):
                    cutoff_date_str = cutoff_datetime
            
            result = crawl_threads_with_pool(
                name=politician_name,
                output_dir=output_dir,  # 添加缺少的 output_dir 參數
                webdriver_pool=self.webdriver_pool,
                last_crawled_time=cutoff_date_str,  # 使用字串格式的日期
                max_threads=2  # Threads 使用適中線程數
            )
            
            if result:
                print(f"✅ Threads 爬取成功: {result}")
                return result
            else:
                print(f"⚠️  Threads 爬取無結果")
                return None
                
        except Exception as e:
            print(f"❌ Threads 爬取失敗: {e}")
            return None
    
    def _crawl_facebook(self, politician_name, cutoff_datetime, headless):
        """爬取 Facebook 資料"""
        try:
            # 導入 Facebook 爬蟲
            from fb_crawler import crawl_facebook_with_pool
            
            print(f"📘 開始爬取 Facebook: {politician_name}")
            result = crawl_facebook_with_pool(
                name=politician_name,
                webdriver_pool=self.webdriver_pool,
                last_crawled_time=cutoff_datetime,
                max_threads=1  # Facebook 使用單線程避免限制
            )
            
            if result:
                print(f"✅ Facebook 爬取成功: {result}")
                return result
            else:
                print(f"⚠️  Facebook 爬取無結果")
                return None
                
        except Exception as e:
            print(f"❌ Facebook 爬取失敗: {e}")
            return None

    def __del__(self):
        """析構函數，確保資源清理"""
        try:
            if hasattr(self, 'webdriver_pool') and self.webdriver_pool:
                # WebDriver 池會自動管理清理
                pass
        except:
            pass

if __name__ == "__main__":
    # 測試程式
    crawler = MultiPlatformCrawler(max_webdrivers=3)
    
    # 測試單一立委的多平台爬取
    test_result = crawler.crawl_politician_all_platforms(
        politician_name="葉元之",
        cutoff_date_str="2025-01-01",
        platforms=['youtube', 'ptt', 'threads'],
        headless=False  # 除錯模式
    )
    
    print("\n" + "="*80)
    print("測試結果:")
    print(json.dumps(test_result, ensure_ascii=False, indent=2))
    print("="*80)