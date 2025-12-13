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

# 添加当前目录到路径
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)

# 导入必要的模块
try:
    from .ptt_crawler import crawl_ptt
    from .yt_crawler import crawl_youtube_comments, crawl_youtube_comments_with_pool
    from .thread_crawler import crawl_threads_all_in_one
    from .url_collector import collect_urls_for_legislator
    from .data_integrator import DataIntegrator
    from .gemini_analyzer import GeminiAnalyzer
    from ..final_processor import FinalProcessor
except ImportError:
    from ptt_crawler import crawl_ptt
    from yt_crawler import crawl_youtube_comments, crawl_youtube_comments_with_pool
    from thread_crawler import crawl_threads_all_in_one
    from url_collector import collect_urls_for_legislator
    from data_integrator import DataIntegrator
    from gemini_analyzer import GeminiAnalyzer
    from final_processor import FinalProcessor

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
                            target_type: str = "legislator", event_keywords: Dict[str, List[str]] = None) -> Dict:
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
                    future = executor.submit(self._crawl_ptt_platform, targets, days, target_type, skip_url_collection, event_keywords)
                elif platform == 'youtube':
                    future = executor.submit(self._crawl_youtube_platform, targets, days, target_type, skip_url_collection, event_keywords)
                elif platform == 'threads':
                    future = executor.submit(self._crawl_threads_platform, targets, days, target_type, skip_url_collection, event_keywords)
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

    def _crawl_ptt_platform(self, targets: List[str], days: int, target_type: str, skip_url_collection: bool = False) -> List[Dict]:
        """PTT 平台處理：批次並行收集URL + 順序處理每個政治人物爬取資料"""
        results = []
        
        self.logger.info(f"PTT: 開始處理 {len(targets)} 個目標...")
        
        # 1. 批次並行收集所有目標的 PTT URL
        if not skip_url_collection:
            self.logger.info("PTT: 批次並行收集所有目標的 URL...")
            self._collect_ptt_urls_batch_parallel(targets, days, target_type)
        
        # 2. 順序處理每個目標的資料爬取（保持原有邏輯）
        for i, target in enumerate(targets, 1):
            self.logger.info(f"PTT: 處理第 {i}/{len(targets)} 個目標: {target}")
            
            try:
                # 爬取該目標的 PTT 資料
                self.logger.info(f"PTT: 爬取 {target} 的資料...")
                result = crawl_ptt(name=target, num_threads=self.max_ptt_threads, skip_url_collection=True, target_type=target_type)
                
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

    def _crawl_youtube_platform(self, targets: List[str], days: int, target_type: str, skip_url_collection: bool = False, event_keywords: Dict[str, List[str]] = None) -> List[Dict]:
        """YouTube 平台處理：批次並行收集URL + 順序處理每個政治人物爬取資料"""
        results = []
        
        self.logger.info(f"YouTube: 開始處理 {len(targets)} 個目標...")
        
        # 1. 批次並行收集所有目標的 YouTube URL
        if not skip_url_collection:
            self.logger.info("YouTube: 批次並行收集所有目標的 URL...")
            self._collect_youtube_urls_batch_parallel(targets, days, target_type, event_keywords)
        
        # 2. 順序處理每個目標的資料爬取（保持原有邏輯）
        for i, target in enumerate(targets, 1):
            self.logger.info(f"YouTube: 處理第 {i}/{len(targets)} 個目標: {target}")

            try:
                # 爬取該目標的 YouTube 資料
                self.logger.info(f"YouTube: 爬取 {target} 的資料...")
                count = self._process_single_legislator_youtube(target, target_type)

                if count > 0:
                    results.append({
                        'legislator': target,
                        'platform': 'youtube',
                        'count': count,
                        'status': 'success'
                    })
                    self.logger.info(f"YouTube: {target} 完成 {count} 條資料")
                else:
                    self.logger.warning(f"YouTube: {target} 未獲取到資料")
                    results.append({
                        'legislator': target,
                        'platform': 'youtube',
                        'count': 0,
                        'status': 'no_data'
                    })
            except Exception as e:
                self.logger.error(f"YouTube: {target} 處理失敗: {e}")
                results.append({
                    'legislator': target,
                    'platform': 'youtube',
                    'count': 0,
                    'status': 'error',
                    'error': str(e)
                })
        
        self.logger.info(f"YouTube: 完成處理 {len(targets)} 個目標")
        return results
    
    def _crawl_threads_platform(self, targets: List[str], days: int, target_type: str, skip_url_collection: bool = False, event_keywords: Dict[str, List[str]] = None) -> List[Dict]:
        """Threads 平台處理：單一登入收集所有URL + 分批次並行爬取資料"""
        results = []
        driver = None
        
        self.logger.info(f"Threads: 開始處理 {len(targets)} 個目標...")
        
        try:
            # 1. 單一登入收集所有目標的 Threads URL
            if not skip_url_collection:
                self.logger.info("Threads: 單一登入收集所有目標的 URL...")
                driver = self._collect_threads_urls_single_login(targets, days, target_type)
            
            # 2. 分批次並行爬取資料
            self.logger.info("Threads: 分批次並行爬取資料...")
            batch_size = 3  # 每批次處理3個目標
            
            for i in range(0, len(targets), batch_size):
                batch_targets = targets[i:i + batch_size]
                batch_num = i // batch_size + 1
                total_batches = (len(targets) + batch_size - 1) // batch_size
                
                self.logger.info(f"Threads: 處理批次 {batch_num}/{total_batches}: {batch_targets}")
                
                # 批次內並行處理
                with ThreadPoolExecutor(max_workers=len(batch_targets)) as executor:
                    future_to_target = {}
                    for target in batch_targets:
                        future = executor.submit(self._crawl_threads_single_legislator, target, target_type)
                        future_to_target[future] = target
                    
                    for future in as_completed(future_to_target):
                        target = future_to_target[future]
                        try:
                            count = future.result()
                            if count > 0:
                                results.append({
                                    'legislator': target,
                                    'platform': 'threads',
                                    'count': count,
                                    'status': 'success'
                                })
                                self.logger.info(f"Threads: {target} 完成 {count} 條資料")
                            else:
                                self.logger.warning(f"Threads: {target} 未獲取到資料")
                                results.append({
                                    'legislator': target,
                                    'platform': 'threads',
                                    'count': 0,
                                    'status': 'no_data'
                                })
                        except Exception as e:
                            self.logger.error(f"Threads: {target} 處理失敗: {e}")
                            results.append({
                                'legislator': target,
                                'platform': 'threads',
                                'count': 0,
                                'status': 'error',
                                'error': str(e)
                            })
        
                self.logger.info(f"Threads: 批次 {batch_num}/{total_batches} 完成")
            
            self.logger.info(f"Threads: 完成處理 {len(targets)} 個目標")
                    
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
            # 關閉瀏覽器
            if driver:
                try:
                    self.logger.info("Threads: 關閉瀏覽器...")
                    driver.quit()
                    self.logger.info("Threads: 瀏覽器已關閉")
                except Exception as e:
                    self.logger.error(f"Threads: 關閉瀏覽器時出錯: {e}")
        
        return results

    def _crawl_threads_single_legislator(self, target: str, target_type: str) -> int:
        """爬取單一目標的 Threads 資料"""
        try:
            # 注意：URL 已經在 _collect_threads_urls_single_login 階段收集完成並保存到文件
            # 因此這裡應該跳過 URL 收集，直接讀取現有文件並爬取資料
            result = crawl_threads_all_in_one(name=target, target_type=target_type, skip_url_collection=True)
            if isinstance(result, dict) and result.get('success'):
                return result.get('count', 0)
            return 0
        except Exception as e:
            self.logger.error(f"Threads: 爬取 {target} 失敗: {e}")
            return 0

    def _collect_threads_urls_single_login(self, targets: List[str], days: int, target_type: str = "legislator"):
        """單一登入收集所有目標的 Threads URL - 優化版本"""
        try:
            from thread_crawler import initialize_driver, login_to_threads, search_in_threads, scrape_post_urls_with_time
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
            try:
                # 1. 建立單一 WebDriver
                self.logger.info("Threads: 建立 WebDriver...")
                driver = initialize_driver(headless=True, thread_id=1)

                # 2. 單一登入
                self.logger.info("Threads: 登入 Threads...")
                cookies = login_to_threads(driver, "a102358575@gmail.com", "A1B2C3D4E5F6G7H8I9")

                # 3. 批次收集所有目標的 URL
                all_results = {}
                for i, target in enumerate(targets, 1):
                    self.logger.info(f"Threads: 收集第 {i}/{len(targets)} 個目標: {target}")

                    try:
                        # 搜尋關鍵字
                        search_in_threads(driver, target)

                        # 收集 URL - 優化參數
                        keyword_urls = scrape_post_urls_with_time(
                            driver,
                            max_scroll_attempts=30,  # 從 100 減少到 30
                            cutoff_date=cutoff_date
                        )

                        if keyword_urls:
                            all_results[target] = keyword_urls
                            self.logger.info(f"Threads: {target} 收集到 {len(keyword_urls)} 個 URL")
                        else:
                            self.logger.warning(f"Threads: {target} 未收集到 URL")
                            all_results[target] = []

                    except Exception as e:
                        self.logger.error(f"Threads: {target} URL 收集失敗: {e}")
                        all_results[target] = []

                # 4. 保存所有結果到檔案
                self._save_threads_urls_to_files(all_results, target_type)

                self.logger.info(f"Threads: 完成收集 {len(targets)} 個目標的 URL")
                return driver

            except Exception as e:
                self.logger.error(f"Threads: 單一登入 URL 收集失敗: {e}")
                if driver:
                    try:
                        driver.quit()
                    except Exception:
                        pass
                return None

        except Exception as e:
            self.logger.error(f"Threads: URL收集失敗: {e}")
            return None

    def _save_threads_urls_to_files(self, all_results: Dict[str, List], target_type: str = "legislator"):
        """保存 Threads URL 到檔案"""
        try:
            import json
            current_dir = os.path.dirname(os.path.abspath(__file__))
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
                                         target_type: str = "legislator", event_keywords: Dict[str, List[str]] = None) -> Dict:
        """批次異步爬蟲 - 向後兼容函數"""
        return self.crawl_all_legislators(
            targets=legislators,
            days=days,
            platforms=platforms,
            process_only=False,
            skip_url_collection=skip_url_collection,
            url_collection_platforms=url_collection_platforms,
            target_type=target_type,
            event_keywords=event_keywords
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