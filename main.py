#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
立委罷免數據爬蟲系統 - 新架構版
智能流程：爬蟲 → 數據整合 → MongoDB智能更新 → Gemini分析 → 結果更新 → 統計
"""

import os
import sys
import json
import logging
import argparse
from datetime import datetime, timedelta
from typing import List, Optional, Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading

# 添加當前目錄到路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)

# 導入功能模組
try:
    from crawler.simple_crawler_manager import SimpleCrawlerManager
    from backup_manager import BackupManager
    from data_integrator import integrate_legislator_data, integrate_event_data
    from final_processor import process_all_legislators_final_data
    from smart_processor import update_mongodb_crawler_data_smart, update_sentiment_labels_from_gemini, generate_legislators_statistics
    from time_series_analyzer import TimeSeriesAnalyzer
except ImportError as e:
    print(f"❌ 模組導入失敗: {e}")
    print("請確保所有必要的模組文件都在正確的位置")
    sys.exit(1)

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('main_new.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

class IntelligentSocialMediaAnalyzer:
    """智能社會媒體分析系統主控制器"""
    
    def __init__(self, base_dir: str = "."):
        self.base_dir = base_dir
        self.legislators = self.load_legislators()
        self.events = self.load_events()
        self.crawler_manager = None
        self.backup_manager = None
        
        logger.info(f"🚀 智能社會媒體分析系統初始化完成")
        logger.info(f"  - 基礎目錄: {self.base_dir}")
        logger.info(f"  - 立委數量: {len(self.legislators)}")
        logger.info(f"  - 事件數量: {len(self.events)}")
    """      0   "呂玉玲", "邱若華", "鄭正鈐", "徐欣瑩", 
            "林思銘", "陳超明", "邱鎮軍", "顏寬恒", "楊瓊瓔", "高虹安","廖偉翔", "黃建豪", "羅廷瑋", "江啟臣", "馬文君", "游顥", "謝衣鳳","""
    def load_legislators(self) -> List[str]:
        """載入立委配置"""
        return [
 "丁學忠", "傅崐萁", "黃建賓",
            "洪孟楷", "葉元之", "張智倫", "林德福", "羅明才", "廖先翔", "王鴻薇", "李彥秀", "羅智強", "林沛祥", "牛煦庭", "涂權吉", "魯明哲", "萬美玲", 
            "徐巧芯", "賴士葆"
        ]
    
    def load_events(self) -> List[str]:
        """載入事件配置"""
        return [
            "普發10000"
        ]
    
    def load_event_keywords(self) -> Dict[str, List[str]]:
        """載入事件多關鍵字配置"""
        return {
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
    
    def validate_setup(self) -> bool:
        """驗證系統設定"""
        try:
            # 檢查API keys
            has_api_key = False

            if os.getenv('GEMINI_API_KEY'):
                has_api_key = True
                logger.info("✅ 使用環境變數中的GEMINI_API_KEY")
            elif os.path.exists('api.json'):
                try:
                    with open('api.json', 'r', encoding='utf-8') as f:
                        api_data = json.load(f)
                        if api_data.get('api_keys') and len(api_data['api_keys']) > 0:
                            has_api_key = True
                            logger.info(f"✅ 使用api.json中的API keys ({len(api_data['api_keys'])}個)")
                except Exception as e:
                    logger.warning(f"⚠️ 讀取api.json失敗: {e}")

            if not has_api_key:
                logger.error("❌ 缺少GEMINI_API_KEY，請設置環境變數或配置api.json")
                return False
                
            # 檢查必要目錄
            required_dirs = ['crawler/processed', 'crawler/processed/alldata', 
                            'crawler/processed/user_data', 'crawler/processed/final_data']
            
            for dir_path in required_dirs:
                if not os.path.exists(dir_path):
                    os.makedirs(dir_path, exist_ok=True)
                    logger.info(f"📁 創建目錄: {dir_path}")
            
            return True
            
        except Exception as e:
            logger.error(f"❌ 驗證失敗: {e}")
            return False

    def run_crawling_stage(self, days: int = None, platforms: List[str] = None, 
                          targets: List[str] = None, mode: str = "legislators", use_proxy: bool = True,
                          skip_url_collection: bool = False) -> bool:
        """
        第一階段：爬蟲數據收集
        
        Args:
            days: 爬取天數（None 表示爬取所有天數）
            platforms: 要爬取的平台列表
            targets: 要爬取的目標列表（立委或事件）
            mode: 爬取模式，"legislators" 或 "events"
            use_proxy: 是否使用代理（已棄用，保留參數兼容性）
            skip_url_collection: 是否跳過URL收集
            
        Returns:
            bool: 爬蟲是否成功
        """
        if platforms is None:
            platforms = ['ptt', 'youtube', 'threads']
        
        if targets is None:
            targets = self.legislators if mode == "legislators" else self.events
        
        logger.info(f"🕷️ 第一階段：開始執行爬蟲數據收集...")
        logger.info(f"  - 天數: {'所有天數' if days is None else days}")
        logger.info(f"  - 平台: {platforms}")
        logger.info(f"  - 目標: {len(targets)} 個")
        logger.info(f"  - 模式: {mode}")
        logger.info(f"  - 代理: 不使用（已棄用）")
        logger.info(f"  - URL收集: {'跳過' if skip_url_collection else '執行'}")
        
        try:
            # 初始化爬蟲管理器
            self.crawler_manager = SimpleCrawlerManager()
            
            # 執行爬蟲
            result = self.crawler_manager.crawl_all_legislators(
                legislators=targets,
                days=days,
                platforms=platforms,
                skip_url_collection=skip_url_collection,
                use_proxy=True  # 啟用代理功能
            )
            
            if result:
                logger.info(f"✅ 第一階段完成：爬蟲數據收集成功！")
                return True
            else:
                logger.error(f"❌ 第一階段失敗：爬蟲數據收集失敗！")
                return False
                
        except Exception as e:
            logger.error(f"❌ 第一階段執行失敗: {e}")
            return False
    
    def scan_available_data_files(self, mode: str = "legislators") -> List[str]:
        """
        掃描現有的數據文件，獲取可用的目標列表
        
        Args:
            mode: 掃描模式，"legislators" 或 "events"
            
        Returns:
            List[str]: 可用的目標列表
        """
        data_dir = os.path.join(self.base_dir, "crawler", "data")
        available_targets = set()
        
        if not os.path.exists(data_dir):
            logger.warning(f"⚠️ 數據目錄不存在: {data_dir}")
            return []
        
        # 掃描各平台的數據文件
        platforms = ['youtube', 'ptt', 'threads', 'facebook']
        for platform in platforms:
            platform_dir = os.path.join(data_dir, platform)
            if os.path.exists(platform_dir):
                for filename in os.listdir(platform_dir):
                    if filename.endswith('.json'):
                        # 移除 .json 後綴獲取目標名稱
                        target_name = filename.replace('.json', '')
                        available_targets.add(target_name)
        
        targets_list = list(available_targets)
        
        # 根據模式過濾目標
        if mode == "events":
            # 只返回事件目標
            event_targets = [target for target in targets_list if target in self.events]
            logger.info(f"🔍 找到 {len(event_targets)} 個事件")
            return event_targets
        else:
            # 只返回立委目標（排除事件）
            legislator_targets = [target for target in targets_list if target not in self.events]
            logger.info(f"🔍 找到 {len(legislator_targets)} 個立委")
            return legislator_targets

    def run_data_integration_stage(self, targets: List[str] = None, mode: str = "legislators") -> bool:
        """
        第二階段：數據整合（爬蟲數據 → all_data → gemini_format）
        
        Args:
            targets: 要處理的目標列表（立委或事件）
            mode: 處理模式，"legislators" 或 "events"
            
        Returns:
            bool: 整合是否成功
        """
        if targets is None:
            # 動態掃描現有的數據文件
            targets = self.scan_available_data_files(mode)
            if not targets:
                logger.warning(f"⚠️ 沒有找到任何可用的{('立委' if mode == 'legislators' else '事件')}數據文件")
                return False
        
        logger.info(f"🔄 第二階段：開始執行數據整合...")
        logger.info(f"  - 目標數量: {len(targets)}")
        logger.info(f"  - 模式: {mode}")
        logger.info(f"  - 流程：爬蟲數據 → all_data → gemini_format")
        
        success_count = 0
        
        for target in targets:
            try:
                logger.info(f"🔄 整合 {target} 的數據...")
                
                if mode == "legislators":
                    result = integrate_legislator_data(target, self.base_dir)
                else:  # events mode
                    result = integrate_event_data(target, self.base_dir)
                
                if result:
                    success_count += 1
                    logger.info(f"✅ {target} 數據整合完成")
                else:
                    logger.warning(f"⚠️ {target} 數據整合失敗或無數據")
                
            except Exception as e:
                logger.error(f"❌ {target} 數據整合失敗: {e}")
        
        logger.info(f"🎉 第二階段完成：數據整合成功！成功處理 {success_count}/{len(targets)} 個目標")
        return success_count > 0

    def run_mongodb_smart_update_stage(self, targets: List[str] = None, mode: str = "legislators") -> bool:
        """
        第三階段：MongoDB智能更新（按照need_reRun邏輯）
        
        Args:
            targets: 要更新的目標列表（立委或事件）
            mode: 更新模式，"legislators" 或 "events"
            
        Returns:
            bool: 更新是否成功
        """
        if targets is None:
            # 動態掃描現有的數據文件
            targets = self.scan_available_data_files(mode)
            if not targets:
                logger.warning(f"⚠️ 沒有找到任何可用的{('立委' if mode == 'legislators' else '事件')}數據文件")
                return False
        
        logger.info(f"🗄️ 第三階段：開始執行MongoDB智能更新...")
        logger.info(f"  - 目標數量: {len(targets)}")
        logger.info(f"  - 模式: {mode}")
        logger.info(f"  - 邏輯：比對platform+target+user_name，智能更新need_reRun")
        
        try:
            # 智能更新MongoDB crawler_data
            success = update_mongodb_crawler_data_smart(targets, self.base_dir)
            
            if success:
                logger.info(f"✅ 第三階段完成：MongoDB智能更新成功！")
                return True
            else:
                logger.error(f"❌ 第三階段失敗：MongoDB智能更新失敗！")
                return False
        
        except Exception as e:
            logger.error(f"❌ 第三階段執行失敗: {e}")
            return False

    def run_gemini_analysis_stage(self, targets: List[str] = None, mode: str = "legislators", batch_size: int = 500, update_sentiment: bool = True) -> bool:
        """
        第四階段：Gemini分析（分析需要重新分析的用戶）- 帶智能限流
        
        Args:
            targets: 要分析的目標列表（立委或事件）
            mode: 分析模式，"legislators" 或 "events"
            batch_size: 批次大小
            update_sentiment: 是否在分析後更新情感標籤
            
        Returns:
            bool: 分析是否成功
        """
        if targets is None:
            targets = self.legislators if mode == "legislators" else self.events
        
        logger.info(f"🧠 第四階段：開始執行Gemini分析（智能限流模式）...")
        logger.info(f"  - 目標數量: {len(targets)}")
        logger.info(f"  - 模式: {mode}")
        logger.info(f"  - 批次大小: {batch_size}")
        logger.info(f"  - 分析範圍：need_reRun=true 或 情感標籤為空 或 情緒為空的用戶")
        logger.info(f"  - 限流設置：每分鐘15個請求，每小時1500個請求，每天15000個請求")
        
        try:
            # 使用GeminiAnalyzer直接分析MongoDB中的need_reRun記錄
            from gemini_analyzer import GeminiAnalyzer
            
            analyzer = GeminiAnalyzer(self.base_dir)
            success = analyzer.analyze_mongodb_records(targets, mode, batch_size)
            
            if success:
                logger.info(f"✅ 第四階段完成：Gemini分析成功！")
                
                # 如果需要更新情感標籤
                if update_sentiment:
                    logger.info("🏷️ 開始更新情感標籤...")
                    sentiment_success = update_sentiment_labels_from_gemini(targets, self.base_dir)
                    if sentiment_success:
                        logger.info("✅ 情感標籤更新成功！")
                    else:
                        logger.warning("⚠️ 情感標籤更新部分失敗")
                
                return True
            else:
                logger.warning(f"⚠️ 第四階段部分失敗：Gemini分析部分失敗")
                return False
                
        except Exception as e:
            logger.error(f"❌ 第四階段執行失敗: {e}")
            return False
    
    def run_sentiment_update_stage(self, targets: List[str] = None, mode: str = "legislators") -> bool:
        """
        第五階段：更新情感標籤和情緒標籤
        
        Args:
            targets: 要更新的目標列表（立委或事件）
            mode: 更新模式，"legislators" 或 "events"
            
        Returns:
            bool: 更新是否成功
        """
        if targets is None:
            targets = self.legislators if mode == "legislators" else self.events
        
        logger.info(f"🏷️ 第五階段：開始更新情感標籤...")
        logger.info(f"  - 目標數量: {len(targets)}")
        logger.info(f"  - 模式: {mode}")
        logger.info(f"  - 更新：情感標籤、情緒、need_reRun=false")
        
        try:
            success = update_sentiment_labels_from_gemini(targets, self.base_dir)
            
            if success:
                logger.info(f"✅ 第五階段完成：情感標籤更新成功！")
                return True
            else:
                logger.warning(f"⚠️ 第五階段部分失敗：情感標籤更新部分失敗")
                return False
                
        except Exception as e:
            logger.error(f"❌ 第五階段執行失敗: {e}")
            return False

    def run_threads_optimized_crawler(self, targets: List[str] = None, mode: str = "legislators", num_threads: int = 6) -> bool:
        """
        Threads爬蟲優化版本 - 不登入多執行緒爬取
        
        Args:
            targets: 要爬取的目標列表（立委或事件）
            mode: 爬取模式，"legislators" 或 "events"
            num_threads: 執行緒數量
            
        Returns:
            bool: 爬取是否成功
        """
        if targets is None:
            targets = self.legislators if mode == "legislators" else self.events
        
        logger.info(f"🚀 Threads爬蟲優化版本啟動")
        logger.info(f"  - 目標數量: {len(targets)}")
        logger.info(f"  - 模式: {mode}")
        logger.info(f"  - 執行緒數: {num_threads}")
        logger.info(f"  - 爬取模式: 不登入多執行緒爬取（避免409錯誤）")
        logger.info(f"  - 預設設定: 只有爬取URL時登入，爬取資料時不登入")
        logger.info(f"  - 邏輯: 讀取href文件 → 分配URL給執行緒 → 使用single_thread_crawl_posts邏輯爬取")
        
        try:
            # 步驟1: 收集所有立委的href文件中的URL，並記錄歸屬關係
            all_urls = []  # 存儲所有URL
            url_legislator_map = {}  # 存儲URL到立委的映射關係
            href_dir = os.path.join(self.base_dir, 'crawler', 'href', 'threads')
            
            if not os.path.exists(href_dir):
                logger.error(f"❌ href目錄不存在: {href_dir}")
                return False
            
            logger.info(f"📁 讀取href目錄: {href_dir}")
            
            for legislator in legislators:
                href_file = os.path.join(href_dir, f"{legislator}.json")
                if os.path.exists(href_file):
                    try:
                        with open(href_file, 'r', encoding='utf-8') as f:
                            post_urls = json.load(f)
                        
                        # 使用threads_crawler.py中已有的URL提取邏輯
                        url_list = []
                        for post_data in post_urls:
                            if isinstance(post_data, dict) and 'url' in post_data:
                                url = post_data['url']
                                url_list.append(url)
                                url_legislator_map[url] = legislator  # 記錄URL歸屬
                            elif isinstance(post_data, str):
                                url = post_data
                                url_list.append(url)
                                url_legislator_map[url] = legislator  # 記錄URL歸屬
                        
                        logger.info(f"✅ {legislator}: 讀取到 {len(url_list)} 個URL")
                        all_urls.extend(url_list)
                    except Exception as e:
                        logger.warning(f"⚠️ {legislator}: 讀取href文件失敗: {e}")
                else:
                    logger.warning(f"⚠️ {legislator}: href文件不存在: {href_file}")
            
            if not all_urls:
                logger.error("❌ 沒有找到任何URL，無法進行爬取")
                return False
            
            logger.info(f"📊 總共收集到 {len(all_urls)} 個URL")
            
            # 步驟2: 逐個處理立委，每個立委使用多執行緒
            logger.info(f"🔄 開始逐個處理立委，每個立委使用 {num_threads} 個執行緒...")
            
            # 步驟3: 逐個處理立委，每個立委使用多執行緒
            logger.info("🚀 開始逐個處理立委...")
            
            import threading
            import time
            import random
            
            # 創建輸出目錄（在主執行緒中，避免競爭）- 修正路徑到正確的 crawler/data/threads
            output_dir = os.path.join(self.base_dir, 'crawler', 'data', 'threads')
            if not os.path.exists(output_dir):
                os.makedirs(output_dir)
                logger.info(f"📁 創建輸出目錄: {output_dir}")
            
            # 資料寫入鎖（防止多執行緒同時寫入同一個文件）
            data_write_lock = threading.Lock()
            
            # 為每個立委創建獨立的資料文件路徑
            legislator_files = {}
            for legislator in legislators:
                output_file = os.path.join(output_dir, f"{legislator}.json")
                legislator_files[legislator] = output_file
            
            # 逐個處理立委
            for legislator in legislators:
                # 獲取該立委的URL列表
                legislator_urls = []
                for url in all_urls:
                    if url_legislator_map.get(url) == legislator:
                        legislator_urls.append(url)
                
                if not legislator_urls:
                    logger.info(f"ℹ️ {legislator}: 沒有URL需要處理，跳過")
                    continue
                
                logger.info(f"🚀 開始處理立委 {legislator}，共 {len(legislator_urls)} 個URL")
                
                # 將該立委的URL平均分配給執行緒
                urls_per_thread = len(legislator_urls) // num_threads
                remainder = len(legislator_urls) % num_threads
                
                thread_urls = []
                start_idx = 0
                
                for i in range(num_threads):
                    end_idx = start_idx + urls_per_thread + (1 if i < remainder else 0)
                    thread_urls.append(legislator_urls[start_idx:end_idx])
                    start_idx = end_idx
                    if thread_urls[i]:  # 只記錄有URL的執行緒
                        logger.info(f"  執行緒 {i+1}: 分配 {len(thread_urls[i])} 個URL")
                
                def worker(worker_id, urls):
                    """工作執行緒函數 - 處理指定立委的URL"""
                    if not urls:
                        return
                        
                    logger.info(f"🔄 執行緒 {worker_id} 開始處理立委 {legislator}，共 {len(urls)} 個URL")
                    
                    # 為每個執行緒創建獨立的WebDriver（不登入）
                    from crawler.thread_crawler import initialize_driver
                    
                    driver = None
                    try:
                        # 創建瀏覽器實例（不登入，減少網路影響）
                        driver = initialize_driver(headless=True, thread_id=worker_id)
                        if not driver:
                            logger.error(f"❌ 執行緒 {worker_id}: 無法創建瀏覽器")
                            return
                        
                        logger.info(f"✅ 執行緒 {worker_id}: 瀏覽器創建成功")
                        
                        # 設置超時時間（headless模式需要更長時間）
                        driver.set_page_load_timeout(30)  # headless模式需要更長時間
                        driver.implicitly_wait(15)        # headless模式需要更長時間
                        
                        # 網路保護：簡化網路設置，避免過度限制
                        # 移除複雜的網路條件設置，讓瀏覽器使用預設網路行為
                        
                        # 處理該執行緒分配的URL
                        for j, url in enumerate(urls, 1):
                            try:
                                logger.info(f"  執行緒 {worker_id}: 處理 {j}/{len(urls)} - {url}")
                                
                                # 跳轉到URL
                                driver.get(url)
                                
                                # 等待頁面載入
                                time.sleep(random.uniform(3, 6))
                                
                                # 使用threads_crawler.py中的crawl_single_url_via_profile方法
                                from crawler.thread_crawler import crawl_single_url_via_profile
                                
                                # 嘗試獲取cookies（如果有的話）
                                cookies = self._get_threads_cookies()
                                
                                post_data, error = crawl_single_url_via_profile(driver, url, cookies, f"worker_{worker_id}")
                                
                                if post_data:
                                    # 立即儲存貼文資料到對應立委的文件中
                                    self._save_post_data_immediately(post_data, worker_id, j, data_write_lock, legislator_files, url_legislator_map, url)
                                    logger.info(f"  執行緒 {worker_id}: 成功爬取並儲存 {url}")
                                else:
                                    logger.warning(f"  執行緒 {worker_id}: 無法提取資料 {url} - {error}")
                                
                                # 網路保護：更保守的延遲策略
                                if j < len(urls):
                                    # 基本延遲：10-20秒（增加網路保護）
                                    delay = random.uniform(1, 5)
                                    logger.info(f"  執行緒 {worker_id}: 網路保護延遲 {delay:.1f} 秒...")
                                    time.sleep(delay)
                                    
                                    # 每處理3個URL後，額外休息（更頻繁的休息）
                                    if j % 3 == 0:
                                        extra_rest = random.uniform(5,10)  # 增加休息時間
                                        logger.info(f"  執行緒 {worker_id}: 網路保護休息 {extra_rest:.1f} 秒...")
                                        time.sleep(extra_rest)
                                        
                                        # 額外的網路檢查
                                        logger.info(f"  執行緒 {worker_id}: 網路狀態檢查...")
                                        
                                        # 嘗試簡單的網路連接測試
                                        try:
                                            import requests
                                            response = requests.get("https://www.google.com", timeout=5)
                                            if response.status_code == 200:
                                                logger.info(f"  執行緒 {worker_id}: 網路連接正常")
                                            else:
                                                logger.warning(f"  執行緒 {worker_id}: 網路連接異常，等待更長時間...")
                                                time.sleep(random.uniform(60, 120))  # 等待1-2分鐘
                                        except Exception as net_error:
                                            logger.warning(f"  執行緒 {worker_id}: 網路連接失敗，等待恢復...")
                                            time.sleep(random.uniform(120, 300))  # 等待2-5分鐘
                                
                            except Exception as e:
                                logger.error(f"  執行緒 {worker_id}: 處理URL失敗 {url} - {e}")
                        
                        logger.info(f"🔄 執行緒 {worker_id} 完成處理立委 {legislator}，處理了 {len(urls)} 個URL")
                        
                    except Exception as e:
                        logger.error(f"❌ 執行緒 {worker_id} 執行失敗: {e}")
                    finally:
                        # 關閉瀏覽器
                        if driver:
                            try:
                                driver.quit()
                                logger.info(f"✅ 執行緒 {worker_id}: 瀏覽器已關閉")
                            except:
                                pass
                
                # 創建並啟動執行緒處理該立委 - 分批啟動避免網路衝擊
                threads = []
                for i in range(num_threads):
                    if thread_urls[i]:  # 只為有URL的執行緒創建線程
                        t = threading.Thread(target=worker, args=(i+1, thread_urls[i]))
                        threads.append(t)
                
                # 分批啟動執行緒，避免同時開啟所有瀏覽器
                logger.info(f"🔄 分批啟動執行緒，避免網路衝擊...")
                for i, t in enumerate(threads):
                    t.start()
                    logger.info(f"  啟動執行緒 {i+1}")
                    # 每個執行緒啟動後等待一段時間，避免同時開啟瀏覽器
                    time.sleep(random.uniform(3, 5))
                
                # 等待該立委的所有執行緒完成
                for t in threads:
                    t.join()
                
                logger.info(f"✅ 立委 {legislator} 處理完成")
            
            logger.info("🎉 所有立委處理完成！所有資料已即時儲存到對應的立委文件中")
            return True
                
        except Exception as e:
            logger.error(f"❌ Threads優化爬蟲執行失敗: {e}")
            import traceback
            logger.error(f"詳細錯誤: {traceback.format_exc()}")
            return False
    

    
    def _save_post_data_immediately(self, post_data, worker_id, url_index, data_write_lock, legislator_files, url_legislator_map, url):
        """立即儲存貼文資料到對應立委的文件中 - 線程安全版本"""
        try:
            # 使用URL映射關係確定立委歸屬
            target_legislator = url_legislator_map.get(url)
            
            if target_legislator:
                output_file = legislator_files[target_legislator]
                
                # 線程安全地讀取、添加和寫入資料
                with data_write_lock:
                    # 讀取現有資料
                    existing_data = []
                    if os.path.exists(output_file):
                        try:
                            with open(output_file, 'r', encoding='utf-8') as f:
                                existing_data = json.load(f)
                        except Exception as e:
                            logger.warning(f"⚠️ 讀取現有資料失敗: {e}")
                    
                    # 添加新資料
                    existing_data.append(post_data)
                    
                    # 寫入更新後的資料
                    with open(output_file, 'w', encoding='utf-8') as f:
                        json.dump(existing_data, f, ensure_ascii=False, indent=2)
                
                logger.info(f"💾 執行緒 {worker_id}: 立即儲存貼文資料到 {target_legislator}")
            else:
                logger.warning(f"⚠️ 執行緒 {worker_id}: 無法確定貼文屬於哪個立委: {url}")
            
        except Exception as e:
            logger.error(f"立即儲存貼文資料失敗: {e}")
    
    def _get_threads_cookies(self):
        """獲取Threads的cookies（如果有的話）"""
        try:
            # 嘗試從現有的cookies文件讀取
            cookies_file = os.path.join(self.base_dir, 'crawler', 'cookies', 'threads_cookies.json')
            if os.path.exists(cookies_file):
                with open(cookies_file, 'r', encoding='utf-8') as f:
                    cookies = json.load(f)
                    logger.info(f"✅ 載入現有cookies: {len(cookies)} 個")
                    return cookies
            else:
                logger.info("ℹ️ 沒有找到現有cookies文件，將使用無cookies模式")
                return None
        except Exception as e:
            logger.warning(f"⚠️ 載入cookies失敗: {e}")
            return None
    
    def run_final_processing_stage(self, targets: List[str] = None, mode: str = "legislators") -> bool:
        """
        第六階段：最終數據處理和統計
        
        Args:
            targets: 要處理的目標列表（立委或事件）
            mode: 處理模式，"legislators" 或 "events"
            
        Returns:
            bool: 處理是否成功
        """
        if targets is None:
            targets = self.legislators if mode == "legislators" else self.events
        
        logger.info(f"📄 第六階段：開始執行最終數據處理...")
        logger.info(f"  - 目標數量: {len(targets)}")
        logger.info(f"  - 模式: {mode}")
        logger.info(f"  - 生成：最終分析結果、統計報告")
        
        try:
            # 生成最終數據
            success1 = process_all_targets_final_data(self.base_dir, mode)
            
            if not success1:
                logger.warning("⚠️ 最終數據生成失敗")
            
            # 生成統計報告（使用新的時間序列分析器）
            success2 = self.generate_time_series_statistics(targets, mode)
            
            if not success2:
                logger.warning("⚠️ 時間序列統計報告生成失敗")
            
            logger.info(f"✅ 第六階段完成：最終數據處理成功！")
            return True
            
        except Exception as e:
            logger.error(f"❌ 第六階段執行失敗: {e}")
            return False
    
    def generate_time_series_statistics(self, targets: List[str] = None, mode: str = "legislators") -> bool:
        """
        生成時間序列統計報告（使用新的時間序列分析器）
        
        Args:
            targets: 要統計的目標列表（立委或事件）
            mode: 統計模式，"legislators" 或 "events"
            
        Returns:
            bool: 統計是否成功
        """
        if targets is None:
            targets = self.legislators if mode == "legislators" else self.events
        
        # 只處理立委模式，事件模式跳過時間序列統計
        if mode != "legislators":
            logger.info(f"⏭️ 跳過時間序列統計（事件模式）")
            return True
        
        legislators = targets
        
        logger.info(f"📊 開始生成時間序列統計報告...")
        logger.info(f"  - 立委數量: {len(legislators)}")
        
        try:
            # 初始化時間序列分析器
            time_series_analyzer = TimeSeriesAnalyzer(self.base_dir)
            
            # 自動檢測並更新統計數據
            success = True
            for target in targets:
                # 使用自動檢測模式
                target_success = time_series_analyzer.update_target_statistics(target, "auto")
                if not target_success:
                    success = False
            
            if success:
                logger.info(f"🎉 時間序列統計報告生成完成！")
                target_type = "立委" if mode == "legislators" else "事件"
                logger.info(f"  - 成功更新 {len(targets)} 個{target_type}的統計數據")
                logger.info(f"  - 包含時間序列統計和總體統計")
            else:
                logger.warning(f"⚠️ 部分立委統計更新失敗")
            
            # 關閉分析器
            time_series_analyzer.close()
            
            return success
            
        except Exception as e:
            logger.error(f"❌ 時間序列統計報告生成失敗: {e}")
            return False
    
    def run_backup_management(self, no_backup: bool = False, reset_youtube: bool = False) -> bool:
        """
        備份管理（可選階段）
        
        Args:
            no_backup: 是否跳過備份
            reset_youtube: 是否重置YouTube數據
            
        Returns:
            bool: 備份是否成功
        """
        if no_backup:
            logger.info("⏭️ 跳過備份管理")
            return True
        
        logger.info(f"💾 執行備份管理...")
        
        try:
            self.backup_manager = BackupManager()
            
            if reset_youtube:
                logger.info("🔄 重置YouTube數據...")
                self.backup_manager.reset_youtube_data()
            
            # 執行備份
            backup_result = self.backup_manager.backup_all_legislators()
            
            if backup_result:
                logger.info(f"✅ 備份管理完成！")
                return True
            else:
                logger.warning(f"⚠️ 備份管理部分失敗")
                return False
                
        except Exception as e:
            logger.error(f"❌ 備份管理失敗: {e}")
            return False
    
    def run_data_processing_only(self, targets: List[str] = None, mode: str = "legislators") -> bool:
        """
        只執行數據處理階段（跳過爬蟲）
        
        Args:
            targets: 要處理的目標列表（立委或事件）
            mode: 處理模式，"legislators" 或 "events"
            
        Returns:
            bool: 處理是否成功
        """
        if targets is None:
            # 動態掃描現有的數據文件
            targets = self.scan_available_data_files(mode)
            if not targets:
                logger.warning(f"⚠️ 沒有找到任何可用的{('立委' if mode == 'legislators' else '事件')}數據文件")
                return False
        
        logger.info(f"🔄 開始執行數據處理階段（跳過爬蟲）...")
        logger.info(f"  - 流程：數據整合 → MongoDB智能更新 → Gemini分析 → 情感更新 → 最終處理")
        logger.info(f"  - 目標數量: {len(targets)}")
        logger.info(f"  - 模式: {mode}")
        
        try:
            # 1. 數據整合階段
            if not self.run_data_integration_stage(targets, mode):
                logger.error("❌ 第一階段失敗：數據整合失敗，停止執行")
                return False
            
            # 2. MongoDB智能更新階段
            if not self.run_mongodb_smart_update_stage(targets, mode):
                logger.error("❌ 第二階段失敗：MongoDB智能更新失敗，停止執行")
                return False
            
            # 3. Gemini分析階段
            if not self.run_gemini_analysis_stage(targets, mode):
                logger.error("❌ 第三階段失敗：Gemini分析失敗，停止執行")
                return False
            
            # 4. 情感標籤更新階段
            if not self.run_sentiment_update_stage(targets, mode):
                logger.error("❌ 第四階段失敗：情感標籤更新失敗，停止執行")
                return False
            
            # 5. 最終數據處理階段
            if not self.run_final_processing_stage(targets, mode):
                logger.error("❌ 第五階段失敗：最終數據處理失敗，停止執行")
                return False
            
            logger.info(f"🎉 數據處理階段完成！")
            return True
            
        except Exception as e:
            logger.error(f"❌ 數據處理階段執行失敗: {e}")
            return False

    def run_update_only(self, targets: List[str] = None, mode: str = "legislators") -> bool:
        """
        只執行更新階段（跳過爬蟲和Gemini分析）
        
        Args:
            targets: 要更新的目標列表（立委或事件）
            mode: 更新模式，"legislators" 或 "events"
            
        Returns:
            bool: 更新是否成功
        """
        if targets is None:
            # 直接從 MongoDB crawler_data 查詢所有可用的 target，並區分事件和立委
            targets = self.get_all_targets_from_mongodb()
            if not targets:
                logger.warning(f"⚠️ 沒有找到任何可用的數據")
                return False
            
            # 從 MongoDB 查詢每個目標的 target_type
            try:
                from pymongo import MongoClient
                client = MongoClient('mongodb://localhost:27017/')
                db = client['legislator_recall']
                collection = db['crawler_data']
                
                event_targets = []
                legislator_targets = []
                
                for target in targets:
                    # 查詢該目標的 target_type
                    sample = collection.find_one({"target": target}, {"target_type": 1})
                    target_type = sample.get('target_type', 'legislator') if sample else 'legislator'
                    
                    if target_type == 'event':
                        event_targets.append(target)
                    else:
                        legislator_targets.append(target)
                
                client.close()
                
                # 分別處理事件和立委
                if event_targets and legislator_targets:
                    logger.info("🔄 檢測到混合目標，將分別處理立委和事件")
                    logger.info(f"  - 立委: {len(legislator_targets)} 個")
                    logger.info(f"  - 事件: {len(event_targets)} 個")
                    
                    # 先處理立委
                    legislator_success = True
                    if legislator_targets:
                        legislator_success = self._update_legislators_only(legislator_targets)
                    # 再處理事件
                    event_success = True
                    if event_targets:
                        event_success = self._update_events_only(event_targets)
                    return legislator_success and event_success
                elif event_targets:
                    mode = "events"
                    targets = event_targets
                else:
                    mode = "legislators"
                    targets = legislator_targets
                    
            except Exception as e:
                logger.error(f"❌ 查詢目標類型失敗: {e}")
                # 如果查詢失敗，默認當作立委處理
                mode = "legislators"
        else:
            # 如果提供了目標，需要檢測模式
            event_targets = [target for target in targets if target in self.events]
            legislator_targets = [target for target in targets if target not in self.events]
            
            if event_targets and legislator_targets:
                logger.info("🔄 檢測到混合目標，將分別處理立委和事件")
                # 先處理立委
                legislator_success = True
                if legislator_targets:
                    logger.info(f"🔄 處理立委: {legislator_targets}")
                    legislator_success = self._update_legislators_only(legislator_targets)
                # 再處理事件
                event_success = True
                if event_targets:
                    logger.info(f"🔄 處理事件: {event_targets}")
                    event_success = self._update_events_only(event_targets)
                return legislator_success and event_success
            elif event_targets:
                mode = "events"
                targets = event_targets
            else:
                mode = "legislators"
                targets = legislator_targets
        
        logger.info(f"🔄 開始執行更新階段（跳過爬蟲和Gemini分析）...")
        logger.info(f"  - 流程：情感標籤更新 → 時間序列統計 → 目標數據更新")
        logger.info(f"  - 目標數量: {len(targets)}")
        logger.info(f"  - 模式: {mode}")
        
        try:
            # 1. 情感標籤更新階段（從現有的final_data文件）
            logger.info("🏷️ 開始更新情感標籤...")
            sentiment_success = update_sentiment_labels_from_gemini(targets, self.base_dir)
            if sentiment_success:
                logger.info("✅ 情感標籤更新成功！")
            else:
                logger.warning("⚠️ 情感標籤更新部分失敗")
            
            # 2. 清理舊的統計數據（確保數據一致性）
            logger.info("🧹 清理舊的統計數據...")
            try:
                from pymongo import MongoClient
                client = MongoClient('mongodb://localhost:27017/')
                db = client['legislator_recall']
                
                # 清理所有立委的舊統計數據
                for legislator_name in targets:
                    logger.info(f"🧹 清理立委 {legislator_name} 的舊統計數據...")
                    result = db.legislators.update_one(
                        {'name': legislator_name},
                        {'$unset': {
                            'time_series_stats': 1,
                            'negative': 1,
                            'positive': 1,
                            'recall_support': 1,
                            'recall_oppose': 1
                        }}
                    )
                    if result.modified_count > 0:
                        logger.info(f"✅ 立委 {legislator_name} 的舊統計數據已清理")
                    else:
                        logger.info(f"ℹ️ 立委 {legislator_name} 沒有舊統計數據需要清理")
                
                client.close()
                logger.info("✅ 舊統計數據清理完成！")
                
            except Exception as e:
                logger.error(f"❌ 清理舊統計數據失敗: {e}")
                logger.warning("⚠️ 繼續執行，但可能會有數據不一致的問題")
            
            # 3. 整合統計計算（時間序列 + 基本統計 + 文字雲）
            logger.info("📊 整合統計計算...")
            try:
                # 3.1 生成時間序列統計數據
                logger.info("📈 生成時間序列統計數據...")
                self.generate_time_series_statistics(targets, mode)
                logger.info("✅ 時間序列統計生成完成！")
                
                # 3.2 更新本地legislators集合（包含基本統計和文字雲，但不重複生成時間序列）
                logger.info("🔄 更新本地legislators集合...")
                from legislators_updater import LegislatorsUpdater
                updater = LegislatorsUpdater(base_dir=self.base_dir, use_gpu=True)
                logger.info(f"✅ 立委更新器初始化成功")
                
                # 如果沒有指定立委，則更新所有立委
                legislators_to_update = targets if mode == "legislators" else []
                if not legislators_to_update:
                    logger.info("📋 未指定立委，將更新所有立委數據")
                    # 從MongoDB獲取所有立委名稱
                    try:
                        from pymongo import MongoClient
                        client = MongoClient('mongodb://localhost:27017/')
                        db = client['legislator_recall']
                        legislators_collection = db['legislators']
                        all_legislators = legislators_collection.distinct('name')
                        legislators_to_update = all_legislators
                        logger.info(f"📊 從MongoDB獲取到 {len(legislators_to_update)} 位立委")
                        client.close()
                    except Exception as e:
                        logger.error(f"❌ 獲取立委列表失敗: {e}")
                        legislators_to_update = []
                
                if legislators_to_update:
                    logger.info(f"🔄 開始更新 {len(legislators_to_update)} 位立委數據...")
                    success = updater.update_legislators_parallel(legislators_to_update, max_workers=12)
                    if success:
                        logger.info("✅ 本地立委數據更新完成")
                    else:
                        logger.warning("⚠️ 部分立委數據更新失敗")
                        return False
                else:
                    logger.warning("⚠️ 沒有立委需要更新")
                
                # 清理資源
                updater.close()
                logger.info("✅ 立委更新器資源清理完成")
                
                # 5. 同步到 Atlas（用更新後的資料覆蓋Atlas）
                logger.info("☁️ 同步更新後的數據到 Atlas...")
                try:
                    from sync_atlas import sync_legislators_to_atlas
                    
                    # 同步所有立委數據到 Atlas
                    sync_success = sync_legislators_to_atlas(legislators_to_update)
                    if sync_success:
                        logger.info("✅ Atlas 同步完成！")
                    else:
                        logger.warning("⚠️ Atlas 同步部分失敗")
                        
                except Exception as e:
                    logger.error(f"❌ Atlas 同步失敗: {e}")
                    logger.warning("⚠️ 繼續執行，但遠端數據可能不同步")
                
            except Exception as e:
                logger.error(f"❌ 立委更新失敗: {e}")
                import traceback
                logger.error(f"詳細錯誤: {traceback.format_exc()}")
            
            logger.info(f"🎉 更新階段完成！")
            return True
            
        except Exception as e:
            logger.error(f"❌ 更新階段執行失敗: {e}")
            return False
    
    def _update_legislators_only(self, targets: List[str]) -> bool:
        """只更新立委數據"""
        return self.run_update_only(targets, "legislators")
    
    def _update_events_only(self, targets: List[str]) -> bool:
        """只更新事件數據"""
        return self.run_update_only(targets, "events")
    
    def get_all_targets_from_mongodb(self) -> List[str]:
        """從 MongoDB crawler_data 查詢所有可用的 target"""
        try:
            from pymongo import MongoClient
            client = MongoClient('mongodb://localhost:27017/')
            db = client['legislator_recall']
            collection = db['crawler_data']
            
            # 查詢所有不重複的 target 和 target_type
            pipeline = [
                {"$group": {"_id": {"target": "$target", "target_type": "$target_type"}}},
                {"$sort": {"_id.target": 1}}
            ]
            results = list(collection.aggregate(pipeline))
            
            targets = []
            for result in results:
                target = result['_id'].get('target')
                target_type = result['_id'].get('target_type', 'legislator')
                if target:
                    targets.append(target)
            
            client.close()
            
            logger.info(f"🔍 找到 {len(targets)} 個目標")
            return targets
            
        except Exception as e:
            logger.error(f"❌ 查詢 MongoDB 目標失敗: {e}")
            return []

    def run_intelligent_pipeline(self, days: int = None, platforms: List[str] = None,
                               legislators: List[str] = None, targets: List[str] = None,
                               mode: str = "legislators", use_proxy: bool = True,
                               skip_url_collection: bool = False, no_backup: bool = False,
                               reset_youtube: bool = False) -> bool:
        """
        執行智能完整流程
        
        Args:
            days: 爬取天數（None 表示爬取所有天數）
            platforms: 要爬取的平台列表
            legislators: 要處理的立委列表（已棄用，使用targets替代）
            targets: 要處理的目標列表（立委或事件）
            mode: 處理模式（"legislators" 或 "events"）
            use_proxy: 是否使用代理（已棄用，保留參數兼容性）
            skip_url_collection: 是否跳過URL收集
            no_backup: 是否跳過備份
            reset_youtube: 是否重置YouTube數據
            
        Returns:
            bool: 流程是否成功
        """
        logger.info(f"🚀 開始執行智能完整流程...")
        logger.info(f"  - 流程：爬蟲 → 整合 → MongoDB智能更新 → Gemini分析 → 情感更新 → 最終處理")
        
        try:
            # 0. 備份管理（可選）
            if not self.run_backup_management(no_backup, reset_youtube):
                logger.warning("⚠️ 備份管理失敗，但繼續執行")
            
            # 使用 targets 和 mode 參數
            if targets is None:
                targets = self.legislators if mode == "legislators" else self.events
            
            # 1. 爬蟲階段
            if not self.run_crawling_stage(days, platforms, targets, mode, False, skip_url_collection):
                logger.error("❌ 第一階段失敗：爬蟲數據收集失敗，停止執行")
                return False
            
            # 2. 數據整合階段
            if not self.run_data_integration_stage(targets, mode):
                logger.error("❌ 第二階段失敗：數據整合失敗，停止執行")
                return False
            
            # 3. MongoDB智能更新階段
            if not self.run_mongodb_smart_update_stage(targets, mode):
                logger.error("❌ 第三階段失敗：MongoDB智能更新失敗，停止執行")
                return False
            
            # 4. Gemini分析階段
            if not self.run_gemini_analysis_stage(targets, mode):
                logger.error("❌ 第四階段失敗：Gemini分析失敗，停止執行")
                return False
            
            # 5. 情感標籤更新階段
            if not self.run_sentiment_update_stage(targets, mode):
                logger.error("❌ 第五階段失敗：情感標籤更新失敗，停止執行")
                return False
            
            # 6. 最終數據處理階段
            if not self.run_final_processing_stage(targets, mode):
                logger.error("❌ 第六階段失敗：最終數據處理失敗，停止執行")
                return False
            
            logger.info(f"🎉 智能完整流程執行成功！")
            return True
            
        except Exception as e:
            logger.error(f"❌ 智能完整流程執行失敗: {e}")
            return False
    
    def show_status(self):
        """顯示系統狀態"""
        logger.info("📊 系統狀態報告")
        
        all_legislators = self.legislators
        
        # 檢查每個立委的狀態
        for legislator in all_legislators:
            logger.info(f"\n👤 {legislator}:")
            
            # 檢查gemini格式數據
            gemini_file = f"{self.base_dir}/crawler/processed/user_data/{legislator}_gemini_format.json"
            if os.path.exists(gemini_file):
                try:
                    with open(gemini_file, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                    logger.info(f"  📁 Gemini格式: 有數據 ({len(data.get('users', {}))} 位用戶)")
                except:
                    logger.info(f"  📁 Gemini格式: 文件存在但讀取失敗")
            else:
                logger.info(f"  📁 Gemini格式: 無文件")
            
            # 檢查最終分析結果
            final_file = f"{self.base_dir}/crawler/processed/final_data/{legislator}_使用者分析.json"
            if os.path.exists(final_file):
                logger.info(f"  ✅ 最終分析: 已完成")
            else:
                logger.info(f"  ❌ 最終分析: 未完成")

def parse_arguments():
    """解析命令列參數"""
    parser = argparse.ArgumentParser(
        description='立委罷免數據爬蟲系統 - 新架構版',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
新架構智能流程：
  爬蟲數據 → all_data → gemini_format → MongoDB智能更新 → Gemini分析 → 情感標籤更新 → 統計

範例用法：
  python main.py --days 30                           # 完整智能流程（30天）
  python main.py --platforms ptt youtube             # 指定平台順序
  python main.py --legislators 高虹安 牛煦庭          # 指定立委
  python main.py --events 罷免案 選舉事件             # 指定事件
  python main.py --no-proxy                          # 不使用代理
  python main.py --skip-url-collection               # 跳過URL收集
  
# Threads爬蟲優化選項：
  python main.py --platforms threads --threads-no-login                    # 使用不登入多執行緒爬取Threads
  python main.py --platforms threads --threads-no-login --threads-threads 12  # 使用12個執行緒
  python main.py --platforms threads --threads-no-login                        # 使用預設6個執行緒
  
# 數據處理模式（三種選擇）：
  python main.py --process-only                      # 跳過爬蟲，執行完整數據處理（包含Gemini分析）
  python main.py --update-only                       # 跳過爬蟲和Gemini分析，只更新MongoDB和統計
  python main.py --gemini-only                       # 只執行Gemini分析，跳過爬蟲和數據整合
  
  python main.py --backup-only                       # 只執行備份
  python main.py --no-backup                         # 跳過備份
  python main.py --reset-youtube-data                # 重置YouTube數據
  python main.py --status                            # 顯示系統狀態
  
GPU加速選項：
  python main.py --gemini-only --use-gpu             # 強制啟用GPU加速
  python main.py --gemini-only --no-gpu              # 強制使用CPU模式
  python main.py --gemini-only                       # 自動檢測GPU可用性
        """
    )
    
    # 主要功能參數
    parser.add_argument('--days', type=int, default=None,
                       help='爬取天數（預設：None，表示爬取所有天數）')
    parser.add_argument('--platforms', nargs='+', 
                       choices=['ptt', 'youtube', 'threads'],
                       help='指定要爬取的平台順序')
    parser.add_argument('--legislators', nargs='+',
                       help='指定要處理的立委姓名')
    parser.add_argument('--events', nargs='+',
                       help='指定要爬取的事件名稱')
    
    # 備份管理參數
    parser.add_argument('--no-backup', action='store_true',
                       help='跳過備份')
    parser.add_argument('--reset-youtube-data', action='store_true',
                       help='重置YouTube數據')
    
    # 代理控制參數
    parser.add_argument('--use-proxy', action='store_true',
                       help='使用代理')
    parser.add_argument('--no-proxy', action='store_true',
                       help='不使用代理')
    
    # 其他參數
    parser.add_argument('--skip-url-collection', action='store_true',
                       help='跳過URL收集，只抓數據和處理')
    parser.add_argument('--gemini-only', action='store_true',
                       help='只執行Gemini分析，分析need_reRun=true或情感標籤/情緒為空的用戶，跳過爬蟲和數據整合')
    parser.add_argument('--process-only', action='store_true',
                       help='跳過爬蟲，執行完整數據處理（包含Gemini分析），適用於有新crawler數據但不想重新爬蟲')
    parser.add_argument('--update-only', action='store_true',
                       help='跳過爬蟲和Gemini分析，只更新MongoDB用戶欄位和重新統計，適用於只想更新現有數據')
    parser.add_argument('--backup-only', action='store_true',
                       help='只執行備份，跳過其他所有步驟')
    
    # Threads爬蟲優化選項
    parser.add_argument('--threads-no-login', action='store_true',
                       help='使用Threads不登入多執行緒爬取（避免409錯誤）')
    parser.add_argument('--threads-threads', type=int, default=6,
                       help='Threads爬蟲執行緒數（預設：6）')
    parser.add_argument('--network-protection', action='store_true',
                       help='啟用網路保護模式（更長的延遲，避免網路斷開）')
    
    parser.add_argument('--base-dir', default='.',
                       help='基礎目錄（預設：當前目錄）')
    parser.add_argument('--status', action='store_true',
                       help='顯示系統狀態')
    
    # GPU加速選項
    parser.add_argument('--use-gpu', action='store_true',
                       help='啟用GPU加速文字分析（預設：自動檢測）')
    parser.add_argument('--no-gpu', action='store_true',
                       help='強制使用CPU模式，禁用GPU加速')
    
    return parser.parse_args()

def main():
    """主函數"""
    args = parse_arguments()
    
    # 檢查是否同時指定了立委和事件
    if args.legislators and args.events:
        logger.error("❌ 不能同時指定 --legislators 和 --events 參數")
        logger.info("請選擇以下其中一種模式：")
        logger.info("  - 立委模式: python main.py --legislators 高虹安 牛煦庭")
        logger.info("  - 事件模式: python main.py --events 罷免案 選舉事件")
        return 1
    
    # 確定爬取模式
    crawl_mode = "legislators" if args.legislators else ("events" if args.events else "legislators")
    targets = args.legislators if args.legislators else (args.events if args.events else None)
    
    try:
        # 初始化分析器
        analyzer = IntelligentSocialMediaAnalyzer(args.base_dir)
        
        # 顯示狀態
        if args.status:
            analyzer.show_status()
            return 0
        
        # 驗證設定
        logger.info("驗證系統設定...")
        if not analyzer.validate_setup():
            logger.error("系統設定驗證失敗，請檢查環境配置")
            input("按 Enter 鍵退出...")
            return 1

        # 檢查是否只執行備份
        if args.backup_only:
            logger.info("💾 只執行備份模式...")
            success = analyzer.run_backup_management(no_backup=False, reset_youtube=False)
            if success:
                logger.info("✅ 備份完成！")
                return 0
            else:
                logger.error("❌ 備份失敗！")
                return 1
        # 檢查是否只執行數據處理（跳過爬蟲）
        elif args.process_only:
            logger.info("🔄 只執行數據處理模式（跳過爬蟲）...")
            logger.info("📋 用途：當你有新的crawler數據，但不想重新爬蟲時使用")
            logger.info("🔄 流程：數據整合 → MongoDB智能更新 → Gemini分析 → 情感更新 → 最終處理")
            success = analyzer.run_data_processing_only(targets=targets, mode=crawl_mode)
            if success:
                logger.info("✅ 數據處理完成！")
                return 0
            else:
                logger.error("❌ 數據處理失敗！")
                return 1
        # 檢查是否只執行更新階段（跳過爬蟲和Gemini分析）
        elif args.update_only:
            logger.info("🔄 只執行更新階段（跳過爬蟲和Gemini分析）...")
            logger.info("📋 用途：當你只想更新MongoDB用戶欄位和重新統計，不重新分析時使用")
            logger.info("🔄 流程：情感標籤更新 → 時間序列統計 → 立委數據更新")
            success = analyzer.run_update_only(targets=targets, mode=crawl_mode)
            if success:
                logger.info("✅ 更新階段完成！")
                return 0
            else:
                logger.error("❌ 更新階段失敗！")
                return 1
        # 檢查是否只執行Gemini分析
        elif args.gemini_only:
            logger.info("🧠 只執行Gemini分析模式...")
            logger.info("📋 分析範圍：need_reRun=true 或 情感標籤為空 或 情緒為空的用戶")
            success = analyzer.run_gemini_analysis_stage(targets=targets, mode=crawl_mode)
            if success:
                logger.info("✅ Gemini分析完成！")
                
                # 生成時間序列統計數據
                logger.info("📊 生成時間序列統計數據...")
                try:
                    analyzer.generate_time_series_statistics(targets, mode=crawl_mode)
                    logger.info("✅ 時間序列統計生成完成！")
                except Exception as e:
                    logger.error(f"❌ 時間序列統計生成失敗: {e}")
                
                # 更新legislators集合
                
                # 更新legislators集合
                logger.info("🔄 更新legislators集合...")
                from legislators_updater import LegislatorsUpdater
                
                # 確定GPU使用選項
                use_gpu = True  # 預設啟用GPU
                if args.no_gpu:
                    use_gpu = False
                    logger.info("🖥️ 強制使用CPU模式")
                elif args.use_gpu:
                    use_gpu = True
                    logger.info("🚀 強制啟用GPU加速")
                else:
                    logger.info("🔍 自動檢測GPU可用性")
                
                # 創建更新器
                try:
                    updater = LegislatorsUpdater(base_dir=args.base_dir, use_gpu=use_gpu)
                    logger.info(f"✅ 立委更新器初始化成功 (GPU: {'啟用' if updater.use_gpu else '禁用'})")
                    
                    # 如果沒有指定立委，則更新所有立委
                    legislators_to_update = targets if crawl_mode == "legislators" else None
                    if not legislators_to_update:
                        logger.info("📋 未指定立委，將更新所有立委數據")
                        # 從MongoDB獲取所有立委名稱
                        try:
                            from pymongo import MongoClient
                            client = MongoClient('mongodb://localhost:27017/')
                            db = client['legislator_recall']
                            legislators_collection = db['legislators']
                            all_legislators = legislators_collection.distinct('name')
                            legislators_to_update = all_legislators
                            logger.info(f"📊 從MongoDB獲取到 {len(legislators_to_update)} 位立委")
                            client.close()
                        except Exception as e:
                            logger.error(f"❌ 獲取立委列表失敗: {e}")
                            legislators_to_update = []
                    
                    if legislators_to_update:
                        logger.info(f"🔄 開始更新 {len(legislators_to_update)} 位立委數據...")
                        success = updater.update_legislators_parallel(legislators_to_update, max_workers=12)
                        if success:
                            logger.info("✅ 立委數據更新完成")
                        else:
                            logger.warning("⚠️ 部分立委數據更新失敗")
                    else:
                        logger.warning("⚠️ 沒有立委需要更新")
                    
                    # 同步到Atlas MongoDB
                    logger.info("☁️ 同步到Atlas MongoDB...")
                    if updater.atlas_mongo_client:
                        success = updater._sync_to_atlas(legislators_to_update)
                        if success:
                            logger.info("✅ Atlas同步完成")
                        else:
                            logger.warning("⚠️ Atlas同步失敗")
                    else:
                        logger.info("ℹ️ Atlas未配置，跳過同步")
                    
                    # 清理資源
                    updater.close()
                    logger.info("✅ 立委更新器資源清理完成")
                    
                except Exception as e:
                    logger.error(f"❌ 立委更新失敗: {e}")
                    import traceback
                    logger.error(f"詳細錯誤: {traceback.format_exc()}")
                
                # 移除重複的Atlas同步調用，已在上面處理
                # logger.info("☁️ 同步到Atlas MongoDB...")
                # from scripts.migrate_to_atlas import sync_legislators_to_atlas
                # sync_legislators_to_atlas()
                
                logger.info("✅ 所有Gemini相關任務完成！")
                return 0
            else:
                logger.error("❌ Gemini分析失敗！")
                return 1
        # 檢查是否使用Threads爬蟲優化模式
        elif args.threads_no_login:
            logger.info("🚀 Threads爬蟲優化模式啟動...")
            logger.info("📋 模式：不登入多執行緒爬取（避免409錯誤）")
            logger.info(f"🔄 執行緒數：{args.threads_threads}")
            
            logger.info(f"📋 完整爬取模式：處理 {len(targets) if targets else '所有'} 個目標")
            success = analyzer.run_threads_optimized_crawler(
                targets=targets,
                mode=crawl_mode,
                num_threads=args.threads_threads
            )
            
            if success:
                logger.info("✅ Threads優化爬蟲執行成功！")
                logger.info("🎯 優化版本特點：")
                logger.info("  - 不登入，避免帳號風險")
                logger.info("  - 多執行緒並行處理")
                logger.info("  - 智能延遲避免被限制")
                logger.info("  - 快速響應和處理")
                return 0
            else:
                logger.error("❌ Threads優化爬蟲執行失敗！")
                return 1
        else:
            # 執行智能完整流程
            success = analyzer.run_intelligent_pipeline(
                days=args.days,
                platforms=args.platforms,
                targets=targets,
                mode=crawl_mode,
                use_proxy=True,  # 啟用代理功能
                skip_url_collection=args.skip_url_collection,
                no_backup=args.no_backup,
                reset_youtube=args.reset_youtube_data
            )
            
            if success:
                logger.info("✅ 智能完整流程執行成功！")
                logger.info("🎯 新架構優勢：")
                logger.info("  - 模組化設計，易於維護")
                logger.info("  - 智能流程，邏輯清晰")
                logger.info("  - need_reRun邏輯，避免重複分析")
                logger.info("  - 增量更新，節省資源")
                return 0
            else:
                logger.error("❌ 智能完整流程執行失敗！")
            return 1
        
    except KeyboardInterrupt:
        logger.info("⏹️ 用戶中斷操作")
        input("按 Enter 鍵退出...")
        return 1
    except Exception as e:
        logger.error(f"❌ 系統錯誤: {e}")
        import traceback
        logger.error(f"詳細錯誤: {traceback.format_exc()}")
        input("按 Enter 鍵退出...")
        return 1

if __name__ == "__main__":
    sys.exit(main())