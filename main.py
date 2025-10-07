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
import queue
import threading
import time
from datetime import datetime, timedelta
from typing import List, Optional, Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from enum import Enum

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

# 設置第三方套件為安靜模式
logging.getLogger('WDM').setLevel(logging.WARNING)
logging.getLogger('selenium').setLevel(logging.WARNING)
logging.getLogger('selenium.webdriver.remote.remote_connection').setLevel(logging.WARNING)
logging.getLogger('urllib3').setLevel(logging.WARNING)
logger = logging.getLogger(__name__)

class BatchStatus(Enum):
    """批次狀態"""
    PENDING = "pending"      # 等待爬蟲
    CRAWLING = "crawling"    # 爬蟲中
    CRAWLED = "crawled"      # 爬蟲完成，等待處理
    INTEGRATING = "integrating"  # 數據整合中
    UPDATING = "updating"    # MongoDB更新中
    ANALYZING = "analyzing"  # Gemini分析中
    COMPLETED = "completed"  # 完成
    FAILED = "failed"        # 失敗

@dataclass
class BatchItem:
    """批次項目"""
    batch_id: str
    target_type: str  # legislator, politician, event
    targets: List[str]
    event_keywords: Optional[Dict[str, List[str]]] = None
    days: int = 7
    platforms: List[str] = None
    status: BatchStatus = BatchStatus.PENDING
    created_at: datetime = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    error_message: Optional[str] = None
    
    def __post_init__(self):
        if self.created_at is None:
            self.created_at = datetime.now()
        if self.platforms is None:
            self.platforms = ['ptt', 'youtube', 'threads']

class IntelligentSocialMediaAnalyzer:
    """智能社會媒體分析系統主控制器"""
    
    def __init__(self, base_dir: str = "."):
        self.base_dir = base_dir
        self.legislators = self.load_legislators()
        self.events = self.load_events()
        self.crawler_manager = None
        self.backup_manager = None
        
        # 異步處理相關
        self.batches = {}  # 批次管理
        self.batch_queue = queue.Queue()
        self.running = False
        self.crawling_thread = None
        self.processing_thread = None
        self.gemini_lock = threading.Lock()
        self.status_file = os.path.join(base_dir, "batch_status.json")

    """      0   """
    def load_legislators(self, skip_legislators: List[str] = None) -> List[str]:
        """從 MongoDB legislators 集合動態載入立委名單"""
        try:
            from pymongo import MongoClient
            client = MongoClient('mongodb://localhost:27017/')
            db = client['legislator_recall']
            legislators_collection = db['legislators']
            
            # 從 MongoDB 獲取所有立委名稱
            legislators = legislators_collection.distinct('name')
            client.close()
            
            # 如果指定要跳過的立委
            if skip_legislators:
                original_count = len(legislators)
                legislators = [leg for leg in legislators if leg not in skip_legislators]
                logger.info(f"🚫 跳過指定立委: {skip_legislators}")
            
            logger.info(f"📊 從 MongoDB 載入 {len(legislators)} 位立委")
            return legislators
            
        except Exception as e:
            logger.error(f"❌ 從 MongoDB 載入立委名單失敗: {e}")
            logger.info("🔄 使用預設立委名單...")
            # 備用預設名單
            legislators = [
                "丁學忠", "傅崐萁", "黃建賓", "洪孟楷", "葉元之", "張智倫", "林德福", "羅明才", 
                "廖先翔", "王鴻薇", "李彥秀", "羅智強", "林沛祥", "牛煦庭", "涂權吉", "魯明哲", 
                "萬美玲", "徐巧芯", "賴士葆", "呂玉玲", "邱若華", "鄭正鈐", "徐欣瑩", "林思銘", 
                "陳超明", "邱鎮軍", "顏寬恒", "楊瓊瓔", "高虹安", "廖偉翔", "黃建豪", "羅廷瑋", 
                "江啟臣", "馬文君", "游顥", "謝衣鳳"
            ]
            
            # 應用跳過邏輯
            if skip_legislators:
                original_count = len(legislators)
                legislators = [leg for leg in legislators if leg not in skip_legislators]
                logger.info(f"🚫 跳過指定立委: {skip_legislators}")
                logger.info(f"📊 過濾前: {original_count} 位立委，過濾後: {len(legislators)} 位立委")
            
            return legislators
    
    def load_events(self) -> List[str]:
        """載入事件配置（預設為空，事件通過 --event 參數指定）"""
        return []  # 事件通過命令行參數指定，不需要預載入
    
    def parse_event_keywords(self, event_string: str) -> Dict[str, List[str]]:
        """解析事件關鍵詞字符串
        
        Args:
            event_string: 格式為 "事件名:關鍵詞1,關鍵詞2;事件名2:關鍵詞3,關鍵詞4"
            
        Returns:
            Dict[str, List[str]]: 事件名稱到關鍵詞列表的映射
        """
        event_keywords = {}
        
        if not event_string:
            return event_keywords
        
        try:
            # 分割多個事件
            events = event_string.split(';')
            
            for event in events:
                if ':' in event:
                    event_name, keywords_str = event.split(':', 1)
                    event_name = event_name.strip()
                    keywords = [kw.strip() for kw in keywords_str.split(',') if kw.strip()]
                    
                    if event_name and keywords:
                        event_keywords[event_name] = keywords
                        logger.info(f"📝 事件 '{event_name}' 關鍵詞: {keywords}")
                else:
                    # 如果沒有冒號，將整個字符串作為事件名
                    event_name = event.strip()
                    if event_name:
                        event_keywords[event_name] = [event_name]
                        logger.info(f"📝 事件 '{event_name}' 使用自身作為關鍵詞")
            
            return event_keywords
            
        except Exception as e:
            logger.error(f"❌ 解析事件關鍵詞失敗: {e}")
            return {}
    
    def validate_setup(self) -> bool:
        """驗證系統設定"""
        try:
            # 檢查API keys
            has_api_key = False

            if os.getenv('GEMINI_API_KEY'):
                has_api_key = True
            elif os.path.exists('api.json'):
                try:
                    with open('api.json', 'r', encoding='utf-8') as f:
                        api_data = json.load(f)
                        if api_data.get('api_keys') and len(api_data['api_keys']) > 0:
                            has_api_key = True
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
            
            return True
            
        except Exception as e:
            logger.error(f"❌ 驗證失敗: {e}")
            return False

    def run_crawling_stage(self, days: int = None, platforms: List[str] = None, 
                          targets: List[str] = None, target_type: str = "legislator", use_proxy: bool = True,
                          skip_url_collection: bool = False, url_collection_platforms: List[str] = None,
                          event_keywords: Dict[str, List[str]] = None) -> bool:
        """
        第一階段：爬蟲數據收集
        
        Args:
            days: 爬取天數（None 表示爬取所有天數）
            platforms: 要爬取的平台列表（資料爬取階段）
            targets: 要爬取的目標列表
            target_type: 目標類型，"legislator"、"politician" 或 "event"
            use_proxy: 是否使用代理（已棄用，保留參數兼容性）
            skip_url_collection: 是否跳過URL收集
            url_collection_platforms: URL收集階段的平台列表（如果為None則使用platforms）
            event_keywords: 事件關鍵詞映射 {事件名: [關鍵詞列表]}
            
        Returns:
            bool: 爬蟲是否成功
        """
        if platforms is None:
            platforms = ['ptt', 'youtube', 'threads']
        
        # 設定URL收集平台（如果未指定則使用資料爬取平台）
        if url_collection_platforms is None:
            url_collection_platforms = platforms
        
        if targets is None:
            targets = self.legislators  # 預設使用立委名單

        # 處理事件關鍵詞
        if target_type == "event" and event_keywords:
            logger.info(f"📝 使用事件關鍵詞進行爬取: {event_keywords}")
        
        try:
            # 初始化爬蟲管理器
            self.crawler_manager = SimpleCrawlerManager()
            
            # 統一使用 crawl_all_legislators 方法，但傳入 target_type
            result = self.crawler_manager.crawl_all_legislators(
                legislators=targets,
                days=days,
                platforms=platforms,
                skip_url_collection=skip_url_collection,
                url_collection_platforms=url_collection_platforms,
                use_proxy=True,
                target_type=target_type,  # 傳入目標類型
                event_keywords=event_keywords  # 傳入事件關鍵詞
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
    
    def scan_available_data_files(self, target_type: str = "legislator") -> List[str]:
        """
        掃描現有的數據文件，獲取可用的目標列表
        
        Args:
            target_type: 目標類型，"legislator"、"politician" 或 "event"
            
        Returns:
            List[str]: 可用的目標列表
        """
        data_dir = os.path.join(self.base_dir, "crawler", "data")
        available_targets = set()
        
        if not os.path.exists(data_dir):
            logger.warning(f"⚠️ 數據目錄不存在: {data_dir}")
            return []
        
        # 掃描各平台的數據文件（支援新的資料夾結構）
        platforms = ['youtube', 'ptt', 'threads', 'facebook']
        for platform in platforms:
            platform_dir = os.path.join(data_dir, platform)
            if os.path.exists(platform_dir):
                # 檢查是否有新的子資料夾結構
                target_type_dir = os.path.join(platform_dir, target_type)
                if os.path.exists(target_type_dir):
                    # 新結構：platform/target_type/*.json
                    for filename in os.listdir(target_type_dir):
                        if filename.endswith('.json'):
                            target_name = filename.replace('.json', '')
                            available_targets.add(target_name)
                else:
                    # 舊結構：platform/*.json（向後兼容）
                    for filename in os.listdir(platform_dir):
                        if filename.endswith('.json'):
                            target_name = filename.replace('.json', '')
                            available_targets.add(target_name)
        
        # 檢查MongoDB中現有記錄的target_type，過濾掉不匹配的目標
        try:
            from pymongo import MongoClient
            client = MongoClient('mongodb://localhost:27017/')
            db = client['legislator_recall']
            collection = db['crawler_data']
            
            # 查詢該target_type的所有目標
            existing_targets = collection.distinct('target', {'target_type': target_type})
            logger.info(f"🔍 MongoDB中找到 {len(existing_targets)} 個 {target_type} 目標")
            
            # 只保留在MongoDB中確實是該類型的目標
            available_targets = available_targets.intersection(set(existing_targets))
            logger.info(f"🔍 過濾後剩餘 {len(available_targets)} 個 {target_type} 目標")
            
            client.close()
            
        except Exception as e:
            logger.warning(f"⚠️ 檢查MongoDB target_type失敗: {e}")
            # 如果檢查失敗，對於legislator類型返回空列表，避免錯誤分類
            if target_type == "legislator":
                logger.error("❌ 無法確認legislator目標，為避免錯誤分類，返回空列表")
                return []
        
        targets_list = list(available_targets)
        logger.info(f"🔍 找到 {len(targets_list)} 個目標")
        return targets_list

    def run_data_integration_stage(self, targets: List[str] = None, target_type: str = "legislator") -> bool:
        """
        第二階段：數據整合（爬蟲數據 → all_data → gemini_format）
        
        Args:
            targets: 要處理的目標列表（立委或事件）
            target_type: 目標類型，"legislator"、"politician" 或 "event"
            
        Returns:
            bool: 整合是否成功
        """
        if targets is None:
            # 動態掃描現有的數據文件
            targets = self.scan_available_data_files(target_type)
            if not targets:
                logger.warning(f"⚠️ 沒有找到任何可用的數據文件")
                return False
        
        logger.info(f"🔄 第二階段：開始執行數據整合...")
        logger.info(f"  - 目標數量: {len(targets)}")
        logger.info(f"  - 目標類型: {target_type}")
        logger.info(f"  - 流程：爬蟲數據 → all_data → gemini_format")
        
        success_count = 0
        
        for target in targets:
            try:
                logger.info(f"🔄 整合 {target} 的數據...")
                
                # 統一使用 integrate_legislator_data，傳入 target_type
                result = integrate_legislator_data(target, self.base_dir, target_type=target_type)
                
                if result:
                    success_count += 1
                    # logger.info(f"✅ {target} 數據整合完成")
                else:
                    logger.warning(f"⚠️ {target} 數據整合失敗或無數據")
                
            except Exception as e:
                logger.error(f"❌ {target} 數據整合失敗: {e}")
        
        logger.info(f"🎉 第二階段完成：數據整合成功！成功處理 {success_count}/{len(targets)} 個目標")
        return success_count > 0

    def run_mongodb_smart_update_stage(self, targets: List[str] = None, target_type: str = "legislator") -> bool:
        """
        第三階段：MongoDB智能更新（按照need_reRun邏輯）
        
        Args:
            targets: 要更新的目標列表
            target_type: 目標類型，"legislator"、"politician" 或 "event"
            
        Returns:
            bool: 更新是否成功
        """
        if targets is None:
            # 動態掃描現有的數據文件
            targets = self.scan_available_data_files(target_type)
            if not targets:
                logger.warning(f"⚠️ 沒有找到任何可用的數據文件")
                return False
        
        logger.info(f"🗄️ 第三階段：開始執行MongoDB智能更新...")
        logger.info(f"  - 目標數量: {len(targets)}")
        logger.info(f"  - 目標類型: {target_type}")
        logger.info(f"  - 邏輯：比對platform+target+user_name，智能更新need_reRun")
        
        try:
            # 智能更新MongoDB crawler_data
            success = update_mongodb_crawler_data_smart(targets, self.base_dir, target_type)
            
            if success:
                logger.info(f"✅ 第三階段完成：MongoDB智能更新成功！")
                return True
            else:
                logger.error(f"❌ 第三階段失敗：MongoDB智能更新失敗！")
                return False
        
        except Exception as e:
            logger.error(f"❌ 第三階段執行失敗: {e}")
            return False

    def run_gemini_analysis_stage(self, targets: List[str] = None, target_type: str = "legislator", batch_size: int = 1000, update_sentiment: bool = True) -> bool:
        """
        gemini-only: 只給Gemini判斷並更新數據統計
        
        流程：
        1. 從MongoDB crawler_data collection讀取需要分析的資料
        2. 使用Gemini分析情感標籤和情緒
        3. 更新MongoDB中的分析結果
        4. 重新計算統計資料
        
        Args:
            targets: 要分析的目標列表
            target_type: 目標類型，"legislator"、"politician" 或 "event"
            batch_size: 批次大小
            update_sentiment: 是否在分析後更新情感標籤
            
        Returns:
            bool: 分析是否成功
        """
        if targets is None:
            targets = self.legislators  # 預設使用立委名單
        
        logger.info(f"🧠 第四階段：開始執行Gemini分析（智能限流模式）...")
        logger.info(f"  - 目標數量: {len(targets)}")
        logger.info(f"  - 目標類型: {target_type}")
        logger.info(f"  - 批次大小: {batch_size}")
        logger.info(f"  - 分析範圍：need_reRun=true 或 情感標籤為空 或 情緒為空的用戶")
        logger.info(f"  - 限流設置：每分鐘300個請求，每小時10000個請求，每天100000個請求（付費用戶 v1 等級）")
        
        try:
            # 使用GeminiAnalyzer直接分析MongoDB中的need_reRun記錄
            from gemini_analyzer import GeminiAnalyzer
            
            analyzer = GeminiAnalyzer(self.base_dir)
            success = analyzer.analyze_mongodb_records(targets, target_type, batch_size)
            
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
    
    def run_sentiment_update_stage(self, targets: List[str] = None, target_type: str = "legislator") -> bool:
        """
        第五階段：更新情感標籤和情緒標籤
        
        Args:
            targets: 要更新的目標列表
            target_type: 目標類型，"legislator"、"politician" 或 "event"
            
        Returns:
            bool: 更新是否成功
        """
        if targets is None:
            targets = self.legislators  # 預設使用立委名單
        
        logger.info(f"🏷️ 第五階段：開始更新情感標籤...")
        logger.info(f"  - 目標數量: {len(targets)}")
        logger.info(f"  - 目標類型: {target_type}")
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

    def run_threads_optimized_crawler(self, targets: List[str] = None, target_type: str = "legislator", num_threads: int = 6) -> bool:
        """
        Threads爬蟲優化版本 - 不登入多執行緒爬取
        
        Args:
            targets: 要爬取的目標列表（立委或事件）
            target_type: 目標類型，"legislator"、"politician" 或 "event"
            num_threads: 執行緒數量
            
        Returns:
            bool: 爬取是否成功
        """
        if targets is None:
            targets = self.legislators  # 預設使用立委名單
        
        logger.info(f"🚀 Threads爬蟲優化版本啟動")
        logger.info(f"  - 目標數量: {len(targets)}")
        logger.info(f"  - 目標類型: {target_type}")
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
            
            for legislator in targets:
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
            
            # 為每個目標創建獨立的資料文件路徑
            legislator_files = {}
            for legislator in targets:
                output_file = os.path.join(output_dir, f"{legislator}.json")
                legislator_files[legislator] = output_file
            
            # 逐個處理目標
            for legislator in targets:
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
    
    def run_final_processing_stage(self, targets: List[str] = None, target_type: str = "legislator") -> bool:
        """
        第六階段：最終數據處理和統計
        
        Args:
            targets: 要處理的目標列表
            target_type: 目標類型，"legislator"、"politician" 或 "event"
            
        Returns:
            bool: 處理是否成功
        """
        if targets is None:
            targets = self.legislators  # 預設使用立委名單
        
        logger.info(f"📄 第六階段：開始執行最終數據處理...")
        logger.info(f"  - 目標數量: {len(targets)}")
        logger.info(f"  - 目標類型: {target_type}")
        logger.info(f"  - 生成：最終分析結果、統計報告")
        
        try:
            # 生成最終數據
            success1 = process_all_legislators_final_data(self.base_dir, target_type)
            
            if not success1:
                logger.warning("⚠️ 最終數據生成失敗")
            
            # 生成統計報告（使用新的時間序列分析器）
            success2 = self.generate_time_series_statistics(targets, target_type)
            
            if not success2:
                logger.warning("⚠️ 時間序列統計報告生成失敗")
            
            logger.info(f"✅ 第六階段完成：最終數據處理成功！")
            return True
            
        except Exception as e:
            logger.error(f"❌ 第六階段執行失敗: {e}")
            return False
    
    def generate_time_series_statistics(self, targets: List[str] = None, target_type: str = "legislator") -> bool:
        """
        生成時間序列統計報告（使用新的時間序列分析器）
        
        Args:
            targets: 要統計的目標列表（立委或事件）
            target_type: 目標類型，"legislator"、"politician" 或 "event"
            
        Returns:
            bool: 統計是否成功
        """
        if targets is None:
            targets = self.legislators  # 預設使用立委名單
        
        # 只處理立委和政治人物模式，事件模式跳過時間序列統計
        if target_type not in ["legislator", "politician"]:
            logger.info(f"⏭️ 跳過時間序列統計（{target_type}模式）")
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
                target_type = "立委" if target_type == "legislator" else "事件"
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
        
        
        try:
            self.backup_manager = BackupManager()
            
            if reset_youtube:
                logger.info("🔄 重置YouTube數據...")
                self.backup_manager.reset_youtube_data()
            
            # 執行備份
            backup_result = self.backup_manager.backup_all_legislators()
            
            if backup_result:
                return True
            else:
                logger.warning(f"⚠️ 備份管理部分失敗")
                return False
                
        except Exception as e:
            logger.error(f"❌ 備份管理失敗: {e}")
            return False
    
    def run_data_processing_only(self, targets: List[str] = None, target_type: str = "legislator") -> bool:
        """
        process-only: 統計crawler/data資料並轉換成gemini格式插入MongoDB
        
        流程：
        1. 掃描crawler/data目錄中的JSON檔案
        2. 整合所有平台資料成統一格式
        3. 轉換成Gemini分析格式
        4. 插入到MongoDB的crawler_data collection
        
        Args:
            targets: 要處理的目標列表（立委或事件）
            target_type: 目標類型，"legislator"、"politician" 或 "event"
            
        Returns:
            bool: 處理是否成功
        """
        if targets is None:
            # 動態掃描現有的數據文件
            targets = self.scan_available_data_files(target_type)
            if not targets:
                logger.warning(f"⚠️ 沒有找到任何可用的數據文件")
                return False
        
        try:
            logger.info(f"🔄 process-only: 開始處理 {target_type} 資料...")
            logger.info(f"📋 處理目標: {targets}")
            logger.info("📊 流程：crawler/data → 整合 → Gemini格式 → MongoDB")
            
            # 1. 數據整合階段：將crawler/data的JSON檔案整合成統一格式
            logger.info("📊 第一階段：整合crawler/data資料...")
            if not self.run_data_integration_stage(targets, target_type):
                logger.error("❌ 第一階段失敗：資料整合失敗，停止執行")
                return False
            
            # 2. MongoDB智能更新階段：將整合後的資料轉換成Gemini格式並插入MongoDB
            logger.info("💾 第二階段：轉換成Gemini格式並插入MongoDB...")
            if not self.run_mongodb_smart_update_stage(targets, target_type):
                logger.error("❌ 第二階段失敗：MongoDB插入失敗，停止執行")
                return False
            
            logger.info(f"🎉 process-only 完成！")
            logger.info("✅ 已將crawler/data資料轉換成Gemini格式並插入MongoDB")
            return True
            
        except Exception as e:
            logger.error(f"❌ process-only 執行失敗: {e}")
            return False

    def run_update_only(self, targets: List[str] = None, target_type: str = "legislator") -> bool:
        """
        update-only: 重新統計MongoDB資料
        
        流程：
        1. 從MongoDB crawler_data collection讀取資料
        2. 重新計算統計資料（發文數、按讚數、回覆數等）
        3. 更新legislators/politicians/events統計collections
        
        Args:
            targets: 要更新的目標列表（立委或事件）
            target_type: 目標類型，"legislator"、"politician" 或 "event"
            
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
                    target_type = "event"
                    targets = event_targets
                else:
                    target_type = "legislator"
                    targets = legislator_targets
                    
            except Exception as e:
                logger.error(f"❌ 查詢目標類型失敗: {e}")
                # 如果查詢失敗，默認當作立委處理
                target_type = "legislator"
        else:
            # 如果提供了目標，需要檢測模式
            event_targets = [target for target in targets if target in self.events]
            legislator_targets = [target for target in targets if target not in self.events]
            
            if event_targets and legislator_targets:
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
                target_type = "event"
                targets = event_targets
            else:
                target_type = "legislator"
                targets = legislator_targets
        
        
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
                self.generate_time_series_statistics(targets, target_type)
                logger.info("✅ 時間序列統計生成完成！")
                
                # 3.2 更新本地legislators集合（包含基本統計和文字雲，但不重複生成時間序列）
                logger.info("🔄 更新本地legislators集合...")
                from legislators_updater import LegislatorsUpdater
                updater = LegislatorsUpdater(base_dir=self.base_dir, use_gpu=True)
                logger.info(f"✅ 立委更新器初始化成功")
                
                # 根據 target_type 決定要更新的集合
                if target_type == "legislator":
                    legislators_to_update = targets if targets else []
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
                elif target_type == "politician":
                    politicians_to_update = targets if targets else []
                    if not politicians_to_update:
                        logger.info("📋 未指定政治人物，將更新所有政治人物數據")
                        # 從MongoDB獲取所有政治人物名稱
                        try:
                            from pymongo import MongoClient
                            client = MongoClient('mongodb://localhost:27017/')
                            db = client['legislator_recall']
                            politicians_collection = db['politicians']
                            all_politicians = politicians_collection.distinct('name')
                            politicians_to_update = all_politicians
                            logger.info(f"📊 從MongoDB獲取到 {len(politicians_to_update)} 位政治人物")
                            client.close()
                        except Exception as e:
                            logger.error(f"❌ 獲取政治人物列表失敗: {e}")
                            politicians_to_update = []
                elif target_type == "event":
                    events_to_update = targets if targets else []
                    if not events_to_update:
                        logger.info("📋 未指定事件，將更新所有事件數據")
                        # 從MongoDB獲取所有事件名稱
                        try:
                            from pymongo import MongoClient
                            client = MongoClient('mongodb://localhost:27017/')
                            db = client['legislator_recall']
                            events_collection = db['events']
                            all_events = events_collection.distinct('name')
                            events_to_update = all_events
                            logger.info(f"📊 從MongoDB獲取到 {len(events_to_update)} 個事件")
                            client.close()
                        except Exception as e:
                            logger.error(f"❌ 獲取事件列表失敗: {e}")
                            events_to_update = []
                else:
                    legislators_to_update = []
                    politicians_to_update = []
                    events_to_update = []
                
                if legislators_to_update:
                    logger.info(f"🔄 開始更新 {len(legislators_to_update)} 位立委數據...")
                    success = updater.update_targets_parallel(legislators_to_update, "legislator", max_workers=12)
                    if success:
                        logger.info("✅ 本地立委數據更新完成")
                    else:
                        logger.warning("⚠️ 部分立委數據更新失敗")
                        return False
                elif politicians_to_update:
                    logger.info(f"🔄 開始更新 {len(politicians_to_update)} 位政治人物數據...")
                    # 使用統一的更新器處理政治人物，但存儲到 politicians 集合
                    success = updater.update_targets_parallel(politicians_to_update, "politician", max_workers=12)
                    if success:
                        logger.info("✅ 本地政治人物數據更新完成")
                    else:
                        logger.warning("⚠️ 部分政治人物數據更新失敗")
                        return False
                elif events_to_update:
                    logger.info(f"🔄 開始更新 {len(events_to_update)} 個事件數據...")
                    # 使用統一的更新器處理事件，但存儲到 events 集合
                    success = updater.update_targets_parallel(events_to_update, "event", max_workers=12)
                    if success:
                        logger.info("✅ 本地事件數據更新完成")
                    else:
                        logger.warning("⚠️ 部分事件數據更新失敗")
                        return False
                else:
                    logger.warning("⚠️ 沒有立委、政治人物或事件需要更新")
                
                # 清理資源
                updater.close()
                logger.info("✅ 立委更新器資源清理完成")
                
                # 5. 同步到 Atlas（用更新後的資料覆蓋Atlas）
                logger.info("☁️ 同步更新後的數據到 Atlas...")
                try:
                    from sync_atlas import sync_legislators_to_atlas, sync_politicians_to_atlas, sync_events_to_atlas
                    
                    # 根據目標類型同步相應的集合
                    sync_success = True
                    if legislators_to_update:
                        sync_success &= sync_legislators_to_atlas(legislators_to_update)
                    if politicians_to_update:
                        sync_success &= sync_politicians_to_atlas(politicians_to_update)
                    if events_to_update:
                        sync_success &= sync_events_to_atlas(events_to_update)
                    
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
        return self.run_update_only(targets, "legislator")
    
    def _update_events_only(self, targets: List[str]) -> bool:
        """只更新事件數據"""
        return self.run_update_only(targets, "event")
    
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

    # ==================== 異步處理方法 ====================
    
    def add_batch(self, target_type: str, targets: List[str], 
                  event_keywords: Optional[Dict[str, List[str]]] = None,
                  days: int = 7, platforms: List[str] = None) -> str:
        """添加新批次"""
        import time
        import random
        # 使用微秒時間戳 + 隨機數確保唯一性
        timestamp = f"{datetime.now().strftime('%Y%m%d_%H%M%S')}_{int(time.time() * 1000000) % 1000000}_{random.randint(1000, 9999)}"
        batch_id = f"{target_type}_{timestamp}"
        
        batch = BatchItem(
            batch_id=batch_id,
            target_type=target_type,
            targets=targets,
            event_keywords=event_keywords,
            days=days,
            platforms=platforms or ['ptt', 'youtube', 'threads']
        )
        
        self.batches[batch_id] = batch
        self.batch_queue.put(batch_id)
        self._save_batch_status()
        
        logger.info(f"✅ 添加批次 {batch_id}: {target_type} - {targets}")
        return batch_id
    
    def get_next_batch(self) -> Optional[BatchItem]:
        """獲取下一個待處理的批次"""
        try:
            batch_id = self.batch_queue.get_nowait()
            return self.batches.get(batch_id)
        except queue.Empty:
            return None
    
    def update_batch_status(self, batch_id: str, status: BatchStatus, 
                          error_message: Optional[str] = None):
        """更新批次狀態"""
        if batch_id in self.batches:
            batch = self.batches[batch_id]
            batch.status = status
            
            if status == BatchStatus.CRAWLING and batch.started_at is None:
                batch.started_at = datetime.now()
            elif status in [BatchStatus.COMPLETED, BatchStatus.FAILED]:
                batch.completed_at = datetime.now()
            
            if error_message:
                batch.error_message = error_message
            
            self._save_batch_status()
            logger.info(f"📊 批次 {batch_id} 狀態更新: {status.value}")
    
    def get_crawled_batches(self) -> List[BatchItem]:
        """獲取爬蟲完成待處理的批次"""
        return [batch for batch in self.batches.values() 
                if batch.status == BatchStatus.CRAWLED]
    
    def get_all_batches(self) -> List[BatchItem]:
        """獲取所有批次"""
        return list(self.batches.values())
    
    def _print_batch_status(self):
        """顯示當前批次狀態 - 簡化版"""
        try:
            active_batches = [batch for batch in self.batches.values() 
                             if batch.status in [BatchStatus.CRAWLING, BatchStatus.INTEGRATING, 
                                               BatchStatus.UPDATING, BatchStatus.ANALYZING]]
            
            if active_batches:
                print(f"📊 處理中: {len(active_batches)} 個批次")
                for batch in active_batches:
                    print(f"  🔄 {batch.batch_id}: {batch.target_type} - {batch.targets}")
        except (ValueError, OSError) as e:
            # 忽略 I/O 錯誤，避免在線程中崩潰
            logger.debug(f"批次狀態顯示跳過: {e}")
    
    def _save_batch_status(self):
        """保存批次狀態"""
        try:
            data = {}
            for batch_id, batch in self.batches.items():
                batch_dict = {
                    'batch_id': batch.batch_id,
                    'target_type': batch.target_type,
                    'targets': batch.targets,
                    'event_keywords': batch.event_keywords,
                    'days': batch.days,
                    'platforms': batch.platforms,
                    'status': batch.status.value,
                    'created_at': batch.created_at.isoformat() if batch.created_at else None,
                    'started_at': batch.started_at.isoformat() if batch.started_at else None,
                    'completed_at': batch.completed_at.isoformat() if batch.completed_at else None,
                    'error_message': batch.error_message
                }
                data[batch_id] = batch_dict
            
            with open(self.status_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"❌ 保存批次狀態失敗: {e}")
    
    def _load_batch_status(self):
        """載入批次狀態"""
        if os.path.exists(self.status_file):
            try:
                with open(self.status_file, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    for batch_id, batch_data in data.items():
                        batch = BatchItem(**batch_data)
                        batch.status = BatchStatus(batch.status)
                        if batch.created_at:
                            batch.created_at = datetime.fromisoformat(batch.created_at)
                        if batch.started_at:
                            batch.started_at = datetime.fromisoformat(batch.started_at)
                        if batch.completed_at:
                            batch.completed_at = datetime.fromisoformat(batch.completed_at)
                        self.batches[batch_id] = batch
                logger.info(f"✅ 載入 {len(self.batches)} 個批次狀態")
            except Exception as e:
                logger.error(f"❌ 載入批次狀態失敗: {e}")
    
    def start_async_processing(self):
        """開始異步處理"""
        self.running = True
        
        # 載入現有狀態
        self._load_batch_status()
        
        # 啟動爬蟲線程
        self.crawling_thread = threading.Thread(target=self._crawling_worker, daemon=True)
        self.crawling_thread.start()
        
        # 啟動處理線程（數據整合 + MongoDB更新 + Gemini分析）
        self.processing_thread = threading.Thread(target=self._processing_worker, daemon=True)
        self.processing_thread.start()
        
        logger.info("🚀 異步處理器已啟動")
    
    def stop_async_processing(self):
        """停止異步處理"""
        self.running = False
        
        # 清理所有 WebDriver 實例
        try:
            if hasattr(self, 'crawler_manager') and self.crawler_manager:
                if hasattr(self.crawler_manager, 'webdriver_pool'):
                    self.crawler_manager.webdriver_pool.cleanup_all()
        except Exception as e:
            logger.warning(f"⚠️ 清理 WebDriver 時發生錯誤: {e}")
        
        logger.info("⏹️ 異步處理器已停止")
    
    def _crawling_worker(self):
        """爬蟲工作線程 - 嚴格按順序執行爬蟲階段，一個批次完成後才開始下一個"""
        while self.running:
            try:
                # 獲取待爬蟲的批次（按創建時間排序）
                pending_batches = [batch for batch in self.batches.values() 
                                 if batch.status == BatchStatus.PENDING]
                pending_batches.sort(key=lambda x: x.created_at)
                
                if not pending_batches:
                    # 檢查是否所有批次都已完成
                    all_batches = self.get_all_batches()
                    if all_batches:
                        completed_count = sum(1 for b in all_batches if b.status in [BatchStatus.COMPLETED, BatchStatus.FAILED])
                        if completed_count == len(all_batches):
                            logger.info("🎉 所有批次已完成，爬蟲工作線程退出")
                            break
                    time.sleep(1)
                    continue
                
                # 獲取第一個待處理的批次
                batch = pending_batches[0]
                
                # 檢查是否有前一個批次正在爬蟲
                # 如果有，則等待其完成
                crawling_batches = [b for b in self.batches.values() 
                                  if b.status == BatchStatus.CRAWLING]
                
                if crawling_batches:
                    logger.info(f"⏳ 等待前一個批次爬蟲完成後再開始批次 {batch.batch_id}")
                    time.sleep(2)
                    continue
                
                # 顯示當前處理中的批次
                self._print_batch_status()
                
                logger.info(f"🔄 開始批次 {batch.batch_id}: {batch.target_type} - {batch.targets}")
                self.update_batch_status(batch.batch_id, BatchStatus.CRAWLING)
                
                # 只執行爬蟲階段
                success = self._execute_batch_crawling(batch)
                
                if success:
                    logger.info(f"⏳ 批次 {batch.batch_id} 爬蟲完成，等待數據處理...")
                    self.update_batch_status(batch.batch_id, BatchStatus.CRAWLED)
                    logger.info(f"✅ 批次 {batch.batch_id} 狀態已更新為 CRAWLED")
                else:
                    logger.error(f"❌ 批次 {batch.batch_id} 爬蟲失敗")
                    self.update_batch_status(batch.batch_id, BatchStatus.FAILED, "爬蟲失敗")
                
            except Exception as e:
                logger.error(f"❌ 爬蟲工作線程錯誤: {e}")
                import traceback
                logger.error(f"詳細錯誤: {traceback.format_exc()}")
                time.sleep(5)
    
    def _processing_worker(self):
        """處理工作線程 - 數據整合 + MongoDB更新 + Gemini分析（按順序）"""
        while self.running:
            try:
                # 獲取爬蟲完成待處理的批次
                crawled_batches = self.get_crawled_batches()
                if not crawled_batches:
                    # 調試：顯示當前所有批次的狀態
                    all_batches = self.get_all_batches()
                    if all_batches:
                        status_counts = {}
                        for batch in all_batches:
                            status = batch.status.value
                            status_counts[status] = status_counts.get(status, 0) + 1
                        logger.debug(f"🔍 當前批次狀態: {status_counts}")
                    time.sleep(1)
                    continue
                
                # 按創建時間排序，確保按順序處理
                crawled_batches.sort(key=lambda x: x.created_at)
                
                # 處理第一個批次（確保順序）
                batch = crawled_batches[0]
                if batch.status != BatchStatus.CRAWLED:
                    logger.debug(f"⏭️ 跳過批次 {batch.batch_id}，狀態: {batch.status.value}")
                    continue
                
                logger.info(f"🔄 開始處理批次 {batch.batch_id}: {batch.target_type} - {batch.targets}")
                logger.info(f"📊 找到 {len(crawled_batches)} 個待處理的批次")
                
                # 數據整合
                logger.info(f"  📊 數據整合...")
                self.update_batch_status(batch.batch_id, BatchStatus.INTEGRATING)
                success = self._execute_batch_integration(batch)
                if not success:
                    self.update_batch_status(batch.batch_id, BatchStatus.FAILED, "數據整合失敗")
                    continue
                
                # MongoDB更新
                logger.info(f"  🗄️ MongoDB更新...")
                self.update_batch_status(batch.batch_id, BatchStatus.UPDATING)
                success = self._execute_batch_mongodb_update(batch)
                if not success:
                    self.update_batch_status(batch.batch_id, BatchStatus.FAILED, "MongoDB更新失敗")
                    continue
                
                # Gemini分析（需要按順序進行）
                with self.gemini_lock:
                    logger.info(f"  🧠 Gemini分析...")
                    self.update_batch_status(batch.batch_id, BatchStatus.ANALYZING)
                    success = self._execute_batch_gemini_analysis(batch)
                    if not success:
                        self.update_batch_status(batch.batch_id, BatchStatus.FAILED, "Gemini分析失敗")
                        continue
                
                # 完成
                logger.info(f"✅ 批次 {batch.batch_id} 完成")
                self.update_batch_status(batch.batch_id, BatchStatus.COMPLETED)
                
            except Exception as e:
                logger.error(f"❌ 處理工作線程錯誤: {e}")
                time.sleep(5)
    
    def _execute_batch_crawling(self, batch: BatchItem) -> bool:
        """執行批次爬蟲階段"""
        try:
            if not self.crawler_manager:
                self.crawler_manager = SimpleCrawlerManager()
            
            # 只執行爬蟲階段
            if batch.target_type == "legislator":
                result = self.crawler_manager.crawl_only(
                    legislators=batch.targets,
                    days=batch.days,
                    platforms=batch.platforms,
                    target_type="legislator"
                )
            elif batch.target_type == "politician":
                result = self.crawler_manager.crawl_only(
                    legislators=batch.targets,
                    days=batch.days,
                    platforms=batch.platforms,
                    target_type="politician"
                )
            elif batch.target_type == "event":
                result = self.crawler_manager.crawl_only(
                    legislators=batch.targets,
                    days=batch.days,
                    platforms=batch.platforms,
                    target_type="event",
                    event_keywords=batch.event_keywords
                )
            else:
                logger.error(f"❌ 未知的目標類型: {batch.target_type}")
                return False
            
            return result.get('success', False)
        except Exception as e:
            logger.error(f"❌ 批次爬蟲執行失敗: {e}")
            return False
    
    def _execute_batch_integration(self, batch: BatchItem) -> bool:
        """執行批次數據整合"""
        try:
            if batch.target_type == "legislator":
                for target in batch.targets:
                    result = integrate_legislator_data(target, self.base_dir, "legislator")
                    if not result:
                        logger.error(f"❌ 立委 {target} 數據整合失敗")
                        return False
            elif batch.target_type == "politician":
                for target in batch.targets:
                    result = integrate_legislator_data(target, self.base_dir, "politician")
                    if not result:
                        logger.error(f"❌ 政治人物 {target} 數據整合失敗")
                        return False
            elif batch.target_type == "event":
                for target in batch.targets:
                    result = integrate_event_data(target, self.base_dir)
                    if not result:
                        logger.error(f"❌ 事件 {target} 數據整合失敗")
                        return False
            
            return True
        except Exception as e:
            logger.error(f"❌ 批次數據整合失敗: {e}")
            return False
    
    def _execute_batch_mongodb_update(self, batch: BatchItem) -> bool:
        """執行批次MongoDB更新"""
        try:
            if batch.target_type == "legislator":
                result = update_mongodb_crawler_data_smart(
                    targets=batch.targets,
                    base_dir=self.base_dir,
                    target_type="legislator"
                )
            elif batch.target_type == "politician":
                result = update_mongodb_crawler_data_smart(
                    targets=batch.targets,
                    base_dir=self.base_dir,
                    target_type="politician"
                )
            elif batch.target_type == "event":
                result = update_mongodb_crawler_data_smart(
                    targets=batch.targets,
                    base_dir=self.base_dir,
                    target_type="event"
                )
            else:
                logger.error(f"❌ 未知的目標類型: {batch.target_type}")
                return False
            
            return result
        except Exception as e:
            logger.error(f"❌ 批次MongoDB更新失敗: {e}")
            return False
    
    def _execute_batch_gemini_analysis(self, batch: BatchItem) -> bool:
        """執行批次Gemini分析"""
        try:
            from gemini_analyzer import GeminiAnalyzer
            gemini_analyzer = GeminiAnalyzer(self.base_dir)
            
            if batch.target_type == "legislator":
                result = gemini_analyzer.analyze_mongodb_records(
                    targets=batch.targets,
                    target_type="legislator"
                )
            elif batch.target_type == "politician":
                result = gemini_analyzer.analyze_mongodb_records(
                    targets=batch.targets,
                    target_type="politician"
                )
            elif batch.target_type == "event":
                result = gemini_analyzer.analyze_mongodb_records(
                    targets=batch.targets,
                    target_type="event"
                )
            else:
                logger.error(f"❌ 未知的目標類型: {batch.target_type}")
                return False
            
            return result
        except Exception as e:
            logger.error(f"❌ 批次Gemini分析失敗: {e}")
            return False
    
    def print_batch_status(self):
        """打印批次狀態"""
        print("\n" + "="*80)
        print("批次處理狀態")
        print("="*80)
        
        for batch_id, batch in self.batches.items():
            status_icon = {
                BatchStatus.PENDING: "⏳",
                BatchStatus.CRAWLING: "🕷️",
                BatchStatus.CRAWLED: "📦",
                BatchStatus.INTEGRATING: "🔄",
                BatchStatus.UPDATING: "💾",
                BatchStatus.ANALYZING: "🧠",
                BatchStatus.COMPLETED: "✅",
                BatchStatus.FAILED: "❌"
            }.get(batch.status, "❓")
            
            duration = ""
            if batch.started_at and batch.completed_at:
                duration = f" ({(batch.completed_at - batch.started_at).total_seconds():.1f}s)"
            elif batch.started_at:
                duration = f" ({(datetime.now() - batch.started_at).total_seconds():.1f}s)"
            
            print(f"{status_icon} {batch_id}: {batch.target_type} - {batch.targets} - {batch.status.value}{duration}")
            if batch.error_message:
                print(f"   錯誤: {batch.error_message}")
        
        print("="*80)
    
    def wait_for_completion(self, timeout: Optional[int] = None):
        """等待所有批次完成"""
        start_time = time.time()
        
        while self.running:
            pending = [batch for batch in self.batches.values() if batch.status == BatchStatus.PENDING]
            processing = [batch for batch in self.batches.values() 
                         if batch.status in [BatchStatus.CRAWLING, BatchStatus.INTEGRATING, 
                                           BatchStatus.UPDATING, BatchStatus.ANALYZING]]
            
            if not pending and not processing:
                logger.info("✅ 所有批次處理完成")
                break
            
            if timeout and (time.time() - start_time) > timeout:
                logger.warning(f"⏰ 等待超時 ({timeout}s)")
                break
            
            time.sleep(1)

    # ==================== 原有方法 ====================
    
    def run_intelligent_pipeline(self, days: int = None, platforms: List[str] = None,
                               legislators: List[str] = None, targets: List[str] = None,
                               target_type: str = "legislator", use_proxy: bool = True,
                               skip_url_collection: bool = False, no_backup: bool = False,
                               reset_youtube: bool = False, url_collection_platforms: List[str] = None) -> bool:
        """
        執行智能完整流程
        
        Args:
            days: 爬取天數（None 表示爬取所有天數）
            platforms: 要爬取的平台列表（資料爬取階段）
            legislators: 要處理的立委列表（已棄用，使用targets替代）
            targets: 要處理的目標列表（立委或事件）
            target_type: 目標類型（"legislator"、"politician" 或 "event"）
            use_proxy: 是否使用代理（已棄用，保留參數兼容性）
            skip_url_collection: 是否跳過URL收集
            no_backup: 是否跳過備份
            reset_youtube: 是否重置YouTube數據
            url_collection_platforms: URL收集階段的平台列表（如果為None則使用platforms）
            
        Returns:
            bool: 流程是否成功
        """
        
        try:
            # 0. 備份管理（可選）
            if not self.run_backup_management(no_backup, reset_youtube):
                logger.warning("⚠️ 備份管理失敗，但繼續執行")
            
            # 使用 targets 和 target_type 參數
            if targets is None:
                targets = self.legislators  # 預設使用立委名單
            
            # 1. 爬蟲階段
            if not self.run_crawling_stage(days, platforms, targets, target_type, False, skip_url_collection, url_collection_platforms, None):
                logger.error("❌ 第一階段失敗：爬蟲數據收集失敗，停止執行")
                return False
            
            # 2. 數據整合階段
            if not self.run_data_integration_stage(targets, target_type):
                logger.error("❌ 第二階段失敗：數據整合失敗，停止執行")
                return False
            
            # 3. MongoDB智能更新階段
            if not self.run_mongodb_smart_update_stage(targets, target_type):
                logger.error("❌ 第三階段失敗：MongoDB智能更新失敗，停止執行")
                return False
            
            # 4. Gemini分析階段
            if not self.run_gemini_analysis_stage(targets, target_type):
                logger.error("❌ 第四階段失敗：Gemini分析失敗，停止執行")
                return False
            
            # 5. 情感標籤更新階段
            if not self.run_sentiment_update_stage(targets, target_type):
                logger.error("❌ 第五階段失敗：情感標籤更新失敗，停止執行")
                return False
            
            # 6. 最終數據處理階段
            if not self.run_final_processing_stage(targets, target_type):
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
  python main.py --process-only                      # 統計crawler/data資料並轉換成gemini格式插入MongoDB
  python main.py --update-only                       # 重新統計MongoDB資料（發文數、按讚數、回覆數等）
  python main.py --gemini-only                       # 只給Gemini判斷並更新數據統計
  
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
    parser.add_argument('--legislators', nargs='*',
                       help='指定要處理的立委姓名，不指定則處理所有立委')
    parser.add_argument('--politicians', nargs='+',
                       help='指定要處理的政治人物姓名（與立委相同但標記為politician類型）')
    parser.add_argument('--events', nargs='+',
                       help='指定要爬取的事件名稱（已棄用，請使用 --event）')
    parser.add_argument('--event', type=str,
                       help='指定要爬取的事件，格式：事件名:關鍵詞1,關鍵詞2;事件名2:關鍵詞3,關鍵詞4')
    parser.add_argument('--skip-legislators', nargs='+',
                       help='指定要跳過的立委姓名列表')
    
    # 異步處理參數
    parser.add_argument('--async-mode', action='store_true',
                       help='啟用異步處理模式，支持多參數並行處理')
    parser.add_argument('--batch-size', type=int, default=5,
                       help='每批處理的目標數量（異步模式）')
    parser.add_argument('--wait-timeout', type=int, default=None,
                       help='等待所有批次完成的超時時間（秒）')
    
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
    parser.add_argument('--url-collection-platforms', nargs='+',
                       choices=['ptt', 'youtube', 'threads'],
                       help='指定URL收集階段的平台（如果未指定則使用--platforms）')
    parser.add_argument('--gemini-only', action='store_true',
                       help='只執行Gemini分析，分析need_reRun=true或情感標籤/情緒為空的用戶，跳過爬蟲和數據整合')
    parser.add_argument('--process-only', action='store_true',
                       help='跳過爬蟲和Gemini分析，專注於資料統整和儲存到crawler_data，適用於有新crawler數據但不想重新爬蟲')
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

def run_async_mode(args):
    """異步處理模式"""
    logger.info("🚀 啟動異步處理模式")
    
    # 創建分析器實例
    analyzer = IntelligentSocialMediaAnalyzer(args.base_dir)
    
    if args.skip_legislators:
        analyzer.legislators = analyzer.load_legislators(
            skip_legislators=args.skip_legislators
        )
    else:
        logger.info(f"🔍 調試: 沒有指定跳過立委，使用原始列表")
    
    # 處理事件參數
    event_keywords = {}
    if args.event:
        event_keywords = analyzer.parse_event_keywords(args.event)
        if not event_keywords:
            logger.error("❌ 事件參數解析失敗")
            return 1
    
    # 添加批次
    batch_ids = []
    
    # 添加立委批次
    if args.legislators is not None:  # 檢查是否指定了 --legislators 參數
        # 如果沒有指定具體立委，使用所有立委
        if len(args.legislators) == 0:
            legislators = analyzer.legislators
        else:
            legislators = args.legislators
        
        # 按批次大小分組
        for i in range(0, len(legislators), args.batch_size):
            batch_targets = legislators[i:i + args.batch_size]
            batch_id = analyzer.add_batch(
                target_type="legislator",
                targets=batch_targets,
                days=args.days,
                platforms=args.platforms
            )
            batch_ids.append(batch_id)
            logger.info(f"✅ 添加立委批次 {batch_id}: {batch_targets}")
    
    # 添加政治人物批次
    if args.politicians:
        for i in range(0, len(args.politicians), args.batch_size):
            batch_targets = args.politicians[i:i + args.batch_size]
            batch_id = analyzer.add_batch(
                target_type="politician",
                targets=batch_targets,
                days=args.days,
                platforms=args.platforms
            )
            batch_ids.append(batch_id)
            logger.info(f"✅ 添加政治人物批次 {batch_id}: {batch_targets}")
    
    # 添加事件批次
    if args.event and event_keywords:
        for event_name in event_keywords.keys():
            batch_id = analyzer.add_batch(
                target_type="event",
                targets=[event_name],
                event_keywords={event_name: event_keywords[event_name]},
                days=args.days,
                platforms=args.platforms
            )
            batch_ids.append(batch_id)
            logger.info(f"✅ 添加事件批次 {batch_id}: {event_name}")
    
    if not batch_ids:
        logger.error("❌ 沒有添加任何批次")
        return 1
    
    # 0. 備份管理（異步模式前執行）
    logger.info("💾 異步模式：開始備份管理...")
    if not analyzer.run_backup_management(no_backup=args.no_backup, reset_youtube=args.reset_youtube_data):
        logger.warning("⚠️ 備份管理失敗，但繼續執行異步處理")
    else:
        logger.info("✅ 備份管理完成")
    
    # 啟動異步處理
    analyzer.start_async_processing()
    
    try:
        # 等待完成
        analyzer.wait_for_completion(timeout=args.wait_timeout)
        
        # 打印最終狀態
        analyzer.print_batch_status()
        
        logger.info("🎉 異步處理完成")
        return 0
        
    except KeyboardInterrupt:
        logger.info("⏹️ 用戶中斷處理")
        analyzer.stop_async_processing()
        return 1
    except Exception as e:
        logger.error(f"❌ 異步處理錯誤: {e}")
        analyzer.stop_async_processing()
        return 1

def main():
    """主函數"""
    args = parse_arguments()
    
    # 檢查是否同時指定了多個模式
    mode_count = sum([bool(args.legislators), bool(args.politicians), bool(args.events), bool(args.event)])
    
    # 如果啟用異步模式，允許多個模式並行處理
    if mode_count > 1 and not args.async_mode:
        logger.error("❌ 不能同時指定多個模式參數")
        logger.info("請選擇以下其中一種模式：")
        logger.info("  - 立委模式: python main.py --legislators 高虹安 牛煦庭")
        logger.info("  - 政治人物模式: python main.py --politicians 高虹安 牛煦庭")
        logger.info("  - 事件模式: python main.py --event 普發10000:普發一萬,現金發放")
        logger.info("  - 異步模式: python main.py --async-mode --legislators 高虹安 --politicians 牛煦庭 --event 普發10000:普發一萬")
        return 1
    
    # 如果啟用異步模式，使用異步處理器
    if args.async_mode:
        return run_async_mode(args)
    
    # 處理事件參數
    event_keywords = {}
    if args.event:
        # 創建臨時分析器實例來解析事件參數
        temp_analyzer = IntelligentSocialMediaAnalyzer(args.base_dir)
        event_keywords = temp_analyzer.parse_event_keywords(args.event)
        if not event_keywords:
            logger.error("❌ 事件參數解析失敗")
            return 1
        logger.info(f"📝 解析到 {len(event_keywords)} 個事件")
    
    # 確定目標和目標類型
    if args.legislators:
        targets = args.legislators
        target_type = "legislator"
    elif args.politicians:
        targets = args.politicians
        target_type = "politician"
    elif args.event:
        targets = list(event_keywords.keys())
        target_type = "event"
    elif args.events:  # 向後兼容
        targets = args.events
        target_type = "event"
        logger.warning("⚠️ --events 參數已棄用，請使用 --event 參數")
    else:
        # 預設為立委模式
        targets = None
        target_type = "legislator"
    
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
            success = analyzer.run_data_processing_only(targets=targets, target_type=target_type)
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
            success = analyzer.run_update_only(targets=targets, target_type=target_type)
            if success:
                logger.info("✅ 更新階段完成！")
                return 0
            else:
                logger.error("❌ 更新階段失敗！")
                return 1
        # 檢查是否只執行Gemini分析
        elif args.gemini_only:
            logger.info("🧠 gemini-only 模式...")
            success = analyzer.run_gemini_analysis_stage(targets=targets, target_type=target_type)
            if success:
                logger.info("✅ Gemini分析完成！")
                
                # 生成時間序列統計數據
                logger.info("📊 生成時間序列統計數據...")
                try:
                    analyzer.generate_time_series_statistics(targets, target_type)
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
                    # 根據 target_type 決定要更新的集合
                    if target_type == "legislator":
                        legislators_to_update = targets if targets else []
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
                    elif target_type == "politician":
                        politicians_to_update = targets if targets else []
                        if not politicians_to_update:
                            logger.info("📋 未指定政治人物，將更新所有政治人物數據")
                            # 從MongoDB獲取所有政治人物名稱
                            try:
                                from pymongo import MongoClient
                                client = MongoClient('mongodb://localhost:27017/')
                                db = client['legislator_recall']
                                politicians_collection = db['politicians']
                                all_politicians = politicians_collection.distinct('name')
                                politicians_to_update = all_politicians
                                logger.info(f"📊 從MongoDB獲取到 {len(politicians_to_update)} 位政治人物")
                                client.close()
                            except Exception as e:
                                logger.error(f"❌ 獲取政治人物列表失敗: {e}")
                                politicians_to_update = []
                    else:
                        legislators_to_update = []
                        politicians_to_update = []
                    
                    if legislators_to_update:
                        logger.info(f"🔄 開始更新 {len(legislators_to_update)} 位立委數據...")
                        success = updater.update_targets_parallel(legislators_to_update, "legislator", max_workers=12)
                        if success:
                            logger.info("✅ 立委數據更新完成")
                        else:
                            logger.warning("⚠️ 部分立委數據更新失敗")
                    elif politicians_to_update:
                        logger.info(f"🔄 開始更新 {len(politicians_to_update)} 位政治人物數據...")
                        success = updater.update_targets_parallel(politicians_to_update, "politician", max_workers=12)
                        if success:
                            logger.info("✅ 政治人物數據更新完成")
                        else:
                            logger.warning("⚠️ 部分政治人物數據更新失敗")
                    else:
                        logger.warning("⚠️ 沒有立委或政治人物需要更新")
                    
                    # 同步到Atlas MongoDB
                    logger.info("☁️ 同步到Atlas MongoDB...")
                    if updater.atlas_mongo_client:
                        if legislators_to_update:
                            success = updater._sync_to_atlas(legislators_to_update)
                        elif politicians_to_update:
                            success = updater._sync_politicians_to_atlas(politicians_to_update)
                        else:
                            success = True
                        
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
                target_type=target_type,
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
                target_type=target_type,
                use_proxy=True,  # 啟用代理功能
                skip_url_collection=args.skip_url_collection,
                no_backup=args.no_backup,
                reset_youtube=args.reset_youtube_data,
                url_collection_platforms=args.url_collection_platforms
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