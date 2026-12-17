#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
簡化爬蟲管理器
實現完整的數據流程：
🕷️ 三平台爬蟲收集 → 整合三平台資料(alldata) → 整理留言資料(user_data) → 🧠 Gemini分析 → 📄 crawler_data + final_data儲存 → 📊 統計處理 → 🗄️ legislators
"""

import os
import sys
import logging
import time
from typing import List, Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed

# Ensure absolute crawler imports work from backend/crawler and backend roots.
current_dir = os.path.dirname(os.path.abspath(__file__))
crawler_dir = os.path.dirname(current_dir)
CRAWLER_ROOT = crawler_dir
backend_dir = os.path.dirname(crawler_dir)
for path in (backend_dir, crawler_dir, current_dir):
    if path not in sys.path:
        sys.path.insert(0, path)

try:
    from crawler.ptt.ptt_crawler import crawl_ptt
    from crawler.yt.yt_crawler import crawl_youtube_comments, crawl_youtube_comments_with_pool
    from crawler.threads.thread_crawler import crawl_threads_all_in_one
    from crawler.pipeline.url_collector import collect_urls_for_legislator
    from crawler.pipeline.data_integrator import DataIntegrator
    from crawler.pipeline.gemini_analyzer import GeminiAnalyzer
    from crawler.pipeline.final_processor import FinalProcessor
except ImportError:
    from ptt.ptt_crawler import crawl_ptt
    from yt.yt_crawler import crawl_youtube_comments, crawl_youtube_comments_with_pool
    from threads.thread_crawler import crawl_threads_all_in_one
    from pipeline.url_collector import collect_urls_for_legislator
    from pipeline.data_integrator import DataIntegrator
    from pipeline.gemini_analyzer import GeminiAnalyzer
    from pipeline.final_processor import FinalProcessor

class SimpleCrawlerManager:
    """簡化爬蟲管理器"""
    
    def __init__(self):
        """初始化爬蟲管理器"""
        self.logger = self._setup_logger()
        self.max_ptt_threads = 8
        self.max_youtube_threads = 8
        
        # 初始化處理器
        self.data_integrator = DataIntegrator()
        self.gemini_analyzer = GeminiAnalyzer()
        self.final_data_processor = FinalProcessor()
        
        # 保存 Threads WebDriver 和 cookies，避免重複登入
        self._threads_driver = None
        self._threads_cookies = None
        
        self.logger.info("✅ 簡化爬蟲管理器初始化完成")

    def _setup_logger(self) -> logging.Logger:
        """設置日誌記錄器"""
        logger = logging.getLogger('SimpleCrawlerManager')
        logger.setLevel(logging.INFO)
        
        if not logger.handlers:
            handler = logging.StreamHandler()
            formatter = logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s')
            handler.setFormatter(formatter)
            logger.addHandler(handler)
        
        return logger
    
    def get_keywords_for_target(self, target: str) -> List[str]:
        """獲取目標的關鍵詞列表"""
        return [target]

    def crawl_all_legislators(self, targets: List[str], days: int = None, platforms: List[str] = None, 
                            process_only: bool = False, skip_url_collection: bool = False, 
                            use_proxy: bool = False, url_collection_platforms: List[str] = None, 
                            target_type: str = "legislator", event_keywords: Dict[str, List[str]] = None,
                            threads_urls: Dict[str, str] = None,
                            ptt_start_date: str = None, ptt_end_date: str = None,
                            full_reset: bool = True,
                            threads_batch_size: int = 5, threads_batch_rest_minutes: int = 30,
                            threads_resume: bool = True, threads_reset_state: bool = False) -> Dict:
        """
        執行完整的爬蟲流程 - 簡化版本

        Args:
            targets: 目標列表（立委、政治人物或事件）
            days: 爬取天數（None 表示爬取所有天數）
            platforms: 平台列表（資料爬取階段）
            process_only: 是否跳過爬蟲階段，直接執行數據處理
            skip_url_collection: 是否跳過URL收集階段，直接進行數據抓取
            use_proxy: 是否使用代理IP進行爬取（已棄用，保留參數兼容性）
            url_collection_platforms: URL收集平台列表
            target_type: 目標類型（legislator, politician, event）
            event_keywords: 事件關鍵詞字典

        Returns:
            Dict: 處理結果
        """
        self.logger.info(f"🚀 開始爬蟲流程: {len(targets)} 個目標, 平台: {platforms}")
        
        # 設置默認值
        if platforms is None:
            platforms = ['ptt', 'youtube', 'threads']
        if days is None:
            days = 30
        
        # 記錄目標類型
        self.logger.info(f"TARGET: 目標類型: {target_type}")

        if process_only:
            self.logger.info("SKIP: 跳過爬蟲階段，直接執行數據處理...")
            return self._process_data_only(targets, platforms, target_type)

        if full_reset:
            self.logger.info("🔄 全量重置模式：爬取前清除 data、href、processed（適用所有平台）")
            self._clear_local_data(targets, target_type, platforms)

        self.threads_batch_size = threads_batch_size
        self.threads_batch_rest_minutes = threads_batch_rest_minutes
        self.threads_resume = threads_resume
        if threads_reset_state:
            try:
                from crawler.threads.threads_state import reset_threads_crawl_state
            except ImportError:
                from crawler.threads.threads_state import reset_threads_crawl_state
            reset_threads_crawl_state(target_type)
            self.logger.info("Threads: 已重置斷點續傳狀態")

        # 並行爬蟲流程：所有平台同時處理
        self.logger.info("CRAWL: 開始並行爬蟲流程...")
        all_results = []
        
        # 並行處理所有平台
        with ThreadPoolExecutor(max_workers=len(platforms)) as executor:
            # 提交所有平台任務
            future_to_platform = {}
            for platform in platforms:
                self.logger.info(f"📝 提交 {platform} 平台任務...")
                
                if platform == 'ptt':
                    future = executor.submit(self._crawl_ptt_platform, targets, days, target_type, skip_url_collection, event_keywords, ptt_start_date, ptt_end_date, full_reset)
                elif platform == 'youtube':
                    future = executor.submit(self._crawl_youtube_platform, targets, days, target_type, skip_url_collection, event_keywords)
                elif platform == 'threads':
                    future = executor.submit(
                        self._crawl_threads_platform,
                        targets, days, target_type, skip_url_collection,
                        event_keywords, threads_urls,
                        batch_size=getattr(self, 'threads_batch_size', 5),
                        batch_rest_minutes=getattr(self, 'threads_batch_rest_minutes', 30),
                        resume=getattr(self, 'threads_resume', True)
                    )
                else:
                    self.logger.warning(f"不支援的平台: {platform}")
                    continue
                
                future_to_platform[future] = platform
            
            # 等待所有平台完成
            for future in as_completed(future_to_platform):
                platform = future_to_platform[future]
                try:
                    platform_results = future.result()
                    all_results.extend(platform_results)
                    self.logger.info(f"✅ {platform} 平台完成，處理了 {len(platform_results)} 個結果")
                except Exception as e:
                    self.logger.error(f"❌ {platform} 平台處理失敗: {e}")
                    # 添加錯誤結果
                    for target in targets:
                        all_results.append({
                            'legislator': target,
                            'platform': platform,
                            'count': 0,
                            'status': 'error',
                            'error': str(e)
                        })

        # 階段3-6: 数据处理流程
        return self._complete_data_processing(targets, platforms, all_results, target_type)

    def _crawl_ptt_platform(self, targets: List[str], days: int, target_type: str, skip_url_collection: bool = False, event_keywords=None,
                            ptt_start_date: str = None, ptt_end_date: str = None, full_reset: bool = True) -> List[Dict]:
        """PTT 平台處理：批次並行收集URL + 順序處理每個政治人物爬取資料"""
        results = []
        
        self.logger.info(f"PTT: 開始處理 {len(targets)} 個目標...")
        if ptt_start_date or ptt_end_date:
            self.logger.info(f"PTT: 日期範圍 {ptt_start_date or '不限'} ~ {ptt_end_date or '不限'}")
        
        # 1. 批次並行收集所有目標的 PTT URL（full_reset 時強制重新收集）
        if not skip_url_collection or full_reset:
            self.logger.info("PTT: 批次並行收集所有目標的 URL...")
            self._collect_ptt_urls_batch_parallel(targets, days, target_type)
        
        # 2. 順序處理每個目標的資料爬取
        for i, target in enumerate(targets, 1):
            self.logger.info(f"PTT: 處理第 {i}/{len(targets)} 個目標: {target}")
            
            try:
                self.logger.info(f"PTT: 爬取 {target} 的資料...")
                result = crawl_ptt(name=target, num_threads=self.max_ptt_threads, skip_url_collection=skip_url_collection and not full_reset,
                                  target_type=target_type, last_crawled_time=ptt_start_date, end_crawled_time=ptt_end_date)
                
                if isinstance(result, dict) and result.get('success'):
                    count = result.get('count', 0)
                    results.append({
                        'legislator': target,
                        'platform': 'ptt',
                        'count': count,
                        'status': 'success'
                    })
                    self.logger.info(f"PTT: {target} 完成 {count} 條資料")
                else:
                    self.logger.warning(f"PTT: {target} 未獲取到資料")
                    results.append({
                        'legislator': target,
                        'platform': 'ptt',
                        'count': 0,
                        'status': 'no_data'
                    })
                    
            except Exception as e:
                self.logger.error(f"PTT: {target} 處理失敗: {e}")
                results.append({
                    'legislator': target,
                    'platform': 'ptt',
                    'count': 0,
                    'status': 'error',
                    'error': str(e)
                })
        
        self.logger.info(f"PTT: 完成處理 {len(targets)} 個目標")
        return results

    def _clear_local_data(self, targets: List[str], target_type: str, platforms: List[str]) -> None:
        """清除指定目標的 data、href、processed（適用所有平台）"""
        current_dir = CRAWLER_ROOT
        processed_dir = os.path.join(current_dir, "processed")

        platform_paths = {
            "ptt": (("data", "ptt", target_type), ("href", "ptt")),
            "youtube": (("data", "youtube", target_type), ("href", "youtube", target_type)),
            "threads": (("data", "threads", target_type), ("href", "threads", target_type)),
            "facebook": (("data", "facebook", target_type), ("href", "facebook", target_type)),
        }

        for platform in platforms:
            if platform not in platform_paths:
                continue
            data_parts, href_parts = platform_paths[platform]
            data_dir = os.path.join(current_dir, *data_parts)
            href_dir = os.path.join(current_dir, *href_parts)
            for target in targets:
                data_file = os.path.join(data_dir, f"{target}.json")
                href_file = os.path.join(href_dir, f"{target}.json")
                for fp in [data_file, href_file]:
                    if os.path.exists(fp):
                        try:
                            os.remove(fp)
                            self.logger.info(f"已清除 {platform} {fp}")
                        except Exception as e:
                            self.logger.warning(f"清除 {fp} 失敗: {e}")

        subdirs = ["alldata", "user_data", "final_data"]
        for target in targets:
            for subdir in subdirs:
                subdir_path = os.path.join(processed_dir, subdir)
                if not os.path.exists(subdir_path):
                    continue
                target_file = None
                target_type_dir = os.path.join(subdir_path, target_type)
                if os.path.exists(target_type_dir):
                    potential = os.path.join(target_type_dir, f"{target}.json")
                    if os.path.exists(potential):
                        target_file = potential
                if target_file is None:
                    potential = os.path.join(subdir_path, f"{target}.json")
                    if os.path.exists(potential):
                        target_file = potential
                if target_file:
                    try:
                        os.remove(target_file)
                        self.logger.info(f"已清除 processed {target_file}")
                    except Exception as e:
                        self.logger.warning(f"清除 processed {target_file} 失敗: {e}")

    def _crawl_youtube_platform(self, targets: List[str], days: int, target_type: str, skip_url_collection: bool = False, event_keywords: Dict[str, List[str]] = None) -> List[Dict]:
        """YouTube 平台處理：批次並行收集URL + 批次並行處理每個政治人物爬取資料"""
        results = []
        
        self.logger.info(f"YouTube: 開始處理 {len(targets)} 個目標...")
        
        # 1. 批次並行收集所有目標的 YouTube URL
        if not skip_url_collection:
            self.logger.info("YouTube: 批次並行收集所有目標的 URL...")
            self._collect_youtube_urls_batch_parallel(targets, days, target_type, event_keywords)
        
        # 2. 批次並行處理每個目標的資料爬取
        self.logger.info(f"YouTube: 批次並行爬取 {len(targets)} 個目標的資料...")
        from concurrent.futures import ThreadPoolExecutor, as_completed
        
        def process_target(target):
            """處理單一目標的爬取"""
            try:
                self.logger.info(f"YouTube: 開始爬取 {target} 的資料...")
                count = self._process_single_legislator_youtube(target, target_type)
                
                if count > 0:
                    self.logger.info(f"YouTube: {target} 完成 {count} 條資料")
                    return {
                        'legislator': target,
                        'platform': 'youtube',
                        'count': count,
                        'status': 'success'
                    }
                else:
                    self.logger.warning(f"YouTube: {target} 未獲取到資料")
                    return {
                        'legislator': target,
                        'platform': 'youtube',
                        'count': 0,
                        'status': 'no_data'
                    }
            except Exception as e:
                self.logger.error(f"YouTube: {target} 處理失敗: {e}")
                return {
                    'legislator': target,
                    'platform': 'youtube',
                    'count': 0,
                    'status': 'error',
                    'error': str(e)
                }
        
        # 使用 ThreadPoolExecutor 並行處理所有目標
        max_workers = min(len(targets), 3)  # 最多3個並行（避免過多瀏覽器實例）
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_target = {
                executor.submit(process_target, target): target 
                for target in targets
            }
            
            for future in as_completed(future_to_target):
                target = future_to_target[future]
                try:
                    result = future.result()
                    results.append(result)
                except Exception as e:
                    self.logger.error(f"YouTube: {target} 處理異常: {e}")
                    results.append({
                        'legislator': target,
                        'platform': 'youtube',
                        'count': 0,
                        'status': 'error',
                        'error': str(e)
                    })
        
        self.logger.info(f"YouTube: 完成處理 {len(targets)} 個目標")
        return results
    
    def _crawl_threads_platform(self, targets: List[str], days: int, target_type: str, skip_url_collection: bool = False, event_keywords: Dict[str, List[str]] = None, threads_urls: Dict[str, str] = None, batch_size: int = 5, batch_rest_minutes: int = 30, resume: bool = True) -> List[Dict]:
        """Threads 平台處理：單一登入收集所有URL + 分批次並行爬取資料
        
        Args:
            targets: 目標列表
            days: 爬取天數
            target_type: 目標類型
            skip_url_collection: 是否跳過 URL 收集
            event_keywords: 事件關鍵字（用於搜尋，已棄用，改用 threads_urls）
            threads_urls: Threads 個人檔案 username 字典 {target: username}
        """
        results = []
        driver = None
        
        self.logger.info(f"Threads: 開始處理 {len(targets)} 個目標...")
        
        try:
            if not skip_url_collection:
                self.logger.info("Threads: 單一登入收集所有目標的 URL（支援斷點續傳）...")
                driver = self._collect_threads_urls_single_login(targets, days, target_type, event_keywords, threads_urls, resume=resume)
            
            try:
                from crawler.threads.threads_state import get_pending_for_content_crawl, mark_content_crawl_done
            except ImportError:
                from crawler.threads.threads_state import get_pending_for_content_crawl, mark_content_crawl_done
            to_crawl = get_pending_for_content_crawl(targets, target_type) if resume else targets
            if not to_crawl:
                self.logger.info("Threads: 所有目標的內容已爬取完成（斷點續傳）")
            else:
                self.logger.info(f"Threads: 待爬取 {len(to_crawl)} 個目標，分 {max(1, (len(to_crawl) + batch_size - 1) // batch_size)} 批執行")
            
            batches = [to_crawl[i:i + batch_size] for i in range(0, len(to_crawl), batch_size)]
            
            try:
                from crawler.threads.thread_crawler import crawl_threads_content_multithreaded
            except ImportError:
                self.logger.error("Threads: 無法導入 crawl_threads_content_multithreaded")
                for target in to_crawl:
                    results.append({
                        'legislator': target,
                        'platform': 'threads',
                        'count': 0,
                        'status': 'error',
                        'error': 'thread_crawler.py 文件需要恢復'
                    })
                return results
            
            import os
            current_dir = CRAWLER_ROOT
            data_dir = os.path.join(current_dir, "data", "threads", target_type)
            os.makedirs(data_dir, exist_ok=True)
            
            for batch_idx, batch in enumerate(batches, 1):
                if batch_idx > 1 and batch_rest_minutes > 0:
                    self.logger.info(f"Threads: 批次間休息 {batch_rest_minutes} 分鐘...")
                    time.sleep(batch_rest_minutes * 60)
                self.logger.info(f"Threads: 執行第 {batch_idx}/{len(batches)} 批（{len(batch)} 人）")
                for target in batch:
                    try:
                        self.logger.info(f"Threads: 開始爬取 {target} 的資料...")
                        href_dir = os.path.join(current_dir, "href", "threads", target_type)
                        href_file = os.path.join(href_dir, f"{target}.json")
                        if not os.path.exists(href_file):
                            self.logger.warning(f"Threads: {target} 沒有 URL 文件，跳過")
                            results.append({
                                'legislator': target,
                                'platform': 'threads',
                                'count': 0,
                                'status': 'no_urls'
                            })
                            continue
                        post_count = crawl_threads_content_multithreaded(
                            target=target,
                            target_type=target_type,
                            cookies=self._threads_cookies,
                            num_threads=3,
                            data_dir=data_dir
                        )
                        if post_count > 0:
                            results.append({
                                'legislator': target,
                                'platform': 'threads',
                                'count': post_count,
                                'status': 'success'
                            })
                            mark_content_crawl_done(target, target_type)
                            self.logger.info(f"Threads: {target} 完成 {post_count} 條資料")
                        else:
                            results.append({
                                'legislator': target,
                                'platform': 'threads',
                                'count': 0,
                                'status': 'no_data'
                            })
                            self.logger.warning(f"Threads: {target} 未獲取到資料")
                    except Exception as e:
                        self.logger.error(f"Threads: {target} 處理失敗: {e}")
                        import traceback
                        self.logger.error(traceback.format_exc())
                        results.append({
                            'legislator': target,
                            'platform': 'threads',
                            'count': 0,
                            'status': 'error',
                            'error': str(e)
                        })
            
            self.logger.info(f"Threads: 完成處理 {len(to_crawl)} 個目標")
                    
        except Exception as e:
            self.logger.error(f"Threads: 處理失敗: {e}")
            # 如果失敗，為所有目標添加錯誤結果
            for target in targets:
                results.append({
                    'legislator': target,
                    'platform': 'threads',
                    'count': 0,
                    'status': 'error',
                    'error': str(e)
                })
        
        finally:
            # 關閉瀏覽器（在所有資料爬取完成後才關閉）
            if self._threads_driver:
                try:
                    self.logger.info("Threads: 關閉瀏覽器（所有爬取任務完成）...")
                    self._threads_driver.quit()
                    self.logger.info("Threads: 瀏覽器已關閉")
                    self._threads_driver = None
                    self._threads_cookies = None
                except Exception as e:
                    self.logger.error(f"Threads: 關閉瀏覽器時出錯: {e}")
        
        return results

    def _crawl_threads_single_legislator(self, target: str, target_type: str) -> int:
        """爬取單一目標的 Threads 資料（重用已登入的 WebDriver 和 cookies）"""
        try:
            # 注意：URL 已經在 _collect_threads_urls_single_login 階段收集完成並保存到文件
            # 因此這裡應該跳過 URL 收集，直接讀取現有文件並爬取資料
            # 🔥 重用已登入的 WebDriver 和 cookies，避免重複登入
            result = crawl_threads_all_in_one(
                name=target, 
                target_type=target_type, 
                skip_url_collection=True,
                ext_driver=self._threads_driver,  # 重用已登入的 WebDriver
                ext_cookies=self._threads_cookies  # 重用已登入的 cookies
            )
            if isinstance(result, dict) and result.get('success'):
                return result.get('count', 0)
            return 0
        except Exception as e:
            self.logger.error(f"Threads: 爬取 {target} 失敗: {e}")
            return 0

    def _collect_threads_urls_single_login(self, targets: List[str], days: int, target_type: str = "legislator", event_keywords: Dict[str, List[str]] = None, threads_urls: Dict[str, str] = None, resume: bool = True):
        """單一登入收集所有目標的 Threads URL - 優化版本（支援直接從個人檔案抓取）
        
        Args:
            targets: 目標列表
            days: 爬取天數
            target_type: 目標類型
            event_keywords: 事件關鍵字（已棄用，改用 threads_urls）
            threads_urls: Threads 個人檔案 username 字典 {target: username}
        """
        try:
            from crawler.threads.thread_crawler import initialize_driver, login_to_threads, scrape_posts_from_profile, THREADS_EMAIL, THREADS_PASSWORD
            import json
            import os

            self.logger.info("Threads: 使用單一登入策略收集所有目標的URL...")

            # 計算截止日期
            cutoff_date = None
            if days is not None and days > 0:
                from datetime import datetime, timedelta
                cutoff_date = (datetime.now() - timedelta(days=days)).strftime('%Y-%m-%d')
                self.logger.info(f"Threads: 截止日期: {cutoff_date}")

            driver = None
            cookies = None
            try:
                # 1. 檢查是否已有已登入的 WebDriver（重用）
                if hasattr(self, '_threads_driver') and self._threads_driver:
                    # 檢查 driver 是否仍然有效（未被關閉）
                    try:
                        # 嘗試訪問一個屬性來檢查 driver 是否有效
                        _ = self._threads_driver.current_url
                        self.logger.info("Threads: 重用已登入的 WebDriver...")
                        driver = self._threads_driver
                        cookies = self._threads_cookies
                    except Exception:
                        # driver 已失效，需要重新創建
                        self.logger.warning("Threads: 已保存的 WebDriver 已失效，重新創建...")
                        self._threads_driver = None
                        self._threads_cookies = None
                        driver = None
                
                # 2. 如果沒有可用的 driver，創建新的
                if not driver:
                    # 建立新的 WebDriver
                    self.logger.info("Threads: 建立 WebDriver...")
                    driver = initialize_driver(headless=True, thread_id=1)

                    # 單一登入
                    self.logger.info("Threads: 登入 Threads...")
                    cookies = login_to_threads(driver, THREADS_EMAIL, THREADS_PASSWORD)

                try:
                    from crawler.threads.threads_state import get_pending_for_url_collection, mark_url_collection_done
                except ImportError:
                    from crawler.threads.threads_state import get_pending_for_url_collection, mark_url_collection_done
                to_process = get_pending_for_url_collection(targets, target_type) if resume else targets
                if not to_process:
                    self.logger.info("Threads: 所有目標的 URL 已收集完成（斷點續傳）")
                all_results = {}
                for target_idx, target in enumerate(to_process, 1):
                    self.logger.info(f"Threads: 收集第 {target_idx}/{len(targets)} 個目標: {target}")

                    try:
                        target_urls = []
                        
                        # 🔥 優先使用 threads_urls（直接從個人檔案抓取）
                        if threads_urls and target in threads_urls:
                            username = threads_urls[target]
                            self.logger.info(f"📱 Threads: {target} 將直接從個人檔案抓取: @{username}")
                            
                            # 直接從個人檔案抓取貼文
                            profile_urls = scrape_posts_from_profile(driver, username, cutoff_date=cutoff_date)
                            if profile_urls:
                                # profile_urls 是字典列表，格式: [{"url": "...", "time": "..."}, ...]
                                target_urls = profile_urls
                                self.logger.info(f"✅ Threads: {target} 從個人檔案抓取到 {len(target_urls)} 個 URL")
                            else:
                                self.logger.warning(f"⚠️ Threads: {target} 從個人檔案未抓取到 URL")
                        else:
                            # 沒有 threads_urls，使用關鍵字搜尋（向後兼容）
                            keywords = None
                            if event_keywords and target in event_keywords:
                                keywords = event_keywords[target]
                                self.logger.info(f"🔍 Threads: {target} 將使用關鍵字搜尋: {keywords}")
                            
                            if keywords and len(keywords) > 0:
                                search_terms = keywords
                                self.logger.info(f"🔍 Threads: {target} 使用關鍵字搜尋: {search_terms}")
                            else:
                                search_terms = [target]
                                self.logger.info(f"🔍 Threads: {target} 使用立委名稱搜尋: {search_terms}")
                            
                            # 使用 Pydoll 關鍵字搜尋（取代 Selenium search_in_threads + scrape_post_urls_with_time）
                            try:
                                from crawler.threads.threads_pydoll import collect_threads_urls_pydoll_sync
                                import os
                                threads_email = os.environ.get("THREADS_EMAIL")
                                threads_password = os.environ.get("THREADS_PASSWORD")
                                keyword_urls = collect_threads_urls_pydoll_sync(
                                    search_terms=search_terms,
                                    cutoff_date=cutoff_date,
                                    max_scrolls_per_search=30,
                                    threads_email=threads_email,
                                    threads_password=threads_password,
                                    headless=True,
                                )
                                if keyword_urls:
                                    target_urls.extend(keyword_urls)
                                    self.logger.info(f"Threads: Pydoll 搜尋收集到 {len(keyword_urls)} 個 URL")
                                else:
                                    self.logger.warning(f"Threads: Pydoll 搜尋未收集到 URL")
                            except ImportError as e:
                                self.logger.warning(f"Threads: Pydoll 未安裝，改用 Selenium 搜尋: {e}")
                                from crawler.threads.thread_crawler import search_in_threads, scrape_post_urls_with_time
                                for search_term in search_terms:
                                    self.logger.info(f"Threads: 搜尋關鍵字: {search_term}")
                                    search_in_threads(driver, search_term)
                                    keyword_urls = scrape_post_urls_with_time(
                                        driver,
                                        max_scroll_attempts=30,
                                        cutoff_date=cutoff_date,
                                    )
                                    if keyword_urls:
                                        target_urls.extend(keyword_urls)
                                        self.logger.info(f"Threads: 關鍵字 '{search_term}' 收集到 {len(keyword_urls)} 個 URL")

                        # 去重複（如果是字典列表，需要特殊處理）
                        if target_urls:
                            if isinstance(target_urls[0], dict):
                                # 字典列表，使用 url 欄位去重
                                seen_urls = set()
                                unique_urls = []
                                for item in target_urls:
                                    url = item.get('url') if isinstance(item, dict) else item
                                    if url and url not in seen_urls:
                                        seen_urls.add(url)
                                        unique_urls.append(item)
                                target_urls = unique_urls
                            else:
                                # 字串列表
                                target_urls = list(set(target_urls))
                        
                        if target_urls:
                            all_results[target] = target_urls
                            self.logger.info(f"Threads: {target} 總共收集到 {len(target_urls)} 個唯一 URL")
                        else:
                            self.logger.warning(f"Threads: {target} 未收集到 URL")
                            all_results[target] = []

                        self._save_threads_urls_to_files({target: all_results.get(target, [])}, target_type)
                        mark_url_collection_done(target, target_type)

                    except Exception as e:
                        self.logger.error(f"Threads: {target} URL 收集失敗: {e}")
                        all_results[target] = []

                self._save_threads_urls_to_files(all_results, target_type)

                # 5. 保存 driver 和 cookies 供後續資料爬取階段使用（避免重複登入）
                self._threads_driver = driver
                self._threads_cookies = cookies
                self.logger.info(f"Threads: 完成收集 {len(targets)} 個目標的 URL，已保存 WebDriver 和 cookies 供後續使用")

                return driver

            except Exception as e:
                self.logger.error(f"Threads: 單一登入 URL 收集失敗: {e}")
                if driver:
                    try:
                        driver.quit()
                    except Exception:
                        pass
                # 清除保存的 driver 和 cookies
                self._threads_driver = None
                self._threads_cookies = None
                return None

        except Exception as e:
            self.logger.error(f"Threads: URL收集失敗: {e}")
            return None

    def _save_threads_urls_to_files(self, all_results: Dict[str, List], target_type: str = "legislator"):
        """保存 Threads URL 到檔案"""
        try:
            import json
            current_dir = CRAWLER_ROOT
            href_dir = os.path.join(current_dir, "href", "threads", target_type)
            os.makedirs(href_dir, exist_ok=True)
            
            for target, urls in all_results.items():
                if urls:
                    href_file_path = os.path.join(href_dir, f"{target}.json")
                    with open(href_file_path, 'w', encoding='utf-8') as f:
                        json.dump(urls, f, ensure_ascii=False, indent=2)
                    self.logger.info(f"Threads: 保存 {target} 的 {len(urls)} 個 URL 到 {href_file_path}")
        except Exception as e:
            self.logger.error(f"Threads: 保存 URL 檔案失敗: {e}")

    def _collect_ptt_urls_batch_parallel(self, targets: List[str], days: int, target_type: str = "legislator") -> None:
        """批次並行收集所有目標的 PTT URL"""
        try:
            self.logger.info(f"PTT: 開始批次並行收集 {len(targets)} 個目標的 URL...")
            
            # 使用 ThreadPoolExecutor 並行收集 URL
            with ThreadPoolExecutor(max_workers=3) as executor:  # 3個並行執行緒（PTT 較慢）
                future_to_target = {}
                
                # 提交所有 URL 收集任務
                for target in targets:
                    future = executor.submit(
                        collect_urls_for_legislator,
                        legislator=target,
                        platform='ptt',
                        days=days,
                        keywords=None,
                        target_type=target_type
                    )
                    future_to_target[future] = target
                
                # 等待所有任務完成並記錄結果
                for future in as_completed(future_to_target):
                    target = future_to_target[future]
                    try:
                        url_count = future.result()
                        self.logger.info(f"PTT: {target} 收集到 {url_count} 個 URL")
                    except Exception as e:
                        self.logger.error(f"PTT: {target} URL 收集失敗: {e}")
            
            self.logger.info("PTT: 批次並行 URL 收集完成")
            
        except Exception as e:
            self.logger.error(f"PTT: 批次並行 URL 收集失敗: {e}")

    def _collect_youtube_urls_batch_parallel(self, targets: List[str], days: int, target_type: str = "legislator", event_keywords: Dict[str, List[str]] = None) -> None:
        """批次並行收集所有目標的 YouTube URL（支援事件關鍵字）"""
        try:
            self.logger.info(f"YouTube: 開始批次並行收集 {len(targets)} 個目標的 URL...")
            
            # 使用 ThreadPoolExecutor 並行收集 URL
            with ThreadPoolExecutor(max_workers=5) as executor:  # 5個並行執行緒
                future_to_target = {}
                
                # 提交所有 URL 收集任務
                for target in targets:
                    # 獲取該目標的關鍵字列表
                    keywords = None
                    if event_keywords and target in event_keywords:
                        keywords = event_keywords[target]
                        self.logger.info(f"🔍 YouTube: {target} 將使用關鍵字: {keywords}")
                    
                    future = executor.submit(
                        collect_urls_for_legislator,
                        legislator=target,
                        platform='youtube',
                        days=days,
                        keywords=keywords,  # 傳遞事件關鍵字
                        target_type=target_type
                    )
                    future_to_target[future] = target
                
                # 等待所有任務完成並記錄結果
                for future in as_completed(future_to_target):
                    target = future_to_target[future]
                    try:
                        url_count = future.result()
                        self.logger.info(f"YouTube: {target} 收集到 {url_count} 個 URL")
                    except Exception as e:
                        self.logger.error(f"YouTube: {target} URL 收集失敗: {e}")
            
            self.logger.info("YouTube: 批次並行 URL 收集完成")
            
        except Exception as e:
            self.logger.error(f"YouTube: 批次並行 URL 收集失敗: {e}")

    def _process_single_legislator_youtube(self, target: str, target_type: str = "legislator", use_pool: bool = True) -> int:
        """處理單一目標的 YouTube 資料 - 使用多執行緒 pool（預設啟用）
        
        Args:
            target: 目標名稱
            target_type: 目標類型
            use_pool: 是否使用多執行緒 pool（預設 True，使用瀏覽器池重用瀏覽器實例）
        """
        try:
            if use_pool:
                # 使用多執行緒 pool 版本（預設）- 使用瀏覽器池重用瀏覽器實例
                # 重點：瀏覽器池會重用瀏覽器，不會每個執行緒都建立新瀏覽器
                result = crawl_youtube_comments_with_pool(name=target, target_type=target_type, max_threads=3)
            else:
                # 使用單執行緒重用瀏覽器版本（備用選項）
                result = crawl_youtube_comments(name=target, headless=True, target_type=target_type)
            
            if isinstance(result, list):
                return len(result)
            return 0
        except Exception as e:
            self.logger.error(f"YouTube: 處理 {target} 失敗: {e}")
            return 0

    def _process_data_only(self, targets: List[str], platforms: List[str], target_type: str = "legislator") -> Dict:
        """只處理數據，不進行爬蟲"""
        self.logger.info("PROCESS: 開始數據處理階段...")
        
        try:
            # 數據整合 - 暫時跳過
            self.logger.info("INTEGRATE: 數據整合暫時跳過...")
            integration_result = {'success': True, 'message': '數據整合暫時跳過'}
            
            # Gemini 分析 - 暫時跳過
            self.logger.info("ANALYZE: Gemini 分析暫時跳過...")
            analysis_result = {'success': True, 'message': 'Gemini 分析暫時跳過'}
            
            # 最終數據處理 - 暫時跳過
            self.logger.info("FINAL: 最終數據處理暫時跳過...")
            final_result = {'success': True, 'message': '最終數據處理暫時跳過'}
            
            # 統計處理 - 暫時跳過
            self.logger.info("STATS: 統計處理暫時跳過...")
            stats_result = {'success': True, 'message': '統計處理暫時跳過'}
            
            return {
                'success': True,
                'integration': integration_result,
                'analysis': analysis_result,
                'final': final_result,
                'statistics': stats_result,
                'message': '數據處理完成'
            }
                
        except Exception as e:
            self.logger.error(f"PROCESS: 數據處理失敗: {e}")
            # 必須在 except 內回傳：離開 except 後 e 會被刪除
            return {
                'success': False,
                'error': str(e),
                'message': '數據處理失敗'
            }

    def _complete_data_processing(self, targets: List[str], platforms: List[str], crawl_results: List[Dict], target_type: str = "legislator") -> Dict:
        """完成數據處理流程
        
        注意：在異步模式下，這些步驟會由 main.py 的異步處理流程執行。
        此處僅標記爬蟲階段完成，實際的數據整合、Gemini分析等步驟會由異步流程處理。
        """
        self.logger.info("COMPLETE: 爬蟲階段完成，等待異步處理流程執行數據整合和分析...")
        
        try:
            # 數據整合 - 由異步處理流程執行
            self.logger.info("INTEGRATE: 數據整合將由異步處理流程執行...")
            integration_result = {'success': True, 'message': '數據整合將由異步處理流程執行'}
            
            # Gemini 分析 - 由異步處理流程執行
            self.logger.info("ANALYZE: Gemini 分析將由異步處理流程執行...")
            analysis_result = {'success': True, 'message': 'Gemini 分析將由異步處理流程執行'}
            
            # 最終數據處理 - 由異步處理流程執行
            self.logger.info("FINAL: 最終數據處理將由異步處理流程執行...")
            final_result = {'success': True, 'message': '最終數據處理將由異步處理流程執行'}
            
            # 統計處理 - 由異步處理流程執行
            self.logger.info("STATS: 統計處理將由異步處理流程執行...")
            stats_result = {'success': True, 'message': '統計處理將由異步處理流程執行'}
            
            # 計算成功統計
            success_count = sum(1 for result in crawl_results if result.get('status') == 'success')
            total_crawled = sum(result.get('count', 0) for result in crawl_results)
            
            self.logger.info(f"🎉 爬蟲完成: 成功 {success_count}/{len(targets)} 個目標，總共 {total_crawled} 條數據")
            
            return {
                'success': True,
                'crawl_results': crawl_results,
                'integration': integration_result,
                'analysis': analysis_result,
                'final': final_result,
                'statistics': stats_result,
                'total_legislators': len(targets),
                'success_count': success_count,
                'total_crawled': total_crawled,
                'message': f'爬蟲完成: 成功 {success_count}/{len(targets)} 個目標'
            }
            
        except Exception as e:
            self.logger.error(f"COMPLETE: 數據處理失敗: {e}")
            return {
                'success': False,
                'error': str(e),
                'crawl_results': crawl_results,
                'message': '數據處理失敗'
            }

    def crawl_all_legislators_batch_async(self, legislators: List[str], days: int = None, platforms: List[str] = None, 
                                         skip_url_collection: bool = False, url_collection_platforms: List[str] = None, 
                                         target_type: str = "legislator", event_keywords: Dict[str, List[str]] = None,
                                         ptt_start_date: str = None, ptt_end_date: str = None,
                                         full_reset: bool = True) -> Dict:
        """批次異步爬蟲 - 向後兼容函數"""
        return self.crawl_all_legislators(
            targets=legislators,
            days=days,
            platforms=platforms,
            process_only=False,
            skip_url_collection=skip_url_collection,
            url_collection_platforms=url_collection_platforms,
            target_type=target_type,
            event_keywords=event_keywords,
            ptt_start_date=ptt_start_date,
            ptt_end_date=ptt_end_date,
            full_reset=full_reset
        )

    def crawl_only(self, targets: List[str], days: int = None, platforms: List[str] = None, 
                   target_type: str = "legislator", event_keywords: Dict[str, List[str]] = None) -> Dict:
        """只進行爬蟲，不進行數據處理"""
        return self.crawl_all_legislators(
            targets=targets,
            days=days,
            platforms=platforms,
            process_only=False,
            skip_url_collection=False,
            target_type=target_type,
            event_keywords=event_keywords
        )

def main():
    """主函數"""
    manager = SimpleCrawlerManager()
    
    # 測試用目標
    test_targets = ["鄭麗文", "郝龍斌", "張亞中"]
    test_platforms = ["ptt", "youtube", "threads"]
    
    result = manager.crawl_all_legislators(
        targets=test_targets,
        days=7,
        platforms=test_platforms,
        target_type="politician"
    )
    
    print(f"爬蟲結果: {result}")

if __name__ == "__main__":
    main()