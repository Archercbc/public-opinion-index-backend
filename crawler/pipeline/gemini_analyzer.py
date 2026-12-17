#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Gemini 情感分析模組
使用 Google Gemini API 進行用戶留言的情感分析
支持從MongoDB讀取need_reRun=true的記錄並分析
"""

import json
import os
import re
import time
import logging
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from itertools import cycle
import google.generativeai as genai
from typing import Dict, List, Any, Optional
import pymongo
from pymongo import MongoClient
from crawler.pipeline.json_utils import append_json_data, read_json_file
from datetime import datetime
from crawler.pipeline.rate_limiter import GeminiRateLimiter
try:
    from crawler.pipeline.paths import resolve_crawler_layout
except ImportError:
    from pipeline.paths import resolve_crawler_layout

# 設置日誌
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

class GeminiAnalyzer:
    """Gemini情感分析器"""
    
    def __init__(self, base_dir="."):
        self.base_dir, self.crawler_dir, _ = resolve_crawler_layout(base_dir)
        # 載入API keys - 支援多個 API keys 提高並行處理能力
        all_api_keys = self.load_api_keys()
        self.api_keys = all_api_keys if all_api_keys else []
        self.temp_dir = os.path.join(self.crawler_dir, "temp")
        self.final_data_dir = os.path.join(self.crawler_dir, "processed", "final_data")
        
        # MongoDB連接
        self.mongo_client = None
        self.db = None
        self.crawler_data_collection = None
        
        # 並行處理配置 - 多執行緒模式
        self.max_workers = 16  # 使用16個執行緒，大幅提高處理速度
        self.batch_size = 2000  # 增加批次大小，提高效率 
        
        # 進度統計 - 使用線程安全的計數器
        self.progress_lock = threading.Lock()
        self.total_processed = 0
        self.total_failed = 0
        
        # 立委數據隔離鎖 - 防止數據混淆
        self.legislator_locks = {}
        
        # 監視機制狀態
        self.quota_exceeded = False
        self.quota_exceeded_time = None
        self.quota_check_interval = 60  # 1分鐘檢查一次配額狀態
        self.consecutive_failures = 0  # 連續失敗次數
        self.max_consecutive_failures = 3  # 最大連續失敗次數
        self.monitoring_enabled = True  # 監視開關
        
        # 初始化限流器 - 針對付費用戶 v1 優化（大幅提升速度）
        self.rate_limiter = GeminiRateLimiter(
            requests_per_minute=5000,    # 每分鐘5000個請求 (付費用戶 v1 等級)
            requests_per_hour=100000,   # 每小時100000個請求
            requests_per_day=2000000    # 每天2000000個請求
        )
        
        # 確保目錄存在
        os.makedirs(self.temp_dir, exist_ok=True)
        os.makedirs(self.final_data_dir, exist_ok=True)
        
        # 初始化MongoDB連接
        self.init_mongodb()
        
        logger.info(f"🧠 Gemini 2.5 Flash-Lite 多執行緒分析器初始化完成 (執行緒數: {self.max_workers})")
        logger.info(f"  - 載入 {len(self.api_keys)} 個API keys (多執行緒模式)")
        logger.info(f"  - 最大並行數: {self.max_workers}")
        logger.info(f"  - 批次大小: {self.batch_size}")
        logger.info(f"  - 數據隔離: 啟用")
        logger.info(f"  - 限流設置: {self.rate_limiter.requests_per_minute}/分鐘")
        logger.info(f"  - 動態監視機制: 啟用 (連續失敗{self.max_consecutive_failures}次後自動跳過分析)")
        logger.info(f"  - 臨時目錄: {self.temp_dir}")
        logger.info(f"  - 最終數據目錄: {self.final_data_dir}")
    
    def get_legislator_lock(self, legislator: str) -> threading.Lock:
        """獲取立委專用的鎖，確保數據隔離"""
        if legislator not in self.legislator_locks:
            with self.progress_lock:
                if legislator not in self.legislator_locks:
                    self.legislator_locks[legislator] = threading.Lock()
        return self.legislator_locks[legislator]
    
    def init_mongodb(self):
        """初始化MongoDB連接 - 強制使用本地MongoDB"""
        try:
            # 強制使用本地MongoDB，不使用Atlas
            mongo_uri = 'mongodb://localhost:27017/'
            db_name = 'legislator_recall'
            
            logger.info(f"🔗 Gemini分析器連接本地MongoDB: {mongo_uri}")
            
            self.mongo_client = MongoClient(mongo_uri)
            self.db = self.mongo_client[db_name]
            self.crawler_data_collection = self.db['crawler_data']
            
            logger.info(f"✅ MongoDB連接成功: {db_name}")
            
        except Exception as e:
            logger.error(f"❌ MongoDB連接失敗: {e}")
            self.mongo_client = None
    
    def load_api_keys(self, path=None) -> List[str]:
        """加載API keys，支持多個路徑"""
        if path is None:
            # 嘗試多個可能的路徑
            possible_paths = [
                'api.json',  # 當前目錄
                '../api.json',  # 上一級目錄
                '../../api.json',  # 上兩級目錄
                os.path.join(os.path.dirname(__file__), '../api.json'),  # 相對於當前文件的上級目錄
                os.path.join(os.path.dirname(os.path.dirname(__file__)), 'api.json'),  # backend/api.json
            ]
            
            for test_path in possible_paths:
                if os.path.exists(test_path):
                    path = test_path
                    break
            
            if path is None:
                logger.error(f"❌ 無法找到 api.json 文件")
                return []
        
        try:
            with open(path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                api_keys = data.get('api_keys', [])
                logger.info(f"✅ 成功加載 {len(api_keys)} 個API keys from {os.path.abspath(path)}")
                return api_keys
        except Exception as e:
            logger.error(f"❌ 加載API keys失敗: {e}")
            return []
    
    def get_next_api_key(self, batch_idx: int, record_idx: int) -> str:
        """智能分配 API Key，避免連續使用同一個"""
        # 使用批次索引和記錄索引來分配
        key_index = (batch_idx * 100 + record_idx) % len(self.api_keys)
        return self.api_keys[key_index]
    
    def build_prompt(self, combined_content: str, user_name: str, target: str, 
                     positive_party: str, negative_party: str, mode: str = "legislators") -> str:
        """構建Gemini分析提示詞"""
        if mode == "events":
            return f"""
你是一位專業的語意理解與輿情分析員，任務是根據該{target}對於此議題、事件的語意、情緒與立場與看法，判斷其對於「{target}事件的情緒與立場判斷」，並回傳格式正確的 JSON 結果。
支持{target}是正面(POSITIVE)
反對{target}是負面(NEGATIVE)

【分析任務】
請根據下列使用者的所有留言內容，判斷：
1. 該使用者的每一則留言，判斷整體立場（Label）：
   - 是否支持{target}（POSITIVE）？
   - 或是反對{target}（NEGATIVE）？

2. 該使用者留言情緒（Emotion）：從以下八種中選擇最接近的情緒。判斷原則：假如用戶偏向支持{target}則情緒請往正面情緒為優先，反之用戶反對{target}情緒則是負面情緒為優先。
3. 最後說明評判的原因

【立場分類規則】
- POSITIVE：留言表達支持{target}，或正面評價相關政策、措施。
- NEGATIVE：留言反對{target}，或負面評價相關政策、措施。
- 若留言內容模糊或無法判斷，請以語氣傾向與上下文意圖推論最可能立場。

【強化判讀重點】
- 若出現嘲諷、反話、雙關語、鄉民語氣，需判斷是否為反語，並根據語境還原真實立場。
- 留言若批評{target}相關內容傾向 NEGATIVE，支持{target}相關內容傾向 POSITIVE。
- 若內容太模糊，可根據語氣合理推測立場，但不強行猜測。

【情緒分類規則】
請從以下八種英文小寫情緒中選擇最符合者：
- anger: 氣、火大、無恥、去死、惱怒、抓狂、氣死人
- disgust: 噁、垃圾、爛、快吐、髒、惡心、臭
- fear: 怕、恐、好可怕、擔憂、不安、害怕
- surprise: 竟然、傻眼、沒想到、驚呆、嚇到、不可思議
- joy: 太好了、爽翻、開心、歡呼、開心到不行
- trust: 支持、相信、挺你、信任、為你加油
- anticipation: 期待、快點、拭目以待、等著瞧、有感覺
- sadness: 可憐、難過、失望、痛心、心碎、悲傷

【輸出格式】
請務必以以下 JSON Schema 格式回傳，不要包含任何其他文字：
{{
  "Label": "POSITIVE" | "NEGATIVE",
  "Emotion": "joy" | "trust" | "anticipation" | "sadness" | "surprise" | "disgust" | "fear" | "anger"
}}

【使用者留言內容】
使用者：{user_name}
留言內容：{combined_content}

請分析並回傳 JSON 結果：
        """
        elif mode == "politician":
            return f"""
你是一位專業的語意理解與輿情分析員，任務是根據政治留言的語意、情緒與立場，判斷其對於「政治人物{target}的情緒與立場判斷」，並回傳格式正確的 JSON 結果。
支持{target}是正面(POSITIVE)
反對{target}是負面(NEGATIVE)

【分析任務】
請根據下列使用者的所有留言內容，判斷：
1. 該使用者的每一則留言，判斷整體立場（Label）：
   - 是否支持{target}（POSITIVE）？
   - 或是反對{target}（NEGATIVE）？

2. 該使用者留言情緒（Emotion）：從以下八種中選擇最接近的情緒。判斷原則：假如用戶偏向支持{target}則情緒請往正面情緒為優先，反之用戶反對{target}情緒則是負面情緒為優先。
3. 最後說明評判的原因

【立場分類規則】
- POSITIVE：留言表達支持{target}，或正面評價{target}的政策、言論、行為。
- NEGATIVE：留言反對{target}，或負面評價{target}的政策、言論、行為。
- 若留言內容模糊或無法判斷，請以語氣傾向與上下文意圖推論最可能立場。

【強化判讀重點】
- 若出現嘲諷、反話、雙關語、鄉民語氣，需判斷是否為反語，並根據語境還原真實立場。
- 留言若批評{target}相關內容傾向 NEGATIVE，支持{target}相關內容傾向 POSITIVE。
- 若內容太模糊，可根據語氣合理推測立場，但不強行猜測。
- 忽略新聞網站來源文字

【情緒分類規則】
請從以下八種英文小寫情緒中選擇最符合者：
- anger: 氣、火大、無恥、去死、惱怒、抓狂、氣死人
- disgust: 噁、垃圾、爛、快吐、髒、惡心、臭
- fear: 怕、恐、好可怕、擔憂、不安、害怕
- surprise: 竟然、傻眼、沒想到、驚呆、嚇到、不可思議
- joy: 太好了、爽翻、開心、歡呼、開心到不行
- trust: 支持、相信、挺你、信任、為你加油
- anticipation: 期待、快點、拭目以待、等著瞧、有感覺
- sadness: 可憐、難過、失望、痛心、心碎、悲傷

【輸出格式】
請務必以以下 JSON Schema 格式回傳，不要包含任何其他文字：
{{
  "Label": "POSITIVE" | "NEGATIVE",
  "Emotion": "joy" | "trust" | "anticipation" | "sadness" | "surprise" | "disgust" | "fear" | "anger"
}}

【使用者留言內容】
使用者：{user_name}
留言內容：{combined_content}

請分析並回傳 JSON 結果：
        """
        else:  # legislators mode
            return f"""
你是一位專業的語意理解與輿情分析員，任務是根據政治留言的語意、情緒與立場，判斷其對於「立法委員{target}罷免案的情緒與立場判斷」，並回傳格式正確的 JSON 結果。
支持罷免{target}是負面(NEGATIVE)
反對罷免{target}是正面(POSITIVE)

【分析任務】
請根據下列使用者的所有留言內容，判斷：
1. 該使用者的每一則留言，判斷整體立場（Label）：
   - 是否支持罷免{target}（{positive_party}立委）NEGATIVE？
   - 或是反對罷免（即支持{target}或批評{negative_party}）POSITIVE？

2. 該使用者留言情緒（Emotion）：從以下八種中選擇最接近的情緒。判斷原則：假如用戶偏向支持罷免則情緒請往負面情緒為優先，反之用戶反對罷免情緒則是正面情緒為優先。
3. 最後說明評判的原因

【立場分類規則】
- NEGATIVE：留言表達支持罷免{target}，或批評{positive_party}、{target}本人，支持{negative_party}或其立場。
- POSITIVE：留言反對罷免{target}，或批評{negative_party}、支持{positive_party}、或{target}本人。
- 若留言內容模糊或無法判斷，請以語氣傾向與上下文意圖推論最可能立場。
- 反對或批評{negative_party}為POSITIVE
- 國民黨是藍營，民進黨是綠營，依據立委所屬政黨判斷是否支持罷免
- 如果政黨為國民黨那批評民進黨、賴清德總統、相關民進黨議員為POSITIVE，反之亦然
- 如果政黨為民進黨那批評國民黨、陳水扁、馬英九、相關民進黨議員為POSITIVE，反之亦然

【強化判讀重點】
- 若出現嘲諷、反話、雙關語、鄉民語氣，需判斷是否為反語，並根據語境還原真實立場。
- 留言若批評對象是"{negative_party}"、"總統"、"綠營"傾向 POSITIVE，批評"{positive_party}"、"{target}"、"藍營"傾向 NEGATIVE。
- 若內容太模糊，可根據語氣合理推測立場，但不強行猜測。
- 強調{positive_party}與共產黨合作的為負面
- 如果有表達對政治人物的反感，則根據反感的陣營，判別是否支持罷免
- 忽略新聞網站來源文字

【情緒分類規則】
請從以下八種英文小寫情緒中選擇最符合者：
- anger: 氣、火大、無恥、去死、惱怒、抓狂、氣死人
- disgust: 噁、垃圾、爛、快吐、髒、惡心、臭
- fear: 怕、恐、好可怕、擔憂、不安、害怕
- surprise: 竟然、傻眼、沒想到、驚呆、嚇到、不可思議
- joy: 太好了、爽翻、開心、歡呼、開心到不行
- trust: 支持、相信、挺你、信任、為你加油
- anticipation: 期待、快點、拭目以待、等著瞧、有感覺
- sadness: 可憐、難過、失望、痛心、心碎、悲傷

請務必以以下 JSON Schema 格式回傳，不要包含任何其他文字：
{{
  "Label": "POSITIVE" | "NEGATIVE",
  "Emotion": "joy" | "trust" | "anticipation" | "sadness" | "surprise" | "disgust" | "fear" | "anger"
}}

整合留言內容：{combined_content}
"""
    
    def analyze_user_comments(self, model, user_name: str, combined_content: str, 
                             target: str, positive_party: str, negative_party: str,
                             output_path: str, log_path: str, max_retries: int = 2, mode: str = "legislators",
                             platform_hint: Optional[str] = None) -> Dict[str, Any]:
        """分析單一使用者的留言內容

        platform_hint: 呼叫端從留言資料取得的平台名稱；沒有時改從留言內容解析
        """
        prompt = self.build_prompt(combined_content, user_name, target, positive_party, negative_party, mode)
        
        safety_settings = [
            {
                "category": "HARM_CATEGORY_HATE_SPEECH",
                "threshold": "BLOCK_NONE"
            },
            {
                "category": "HARM_CATEGORY_SEXUALLY_EXPLICIT",
                "threshold": "BLOCK_NONE"
            },
            {
                "category": "HARM_CATEGORY_DANGEROUS_CONTENT",
                "threshold": "BLOCK_NONE"
            },
            {
                "category": "HARM_CATEGORY_HARASSMENT",
                "threshold": "BLOCK_NONE"
            }
        ]

        # 從MongoDB記錄中獲取平台信息（由呼叫端傳入）
        platform = platform_hint or 'unknown'
        if not platform or platform == 'unknown':
            # 如果MongoDB中沒有平台信息，嘗試從留言內容中提取
            platform_match = re.search(r'平台：([^\n]+)', combined_content)
            if platform_match:
                platform = platform_match.group(1).strip()
                # 標準化平台名稱
                if platform.lower() in ['youtube', 'yt']:
                    platform = 'youtube'
                elif platform.lower() in ['ptt']:
                    platform = 'ptt'
                elif platform.lower() in ['threads', 'thread']:
                    platform = 'threads'
                elif platform.lower() in ['facebook', 'fb']:
                    platform = 'facebook'
            else:
                platform = 'unknown'

        for attempt in range(max_retries):
            try:
                # 使用限流器控制API請求
                def make_gemini_request():
                    return model.generate_content(
                        prompt,
                        safety_settings=safety_settings
                    )
                
                response = self.rate_limiter.make_request(make_gemini_request)
                
                # 檢查回應是否為空
                if response is None:
                    raise ValueError("Response is None")
                
                if not hasattr(response, 'text') or not response.text:
                    raise ValueError("Response has no text content")
                    
                text = response.text.strip()
                if not text:
                    raise ValueError("Empty response text")
                
                # 嚴格檢查Label/Emotion格式
                label = re.search(r'"sentiment_label"\s*:\s*"(POSITIVE|NEGATIVE)"', text)
                emotion = re.search(r'"emotion"\s*:\s*"(joy|trust|anticipation|sadness|surprise|disgust|fear|anger)"', text)
                
                result = {
                    "使用者": user_name,
                    "情感標籤": label.group(1) if label else "Unknown",
                    "情緒": emotion.group(1) if emotion else "Unknown",
                    "整合留言內容": combined_content,
                    "平台": platform
                }
                
                # 保存結果到JSON檔案
                if os.path.exists(output_path):
                    with open(output_path, 'r', encoding='utf-8') as f:
                        data = json.load(f)
                else:
                    data = []
                
                data.append(result)
                # 使用安全的文件操作
                append_json_data(output_path, [result], unique_key='user_name')
                
                # 保存詳細記錄到TXT檔案
                with open(log_path, 'a', encoding='utf-8') as f:
                    f.write(f"=== {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n")
                    f.write(f"使用者: {user_name}\n平台: {platform}\n整合留言: {combined_content}\nResponse: {text}\n\n")
                
                return result
                
            except Exception as e:
                logger.warning(f"Retry {attempt+1}: {e}")
                if attempt < max_retries - 1:
                    time.sleep(1)  # 減少延遲，提高處理速度
        
        # 標記失敗用戶
        fail_result = {
            "使用者": user_name,
            "情感標籤": "Failed",
            "情緒": "Failed",
            "整合留言內容": combined_content,
            "平台": platform
        }
        
        if os.path.exists(output_path):
            with open(output_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
        else:
            data = []
        
        data.append(fail_result)
        # 使用安全的文件操作
        append_json_data(output_path, [fail_result], unique_key='user_name')
        
        return fail_result
    
    def run_batch(self, batch_index: int, batch_data: Dict[str, Any], api_key: str, 
                  target: str, positive_party: str, negative_party: str, mode: str = "legislators") -> None:
        """處理一個批次的用戶數據"""
        safe_name = target.replace(" ", "_")
        temp_dir = os.path.join(self.temp_dir, safe_name)
        os.makedirs(temp_dir, exist_ok=True)

        output_path = os.path.join(temp_dir, f'batch_{batch_index}.json')
        log_path = os.path.join(temp_dir, f'log_{batch_index}.txt')

        # 配置Gemini 2.5 Flash-Lite API
        genai.configure(api_key=api_key)
        model = genai.GenerativeModel('gemini-2.5-flash-lite')
        logger.info(f"[{target}][Batch {batch_index}] 開始處理，共 {len(batch_data)} 位使用者")

        # 🚀 多執行緒處理批次內的所有用戶
        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            futures = []
            for user_name, user_info in batch_data.items():
                # 準備用戶數據
                comments = user_info.get('comments', [])
                combined_content = ""
                for comment in comments:
                    title = comment.get('標題', '')
                    content = comment.get('留言內容', '')
                    if title:
                        combined_content += f"標題: {title}\n"
                    if content:
                        combined_content += f"內容: {content}\n"
                    combined_content += "---\n"
                
                if combined_content.strip():
                    # 取第一則有平台欄位的留言作為該使用者的平台
                    platform_hint = next((c.get('platform') for c in comments if c.get('platform')), None)
                    future = executor.submit(
                        self.analyze_user_comments,
                        model, user_name, combined_content, target, 
                        positive_party, negative_party, output_path, log_path, 2, mode,
                        platform_hint
                    )
                    futures.append((user_name, future))
            
            # 等待所有用戶處理完成
            for user_name, future in futures:
                try:
                    result = future.result()
                    logger.info(f"[{target}][Batch {batch_index}] ✅ {user_name} 處理完成")
                except Exception as e:
                    logger.error(f"[{target}][Batch {batch_index}] ❌ {user_name} 處理失敗: {e}")
    
    def split_user_batches(self, user_data: Dict[str, Any], size: int) -> List[Dict[str, Any]]:
        """將使用者資料分批"""
        users = list(user_data.items())
        batches = []
        for i in range(0, len(users), size):
            batch_dict = dict(users[i:i + size])
            batches.append(batch_dict)
        return batches
    
    def analyze_legislator_emotions(self, legislator_name: str, user_data: Dict[str, Any], 
                                  positive_party: str = "國民黨", negative_party: str = "民進黨",
                                  batch_size: int = 1000) -> bool:
        """
        分析特定立委的情感資料
        
        Args:
            legislator_name: 立委姓名
            user_data: 用戶數據
            positive_party: 正面政黨
            negative_party: 負面政黨
            batch_size: 批次大小
            
        Returns:
            bool: 分析是否成功
        """
        try:
            logger.info(f"🧠 開始分析 {legislator_name} 的情感資料...")
            logger.info(f"📊 總用戶數: {len(user_data)}")
            
            if not user_data:
                logger.warning(f"⚠️ {legislator_name} 沒有用戶數據需要分析")
                return False
            
            # 將用戶分批
            batches = self.split_user_batches(user_data, batch_size)
            logger.info(f"📦 分為 {len(batches)} 個批次")
            
            # 多執行緒處理所有批次
            api_key = self.api_keys[0] if self.api_keys else None  # 使用第一個 API key
            
            with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
                futures = []
                for batch_index, batch_data in enumerate(batches):
                    future = executor.submit(
                        self.run_batch,
                        batch_index,
                        batch_data,
                        api_key,
                        legislator_name,
                        positive_party,
                        negative_party
                    )
                    futures.append(future)
                
                # 等待所有批次完成
                for future in futures:
                    try:
                        future.result()
                    except Exception as e:
                        logger.error(f"❌ 批次處理失敗: {e}")
            
            logger.info(f"✅ {legislator_name} 情感分析完成！")
            return True
            
        except Exception as e:
            logger.error(f"❌ {legislator_name} 情感分析失敗: {e}")
            return False
    
    def merge_temp_results(self, target: str) -> bool:
        """合併temp目錄中的分析結果到final_data"""
        try:
            safe_name = target.replace(" ", "_")
            temp_dir = os.path.join(self.temp_dir, safe_name)
            output_file = os.path.join(self.final_data_dir, f'{target}_使用者分析.json')
            log_output = os.path.join(self.final_data_dir, f'{target}_使用者分析_log.txt')
            
            # 檢查temp目錄是否存在
            if not os.path.exists(temp_dir):
                logger.warning(f"⚠️ temp目錄不存在: {temp_dir}")
                return False
            
            all_results = []
            with open(log_output, 'w', encoding='utf-8') as log_out:
                for fname in sorted(os.listdir(temp_dir)):
                    path = os.path.join(temp_dir, fname)
                    if fname.endswith(".json"):
                        try:
                            with open(path, 'r', encoding='utf-8') as f:
                                batch_data = json.load(f)
                                all_results.extend(batch_data)
                                logger.info(f"📄 讀取 {fname}: {len(batch_data)} 筆資料")
                        except Exception as e:
                            logger.error(f"❌ 讀取 {fname} 失敗: {e}")
                    elif fname.endswith(".txt"):
                        try:
                            with open(path, 'r', encoding='utf-8') as log_in:
                                log_out.write(f"\n=== {fname} ===\n")
                                log_out.write(log_in.read())
                        except Exception as e:
                            logger.error(f"❌ 讀取日誌 {fname} 失敗: {e}")

            # 保存合併結果
            if all_results:
                # 使用安全的文件操作
                append_json_data(output_file, all_results, unique_key='user_name')
                logger.info(f"✅ 合併完成：{output_file}（共 {len(all_results)} 位使用者）")
                
                # 统计平台分布
                platform_stats = {}
                for result in all_results:
                    platform = result.get('平台', 'unknown')
                    platform_stats[platform] = platform_stats.get(platform, 0) + 1
                
                logger.info("📊 平台分布统计：")
                for platform, count in platform_stats.items():
                    logger.info(f"  {platform}: {count} 位使用者")
                
                return True
            else:
                logger.warning(f"⚠️ 沒有找到任何分析結果: {temp_dir}")
                return False
                
        except Exception as e:
            logger.error(f"❌ 合併結果失敗: {e}")
            return False

    def get_need_rerun_records(self, targets: List[str] = None, target_type: str = "legislator") -> List[Dict]:
        """
        從MongoDB獲取需要分析的記錄：
        1. need_reRun=true 的記錄
        2. 情感標籤為空的記錄
        3. 情緒為空的記錄
        
        Args:
            targets: 要分析的目標列表（立委或事件），如果為None則分析所有目標
            target_type: 目標類型，"legislator"、"politician" 或 "event"
            
        Returns:
            List[Dict]: 需要重新分析的記錄列表
        """
        if not self.mongo_client:
            logger.error("❌ MongoDB未連接，無法獲取記錄")
            return []
        
        try:
            # 構建查詢條件：獲取需要情感分析的記錄
            # 優先處理情感標籤和情緒為空的記錄，不管 need_reRun 狀態
            query = {
                "$or": [
                    {"情感標籤": {"$exists": False}},
                    {"情感標籤": None},
                    {"情感標籤": "未分析"},
                    {"情感標籤": "null"},
                    {"情感標籤": ""},
                    {"情緒": {"$exists": False}},
                    {"情緒": None},
                    {"情緒": ""},
                    {"情緒": "null"}
                ]
            }
            
            # 先獲取所有需要分析的記錄，不限制 target
            all_records = list(self.crawler_data_collection.find(query))
            
            # 然後按 target_type 和 targets 過濾
            if target_type:
                all_records = [r for r in all_records if r.get('target_type') == target_type]
            
            if targets:
                all_records = [r for r in all_records if r.get('target') in targets]
            
            records = all_records
            
            # 統計各類需要分析的記錄數量
            need_rerun_count = len(list(self.crawler_data_collection.find({"need_reRun": True, "target": {"$in": targets} if targets else {}})))
            missing_sentiment_count = len(list(self.crawler_data_collection.find({
                "$or": [
                    {"情感標籤": {"$exists": False}},
                    {"情感標籤": None},
                    {"情感標籤": "未分析"},
                    {"情感標籤": "null"}
                ],
                "target": {"$in": targets} if targets else {}
            })))
            missing_emotion_count = len(list(self.crawler_data_collection.find({
                "$or": [
                    {"情緒": {"$exists": False}},
                    {"情緒": None},
                    {"情緒": ""},
                    {"情緒": "null"}
                ],
                "target": {"$in": targets} if targets else {}
            })))
            
            # 為沒有 target_type 字段的記錄添加預設值
            for record in records:
                if 'target_type' not in record:
                    record['target_type'] = 'legislator'  # 預設為 legislator
                    logger.debug(f"  🔧 為記錄 {record.get('_id')} 添加預設 target_type: legislator")
            
            logger.info(f"📊 從MongoDB獲取到需要分析的記錄:")
            logger.info(f"  - need_reRun=true: {need_rerun_count} 條")
            logger.info(f"  - 情感標籤為空: {missing_sentiment_count} 條")
            logger.info(f"  - 情緒為空: {missing_emotion_count} 條")
            logger.info(f"  - 總計: {len(records)} 條")
            
            return records
            
        except Exception as e:
            logger.error(f"❌ 獲取MongoDB記錄失敗: {e}")
            return []
    
    def _get_and_lock_records_for_analysis(self, targets: List[str] = None, target_type: str = "legislator") -> List[Dict]:
        """
        🔒 原子操作：獲取並鎖定需要分析的記錄，避免多個批次重複分析
        
        Args:
            targets: 要分析的目標列表
            target_type: 目標類型
            
        Returns:
            List[Dict]: 已鎖定的記錄列表
        """
        if not self.mongo_client:
            logger.error("❌ MongoDB未連接")
            return []
        
        try:
            # 簡化查詢：只查詢情感標籤或情緒為空的記錄
            query = {
                "$or": [
                    {"情感標籤": {"$exists": False}},
                    {"情感標籤": None},
                    {"情感標籤": "未分析"},
                    {"情感標籤": "null"},
                    {"情感標籤": ""},
                    {"情緒": {"$exists": False}},
                    {"情緒": None},
                    {"情緒": ""},
                    {"情緒": "null"}
                ]
            }
            
            # 先獲取所有需要分析的記錄，不限制 target
            all_records = list(self.crawler_data_collection.find(query))
            logger.info(f"🔍 查詢到 {len(all_records)} 條需要分析的記錄")
            
            # 在 Python 中過濾掉已被鎖定的記錄（只保留沒有 analyzing_by 或 analyzing_by 為空的記錄）
            # 同時檢查鎖定是否過期（超過1小時的鎖定視為過期）
            before_lock_filter = len(all_records)
            from datetime import datetime, timedelta
            
            valid_records = []
            expired_locks = []
            
            for r in all_records:
                analyzing_by = r.get('analyzing_by')
                analyzing_started = r.get('analyzing_started')
                
                # 沒有鎖定標記，直接保留
                if not analyzing_by:
                    valid_records.append(r)
                    continue
                
                # 有鎖定標記，檢查是否過期
                if analyzing_started and isinstance(analyzing_started, datetime):
                    lock_duration = datetime.utcnow() - analyzing_started
                    if lock_duration > timedelta(hours=96):
                        # 鎖定過期，清除鎖定狀態並保留記錄
                        expired_locks.append(r['_id'])
                        valid_records.append(r)
                    # 鎖定未過期，跳過此記錄
                else:
                    # 沒有鎖定時間，視為過期鎖定
                    expired_locks.append(r['_id'])
                    valid_records.append(r)
            
            # 清除過期鎖定
            if expired_locks:
                self.crawler_data_collection.update_many(
                    {"_id": {"$in": expired_locks}},
                    {
                        "$unset": {
                            "analyzing_by": "",
                            "analyzing_started": ""
                        }
                    }
                )
                logger.info(f"🔓 清除 {len(expired_locks)} 條過期鎖定記錄")
            
            all_records = valid_records
            after_lock_filter = len(all_records)
            logger.info(f"🔒 過濾被鎖定記錄: {before_lock_filter} -> {after_lock_filter}")
            
            # 然後按 target_type 和 targets 過濾
            if target_type:
                before_type_filter = len(all_records)
                all_records = [r for r in all_records if r.get('target_type') == target_type]
                after_type_filter = len(all_records)
                logger.info(f"📁 過濾 {target_type} 類型: {before_type_filter} -> {after_type_filter}")
            
            if targets:
                before_target_filter = len(all_records)
                all_records = [r for r in all_records if r.get('target') in targets]
                after_target_filter = len(all_records)
                logger.info(f"🎯 過濾指定目標: {before_target_filter} -> {after_target_filter}")
            
            records = all_records
            
            # 🔒 原子操作：批量標記為分析中
            if records:
                import time
                import os
                batch_id = f"{int(time.time())}_{os.getpid()}_{target_type}"
                
                record_ids = [record["_id"] for record in records]
                self.crawler_data_collection.update_many(
                    {"_id": {"$in": record_ids}},
                    {
                        "$set": {
                            "analyzing_by": batch_id,
                            "analyzing_started": datetime.utcnow()
                        }
                    }
                )
                
                logger.info(f"🔒 批次 {batch_id} 鎖定了 {len(records)} 條記錄進行分析")
            else:
                logger.info(f"🔒 沒有需要分析的記錄")
            
            return records
            
        except Exception as e:
            logger.error(f"❌ 原子鎖定記錄失敗: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return []
    
    def analyze_mongodb_records(self, targets: List[str] = None, target_type: str = "legislator", batch_size: int = 50) -> bool:
        """
        分析MongoDB中需要重新分析的記錄：
        1. need_reRun=true 的記錄
        2. 情感標籤為空的記錄
        3. 情緒為空的記錄
        
        Args:
            targets: 要分析的目標列表（立委或事件）
            target_type: 目標類型，"legislator"、"politician" 或 "event"
            batch_size: 批次大小
            
        Returns:
            bool: 分析是否成功
        """
        if not self.mongo_client:
            logger.error("❌ MongoDB未連接，無法分析")
            return False
        
        try:
            # 🔒 使用原子操作獲取並鎖定需要分析的記錄
            records = self._get_and_lock_records_for_analysis(targets, target_type)
            
            if not records:
                logger.info("✅ 沒有需要重新分析的記錄")
                return True
            
            logger.info(f"🚀 開始分析 {len(records)} 條MongoDB記錄...")
            
            # 過濾有效記錄並檢查是否需要分析
            valid_records = []
            invalid_records = []
            already_analyzed_records = []
            
            for record in records:
                target = record.get('target', '')  # 使用 target 欄位
                user_name = record.get('user_name', '')
                content = record.get('留言內容', '')
                
                # 檢查記錄是否有效
                if (target and target != 'unknown' and 
                    user_name and content and 
                    target.strip() and user_name.strip() and content.strip()):
                    
                    # 檢查是否已經有情感和情緒標籤
                    sentiment = record.get('情感標籤', '')
                    emotion = record.get('情緒', '')
                    
                    # 如果已經有情感和情緒標籤，則不需要重新分析
                    if (sentiment and sentiment.strip() and sentiment not in ['null', ''] and
                        emotion and emotion.strip() and emotion not in ['null', '']):
                        already_analyzed_records.append(record)
                        # 將 need_reRun 設為 False
                        try:
                            self.crawler_data_collection.update_one(
                                {"_id": record["_id"]},
                                {"$set": {"need_reRun": False}}
                            )
                        except Exception as e:
                            logger.warning(f"⚠️ 更新 need_reRun 失敗: {e}")
                    else:
                        valid_records.append(record)
                else:
                    invalid_records.append(record)
            
            logger.info(f"📊 記錄過濾結果:")
            logger.info(f"  - 需要分析記錄: {len(valid_records)}")
            logger.info(f"  - 已分析記錄: {len(already_analyzed_records)} (已設 need_reRun=False)")
            logger.info(f"  - 無效記錄: {len(invalid_records)}")
            
            if not valid_records:
                logger.warning("⚠️ 沒有有效的記錄需要分析")
                return False
            
            # 按目標和類型分組
            records_by_target = {}
            for record in valid_records:
                target = record.get('target', 'unknown')  # 使用 target 欄位
                target_type = record.get('target_type', 'legislator')  # 獲取目標類型
                
                if target not in records_by_target:
                    records_by_target[target] = {
                        'records': [],
                        'target_type': target_type
                    }
                records_by_target[target]['records'].append(record)
            
            # 逐個目標處理
            success_count = 0
            for target, target_data in records_by_target.items():
                try:
                    target_type = target_data['target_type']
                    target_records = target_data['records']
                    
                    
                    # 根據 target_type 選擇分析模式
                    if target_type == 'event':
                        # 事件分析
                        if self.analyze_event_records_parallel_safe(target, target_records):
                            success_count += 1
                            logger.info(f"✅ 事件 {target} 分析完成")
                        else:
                            logger.error(f"❌ 事件 {target} 分析失敗")
                    elif target_type == 'politician':
                        # 政治人物分析
                        if self.analyze_politician_records_parallel_safe(target, target_records):
                            success_count += 1
                            logger.info(f"✅ 政治人物 {target} 分析完成")
                        else:
                            logger.error(f"❌ 政治人物 {target} 分析失敗")
                    else:
                        # 立委分析（預設）
                        if self.analyze_legislator_records_parallel_safe(target, target_records):
                            success_count += 1
                            logger.info(f"✅ 立委 {target} 分析完成")
                        else:
                            logger.error(f"❌ 立委 {target} 分析失敗")
                        
                except Exception as e:
                    logger.error(f"❌ 分析目標 {target} 失敗: {e}")
                    continue
            
            logger.info(f"🎉 MongoDB記錄分析完成！成功處理 {success_count}/{len(records_by_target)} 個目標")
            
            # 如果有無效記錄，建議清理
            if invalid_records:
                logger.warning(f"⚠️ 發現 {len(invalid_records)} 條無效記錄，建議清理或修正")
            
            return success_count > 0
            
        except Exception as e:
            logger.error(f"❌ MongoDB記錄分析失敗: {e}")
            return False
    
    def analyze_legislator_records_parallel_safe(self, legislator: str, records: List[Dict]) -> bool:
        """
        安全並行分析指定立委的記錄 - 確保數據隔離
        
        Args:
            legislator: 立委姓名
            records: 該立委的記錄列表
            
        Returns:
            bool: 分析是否成功
        """
        try:
            logger.info(f"  🔒 開始安全並行分析立委 {legislator} 的 {len(records)} 條記錄...")
            
            # 獲取立委的政黨信息
            party_info = self.get_legislator_party_info(legislator)
            
            # 計算批次數
            total_batches = (len(records) + self.batch_size - 1) // self.batch_size
            
            logger.info(f"  📊 安全並行處理配置:")
            logger.info(f"    - 立委姓名: {legislator}")
            logger.info(f"    - 總記錄數: {len(records)}")
            logger.info(f"    - 批次大小: {self.batch_size}")
            logger.info(f"    - 總批次數: {total_batches}")
            logger.info(f"    - 並行數: {self.max_workers}")
            logger.info(f"    - 數據隔離: 啟用")
            
            # 將記錄分批 - 確保每個批次都包含立委信息
            batches = []
            for i in range(0, len(records), self.batch_size):
                batch = records[i:i + self.batch_size]
                # 為每個批次添加立委信息，防止混淆
                batch_with_legislator = {
                    'legislator': legislator,
                    'batch_index': len(batches) + 1,
                    'total_batches': total_batches,
                    'records': batch
                }
                batches.append(batch_with_legislator)
            
            # 使用線程池進行並行處理
            user_analysis = {}
            batch_processed = 0
            batch_failed = 0
            
            with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
                # 提交所有批次任務
                future_to_batch = {}
                for batch_idx, batch_info in enumerate(batches):
                    future = executor.submit(
                        self._process_batch_safe, 
                        batch_info,
                        party_info
                    )
                    future_to_batch[future] = batch_idx
                
                # 收集結果
                for future in as_completed(future_to_batch):
                    batch_idx = future_to_batch[future]
                    try:
                        batch_result = future.result()
                        if batch_result:
                            # 合併批次結果
                            user_analysis.update(batch_result['users'])
                            batch_processed += batch_result['processed']
                            batch_failed += batch_result['failed']
                            
                            # 更新全局進度
                            with self.progress_lock:
                                self.total_processed += batch_result['processed']
                                self.total_failed += batch_result['failed']
                            
                            logger.info(f"  ✅ 批次 {batch_idx + 1}/{total_batches} 完成:")
                            logger.info(f"    - 立委: {legislator}")
                            logger.info(f"    - 處理成功: {batch_result['processed']} 條")
                            logger.info(f"    - 處理失敗: {batch_result['failed']} 條")
                            logger.info(f"    - 累計進度: {self.total_processed + self.total_failed}/{len(records)}")
                        else:
                            batch_failed += len(batches[batch_idx]['records'])
                            with self.progress_lock:
                                self.total_failed += len(batches[batch_idx]['records'])
                            logger.warning(f"  ⚠️ 批次 {batch_idx + 1}/{total_batches} 失敗")
                            
                    except Exception as e:
                        batch_failed += len(batches[batch_idx]['records'])
                        with self.progress_lock:
                            self.total_failed += len(batches[batch_idx]['records'])
                        logger.error(f"  ❌ 批次 {batch_idx + 1}/{total_batches} 執行異常: {e}")
            
            # 統計結果
            logger.info(f"  📈 安全並行處理完成統計:")
            logger.info(f"    - 立委: {legislator}")
            logger.info(f"    - 成功處理: {batch_processed} 條")
            logger.info(f"    - 處理失敗: {batch_failed} 條")
            logger.info(f"    - 成功率: {batch_processed/(batch_processed+batch_failed)*100:.1f}%")
            
            # 安全保存分析結果 - 使用立委專用鎖
            if user_analysis:
                with self.get_legislator_lock(legislator):
                    final_data = {
                        'legislator': legislator,
                        'analysis_date': datetime.utcnow().isoformat(),
                        'total_users': len(user_analysis),
                        'users': user_analysis,
                        'processing_stats': {
                            'total_records': len(records),
                            'processed_count': batch_processed,
                            'failed_count': batch_failed,
                            'success_rate': batch_processed/(batch_processed+batch_failed)*100,
                            'api_keys_used': len(self.api_keys),
                            'parallel_batches': total_batches,
                            'batch_size': self.batch_size,
                            'data_isolation': 'enabled'
                        }
                    }
                    
                    # 保存到文件 - 按 target_type 分類儲存
                    safe_legislator_name = legislator.replace(" ", "_").replace("/", "_")
                    target_type_dir = os.path.join(self.final_data_dir, "legislator")
                    os.makedirs(target_type_dir, exist_ok=True)
                    output_file = os.path.join(target_type_dir, f"{safe_legislator_name}_使用者分析.json")
                    
                    # 使用安全的文件操作
                    append_json_data(output_file, [final_data], unique_key='legislator')
                    
                    logger.info(f"  💾 分析結果已安全保存: {output_file}")
                    return True
            
            return False
            
        except Exception as e:
            logger.error(f"❌ 安全並行分析立委 {legislator} 記錄失敗: {e}")
            return False
    
    def analyze_event_records_parallel_safe(self, event: str, records: List[Dict]) -> bool:
        """
        安全並行分析指定事件的記錄 - 確保數據隔離
        
        Args:
            event: 事件名稱
            records: 該事件的記錄列表
            
        Returns:
            bool: 分析是否成功
        """
        try:
            logger.info(f"  🔒 開始安全並行分析事件 {event} 的 {len(records)} 條記錄...")
            
            # 計算批次數
            total_batches = (len(records) + self.batch_size - 1) // self.batch_size
            
            logger.info(f"  📊 安全並行處理配置:")
            logger.info(f"    - 事件名稱: {event}")
            logger.info(f"    - 總記錄數: {len(records)}")
            logger.info(f"    - 批次大小: {self.batch_size}")
            logger.info(f"    - 總批次數: {total_batches}")
            logger.info(f"    - 並行數: {self.max_workers}")
            logger.info(f"    - 數據隔離: 啟用")
            
            # 將記錄分批 - 確保每個批次都包含事件信息
            batches = []
            for i in range(0, len(records), self.batch_size):
                batch = records[i:i + self.batch_size]
                # 為每個批次添加事件信息
                for record in batch:
                    record['_event'] = event
                batches.append(batch)
            
            # 使用單一執行緒處理（避免API配額問題）
            success_count = 0
            for i, batch in enumerate(batches):
                try:
                    logger.info(f"  🔄 處理事件 {event} 第 {i+1}/{total_batches} 批次...")
                    
                    # 處理批次
                    batch_success = self._process_event_batch_safe(batch, event)
                    if batch_success:
                        success_count += len(batch)
                        logger.info(f"  ✅ 事件 {event} 第 {i+1} 批次處理成功")
                    else:
                        logger.warning(f"  ⚠️ 事件 {event} 第 {i+1} 批次處理失敗")
                    
                    # 批次間延遲（減少延遲提高速度）
                    if i < total_batches - 1:
                        time.sleep(0.5)
                        
                except Exception as e:
                    logger.error(f"  ❌ 處理事件 {event} 第 {i+1} 批次失敗: {e}")
                    continue
            
            success_rate = (success_count / len(records)) * 100 if records else 0
            logger.info(f"  🎉 事件 {event} 安全並行分析完成: {success_count}/{len(records)} ({success_rate:.1f}%)")
            
            # 生成事件分析結果文件
            if success_count > 0:
                self._save_event_analysis_results(event, records, success_count, total_batches)
            
            return success_count > 0
            
        except Exception as e:
            logger.error(f"  ❌ 安全並行分析事件 {event} 失敗: {e}")
            return False
    
    def analyze_politician_records_parallel_safe(self, politician: str, records: List[Dict]) -> bool:
        """
        安全並行分析指定政治人物的記錄 - 確保數據隔離
        
        Args:
            politician: 政治人物姓名
            records: 該政治人物的記錄列表
            
        Returns:
            bool: 分析是否成功
        """
        try:
            logger.info(f"  🔒 開始安全並行分析政治人物 {politician} 的 {len(records)} 條記錄...")
            
            # 計算批次數
            total_batches = (len(records) + self.batch_size - 1) // self.batch_size
            
            logger.info(f"  📊 安全並行處理配置:")
            logger.info(f"    - 政治人物姓名: {politician}")
            logger.info(f"    - 總記錄數: {len(records)}")
            logger.info(f"    - 批次大小: {self.batch_size}")
            logger.info(f"    - 總批次數: {total_batches}")
            logger.info(f"    - 並行數: {self.max_workers}")
            logger.info(f"    - 數據隔離: 啟用")
            
            # 將記錄分批 - 確保每個批次都包含政治人物信息
            batches = []
            for i in range(0, len(records), self.batch_size):
                batch = records[i:i + self.batch_size]
                # 為每個批次添加政治人物信息，防止混淆
                batch_with_politician = {
                    'politician': politician,
                    'batch_index': len(batches) + 1,
                    'total_batches': total_batches,
                    'records': batch
                }
                batches.append(batch_with_politician)
            
            # 使用線程池進行並行處理
            user_analysis = {}
            batch_processed = 0
            batch_failed = 0
            
            with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
                # 提交所有批次任務
                future_to_batch = {}
                for batch_idx, batch_info in enumerate(batches):
                    future = executor.submit(
                        self._process_politician_batch_safe,
                        batch_info['records'],
                        batch_info['politician']
                    )
                    future_to_batch[future] = batch_info
                
                # 收集結果
                for future in as_completed(future_to_batch):
                    batch_info = future_to_batch[future]
                    batch_idx = batch_info['batch_index']
                    
                    try:
                        batch_result = future.result()
                        if batch_result:
                            batch_processed += 1
                            logger.info(f"  ✅ 政治人物 {politician} 第 {batch_idx} 批次處理成功")
                        else:
                            batch_failed += 1
                            logger.warning(f"  ⚠️ 政治人物 {politician} 第 {batch_idx} 批次處理失敗")
                    except Exception as e:
                        batch_failed += 1
                        logger.error(f"  ❌ 政治人物 {politician} 第 {batch_idx} 批次處理異常: {e}")
            
            success_rate = (batch_processed / total_batches) * 100 if total_batches > 0 else 0
            logger.info(f"  🎉 政治人物 {politician} 安全並行分析完成: {batch_processed}/{total_batches} ({success_rate:.1f}%)")
            
            # 生成政治人物分析結果文件
            if batch_processed > 0:
                self._save_politician_analysis_results(politician, records, batch_processed, total_batches)
            
            return batch_processed > 0
            
        except Exception as e:
            logger.error(f"  ❌ 安全並行分析政治人物 {politician} 失敗: {e}")
            return False
    
    def _save_event_analysis_results(self, event: str, records: List[Dict], success_count: int, total_batches: int) -> bool:
        """
        保存事件分析結果到文件
        
        Args:
            event: 事件名稱
            records: 記錄列表
            success_count: 成功處理的記錄數
            total_batches: 總批次數
            
        Returns:
            bool: 保存是否成功
        """
        try:
            # 從 MongoDB 查詢已分析的事件數據
            analyzed_records = list(self.db.crawler_data.find(
                {"target": event, "情感標籤": {"$exists": True, "$ne": ""}},
                {"user_name": 1, "留言內容": 1, "情感標籤": 1, "情緒": 1, "platform": 1, "日期": 1}
            ))
            
            if not analyzed_records:
                logger.warning(f"  ⚠️ 事件 {event} 沒有找到已分析的記錄")
                return False
            
            # 按用戶分組
            user_analysis = {}
            for record in analyzed_records:
                user_name = record.get('user_name', '')
                if not user_name:
                    continue
                
                if user_name not in user_analysis:
                    user_analysis[user_name] = {
                        'user_name': user_name,
                        'total_comments': 0,
                        'comments': [],
                        'platforms': set(),
                        'sentiment_summary': {
                            'positive': 0,
                            'negative': 0,
                            'neutral': 0
                        },
                        'emotion_summary': {}
                    }
                
                # 添加留言
                comment_data = {
                    'content': record.get('留言內容', ''),
                    'platform': record.get('platform', ''),
                    'date': record.get('日期', ''),
                    'sentiment': record.get('情感標籤', ''),
                    'emotion': record.get('情緒', '')
                }
                user_analysis[user_name]['comments'].append(comment_data)
                user_analysis[user_name]['total_comments'] += 1
                user_analysis[user_name]['platforms'].add(record.get('platform', ''))
                
                # 統計情感
                sentiment = record.get('情感標籤', '').upper()
                if sentiment in ['POSITIVE', '正面']:
                    user_analysis[user_name]['sentiment_summary']['positive'] += 1
                elif sentiment in ['NEGATIVE', '負面']:
                    user_analysis[user_name]['sentiment_summary']['negative'] += 1
                else:
                    user_analysis[user_name]['sentiment_summary']['neutral'] += 1
                
                # 統計情緒
                emotion = record.get('情緒', '')
                if emotion:
                    if emotion not in user_analysis[user_name]['emotion_summary']:
                        user_analysis[user_name]['emotion_summary'][emotion] = 0
                    user_analysis[user_name]['emotion_summary'][emotion] += 1
            
            # 轉換 platforms 為列表並添加單一 platform 欄位
            for user_data in user_analysis.values():
                platforms = list(user_data['platforms'])
                user_data['platforms'] = platforms
                # 添加單一 platform 欄位（使用第一個平台或合併）
                if platforms:
                    user_data['platform'] = ','.join(platforms) if len(platforms) > 1 else platforms[0]
                else:
                    user_data['platform'] = 'unknown'
            
            # 生成最終數據
            final_data = {
                'event': event,
                'analysis_date': datetime.utcnow().isoformat(),
                'total_users': len(user_analysis),
                'users': user_analysis,
                'processing_stats': {
                    'total_records': len(records),
                    'processed_count': success_count,
                    'success_rate': (success_count / len(records)) * 100 if records else 0,
                    'api_keys_used': len(self.api_keys),
                    'parallel_batches': total_batches,
                    'batch_size': self.batch_size,
                    'data_isolation': 'enabled'
                }
            }
            
            # 保存到文件 - 按 target_type 分類儲存
            safe_event_name = event.replace(" ", "_").replace("/", "_")
            target_type_dir = os.path.join(self.final_data_dir, "event")
            os.makedirs(target_type_dir, exist_ok=True)
            output_file = os.path.join(target_type_dir, f"{safe_event_name}_使用者分析.json")
            
            # 使用安全的文件操作
            append_json_data(output_file, [final_data], unique_key='event')
            
            logger.info(f"  💾 事件分析結果已安全保存: {output_file}")
            return True
            
        except Exception as e:
            logger.error(f"  ❌ 保存事件 {event} 分析結果失敗: {e}")
            return False
    
    def _save_politician_analysis_results(self, politician: str, records: List[Dict], success_count: int, total_batches: int) -> bool:
        """
        保存政治人物分析結果到文件
        
        Args:
            politician: 政治人物姓名
            records: 記錄列表
            success_count: 成功處理的記錄數
            total_batches: 總批次數
            
        Returns:
            bool: 保存是否成功
        """
        try:
            # 從 MongoDB 查詢已分析的政治人物數據
            analyzed_records = list(self.db.crawler_data.find(
                {"target": politician, "情感標籤": {"$exists": True, "$ne": ""}},
                {"user_name": 1, "留言內容": 1, "情感標籤": 1, "情緒": 1, "platform": 1, "日期": 1}
            ))
            
            if not analyzed_records:
                logger.warning(f"  ⚠️ 政治人物 {politician} 沒有找到已分析的記錄")
                return False
            
            # 按用戶分組
            user_analysis = {}
            for record in analyzed_records:
                user_name = record.get('user_name', '')
                if not user_name:
                    continue
                
                if user_name not in user_analysis:
                    user_analysis[user_name] = {
                        'user_name': user_name,
                        'total_comments': 0,
                        'comments': [],
                        'platforms': set(),
                        'sentiment_summary': {
                            'positive': 0,
                            'negative': 0,
                            'neutral': 0
                        },
                        'emotion_summary': {}
                    }
                
                # 添加留言
                comment_data = {
                    'content': record.get('留言內容', ''),
                    'platform': record.get('platform', ''),
                    'date': record.get('日期', ''),
                    'sentiment': record.get('情感標籤', ''),
                    'emotion': record.get('情緒', '')
                }
                
                user_analysis[user_name]['comments'].append(comment_data)
                user_analysis[user_name]['total_comments'] += 1
                user_analysis[user_name]['platforms'].add(record.get('platform', ''))
                
                # 統計情感和情緒
                sentiment = record.get('情感標籤', '').lower()
                emotion = record.get('情緒', '').lower()
                
                if sentiment == 'positive':
                    user_analysis[user_name]['sentiment_summary']['positive'] += 1
                elif sentiment == 'negative':
                    user_analysis[user_name]['sentiment_summary']['negative'] += 1
                else:
                    user_analysis[user_name]['sentiment_summary']['neutral'] += 1
                
                if emotion:
                    user_analysis[user_name]['emotion_summary'][emotion] = user_analysis[user_name]['emotion_summary'].get(emotion, 0) + 1
            
            # 轉換 platforms 為列表
            for user_name, data in user_analysis.items():
                data['platforms'] = list(data['platforms'])
            
            # 構建最終數據
            final_data = {
                'politician': politician,
                'analysis_summary': {
                    'total_users': len(user_analysis),
                    'total_comments': sum(data['total_comments'] for data in user_analysis.values()),
                    'success_rate': (success_count / len(records)) * 100 if records else 0,
                    'api_keys_used': len(self.api_keys),
                    'parallel_batches': total_batches,
                    'batch_size': self.batch_size,
                    'data_isolation': 'enabled'
                }
            }
            
            # 保存到文件 - 按 target_type 分類儲存
            safe_politician_name = politician.replace(" ", "_").replace("/", "_")
            target_type_dir = os.path.join(self.final_data_dir, "politician")
            os.makedirs(target_type_dir, exist_ok=True)
            output_file = os.path.join(target_type_dir, f"{safe_politician_name}_使用者分析.json")
            
            # 使用安全的文件操作
            append_json_data(output_file, [final_data], unique_key='politician')
            
            logger.info(f"  💾 政治人物分析結果已安全保存: {output_file}")
            return True
            
        except Exception as e:
            logger.error(f"  ❌ 保存政治人物 {politician} 分析結果失敗: {e}")
            return False
    
    def analyze_legislator_records(self, legislator: str, records: List[Dict]) -> bool:
        """
        分析指定立委的記錄 (保留原有方法以兼容性)
        
        Args:
            legislator: 立委姓名
            records: 該立委的記錄列表
            
        Returns:
            bool: 分析是否成功
        """
        try:
            # 獲取立委的政黨信息
            party_info = self.get_legislator_party_info(legislator)
            
            # 分析每個用戶的記錄
            user_analysis = {}
            
            for record in records:
                user_name = record.get('user_name', '')
                content = record.get('留言內容', '')
                record_id = record.get('_id')
                
                if not user_name or not content:
                    continue
                
                try:
                    # 分析用戶留言
                    analysis_result = self.analyze_user_content(
                        content, user_name, legislator, 
                        party_info.get('positive_party', '國民黨'),
                        party_info.get('negative_party', '民進黨')
                    )
                    
                    if analysis_result:
                        user_analysis[user_name] = {
                            'emotion_analysis': analysis_result,
                            'record_id': str(record_id),  # 轉換為字符串以便JSON序列化
                            'last_analyzed': datetime.utcnow().isoformat()
                        }
                        
                        # 更新MongoDB中的情感標籤
                        self.update_mongodb_sentiment(record_id, analysis_result)
                        
                except Exception as e:
                    logger.error(f"  ❌ 分析用戶 {user_name} 失敗: {e}")
                    continue
            
            # 保存分析結果
            if user_analysis:
                # 確保所有 datetime 對象都被轉換為字符串
                safe_user_analysis = []
                for user in user_analysis:
                    safe_user = {}
                    for key, value in user.items():
                        if isinstance(value, datetime):
                            safe_user[key] = value.isoformat()
                        else:
                            safe_user[key] = value
                    safe_user_analysis.append(safe_user)
                
                final_data = {
                    'legislator': legislator,
                    'analysis_date': datetime.utcnow().isoformat(),
                    'total_users': len(safe_user_analysis),
                    'users': safe_user_analysis
                }
                
                # 保存到文件 - 按 target_type 分類儲存
                target_type_dir = os.path.join(self.final_data_dir, "legislator")
                os.makedirs(target_type_dir, exist_ok=True)
                output_file = os.path.join(target_type_dir, f"{legislator}_使用者分析.json")
                # 使用安全的文件操作
                append_json_data(output_file, [final_data], unique_key='legislator')
                
                logger.info(f"  💾 分析結果已保存: {output_file}")
                return True
            
            return False
            
        except Exception as e:
            logger.error(f"❌ 分析立委 {legislator} 記錄失敗: {e}")
            return False
    
    def _process_batch_safe(self, batch_info: Dict, party_info: Dict) -> Dict:
        """
        安全處理單個批次的記錄 - 確保數據隔離
        
        Args:
            batch_info: 批次信息（包含立委姓名、批次索引等）
            party_info: 政黨信息
            
        Returns:
            Dict: 該批次的處理結果
        """
        # 從批次信息中提取數據
        legislator = batch_info['legislator']
        batch_idx = batch_info['batch_index']
        total_batches = batch_info['total_batches']
        records = batch_info['records']
        
        batch_result = {
            'users': {},
            'processed': 0,
            'failed': 0,
            'legislator': legislator,  # 確保批次結果包含立委信息
            'batch_index': batch_idx
        }
        
        logger.info(f"    🔒 開始安全處理批次 {batch_idx}/{total_batches} (立委: {legislator})")
        
        for record_idx, record in enumerate(records):
            user_name = record.get('user_name', '')
            content = record.get('留言內容', '')
            record_id = record.get('_id')
            
            # 雙重驗證：確保記錄屬於正確的立委
            record_legislator = record.get('target', '')  # 使用 target 欄位
            if record_legislator != legislator:
                logger.error(f"    🚨 數據安全警告：記錄 {record_id} 的立委不匹配!")
                logger.error(f"      預期立委: {legislator}")
                logger.error(f"      實際立委: {record_legislator}")
                batch_result['failed'] += 1
                continue
            
            if not user_name or not content:
                continue
            
            try:
                # 分析用戶留言
                analysis_result = self.analyze_user_content(
                    content, user_name, legislator, 
                    party_info.get('positive_party', '國民黨'),
                    party_info.get('negative_party', '民進黨')
                )
                
                if analysis_result:
                    # 為每個用戶添加立委信息，防止數據混淆
                    batch_result['users'][user_name] = {
                        'emotion_analysis': analysis_result,
                        'record_id': str(record_id),
                        'legislator': legislator,  # 添加立委信息
                        'platform': record.get('platform', 'unknown'),  # 添加平台信息
                        'last_analyzed': datetime.utcnow().isoformat()
                    }
                    
                    # 更新MongoDB中的情感標籤
                    self.update_mongodb_sentiment_safe(record_id, analysis_result, legislator)
                    
                    batch_result['processed'] += 1
                    
                    # 進度日誌（每50條記錄一次）
                    if (record_idx + 1) % 50 == 0:
                        logger.info(f"    📝 批次 {batch_idx}/{total_batches} (立委: {legislator}): 已處理 {record_idx + 1}/{len(records)} 條記錄")
                        
                else:
                    batch_result['failed'] += 1
                
                # 配額限制控制：每處理50條記錄後暫停1秒
                if (record_idx + 1) % 50 == 0:
                    logger.info(f"    ⏸️ 配額控制：暫停1秒...")
                    time.sleep(1)  # 減少延遲提高處理速度
                        
            except Exception as e:
                logger.error(f"    ❌ 分析用戶 {user_name} (立委: {legislator}) 失敗: {e}")
                batch_result['failed'] += 1
                continue
        
        logger.info(f"    ✅ 批次 {batch_idx}/{total_batches} (立委: {legislator}) 完成:")
        logger.info(f"      - 成功: {batch_result['processed']} 條")
        logger.info(f"      - 失敗: {batch_result['failed']} 條")
        
        return batch_result
    
    def _process_event_batch_safe(self, batch: List[Dict], event: str) -> bool:
        """
        安全處理事件批次 - 確保數據隔離
        
        Args:
            batch: 批次記錄列表
            event: 事件名稱
            
        Returns:
            bool: 處理是否成功
        """
        try:
            logger.info(f"    🔒 開始安全處理事件 {event} 批次 ({len(batch)} 條記錄)")
            
            success_count = 0
            for record in batch:
                try:
                    user_name = record.get('user_name', '')
                    content = record.get('留言內容', '')
                    record_id = record.get('_id')
                    
                    if not user_name or not content or not record_id:
                        logger.warning(f"    ⚠️ 跳過無效記錄: {user_name}")
                        continue
                    
                    # 分析用戶內容（使用事件模式）
                    analysis_result = self.analyze_user_content(
                        content=content,
                        user_name=user_name,
                        target=event,
                        positive_party="支持",  # 事件分析不需要政黨信息
                        negative_party="反對",
                        mode="events"  # 使用事件模式
                    )
                    
                    if analysis_result:
                        # 更新MongoDB中的情感標籤
                        self.update_mongodb_sentiment(record_id, analysis_result)
                        success_count += 1
                        logger.debug(f"    ✅ 事件 {event} 用戶 {user_name} 分析成功")
                    else:
                        logger.warning(f"    ⚠️ 事件 {event} 用戶 {user_name} 分析失敗")
                        
                except Exception as e:
                    logger.error(f"    ❌ 分析事件 {event} 用戶 {user_name} 失敗: {e}")
                    continue
            
            success_rate = (success_count / len(batch)) * 100 if batch else 0
            logger.info(f"    🎉 事件 {event} 批次處理完成: {success_count}/{len(batch)} ({success_rate:.1f}%)")
            
            return success_count > 0
            
        except Exception as e:
            logger.error(f"    ❌ 安全處理事件 {event} 批次失敗: {e}")
            return False
    
    def _process_politician_batch_safe(self, batch: List[Dict], politician: str) -> bool:
        """
        安全處理政治人物批次 - 確保數據隔離
        
        Args:
            batch: 批次記錄列表
            politician: 政治人物姓名
            
        Returns:
            bool: 處理是否成功
        """
        try:
            logger.info(f"    🔒 開始安全處理政治人物 {politician} 批次 ({len(batch)} 條記錄)")
            
            success_count = 0
            for record in batch:
                try:
                    user_name = record.get('user_name', '')
                    content = record.get('留言內容', '')
                    record_id = record.get('_id')
                    
                    if not user_name or not content or not record_id:
                        logger.warning(f"    ⚠️ 跳過無效記錄: {user_name}")
                        continue
                    
                    # 分析用戶內容（使用政治人物模式）
                    analysis_result = self.analyze_user_content(
                        content=content,
                        user_name=user_name,
                        target=politician,
                        positive_party="支持",  # 政治人物分析不需要政黨信息
                        negative_party="反對",
                        mode="politician"  # 使用政治人物模式
                    )
                    
                    if analysis_result:
                        # 更新MongoDB中的情感標籤
                        self.update_mongodb_sentiment(record_id, analysis_result)
                        success_count += 1
                        logger.debug(f"    ✅ 政治人物 {politician} 用戶 {user_name} 分析成功")
                    else:
                        logger.warning(f"    ⚠️ 政治人物 {politician} 用戶 {user_name} 分析失敗")
                        
                except Exception as e:
                    logger.error(f"    ❌ 分析政治人物 {politician} 用戶 {user_name} 失敗: {e}")
                    continue
            
            success_rate = (success_count / len(batch)) * 100 if batch else 0
            logger.info(f"    🎉 政治人物 {politician} 批次處理完成: {success_count}/{len(batch)} ({success_rate:.1f}%)")
            
            return success_count > 0
            
        except Exception as e:
            logger.error(f"    ❌ 安全處理政治人物 {politician} 批次失敗: {e}")
            return False
    
    def update_mongodb_sentiment(self, record_id, analysis_result: Dict):
        """
        更新MongoDB中的情感標籤
        
        Args:
            record_id: 記錄ID
            analysis_result: 分析結果
        """
        try:
            # 先驗證記錄是否存在
            existing_record = self.crawler_data_collection.find_one({"_id": record_id})
            if not existing_record:
                logger.error(f"  ❌ 記錄不存在，跳過更新: {record_id}")
                return False
            
            update_data = {
                "$set": {
                    "情感標籤": analysis_result.get('Label') if analysis_result.get('Label') else None,
                    "情緒": analysis_result.get('Emotion') if analysis_result.get('Emotion') else None,
                    "need_reRun": False,  # 分析完成，不需要重新運行
                    "last_updated": datetime.utcnow()
                },
                "$unset": {
                    "analyzing_by": "",  # 🔓 清除鎖定標記
                    "analyzing_started": ""
                }
            }
            
            result = self.crawler_data_collection.update_one(
                {"_id": record_id},
                update_data
            )
            
            if result.modified_count > 0:
                logger.info(f"  ✅ 更新MongoDB情感標籤成功: {record_id}")
                return True
            else:
                logger.warning(f"  ⚠️ 更新MongoDB情感標籤失敗: {record_id}")
                return False
                
        except Exception as e:
            logger.error(f"  ❌ 更新MongoDB情感標籤失敗: {e}")
            return False
    
    def update_mongodb_sentiment_safe(self, record_id, analysis_result: Dict, expected_legislator: str):
        """
        安全更新MongoDB中的情感標籤 - 防止數據混淆
        
        Args:
            record_id: 記錄ID
            analysis_result: 分析結果
            expected_legislator: 預期的立委姓名
        """
        try:
            # 先驗證記錄是否屬於預期的立委
            record = self.crawler_data_collection.find_one({'_id': record_id})
            if not record:
                logger.error(f"    ❌ 記錄不存在: {record_id}")
                return False
            
            actual_legislator = record.get('target', '')  # 使用 target 欄位
            if actual_legislator != expected_legislator:
                logger.error(f"    🚨 數據安全警告：嘗試更新錯誤立委的記錄!")
                logger.error(f"      記錄ID: {record_id}")
                logger.error(f"      預期立委: {expected_legislator}")
                logger.error(f"      實際立委: {actual_legislator}")
                return False
            
            # 安全更新
            update_data = {
                "$set": {
                    "情感標籤": analysis_result.get('Label') if analysis_result.get('Label') else None,
                    "情緒": analysis_result.get('Emotion') if analysis_result.get('Emotion') else None,
                    "need_reRun": False,  # 分析完成，不需要重新運行
                    "last_updated": datetime.utcnow(),
                },
                "$unset": {
                    "analyzing_by": "",  # 🔓 清除鎖定標記
                    "analyzing_started": ""
                }
            }
            
            result = self.crawler_data_collection.update_one(
                {"_id": record_id, "target": expected_legislator},  # 雙重驗證
                update_data
            )
            
            if result.modified_count > 0:
                return True
            else:
                logger.warning(f"    ⚠️ MongoDB更新失敗: {record_id} (立委: {expected_legislator})")
                return False
                
        except Exception as e:
            logger.error(f"    ❌ 安全更新MongoDB失敗: {record_id} (立委: {expected_legislator}) - {e}")
            return False
    
    def get_legislator_party_info(self, legislator: str) -> Dict:
        """獲取立委的政黨信息"""
        # 政黨信息映射
        party_mapping = {
            "丁學忠": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "傅崐萁": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "廖偉翔": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "楊瓊瓔": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "江啟臣": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "游顥": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "呂玉玲": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "廖先翔": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "張智倫": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "邱若華": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "魯明哲": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "萬美玲": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "羅明才": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "林思銘": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "林德福": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "鄭正鈐": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "賴士葆": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "涂權吉": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "徐欣瑩": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "李彥秀": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "林沛祥": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "洪孟楷": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "牛煦庭": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "王鴻薇": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "高虹安": {"positive_party": "民眾黨", "negative_party": "民進黨"},
            "顏寬恒": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "羅智強": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "徐巧芯": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "陳超明": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "邱鎮軍": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "黃健豪": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "羅廷瑋": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "馬文君": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "謝衣鳳": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "黃建賓": {"positive_party": "國民黨", "negative_party": "民進黨"},
            "葉元之": {"positive_party": "國民黨", "negative_party": "民進黨"}
        }
        
        return party_mapping.get(legislator, {"positive_party": "國民黨", "negative_party": "民進黨"})

    def analyze_user_content(self, content: str, user_name: str, target: str, 
                           positive_party: str, negative_party: str, mode: str = "legislators") -> Dict:
        """
        分析單個用戶的留言內容
        
        Args:
            content: 留言內容
            user_name: 用戶名稱
            target: 目標（立委或事件）
            positive_party: 正面政黨
            negative_party: 負面政黨
            
        Returns:
            Dict: 分析結果
        """
        # 監視機制：檢查是否應該跳過分析
        if self.should_skip_analysis():
            logger.debug(f"  ⏭️ 跳過分析: {user_name} (配額超限)")
            return None
        
        try:
            # 構建提示詞
            prompt = self.build_prompt(content, user_name, target, positive_party, negative_party, mode)
            
            # 獲取API key
            if not self.api_keys:
                logger.error("❌ 沒有可用的API keys")
                return None
            
            # 使用單一 API key
            api_key = self.api_keys[0]
            
            # 配置Gemini 2.5 Flash-Lite
            genai.configure(api_key=api_key)
            model = genai.GenerativeModel('gemini-2.5-flash-lite')
            
            # 發送請求（使用限流器 + 監視機制）
            try:
                def make_gemini_request():
                    return model.generate_content(prompt)
                
                response = self.rate_limiter.make_request(make_gemini_request)
                
                # 記錄成功請求
                self.record_successful_request()
                
            except Exception as api_error:
                error_str = str(api_error)
                if "429" in error_str or "quota" in error_str.lower():
                    logger.warning(f"  ⚠️ API配額限制: {user_name} - 啟用動態監視機制...")
                    # 動態監視機制：配額超限時記錄失敗並決定是否跳過
                    self._handle_quota_exceeded()
                    return None
                else:
                    logger.error(f"  ❌ API調用失敗: {user_name} - {api_error}")
                    return None
            
            if response and response.text:
                # 解析JSON響應
                try:
                    # 嘗試多種方式提取JSON
                    json_str = None
                    
                    # 方法1：直接嘗試解析整個響應
                    try:
                        result = json.loads(response.text.strip())
                        if 'Label' in result and 'Emotion' in result:
                            logger.debug(f"  ✅ 分析成功: {user_name} - {result.get('Label')} - {result.get('Emotion')}")
                            return result
                    except:
                        pass
                    
                    # 方法2：使用正則表達式提取JSON部分
                    json_match = re.search(r'\{[^{}]*"Label"[^{}]*"Emotion"[^{}]*\}', response.text, re.DOTALL)
                    if json_match:
                        json_str = json_match.group()
                        try:
                            result = json.loads(json_str)
                            if 'Label' in result and 'Emotion' in result:
                                logger.debug(f"  ✅ 分析成功: {user_name} - {result.get('Label')} - {result.get('Emotion')}")
                                return result
                        except:
                            pass
                    
                    # 方法3：更寬鬆的正則表達式
                    json_match = re.search(r'\{.*?"Label".*?"Emotion".*?\}', response.text, re.DOTALL)
                    if json_match:
                        json_str = json_match.group()
                        try:
                            result = json.loads(json_str)
                            if 'Label' in result and 'Emotion' in result:
                                logger.debug(f"  ✅ 分析成功: {user_name} - {result.get('Label')} - {result.get('Emotion')}")
                                return result
                        except:
                            pass
                    
                    # 如果所有方法都失敗，記錄詳細信息
                    logger.warning(f"  ⚠️ 無法解析JSON響應: {user_name}")
                    logger.debug(f"  📝 原始響應: {response.text[:200]}...")
                    return None
                        
                except Exception as e:
                    logger.warning(f"  ⚠️ JSON解析異常: {user_name} - {e}")
                    return None
            else:
                logger.warning(f"  ⚠️ API響應為空: {user_name}")
                return None
                
        except Exception as e:
            logger.error(f"  ❌ 分析用戶內容失敗: {user_name} - {e}")
            return None
    
    def _handle_quota_exceeded(self):
        """處理配額超限事件 - 動態監視機制"""
        self.consecutive_failures += 1
        self.quota_exceeded_time = datetime.now()
        
        logger.warning(f"🚫 Gemini API 配額超限 (連續失敗: {self.consecutive_failures}/{self.max_consecutive_failures})")
        
        # 達到連續失敗閾值時啟用監視機制
        if self.consecutive_failures >= self.max_consecutive_failures:
            self.quota_exceeded = True
            logger.warning("🔴 啟用監視機制 - 將跳過後續的 Gemini 分析請求")
            logger.warning("  - 繼續執行爬蟲和數據統整")
            logger.warning("  - 1分鐘後會重新檢查配額狀態")
        else:
            logger.warning(f"⚠️ 配額超限但未達閾值，繼續嘗試 (失敗次數: {self.consecutive_failures})")
    
    def _check_quota_status(self):
        """檢查配額狀態，決定是否恢復分析 - 動態監視機制"""
        if not self.quota_exceeded:
            return True
        
        if self.quota_exceeded_time:
            time_since_exceeded = (datetime.now() - self.quota_exceeded_time).total_seconds()
            if time_since_exceeded > self.quota_check_interval:
                logger.info("🔄 檢查 Gemini API 配額狀態...")
                # 嘗試一個簡單的測試請求
                try:
                    test_model = genai.GenerativeModel('gemini-2.5-flash-lite')
                    test_response = test_model.generate_content("test")
                    if test_response:
                        # 配額恢復，重置狀態
                        self.quota_exceeded = False
                        self.quota_exceeded_time = None
                        self.consecutive_failures = 0
                        logger.info("✅ Gemini API 配額已恢復，重新啟用分析")
                        return True
                except Exception as e:
                    error_str = str(e)
                    if "429" in error_str or "quota" in error_str.lower():
                        logger.warning(f"⚠️ Gemini API 配額仍未恢復: {e}")
                        self.quota_exceeded_time = datetime.now()  # 重置檢查時間
                        return False
                    else:
                        # 其他錯誤，可能是網路問題，不影響配額狀態
                        logger.info("✅ Gemini API 配額已恢復（非配額錯誤），重新啟用分析")
                        self.quota_exceeded = False
                        self.quota_exceeded_time = None
                        self.consecutive_failures = 0
                        return True
        
        return False
    
    def should_skip_analysis(self):
        """檢查是否應該跳過分析 - 動態監視機制"""
        if not self.monitoring_enabled:
            return False
        
        return self.quota_exceeded and not self._check_quota_status()
    
    def record_successful_request(self):
        """記錄成功請求，重置連續失敗計數"""
        if self.consecutive_failures > 0:
            logger.info(f"✅ 請求成功，重置連續失敗計數 (之前: {self.consecutive_failures})")
            self.consecutive_failures = 0
    
    def get_monitoring_status(self):
        """獲取監視機制狀態"""
        return {
            'enabled': self.monitoring_enabled,
            'quota_exceeded': self.quota_exceeded,
            'consecutive_failures': self.consecutive_failures,
            'max_consecutive_failures': self.max_consecutive_failures,
            'quota_exceeded_time': self.quota_exceeded_time,
            'check_interval': self.quota_check_interval
        }

    def close(self):
        """關閉MongoDB連接和清理資源"""
        if self.mongo_client:
            self.mongo_client.close()
            logger.info("🔌 MongoDB連接已關閉")
        
        # 清理立委鎖
        self.legislator_locks.clear()
        logger.info("🔒 立委數據隔離鎖已清理")

def analyze_legislators_emotions(legislators: List[str] = None, batch_size: int = 1000, 
                                 quiet: bool = False, incremental: bool = True, 
                                 platform_filter: str = None, base_dir: str = ".") -> bool:
    """
    分析多位立委的情感資料 (使用 Gemini 2.0 Flash 並行處理)
    
    Args:
        legislators: 立委列表，預設為 None（處理所有立委）
        batch_size: 批次大小
        quiet: 是否安靜模式
        incremental: 是否增量分析
        platform_filter: 平台過濾器
        base_dir: 基礎目錄
        
    Returns:
        bool: 分析是否成功
    """
    analyzer = GeminiAnalyzer(base_dir)
    
    if not legislators:
        # 如果沒有指定立委，從 user_data 目錄讀取所有立委
        user_data_dir = os.path.join(analyzer.crawler_dir, "processed", "user_data")
        if os.path.exists(user_data_dir):
            user_files = [f for f in os.listdir(user_data_dir) if f.endswith('_gemini_format.json')]
            legislators = [f.replace('_gemini_format.json', '') for f in user_files]
        else:
            logger.error(f"ERROR: {user_data_dir} 目錄不存在")
            return False

    if not quiet:
        mode_text = "增量分析" if incremental else "完整分析"
        platform_text = f"（僅{platform_filter}平台）" if platform_filter else "（全平台）"
        logger.info(f"🤖 開始{mode_text} {len(legislators)} 位立委的情感資料{platform_text}...")

    success_count = 0
    for legislator in legislators:
        try:
            # 載入用戶數據
            user_data_file = os.path.join(analyzer.crawler_dir, "processed", "user_data", f"{legislator}_gemini_format.json")
            if not os.path.exists(user_data_file):
                logger.warning(f"⚠️ {user_data_file} 不存在，跳過")
                continue
            
            with open(user_data_file, 'r', encoding='utf-8') as f:
                user_data = json.load(f)
            
            if not user_data:
                logger.warning(f"⚠️ {legislator} 沒有用戶數據，跳過")
                continue
            
            # 執行情感分析
            if analyzer.analyze_legislator_emotions(legislator, user_data, batch_size=batch_size):
                # 合併結果
                if analyzer.merge_temp_results(legislator):
                    success_count += 1
                    logger.info(f"✅ {legislator} 分析完成")
                else:
                    logger.error(f"❌ {legislator} 結果合併失敗")
            else:
                logger.error(f"❌ {legislator} 分析失敗")
                
        except Exception as e:
            logger.error(f"❌ 處理 {legislator} 時出錯: {e}")
    
    if not quiet:
        logger.info(f"🎉 情感分析完成！成功處理 {success_count}/{len(legislators)} 位立委")
    
    return success_count > 0

if __name__ == "__main__":
    # 測試Gemini 2.0 Flash 安全並行分析器
    print("🧪 測試Gemini 2.0 Flash 安全並行分析器...")
    
    try:
        # 測試API keys載入
        analyzer = GeminiAnalyzer()
        if analyzer.api_keys:
            print(f"✅ API keys載入成功: {len(analyzer.api_keys)} 個")
            print(f"✅ 最大並行數: {analyzer.max_workers}")
            print(f"✅ 批次大小: {analyzer.batch_size}")
            print(f"✅ 數據隔離: 啟用")
            
            # 測試提示詞構建
            prompt = analyzer.build_prompt("測試留言", "測試用戶", "測試立委", "國民黨", "民進黨", "legislators")
            print(f"✅ 提示詞構建成功，長度: {len(prompt)}")
            
            # 測試立委鎖機制
            lock1 = analyzer.get_legislator_lock("測試立委1")
            lock2 = analyzer.get_legislator_lock("測試立委2")
            print(f"✅ 立委鎖機制測試成功")
            
        else:
            print("❌ API keys載入失敗")
            
    except Exception as e:
        print(f"❌ 測試失敗: {e}")
    finally:
        if 'analyzer' in locals():
            analyzer.close() 
