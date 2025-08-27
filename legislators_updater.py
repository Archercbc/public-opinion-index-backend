#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
立委數據整合更新器
專門處理legislators集合的更新，包含jieba分詞、時間序列統計、文字雲生成
並比較Atlas差異，自動同步更新
支持GPU加速的文字分析
"""

import os
import json
import logging
from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading
import jieba
import jieba.analyse
import jieba.posseg as pseg
from pathlib import Path
from pymongo import MongoClient
from config import Config

# GPU加速相關imports
GPU_AVAILABLE = False  # 強制使用CPU模式

# 設置日誌
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

logger.warning("⚠️ PyTorch/Transformers未安裝，將使用CPU處理")

class GPUTextProcessor:
    """GPU加速文字處理器"""
    
    def __init__(self):
        """初始化GPU文字處理器"""
        self.device = None
        self.tokenizer = None
        self.model = None
        self.emotion_pipeline = None
        self.sentiment_pipeline = None
        
        if GPU_AVAILABLE:
            self._init_gpu_models()
        else:
            logger.info("ℹ️ 使用CPU模式進行文字分析")
    
    

    
    def cleanup(self):
        """清理GPU資源"""
        if GPU_AVAILABLE and self.model:
            try:
                del self.model
                del self.tokenizer
                logger.info("✅ GPU資源清理完成")
            except Exception as e:
                logger.error(f"❌ GPU資源清理失敗: {e}")

class LegislatorsUpdater:
    """立委數據整合更新器"""
    
    def __init__(self, base_dir: str = ".", use_gpu: bool = True):
        """初始化更新器"""
        self.base_dir = base_dir
        self.use_gpu = use_gpu and GPU_AVAILABLE
        
        # 使用連接池而不是單一連接
        self.local_mongo_client = None
        self.local_db = None
        self.local_crawler_data_collection = None
        self.local_legislators_collection = None
        
        # Atlas MongoDB連接
        self.atlas_mongo_client = None
        self.atlas_db = None
        self.atlas_legislators_collection = None
        
        # 初始化GPU文字處理器
        if self.use_gpu:
            self.gpu_processor = GPUTextProcessor()
            logger.info("✅ 啟用GPU加速文字分析")
        else:
            self.gpu_processor = None
            logger.info("ℹ️ 使用CPU模式進行文字分析")
        
        # 初始化jieba分詞器
        self._init_jieba()
        
        # 連接MongoDB
        self._connect_local_mongodb()
        self._connect_atlas_mongodb()
        
        # 執行緒鎖
        self.lock = threading.Lock()
        
        # 進度追蹤
        self.processed_count = 0
        self.total_count = 0
    
    def _init_jieba(self):
        """初始化jieba分詞器"""
        try:
            # 載入停用詞
            stopwords_file = os.path.join(self.base_dir, "data", "stopwords.txt")
            if os.path.exists(stopwords_file):
                with open(stopwords_file, 'r', encoding='utf-8') as f:
                    self.stopwords = set(line.strip() for line in f if line.strip() and not line.startswith('#'))
                logger.info(f"✅ 載入停用詞: {len(self.stopwords)} 個")
            else:
                self.stopwords = set()
                logger.warning("⚠️ 停用詞文件不存在")
            
            # 載入用戶詞典
            user_dict_file = os.path.join(self.base_dir, "data", "user_dict.txt")
            if os.path.exists(user_dict_file):
                jieba.load_userdict(user_dict_file)
                logger.info("✅ 載入用戶詞典")
            else:
                logger.warning("⚠️ 用戶詞典文件不存在")
            
            # 添加系統停用詞和立委名稱
            self._add_system_stopwords()
            
            # 設置jieba參數
            jieba.initialize()
            logger.info("✅ jieba分詞器初始化完成")
            
        except Exception as e:
            logger.error(f"❌ 初始化jieba失敗: {e}")
            self.stopwords = set()
    
    def _add_system_stopwords(self):
        """添加系統停用詞和立委名稱"""
        # 系統字段停用詞
        system_stopwords = {
            # 系統字段
            "平台", "來源", "時間", "日期", "標題", "留言內容", "整合留言內容",
            "使用者", "用戶", "用戶名", "帳號", "ID", "編號", "序號",
            "情感標籤", "情緒", "情感", "標籤", "分類", "類型", "狀態",
            "創建時間", "更新時間", "最後更新", "數據來源", "處理狀態",
            
            # 數據格式相關
            "json", "xml", "csv", "txt", "log", "記錄", "日誌", "備份",
            "版本", "v1", "v2", "beta", "alpha", "測試", "正式", "生產",
            
            # 網路相關
            "http", "https", "www", "com", "org", "net", "tw", "cn", "jp",
            "url", "連結", "網址", "域名", "IP", "端口", "協議",'ptt','yt','threads','fb','facebook','youtube'
            
            # 技術詞彙
            "api", "sdk", "framework", "library", "module", "package",
            "function", "method", "class", "object", "variable", "parameter",
            "database", "collection", "document", "field", "index", "query"
        }
        
        # 立委名稱停用詞（從預設列表）
        legislator_stopwords = {
            "丁學忠", "傅崐萁", "張智倫", "徐巧芯", "徐欣瑩", "林德福", "林思銘",
            "林沛祥", "洪孟楷", "涂權吉", "游顥", "王鴻薇", "萬美玲", "羅明才",
            "賴士葆", "邱若華", "馬文君", "魯明哲", "黃建賓", "牛煦庭", "葉元之",
            "高虹安", "謝衣鳳", "邱鎮軍", "鄭正鈐", "羅廷瑋", "羅智強", "楊瓊瓔",
            "江啟臣", "顏寬恒", "呂玉玲", "廖偉翔", "廖先翔", "李彥秀"
        }
        
        # 政治相關停用詞
        political_stopwords = {
            # 政黨
            "國民黨", "民進黨", "民眾黨", "時代力量", "基進黨", "綠黨", "藍營", "綠營", "白營",
            "中國國民黨", "民主進步黨", "台灣民眾黨", "時代力量黨", "台灣基進黨",
            
            # 政治職位
            "立委", "立法委員", "議員", "市議員", "縣議員", "市長", "縣長", "總統", "副總統",
            "行政院長", "部長", "局長", "處長", "科長", "主任", "副主任", "助理", "秘書",
            
            # 政治機構
            "立法院", "行政院", "監察院", "司法院", "考試院", "總統府", "行政院",
            "國民大會", "地方議會", "市議會", "縣議會", "鄉鎮市代表會",
            
            # 選舉相關
            "選舉", "投票", "民調", "支持度", "當選", "落選", "初選", "大選", "補選",
            "選區", "選民", "選票", "開票", "計票", "驗票", "重選"
        }
        
        # 合併所有停用詞
        all_stopwords = system_stopwords | legislator_stopwords | political_stopwords
        self.stopwords.update(all_stopwords)
        
        logger.info(f"✅ 添加系統停用詞: {len(all_stopwords)} 個")
        logger.info(f"  - 系統字段: {len(system_stopwords)} 個")
        logger.info(f"  - 立委名稱: {len(legislator_stopwords)} 個")
        logger.info(f"  - 政治相關: {len(political_stopwords)} 個")
        logger.info(f"✅ 總停用詞數量: {len(self.stopwords)} 個")
    
    def _connect_local_mongodb(self):
        """連接本地MongoDB - 使用config配置的連接池"""
        try:
            # 使用config中的MongoDB連接池配置，增加超時時間和重試機制
            config = Config()
            self.local_mongo_client = MongoClient(
                'mongodb://localhost:27017/',
                maxPoolSize=config.MONGODB_MAX_POOL_SIZE * 2,  # 本地使用更大的連接池
                minPoolSize=max(5, config.MONGODB_MAX_POOL_SIZE // 2),  # 最小連接數
                maxIdleTimeMS=config.MONGODB_MAX_IDLE_TIME_MS * 2,  # 增加空閒時間
                serverSelectionTimeoutMS=config.MONGODB_SERVER_SELECTION_TIMEOUT_MS * 2,  # 增加選擇超時
                connectTimeoutMS=config.MONGODB_CONNECT_TIMEOUT_MS * 2,  # 增加連接超時
                socketTimeoutMS=config.MONGODB_SOCKET_TIMEOUT_MS * 2,  # 增加Socket超時
                waitQueueTimeoutMS=config.MONGODB_WAIT_QUEUE_TIMEOUT_MS * 2,  # 增加等待超時
                retryWrites=config.MONGODB_RETRY_WRITES,
                retryReads=config.MONGODB_RETRY_READS,
                compressors='zlib',  # 啟用壓縮
                heartbeatFrequencyMS=config.MONGODB_HEARTBEAT_FREQUENCY_MS * 2,  # 增加心跳頻率
                maxConnecting=10  # 限制同時連接數
            )
            self.local_db = self.local_mongo_client['legislator_recall']
            self.local_crawler_data_collection = self.local_db['crawler_data']
            self.local_legislators_collection = self.local_db['legislators']
            logger.info("✅ 本地MongoDB連接成功: legislator_recall (使用config配置的連接池)")
        except Exception as e:
            logger.error(f"❌ 本地MongoDB連接失敗: {e}")
    
    def _connect_atlas_mongodb(self):
        """連接Atlas MongoDB"""
        try:
            # 嘗試多種方式讀取Atlas連接信息
            atlas_uri = None
            atlas_db_name = 'legislator_recall'
            
            # 方法1: 從環境變數讀取
            atlas_uri = os.getenv('MONGODB_ATLAS_URI')
            if atlas_uri:
                logger.info("✅ 從環境變數讀取MongoDB URI")
            
            # 方法2: 從.env文件讀取
            if not atlas_uri:
                env_file = os.path.join(self.base_dir, ".env")
                if os.path.exists(env_file):
                    logger.info("📁 嘗試從.env文件讀取配置")
                    try:
                        with open(env_file, 'r', encoding='utf-8') as f:
                            for line in f:
                                line = line.strip()
                                if line and not line.startswith('#') and '=' in line:
                                    key, value = line.split('=', 1)
                                    if key.strip() == 'MONGODB_ATLAS_URI':
                                        atlas_uri = value.strip().strip('"').strip("'")
                                        logger.info("✅ 從.env文件讀取MongoDB URI")
                                        break
                    except Exception as e:
                        logger.warning(f"⚠️ 讀取.env文件失敗: {e}")
            
            
            # 驗證並連接
            if atlas_uri and 'mongodb+srv://' in atlas_uri and '<db_password>' not in atlas_uri:
                # 使用config中的MongoDB連接池配置，增加超時時間和重試機制
                config = Config()
                self.atlas_mongo_client = MongoClient(
                    atlas_uri,
                    maxPoolSize=config.MONGODB_MAX_POOL_SIZE,  # 使用config配置的連接池大小
                    minPoolSize=max(3, config.MONGODB_MAX_POOL_SIZE // 3),  # 最小連接數
                    maxIdleTimeMS=config.MONGODB_MAX_IDLE_TIME_MS * 2,  # 增加空閒時間
                    serverSelectionTimeoutMS=config.MONGODB_SERVER_SELECTION_TIMEOUT_MS * 2,  # 增加選擇超時
                    connectTimeoutMS=config.MONGODB_CONNECT_TIMEOUT_MS * 2,  # 增加連接超時
                    socketTimeoutMS=config.MONGODB_SOCKET_TIMEOUT_MS * 2,  # 增加Socket超時
                    waitQueueTimeoutMS=config.MONGODB_WAIT_QUEUE_TIMEOUT_MS * 2,  # 增加等待超時
                    retryWrites=config.MONGODB_RETRY_WRITES,
                    retryReads=config.MONGODB_RETRY_READS,
                    compressors='zlib',  # 啟用壓縮
                    heartbeatFrequencyMS=config.MONGODB_HEARTBEAT_FREQUENCY_MS * 2,  # 增加心跳頻率
                    maxConnecting=5  # 限制同時連接數
                )
                self.atlas_db = self.atlas_mongo_client[atlas_db_name]
                self.atlas_legislators_collection = self.atlas_db['legislators']
                logger.info("✅ Atlas MongoDB連接成功 (使用config配置的連接池)")
                logger.info(f"  - 數據庫: {atlas_db_name}")
                logger.info(f"  - 集合: legislators")
            else:
                if atlas_uri:
                    logger.warning(f"⚠️ Atlas MongoDB配置無效: {atlas_uri[:50]}...")
                else:
                    logger.warning("⚠️ 未找到Atlas MongoDB配置，跳過Atlas同步")
                logger.info("💡 請檢查以下配置:")
                logger.info("  1. 環境變數 MONGODB_URI")
                logger.info("  2. .env文件中的 MONGODB_URI")
                logger.info("  3. config.py中的配置")
                
        except Exception as e:
            logger.warning(f"⚠️ Atlas MongoDB連接失敗: {e}")
            logger.info("💡 請檢查MongoDB連接字符串和網絡連接")
    
    def close(self):
        """關閉連接"""
        if self.local_mongo_client:
            self.local_mongo_client.close()
            logger.info("🔌 本地MongoDB連接已關閉")
        
        if self.atlas_mongo_client:
            self.atlas_mongo_client.close()
            logger.info("🔌 Atlas MongoDB連接已關閉")
        
        if self.gpu_processor:
            self.gpu_processor.cleanup()
    
    def update_legislators_parallel(self, legislators: List[str] = None, max_workers: int = 12) -> bool:
        """
        多執行緒同步更新所有立委的legislators集合
        
        Args:
            legislators: 要更新的立委列表
            max_workers: 最大執行緒數
            
        Returns:
            bool: 更新是否成功
        """
        if self.local_mongo_client is None:
            logger.error("❌ 本地MongoDB未連接，無法更新legislators集合")
            return False
        
        if legislators is None:
            legislators = self.load_legislators()
        
        self.total_count = len(legislators)
        self.processed_count = 0
        
        logger.info(f"🚀 開始多執行緒更新legislators集合...")
        logger.info(f"  - 立委數量: {len(legislators)}")
        logger.info(f"  - 最大執行緒數: {max_workers}")
        logger.info(f"  - 使用連接池避免連接洩漏")
        
        try:
            success_count = 0
            failed_legislators = []
            
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                # 提交所有任務
                future_to_legislator = {
                    executor.submit(self._update_single_legislator, legislator): legislator 
                    for legislator in legislators
                }
                
                # 處理完成的任務
                for future in as_completed(future_to_legislator):
                    legislator_name = future_to_legislator[future]
                    try:
                        success = future.result()
                        if success:
                            success_count += 1
                            logger.info(f"✅ {legislator_name}: 更新成功")
                        else:
                            failed_legislators.append(legislator_name)
                            logger.error(f"❌ {legislator_name}: 更新失敗")
                        
                        # 更新進度
                        with self.lock:
                            self.processed_count += 1
                            progress = (self.processed_count / self.total_count) * 100
                            logger.info(f"📊 進度: {self.processed_count}/{self.total_count} ({progress:.1f}%)")
                            
                    except Exception as e:
                        failed_legislators.append(legislator_name)
                        logger.error(f"❌ {legislator_name}: 更新異常: {e}")
                        
                        # 更新進度
                        with self.lock:
                            self.processed_count += 1
            
            # 顯示最終結果
            logger.info(f"🎉 多執行緒更新完成！")
            logger.info(f"  - 成功: {success_count}/{len(legislators)}")
            if failed_legislators:
                logger.warning(f"  - 失敗: {failed_legislators}")
            
            # 同步到Atlas
            if self.atlas_legislators_collection is not None:
                logger.info("🔄 開始同步到Atlas MongoDB...")
                self._sync_to_atlas(legislators)
            
            # 最終進度報告
            logger.info(f"📊 最終進度: {self.processed_count}/{self.total_count} (100%)")
            logger.info(f"🎯 處理完成率: {(self.processed_count / self.total_count) * 100:.1f}%")
            
            return success_count > 0
            
        except Exception as e:
            logger.error(f"❌ 多執行緒更新失敗: {e}")
            return False
    
    def _update_single_legislator(self, legislator: str) -> bool:
        """
        更新單個立委的數據（執行緒安全）- 優化版本，專注於統計和文字雲
        """
        max_retries = 3
        retry_count = 0
        
        while retry_count < max_retries:
            try:
                # 檢查連接健康狀態
                if not self._check_connection_health():
                    logger.warning(f"⚠️ {legislator}: 連接不健康，嘗試重新連接...")
                    self._reconnect_if_needed()
                
                logger.info(f"🔄 開始更新 {legislator} 的統計數據... (嘗試 {retry_count + 1}/{max_retries})")
                
                                 # 1. 一次性查詢所有數據，避免重複查詢
                logger.info(f"  📊 {legislator}: 一次性查詢所有數據...")
                all_data = list(self.local_crawler_data_collection.find(
                     {"name": legislator},
                     {"留言內容": 1, "情感標籤": 1, "情緒": 1, "日期": 1, "_id": 0}
                 ))
                
                if not all_data:
                    logger.warning(f"  ⚠️ {legislator}: 沒有數據，跳過更新")
                    return False
                
                # 2. 在內存中進行所有統計計算
                logger.info(f"  🔄 {legislator}: 在內存中進行統計計算...")
                
                # 基本統計
                user_count = len(all_data)
                comment_count = len([item for item in all_data if item.get("留言內容")])
                
                # 從現有數據獲取情感分析結果（不重新計算）
                existing_data = self.local_legislators_collection.find_one({"name": legislator})
                if existing_data:
                    emotion_analysis = existing_data.get("emotion_analysis", {"joy": 1.0})
                    recall_support = existing_data.get("recall_support", 0)
                    recall_oppose = existing_data.get("recall_oppose", 0)
                else:
                    emotion_analysis = {"joy": 1.0}
                    recall_support = 0
                    recall_oppose = 0
                
                # 3. 快速生成時間序列統計（使用內存數據）
                time_series_stats = self._generate_time_series_stats_from_memory(all_data)
                
                # 4. 快速生成文字雲數據（使用內存數據）
                wordcloud_data = self._generate_wordcloud_data_from_memory(all_data)
                
                # 7. 總體統計
                total_stats = {
                    "total_comments": comment_count,
                    "total_users": user_count
                }
                
                # 構建完整的更新數據
                update_data = {
                    "$set": {
                        "emotion_analysis": emotion_analysis,
                        "recall_support": recall_support,
                        "recall_oppose": recall_oppose,
                        "time_series_stats": time_series_stats,
                        "wordcloud_data": wordcloud_data,
                        "total_stats": total_stats,
                        "last_updated": datetime.utcnow()
                    }
                }
                
                # 更新legislators集合 - 只更新現有記錄，不創建新記錄
                result = self.local_legislators_collection.update_one(
                    {"name": legislator},
                    update_data,
                    upsert=False
                )
                
                if result.modified_count > 0:
                    logger.info(f"  ✅ {legislator}: 更新成功")
                    logger.info(f"    - 用戶數: {user_count}")
                    logger.info(f"    - 留言數: {comment_count}")
                    logger.info(f"    - 時間序列統計點: {sum(len(period.get('stats_points', [])) for period in time_series_stats.values())}")
                    logger.info(f"    - 文字雲詞彙: {len(wordcloud_data)}")
                    return True
                elif result.matched_count > 0:
                    logger.info(f"  ✅ {legislator}: 數據已是最新，無需更新")
                    return True
                else:
                    logger.warning(f"  ⚠️ {legislator}: 在legislators集合中未找到，跳過更新")
                    return False
                    
            except Exception as e:
                retry_count += 1
                logger.error(f"❌ {legislator} 更新失敗 (嘗試 {retry_count}/{max_retries}): {e}")
                
                if retry_count < max_retries:
                    logger.info(f"🔄 {legislator}: 等待 3 秒後重試...")
                    import time
                    time.sleep(3)
                    
                    # 嘗試重新連接
                    self._reconnect_if_needed()
                    continue
                else:
                    logger.error(f"❌ {legislator}: 已達最大重試次數，放棄更新")
                    return False
        
        return False
    
    def _check_connection_health(self) -> bool:
        """檢查MongoDB連接健康狀態"""
        try:
            # 檢查本地連接
            if self.local_mongo_client:
                # 執行簡單的ping命令
                self.local_mongo_client.admin.command('ping')
            
            # 檢查Atlas連接
            if self.atlas_mongo_client:
                # 執行簡單的ping命令
                self.atlas_mongo_client.admin.command('ping')
            
            return True
        except Exception as e:
            logger.warning(f"⚠️ 連接健康檢查失敗: {e}")
            return False
    
    def _reconnect_if_needed(self):
        """如果需要，重新連接MongoDB"""
        try:
            # 檢查本地連接
            if self.local_mongo_client is None or not self._check_connection_health():
                logger.info("🔄 重新連接本地MongoDB...")
                self._connect_local_mongodb()
            
            # 檢查Atlas連接
            if self.atlas_mongo_client is None or not self._check_connection_health():
                logger.info("🔄 重新連接Atlas MongoDB...")
                self._connect_atlas_mongodb()
                
        except Exception as e:
            logger.error(f"❌ 重新連接失敗: {e}")
    
    def _generate_time_series_stats_from_memory(self, all_data: List[Dict]) -> Dict[str, Any]:
        """
        從內存數據快速生成時間序列統計 - 優化版本，避免重複查詢
        
        Args:
            all_data: 已載入的數據列表
            
        Returns:
            Dict: 時間序列統計數據
        """
        try:
            if not all_data:
                return self._get_empty_time_series_stats()
            
            # 定義時間段配置 - 確保每個時間段都有正確的統計點數量
            time_periods = {
                "recent_7_days_cumulative": {"days": 7, "interval": 1, "type": "cumulative", "expected_points": 7},
                "recent_14_days_cumulative": {"days": 14, "interval": 1, "type": "cumulative", "expected_points": 14},
                "recent_30_days_cumulative": {"days": 30, "interval": 1, "type": "cumulative", "expected_points": 30},
                "recent_90_days_cumulative": {"days": 90, "interval": 3, "type": "cumulative", "expected_points": 30},
                "recent_180_days_cumulative": {"days": 180, "interval": 6, "type": "cumulative", "expected_points": 30},
                "recent_365_days_cumulative": {"days": 365, "interval": 12, "type": "cumulative", "expected_points": 30},
                "recent_7_days_daily": {"days": 7, "interval": 1, "type": "daily", "expected_points": 7},
                "recent_14_days_daily": {"days": 14, "interval": 1, "type": "daily", "expected_points": 14},
                "recent_30_days_daily": {"days": 30, "interval": 1, "type": "daily", "expected_points": 30},
                "recent_90_days_daily": {"days": 90, "interval": 3, "type": "daily", "expected_points": 30},
                "recent_180_days_daily": {"days": 180, "interval": 6, "type": "daily", "expected_points": 30},
                "recent_365_days_daily": {"days": 365, "interval": 12, "type": "daily", "expected_points": 30}
            }
            
            stats = {}
            current_date = datetime.now()
            
            for period_name, config in time_periods.items():
                period_stats = self._calculate_period_stats_enhanced(
                    all_data, current_date, config["days"], config["interval"], config["type"]
                )
                
                # 確保統計點數量正確
                expected_points = config["expected_points"]
                if len(period_stats) < expected_points:
                    # 如果統計點不足，填充剩餘的點
                    period_stats = self._fill_missing_stats_points(period_stats, expected_points, config["type"])
                
                stats[period_name] = {
                    "description": self._get_period_description(config["days"], config["interval"], config["type"]),
                    "stats_points": period_stats,
                    "total_points": len(period_stats),
                    "total_comments": self._calculate_total_comments(period_stats, config["type"])
                }
            
            return stats
            
        except Exception as e:
            logger.error(f"❌ 從內存生成時間序列統計失敗: {e}")
            return self._get_empty_time_series_stats()

    def _generate_time_series_stats(self, legislator: str) -> Dict[str, Any]:
        """
        生成完整的時間序列統計
        
        Args:
            legislator: 立委姓名
            
        Returns:
            Dict: 時間序列統計數據
        """
        try:
            # 使用聚合查詢直接獲取統計數據，避免游標過期問題
            pipeline = [
                {"$match": {"name": legislator}},
                {"$project": {
                    "留言內容": 1, 
                    "情感標籤": 1, 
                    "情緒": 1, 
                    "日期": 1,  # 修正：使用日期而不是時間
                    "_id": 0
                }}
                # 移除limit限制，確保載入完整數據
            ]
            
            try:
                # 嘗試使用聚合查詢
                all_data = list(self.local_crawler_data_collection.aggregate(pipeline, allowDiskUse=True))
                logger.debug(f"  📊 {legislator}: 通過聚合查詢載入 {len(all_data)} 條數據")
            except Exception as agg_error:
                logger.warning(f"⚠️ 聚合查詢失敗，使用備用方案: {agg_error}")
                # 備用方案：使用簡單查詢，移除數量限制
                all_data = list(self.local_crawler_data_collection.find(
                    {"name": legislator},
                    {"留言內容": 1, "情感標籤": 1, "情緒": 1, "日期": 1, "_id": 0}
                ))
                logger.debug(f"  📊 {legislator}: 通過備用查詢載入 {len(all_data)} 條數據")
            
            if not all_data:
                return self._get_empty_time_series_stats()
            
            # 定義時間段配置 - 確保每個時間段都有正確的統計點數量
            time_periods = {
                "recent_7_days_cumulative": {"days": 7, "interval": 1, "type": "cumulative", "expected_points": 7},
                "recent_14_days_cumulative": {"days": 14, "interval": 1, "type": "cumulative", "expected_points": 14},
                "recent_30_days_cumulative": {"days": 30, "interval": 1, "type": "cumulative", "expected_points": 30},
                "recent_90_days_cumulative": {"days": 90, "interval": 3, "type": "cumulative", "expected_points": 30},
                "recent_180_days_cumulative": {"days": 180, "interval": 6, "type": "cumulative", "expected_points": 30},
                "recent_365_days_cumulative": {"days": 365, "interval": 12, "type": "cumulative", "expected_points": 30},
                "recent_7_days_daily": {"days": 7, "interval": 1, "type": "daily", "expected_points": 7},
                "recent_14_days_daily": {"days": 14, "interval": 1, "type": "daily", "expected_points": 14},
                "recent_30_days_daily": {"days": 30, "interval": 1, "type": "daily", "expected_points": 30},
                "recent_90_days_daily": {"days": 90, "interval": 3, "type": "daily", "expected_points": 30},
                "recent_180_days_daily": {"days": 180, "interval": 6, "type": "daily", "expected_points": 30},
                "recent_365_days_daily": {"days": 365, "interval": 12, "type": "daily", "expected_points": 30}
            }
            
            stats = {}
            current_date = datetime.now()
            
            for period_name, config in time_periods.items():
                period_stats = self._calculate_period_stats_enhanced(
                    all_data, current_date, config["days"], config["interval"], config["type"]
                )
                
                # 確保統計點數量正確
                expected_points = config["expected_points"]
                if len(period_stats) < expected_points:
                    # 如果統計點不足，填充剩餘的點
                    period_stats = self._fill_missing_stats_points(period_stats, expected_points, config["type"])
                
                stats[period_name] = {
                    "description": self._get_period_description(config["days"], config["interval"], config["type"]),
                    "stats_points": period_stats,
                    "total_points": len(period_stats),
                    "total_comments": self._calculate_total_comments(period_stats, config["type"])
                }
            
            return stats
            
        except Exception as e:
            logger.error(f"❌ 生成時間序列統計失敗: {e}")
            return self._get_empty_time_series_stats()
    
    def _get_empty_time_series_stats(self) -> Dict[str, Any]:
        """返回空的時間序列統計結構"""
        empty_stats = {}
        periods = [
            "recent_7_days_cumulative", "recent_14_days_cumulative", "recent_30_days_cumulative",
            "recent_90_days_cumulative", "recent_180_days_cumulative", "recent_365_days_cumulative",
            "recent_7_days_daily", "recent_14_days_daily", "recent_30_days_daily",
            "recent_90_days_daily", "recent_180_days_daily", "recent_365_days_daily"
        ]
        
        for period in periods:
            empty_stats[period] = {
                "description": f"{period.replace('_', ' ').title()}",
                "stats_points": [],
                "total_points": 0,
                "total_comments": 0
            }
        
        return empty_stats
    
    def _fill_missing_stats_points(self, existing_stats: List[Dict], expected_points: int, type_: str) -> List[Dict]:
        """
        填充缺失的統計點 - 修正累積邏輯
        
        Args:
            existing_stats: 現有的統計點
            expected_points: 期望的統計點數量
            type_: 統計類型 (cumulative 或 daily)
            
        Returns:
            List[Dict]: 完整的統計點列表
        """
        if len(existing_stats) >= expected_points:
            return existing_stats
        
        # 如果沒有現有統計點，創建空的統計點
        if not existing_stats:
            empty_point = {
                "date": (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d"),
                "emotion_counts": {"anger": 0, "disgust": 0, "trust": 0, "sadness": 0, "surprise": 0, "joy": 0, "anticipation": 0, "fear": 0},
                "emotion_ratio": {"anger": 0, "disgust": 0, "trust": 0, "sadness": 0, "surprise": 0, "joy": 0, "anticipation": 0, "fear": 0},
                "sentiment_counts": {"POSITIVE": 0, "NEGATIVE": 0, "NEUTRAL": 0},
                "comment_count": 0
            }
            return [empty_point] * expected_points
        
        # 獲取最後一個統計點的數據作為基準
        last_point = existing_stats[-1]
        
        # 填充缺失的統計點
        filled_stats = existing_stats.copy()
        while len(filled_stats) < expected_points:
            if type_ == "cumulative":
                # 累積模式：使用最後一個點的數據（但確保不超過實際數據量）
                new_point = {
                    "date": (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d"),
                    "emotion_counts": last_point["emotion_counts"].copy(),
                    "emotion_ratio": last_point["emotion_ratio"].copy(),
                    "sentiment_counts": last_point["sentiment_counts"].copy(),
                    "comment_count": last_point["comment_count"]  # 保持最後一個有效點的數量
                }
            else:
                # 每日模式：使用零值
                new_point = {
                    "date": (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d"),
                    "emotion_counts": {"anger": 0, "disgust": 0, "trust": 0, "sadness": 0, "surprise": 0, "joy": 0, "anticipation": 0, "fear": 0},
                    "emotion_ratio": {"anger": 0, "disgust": 0, "trust": 0, "sadness": 0, "surprise": 0, "joy": 0, "anticipation": 0, "fear": 0},
                    "sentiment_counts": {"POSITIVE": 0, "NEGATIVE": 0, "NEUTRAL": 0},
                    "comment_count": 0
                }
            
            filled_stats.append(new_point)
        
        return filled_stats
    
    def _get_period_description(self, days: int, interval: int, type_: str) -> str:
        """生成時間段描述"""
        if type_ == "cumulative":
            if days <= 7:
                return f"最近{days}天 (累積，每天一個統計點)"
            elif days <= 30:
                return f"最近{days}天 (累積，每天一個統計點)"
            elif days <= 90:
                return f"最近{days}天 (累積，每{interval}天一個統計點)"
            else:
                return f"最近{days}天 (累積，每{interval}天一個統計點)"
        else:  # daily
            if days <= 7:
                return f"最近{days}天 (每日，每天一個統計點)"
            elif days <= 30:
                return f"最近{days}天 (每日，每天一個統計點)"
            elif days <= 90:
                return f"最近{days}天 (每日，每{interval}天一個統計點)"
            else:
                return f"最近{days}天 (每日，每{interval}天一個統計點)"
    
    def _calculate_period_stats_enhanced(self, data: List[Dict], current_date: datetime, days: int, interval: int, type_: str) -> List[Dict]:
        """
        計算增強的期間統計 - 修正累積邏輯
        
        Args:
            data: 數據列表
            current_date: 當前日期
            days: 天數
            interval: 間隔
            type_: 類型 (cumulative 或 daily)
            
        Returns:
            List[Dict]: 統計點列表
        """
        try:
            # 修正：使用當前日期作為基準點，而不是昨天
            period_start = current_date - timedelta(days=days-1)
            period_end = current_date
            
            logger.debug(f"📅 計算期間統計: {days}天, 從 {period_start.strftime('%Y-%m-%d')} 到 {period_end.strftime('%Y-%m-%d')}")
            
            stats_points = []
            current_point = period_start
            
            # 獲取總數據量作為上限檢查
            total_available_comments = len(data)
            
            # 用於累積模式的變數
            previous_cumulative_stats = None
            
            # 先計算起始點的基準累積數據
            if type_ == "cumulative":
                logger.debug(f"📊 計算起始點基準數據: {period_start.strftime('%Y-%m-%d')}")
                # 修正：累積統計應該從期間開始日期開始，而不是從最早日期
                base_cumulative_stats = self._calculate_cumulative_stats_from_period_start(data, period_start, period_end, total_available_comments)
                logger.debug(f"📊 起始點基準數據: 留言數={base_cumulative_stats['comment_count']}")
            
            while current_point <= period_end:
                # 計算該時間點的統計數據
                point_stats = self._calculate_point_stats_enhanced(data, current_point, interval, type_)
                
                if point_stats:
                    if type_ == "cumulative":
                        if current_point == period_start:
                            # 起始點：使用已計算的基準累積數據
                            logger.debug(f"📊 起始點 {current_point.strftime('%Y-%m-%d')}: 使用基準累積數據")
                            cumulative_stats = base_cumulative_stats.copy()
                        else:
                            # 後續點：基於起始點的基準數據，加上從起始點到當前點的新增數據
                            logger.debug(f"📊 後續點 {current_point.strftime('%Y-%m-%d')}: 基於起始點基準 + 新增數據")
                            # 計算從起始點到當前點的新增數據
                            new_data_stats = self._calculate_data_between_dates(data, period_start, current_point)
                            
                            # 基於起始點基準，加上新增數據
                            cumulative_stats = self._add_to_previous_stats(base_cumulative_stats, new_data_stats)
                        
                        current_emotion_counts = cumulative_stats["emotion_counts"]
                        current_sentiment_counts = cumulative_stats["sentiment_counts"]
                        current_comment_count = cumulative_stats["comment_count"]
                    else:
                        # 每日模式：只使用當天的數據
                        current_emotion_counts = point_stats["emotion_counts"]
                        current_sentiment_counts = point_stats["sentiment_counts"]
                        current_comment_count = point_stats["comment_count"]
                    
                    # 計算情緒比例
                    total_emotions = sum(current_emotion_counts.values())
                    emotion_ratio = {}
                    if total_emotions > 0:
                        for emotion, count in current_emotion_counts.items():
                            emotion_ratio[emotion] = round(count / total_emotions * 100, 2)
                    
                    stats_points.append({
                        "date": current_point.strftime("%Y-%m-%d"),
                        "emotion_counts": current_emotion_counts.copy(),
                        "emotion_ratio": emotion_ratio,
                        "sentiment_counts": current_sentiment_counts.copy(),
                        "comment_count": current_comment_count
                    })
                
                # 移動到下一個時間點
                current_point += timedelta(days=interval)
            
            # 按日期排序
            stats_points.sort(key=lambda x: x["date"])
            
            logger.debug(f"📊 生成統計點數量: {len(stats_points)}")
            return stats_points
            
        except Exception as e:
            logger.error(f"❌ 計算期間統計失敗: {e}")
            return []
    
    def _calculate_cumulative_stats_from_period_start(self, data: List[Dict], period_start: datetime, period_end: datetime, total_available_comments: int) -> Dict:
        """
        計算從期間開始日期到結束日期的累積統計 - 修正累積邏輯
        
        Args:
            data: 數據列表
            period_start: 期間開始日期
            period_end: 期間結束日期
            total_available_comments: 總可用留言數
            
        Returns:
            Dict: 累積統計數據
        """
        try:
            # 初始化累積統計
            cumulative_emotion_counts = {
                "anger": 0, "disgust": 0, "trust": 0, "sadness": 0,
                "surprise": 0, "joy": 0, "anticipation": 0, "fear": 0
            }
            cumulative_sentiment_counts = {
                "POSITIVE": 0, "NEGATIVE": 0, "NEUTRAL": 0
            }
            cumulative_comment_count = 0
            
            # 調試：檢查數據結構
            logger.debug(f"🔍 _calculate_cumulative_stats_from_period_start: 期間從 {period_start} 到 {period_end}, 數據總量 {len(data)}")
            
            # 檢查前幾個數據項的日期字段
            sample_dates = []
            for i, item in enumerate(data[:5]):
                 if isinstance(item, dict):
                     date_str = item.get("日期", "")
                     sample_dates.append(f"項目{i}: {date_str}")
            logger.debug(f"🔍 前5個數據項的日期: {sample_dates}")
            
            # 計算期間內的累積數據
            for item in data:
                if isinstance(item, dict):
                    # 檢查日期 - 只統計期間內的數據
                    item_date_str = item.get("日期", "")
                    if item_date_str:
                        try:
                            # 嘗試解析日期
                            if "T" in item_date_str:
                                # ISO格式: 2025-08-20T12:00:00
                                item_date = datetime.fromisoformat(item_date_str.replace("Z", "+00:00"))
                            elif len(item_date_str) == 10:
                                # YYYY-MM-DD格式
                                item_date = datetime.strptime(item_date_str, "%Y-%m-%d")
                            elif len(item_date_str) == 19:
                                # YYYY-MM-DD HH:MM:SS格式
                                item_date = datetime.strptime(item_date_str, "%Y-%m-%d %H:%M:%S")
                            else:
                                # 無法解析的日期格式，跳過
                                logger.debug(f"⚠️ 無法解析的日期格式: {item_date_str}")
                                continue
                            
                            # 只統計期間內的數據
                            if item_date < period_start or item_date > period_end:
                                continue
                                
                        except (ValueError, TypeError) as e:
                            # 日期解析失敗，跳過
                            logger.debug(f"⚠️ 日期解析失敗: {item_date_str}, 錯誤: {e}")
                            continue
                    else:
                        # 沒有日期字段，跳過
                        logger.debug(f"⚠️ 項目缺少日期字段: {item.get('留言內容', '')[:50]}...")
                        continue
                    
                    # 統計情緒
                    emotion = item.get("情緒", "").lower()
                    if emotion in cumulative_emotion_counts:
                        cumulative_emotion_counts[emotion] += 1
                    
                    # 統計情感標籤
                    sentiment = item.get("情感標籤", "").upper()
                    if sentiment in cumulative_sentiment_counts:
                        cumulative_sentiment_counts[sentiment] += 1
                    
                    cumulative_comment_count += 1
            
            logger.debug(f"🔍 期間累積統計結果: 留言數={cumulative_comment_count}, 情緒={cumulative_emotion_counts}, 情感={cumulative_sentiment_counts}")
            
            return {
                "emotion_counts": cumulative_emotion_counts,
                "sentiment_counts": cumulative_sentiment_counts,
                "comment_count": cumulative_comment_count
            }
            
        except Exception as e:
            logger.error(f"❌ 計算期間累積統計失敗: {e}")
            return {
                "emotion_counts": {"anger": 0, "disgust": 0, "trust": 0, "sadness": 0, "surprise": 0, "joy": 0, "anticipation": 0, "fear": 0},
                "sentiment_counts": {"POSITIVE": 0, "NEGATIVE": 0, "NEUTRAL": 0},
                "comment_count": 0
            }
    
    def _calculate_cumulative_stats_up_to_date(self, data: List[Dict], target_date: datetime, total_available_comments: int) -> Dict:
        """
        計算到指定日期的累積統計 - 修正累積邏輯
        
        Args:
            data: 數據列表
            target_date: 目標日期
            total_available_comments: 總可用留言數
            
        Returns:
            Dict: 累積統計數據
        """
        try:
            # 初始化累積統計
            cumulative_emotion_counts = {
                "anger": 0, "disgust": 0, "trust": 0, "sadness": 0,
                "surprise": 0, "joy": 0, "anticipation": 0, "fear": 0
            }
            cumulative_sentiment_counts = {
                "POSITIVE": 0, "NEGATIVE": 0, "NEUTRAL": 0
            }
            cumulative_comment_count = 0
            
            # 調試：檢查數據結構
            logger.debug(f"🔍 _calculate_cumulative_stats_up_to_date: 目標日期 {target_date}, 數據總量 {len(data)}")
            
                         # 檢查前幾個數據項的日期字段
            sample_dates = []
            for i, item in enumerate(data[:5]):
                 if isinstance(item, dict):
                     date_str = item.get("日期", "")
                     sample_dates.append(f"項目{i}: {date_str}")
            logger.debug(f"🔍 前5個數據項的日期: {sample_dates}")
            
            # 計算從開始到目標日期的累積數據
            for item in data:
                if isinstance(item, dict):
                    # 檢查日期 - 只統計到目標日期的數據
                    item_date_str = item.get("日期", "")
                    if item_date_str:
                        try:
                            # 嘗試解析日期
                            if "T" in item_date_str:
                                # ISO格式: 2025-08-20T12:00:00
                                item_date = datetime.fromisoformat(item_date_str.replace("Z", "+00:00"))
                            elif len(item_date_str) == 10:
                                # YYYY-MM-DD格式
                                item_date = datetime.strptime(item_date_str, "%Y-%m-%d")
                            elif len(item_date_str) == 19:
                                # YYYY-MM-DD HH:MM:SS格式
                                item_date = datetime.strptime(item_date_str, "%Y-%m-%d %H:%M:%S")
                            else:
                                # 無法解析的日期格式，跳過
                                logger.debug(f"⚠️ 無法解析的日期格式: {item_date_str}")
                                continue
                            
                            # 只統計到目標日期的數據
                            if item_date > target_date:
                                continue
                                
                        except (ValueError, TypeError) as e:
                            # 日期解析失敗，跳過
                            logger.debug(f"⚠️ 日期解析失敗: {item_date_str}, 錯誤: {e}")
                            continue
                    else:
                        # 沒有日期字段，跳過
                        logger.debug(f"⚠️ 項目缺少日期字段: {item.get('留言內容', '')[:50]}...")
                        continue
                    
                    # 統計情緒
                    emotion = item.get("情緒", "").lower()
                    if emotion in cumulative_emotion_counts:
                        cumulative_emotion_counts[emotion] += 1
                    
                    # 統計情感標籤
                    sentiment = item.get("情感標籤", "").upper()
                    if sentiment in cumulative_sentiment_counts:
                        cumulative_sentiment_counts[sentiment] += 1
                    
                    cumulative_comment_count += 1
            
            logger.debug(f"🔍 累積統計結果: 留言數={cumulative_comment_count}, 情緒={cumulative_emotion_counts}, 情感={cumulative_sentiment_counts}")
            
            # 重要：確保累積數量不超過總可用數量
            if cumulative_comment_count > total_available_comments:
                logger.warning(f"⚠️ 累積數量 ({cumulative_comment_count}) 超過總可用數量 ({total_available_comments})，進行修正")
                cumulative_comment_count = total_available_comments
                
                # 按比例調整情緒和情感統計
                ratio = total_available_comments / cumulative_comment_count
                for emotion in cumulative_emotion_counts:
                    cumulative_emotion_counts[emotion] = int(cumulative_emotion_counts[emotion] * ratio)
                
                for sentiment in cumulative_sentiment_counts:
                    cumulative_sentiment_counts[sentiment] = int(cumulative_sentiment_counts[sentiment] * ratio)
            
            return {
                "emotion_counts": cumulative_emotion_counts,
                "sentiment_counts": cumulative_sentiment_counts,
                "comment_count": cumulative_comment_count
            }
            
        except Exception as e:
            logger.error(f"❌ 計算累積統計失敗: {e}")
            return {
                "emotion_counts": {"anger": 0, "disgust": 0, "trust": 0, "sadness": 0, "surprise": 0, "joy": 0, "anticipation": 0, "fear": 0},
                "sentiment_counts": {"POSITIVE": 0, "NEGATIVE": 0, "NEUTRAL": 0},
                "comment_count": 0
            }
    
    def _calculate_point_stats_enhanced(self, data: List[Dict], point_date: datetime, interval: int, type_: str) -> Dict:
        """
        計算單個時間點的增強統計
        
        Args:
            data: 數據列表
            point_date: 時間點
            interval: 間隔
            type_: 類型
            
        Returns:
            Dict: 統計數據
        """
        try:
            # 計算時間範圍
            start_date = point_date
            end_date = point_date + timedelta(days=interval)
            
            # 初始化統計
            emotion_counts = {
                "anger": 0, "disgust": 0, "trust": 0, "sadness": 0,
                "surprise": 0, "joy": 0, "anticipation": 0, "fear": 0
            }
            
            sentiment_counts = {
                "POSITIVE": 0, "NEGATIVE": 0, "NEUTRAL": 0
            }
            
            comment_count = 0
            
            # 統計該時間範圍內的數據
            for item in data:
                if isinstance(item, dict):
                    # 檢查日期 - 只統計該時間範圍內的數據
                    item_date_str = item.get("日期", "")
                    if item_date_str:
                        try:
                            # 嘗試解析日期
                            if "T" in item_date_str:
                                # ISO格式: 2025-08-20T12:00:00
                                item_date = datetime.fromisoformat(item_date_str.replace("Z", "+00:00"))
                            elif len(item_date_str) == 10:
                                # YYYY-MM-DD格式
                                item_date = datetime.strptime(item_date_str, "%Y-%m-%d")
                            elif len(item_date_str) == 19:
                                # YYYY-MM-DD HH:MM:SS格式
                                item_date = datetime.strptime(item_date_str, "%Y-%m-%d %H:%M:%S")
                            else:
                                # 無法解析的日期格式，跳過
                                continue
                            
                            # 只統計該時間範圍內的數據
                            if item_date < start_date or item_date >= end_date:
                                continue
                                
                        except (ValueError, TypeError) as e:
                            # 日期解析失敗，跳過
                            logger.debug(f"⚠️ 日期解析失敗: {item_date_str}, 錯誤: {e}")
                            continue
                    
                    comment_count += 1
                    
                    # 統計情緒
                    emotion = item.get("情緒", "").lower()
                    if emotion in emotion_counts:
                        emotion_counts[emotion] += 1
                    
                    # 統計情感標籤
                    sentiment = item.get("情感標籤", "").upper()
                    if sentiment in sentiment_counts:
                        sentiment_counts[sentiment] += 1
            
            # 計算情緒比例
            total_emotions = sum(emotion_counts.values())
            emotion_ratio = {}
            if total_emotions > 0:
                for emotion, count in emotion_counts.items():
                    emotion_ratio[emotion] = round(count / total_emotions * 100, 2)
            
            return {
                "emotion_counts": emotion_counts,
                "emotion_ratio": emotion_ratio,
                "sentiment_counts": sentiment_counts,
                "comment_count": comment_count
            }
            
        except Exception as e:
            logger.error(f"❌ 計算時間點統計失敗: {e}")
            return {}
    
    def _calculate_data_between_dates(self, data: List[Dict], start_date: datetime, end_date: datetime) -> Dict:
        """
        計算兩個日期之間的數據統計
        
        Args:
            data: 數據列表
            start_date: 開始日期
            end_date: 結束日期
            
        Returns:
            Dict: 統計數據
        """
        try:
            # 初始化統計
            emotion_counts = {
                "anger": 0, "disgust": 0, "trust": 0, "sadness": 0,
                "surprise": 0, "joy": 0, "anticipation": 0, "fear": 0
            }
            
            sentiment_counts = {
                "POSITIVE": 0, "NEGATIVE": 0, "NEUTRAL": 0
            }
            
            comment_count = 0
            
            # 統計該時間範圍內的數據
            for item in data:
                if isinstance(item, dict):
                    # 檢查日期
                    item_date_str = item.get("日期", "")
                    if item_date_str:
                        try:
                            # 嘗試解析日期
                            if "T" in item_date_str:
                                # ISO格式: 2025-08-20T12:00:00
                                item_date = datetime.fromisoformat(item_date_str.replace("Z", "+00:00"))
                            elif len(item_date_str) == 10:
                                # YYYY-MM-DD格式
                                item_date = datetime.strptime(item_date_str, "%Y-%m-%d")
                            elif len(item_date_str) == 19:
                                # YYYY-MM-DD HH:MM:SS格式
                                item_date = datetime.strptime(item_date_str, "%Y-%m-%d %H:%M:%S")
                            else:
                                # 無法解析的日期格式，跳過
                                continue
                            
                            # 只統計該時間範圍內的數據
                            if item_date < start_date or item_date >= end_date:
                                continue
                                
                        except (ValueError, TypeError) as e:
                            # 日期解析失敗，跳過
                            logger.debug(f"⚠️ 日期解析失敗: {item_date_str}, 錯誤: {e}")
                            continue
                    
                    comment_count += 1
                    
                    # 統計情緒
                    emotion = item.get("情緒", "").lower()
                    if emotion in emotion_counts:
                        emotion_counts[emotion] += 1
                    
                    # 統計情感標籤
                    sentiment = item.get("情感標籤", "").upper()
                    if sentiment in sentiment_counts:
                        sentiment_counts[sentiment] += 1
            
            return {
                "emotion_counts": emotion_counts,
                "sentiment_counts": sentiment_counts,
                "comment_count": comment_count
            }
            
        except Exception as e:
            logger.error(f"❌ 計算日期間數據統計失敗: {e}")
            return {
                "emotion_counts": {"anger": 0, "disgust": 0, "trust": 0, "sadness": 0, "surprise": 0, "joy": 0, "anticipation": 0, "fear": 0},
                "sentiment_counts": {"POSITIVE": 0, "NEGATIVE": 0, "NEUTRAL": 0},
                "comment_count": 0
            }
    
    def _add_to_previous_stats(self, previous_stats: Dict, new_data_stats: Dict) -> Dict:
        """
        將新數據統計加到前一個累積統計上
        
        Args:
            previous_stats: 前一個累積統計
            new_data_stats: 新數據統計
            
        Returns:
            Dict: 新的累積統計
        """
        try:
            if not previous_stats:
                return new_data_stats
            
            # 合併情緒統計
            combined_emotion_counts = {}
            for emotion in previous_stats["emotion_counts"]:
                combined_emotion_counts[emotion] = (
                    previous_stats["emotion_counts"].get(emotion, 0) + 
                    new_data_stats["emotion_counts"].get(emotion, 0)
                )
            
            # 合併情感統計
            combined_sentiment_counts = {}
            for sentiment in previous_stats["sentiment_counts"]:
                combined_sentiment_counts[sentiment] = (
                    previous_stats["sentiment_counts"].get(sentiment, 0) + 
                    new_data_stats["sentiment_counts"].get(sentiment, 0)
                )
            
            # 合併留言數
            combined_comment_count = (
                previous_stats.get("comment_count", 0) + 
                new_data_stats.get("comment_count", 0)
            )
            
            logger.debug(f"📊 累積統計合併: 前一點={previous_stats.get('comment_count', 0)}, 新增={new_data_stats.get('comment_count', 0)}, 合計={combined_comment_count}")
            
            return {
                "emotion_counts": combined_emotion_counts,
                "sentiment_counts": combined_sentiment_counts,
                "comment_count": combined_comment_count
            }
            
        except Exception as e:
            logger.error(f"❌ 合併統計數據失敗: {e}")
            return previous_stats
    
    def _generate_wordcloud_data_from_memory(self, all_data: List[Dict]) -> List[Dict]:
        """
        從內存數據快速生成文字雲 - 優化版本，避免重複查詢
        
        Args:
            all_data: 已載入的數據列表
            
        Returns:
            List[Dict]: 文字雲數據列表
        """
        try:
            if not all_data:
                return []
            
            # 在內存中進行詞頻統計
            word_counts = {}
            
            for item in all_data:
                content = item.get("留言內容", "")
                if not content or len(content) < 10:
                    continue
                
                # 使用jieba分詞
                words = jieba.cut(content)
                for word in words:
                    if self._is_valid_word_for_wordcloud(word, "n"):  # 簡化詞性檢查
                        word_counts[word] = word_counts.get(word, 0) + 1
            
            # 轉換為文字雲格式並排序
            wordcloud_data = []
            for word, count in sorted(word_counts.items(), key=lambda x: x[1], reverse=True):
                wordcloud_data.append({
                    "text": word,
                    "weight": count
                })
            
            # 限制數量（取前50個，避免數據過大）
            final_data = wordcloud_data[:50]
            
            logger.info(f"✅ 文字雲生成成功（內存處理），共 {len(final_data)} 個詞彙")
            return final_data
            
        except Exception as e:
            logger.error(f"❌ 從內存生成文字雲失敗: {e}")
            return []

    def _generate_wordcloud_data_enhanced(self, legislator: str) -> List[Dict]:
        """
        使用jieba分詞生成增強的文字雲數據 - 優化記憶體使用，避免BSON大小限制和游標過期
        
        Args:
            legislator: 立委姓名
            
        Returns:
            List[Dict]: 文字雲數據列表
        """
        try:
            # 使用聚合查詢直接獲取詞頻統計，避免游標過期問題
            pipeline = [
                {"$match": {"name": legislator, "留言內容": {"$exists": True, "$ne": ""}}},
                {"$project": {"留言內容": 1}},
                {"$limit": 100000},  # 限制處理數量，提高速度
                {"$addFields": {
                    "words": {
                        "$function": {
                            "body": """
                            function(content) {
                                if (!content || content.length < 10) return [];
                                // 簡單的詞彙分割，避免在MongoDB中執行複雜的jieba邏輯
                                var words = content.split(/[\\s\\n\\r\\t.,!?;:()\\[\\]{}"'`~@#$%^&*+=|\\/<>]+/);
                                return words.filter(function(word) {
                                    return word.length >= 2 && word.length <= 10 && 
                                           /^[\\u4e00-\\u9fa5a-zA-Z0-9]+$/.test(word);
                                });
                                }
                            """,
                            "args": ["$留言內容"],
                            "lang": "js"
                        }
                    }
                }},
                {"$unwind": "$words"},
                {"$group": {"_id": "$words", "count": {"$sum": 1}}},
                {"$sort": {"count": -1}},
                {"$limit": 100}  # 只取前100個高頻詞
            ]
            
            try:
                # 嘗試使用聚合查詢
                result = list(self.local_crawler_data_collection.aggregate(pipeline, allowDiskUse=True))
                
                if result:
                    # 轉換為文字雲格式
                    wordcloud_data = []
                    for item in result:
                        word = item["_id"]
                        count = item["count"]
                        
                        # 簡單的詞彙過濾
                        if self._is_simple_word_valid(word):
                            wordcloud_data.append({
                                "text": word,
                                "weight": count
                            })
                    
                    # 限制數量（取前50個，避免數據過大）
                    final_data = wordcloud_data[:50]
                    
                    logger.info(f"✅ {legislator}: 文字雲生成成功（聚合查詢），共 {len(final_data)} 個詞彙")
                    return final_data
                    
            except Exception as agg_error:
                logger.warning(f"⚠️ 聚合查詢失敗，使用備用方案: {agg_error}")
            
            # 備用方案：使用簡單的關鍵詞提取
            return self._generate_wordcloud_data_simple(legislator)
            
        except Exception as e:
            logger.error(f"❌ 生成增強文字雲數據失敗: {e}")
            # 如果還是失敗，返回簡單版本
            return self._generate_wordcloud_data_simple(legislator)
    
    def _is_valid_word_for_wordcloud(self, word: str, flag: str) -> bool:
        """
        判斷詞彙是否適合用於文字雲 - 增強過濾邏輯
        
        Args:
            word: 詞彙
            flag: 詞性標註
            
        Returns:
            bool: 是否有效
        """
        # 基本長度檢查
        if len(word) < 2:
            return False
        
        # 排除純數字
        if word.isdigit():
            return False
        
        # 排除單個英文字母
        if len(word) == 1 and word.isalpha():
            return False
        
        # 排除停用詞（包含系統詞彙、立委名稱、政治詞彙）
        if word in self.stopwords:
            return False
        
        # 排除看起來像系統字段的詞彙
        if self._looks_like_system_field(word):
            return False
        
        # 使用詞性標註進行過濾
        # 保留的詞性：
        # n: 名詞, nr: 人名, ns: 地名, nt: 機構名, nz: 其他專名
        # v: 動詞, vd: 副動詞, vn: 名動詞
        # a: 形容詞, ad: 副形詞, an: 名形詞
        # d: 副詞
        # 排除的詞性：
        # u: 助詞, p: 介詞, c: 連詞, e: 嘆詞, y: 語氣詞
        # r: 代詞, m: 數詞, q: 量詞, w: 標點符號
        
        valid_flags = {'n', 'nr', 'ns', 'nt', 'nz', 'v', 'vd', 'vn', 'a', 'ad', 'an', 'd'}
        exclude_flags = {'u', 'p', 'c', 'e', 'y', 'r', 'm', 'q', 'w'}
        
        # 檢查詞性
        if flag in exclude_flags:
            return False
        
        # 如果是名詞、動詞、形容詞等，進一步檢查
        if flag in valid_flags:
            # 排除一些常見的無意義詞彙
            meaningless_words = {
                '不要', '自己', '出來', '這個', '那個', '這些', '那些',
                '什麼', '怎麼', '為什麼', '哪裡', '什麼時候', '誰', '哪個',
                '可以', '可能', '應該', '必須', '需要', '想要', '希望',
                '覺得', '認為', '知道', '看到', '聽到', '想到', '說到',
                '還是', '就是', '只是', '沒有', '不會', '不能', '不用', '不是',
                '一個', '兩個', '三個', '幾個', '很多', '一些', '一點',
                '真的', '確實', '當然', '其實', '實際', '基本', '主要',
                '現在', '以前', '之前', '以後', '之後', '目前', '當時',
                '今天', '昨天', '明天', '今年', '去年', '明年',
                '這樣', '那樣', '如此', '這麼', '那麼', '非常', '特別',
                '比較', '相對', '絕對', '完全', '幾乎', '差不多', '大概',
                '因為', '所以', '如果', '雖然', '但是', '然而', '不過',
                '首先', '其次', '最後', '總之', '因此', '所以', '然後',
                '而且', '另外', '或者', '以及', '還有', '並且', '同時'
            }
            
            if word in meaningless_words:
                return False
            
            return True
        
        return False
    
    def _is_simple_word_valid(self, word: str) -> bool:
        """
        簡單的詞彙驗證 - 用於聚合查詢結果
        
        Args:
            word: 詞彙
            
        Returns:
            bool: 是否有效
        """
        if not word or len(word) < 2 or len(word) > 10:
            return False
        
        # 排除純數字
        if word.isdigit():
            return False
        
        # 排除單個英文字母
        if len(word) == 1 and word.isalpha():
            return False
        
        # 排除停用詞
        if word in self.stopwords:
            return False
        
        # 排除看起來像系統字段的詞彙
        if self._looks_like_system_field(word):
            return False
        
        return True
    
    def _looks_like_system_field(self, word: str) -> bool:
        """
        檢查詞彙是否看起來像系統字段
        
        Args:
            word: 詞彙
            
        Returns:
            bool: 是否像系統字段
        """
        # 系統字段特徵
        system_patterns = [
            # 包含系統關鍵詞
            lambda w: any(keyword in w for keyword in ["平台", "來源", "時間", "日期", "標題", "內容", "標籤", "分類", "狀態"]),
            
            # 看起來像欄位名稱
            lambda w: any(pattern in w for pattern in ["欄位", "字段", "屬性", "參數", "設定", "配置", "選項"]),
            
            # 看起來像技術詞彙
            lambda w: any(pattern in w for pattern in ["api", "sdk", "json", "xml", "http", "url", "ip", "端口"]),
            
            # 看起來像數據庫相關
            lambda w: any(pattern in w for pattern in ["數據庫", "集合", "文檔", "記錄", "索引", "查詢", "更新", "刪除"]),
            
            # 看起來像時間格式
            lambda w: any(pattern in w for pattern in ["年", "月", "日", "時", "分", "秒", "週", "季"]),
            
            # 看起來像編號或ID
            lambda w: any(pattern in w for pattern in ["編號", "序號", "ID", "id", "號碼", "代碼", "代號"]),
            
            # 看起來像狀態詞彙
            lambda w: any(pattern in w for pattern in ["狀態", "結果", "成功", "失敗", "錯誤", "警告", "信息", "通知","@"])
        ]
        
        # 檢查是否匹配任何系統字段模式
        for pattern in system_patterns:
            if pattern(word):
                return True
        
        return False
    
    def _generate_wordcloud_data_simple(self, legislator: str) -> List[Dict]:
        """
        簡單的關鍵詞提取（備用方案）
        
        Args:
            legislator: 立委姓名
            
        Returns:
            List[Dict]: 文字雲數據列表
        """
        try:
            # 獲取該立委的所有留言內容
            comments = self.local_crawler_data_collection.find(
                {"name": legislator, "留言內容": {"$exists": True, "$ne": ""}},
                {"留言內容": 1}
            )
            
            # 合併所有留言內容
            all_text = ""
            for comment in comments:
                content = comment.get("留言內容", "")
                if content:
                    all_text += content + " "
            
            if not all_text.strip():
                return []
            
            # 簡單的關鍵詞提取（實際應該使用jieba等分詞工具）
            # 這裡使用常見的政治關鍵詞作為示例
            keywords = {
                "罷免": 0, "立委": 0, "國民黨": 0, "民進黨": 0, "政治": 0,
                "選舉": 0, "政府": 0, "總統": 0, "議員": 0, "政策": 0,
                "改革": 0, "民主": 0, "自由": 0, "正義": 0, "公平": 0
            }
            
            # 計算關鍵詞頻率
            for keyword in keywords:
                count = all_text.count(keyword)
                if count > 0:
                    keywords[keyword] = count
            
            # 轉換為文字雲格式
            wordcloud_data = []
            for text, weight in keywords.items():
                if weight > 0:
                    wordcloud_data.append({
                        "text": text,
                        "weight": weight
                    })
            
            # 按權重排序
            wordcloud_data.sort(key=lambda x: x["weight"], reverse=True)
            
            # 限制數量（取前30個）
            return wordcloud_data[:30]
            
        except Exception as e:
            logger.error(f"❌ 生成簡單文字雲數據失敗: {e}")
            return []
    
    def _sync_to_atlas(self, legislators: List[str]):
        """同步到Atlas MongoDB - 修復版本"""
        if self.atlas_legislators_collection is None:
            logger.warning("⚠️ Atlas MongoDB未連接，跳過同步")
            return
        
        try:
            sync_count = 0
            for legislator in legislators:
                try:
                    # 獲取本地數據
                    local_data = self.local_legislators_collection.find_one({"name": legislator})
                    if not local_data:
                        logger.warning(f"⚠️ {legislator}: 本地數據不存在，跳過同步")
                        continue
                    
                    # 檢查Atlas中的數據
                    atlas_data = self.atlas_legislators_collection.find_one({"name": legislator})
                    
                    # 比較差異
                    if self._has_data_differences(local_data, atlas_data):
                        # 🔥 修復：構建完整的Atlas更新數據，確保欄位一致性
                        update_data = {
                            "$set": {
                                # 基本資訊
                                "name": local_data.get("name"),
                                "constituency": local_data.get("constituency"),
                                "party": local_data.get("party"),
                                "image_url": local_data.get("image_url"),
                                
                                # 罷免相關數據 - 🔥 修復：確保recall_data結構完整
                                "recall_data": local_data.get("recall_data", {}),
                                "status": local_data.get("status", "未知"),  # 最外層status欄位，直接使用本地的status
                                "data_source": local_data.get("data_source", "legislators_updater_sync"),  # 同步data_source
                                "recall_support": local_data.get("recall_support", 0),
                                "recall_oppose": local_data.get("recall_oppose", 0),
                                
                                # 分析數據
                                "emotion_analysis": local_data.get("emotion_analysis", {}),
                                "time_series_stats": local_data.get("time_series_stats", {}),
                                "wordcloud_data": local_data.get("wordcloud_data", []),
                                "total_stats": local_data.get("total_stats", {}),
                                
                                # 時間欄位 - 🔥 修復：統一時間欄位
                                "last_updated": local_data.get("last_updated"),
                                "updated_at": local_data.get("last_updated"),  # 保持Atlas原有欄位
                                "analysis_date": local_data.get("last_updated"),  # 保持Atlas原有欄位
                                
                            }
                        }
                        
                        # 🔥 修復：使用upsert=True確保數據完整性
                        result = self.atlas_legislators_collection.update_one(
                            {"name": legislator},
                            update_data,
                            upsert=True
                        )
                        
                        if result.modified_count > 0 or result.upserted_id:
                            sync_count += 1
                            logger.info(f"  ✅ {legislator}: Atlas同步成功")
                            logger.info(f"    - 更新欄位數: {len(update_data['$set'])}")
                            logger.info(f"    - 罷免狀態: {update_data['$set']['recall_data'].get('status', '未知')}")
                        else:
                            logger.warning(f"  ⚠️ {legislator}: Atlas無需更新")
                    else:
                        logger.info(f"  ✅ {legislator}: Atlas數據已是最新")
                        
                except Exception as e:
                    logger.error(f"❌ {legislator}: Atlas同步失敗: {e}")
                    import traceback
                    traceback.print_exc()
            
            logger.info(f"🎉 Atlas同步完成！成功同步 {sync_count}/{len(legislators)} 位立委")
            
        except Exception as e:
            logger.error(f"❌ Atlas同步失敗: {e}")
            import traceback
            traceback.print_exc()
    
    def _has_data_differences(self, local_data: Dict, atlas_data: Dict) -> bool:
        """檢查本地和Atlas數據是否有差異 - 修復版本"""
        if not atlas_data:
            logger.info("  🔍 Atlas數據不存在，需要同步")
            return True
        
        # 🔥 修復：檢查更多關鍵欄位，確保數據完整性
        key_fields = [
            "emotion_analysis", 
            "recall_support", 
            "recall_oppose", 
            "total_stats",
            "time_series_stats",
            "wordcloud_data",
            "recall_data",
            "status"
        ]
        
        for field in key_fields:
            local_value = local_data.get(field)
            atlas_value = atlas_data.get(field)
            if field == "status":
                if local_value != atlas_value:
                    logger.info(f"  �� 欄位 '{field}' 值不同: 本地={local_value}, Atlas={atlas_value}")
                    return True
                continue
            # 深度比較複雜對象
            if field in ["emotion_analysis", "total_stats", "time_series_stats", "recall_data"]:
                if not self._deep_compare_objects(local_value, atlas_value):
                    logger.info(f"  🔍 欄位 '{field}' 有差異")
                    return True
            elif field == "wordcloud_data":
                # 比較陣列長度和內容
                if len(local_value or []) != len(atlas_value or []):
                    logger.info(f"  🔍 欄位 '{field}' 長度不同: 本地={len(local_value or [])}, Atlas={len(atlas_value or [])}")
                    return True
            else:
                # 簡單值比較
                if local_value != atlas_value:
                    logger.info(f"  🔍 欄位 '{field}' 值不同: 本地={local_value}, Atlas={atlas_value}")
                    return True
        
        # 🔥 修復：檢查時間欄位差異，使用更寬鬆的閾值
        local_updated = local_data.get("last_updated")
        atlas_updated = atlas_data.get("last_updated") or atlas_data.get("updated_at")
        
        if local_updated and atlas_updated:
            try:
                if isinstance(local_updated, datetime) and isinstance(atlas_updated, datetime):
                    time_diff = abs((local_updated - atlas_updated).total_seconds())
                    if time_diff > 300:  # 5分鐘差異閾值
                        logger.info(f"  🔍 時間差異: 本地={local_updated}, Atlas={atlas_updated}, 差異={time_diff:.0f}秒")
                        return True
                elif isinstance(local_updated, str) and isinstance(atlas_updated, str):
                    # 處理字串格式的時間
                    try:
                        local_dt = datetime.fromisoformat(local_updated.replace('Z', '+00:00'))
                        atlas_dt = datetime.fromisoformat(atlas_updated.replace('Z', '+00:00'))
                        time_diff = abs((local_dt - atlas_dt).total_seconds())
                        if time_diff > 300:  # 5分鐘差異閾值
                            logger.info(f"  🔍 時間差異: 本地={local_updated}, Atlas={atlas_updated}, 差異={time_diff:.0f}秒")
                            return True
                    except Exception as e:
                        logger.warning(f"  ⚠️ 時間解析失敗: {e}")
            except Exception as e:
                logger.warning(f"  ⚠️ 時間比較失敗: {e}")
        
        logger.info("  ✅ 數據一致，無需同步")
        return False
    
    def _deep_compare_objects(self, obj1: Any, obj2: Any) -> bool:
        """深度比較兩個對象是否相等"""
        if obj1 is None and obj2 is None:
            return True
        if obj1 is None or obj2 is None:
            return False
        
        if isinstance(obj1, dict) and isinstance(obj2, dict):
            if set(obj1.keys()) != set(obj2.keys()):
                return False
            for key in obj1:
                if not self._deep_compare_objects(obj1[key], obj2[key]):
                    return False
            return True
        elif isinstance(obj1, list) and isinstance(obj2, list):
            if len(obj1) != len(obj2):
                return False
            for i, item in enumerate(obj1):
                if not self._deep_compare_objects(item, obj2[i]):
                    return False
            return True
        else:
            return obj1 == obj2
    
    def load_legislators(self) -> List[str]:
        """載入立委配置 - 返回完整的立委名稱列表"""
        try:
            # 優先從legislators集合獲取立委名稱，確保只更新現有的立委
            legislators = self.local_legislators_collection.distinct("name")
            if legislators:
                logger.info(f"✅ 從legislators集合載入 {len(legislators)} 位立委")
                return legislators
            
            # 如果legislators集合為空，從crawler_data獲取
            logger.warning("⚠️ legislators集合為空，從crawler_data獲取立委名稱")
            legislators = self.local_crawler_data_collection.distinct("name")
            if legislators:
                logger.info(f"✅ 從crawler_data載入 {len(legislators)} 位立委")
                return legislators
            
            # 最後使用預設列表
            default_legislators = [
                "丁學忠", "傅崐萁", "張智倫", "徐巧芯", "徐欣瑩", "林德福", "林思銘", 
                "林沛祥", "洪孟楷", "涂權吉", "游顥", "王鴻薇", "萬美玲", "羅明才", 
                "賴士葆", "邱若華", "馬文君", "魯明哲", "黃建賓", "牛煦庭", "葉元之",
                "高虹安", "謝衣鳳", "邱鎮軍", "鄭正鈐", "羅廷瑋", "羅智強", "楊瓊瓔",
                "江啟臣", "顏寬恒", "呂玉玲", "廖偉翔", "廖先翔", "李彥秀"
            ]
            logger.info(f"✅ 使用預設立委列表: {len(default_legislators)} 位")
            return default_legislators
            
        except Exception as e:
            logger.error(f"❌ 載入立委列表失敗: {e}")
            return []

    def _calculate_total_comments(self, period_stats: List[Dict], type_: str) -> int:
        """
        根據統計類型計算總留言數
        
        Args:
            period_stats: 統計點列表
            type_: 統計類型 (cumulative 或 daily)
            
        Returns:
            int: 總留言數
        """
        if not period_stats:
            return 0
        
        if type_ == "cumulative":
            # 累積模式：使用最後一個統計點的comment_count（包含所有歷史數據）
            last_point = period_stats[-1]
            return last_point.get("comment_count", 0)
        else:
            # 每日模式：將所有統計點的comment_count相加
            return sum(point.get("comment_count", 0) for point in period_stats)

# 導出函數
def update_legislators_collection(legislators: List[str] = None, base_dir: str = ".") -> bool:
    """更新legislators集合的統計數據"""
    updater = LegislatorsUpdater(base_dir)
    try:
        return updater.update_legislators_parallel(legislators)
    finally:
        updater.close()

def update_legislators_collection_parallel(legislators: List[str] = None, base_dir: str = ".", max_workers: int = 12) -> bool:
    """多執行緒更新legislators集合的統計數據"""
    updater = LegislatorsUpdater(base_dir)
    try:
        return updater.update_legislators_parallel(legislators, max_workers)
    finally:
        updater.close()
