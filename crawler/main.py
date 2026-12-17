#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
立委罷免數據爬蟲系統 - 新架構版
智能流程：爬蟲 → 數據整合 → MongoDB智能更新 → Gemini分析 → 結果更新 → 統計
"""

import io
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

# Ensure both backend/ and backend/crawler/ are importable when running
# `python main.py` from backend/crawler.
current_dir = os.path.dirname(os.path.abspath(__file__))
backend_dir = os.path.dirname(current_dir)
for path in (backend_dir, current_dir):
    if path not in sys.path:
        sys.path.insert(0, path)

try:
    from crawler.pipeline.simple_crawler_manager import SimpleCrawlerManager
    from crawler.pipeline.backup_manager import BackupManager
    from crawler.pipeline.data_integrator import integrate_legislator_data, integrate_event_data
    from crawler.pipeline.final_processor import process_all_legislators_final_data
    from crawler.pipeline.smart_processor import update_mongodb_crawler_data_smart, update_sentiment_labels_from_gemini, generate_legislators_statistics
    from crawler.pipeline.time_series_analyzer import TimeSeriesAnalyzer
except ImportError as e:
    print(f"Import failed after crawler restructure: {e}")
    sys.exit(1)

# 設置日誌（Windows 下重定向 stdout 為 utf-8 避免 cp950 無法輸出 emoji）
if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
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
        # 🔥 修正 base_dir 路徑：如果 base_dir 是 scripts 目錄，自動調整為上一層（backend 目錄）
        base_dir = os.path.abspath(base_dir)
        if os.path.basename(base_dir) == "scripts":
            # 如果 base_dir 是 scripts 目錄，調整為上一層
            base_dir = os.path.dirname(base_dir)
            logger.info(f"🔧 檢測到 base_dir 是 scripts 目錄，自動調整為: {base_dir}")
        
        # 驗證 crawler 目錄是否存在
        crawler_path = os.path.join(base_dir, "crawler")
        if not os.path.exists(crawler_path):
            logger.warning(f"⚠️ 找不到 crawler 目錄: {crawler_path}")
            logger.warning(f"💡 請確認 base_dir 設置正確（應該是 backend 目錄）")
        
        self.base_dir = base_dir
        self.legislators = self.load_legislators()
        self.politicians = self.load_politicians()
        self.events = self.load_events()
        
        # Ollama 設定（預設使用 Gemini）
        self.use_ollama = False
        self.ollama_model = "qwen2:7b-instruct-q4_K_M"
        self.ollama_workers = None  # 預設自動調整
        self.crawler_manager = None
        self.backup_manager = None
        
        # 異步處理相關
        self.skip_gemini = False  # 是否跳過Gemini分析
        self.batches = {}  # 批次管理
        self.batch_queue = queue.Queue()
        self.running = False
        self.crawling_thread = None
        self.processing_thread = None
        self.gemini_lock = threading.Lock()
        self.batch_lock = threading.Lock()  # 🔥 批次狀態鎖，保護批次字典的線程安全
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
    
    def load_politicians(self, skip_politicians: List[str] = None) -> List[str]:
        """從 MongoDB politicians 集合動態載入政治人物名單"""
        try:
            from pymongo import MongoClient
            client = MongoClient('mongodb://localhost:27017/')
            db = client['legislator_recall']
            politicians_collection = db['politicians']
            
            # 從 MongoDB 獲取所有政治人物名稱
            politicians = politicians_collection.distinct('name')
            client.close()
            
            # 如果指定要跳過的政治人物
            if skip_politicians:
                original_count = len(politicians)
                politicians = [pol for pol in politicians if pol not in skip_politicians]
                logger.info(f"🚫 跳過指定政治人物: {skip_politicians}")
            
            logger.info(f"📊 從 MongoDB 載入 {len(politicians)} 位政治人物")
            return politicians
            
        except Exception as e:
            logger.error(f"❌ 從 MongoDB 載入政治人物名單失敗: {e}")
            logger.info("🔄 使用預設政治人物名單...")
            # 備用預設名單
            politicians = [
               "蔡志弘"
            ]
            logger.info(f"📊 使用預設政治人物名單: {len(politicians)} 位")
            return politicians

    def load_events(self) -> List[str]:
        """從 MongoDB events 集合動態載入事件名單"""
        try:
            from pymongo import MongoClient
            client = MongoClient('mongodb://localhost:27017/')
            db = client['legislator_recall']
            events_collection = db['events']
            
            # 從 MongoDB 獲取所有事件名稱
            events = events_collection.distinct('name')
            client.close()
            
            logger.info(f"📊 從 MongoDB 載入 {len(events)} 個事件")
            return events
            
        except Exception as e:
            logger.error(f"❌ 從 MongoDB 載入事件名單失敗: {e}")
            logger.info("🔄 使用預設事件名單...")
            # 備用預設名單
            events = [
                "普發10000"
                
            ]
            logger.info(f"📊 使用預設事件名單: {len(events)} 個")
            return events
    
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
    
    def validate_setup(self, skip_api_key_check: bool = False) -> bool:
        """驗證系統設定。skip_api_key_check=True 時跳過 API 檢查（用於 backup-only 等不需 Gemini 的模式）"""
        try:
            if not skip_api_key_check:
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

    def clear_ptt_mongodb(self, targets: List[str] = None, target_type: str = "legislator") -> bool:
        """清空 MongoDB crawler_data 中 platform=ptt 的資料"""
        try:
            from pymongo import MongoClient
            client = MongoClient('mongodb://localhost:27017/')
            db = client['legislator_recall']
            coll = db['crawler_data']
            query = {'platform': 'ptt', 'target_type': target_type}
            if targets:
                query['target'] = {'$in': targets}
            result = coll.delete_many(query)
            client.close()
            logger.info(f"🗑️ 已刪除 MongoDB PTT 資料: {result.deleted_count} 筆")
            return True
        except Exception as e:
            logger.error(f"❌ 清空 PTT MongoDB 失敗: {e}")
            return False

    def run_crawling_stage(self, days: int = None, platforms: List[str] = None, 
                          targets: List[str] = None, target_type: str = "legislator", use_proxy: bool = True,
                          skip_url_collection: bool = False, url_collection_platforms: List[str] = None,
                          event_keywords: Dict[str, List[str]] = None, threads_urls: Dict[str, str] = None,
                          ptt_start_date: str = None, ptt_end_date: str = None,
                          clear_ptt_mongodb: bool = False, full_reset: bool = True) -> bool:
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
        
        if clear_ptt_mongodb and 'ptt' in (platforms or []):
            logger.info("🗑️ 爬取前清空 MongoDB PTT 資料...")
            self.clear_ptt_mongodb(targets=targets, target_type=target_type)
        
        try:
            # 初始化爬蟲管理器
            self.crawler_manager = SimpleCrawlerManager()
            
            # 統一使用 crawl_all_legislators 方法，但傳入 target_type
            result = self.crawler_manager.crawl_all_legislators(
                targets=targets,  # 修正：使用 targets 而不是 legislators
                days=days,
                platforms=platforms,
                skip_url_collection=skip_url_collection,
                url_collection_platforms=url_collection_platforms,
                use_proxy=True,
                target_type=target_type,  # 傳入目標類型
                event_keywords=event_keywords,  # 傳入事件關鍵詞（用於 YouTube）
                threads_urls=threads_urls,  # 傳入 Threads 個人檔案（如果有，直接從個人檔案抓取；否則使用關鍵字搜尋）
                ptt_start_date=ptt_start_date,
                ptt_end_date=ptt_end_date,
                full_reset=full_reset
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
        來源：crawler/data（各平台）+ crawler/processed/final_data
        
        Args:
            target_type: 目標類型，"legislator"、"politician" 或 "event"
            
        Returns:
            List[str]: 可用的目標列表
        """
        available_targets = set()

        # 1. 掃描 crawler/data 各平台
        data_dir = os.path.join(self.base_dir, "crawler", "data")
        if os.path.exists(data_dir):
            platforms = ['youtube', 'ptt', 'threads', 'facebook']
            for platform in platforms:
                platform_dir = os.path.join(data_dir, platform)
                if os.path.exists(platform_dir):
                    target_type_dir = os.path.join(platform_dir, target_type)
                    if os.path.exists(target_type_dir):
                        for filename in os.listdir(target_type_dir):
                            if filename.endswith('.json'):
                                available_targets.add(filename.replace('.json', ''))
                    else:
                        for filename in os.listdir(platform_dir):
                            if filename.endswith('.json'):
                                available_targets.add(filename.replace('.json', ''))

        # 2. 掃描 crawler/processed/final_data（僅有 final_data 時也能備份）
        final_data_dir = os.path.join(self.base_dir, "crawler", "processed", "final_data", target_type)
        if os.path.exists(final_data_dir):
            for filename in os.listdir(final_data_dir):
                if filename.endswith('.json'):
                    available_targets.add(filename.replace('.json', ''))

        logger.info(f"📁 掃描到 {len(available_targets)} 個 {target_type} 目標")
        return sorted(available_targets)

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
                
                # 根據 target_type 選擇正確的整合函數
                if target_type == "event":
                    result = integrate_event_data(target, self.base_dir)
                else:
                    result = integrate_legislator_data(target, self.base_dir, target_type=target_type)
                
                # 修正：空字典 {} 表示整合成功但沒有數據，不應該視為失敗
                # None 才表示真正的失敗（異常情況）
                if result is not None:
                    success_count += 1
                    if result:
                        logger.info(f"✅ {target} 數據整合完成，找到 {len(result.get('users', {}))} 位用戶")
                    else:
                        logger.info(f"✅ {target} 數據整合完成，但沒有找到數據（可能數據已在MongoDB中）")
                else:
                    logger.warning(f"⚠️ {target} 數據整合失敗（返回 None）")
                
            except Exception as e:
                logger.error(f"❌ {target} 數據整合失敗: {e}")
                import traceback
                logger.error(traceback.format_exc())
        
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

    def run_gemini_analysis_stage(self, targets: List[str] = None, target_type: str = "legislator", batch_size: int = 1000, update_sentiment: bool = True, use_ollama: bool = True, ollama_model: str = "qwen2:7b-instruct-q4_K_M") -> bool:
        """
        情感分析階段：使用 Gemini 或 Ollama 判斷並更新數據統計
        
        流程：
        1. 從MongoDB crawler_data collection讀取需要分析的資料
        2. 使用 Gemini 或 Ollama 分析情感標籤和情緒
        3. 更新MongoDB中的分析結果
        4. 重新計算統計資料
        
        Args:
            targets: 要分析的目標列表
            target_type: 目標類型，"legislator"、"politician" 或 "event"
            batch_size: 批次大小
            update_sentiment: 是否在分析後更新情感標籤
            use_ollama: 是否使用 Ollama 本地模型（True）或 Gemini（False）
            ollama_model: Ollama 模型名稱（僅在 use_ollama=True 時使用）
            
        Returns:
            bool: 分析是否成功
        """
        if targets is None:
            targets = self.legislators  # 預設使用立委名單
        
        analyzer_type = "Ollama 本地模型" if use_ollama else "Gemini"
        logger.info(f"🧠 第四階段：開始執行{analyzer_type}分析...")
        logger.info(f"  - 目標數量: {len(targets)}")
        logger.info(f"  - 目標類型: {target_type}")
        logger.info(f"  - 批次大小: {batch_size}")
        logger.info(f"  - 分析範圍：need_reRun=true 或 情感標籤為空 或 情緒為空的用戶")
        
        if use_ollama:
            logger.info(f"  - 使用模型: {ollama_model}")
            logger.info(f"  - 多執行緒: 16 個執行緒")
        else:
            logger.info(f"  - 限流設置：每分鐘5000個請求，每小時100000個請求，每天2000000個請求（付費用戶 v1 等級）")
            logger.info(f"  - 動態監視機制：連續失敗3次後自動跳過分析，繼續執行爬蟲和數據統整")
        
        try:
            if use_ollama:
                # 使用 OllamaAnalyzer 本地模型分析
                from crawler.pipeline.ollama_analyzer import OllamaAnalyzer
                analyzer = OllamaAnalyzer(self.base_dir, model_name=ollama_model)
            else:
                # 使用 GeminiAnalyzer 雲端 API 分析
                from crawler.pipeline.gemini_analyzer import GeminiAnalyzer
                analyzer = GeminiAnalyzer(self.base_dir)
            
            # 注意：OllamaAnalyzer 和 GeminiAnalyzer 的 analyze_mongodb_records 參數不同
            if use_ollama:
                # OllamaAnalyzer 需要 positive_party 和 negative_party 參數
                success = analyzer.analyze_mongodb_records(
                    targets=targets,
                    target_type=target_type,
                    positive_party="國民黨",
                    negative_party="民進黨",
                    batch_size=batch_size
                )
            else:
                # GeminiAnalyzer 只需要三個參數
                success = analyzer.analyze_mongodb_records(targets, target_type, batch_size)
            
            if success:
                logger.info(f"✅ 第四階段完成：{analyzer_type}分析成功！")
                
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
                    from crawler.threads.thread_crawler import initialize_driver
                    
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
                                from crawler.threads.thread_crawler import crawl_single_url_via_profile
                                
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
        
        # 所有類型都應該生成時間序列統計
        display_name = {
            "legislator": "立委",
            "politician": "政治人物",
            "event": "事件"
        }.get(target_type, "目標")
        
        targets_list = targets
        
        logger.info(f"📊 開始生成時間序列統計報告...")
        logger.info(f"  - {display_name}數量: {len(targets_list)}")
        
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
                logger.info(f"  - 成功更新 {len(targets_list)} 個{display_name}的統計數據")
                logger.info(f"  - 包含時間序列統計和總體統計")
            else:
                logger.warning(f"⚠️ 部分{display_name}統計更新失敗")
            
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
    
    def run_data_processing_only_auto(self) -> bool:
        """
        自動掃描並處理所有類型的現有資料
        
        Returns:
            bool: 處理是否成功
        """
        logger.info("🔍 自動掃描所有類型的現有資料...")
        
        # 掃描所有類型的資料
        target_types = ["legislator", "politician", "event"]
        total_processed = 0
        total_success = 0
        
        for target_type in target_types:
            logger.info(f"📂 掃描 {target_type} 類型的資料...")
            targets = self.scan_available_data_files(target_type)
            
            if targets:
                logger.info(f"✅ 找到 {len(targets)} 個 {target_type} 目標: {', '.join(targets)}")
                success = self.run_data_processing_only(targets=targets, target_type=target_type)
                total_processed += len(targets)
                if success:
                    total_success += len(targets)
                    logger.info(f"✅ {target_type} 類型資料處理完成")
                else:
                    logger.error(f"❌ {target_type} 類型資料處理失敗")
            else:
                logger.info(f"ℹ️ 沒有找到 {target_type} 類型的資料")
        
        if total_processed == 0:
            logger.warning("⚠️ 沒有找到任何可處理的資料")
            return False
        
        logger.info(f"📊 總計處理了 {total_success}/{total_processed} 個目標")
        return total_success > 0

    def run_update_only_auto(self, skip_wordcloud: bool = False) -> bool:
        """
        自動更新所有已載入的目標資料（修正：使用已載入的目標，不重新掃描）
        
        Args:
            skip_wordcloud: 是否跳過文字雲統計生成
            
        Returns:
            bool: 處理是否成功
        """
        logger.info("🔍 使用已載入的目標進行更新...")
        
        # 使用已載入的目標，不重新掃描
        target_types = ["legislator", "politician", "event"]
        total_processed = 0
        total_success = 0
        
        for target_type in target_types:
            # 從已載入的目標中獲取對應類型的目標
            if target_type == "legislator":
                targets = self.legislators
            elif target_type == "politician":
                targets = self.politicians
            elif target_type == "event":
                targets = self.events
            else:
                targets = []
            
            if targets:
                logger.info(f"✅ 使用已載入的 {len(targets)} 個 {target_type} 目標")
                success = self.run_update_only(targets=targets, target_type=target_type, skip_wordcloud=skip_wordcloud)
                total_processed += len(targets)
                if success:
                    total_success += len(targets)
                    logger.info(f"✅ {target_type} 類型資料更新完成")
                else:
                    logger.error(f"❌ {target_type} 類型資料更新失敗")
            else:
                logger.info(f"ℹ️ 沒有載入 {target_type} 類型的目標")
        
        if total_processed == 0:
            logger.warning("⚠️ 沒有找到任何可更新的目標")
            return False
        
        logger.info(f"📊 總計更新了 {total_success}/{total_processed} 個目標")
        return total_success > 0

    def run_gemini_only_auto(self, use_gpu: bool = None, no_gpu: bool = False, 
                            use_ollama: bool = False, ollama_model: str = "qwen2:7b-instruct-q4_K_M",
                            ollama_workers: int = None) -> bool:
        """
        自動分析MongoDB中需要重新分析的記錄
        
        Args:
            use_gpu: 是否使用GPU
            no_gpu: 是否強制不使用GPU
            use_ollama: 是否使用 Ollama 本地模型（True）或 Gemini（False）
            ollama_model: Ollama 模型名稱（僅在 use_ollama=True 時使用）
            ollama_workers: Ollama 並行執行緒數（僅在 use_ollama=True 時使用）
            
        Returns:
            bool: 處理是否成功
        """
        analyzer_name = "Ollama" if use_ollama else "Gemini"
        logger.info(f"🔍 自動分析MongoDB中需要重新分析的記錄（使用 {analyzer_name}）...")
        
        try:
            if use_ollama:
                # 使用 OllamaAnalyzer 本地模型分析
                from crawler.pipeline.ollama_analyzer import OllamaAnalyzer
                analyzer = OllamaAnalyzer(
                    self.base_dir, 
                    model_name=ollama_model,
                    max_workers=ollama_workers
                )
            else:
                # 使用 GeminiAnalyzer 雲端 API 分析
                from crawler.pipeline.gemini_analyzer import GeminiAnalyzer
                analyzer = GeminiAnalyzer(self.base_dir)
            
            # 分析所有類型的記錄（不指定特定目標，讓分析器自動查找）
            # 先分析 legislator 類型
            if use_ollama:
                success_legislator = analyzer.analyze_mongodb_records(
                    targets=None, 
                    target_type="legislator", 
                    positive_party="國民黨",
                    negative_party="民進黨",
                    batch_size=1000
                )
                success_politician = analyzer.analyze_mongodb_records(
                    targets=None, 
                    target_type="politician", 
                    positive_party="國民黨",
                    negative_party="民進黨",
                    batch_size=1000
                )
                success_event = analyzer.analyze_mongodb_records(
                    targets=None, 
                    target_type="event", 
                    positive_party="國民黨",
                    negative_party="民進黨",
                    batch_size=1000
                )
            else:
                success_legislator = analyzer.analyze_mongodb_records(targets=None, target_type="legislator", batch_size=1000)
                success_politician = analyzer.analyze_mongodb_records(targets=None, target_type="politician", batch_size=1000)
                success_event = analyzer.analyze_mongodb_records(targets=None, target_type="event", batch_size=1000)
            
            success = success_legislator or success_politician or success_event
            
            if success:
                logger.info("✅ MongoDB記錄分析完成！")
                
                # 更新情感標籤
                try:
                    logger.info("🏷️ 開始更新情感標籤...")
                    sentiment_success = update_sentiment_labels_from_gemini(None, self.base_dir)
                    if sentiment_success:
                        logger.info("✅ 情感標籤更新成功！")
                    else:
                        logger.warning("⚠️ 情感標籤更新部分失敗")
                except Exception as e:
                    logger.error(f"❌ 情感標籤更新失敗: {e}")
                
                return True
            else:
                logger.warning("⚠️ MongoDB記錄分析部分失敗")
                return False
                
        except Exception as e:
            logger.error(f"❌ 自動Gemini分析失敗: {e}")
            return False

    def run_backup_management_auto(self, force_clear_threads_urls: bool = False) -> bool:
        """
        自動掃描並備份所有類型的現有資料
        
        Args:
            force_clear_threads_urls: 是否強制清空 Threads URL 文件（預設False）
        
        Returns:
            bool: 備份是否成功
        """
        logger.info("🔍 自動掃描所有類型的現有資料進行備份...")
        
        try:
            # 🔥 修正：傳入正確的 base_dir 給 BackupManager
            # BackupManager 需要 backend 目錄或專案根目錄
            import os
            from pathlib import Path
            backup_base_dir = self.base_dir
            if backup_base_dir and os.path.exists(os.path.join(backup_base_dir, "crawler")):
                # base_dir 已經是 backend 目錄
                self.backup_manager = BackupManager(str(backup_base_dir))
            else:
                # 嘗試從當前目錄推斷
                self.backup_manager = BackupManager()
            
            # 掃描所有類型的資料
            target_types = ["legislator", "politician", "event"]
            total_processed = 0
            total_success = 0
            
            for target_type in target_types:
                logger.info(f"📂 掃描 {target_type} 類型的資料...")
                targets = self.scan_available_data_files(target_type)
                
                if targets:
                    logger.info(f"✅ 找到 {len(targets)} 個 {target_type} 目標: {', '.join(targets)}")
                    
                    # 對每個目標執行備份
                    for target in targets:
                        try:
                            backup_result = self.backup_manager.backup_existing_data(target, force_clear_threads_urls=force_clear_threads_urls)
                            total_processed += 1
                            if backup_result:
                                total_success += 1
                                logger.info(f"✅ {target} ({target_type}) 備份成功")
                            else:
                                logger.warning(f"⚠️ {target} ({target_type}) 備份失敗")
                        except Exception as e:
                            logger.error(f"❌ {target} ({target_type}) 備份錯誤: {e}")
                            total_processed += 1
                else:
                    logger.info(f"ℹ️ 沒有找到 {target_type} 類型的資料")
            
            if total_processed == 0:
                logger.warning("⚠️ 沒有找到任何可備份的資料")
                return False
            
            logger.info(f"📊 總計備份了 {total_success}/{total_processed} 個目標")
            return total_success > 0
            
        except Exception as e:
            logger.error(f"❌ 自動備份失敗: {e}")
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

    def run_update_only(self, targets: List[str] = None, target_type: str = None, skip_wordcloud: bool = False) -> bool:
        """
        update-only: 重新統計MongoDB資料
        
        流程：
        1. 從MongoDB crawler_data collection讀取資料
        2. 重新計算統計資料（發文數、按讚數、回覆數等）
        3. 更新legislators/politicians/events統計collections
        
        Args:
            targets: 要更新的目標列表（立委或事件）
            target_type: 目標類型，"legislator"、"politician" 或 "event"
            skip_wordcloud: 是否跳過文字雲統計生成
            
        Returns:
            bool: 更新是否成功
        """
        if targets is None or target_type is None:
            # 動態從 MongoDB crawler_data 獲取所有可用的目標和類型
            try:
                from pymongo import MongoClient
                client = MongoClient('mongodb://localhost:27017/')
                db = client['legislator_recall']
                collection = db['crawler_data']
                
                # 使用聚合查詢獲取所有不重複的 target 和 target_type 組合
                pipeline = [
                    {"$group": {
                        "_id": {"target": "$target", "target_type": "$target_type"},
                        "count": {"$sum": 1}
                    }},
                    {"$project": {
                        "target": "$_id.target",
                        "target_type": "$_id.target_type",
                        "count": 1,
                        "_id": 0
                    }},
                    {"$sort": {"target_type": 1, "target": 1}}
                ]
                
                target_info = list(collection.aggregate(pipeline))
                
                if not target_info:
                    logger.warning(f"⚠️ 沒有找到任何可用的數據")
                    client.close()
                    return False
                
                # 按 target_type 分組
                targets_by_type = {}
                for info in target_info:
                    target = info['target']
                    t_type = info['target_type']
                    count = info['count']
                    
                    if t_type not in targets_by_type:
                        targets_by_type[t_type] = []
                    targets_by_type[t_type].append(target)
                    
                    # 只在調試模式下顯示詳細記錄
                    if len(targets_by_type) <= 3:  # 只有少數類型時才顯示詳細信息
                        logger.info(f"  📊 {target} ({t_type}): {count} 條記錄")
                
                # 顯示統計
                for t_type, t_list in targets_by_type.items():
                    logger.info(f"  📁 {t_type}: {len(t_list)} 個目標")
                
                client.close()
                
                # 如果指定了 target_type，只處理該類型
                if target_type:
                    if target_type in targets_by_type:
                        targets = targets_by_type[target_type]
                        logger.info(f"🎯 處理指定類型 {target_type}: {len(targets)} 個目標")
                    else:
                        logger.warning(f"⚠️ 指定的類型 {target_type} 沒有找到數據")
                        return False
                else:
                    # 處理所有類型，按順序執行
                    overall_success = True
                    for t_type, t_list in targets_by_type.items():
                        logger.info(f"🔄 開始處理 {t_type} 類型: {len(t_list)} 個目標")
                        success = self.run_update_only(t_list, t_type, skip_wordcloud)
                        if not success:
                            logger.warning(f"⚠️ {t_type} 類型處理失敗")
                            overall_success = False
                        else:
                            logger.info(f"✅ {t_type} 類型處理完成")
                    
                    return overall_success
                    
            except Exception as e:
                logger.error(f"❌ 動態獲取目標失敗: {e}")
                return False
        # 確保 target_type 有預設值
        if target_type is None:
            target_type = "legislator"
        
        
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
                
                # 根據 target_type 決定要清理的 collection
                if target_type == "event":
                    collection_name = "events"
                    name_field = "name"
                elif target_type == "politician":
                    collection_name = "politicians"
                    name_field = "name"
                else:  # legislator
                    collection_name = "legislators"
                    name_field = "name"
                
                # 清理所有目標的舊統計數據
                for target_name in targets:
                    # 只在處理少數目標時顯示詳細日誌
                    if len(targets) <= 5:
                        logger.info(f"🧹 清理 {target_type} {target_name} 的舊統計數據...")
                    result = db[collection_name].update_one(
                        {name_field: target_name},
                        {'$unset': {
                            'time_series_stats': 1,
                            'negative': 1,
                            'positive': 1,
                            'positive': 1,  # 正面聲量 = 反對罷免
                            'negative': 1   # 負面聲量 = 支持罷免
                        }}
                    )
                    # 只在處理少數目標時顯示詳細日誌
                    if len(targets) <= 5:
                        if result.modified_count > 0:
                            logger.info(f"✅ {target_type} {target_name} 的舊統計數據已清理")
                        else:
                            logger.info(f"ℹ️ {target_type} {target_name} 沒有舊統計數據需要清理")
                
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
                display_name = {
                    "legislator": "立委",
                    "politician": "政治人物",
                    "event": "事件"
                }.get(target_type, "目標")
                
                logger.info(f"🔄 更新本地{display_name}集合...")
                from crawler.pipeline.target_updater import TargetsUpdater
                updater = TargetsUpdater(base_dir=self.base_dir, use_gpu=True, skip_wordcloud=skip_wordcloud)
                logger.info(f"✅ {display_name}更新器初始化成功")
                
                # 根據 target_type 決定要更新的目標列表
                targets_to_update = targets if targets else []
                
                if not targets_to_update:
                    logger.info(f"📋 未指定{target_type}，將更新所有{target_type}數據")
                    # 從MongoDB獲取所有目標名稱
                    try:
                        from pymongo import MongoClient
                        client = MongoClient('mongodb://localhost:27017/')
                        db = client['legislator_recall']
                        
                        # 根據 target_type 決定 collection 名稱
                        if target_type == "legislator":
                            collection_name = "legislators"
                            display_name = "立委"
                        elif target_type == "politician":
                            collection_name = "politicians"
                            display_name = "政治人物"
                        elif target_type == "event":
                            collection_name = "events"
                            display_name = "事件"
                        else:
                            collection_name = "legislators"
                            display_name = "目標"
                        
                        target_collection = db[collection_name]
                        all_targets = target_collection.distinct('name')
                        targets_to_update = all_targets
                        logger.info(f"📊 從MongoDB獲取到 {len(targets_to_update)} 個{display_name}")
                        client.close()
                    except Exception as e:
                        logger.error(f"❌ 獲取{target_type}列表失敗: {e}")
                        targets_to_update = []
                
                if targets_to_update:
                    display_name = {
                        "legislator": "立委",
                        "politician": "政治人物",
                        "event": "事件"
                    }.get(target_type, "目標")
                    
                    logger.info(f"🔄 開始更新 {len(targets_to_update)} 個{display_name}數據...")
                    success = updater.update_targets_parallel(targets_to_update, target_type, max_workers=12)
                    if success:
                        logger.info(f"✅ 本地{display_name}數據更新完成")
                    else:
                        logger.warning(f"⚠️ 部分{display_name}數據更新失敗")
                        return False
                else:
                    display_name = {
                        "legislator": "立委",
                        "politician": "政治人物",
                        "event": "事件"
                    }.get(target_type, "目標")
                    logger.warning(f"⚠️ 沒有{display_name}需要更新")
                
                # 清理資源
                updater.close()
                logger.info(f"✅ {display_name}更新器資源清理完成")
                
                # 5. 同步到 Atlas（用更新後的資料覆蓋Atlas）
                logger.info("☁️ 同步更新後的數據到 Atlas...")
                try:
                    from crawler.pipeline.sync_atlas import sync_legislators_to_atlas, sync_politicians_to_atlas, sync_events_to_atlas
                    
                    # 根據目標類型同步相應的集合
                    sync_success = True
                    if target_type == "legislator":
                        sync_success &= sync_legislators_to_atlas(targets_to_update)
                    elif target_type == "politician":
                        sync_success &= sync_politicians_to_atlas(targets_to_update)
                    elif target_type == "event":
                        sync_success &= sync_events_to_atlas(targets_to_update)
                    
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
        """更新批次狀態（線程安全）"""
        with self.batch_lock:  # 🔥 使用鎖保護批次狀態更新
            if batch_id not in self.batches:
                logger.warning(f"⚠️ 批次 {batch_id} 不存在")
                return
            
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
        
        # 啟動分析線程（數據整合 + MongoDB更新 + Gemini分析）
        self.processing_thread = threading.Thread(target=self._analysis_worker, daemon=True)
        self.processing_thread.start()
        
        logger.info("🚀 異步處理器已啟動（流水線式處理）")
    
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
        """爬蟲工作線程 - 流水線式處理：批次間重疊執行，但保持順序"""
        processed_batches = set()  # 🔥 追蹤已經啟動爬蟲的批次，避免重複處理
        
        while self.running:
            try:
                # 🔥 使用鎖保護批次狀態檢查和更新
                with self.batch_lock:
                    # 檢查是否有批次可以開始爬蟲
                    for batch_id, batch in list(self.batches.items()):  # 使用 list() 創建副本
                        # 🔥 檢查批次是否已經被處理或正在處理
                        if batch_id in processed_batches:
                            continue
                        
                        if batch.status == BatchStatus.PENDING:
                            # 檢查前一個批次是否完成爬蟲
                            if self._can_start_crawling(batch_id):
                                # 立即更新狀態並標記為已處理
                                batch.status = BatchStatus.CRAWLING
                                if batch.started_at is None:
                                    batch.started_at = datetime.now()
                                processed_batches.add(batch_id)
                                logger.info(f"🕷️ 批次 {batch_id} 開始爬蟲...")
                                
                                # 在鎖外啟動線程，避免長時間持有鎖
                                threading.Thread(
                                    target=self._execute_batch_crawling_async,
                                    args=(batch,),
                                    daemon=True
                                ).start()
                                break
                    
                    # 檢查是否所有批次都已完成
                    all_batches = list(self.batches.values())
                    if all_batches:
                        completed_count = sum(1 for b in all_batches if b.status in [BatchStatus.COMPLETED, BatchStatus.FAILED])
                        if completed_count == len(all_batches):
                            logger.info("🎉 所有批次已完成，爬蟲工作線程退出")
                            break
                
                time.sleep(1)  # 避免過度檢查
                
            except Exception as e:
                logger.error(f"❌ 爬蟲工作線程錯誤: {e}")
                import traceback
                logger.error(traceback.format_exc())
                time.sleep(5)
    
    def _analysis_worker(self):
        """分析工作線程 - 流水線式處理：批次間重疊執行，但保持順序"""
        processed_batches = set()  # 🔥 追蹤已經啟動分析的批次，避免重複處理
        
        while self.running:
            try:
                # 🔥 使用鎖保護批次狀態檢查和更新
                with self.batch_lock:
                    # 檢查是否有批次可以開始分析
                    for batch_id, batch in list(self.batches.items()):  # 使用 list() 創建副本避免迭代時修改
                        # 🔥 檢查批次是否已經被處理或正在處理
                        if batch_id in processed_batches:
                            continue
                        
                        if batch.status == BatchStatus.CRAWLED:
                            # 檢查前一個批次是否完成分析
                            if self._can_start_analysis(batch_id):
                                # 立即更新狀態並標記為已處理，防止其他線程重複處理
                                batch.status = BatchStatus.INTEGRATING
                                processed_batches.add(batch_id)
                                batch_to_process = batch_id  # 保存批次ID以便在鎖外使用
                                break
                    else:
                        batch_to_process = None
                    
                    if batch_to_process:
                        logger.info(f"🧠 批次 {batch_to_process} 開始分析...")
                        batch = self.batches.get(batch_to_process)
                        if batch:
                            # 在鎖外啟動線程，避免長時間持有鎖
                            threading.Thread(
                                target=self._execute_batch_analysis_async,
                                args=(batch,),
                                daemon=True
                            ).start()
                    
                    # 檢查是否所有批次都已完成
                    all_batches = list(self.batches.values())
                    if all_batches:
                        completed_count = sum(1 for b in all_batches if b.status in [BatchStatus.COMPLETED, BatchStatus.FAILED])
                        if completed_count == len(all_batches):
                            logger.info("🎉 所有批次已完成，分析工作線程退出")
                            break
                
                time.sleep(1)  # 避免過度檢查
                
            except Exception as e:
                logger.error(f"❌ 分析工作線程錯誤: {e}")
                import traceback
                logger.error(traceback.format_exc())
                time.sleep(5)
    
    def _can_start_crawling(self, batch_id: str) -> bool:
        """檢查批次是否可以開始爬蟲"""
        # 獲取批次順序
        batch_order = sorted(self.batches.keys())
        current_index = batch_order.index(batch_id)
        
        # 如果是第一個批次，可以立即開始
        if current_index == 0:
            return True
        
        # 檢查前一個批次是否完成爬蟲
        previous_batch_id = batch_order[current_index - 1]
        previous_batch = self.batches[previous_batch_id]
        
        return previous_batch.status in [BatchStatus.CRAWLED, BatchStatus.INTEGRATING, 
                                        BatchStatus.UPDATING, BatchStatus.ANALYZING, BatchStatus.COMPLETED]

    def _can_start_analysis(self, batch_id: str) -> bool:
        """檢查批次是否可以開始分析
        
        注意：應該在持有 batch_lock 的情況下調用
        """
        # 獲取批次順序
        batch_order = sorted(self.batches.keys())
        if batch_id not in batch_order:
            return False
        
        current_index = batch_order.index(batch_id)
        
        # 如果是第一個批次，可以立即開始
        if current_index == 0:
            return True
        
        # 🔥 檢查前一個批次是否完成分析（允許失敗的批次，避免阻塞）
        previous_batch_id = batch_order[current_index - 1]
        previous_batch = self.batches.get(previous_batch_id)
        
        if not previous_batch:
            # 前一個批次不存在，允許開始
            return True
        
        # 如果前一個批次已完成（無論成功或失敗），允許開始
        return previous_batch.status in [BatchStatus.COMPLETED, BatchStatus.FAILED]

    def _execute_batch_crawling_async(self, batch):
        """異步執行批次爬蟲"""
        try:
            logger.info(f"🕷️ 批次 {batch.batch_id} 開始爬蟲...")
            success = self._execute_batch_crawling(batch)
            
            if success:
                self.update_batch_status(batch.batch_id, BatchStatus.CRAWLED)
                logger.info(f"✅ 批次 {batch.batch_id} 爬蟲完成")
            else:
                self.update_batch_status(batch.batch_id, BatchStatus.FAILED, "爬蟲失敗")
                logger.error(f"❌ 批次 {batch.batch_id} 爬蟲失敗")
                
        except Exception as e:
            logger.error(f"❌ 批次 {batch.batch_id} 爬蟲異常: {e}")
            self.update_batch_status(batch.batch_id, BatchStatus.FAILED, str(e))

    def _execute_batch_analysis_async(self, batch):
        """異步執行批次分析"""
        try:
            logger.info(f"🧠 批次 {batch.batch_id} 開始分析...")
            
            # 等待MongoDB操作
            self._wait_for_mongodb_operations()
            
            # 執行整合
            logger.info(f"🔗 批次 {batch.batch_id} 開始整合階段...")
            self.update_batch_status(batch.batch_id, BatchStatus.INTEGRATING)
            try:
                integration_success = self._execute_batch_integration(batch)
                logger.info(f"🔗 批次 {batch.batch_id} 整合階段完成，結果: {integration_success}")
            except Exception as e:
                logger.error(f"❌ 批次 {batch.batch_id} 整合階段異常: {e}")
                import traceback
                logger.error(traceback.format_exc())
                self.update_batch_status(batch.batch_id, BatchStatus.FAILED, f"整合異常: {str(e)}")
                return
            
            if not integration_success:
                logger.error(f"❌ 批次 {batch.batch_id} 整合失敗")
                self.update_batch_status(batch.batch_id, BatchStatus.FAILED, "整合失敗")
                return
            
            # 執行MongoDB更新
            logger.info(f"💾 批次 {batch.batch_id} 開始MongoDB更新...")
            self.update_batch_status(batch.batch_id, BatchStatus.UPDATING)
            try:
                mongodb_success = self._execute_batch_mongodb_update(batch)
                logger.info(f"💾 批次 {batch.batch_id} MongoDB更新完成，結果: {mongodb_success}")
            except Exception as e:
                logger.error(f"❌ 批次 {batch.batch_id} MongoDB更新異常: {e}")
                import traceback
                logger.error(traceback.format_exc())
                self.update_batch_status(batch.batch_id, BatchStatus.FAILED, f"MongoDB更新異常: {str(e)}")
                return
            
            if not mongodb_success:
                logger.error(f"❌ 批次 {batch.batch_id} MongoDB更新失敗")
                self.update_batch_status(batch.batch_id, BatchStatus.FAILED, "MongoDB更新失敗")
                return
            
            # 執行Gemini分析（如果未跳過）
            if not self.skip_gemini:
                analyzer_name = "Ollama" if self.use_ollama else "Gemini"
                logger.info(f"🤖 批次 {batch.batch_id} 開始{analyzer_name}分析...")
                self.update_batch_status(batch.batch_id, BatchStatus.ANALYZING)
                try:
                    analysis_success = self._execute_batch_gemini_analysis(batch)
                    logger.info(f"🤖 批次 {batch.batch_id} {analyzer_name}分析完成，結果: {analysis_success}")
                except Exception as e:
                    logger.error(f"❌ 批次 {batch.batch_id} {analyzer_name}分析異常: {e}")
                    import traceback
                    logger.error(traceback.format_exc())
                    self.update_batch_status(batch.batch_id, BatchStatus.FAILED, f"{analyzer_name}分析異常: {str(e)}")
                    return
            
                if analysis_success:
                    self.update_batch_status(batch.batch_id, BatchStatus.COMPLETED)
                    logger.info(f"✅ 批次 {batch.batch_id} 分析完成")
                else:
                    logger.error(f"❌ 批次 {batch.batch_id} {analyzer_name}分析失敗")
                    self.update_batch_status(batch.batch_id, BatchStatus.FAILED, f"{analyzer_name}分析失敗")
            else:
                logger.info(f"⏭️ 批次 {batch.batch_id} 跳過Gemini分析（--skip-gemini）")
                self.update_batch_status(batch.batch_id, BatchStatus.COMPLETED)
                logger.info(f"✅ 批次 {batch.batch_id} 完成（已跳過Gemini分析）")
                
        except Exception as e:
            logger.error(f"❌ 批次 {batch.batch_id} 分析異常: {e}")
            self.update_batch_status(batch.batch_id, BatchStatus.FAILED, str(e))

    def _wait_for_mongodb_operations(self):
        """等待MongoDB操作完成"""
        while True:
            updating_batches = [b for b in self.batches.values() if b.status == BatchStatus.UPDATING]
            analyzing_batches = [b for b in self.batches.values() if b.status == BatchStatus.ANALYZING]
            
            if len(updating_batches) == 0 and len(analyzing_batches) == 0:
                break
            
            logger.info(f"⏳ 等待MongoDB操作完成...")
            time.sleep(5)
    
    def _execute_batch_crawling(self, batch: BatchItem) -> bool:
        """執行批次爬蟲階段"""
        try:
            if not self.crawler_manager:
                self.crawler_manager = SimpleCrawlerManager()
            
            # 使用批次間異步並行爬取方法，包含完整的爬蟲流程
            ptt_start = getattr(self, 'ptt_start_date', None)
            ptt_end = getattr(self, 'ptt_end_date', None)
            ptt_reset = getattr(self, 'full_reset', True)
            
            if batch.target_type == "legislator":
                result = self.crawler_manager.crawl_all_legislators_batch_async(
                    legislators=batch.targets,
                    days=batch.days,
                    platforms=batch.platforms,
                    target_type="legislator",
                    ptt_start_date=ptt_start,
                    ptt_end_date=ptt_end,
                    full_reset=ptt_reset
                )
            elif batch.target_type == "politician":
                result = self.crawler_manager.crawl_all_legislators_batch_async(
                    legislators=batch.targets,
                    days=batch.days,
                    platforms=batch.platforms,
                    target_type="politician",
                    ptt_start_date=ptt_start,
                    ptt_end_date=ptt_end,
                    full_reset=ptt_reset
                )
            elif batch.target_type == "event":
                result = self.crawler_manager.crawl_all_legislators_batch_async(
                    legislators=batch.targets,
                    days=batch.days,
                    platforms=batch.platforms,
                    target_type="event",
                    event_keywords=batch.event_keywords,
                    ptt_start_date=ptt_start,
                    ptt_end_date=ptt_end,
                    full_reset=ptt_reset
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
                    try:
                        result = integrate_legislator_data(target, self.base_dir, "legislator")
                        # 整合成功返回字典，即使沒有數據也返回空字典（不是None）
                        # 空字典表示整合執行成功但沒有找到數據，不應該視為失敗
                        if result is None:
                            logger.error(f"❌ 立委 {target} 數據整合失敗（返回None）")
                            return False
                        elif isinstance(result, dict):
                            if result:
                                logger.info(f"✅ 立委 {target} 數據整合成功，找到 {len(result.get('users', {}))} 位用戶")
                            else:
                                logger.warning(f"⚠️ 立委 {target} 數據整合完成，但沒有找到數據（可能數據已在MongoDB中）")
                        else:
                            logger.warning(f"⚠️ 立委 {target} 數據整合返回異常類型: {type(result)}")
                    except Exception as e:
                        logger.error(f"❌ 立委 {target} 數據整合異常: {e}")
                        return False
            elif batch.target_type == "politician":
                for target in batch.targets:
                    try:
                        result = integrate_legislator_data(target, self.base_dir, "politician")
                        if result is None:
                            logger.error(f"❌ 政治人物 {target} 數據整合失敗（返回None）")
                            return False
                        elif isinstance(result, dict):
                            if result:
                                logger.info(f"✅ 政治人物 {target} 數據整合成功，找到 {len(result.get('users', {}))} 位用戶")
                            else:
                                logger.warning(f"⚠️ 政治人物 {target} 數據整合完成，但沒有找到數據（可能數據已在MongoDB中）")
                        else:
                            logger.warning(f"⚠️ 政治人物 {target} 數據整合返回異常類型: {type(result)}")
                    except Exception as e:
                        logger.error(f"❌ 政治人物 {target} 數據整合異常: {e}")
                        return False
            elif batch.target_type == "event":
                for target in batch.targets:
                    try:
                        result = integrate_event_data(target, self.base_dir)
                        if result is None:
                            logger.error(f"❌ 事件 {target} 數據整合失敗（返回None）")
                            return False
                        elif isinstance(result, dict):
                            if result:
                                logger.info(f"✅ 事件 {target} 數據整合成功，找到 {len(result.get('users', {}))} 位用戶")
                            else:
                                logger.warning(f"⚠️ 事件 {target} 數據整合完成，但沒有找到數據（可能數據已在MongoDB中）")
                        else:
                            logger.warning(f"⚠️ 事件 {target} 數據整合返回異常類型: {type(result)}")
                    except Exception as e:
                        logger.error(f"❌ 事件 {target} 數據整合異常: {e}")
                        return False
            
            return True
        except Exception as e:
            logger.error(f"❌ 批次數據整合失敗: {e}")
            import traceback
            logger.error(traceback.format_exc())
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
        """執行批次情感分析（支援 Gemini 或 Ollama）"""
        try:
            if self.use_ollama:
                # 使用 Ollama 本地模型
                from crawler.pipeline.ollama_analyzer import OllamaAnalyzer
                analyzer = OllamaAnalyzer(
                    self.base_dir, 
                    model_name=self.ollama_model,
                    max_workers=self.ollama_workers
                )
                
                if batch.target_type == "legislator":
                    result = analyzer.analyze_mongodb_records(
                        targets=batch.targets,
                        target_type="legislator",
                        positive_party="國民黨",
                        negative_party="民進黨",
                        batch_size=1000
                    )
                elif batch.target_type == "politician":
                    result = analyzer.analyze_mongodb_records(
                        targets=batch.targets,
                        target_type="politician",
                        positive_party="國民黨",
                        negative_party="民進黨",
                        batch_size=1000
                    )
                elif batch.target_type == "event":
                    result = analyzer.analyze_mongodb_records(
                        targets=batch.targets,
                        target_type="event",
                        positive_party="國民黨",
                        negative_party="民進黨",
                        batch_size=1000
                    )
                else:
                    logger.error(f"❌ 未知的目標類型: {batch.target_type}")
                    return False
            else:
                # 使用 Gemini 雲端 API
                from crawler.pipeline.gemini_analyzer import GeminiAnalyzer
                analyzer = GeminiAnalyzer(self.base_dir)
                
                if batch.target_type == "legislator":
                    result = analyzer.analyze_mongodb_records(
                        targets=batch.targets,
                        target_type="legislator"
                    )
                elif batch.target_type == "politician":
                    result = analyzer.analyze_mongodb_records(
                        targets=batch.targets,
                        target_type="politician"
                    )
                elif batch.target_type == "event":
                    result = analyzer.analyze_mongodb_records(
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
  python main.py --legislators --platforms ptt --ptt-start-date 2025-01-01 --ptt-end-date 2025-08-31 --clear-ptt-mongodb --ptt-full-reset  # 重新爬取所有立委 PTT (2025/1/1~8/31)
  python main.py --events 罷免案 選舉事件             # 指定事件
  python main.py --no-proxy                          # 不使用代理
  python main.py --skip-url-collection               # 跳過URL收集
  
# Threads爬蟲優化選項：
  python main.py --platforms threads --threads-no-login                    # 使用不登入多執行緒爬取Threads
  python main.py --platforms threads --threads-no-login --threads-threads 12  # 使用12個執行緒
  python main.py --platforms threads --threads-no-login                        # 使用預設6個執行緒
  
# PTT 重新整理（指定日期範圍、清空重爬）：
  python main.py --legislators --platforms ptt --ptt-start-date 2025-01-01 --ptt-end-date 2025-08-31 --clear-ptt-mongodb --ptt-full-reset
  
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
    parser.add_argument('--platform', type=str,
                       choices=['ptt', 'youtube', 'threads'],
                       help='指定要爬取的單一平台（與 --platforms 互斥）')
    parser.add_argument('--legislators', nargs='*',
                       help='指定要處理的立委姓名，不指定則處理所有立委')
    parser.add_argument('--politicians', nargs='*',
                       help='指定要處理的政治人物姓名（與立委相同但標記為politician類型），不指定則使用所有政治人物')
    parser.add_argument('--events', nargs='*',
                       help='指定要爬取的事件名稱（已棄用，請使用 --event），不指定則使用所有事件')
    parser.add_argument('--event', type=str, nargs='?',
                       help='指定要爬取的事件，格式：事件名:關鍵詞1,關鍵詞2;事件名2:關鍵詞3,關鍵詞4，不指定則使用所有事件')
    parser.add_argument('--skip-legislators', nargs='+',
                       help='指定要跳過的立委姓名列表')
    
    # 異步處理參數
    parser.add_argument('--async-mode', action='store_true', default=True,
                       help='啟用異步處理模式，支持多參數並行處理（預設啟用）')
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
    parser.add_argument('--skip-wordcloud', action='store_true',
                       help='跳過文字雲統計生成，加快更新速度')
    parser.add_argument('--skip-gemini', action='store_true',
                       help='跳過Gemini分析階段，只執行爬蟲和數據整合')
    parser.add_argument('--backup-only', action='store_true',
                       help='只執行備份，跳過其他所有步驟')
    
    # 直接爬取指定 URL
    parser.add_argument('--crawl-urls', nargs='+',
                       help='直接爬取指定的 YouTube URL 列表（用於補抓漏掉的影片）')
    parser.add_argument('--crawl-urls-target', type=str, default="補抓影片",
                       help='爬取 URL 時的目標名稱（用於檔案命名，預設：補抓影片）')
    parser.add_argument('--crawl-urls-type', type=str, default="event",
                       choices=["legislator", "politician", "event"],
                       help='爬取 URL 時的目標類型（預設：event）')
    
    # Threads爬蟲優化選項
    parser.add_argument('--threads-no-login', action='store_true',
                       help='使用Threads不登入多執行緒爬取（避免409錯誤）')
    parser.add_argument('--threads-threads', type=int, default=6,
                       help='Threads爬蟲執行緒數（預設：6）')
    parser.add_argument('--network-protection', action='store_true',
                       help='啟用網路保護模式（更長的延遲，避免網路斷開）')
    
    # PTT 專用選項（重新整理留言與關係、指定日期範圍）
    parser.add_argument('--ptt-start-date', type=str, default=None,
                       help='PTT 爬取起始日期，格式 2025-01-01')
    parser.add_argument('--ptt-end-date', type=str, default=None,
                       help='PTT 爬取結束日期，格式 2025-08-31')
    parser.add_argument('--clear-ptt-mongodb', action='store_true',
                       help='爬取前清空 MongoDB crawler_data 中的 PTT 資料')
    parser.add_argument('--no-full-reset', action='store_true',
                       help='不於爬取前清除 data、href、processed（預設：爬取前會清除，適用所有平台）')
    
    parser.add_argument('--base-dir', default='.',
                       help='基礎目錄（預設：當前目錄）')
    parser.add_argument('--status', action='store_true',
                       help='顯示系統狀態')
    
    # GPU加速選項
    parser.add_argument('--use-gpu', action='store_true',
                       help='啟用GPU加速文字分析（預設：自動檢測）')
    parser.add_argument('--no-gpu', action='store_true',
                       help='強制使用CPU模式，禁用GPU加速')
    
    # Ollama 本地模型選項
    parser.add_argument('--modal', type=str, choices=['ollama', 'gemini'],
                       help='選擇分析模型：ollama（本地模型）或 gemini（雲端API，預設）')
    parser.add_argument('--ollama-model', type=str, default='qwen2:7b-instruct-q4_K_M',
                       help='Ollama 模型名稱（預設：qwen2:7b-instruct-q4_K_M）')
    parser.add_argument('--ollama-workers', type=int, default=None,
                       help='Ollama 並行執行緒數（預設：自動根據 CPU 核心數調整，最多 8 個）')
    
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
    
    # 處理平台參數（支援 --platform 和 --platforms）
    if args.platform:
        platforms = [args.platform]
        logger.info(f"📺 使用單一平台: {platforms}")
    elif args.platforms:
        platforms = args.platforms
        logger.info(f"📺 使用多平台: {platforms}")
    else:
        platforms = ['ptt', 'youtube', 'threads']  # 預設
        logger.info(f"📺 使用預設平台: {platforms}")
    
    # 處理事件參數
    event_keywords = {}
    if args.event:
        event_keywords = analyzer.parse_event_keywords(args.event)
        if not event_keywords:
            logger.error("❌ 事件參數解析失敗")
            return 1
    elif args.event is not None:  # --event 參數存在但沒有值，使用所有事件
        # 為每個事件創建關鍵詞（使用事件名稱作為關鍵詞）
        for event_name in analyzer.events:
            event_keywords[event_name] = [event_name]
    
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
                platforms=platforms
            )
            batch_ids.append(batch_id)
            logger.info(f"✅ 添加立委批次 {batch_id}: {batch_targets}")
    
    # 添加政治人物批次
    if args.politicians is not None:  # 檢查是否指定了 --politicians 參數
        # 如果沒有指定具體政治人物，使用所有政治人物
        if len(args.politicians) == 0:
            politicians = analyzer.politicians
        else:
            politicians = args.politicians
        
        # 按批次大小分組
        for i in range(0, len(politicians), args.batch_size):
            batch_targets = politicians[i:i + args.batch_size]
            batch_id = analyzer.add_batch(
                target_type="politician",
                targets=batch_targets,
                days=args.days,
                platforms=platforms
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
                platforms=platforms
            )
            batch_ids.append(batch_id)
            logger.info(f"✅ 添加事件批次 {batch_id}: {event_name}")
    
    # 添加事件批次（--events 參數，向後兼容）
    if args.events is not None:  # 檢查是否指定了 --events 參數
        # 如果沒有指定具體事件，使用所有事件
        if len(args.events) == 0:
            events = analyzer.events
        else:
            events = args.events
        
        # 為每個事件創建批次
        for event_name in events:
            batch_id = analyzer.add_batch(
                target_type="event",
                targets=[event_name],
                event_keywords={event_name: [event_name]},  # 使用事件名稱作為關鍵詞
                days=args.days,
                platforms=platforms
            )
            batch_ids.append(batch_id)
            logger.info(f"✅ 添加事件批次 {batch_id}: {event_name}")
    
    if not batch_ids:
        logger.error("❌ 沒有添加任何批次")
        return 1
    
    # 設置 PTT 專用參數（供異步爬蟲使用）
    analyzer.ptt_start_date = getattr(args, 'ptt_start_date', None)
    analyzer.ptt_end_date = getattr(args, 'ptt_end_date', None)
    analyzer.full_reset = not getattr(args, 'no_full_reset', False)
    
    # 爬取前清空 MongoDB PTT 資料（若指定）
    if getattr(args, 'clear_ptt_mongodb', False) and 'ptt' in platforms:
        logger.info("🗑️ 爬取前清空 MongoDB PTT 資料...")
        all_targets = []
        if args.legislators is not None:
            all_targets.extend(args.legislators if args.legislators else analyzer.legislators)
        if args.politicians is not None:
            all_targets.extend(args.politicians if args.politicians else analyzer.politicians)
        if args.events is not None:
            all_targets.extend(args.events if args.events else analyzer.events)
        if args.event and event_keywords:
            all_targets.extend(event_keywords.keys())
        analyzer.clear_ptt_mongodb(targets=all_targets if all_targets else None, target_type="legislator")
    
    # 設置跳過Gemini分析選項
    analyzer.skip_gemini = args.skip_gemini if hasattr(args, 'skip_gemini') else False
    if analyzer.skip_gemini:
        logger.info("⏭️ 已啟用跳過Gemini分析模式")
    
    # 設置 Ollama 選項
    if args.modal == "ollama":
        analyzer.use_ollama = True
        analyzer.ollama_model = args.ollama_model
        analyzer.ollama_workers = args.ollama_workers
        logger.info(f"🤖 使用 Ollama 本地模型: {args.ollama_model}")
        if args.ollama_workers:
            logger.info(f"   - 執行緒數: {args.ollama_workers}（手動指定）")
        else:
            import multiprocessing
            cpu_count = multiprocessing.cpu_count()
            # 對於 Ollama，建議使用更多執行緒（因為是 I/O 密集型，等待模型回應）
            # 預設使用 16 個執行緒（Ollama 預設值），但可以根據 CPU 核心數調整
            recommended = min(cpu_count * 2, 16)  # 最多 16 個執行緒
            logger.info(f"   - 執行緒數: {recommended}（自動調整，CPU 核心數: {cpu_count}，建議: 16）")
    else:
        analyzer.use_ollama = False
        logger.info("☁️ 使用 Gemini 雲端 API")
    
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
        
        # 爬取與處理完成後自動執行備份
        if not args.no_backup:
            logger.info("💾 異步處理完成，執行備份...")
            if analyzer.run_backup_management(no_backup=False, reset_youtube=False):
                logger.info("✅ 備份完成")
            else:
                logger.warning("⚠️ 備份失敗")
        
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
    mode_count = sum([args.legislators is not None, args.politicians is not None, args.events is not None, args.event is not None])
    
    # 異步模式是預設模式，所有爬蟲操作都使用異步處理
    if mode_count > 0:
        logger.info("🚀 使用異步處理模式（預設）")
        return run_async_mode(args)
    
    # 如果沒有指定任何模式，檢查是否為特殊模式
    if mode_count == 0:
        # 檢查是否為特殊模式（gemini-only, process-only, update-only, backup-only, crawl-urls）
        if args.gemini_only or args.process_only or args.update_only or args.backup_only or args.crawl_urls:
            # 特殊模式：讓各自的處理邏輯動態決定目標和類型
            targets = None
            target_type = None  # 讓各自的處理邏輯決定
            logger.info("🎯 特殊模式，將動態獲取目標和類型")
        else:
            logger.error("❌ 請指定要處理的目標")
            logger.info("可用的模式：")
            logger.info("  - 立委模式: python main.py --legislators 高虹安 牛煦庭")
            logger.info("  - 政治人物模式: python main.py --politicians 高虹安 牛煦庭")
            logger.info("  - 事件模式: python main.py --event 普發10000:普發一萬,現金發放")
            logger.info("  - 混合模式: python main.py --legislators 高虹安 --politicians 牛煦庭 --event 普發10000:普發一萬")
            logger.info("  - 處理現有資料: python main.py --process-only")
            logger.info("  - 備份現有資料: python main.py --backup-only")
            logger.info("  - 直接爬取 URL: python main.py --crawl-urls <URL1> <URL2> ... --crawl-urls-target <目標名>")
            return 1
    
    # 確定目標和目標類型
    if args.legislators:
        targets = args.legislators
        target_type = "legislator"
    elif args.politicians:
        targets = args.politicians
        target_type = "politician"
    elif args.event:
        # 格式同 parse_event_keywords："事件名:關鍵詞1,關鍵詞2;事件名2:..."，這裡只取事件名
        targets = [part.split(':', 1)[0].strip() for part in args.event.split(';') if part.split(':', 1)[0].strip()]
        target_type = "event"
    elif args.events:  # 向後兼容
        targets = args.events
        target_type = "event"
        logger.warning("⚠️ --events 參數已棄用，請使用 --event 參數")
    else:
        # 檢查是否為特殊模式（gemini-only, process-only, update-only, crawl-urls）
        if args.gemini_only or args.process_only or args.update_only or args.crawl_urls:
            # 特殊模式：讓各自的處理邏輯動態決定目標和類型
            targets = None
            target_type = None  # 讓各自的處理邏輯決定
            logger.info("🎯 特殊模式，將動態獲取目標和類型")
        else:
            # 自動偵測模式：根據資料夾結構決定 target_type
            logger.info("🔍 自動偵測資料夾結構...")
            
            # 偵測可用的 target_type
            detected_types = []
            data_dir = os.path.join(args.base_dir, "crawler", "data")
            
            if os.path.exists(data_dir):
                for platform in ['youtube', 'ptt', 'threads', 'facebook']:
                    platform_dir = os.path.join(data_dir, platform)
                    if os.path.exists(platform_dir):
                        # 檢查新的子資料夾結構
                        for target_type in ['legislator', 'politician', 'event']:
                            target_type_dir = os.path.join(platform_dir, target_type)
                            if os.path.exists(target_type_dir):
                                json_files = [f for f in os.listdir(target_type_dir) if f.endswith('.json')]
                                if json_files:
                                    detected_types.append(target_type)
                                    logger.info(f"  📁 發現 {target_type} 資料: {len(json_files)} 個檔案")
            
            # 如果不是特殊模式，才執行自動偵測的資料處理
            if detected_types and not (args.backup_only or args.update_only or args.gemini_only):
                # 同時處理所有偵測到的類型，不分優先順序
                logger.info(f"🎯 自動偵測到多種類型資料: {detected_types}")
                logger.info("🔄 將依序處理所有偵測到的資料類型")
                
                # 初始化分析器
                analyzer = IntelligentSocialMediaAnalyzer(args.base_dir)
                
                # 依序處理所有類型
                for target_type in detected_types:
                    logger.info(f"📊 開始處理 {target_type} 類型資料...")
                    
                    # 掃描該類型的所有目標
                    targets = analyzer.scan_available_data_files(target_type)
                    if targets:
                        logger.info(f"  📁 找到 {len(targets)} 個 {target_type} 目標: {targets}")
                        
                        # 執行資料處理
                        success = analyzer.run_data_processing_only(targets=targets, target_type=target_type)
                        if success:
                            logger.info(f"✅ {target_type} 類型資料處理完成")
                        else:
                            logger.error(f"❌ {target_type} 類型資料處理失敗")
                    else:
                        logger.warning(f"⚠️ 沒有找到 {target_type} 類型的目標")
                
                logger.info("🎉 所有類型資料處理完成！")
                return 0
            else:
                # 預設為立委模式
                targets = None
                target_type = "legislator"
                logger.info("🎯 未偵測到資料，使用預設 legislator 模式")
    
    try:
        # 初始化分析器
        analyzer = IntelligentSocialMediaAnalyzer(args.base_dir)
        
        
        # 顯示狀態
        if args.status:
            analyzer.show_status()
            return 0
        
        # 檢查是否直接爬取指定的 URL
        if args.crawl_urls:
            logger.info("📺 直接爬取指定的 YouTube URL 模式...")
            logger.info(f"   目標名稱: {args.crawl_urls_target}")
            logger.info(f"   目標類型: {args.crawl_urls_type}")
            logger.info(f"   URL 數量: {len(args.crawl_urls)}")
            
            try:
                from crawler.yt.yt_crawler_incremental import crawl_multiple_videos_incremental
                
                # 使用增量式爬蟲（邊滾動邊抓取，多執行緒同時處理）
                result = crawl_multiple_videos_incremental(
                    urls=args.crawl_urls,
                    target_name=args.crawl_urls_target,
                    target_type=args.crawl_urls_type,
                    headless=False,  # 預設顯示瀏覽器，方便觀察
                    max_threads=min(len(args.crawl_urls), 3)  # 最多 3 個執行緒同時處理
                )
                
                if result and len(result) > 0:
                    logger.info(f"✅ URL 爬取完成！成功爬取 {len(result)} 個影片")
                    logger.info(f"📁 資料已儲存至: crawler/data/youtube/{args.crawl_urls_type}/{args.crawl_urls_target}.json")
                    return 0
                else:
                    logger.warning("⚠️ 沒有爬取到資料")
                    return 1
            except Exception as e:
                logger.error(f"❌ 爬取 URL 時發生錯誤: {e}")
                import traceback
                logger.error(traceback.format_exc())
                return 1
        
        # 驗證設定（備份模式跳過 API 檢查，因不需呼叫 Gemini）
        logger.info("驗證系統設定...")
        skip_api = getattr(args, 'backup_only', False)
        if not analyzer.validate_setup(skip_api_key_check=skip_api):
            logger.error("系統設定驗證失敗，請檢查環境配置")
            input("按 Enter 鍵退出...")
            return 1

        # 檢查是否只執行備份
        if args.backup_only:
            logger.info("💾 只執行備份模式...")
            logger.info("📋 專注處理：備份所有現有資料")
            logger.info("🔄 流程：掃描資料 → 執行備份")
            logger.info("❌ 不執行：爬蟲、數據整合、Gemini分析")
            
            # 初始化分析器
            analyzer = IntelligentSocialMediaAnalyzer(args.base_dir)
            
            # 自動掃描所有類型的資料並執行備份
            success = analyzer.run_backup_management_auto()
            if success:
                logger.info("✅ 備份完成！")
                return 0
            else:
                logger.error("❌ 備份失敗！")
                return 1
        # 檢查是否只執行數據處理（跳過爬蟲）
        elif args.process_only:
            logger.info("🔄 只執行數據處理模式（跳過爬蟲）...")
            
            # 如果沒有指定目標，自動掃描所有類型的資料
            if targets is None:
                success = analyzer.run_data_processing_only_auto()
            else:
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
            logger.info("🔄 流程：時間序列統計 → 立委數據更新")
            logger.info("❌ 不執行：數據整合、Gemini分析")
            
            # 如果沒有指定目標，自動掃描所有類型的資料
            if targets is None:
                success = analyzer.run_update_only_auto(skip_wordcloud=args.skip_wordcloud)
            else:
                success = analyzer.run_update_only(targets=targets, target_type=target_type, skip_wordcloud=args.skip_wordcloud)
            if success:
                logger.info("✅ 更新階段完成！")
                return 0
            else:
                logger.error("❌ 更新階段失敗！")
                return 1
        # 檢查是否只執行Gemini分析
        elif args.gemini_only:
            # 檢查是否使用 Ollama
            use_ollama = (args.modal == "ollama")
            analyzer_name = "Ollama" if use_ollama else "Gemini"
            
            logger.info(f"🧠 gemini-only 模式（使用 {analyzer_name}）...")
            logger.info("📋 專注處理：情感分析 + 情感標籤更新")
            logger.info("🔄 流程：情感分析 → 情感標籤更新")
            logger.info("❌ 不執行：數據整合、最終統計更新")
            
            if use_ollama:
                logger.info(f"🤖 使用 Ollama 本地模型: {args.ollama_model}")
                if args.ollama_workers:
                    logger.info(f"   - 執行緒數: {args.ollama_workers}（手動指定）")
                else:
                    import multiprocessing
                    cpu_count = multiprocessing.cpu_count()
                    # 對於 Ollama，建議使用更多執行緒（因為是 I/O 密集型，等待模型回應）
                    recommended = min(cpu_count * 2, 16)  # 最多 16 個執行緒
                    logger.info(f"   - 執行緒數: {recommended}（自動調整，CPU 核心數: {cpu_count}，建議: 16）")
            
            # 如果沒有指定目標，自動掃描所有類型的資料
            if targets is None:
                success = analyzer.run_gemini_only_auto(
                    use_gpu=args.use_gpu, 
                    no_gpu=args.no_gpu,
                    use_ollama=use_ollama,
                    ollama_model=args.ollama_model,
                    ollama_workers=args.ollama_workers
                )
            else:
                # 使用指定的目標進行處理
                success = analyzer.run_gemini_analysis_stage(
                    targets=targets, 
                    target_type=target_type, 
                    use_gpu=args.use_gpu, 
                    no_gpu=args.no_gpu,
                    use_ollama=use_ollama,
                    ollama_model=args.ollama_model
                )
                if not success:
                    logger.error("❌ Gemini分析失敗！")
                    return 1
                
                # 更新情感標籤
                try:
                    sentiment_success = update_sentiment_labels_from_gemini(targets, analyzer.base_dir)
                    if sentiment_success:
                        logger.info("✅ 情感標籤更新成功！")
                    else:
                        logger.warning("⚠️ 情感標籤更新部分失敗")
                except Exception as e:
                    logger.error(f"❌ 情感標籤更新失敗: {e}")
                    return 1
            
            logger.info("🎉 gemini-only 模式完成！")
            return 0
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
            logger.error("❌ 未知的處理模式")
            return 1
    except Exception as e:
        logger.error(f"❌ 主函數錯誤: {e}")
        return 1

if __name__ == "__main__":
    sys.exit(main())