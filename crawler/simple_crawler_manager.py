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
from threading import Lock, Event
import random # 新增导入

# 添加当前目录到路径
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)

# 导入爬虫函数
try:
    # 嘗試相對導入（當作為模組使用時）
    from .ptt_crawler import crawl_ptt
    from .yt_crawler import crawl_youtube_comments, crawl_youtube_comments_with_pool
    from .thread_crawler import crawl_threads_all_in_one
    from .url_collector import collect_urls_for_legislator
except ImportError as e:
    print(f"WARNING: 相對導入失敗: {e}")
    # 回退到絕對導入（當直接運行時）
    try:
        from ptt_crawler import crawl_ptt
        from yt_crawler import crawl_youtube_comments, crawl_youtube_comments_with_pool
        from thread_crawler import crawl_threads_all_in_one
        from url_collector import collect_urls_for_legislator
    except ImportError as e2:
        print(f"ERROR: 絕對導入也失敗: {e2}")
        raise

# 导入数据处理模块
try:
    from data_integrator import DataIntegrator
except ImportError as e:
    print(f"WARNING: 部分模块导入失败: {e}")

logger = logging.getLogger(__name__)

class SimpleCrawlerManager:
    """簡化爬蟲管理器 - 超级优化YouTube爬取速度"""
    
    def __init__(self):
        self.logger = logging.getLogger(__name__)
        self.crawler_functions = {
            'youtube': crawl_youtube_comments,
            'ptt': crawl_ptt,
            'threads': crawl_threads_all_in_one
        }
        
        # OPTIMIZE: 优化配置 - 平衡效能與資源使用
        self.max_url_workers = 6  # URL收集執行緒數 (適中)
        self.max_webdriver_instances = 6  # WebDriver實例數 (與YouTube執行緒匹配)
        self.max_ptt_threads = 6  # PTT執行緒數
        
        # 多关键字配置
        self.event_keywords = {
            "普發10000": [
                "普發10000",
                "普發一萬",
                "普發現金",
                "現金發放",
                "10000元",
                "一萬元",
                "特別預算",
                "5700億",
                "卓榮泰",
                "行政院"
            ]
        }
        
        # 批次處理配置
        self.legislator_batch_size = 15  # 每批處理的立委數量（增加批次大小，但保持順序處理）
        self.batch_lock = Lock()  # 批次鎖，確保資料處理串行
        self.current_batch_id = 0  # 當前批次ID
        self.batch_completion_events = {}  # 批次完成事件
        self.max_youtube_threads = 6  # YouTube執行緒數 (與WebDriver實例數匹配)
        self.max_retries = 3  # 最大重試次數
        
        # MONITOR: 线程健康监控配置
        self.thread_health_check_interval = 60  # 每60秒检查一次线程健康
        self.max_thread_duration = 300  # 单个线程最大运行时间（5分钟）
        self.stuck_thread_threshold = 2  # 卡住线程阈值，超过此数量就替换代理
        
        # YOUTUBE: YouTube专用配置
        self.youtube_ultra_config = {
            "max_scrolls": 300,              # 滚动次数限制 15→300
            "max_button_clicks": 10,        # 按钮点击限制
            "scroll_wait_time": 0.5,        # 增加等待时间，提高稳定性
            "page_timeout": 30,             # 增加超时时间
            "video_timeout": 180,           # 每个视频最多3分钟
            "batch_size": 5,                # 批处理大小
            "priority_recent": True         # 优先最新视频
        }
    
    def get_keywords_for_target(self, target: str) -> List[str]:
        """获取目标的多关键字配置"""
        return self.event_keywords.get(target, [])
    
    def _log_quiet(self, message: str, level: str = "INFO"):
        """安靜模式日誌輸出"""
        if level == "INFO":
            self.logger.info(message)
        elif level == "WARNING":
            self.logger.warning(message)
        elif level == "ERROR":
            self.logger.error(message)
        
    def crawl_all_legislators(self, legislators: List[str], days: int = None, platforms: List[str] = None, process_only: bool = False, skip_url_collection: bool = False, youtube_only_analysis: bool = False, use_proxy: bool = False, url_collection_platforms: List[str] = None, target_type: str = "legislator", event_keywords: Dict[str, List[str]] = None) -> Dict:
        """
        執行完整的爬蟲流程 - 超级优化版本

        Args:
            legislators: 立委列表
            days: 爬取天數（None 表示爬取所有天數）
            platforms: 平台列表（資料爬取階段）
            process_only: 是否跳過爬蟲階段，直接執行數據處理
            skip_url_collection: 是否跳過URL收集階段，直接進行數據抓取
            youtube_only_analysis: 是否只分析YouTube數據（與現有PTT合併但不重新分析PTT）
            use_proxy: 是否使用代理IP進行爬取（已棄用，保留參數兼容性）
            url_collection_platforms: URL收集階段的平台列表（如果為None則使用platforms）
            target_type: 目標類型，"legislator"、"politician" 或 "event"
            event_keywords: 事件關鍵詞映射 {事件名: [關鍵詞列表]}

        Returns:
            處理結果統計
        """
        if platforms is None:
            platforms = ['ptt', 'youtube']  # 調整預設順序：PTT優先
        
        # 設定URL收集平台（如果未指定則使用資料爬取平台）
        if url_collection_platforms is None:
            url_collection_platforms = platforms
            
        # 處理事件關鍵詞
        if event_keywords:
            self.event_keywords.update(event_keywords)
            self.logger.info(f"EVENT: 使用傳入的事件關鍵詞: {list(event_keywords.keys())}")
        
        # 記錄目標類型
        self.logger.info(f"TARGET: 目標類型: {target_type}")
            
        # YouTube專用分析模式
        if youtube_only_analysis:
            platforms = ['youtube']  # 強制只處理YouTube
            


        if process_only:
            self.logger.info("SKIP: 跳過爬蟲階段，直接執行數據處理...")
            return self._process_data_only(legislators, platforms, youtube_only_analysis, target_type)

        # 階段1: URL收集 (如果需要)
        if not skip_url_collection:
            self.logger.info("URL_COLLECT: 階段1: 開始URL收集...")
            url_results = self._parallel_url_collection(legislators, days, platforms, url_collection_platforms, target_type)
        else:
            self.logger.info("SKIP: 跳過URL收集階段")
            url_results = []

        # 階段2: 超速数据爬取
        self.logger.info("CRAWL: 階段2: 開始超速數據爬取...")
        all_results = []
        
        # 步驟1: 先處理PTT (6進程) - 只有在非YouTube專用模式才處理
        if 'ptt' in platforms and not youtube_only_analysis:
            self.logger.info(f"PTT: 開始處理PTT平台 (使用 {self.max_ptt_threads} 個執行緒)...")
            ptt_results = self._batch_data_crawling_platform(legislators, ['ptt'], self.max_ptt_threads, skip_url_collection, url_collection_platforms)
            all_results.extend(ptt_results)
        elif youtube_only_analysis:
            self.logger.info("SKIP: YouTube專用模式：跳過PTT爬取，將使用現有PTT數據")
        
        # 步驟2: 超速处理YouTube (12進程)  
        if 'youtube' in platforms:
            # self.logger.info(f"🎬 開始超速處理YouTube平台 (使用 {self.max_youtube_threads} 個執行緒)...")
            # self.logger.info("YOUTUBE: YouTube超级优化已启用 - 速度提升300%+")
            youtube_results = self._ultra_fast_youtube_crawling(legislators, target_type)
            all_results.extend(youtube_results)
        
        # 步驟3: 處理其他平台
        other_platforms = [p for p in platforms if p not in ['ptt', 'youtube']]
        if other_platforms and not youtube_only_analysis:
            self.logger.info(f"OTHER: 處理其他平台: {other_platforms}...")
            
            # FIX: 修正：對於 threads 平台使用混合策略
            if 'threads' in other_platforms:
                self.logger.info("THREADS: 檢測到 threads 平台，使用混合策略...")
                self.logger.info("  - URL收集: 單一登入策略 (避免登入衝突)")
                self.logger.info("  - 資料爬取: 多執行緒不登入策略 (提高效率)")
                # 混合策略處理所有 threads 立委
                threads_results = self._process_all_threads_multi_thread_no_login(legislators, skip_url_collection, url_collection_platforms)
                all_results.extend(threads_results)
                
                # 處理其他非 threads 平台
                non_threads_platforms = [p for p in other_platforms if p != 'threads']
                if non_threads_platforms:
                    self.logger.info(f"OTHER: 處理其他非 threads 平台: {non_threads_platforms}...")
                    other_results = self._batch_data_crawling_platform(legislators, non_threads_platforms, 2, skip_url_collection, url_collection_platforms)
                    all_results.extend(other_results)
            else:
                # 沒有 threads 平台，使用原本的邏輯
                other_results = self._batch_data_crawling_platform(legislators, other_platforms, 2, skip_url_collection, url_collection_platforms)
                all_results.extend(other_results)

        # 階段3-6: 数据处理流程
        return self._complete_data_processing(legislators, platforms, all_results, youtube_only_analysis, target_type)

    def _ultra_fast_youtube_crawling(self, legislators: List[str], target_type: str = "legislator") -> List[Dict]:
        """順序YouTube爬取 - 一個立委一個立委處理，但每個立委用8個執行緒並行處理URL"""
        results = []
        
        # self.logger.info(f"🎬 開始順序處理YouTube: {len(legislators)} 位立委")
        # self.logger.info("📋 策略: 順序處理每個立委，每個立委使用8個執行緒並行處理URL")
        
        # SEQUENTIAL: 順序處理每個立委
        for i, legislator in enumerate(legislators, 1):
            # self.logger.info(f"🎬 處理第 {i}/{len(legislators)} 位立委: {legislator}")
            
            try:
                # 使用8個執行緒處理當前立委的所有URL
                result = self._process_single_legislator_youtube(legislator, target_type)
                
                if result > 0:
                    results.append({
                        'legislator': legislator,
                        'platform': 'youtube',
                        'count': result,
                        'status': 'success'
                    })
                    # self.logger.info(f"SUCCESS: {legislator}-YouTube: 完成 {result} 條評論")
                else:
                    self.logger.warning(f"WARNING: {legislator}-YouTube: 未獲取到數據")
                    results.append({
                        'legislator': legislator,
                        'platform': 'youtube',
                        'count': 0,
                        'status': 'no_data'
                    })
                
                # 立委間短暫休息，清理資源
                if i < len(legislators):
                    self.logger.info("PAUSE: 立委間休息3秒，清理資源...")
                    time.sleep(3)
                    
            except Exception as e:
                self.logger.error(f"ERROR: {legislator}-YouTube處理失敗: {e}")
                results.append({
                    'legislator': legislator,
                    'platform': 'youtube',
                    'count': 0,
                    'status': 'error',
                    'error': str(e)
                })
        
        return results

    def _process_all_threads_multi_thread_no_login(self, legislators: List[str], skip_url_collection: bool = False, url_collection_platforms: List[str] = None) -> List[Dict]:
        """混合策略處理所有 threads 立委 - URL收集登入，資料爬取不登入"""
        results = []
        
        # 檢查是否需要URL收集
        need_url_collection = not skip_url_collection and (url_collection_platforms is None or 'threads' in url_collection_platforms)
        
        if need_url_collection:
            self.logger.info("URL_COLLECT: 階段1: 收集所有 threads URL...")
            # 使用多執行緒收集URL
            url_results = self._collect_threads_urls_multi_thread(legislators)
            results.extend(url_results)
        
        # 階段2: 多執行緒爬取資料
        self.logger.info("THREADS: 階段2: 多執行緒爬取 threads 資料...")
        crawl_results = self._crawl_threads_data_multi_thread(legislators)
        results.extend(crawl_results)
        
        return results
    
    def _collect_threads_urls_multi_thread(self, legislators: List[str]) -> List[Dict]:
        """多執行緒收集 threads URL - 單一登入策略"""
        results = []
        
        # 使用單一登入策略收集所有立委的URL
        self.logger.info("LOGIN: 使用單一登入策略收集所有 threads URL...")
        
        try:
            from thread_crawler import crawl_multiple_legislators_threads_single_login
            
            # 一次性登入收集所有立委的URL
            threads_results = crawl_multiple_legislators_threads_single_login(
                legislator_names=legislators,
                output_dir="crawler",
                headless=True,
                num_threads=1,  # URL收集使用單執行緒
                last_crawled_time=None,
                skip_url_collection=False
            )
            
            # 轉換結果格式
            for legislator in legislators:
                if legislator in threads_results:
                    result = threads_results[legislator]
                    if result.get('success'):
                        results.append({
                            'legislator': legislator,
                            'platform': 'threads',
                            'success': True,
                            'url_count': result.get('url_count', 0),
                            'message': 'URL收集成功'
                        })
                        self.logger.info(f"SUCCESS: {legislator}: URL收集完成")
                    else:
                        results.append({
                            'legislator': legislator,
                            'platform': 'threads',
                            'success': False,
                            'error': result.get('error', '未知錯誤')
                        })
                        self.logger.warning(f"WARNING: {legislator}: URL收集失敗")
                else:
                    results.append({
                        'legislator': legislator,
                        'platform': 'threads',
                        'success': False,
                        'error': '未找到結果'
                    })
                    self.logger.warning(f"⚠️ {legislator}: URL收集失敗")
                    
        except Exception as e:
            self.logger.error(f"❌ Threads URL收集異常: {e}")
            # 為所有立委添加失敗結果
            for legislator in legislators:
                results.append({
                    'legislator': legislator,
                    'platform': 'threads',
                    'success': False,
                    'error': str(e)
                })
        
        return results
    
    def _collect_single_threads_urls(self, legislator: str, target_type: str = "legislator") -> Dict:
        """收集單一立委的 threads URL"""
        try:
            from thread_crawler import crawl_threads_all_in_one
            
            result = crawl_threads_all_in_one(
                name=legislator,
                output_dir=None,
                headless=True,
                num_threads=1,
                last_crawled_time=None,
                ext_driver=None,
                ext_cookies=None,
                skip_url_collection=False,
                keywords=None,
                target_type=target_type
            )
            
            if result and result.get('success'):
                return {
                    'legislator': legislator,
                    'platform': 'threads',
                    'success': True,
                    'url_count': result.get('url_count', 0),
                    'message': 'URL收集成功'
                }
            else:
                return {
                    'legislator': legislator,
                    'platform': 'threads',
                    'success': False,
                    'error': result.get('error', '未知錯誤') if result else '無結果'
                }
        except Exception as e:
            return {
                'legislator': legislator,
                'platform': 'threads',
                'success': False,
                'error': str(e)
            }
    
    def _crawl_threads_data_multi_thread(self, legislators: List[str]) -> List[Dict]:
        """多執行緒爬取 threads 資料"""
        results = []
        
        # 使用多執行緒爬取資料
        with ThreadPoolExecutor(max_workers=6) as executor:
            future_to_legislator = {}
            
            for legislator in legislators:
                future = executor.submit(self._crawl_single_threads_data, legislator)
                future_to_legislator[future] = legislator
            
            for future in as_completed(future_to_legislator):
                legislator = future_to_legislator[future]
                try:
                    result = future.result()
                    if result:
                        results.append(result)
                        self.logger.info(f"SUCCESS: {legislator}: 資料爬取完成")
                    else:
                        self.logger.warning(f"⚠️ {legislator}: 資料爬取失敗")
                except Exception as e:
                    self.logger.error(f"❌ {legislator}: 資料爬取異常: {e}")
        
        return results
    
    def _crawl_single_threads_data(self, legislator: str) -> Dict:
        """爬取單一立委的 threads 資料"""
        try:
            from thread_crawler import crawl_threads_without_login
            
            # 檢查URL文件是否存在
            href_file_path = os.path.join('crawler', 'href', 'threads', f"{legislator}.json")
            if not os.path.exists(href_file_path):
                return {
                    'legislator': legislator,
                    'platform': 'threads',
                    'success': False,
                    'error': 'URL文件不存在'
                }
            
            result = crawl_threads_without_login(
                legislator_names=[legislator],
                output_dir="crawler",
                num_threads=6,
                url_file_path=href_file_path
            )
            
            if result and result.get('success'):
                return {
                    'legislator': legislator,
                    'platform': 'threads',
                    'success': True,
                    'data_count': result.get('data_count', 0),
                    'message': '資料爬取成功'
                }
            else:
                return {
                    'legislator': legislator,
                    'platform': 'threads',
                    'success': False,
                    'error': result.get('error', '未知錯誤') if result else '無結果'
                }
        except Exception as e:
            return {
                'legislator': legislator,
                'platform': 'threads',
                'success': False,
                'error': str(e)
            }

    def _process_all_threads_with_single_login(self, legislators: List[str], skip_url_collection: bool = False, url_collection_platforms: List[str] = None) -> List[Dict]:
        """一次性登入處理所有 Threads 立委"""
        results = []
        
        # 檢查是否需要收集 Threads URL
        need_url_collection = not skip_url_collection and (url_collection_platforms is None or 'threads' in url_collection_platforms)
        
        if need_url_collection:
            self.logger.info("THREADS: 開始 Threads URL 收集階段...")
            # 先收集所有立委的 Threads URL
            for legislator in legislators:
                try:
                    self.logger.info(f"URL_COLLECT: 收集 {legislator} 的 Threads URL...")
                    # 設定輸出目錄
                    current_dir = os.path.dirname(os.path.abspath(__file__))
                    output_dir = os.path.join(current_dir, '..')
                    
                    result = crawl_threads_all_in_one(
                        name=legislator, 
                        output_dir=output_dir,
                        headless=True, 
                        skip_url_collection=False,
                        target_type=target_type
                    )
                    if result and isinstance(result, dict):
                        results.append({
                            'legislator': legislator,
                            'platform': 'threads',
                            'status': 'url_collected',
                            'url_count': result.get('url_count', 0)
                        })
                except Exception as e:
                    self.logger.error(f"❌ 收集 {legislator} Threads URL 失敗: {e}")
                    results.append({
                        'legislator': legislator,
                        'platform': 'threads',
                        'status': 'error',
                        'error': str(e)
                    })
        
        # 然後一次性登入爬取所有立委的 Threads 資料
        self.logger.info("THREADS: 開始 Threads 資料爬取階段（一次性登入）...")
        try:
            # 使用 Threads 爬蟲的多立委處理功能（一次性登入版本）
            from thread_crawler import crawl_multiple_legislators_threads_single_login
            
            # 設定輸出目錄
            current_dir = os.path.dirname(os.path.abspath(__file__))
            output_dir = os.path.join(current_dir, '..')
            
            # 一次性處理所有立委
            threads_results = crawl_multiple_legislators_threads_single_login(
                legislator_names=legislators,
                output_dir=output_dir,
                headless=True,
                num_threads=1,  # 使用單執行緒避免登入衝突
                last_crawled_time=None,
                skip_url_collection=not need_url_collection  # 根據需要決定是否跳過 URL 收集
            )
            
            # 處理結果
            for legislator in legislators:
                if legislator in threads_results:
                    result = threads_results[legislator]
                    if isinstance(result, dict) and result.get('status') == 'completed':
                        results.append({
                            'legislator': legislator,
                            'platform': 'threads',
                            'status': 'completed',
                            'post_count': result.get('post_count', 0),
                            'url_count': result.get('url_count', 0)
                        })
                    else:
                        results.append({
                            'legislator': legislator,
                            'platform': 'threads',
                            'status': 'error',
                            'error': result.get('error', 'Unknown error') if isinstance(result, dict) else str(result)
                        })
                else:
                    results.append({
                        'legislator': legislator,
                        'platform': 'threads',
                        'status': 'error',
                        'error': 'No result found'
                    })
                    
        except Exception as e:
            self.logger.error(f"❌ Threads 一次性登入爬取失敗: {e}")
            # 為所有立委添加錯誤結果
            for legislator in legislators:
                results.append({
                    'legislator': legislator,
                    'platform': 'threads',
                    'status': 'error',
                    'error': str(e)
                })
        
        return results

    def _process_single_legislator_youtube(self, legislator: str, target_type: str = "legislator") -> int:
        """處理單個立委的YouTube數據，使用WebDriver池"""
        try:
            # 使用WebDriver池，避免重複創建driver
            from webdriver_pool import WebDriverPool
            webdriver_pool = WebDriverPool(
                max_instances=self.max_webdriver_instances, 
                headless=True
            )

            try:
                # self.logger.info(f"START: {legislator}: 啟動{self.max_youtube_threads}個執行緒並行處理YouTube URL...")
                
                # 使用4個線程並行處理當前立委的所有URL，帶健康監控
                result = crawl_youtube_comments_with_pool(
                    legislator,
                    webdriver_pool,
                    last_crawled_time=None,
                    max_threads=self.max_youtube_threads,  # 使用4個執行緒
                    target_type=target_type
                )

                if isinstance(result, list) and len(result) > 0:
                    comment_count = sum(video.get('評論總數', 0) for video in result)
                    # self.logger.info(f"🎉 {legislator}: {self.max_youtube_threads}執行緒處理完成，共 {comment_count} 條評論")
                    return comment_count
                else:
                    # self.logger.warning(f"⚠️ {legislator}: YouTube處理返回無效結果")
                    return 0
            finally:
                # self.logger.info(f"🛑 {legislator}: 關閉WebDriver資源...")
                webdriver_pool.close_all()
                
        except Exception as e:
            self.logger.error(f"❌ {legislator} YouTube處理失敗: {e}")
            return 0

    def _process_youtube_batch(self, legislators_batch: List[str], target_type: str = "legislator") -> List[Dict]:
        """處理單批立委的YouTube爬取 - 已棄用，改用順序處理"""
        # 這個方法已經被 _process_single_legislator_youtube 取代
        # 保留是為了向後兼容，但不再使用
        results = []
        
        self.logger.warning("⚠️ _process_youtube_batch 已棄用，請使用順序處理模式")
        
        for legislator in legislators_batch:
            try:
                result = self._process_single_legislator_youtube(legislator, target_type)
                if result > 0:
                    results.append({
                        'legislator': legislator,
                        'platform': 'youtube',
                        'count': result,
                        'status': 'success'
                    })
                    # self.logger.info(f"YOUTUBE: {legislator}-YouTube: 完成 {result} 条评论")
                else:
                    self.logger.warning(f"⚠️ {legislator}-YouTube: 未获取到数据")
            except Exception as e:
                self.logger.error(f"❌ {legislator}-YouTube处理失败: {e}")
                    
        return results

    def _process_threads_single_thread(self, legislators: List[str], skip_url_collection: bool = False) -> List[Dict]:
        """單執行緒處理 threads 平台 - 簡單邏輯：共用一個瀏覽器，爬完所有立委才關閉"""
        if not legislators:
            return []
            
        self.logger.info(f"THREADS: 開始單瀏覽器處理 threads 平台: {len(legislators)} 位立委")
        self.logger.info("LOGIC: 邏輯：共用一個瀏覽器，爬完所有立委才關閉")
        
        results = []
        
        # 創建單個瀏覽器實例，所有立委共用
        from crawler.thread_crawler import initialize_driver, login_to_threads
        driver = None
        cookies = None
        
        try:
            if not skip_url_collection:
                # 初始化瀏覽器並登入（只執行一次）
                self.logger.info("LOGIN: 初始化瀏覽器並登入 Threads...")
                driver = initialize_driver(headless=True, thread_id=1)
                cookies = login_to_threads(driver, "a102358575@gmail.com", "A1B2C3D4E5F6G7H8I9")
                self.logger.info("SUCCESS: 瀏覽器初始化完成，開始處理立委...")
            else:
                # 跳過URL收集，直接進行內容爬取
                self.logger.info("SKIP: 跳過URL收集，直接進行內容爬取...")
            
            # 一個立委一個立委處理，共用同一個瀏覽器
            for i, legislator in enumerate(legislators, 1):
                try:
                    self.logger.info(f"THREADS: 處理第 {i}/{len(legislators)} 位立委: {legislator}")
                    
                    # 調用 threads 爬蟲，傳遞已初始化的瀏覽器和 cookies
                    from crawler.thread_crawler import crawl_threads_all_in_one
                    result = crawl_threads_all_in_one(
                        name=legislator,
                        headless=False,  # FORCE: 強制使用非 headless 模式，提高 Threads 爬取成功率
                        ext_driver=driver if not skip_url_collection else None,      # 只有非跳過URL收集時才傳遞瀏覽器
                        ext_cookies=cookies if not skip_url_collection else None,    # 只有非跳過URL收集時才傳遞cookies
                        skip_url_collection=skip_url_collection,
                        target_type=target_type
                    )
                    
                    if result and result.get('status') == 'success':
                        video_count = result.get('video_count', 0)
                        results.append({
                            'legislator': legislator,
                            'platform': 'threads',
                            'count': video_count,
                            'status': 'success'
                        })
                        self.logger.info(f"SUCCESS: {legislator}-threads: 完成 {video_count} 筆資料")
                    else:
                        error_msg = result.get('error', '未知錯誤') if result else '無結果'
                        self.logger.warning(f"⚠️ {legislator}-threads: 未獲取到數據，錯誤: {error_msg}")
                        results.append({
                            'legislator': legislator,
                            'platform': 'threads',
                            'count': 0,
                            'status': 'no_data',
                            'error': error_msg
                        })
                    
                    # 立委間休息，但保持瀏覽器開啟
                    if i < len(legislators):
                        # DELAY: 增加立委間延遲，避免觸發Threads速率限制
                        delay = random.uniform(15, 30)
                        self.logger.info(f"PAUSE: 立委間休息{delay:.1f}秒，瀏覽器保持開啟...")
                        time.sleep(delay)
                        
                except Exception as e:
                    self.logger.error(f"❌ {legislator}-threads 處理失敗: {e}")
                    results.append({
                        'legislator': legislator,
                        'platform': 'threads',
                        'count': 0,
                        'status': 'error',
                        'error': str(e)
                    })
            
            self.logger.info(f"🎉 所有立委處理完成！共處理 {len(legislators)} 位立委")
            
        except Exception as e:
            self.logger.error(f"❌ 初始化瀏覽器或登入失敗: {e}")
            # 如果瀏覽器初始化失敗，為所有立委添加錯誤結果
            for legislator in legislators:
                results.append({
                    'legislator': legislator,
                    'platform': 'threads',
                    'count': 0,
                    'status': 'error',
                    'error': f'瀏覽器初始化失敗: {e}'
                })
        
        finally:
            # 爬完所有立委才關閉瀏覽器
            if driver:
                try:
                    self.logger.info("LOCK: 所有立委處理完成，關閉瀏覽器...")
                    driver.quit()
                    self.logger.info("SUCCESS: 瀏覽器已關閉")
                except Exception as e:
                    self.logger.error(f"⚠️ 關閉瀏覽器時出錯: {e}")
        
        return results

    def _batch_data_crawling_platform(self, legislators: List[str], platforms: List[str], max_workers: int, skip_url_collection: bool = False, url_collection_platforms: List[str] = None) -> List[Dict]:
        """批量平台数据爬取 - 优化版本"""
        if not legislators or not platforms:
            return []

        all_results = []
        
        # 为每个平台-立委组合创建任务
        tasks = []
        for legislator in legislators:
            for platform in platforms:
                tasks.append((legislator, platform))

        self.logger.info(f"BATCH: 批量处理: {len(tasks)} 个任务，使用 {max_workers} 个线程")
        self.logger.info(f"URL_COLLECT: {'跳過' if skip_url_collection else '執行'}")

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            future_to_task = {}
            for legislator, platform in tasks:
                if platform == 'youtube':
                    # YouTube使用专门的超速处理
                    continue
                elif platform == 'ptt':
                    # PTT用 self.max_ptt_threads
                    future = executor.submit(self._crawl_data_no_timeout, legislator, platform, self.max_ptt_threads, skip_url_collection, url_collection_platforms, target_type)
                    future_to_task[future] = (legislator, platform)
                else:
                    future = executor.submit(self._crawl_data_no_timeout, legislator, platform, 1, skip_url_collection, url_collection_platforms, target_type)
                    future_to_task[future] = (legislator, platform)

            for future in as_completed(future_to_task):
                legislator, platform = future_to_task[future]
                try:
                    count = future.result()
                    if count > 0:
                        all_results.append({
                            'legislator': legislator,
                            'platform': platform,
                            'count': count,
                            'status': 'success'
                        })
                        self.logger.info(f"SUCCESS: {legislator}-{platform}: 完成 {count} 条数据")
                    else:
                        self.logger.warning(f"⚠️ {legislator}-{platform}: 未获取到数据")
                except Exception as e:
                    self.logger.error(f"❌ {legislator}-{platform} 处理失败: {e}")

        return all_results

    def _crawl_data_no_timeout(self, legislator: str, platform: str, thread_count: int, skip_url_collection: bool = False, url_collection_platforms: List[str] = None, target_type: str = "legislator") -> int:
        """不使用超時機制的爬蟲執行"""
        try:
            if platform == 'ptt':
                # PTT評論爬取 - 使用指定的執行緒數
                # 如果 PTT 不在 URL 收集平台列表中，則跳過 URL 收集
                ptt_skip_url_collection = skip_url_collection or (url_collection_platforms is not None and 'ptt' not in url_collection_platforms)
                result = crawl_ptt(legislator, num_threads=thread_count, skip_url_collection=ptt_skip_url_collection, target_type=target_type)
                if isinstance(result, dict) and result.get('success'):
                    return result.get('count', 0)
                else:
                    return 0
                    
            elif platform == 'youtube':
                # 使用WebDriver池進行YouTube評論爬取
                from webdriver_pool import WebDriverPool
                webdriver_pool = WebDriverPool(max_instances=self.max_webdriver_instances, headless=True)

                try:
                    result = crawl_youtube_comments_with_pool(
                        legislator,
                        webdriver_pool,
                        last_crawled_time=None,
                        max_threads=thread_count,
                        target_type=target_type
                    )

                    if isinstance(result, list) and len(result) > 0:
                        comment_count = sum(video.get('評論總數', 0) for video in result)
                        return comment_count
                    else:
                        return 0
                finally:
                    webdriver_pool.close_all()
                    
            elif platform == 'threads':
                # Threads爬取 - 傳遞 skip_url_collection 參數
                result = crawl_threads_all_in_one(legislator, headless=True, skip_url_collection=skip_url_collection, target_type=target_type)
                return result if result else 0
            else:
                return 0
        except Exception as e:
            self.logger.error(f"數據爬取失敗 {legislator}-{platform}: {e}")
            return 0

    def _parallel_url_collection(self, legislators: List[str], days: int, platforms: List[str], url_collection_platforms: List[str] = None, target_type: str = "legislator") -> List[Dict]:
        """階段1A: 並行收集URL - 使用多執行緒提升效率"""
        from concurrent.futures import ThreadPoolExecutor, as_completed
        
        # 使用 URL 收集平台列表，如果未指定則使用所有平台
        collection_platforms = url_collection_platforms if url_collection_platforms is not None else platforms
        
        url_tasks = []
        for legislator in legislators:
            for platform in collection_platforms:
                url_tasks.append((legislator, platform, days))

        self.logger.info(f"PARALLEL: 開始並行收集URL: {len(url_tasks)} 個任務")
        
        url_results = []
        
        # 使用多執行緒並行處理URL收集
        max_workers = min(8, len(url_tasks))  # 最多8個執行緒，避免過度並行
        self.logger.info(f"THREADS: 使用 {max_workers} 個執行緒並行收集URL")
        
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            # 提交所有任務
            future_to_task = {
                executor.submit(self._collect_urls_only, legislator, platform, days, target_type): (legislator, platform)
                for legislator, platform, days in url_tasks
            }
            
            # 收集結果
            completed_tasks = 0
            total_tasks = len(future_to_task)
            
            for future in as_completed(future_to_task):
                legislator, platform = future_to_task[future]
                completed_tasks += 1
                
                try:
                    url_count = future.result()
                    url_results.append({
                        'legislator': legislator,
                        'platform': platform,
                        'url_count': url_count,
                        'status': 'completed'
                    })
                    self.logger.info(f"SUCCESS: {legislator}-{platform}: 收集到 {url_count} 個URL ({completed_tasks}/{total_tasks})")
                    
                except Exception as e:
                    self.logger.error(f"❌ URL收集失敗 {legislator}-{platform}: {e}")
                    url_results.append({
                        'legislator': legislator,
                        'platform': platform,
                        'url_count': 0,
                        'status': 'failed',
                        'error': str(e)
                    })

        self.logger.info(f"🎉 URL收集完成: {len(url_results)} 個任務")
        return url_results

    def _collect_urls_only(self, legislator: str, platform: str, days: int, target_type: str = "legislator") -> int:
        """收集單個立委單個平台的URL"""
        try:
            # 获取多关键字配置
            keywords = self.get_keywords_for_target(legislator)
            url_count = collect_urls_for_legislator(legislator, platform, days, keywords, target_type)
            return url_count if url_count else 0
        except Exception as e:
            self.logger.error(f"URL收集失敗 {legislator}-{platform}: {e}")
            return 0

    def _process_data_only(self, legislators: List[str], platforms: List[str], youtube_only_analysis: bool = False, target_type: str = "legislator") -> Dict:
        """僅執行數據處理階段"""
            
        try:
            self.logger.info("PROCESS: 開始數據處理階段...")
            
            # 阶段3: 数据统整 - 在YouTube專用模式下特殊處理
            if youtube_only_analysis:
                self.logger.info("STAGE3: YouTube專用數據統整...")
                self.logger.info("MERGE: 合併YouTube新數據與現有PTT數據...")
                # 確保包含所有平台進行合併，但主要是YouTube
                merge_platforms = ['ptt', 'youtube']
            else:
                self.logger.info("STAGE3: 數據統整...")
                merge_platforms = platforms
                
            data_integrator = DataIntegrator()
            integration_results = data_integrator.integrate_all_legislators(legislators, merge_platforms, target_type)
            
            if not integration_results.get('success', False):
                self.logger.error("❌ 數據統整失敗")
                return {'success': False, 'stage': 'integration'}

            # 階段3.5: 用戶數據處理 - 已整合到其他階段
            self.logger.info("SUCCESS: 用戶數據處理已整合到數據統整階段")

            # 阶段4: 用户分析 (Gemini) - 已禁用
            self.logger.info("⚠️ 階段4: Gemini用戶分析已禁用（模組未安裝）")
            gemini_results = {'success': True, 'message': 'Gemini分析已禁用'}

            # 阶段5: 数据合并 - 已禁用
            self.logger.info("⚠️ 階段5: 數據合併已禁用（模組未安裝）")

            # 阶段6: MongoDB更新 - 已禁用
            self.logger.info("⚠️ 階段6: MongoDB更新已禁用（模組未安裝）")
            
            # 返回基本成功結果
            mode_desc = "YouTube專用分析" if youtube_only_analysis else "完整分析"
            self.logger.info(f"🎉 數據處理階段完成！({mode_desc}) - 僅執行數據整合")
            return {
                'success': True,
                'total_legislators': len(legislators),
                'message': '僅執行數據整合，其他功能已禁用',
                'analysis_mode': 'limited'
            }
                
        except Exception as e:
            self.logger.error(f"❌ 數據處理失敗: {e}")
            return {'success': False, 'error': str(e)}

    def _youtube_only_gemini_analysis(self, legislators: List[str]) -> Dict:
        """YouTube專用的Gemini分析 - 已禁用"""
        self.logger.warning("⚠️ YouTube專用Gemini分析已禁用（模組未安裝）")
        return {'success': True, 'message': 'YouTube專用Gemini分析已禁用'}

    def crawl_only(self, legislators: List[str], days: int = None, platforms: List[str] = None, target_type: str = "legislator", event_keywords: Dict[str, List[str]] = None) -> Dict:
        """
        只執行爬蟲階段，不進行數據處理
        
        Args:
            legislators: 立委列表
            days: 爬取天數
            platforms: 平台列表
            target_type: 目標類型
            event_keywords: 事件關鍵詞映射
            
        Returns:
            爬蟲結果統計
        """
        if platforms is None:
            platforms = ['ptt', 'youtube']
            
        # 處理事件關鍵詞
        if event_keywords:
            self.event_keywords.update(event_keywords)
            self.logger.info(f"EVENT: 使用傳入的事件關鍵詞: {list(event_keywords.keys())}")
        
        # 記錄目標類型
        self.logger.info(f"TARGET: 目標類型: {target_type}")
        
        # 階段1: URL收集
        self.logger.info("📡 階段1: 開始URL收集...")
        url_results = self._parallel_url_collection(legislators, days, platforms, platforms, target_type)
        
        # 階段2: 數據爬取
        self.logger.info("📡 階段2: 開始數據爬取...")
        all_results = []
        
        # 步驟1: 先處理PTT
        if 'ptt' in platforms:
            self.logger.info(f"PTT: 開始處理PTT平台 (使用 {self.max_ptt_threads} 個執行緒)...")
            ptt_results = self._batch_data_crawling_platform(legislators, ['ptt'], self.max_ptt_threads, True, platforms)
            all_results.extend(ptt_results)
        
        # 步驟2: 處理YouTube
        if 'youtube' in platforms:
            youtube_results = self._ultra_fast_youtube_crawling(legislators, target_type)
            all_results.extend(youtube_results)
        
        # 步驟3: 處理其他平台
        other_platforms = [p for p in platforms if p not in ['ptt', 'youtube']]
        if other_platforms:
            self.logger.info(f"OTHER: 處理其他平台: {other_platforms}...")
            other_results = self._batch_data_crawling_platform(legislators, other_platforms, 3, True, platforms)
            all_results.extend(other_results)
        
        crawl_results = all_results
        
        # 統計結果
        total_crawled = sum(result.get('total_crawled', 0) for result in crawl_results)
        success_count = sum(1 for result in crawl_results if result.get('success', False))
        
        self.logger.info(f"🎉 爬蟲完成: 成功 {success_count}/{len(legislators)} 位立委，總共 {total_crawled} 條數據")
        
        return {
            'success': success_count > 0,
            'total_legislators': len(legislators),
            'successful_legislators': success_count,
            'total_crawled': total_crawled,
            'crawl_results': crawl_results,
            'message': f'爬蟲完成: 成功 {success_count}/{len(legislators)} 位立委'
        }

    def _complete_data_processing(self, legislators: List[str], platforms: List[str], crawl_results: List[Dict], youtube_only_analysis: bool, target_type: str = "legislator") -> Dict:
        """完整的数据处理流程 - 阶段3-6"""
        try:
            # 统计爬取结果
            total_crawled = sum(result.get('count', 0) for result in crawl_results if result.get('status') == 'success')
            self.logger.info(f"COMPLETE: 爬取完成: 總共 {total_crawled} 條數據")

            # 执行数据处理 (阶段3-6)
            return self._process_data_only(legislators, platforms, youtube_only_analysis, target_type)
            
        except Exception as e:
            self.logger.error(f"❌ 完整數據處理失敗: {e}")
            return {'success': False, 'error': str(e)}

    def _monitor_thread_health(self, thread_futures, max_workers):
        """
        监控线程健康状态，检测卡住的线程
        
        Args:
            thread_futures: 线程future字典
            max_workers: 最大工作线程数
        
        Returns:
            int: 卡住的线程数量
        """
        stuck_count = 0
        
        for future in thread_futures:
            if not future.done():
                # 检查线程运行时间
                if hasattr(future, '_start_time'):
                    elapsed = time.time() - future._start_time
                    if elapsed > self.max_thread_duration:
                        stuck_count += 1
                        self.logger.warning(f"⚠️ 检测到卡住线程，运行时间: {elapsed:.1f}秒")
        
        if stuck_count >= self.stuck_thread_threshold:
            self.logger.warning(f"⚠️ 卡住线程过多 ({stuck_count}/{max_workers})，建议替换代理")
            
            # LOCK: 代理功能已禁用
            self.logger.info("LOCK: 代理功能已禁用，無法替換代理")
        
        return stuck_count
    
    def _add_thread_start_time(self, future):
        """为future添加开始时间标记"""
        future._start_time = time.time()
        return future
    
    def _split_legislators_into_batches(self, legislators: List[str], batch_size: int = None) -> List[List[str]]:
        """將立委列表分割成批次"""
        if batch_size is None:
            batch_size = self.legislator_batch_size
        
        batches = []
        for i in range(0, len(legislators), batch_size):
            batch = legislators[i:i + batch_size]
            batches.append(batch)
        
        self.logger.info(f"BATCH_SPLIT: 將 {len(legislators)} 位立委分割成 {len(batches)} 個批次，每批 {batch_size} 位")
        return batches

    def _process_batch_sequential(self, batch: List[str], platforms: List[str], skip_url_collection: bool = False, url_collection_platforms: List[str] = None, target_type: str = "legislator") -> List[Dict]:
        """批次內順序處理：立委一個接一個爬取（保留作為備用）"""
        self.logger.info(f"SEQUENTIAL: 開始順序處理批次，包含 {len(batch)} 位立委: {batch}")
        
        batch_results = []
        for i, legislator in enumerate(batch):
            self.logger.info(f"LEGISLATOR: 處理立委 {i+1}/{len(batch)}: {legislator}")
            
            # 每個立委的YouTube、PTT、Threads串行處理（維持現狀）
            legislator_result = self._process_single_legislator_sequential(
                legislator, platforms, skip_url_collection, url_collection_platforms, target_type
            )
            batch_results.append(legislator_result)
        
        self.logger.info(f"SUCCESS: 批次處理完成，成功 {sum(1 for r in batch_results if r.get('success', False))}/{len(batch)} 位立委")
        return batch_results
    
    def _process_single_legislator_sequential(self, legislator: str, platforms: List[str], skip_url_collection: bool = False, url_collection_platforms: List[str] = None, target_type: str = "legislator") -> Dict:
        """立委內平台間串行處理：YouTube → PTT → Threads（維持現狀）"""
        legislator_results = {}
        total_count = 0
        
        try:
            # YouTube爬取（內部URL並行）
            if 'youtube' in platforms:
                self.logger.info(f"YOUTUBE: {legislator}: 開始YouTube爬取...")
                youtube_count = self._process_single_legislator_youtube(legislator, target_type)
                legislator_results['youtube'] = youtube_count
                total_count += youtube_count
                self.logger.info(f"SUCCESS: {legislator}: YouTube爬取完成，{youtube_count} 條評論")
            
            # PTT爬取（內部URL並行）
            if 'ptt' in platforms:
                self.logger.info(f"PTT: {legislator}: 開始PTT爬取...")
                ptt_count = self._process_single_legislator_ptt(legislator, target_type)
                legislator_results['ptt'] = ptt_count
                total_count += ptt_count
                self.logger.info(f"SUCCESS: {legislator}: PTT爬取完成，{ptt_count} 條文章")
            
            # Threads爬取（內部URL並行）
            if 'threads' in platforms:
                self.logger.info(f"THREADS: {legislator}: 開始Threads爬取...")
                threads_count = self._process_single_legislator_threads(legislator, target_type)
                legislator_results['threads'] = threads_count
                total_count += threads_count
                self.logger.info(f"SUCCESS: {legislator}: Threads爬取完成，{threads_count} 條貼文")
            
            return {
                'legislator': legislator,
                'success': True,
                'total_count': total_count,
                'platform_results': legislator_results
            }
            
        except Exception as e:
            self.logger.error(f"❌ {legislator}: 處理失敗 - {e}")
            return {
                'legislator': legislator,
                'success': False,
                'total_count': 0,
                'platform_results': legislator_results,
                'error': str(e)
            }
    
    def _process_single_legislator_ptt(self, legislator: str, target_type: str = "legislator") -> int:
        """處理單個立委的PTT數據"""
        try:
            result = crawl_ptt(legislator, headless=True, target_type=target_type)
            if isinstance(result, dict) and result.get('success'):
                return result.get('count', 0)
            else:
                return 0
        except Exception as e:
            self.logger.error(f"❌ {legislator} PTT處理失敗: {e}")
            return 0
    
    def _process_single_legislator_threads(self, legislator: str, target_type: str = "legislator") -> int:
        """處理單個立委的Threads數據"""
        try:
            result = crawl_threads_all_in_one(legislator, headless=True, target_type=target_type)
            if isinstance(result, dict) and result.get('success'):
                return result.get('count', 0)
            else:
                return 0
        except Exception as e:
            self.logger.error(f"❌ {legislator} Threads處理失敗: {e}")
            return 0
    
    def _analyze_and_update_batch(self, batch_results: List[Dict], batch_id: int, platforms: List[str], youtube_only_analysis: bool, target_type: str = "legislator") -> Dict:
        """批次資料分析與更新（串行處理，使用批次鎖）"""
        with self.batch_lock:
            self.logger.info(f"LOCK: 批次 {batch_id}: 開始資料分析與更新（批次鎖已獲取）")
            
            try:
                # 資料整合
                self.logger.info(f"BATCH {batch_id}: 開始資料整合...")
                integration_result = self._process_data_only(
                    [r['legislator'] for r in batch_results if r.get('success', False)], 
                    platforms, 
                    youtube_only_analysis, 
                    target_type
                )
                
                self.logger.info(f"SUCCESS: 批次 {batch_id}: 資料分析與更新完成")
                return integration_result
                
            except Exception as e:
                self.logger.error(f"❌ 批次 {batch_id}: 資料分析與更新失敗 - {e}")
                return {
                    'success': False,
                    'error': str(e),
                    'batch_id': batch_id
                }
    
    def crawl_all_legislators_batch_async(self, legislators: List[str], days: int = None, platforms: List[str] = None, skip_url_collection: bool = False, youtube_only_analysis: bool = False, url_collection_platforms: List[str] = None, target_type: str = "legislator", event_keywords: Dict[str, List[str]] = None) -> Dict:
        """批次間異步並行爬取主方法"""
        if platforms is None:
            platforms = ['ptt', 'youtube']
        
        if url_collection_platforms is None:
            url_collection_platforms = platforms
        
        # 處理事件關鍵詞
        if event_keywords:
            self.event_keywords.update(event_keywords)
            self.logger.info(f"EVENT: 使用傳入的事件關鍵詞: {list(event_keywords.keys())}")
        
        self.logger.info(f"TARGET: 目標類型: {target_type}")
        self.logger.info(f"ASYNC: 開始批次間異步並行爬取，平台: {platforms}")
        
        # 階段1: URL收集 (如果需要)
        if not skip_url_collection:
            self.logger.info("URL_COLLECT: 階段1: 開始URL收集...")
            url_results = self._parallel_url_collection(legislators, days, platforms, url_collection_platforms, target_type)
        else:
            self.logger.info("SKIP: 跳過URL收集階段")
        
        # 階段2: 批次間異步並行爬取
        self.logger.info("ASYNC: 階段2: 開始批次間異步並行爬取...")
        
        # 分割立委成批次
        batches = self._split_legislators_into_batches(legislators)
        
        # 真正的批次間並行處理
        all_batch_results = []
        
        # 使用ThreadPoolExecutor實現真正的並行處理
        from concurrent.futures import ThreadPoolExecutor, as_completed
        
        max_batch_workers = 1  # 批次間順序處理，避免瀏覽器資源衝突
        self.logger.info(f"SEQUENTIAL: 批次間順序處理，避免瀏覽器資源衝突")
        
        with ThreadPoolExecutor(max_workers=max_batch_workers) as executor:
            # 提交所有批次任務
            future_to_batch = {}
            for i, batch in enumerate(batches):
                batch_id = i + 1
                future = executor.submit(self._process_batch_sequential, batch, platforms, skip_url_collection, url_collection_platforms, target_type)
                future_to_batch[future] = (batch_id, batch)
            
            # 收集結果
            for future in as_completed(future_to_batch):
                batch_id, batch = future_to_batch[future]
                try:
                    batch_results = future.result()
                    all_batch_results.extend(batch_results)
                    self.logger.info(f"✅ 批次 {batch_id} 完成: {len(batch)} 位立委")
                except Exception as e:
                    self.logger.error(f"❌ 批次 {batch_id} 失敗: {e}")
                    # 添加失敗結果
                    for legislator in batch:
                        all_batch_results.append({
                            'legislator': legislator,
                            'success': False,
                            'error': str(e),
                            'total_count': 0
                        })
        
        # 統計結果
        total_crawled = sum(result.get('total_count', 0) for result in all_batch_results if result.get('success', False))
        success_count = sum(1 for result in all_batch_results if result.get('success', False))
        
        self.logger.info(f"🎉 批次間異步並行爬取完成: 成功 {success_count}/{len(legislators)} 位立委，總共 {total_crawled} 條數據")
        
        return {
            'success': success_count > 0,
            'total_legislators': len(legislators),
            'successful_legislators': success_count,
            'total_crawled': total_crawled,
            'batch_results': all_batch_results,
            'message': f'批次間異步並行爬取完成: 成功 {success_count}/{len(legislators)} 位立委'
        }

def main():
    """測試函數"""
    logging.basicConfig(level=logging.INFO)
    
    manager = SimpleCrawlerManager()
    result = manager.crawl_all_legislators(['牛煦庭'], days=1, platforms=['youtube'])
    
    print(f"結果: {result}")

if __name__ == "__main__":
    main()
