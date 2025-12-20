#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Ollama 情感分析模組（本地模型替代方案）
使用本地 Ollama Qwen 模型進行用戶留言的情感分析
支援多執行緒處理，與 GeminiAnalyzer 介面相容
"""

import json
import os
import re
import time
import logging
import threading
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Dict, List, Any, Optional, Tuple
import pymongo
from pymongo import MongoClient
from json_utils import append_json_data, read_json_file
from datetime import datetime

# 設置日誌
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

class OllamaAnalyzer:
    """Ollama 情感分析器（本地模型）"""
    
    def __init__(self, base_dir=".", model_name: str = "qwen2:7b-instruct-q4_K_M", max_workers: int = None):
        self.base_dir = base_dir
        self.model_name = model_name
        self.ollama_base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
        
        self.temp_dir = os.path.join(base_dir, "temp")
        self.final_data_dir = os.path.join(base_dir, "crawler", "processed", "final_data")
        
        # MongoDB連接
        self.mongo_client = None
        self.db = None
        self.crawler_data_collection = None
        
        # 並行處理配置 - 多執行緒模式
        self.max_workers = max_workers if max_workers is not None else 16  # 使用16個執行緒（或指定數量）
        self.batch_size = 2000  # 批次大小
        
        # 進度統計 - 使用線程安全的計數器
        self.progress_lock = threading.Lock()
        self.total_processed = 0
        self.total_failed = 0
        
        # 立委數據隔離鎖
        self.legislator_locks = {}
        
        # 確保目錄存在
        os.makedirs(self.temp_dir, exist_ok=True)
        os.makedirs(self.final_data_dir, exist_ok=True)
        
        # 初始化MongoDB連接
        self.init_mongodb()
        
        # 檢查 Ollama 服務和模型
        self._check_ollama_service()
        
        logger.info(f"🤖 Ollama 本地模型分析器初始化完成")
        logger.info(f"  - 模型: {self.model_name}")
        logger.info(f"  - Ollama 服務: {self.ollama_base_url}")
        logger.info(f"  - 最大並行數: {self.max_workers}")
        logger.info(f"  - 批次大小: {self.batch_size}")
        logger.info(f"  - 臨時目錄: {self.temp_dir}")
        logger.info(f"  - 最終數據目錄: {self.final_data_dir}")
    
    def _check_ollama_service(self):
        """檢查 Ollama 服務是否可用，並檢查 GPU 使用情況"""
        try:
            response = requests.get(f"{self.ollama_base_url}/api/tags", timeout=5)
            response.raise_for_status()
            
            # 檢查模型是否存在
            models = response.json().get("models", [])
            model_names = [m.get("name", "") for m in models]
            
            if self.model_name not in model_names:
                logger.warning(f"⚠️  模型 {self.model_name} 未找到")
                logger.info(f"可用模型: {', '.join(model_names)}")
                logger.info(f"請執行: ollama pull {self.model_name}")
                raise ValueError(f"模型 {self.model_name} 未找到")
            
            logger.info(f"✅ Ollama 服務連接成功，模型 {self.model_name} 可用")
            
            # 檢查 GPU 使用情況
            self._check_gpu_usage()
            
        except requests.exceptions.RequestException as e:
            logger.error(f"❌ 無法連接到 Ollama 服務: {e}")
            logger.error(f"請確認 Ollama 服務正在運行，且地址為: {self.ollama_base_url}")
            raise
        except Exception as e:
            logger.error(f"❌ 檢查 Ollama 服務時發生錯誤: {e}")
            raise
    
    def _check_gpu_usage(self):
        """檢查 Ollama 是否使用 GPU"""
        try:
            # 嘗試獲取 Ollama 的系統信息（如果 API 支持）
            try:
                # 檢查環境變數
                cuda_visible = os.getenv("CUDA_VISIBLE_DEVICES")
                ollama_cuda = os.getenv("OLLAMA_ENABLE_CUDA")
                
                # 嘗試使用 nvidia-smi 檢查 GPU（如果可用）
                import subprocess
                try:
                    result = subprocess.run(
                        ["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu", 
                         "--format=csv,noheader,nounits"],
                        capture_output=True,
                        text=True,
                        timeout=3
                    )
                    if result.returncode == 0:
                        gpu_info = result.stdout.strip().split('\n')
                        logger.info(f"🎮 檢測到 NVIDIA GPU:")
                        for i, gpu_line in enumerate(gpu_info):
                            parts = gpu_line.split(', ')
                            if len(parts) >= 4:
                                gpu_name = parts[0]
                                mem_used = parts[1]
                                mem_total = parts[2]
                                gpu_util = parts[3]
                                logger.info(f"   GPU {i}: {gpu_name}")
                                logger.info(f"   - 記憶體使用: {mem_used}MB / {mem_total}MB")
                                logger.info(f"   - GPU 使用率: {gpu_util}%")
                        
                        # Ollama 通常會自動使用 GPU（如果可用）
                        logger.info(f"💡 Ollama 會自動使用 GPU 加速（如果可用）")
                        if ollama_cuda:
                            logger.info(f"   - OLLAMA_ENABLE_CUDA={ollama_cuda}")
                        if cuda_visible:
                            logger.info(f"   - CUDA_VISIBLE_DEVICES={cuda_visible}")
                    else:
                        logger.info(f"💻 未檢測到 NVIDIA GPU，將使用 CPU 模式")
                except (subprocess.TimeoutExpired, FileNotFoundError, subprocess.SubprocessError):
                    # nvidia-smi 不可用，可能是沒有 NVIDIA GPU 或不在 PATH 中
                    logger.info(f"💻 無法檢測 GPU 狀態（可能使用 CPU 模式）")
                    logger.info(f"💡 提示：Ollama 會自動使用 GPU（如果可用），無需額外配置")
                    
            except Exception as e:
                logger.debug(f"GPU 檢測過程中的非關鍵錯誤: {e}")
                
        except Exception as e:
            logger.debug(f"GPU 檢查失敗（非關鍵）: {e}")
            logger.info(f"💡 提示：Ollama 會自動使用 GPU（如果可用）")
    
    def get_legislator_lock(self, legislator: str) -> threading.Lock:
        """獲取立委專用的鎖，確保數據隔離"""
        if legislator not in self.legislator_locks:
            with self.progress_lock:
                if legislator not in self.legislator_locks:
                    self.legislator_locks[legislator] = threading.Lock()
        return self.legislator_locks[legislator]
    
    def init_mongodb(self):
        """初始化MongoDB連接"""
        try:
            mongo_uri = os.getenv("MONGO_URI", "mongodb://localhost:27017/")
            db_name = os.getenv("MONGO_DB_NAME", "legislator_recall")
            
            self.mongo_client = MongoClient(mongo_uri)
            self.db = self.mongo_client[db_name]
            self.crawler_data_collection = self.db["crawler_data"]
            
            logger.info(f"✅ MongoDB 連接成功: {db_name}")
        except Exception as e:
            logger.error(f"❌ MongoDB 連接失敗: {e}")
            raise
    
    def build_prompt(self, combined_content: str, user_name: str, target: str, 
                     positive_party: str = "國民黨", negative_party: str = "民進黨", 
                     mode: str = "legislators", layered_comments: Dict = None) -> str:
        """
        構建情感分析提示詞（與 Gemini 相同格式）
        """
        if mode == "legislators":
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

【立場分類規則】
- NEGATIVE：留言表達支持罷免{target}，或批評{positive_party}、{target}本人，支持{negative_party}或其立場。
- POSITIVE：留言反對罷免{target}，或批評{negative_party}、支持{positive_party}、或{target}本人。
- 若留言內容模糊或無法判斷，請以語氣傾向與上下文意圖推論最可能立場。
- 反對或批評{negative_party}為POSITIVE
- 國民黨是藍營，民進黨是綠營，依據立委所屬政黨判斷是否支持罷免
- 如果政黨為國民黨那批評民進黨、賴清德總統、相關民進黨議員為POSITIVE，反之亦然
- 如果政黨為民進黨那批評國民黨、陳水扁、馬英九、相關國民黨議員為POSITIVE，反之亦然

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

【輸出格式】
請務必以以下 JSON Schema 格式回傳，不要包含任何其他文字：
{{
  "Label": "POSITIVE" | "NEGATIVE",
  "Emotion": "joy" | "trust" | "anticipation" | "sadness" | "surprise" | "disgust" | "fear" | "anger"
}}

【使用者留言內容】
使用者：{user_name}
{self._format_layered_comments(combined_content, layered_comments)}

請分析並回傳 JSON 結果：
        """
        elif mode == "events":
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

【立場分類規則】
- POSITIVE：留言表達支持{target}，或正面評價相關政策、措施、行動。
- NEGATIVE：留言反對{target}，或負面評價相關政策、措施、行動。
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
{self._format_layered_comments(combined_content, layered_comments)}

請分析並回傳 JSON 結果：
        """
        else:
            # 其他模式的提示詞（預設使用 legislators）
            return self.build_prompt(combined_content, user_name, target, positive_party, negative_party, "legislators", layered_comments)
    
    def _format_layered_comments(self, combined_content: str, layered_comments: Dict = None) -> str:
        """
        格式化分層留言內容
        
        如果有分層留言結構（YouTube 等多層回覆平台），會特別標註：
        - 前面的留言是上下文參考
        - 最後的留言才是要判斷的目標
        
        如果沒有分層結構（Threads、PTT 等），直接使用合併後的留言內容。
        
        Args:
            combined_content: 合併後的留言內容（所有平台都有）
            layered_comments: 分層留言結構字典（僅 YouTube 等多層回覆平台有）
            
        Returns:
            格式化後的留言內容字符串
        """
        if not layered_comments:
            # 沒有分層結構（Threads、PTT 等），直接使用合併後的留言內容
            return f"留言內容：{combined_content}"
        
        # 構建分層留言格式
        formatted_parts = []
        
        # 按照層級順序處理：主留言 -> 第一層回覆 -> 第二層回覆 -> ...
        layer_order = ['主留言', '第一層回覆', '第二層回覆', '第三層回覆', '第四層回覆', '第五層回覆']
        
        all_layers = []
        for layer_key in layer_order:
            layer_comments = layered_comments.get(layer_key, [])
            if layer_comments:
                for comment in layer_comments:
                    comment_content = comment.get('內容', '').strip()
                    if comment_content:
                        all_layers.append({
                            '層級': layer_key,
                            '內容': comment_content,
                            '父留言': comment.get('父留言')
                        })
        
        if not all_layers:
            # 如果分層結構為空，使用合併內容
            return f"留言內容：{combined_content}"
        
        # 構建格式化字符串
        formatted_parts.append("【留言結構說明】")
        formatted_parts.append("以下留言按照時間順序和回覆關係排列，前面的留言是上下文參考，最後的留言才是要判斷的目標。")
        formatted_parts.append("")
        
        # 逐層顯示留言
        for i, layer_item in enumerate(all_layers):
            layer_name = layer_item['層級']
            content = layer_item['內容']
            parent = layer_item.get('父留言')
            
            # 標註是否為最後一則留言
            is_last = (i == len(all_layers) - 1)
            
            formatted_parts.append(f"【{layer_name}】{'（最後一則留言，這是判斷目標）' if is_last else '（上下文參考）'}")
            if parent:
                parent_user = parent.get('用戶', '')
                parent_content = parent.get('內容', '')
                if parent_user and parent_content:
                    formatted_parts.append(f"  回覆對象：{parent_user}")
                    formatted_parts.append(f"  回覆內容：{parent_content}")
            formatted_parts.append(f"  留言內容：{content}")
            formatted_parts.append("")
        
        formatted_parts.append("【重要提示】")
        formatted_parts.append("請根據最後一則留言（標註為「判斷目標」）來判斷用戶的立場和情緒。")
        formatted_parts.append("前面的留言僅作為上下文參考，幫助理解最後一則留言的語境和意圖。")
        
        return "\n".join(formatted_parts)
    
    def _get_layer_key(self, layer: int) -> str:
        """根據層級獲取對應的欄位名稱"""
        layer_map = {
            1: '主留言',
            2: '第一層回覆',
            3: '第二層回覆',
            4: '第三層回覆',
            5: '第四層回覆',
            6: '第五層回覆',
        }
        return layer_map.get(layer, f'第{layer}層回覆')
    
    def _build_layered_from_comments_history(self, comments_history: List[Dict], target: str) -> Dict:
        """
        從 comments_history 重建分層結構（用於分析）
        
        🔥 優化：移除 MongoDB 查詢，只使用 reply_path 中的信息，大幅提升速度
        
        Args:
            comments_history: comments_history 陣列
            target: 目標名稱（保留參數以兼容，但不再使用）
            
        Returns:
            Dict: 分層留言結構
        """
        layered_comments = {
            '主留言': [],
            '第一層回覆': [],
            '第二層回覆': [],
            '第三層回覆': [],
            '第四層回覆': [],
            '第五層回覆': []
        }
        
        # 🔥 優化：不再查詢 MongoDB，只使用 reply_path 中的信息
        # 處理每個留言
        for comment in comments_history:
            content = comment.get('content', '').strip()
            if not content:
                continue
            
            reply_path = comment.get('reply_path', [])
            
            # 判斷層級：
            # 1. 如果有 reply_path，從 reply_path 的長度判斷層級（reply_path 長度 + 1）
            # 2. 如果沒有 reply_path，判斷是否以 @ 開頭
            if reply_path:
                # 從 reply_path 的長度判斷層級
                layer = len(reply_path) + 1
            elif content.strip().startswith('@'):
                layer = 2  # 預設為第一層回覆
            else:
                layer = 1  # 主留言
            
            layer_key = self._get_layer_key(layer)
            
            # 🔥 簡化：只使用 reply_path 中的信息，不查詢 MongoDB
            parent_comment_info = None
            if reply_path:
                parent_path = reply_path[0]  # 只取直接父留言
                parent_comment_info = {
                    '用戶': parent_path.get('user_name', ''),
                    '層級': parent_path.get('layer', layer - 1)
                }
            
            layered_comments[layer_key].append({
                '內容': content,
                '日期': comment.get('date', ''),
                '父留言': parent_comment_info,
                '層級': layer
            })
        
        return layered_comments
    
    def call_ollama(self, prompt: str, max_retries: int = 3, timeout: int = 180) -> Optional[str]:
        """
        呼叫 Ollama API
        
        🔒 線程安全說明：
        - requests.post 是線程安全的，每個請求使用獨立的 HTTP 連接
        - Ollama 服務支援並發請求，但需要注意 GPU 記憶體限制
        - 每個請求有獨立的 timeout 和重試機制，不會互相影響
        
        Args:
            prompt: 提示詞
            max_retries: 最大重試次數（預設 3 次）
            timeout: 請求超時時間（秒，預設 180 秒，3 分鐘）
            
        Returns:
            API 回應文字，失敗則返回 None
        """
        prompt_length = len(prompt)
        logger.debug(f"📤 發送 Ollama API 請求（提示詞長度: {prompt_length} 字元，超時: {timeout} 秒）")
        
        for attempt in range(max_retries):
            try:
                start_time = time.time()
                url = f"{self.ollama_base_url}/api/generate"
                payload = {
                    "model": self.model_name,
                    "prompt": prompt,
                    "stream": False,
                    "options": {
                        "temperature": 0.1,  # 降低隨機性，提高一致性
                        "top_p": 0.9,
                    }
                }
                
                response = requests.post(url, json=payload, timeout=timeout)
                response.raise_for_status()
                
                elapsed_time = time.time() - start_time
                result = response.json()
                response_text = result.get("response", "").strip()
                
                logger.debug(f"✅ Ollama API 請求成功（耗時: {elapsed_time:.2f} 秒，回應長度: {len(response_text)} 字元）")
                return response_text
                
            except requests.exceptions.Timeout:
                elapsed_time = time.time() - start_time if 'start_time' in locals() else timeout
                logger.warning(f"⏱️  Ollama API 請求超時（嘗試 {attempt + 1}/{max_retries}，已等待 {elapsed_time:.2f} 秒）")
                if attempt < max_retries - 1:
                    wait_time = 2 ** attempt  # 指數退避：2秒、4秒、8秒...
                    logger.info(f"⏳ 等待 {wait_time} 秒後重試...")
                    time.sleep(wait_time)
                    continue
                else:
                    logger.error(f"❌ Ollama API 請求最終超時（已重試 {max_retries} 次）")
            except requests.exceptions.RequestException as e:
                elapsed_time = time.time() - start_time if 'start_time' in locals() else 0
                logger.warning(f"⚠️  Ollama API 請求失敗（嘗試 {attempt + 1}/{max_retries}，耗時: {elapsed_time:.2f} 秒）: {e}")
                if attempt < max_retries - 1:
                    wait_time = 2 ** attempt
                    logger.info(f"⏳ 等待 {wait_time} 秒後重試...")
                    time.sleep(wait_time)
                    continue
            except Exception as e:
                logger.error(f"❌ 處理 Ollama 回應時發生錯誤: {e}")
                import traceback
                logger.error(traceback.format_exc())
                return None
        
        logger.error(f"❌ Ollama API 請求最終失敗（已重試 {max_retries} 次）")
        return None
    
    def parse_json_response(self, response_text: str) -> Optional[Dict]:
        """
        解析 JSON 回應（處理可能的 markdown 格式）
        """
        if not response_text:
            return None
        
        # 移除可能的 markdown 程式碼區塊標記
        response_text = response_text.strip()
        if response_text.startswith("```json"):
            response_text = response_text[7:]
        elif response_text.startswith("```"):
            response_text = response_text[3:]
        
        if response_text.endswith("```"):
            response_text = response_text[:-3]
        
        response_text = response_text.strip()
        
        try:
            # 檢查是否為空回應
            if not response_text or not response_text.strip():
                logger.warning(f"⚠️  JSON 回應為空")
                return None
            
            # 嘗試直接解析 JSON
            try:
                parsed = json.loads(response_text)
                # 記錄解析結果的類型（用於調試）
                if not isinstance(parsed, (dict, list)):
                    logger.warning(f"⚠️  JSON 解析結果不是 dict 或 list（類型: {type(parsed)}）")
                return parsed
            except json.JSONDecodeError as first_error:
                # 如果是 "Extra data" 錯誤，嘗試只解析第一個 JSON 物件
                if "Extra data" in str(first_error):
                    logger.debug(f"📋 檢測到 Extra data 錯誤，嘗試提取第一個 JSON 物件")
                    # 方法 1：精確的括號匹配（考慮字串中的括號）
                    first_brace = response_text.find("{")
                    if first_brace != -1:
                        brace_count = 0
                        in_string = False
                        escape_next = False
                        end_pos = first_brace
                        
                        for i, char in enumerate(response_text[first_brace:], start=first_brace):
                            if escape_next:
                                escape_next = False
                                continue
                            
                            if char == "\\":
                                escape_next = True
                                continue
                            
                            if char == '"' and not escape_next:
                                in_string = not in_string
                                continue
                            
                            if not in_string:
                                if char == "{":
                                    brace_count += 1
                                elif char == "}":
                                    brace_count -= 1
                                    if brace_count == 0:
                                        end_pos = i + 1
                                        break
                        
                        if end_pos > first_brace:
                            json_str = response_text[first_brace:end_pos]
                            try:
                                parsed = json.loads(json_str)
                                logger.debug(f"✅ 成功提取第一個 JSON 物件（類型: {type(parsed).__name__}）")
                                return parsed
                            except json.JSONDecodeError:
                                pass
                    
                    # 方法 2：使用正則表達式提取 JSON 物件（更寬鬆的匹配）
                    import re
                    json_pattern = r'\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}'
                    matches = re.findall(json_pattern, response_text, re.DOTALL)
                    if matches:
                        # 嘗試解析每個匹配，找到第一個有效的 JSON
                        for match in matches:
                            try:
                                parsed = json.loads(match)
                                if isinstance(parsed, dict):
                                    logger.debug(f"✅ 使用正則表達式成功提取 JSON")
                                    return parsed
                            except json.JSONDecodeError:
                                continue
                
                # 如果直接解析失敗，嘗試提取 JSON 部分
                logger.debug(f"📋 嘗試從回應中提取 JSON 部分")
                # 先嘗試提取字典格式的 JSON
                start_idx = response_text.find("{")
                end_idx = response_text.rfind("}")
                if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
                    json_str = response_text[start_idx:end_idx+1]
                    try:
                        parsed = json.loads(json_str)
                        logger.debug(f"✅ 成功從回應中提取 JSON（類型: {type(parsed).__name__}）")
                        return parsed
                    except json.JSONDecodeError:
                        pass
                
                # 如果沒有找到字典，嘗試提取列表格式的 JSON
                start_idx = response_text.find("[")
                end_idx = response_text.rfind("]")
                if start_idx != -1 and end_idx != -1 and end_idx > start_idx:
                    json_str = response_text[start_idx:end_idx+1]
                    try:
                        parsed = json.loads(json_str)
                        logger.debug(f"✅ 成功從回應中提取 JSON 列表（類型: {type(parsed).__name__}）")
                        return parsed
                    except json.JSONDecodeError:
                        pass
                
                # 所有方法都失敗，記錄錯誤
                logger.warning(f"⚠️  JSON 解析失敗: {first_error}")
                logger.debug(f"   原始回應（前 500 字元）: {response_text[:500] if response_text else '(空)'}")
                return None
                
        except Exception as e:
            logger.warning(f"⚠️  解析 JSON 時發生未預期錯誤: {e}")
            logger.debug(f"   原始回應（前 200 字元）: {response_text[:200] if response_text else '(空)'}")
            return None
    
    def analyze_user_comments(self, user_name: str, combined_content: str, 
                             target: str, positive_party: str, negative_party: str,
                             output_path: str, log_path: str, max_retries: int = 2, 
                             mode: str = "legislators", layered_comments: Dict = None) -> Dict[str, Any]:
        """
        分析單一使用者的留言內容（與 GeminiAnalyzer 介面相容）
        
        Args:
            user_name: 使用者名稱
            combined_content: 合併後的留言內容
            target: 目標（立委名稱）
            positive_party: 正面政黨
            negative_party: 負面政黨
            output_path: 輸出檔案路徑（保留相容性，但可能不使用）
            log_path: 日誌檔案路徑（保留相容性，但可能不使用）
            max_retries: 最大重試次數
            mode: 分析模式
            layered_comments: 分層留言結構（可選）
            
        Returns:
            分析結果字典
        """
        try:
            # 建立提示詞（支援分層留言結構）
            prompt = self.build_prompt(combined_content, user_name, target, positive_party, negative_party, mode, layered_comments)
            
            # 呼叫 Ollama
            response_text = self.call_ollama(prompt, max_retries)
            
            if not response_text:
                return {
                    "user_name": user_name,
                    "Label": None,
                    "Emotion": None,
                    "error": "Ollama API 無回應"
                }
            
            # 解析 JSON
            result = self.parse_json_response(response_text)
            
            if not result:
                logger.warning(f"⚠️  用戶 {user_name} 無法解析 JSON 回應")
                logger.debug(f"   回應內容（前 200 字元）: {response_text[:200] if response_text else '(空)'}")
                return {
                    "user_name": user_name,
                    "Label": None,
                    "Emotion": None,
                    "error": "無法解析 JSON 回應"
                }
            
            # 檢查 result 類型：如果是列表，取第一個元素
            if isinstance(result, list):
                if len(result) > 0:
                    logger.debug(f"📋 用戶 {user_name} 的 JSON 回應是列表格式，使用第一個元素（這是正常的）")
                    result = result[0]
                else:
                    logger.warning(f"⚠️  用戶 {user_name} 的 JSON 回應是空列表")
                    return {
                        "user_name": user_name,
                        "Label": None,
                        "Emotion": None,
                        "error": "JSON 回應是空列表"
                    }
            
            # 確保 result 是字典類型
            if not isinstance(result, dict):
                logger.error(f"❌ 用戶 {user_name} 的 JSON 回應格式錯誤（類型: {type(result)}）")
                logger.debug(f"   回應內容: {response_text[:200]}...")
                return {
                    "user_name": user_name,
                    "Label": None,
                    "Emotion": None,
                    "error": f"JSON 回應格式錯誤（期望 dict，實際 {type(result).__name__}）"
                }
            
            # 標準化結果格式（與 Gemini 相同）
            label = result.get("Label", "")
            emotion = result.get("Emotion", "")
            
            # 驗證 Label 和 Emotion 是否存在
            if not label:
                logger.debug(f"⚠️  用戶 {user_name} 的 Label 為空（可能是模型回應格式問題）")
            if not emotion:
                logger.debug(f"⚠️  用戶 {user_name} 的 Emotion 為空（可能是模型回應格式問題）")
            
            # 如果 Label 或 Emotion 為空，標記為錯誤（但不中斷處理）
            if not label and not emotion:
                return {
                    "user_name": user_name,
                    "Label": None,
                    "Emotion": None,
                    "error": "Label 和 Emotion 都為空"
                }
            elif not label:
                return {
                    "user_name": user_name,
                    "Label": None,
                    "Emotion": emotion.lower() if emotion else None,
                    "error": "Label 為空"
                }
            elif not emotion:
                return {
                    "user_name": user_name,
                    "Label": label.upper() if label else None,
                    "Emotion": None,
                    "error": "Emotion 為空"
                }
            
            return {
                "user_name": user_name,
                "Label": label.upper() if label else None,
                "Emotion": emotion.lower() if emotion else None,
                "error": None
            }
            
        except Exception as e:
            logger.error(f"分析用戶 {user_name} 時發生錯誤: {e}")
            return {
                "user_name": user_name,
                "Label": None,
                "Emotion": None,
                "error": str(e)
            }
    
    def _process_single_user(self, user_name: str, user_info: Dict[str, Any],
                             legislator_name: str, positive_party: str, negative_party: str,
                             mode: str) -> Dict[str, Any]:
        """
        處理單一用戶（用於批次內部的多執行緒處理）
        
        Args:
            user_name: 用戶名稱
            user_info: 用戶資訊
            legislator_name: 立委名稱或事件名稱
            positive_party: 正面政黨
            negative_party: 負面政黨
            mode: 分析模式
            
        Returns:
            分析結果字典
        """
        try:
            combined_content = user_info.get("combined_content", "")
            
            if not combined_content or not combined_content.strip():
                logger.debug(f"⚠️  用戶 {user_name} 的留言內容為空，跳過")
                return None
            
            # 🔥 在分析時構建分層結構（延遲構建，避免在載入時查詢 MongoDB）
            layered_comments = None
            comments_history = user_info.get("comments_history", [])
            if comments_history:
                layered_comments = self._build_layered_from_comments_history(comments_history, legislator_name)
            
            # 分析用戶留言
            result = self.analyze_user_comments(
                user_name=user_name,
                combined_content=combined_content,
                target=legislator_name,
                positive_party=positive_party,
                negative_party=negative_party,
                output_path="",  # 不使用
                log_path="",  # 不使用
                mode=mode,
                layered_comments=layered_comments  # 傳入分層留言結構
            )
            
            # 🔥 即時更新 MongoDB（與 Gemini 相同邏輯）
            if result.get("error") is None and result.get("Label"):
                # 獲取該用戶的所有 doc_id
                doc_ids = user_info.get("doc_ids", [])
                if not doc_ids and user_info.get("doc_id"):
                    doc_ids = [user_info.get("doc_id")]
                
                # 立即更新所有相關記錄
                if doc_ids:
                    self._update_mongodb_immediately(
                        doc_ids=doc_ids,
                        user_name=user_name,
                        target=legislator_name,
                        label=result.get("Label"),
                        emotion=result.get("Emotion")
                    )
            
            # 更新進度
            with self.progress_lock:
                self.total_processed += 1
                if self.total_processed % 100 == 0:
                    logger.info(f"📊 已處理: {self.total_processed} 個用戶（失敗: {self.total_failed}）")
            
            return result
            
        except Exception as e:
            logger.error(f"❌ 處理用戶 {user_name} 時發生錯誤: {e}")
            with self.progress_lock:
                self.total_failed += 1
            return {
                "user_name": user_name,
                "Label": None,
                "Emotion": None,
                "error": str(e)
            }
    
    def _process_batch_users(self, batch_index: int, batch_users: Dict[tuple, Dict],
                            positive_party: str, negative_party: str, mode: str) -> List[Dict]:
        """
        處理一批用戶（不分立委，統一處理）
        
        Args:
            batch_index: 批次索引
            batch_users: 批次用戶資料（key: (user_name, target), value: user_info）
            positive_party: 正面政黨
            negative_party: 負面政黨
            mode: 分析模式
            
        Returns:
            List[Dict]: 分析結果列表
        """
        results = []
        
        # 🔥 批次內部使用多執行緒處理用戶
        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            futures = {}
            for user_key, user_info in batch_users.items():
                user_name = user_info["user_name"]
                target = user_info["target"]
                
                future = executor.submit(
                    self._process_single_user,
                    user_name,
                    user_info,
                    target,  # 傳入 target，用於構建提示詞
                    positive_party,
                    negative_party,
                    mode
                )
                futures[future] = user_key
            
            # 收集結果
            for future in as_completed(futures):
                user_key = futures[future]
                try:
                    result = future.result()
                    if result is not None:
                        results.append(result)
                except Exception as e:
                    user_name = batch_users[user_key]["user_name"]
                    logger.error(f"❌ 用戶 {user_name} 處理失敗: {e}")
                    with self.progress_lock:
                        self.total_failed += 1
        
        # 🔥 按 target 分組儲存臨時檔案（因為 merge_temp_results 需要按 target 讀取）
        target_results = {}
        for result in results:
            # 從 user_info 中獲取 target（結果中沒有 target）
            # 需要從 batch_users 中查找
            user_name = result.get("user_name", "")
            target = None
            for user_key, user_info in batch_users.items():
                if user_info["user_name"] == user_name:
                    target = user_info["target"]
                    break
            
            if target:
                if target not in target_results:
                    target_results[target] = []
                target_results[target].append(result)
        
        # 儲存臨時檔案（按 target 分組）
        for target, target_result_list in target_results.items():
            # 找到該 target 的第一個批次索引（簡單使用 batch_index）
            temp_file = os.path.join(self.temp_dir, f"{target}_batch_{batch_index}.json")
            append_json_data(temp_file, target_result_list)
        
        logger.info(f"✅ 批次 {batch_index} 完成: {len(results)} 個用戶")
        return results
    
    def run_batch(self, batch_index: int, batch_data: Dict[str, Any],
                  legislator_name: str, positive_party: str, negative_party: str, 
                  mode: str = "legislators") -> bool:
        """
        執行單一批次的處理（批次內部使用多執行緒）
        支援即時更新 MongoDB（與 Gemini 相同邏輯）
        
        🔥 優化：批次內部也使用多執行緒處理用戶，大幅提升速度
        
        Args:
            batch_index: 批次索引
            batch_data: 批次資料
            legislator_name: 立委名稱或事件名稱
            positive_party: 正面政黨
            negative_party: 負面政黨
            mode: 分析模式（legislators, events, politician）
            
        Returns:
            是否成功
        """
        try:
            users = batch_data.get("users", {})
            temp_file = os.path.join(self.temp_dir, f"{legislator_name}_batch_{batch_index}.json")
            
            results = []
            
            # 🔥 批次內部也使用多執行緒處理用戶（大幅提升速度）
            # 使用與外部相同的 max_workers，確保充分利用並行能力
            with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
                futures = {}
                for user_name, user_info in users.items():
                    future = executor.submit(
                        self._process_single_user,
                        user_name,
                        user_info,
                        legislator_name,
                        positive_party,
                        negative_party,
                        mode
                    )
                    futures[future] = user_name
                
                # 收集結果
                for future in as_completed(futures):
                    user_name = futures[future]
                    try:
                        result = future.result()
                        if result is not None:
                            results.append(result)
                    except Exception as e:
                        logger.error(f"❌ 用戶 {user_name} 處理失敗: {e}")
                        with self.progress_lock:
                            self.total_failed += 1
            
            # 儲存批次結果（保留用於備份和合併）
            if results:
                append_json_data(temp_file, results)
            
            logger.info(f"✅ 批次 {batch_index} 完成: {len(results)} 個用戶")
            return True
            
        except Exception as e:
            logger.error(f"❌ 批次 {batch_index} 處理失敗: {e}")
            import traceback
            logger.error(traceback.format_exc())
            with self.progress_lock:
                self.total_failed += len(batch_data.get("users", {}))
            return False
    
    def split_user_batches(self, user_data: Dict[str, Any], size: int) -> List[Dict[str, Any]]:
        """將用戶資料分割成批次"""
        users = user_data.get("users", {})
        user_list = list(users.items())
        
        batches = []
        for i in range(0, len(user_list), size):
            batch_users = dict(user_list[i:i+size])
            batches.append({"users": batch_users})
        
        return batches
    
    def analyze_legislator_emotions(self, legislator_name: str, user_data: Dict[str, Any], 
                                   positive_party: str = "國民黨", negative_party: str = "民進黨",
                                   batch_size: int = 1000, mode: str = "legislators") -> bool:
        """
        分析立委或事件的情感（與 GeminiAnalyzer 介面相容）
        
        Args:
            legislator_name: 立委名稱或事件名稱
            user_data: 用戶資料
            positive_party: 正面政黨
            negative_party: 負面政黨
            batch_size: 批次大小
            mode: 分析模式（legislators, events, politician）
            
        Returns:
            是否成功
        """
        try:
            logger.info(f"🧠 開始分析 {legislator_name} 的情感（使用 Ollama 本地模型，模式: {mode}）...")
            
            # 檢查用戶資料
            users = user_data.get("users", {})
            if not users:
                logger.warning(f"⚠️  {legislator_name} 沒有用戶資料")
                return False
            
            # 過濾掉留言內容為空的用戶
            valid_users = {}
            for user_name, user_info in users.items():
                combined_content = user_info.get("combined_content", "")
                if combined_content and combined_content.strip():
                    valid_users[user_name] = user_info
                else:
                    logger.debug(f"⚠️  用戶 {user_name} 的留言內容為空，跳過")
            
            if not valid_users:
                logger.warning(f"⚠️  {legislator_name} 沒有有效的用戶資料（所有用戶的留言內容都為空）")
                return False
            
            logger.info(f"📊 有效用戶數: {len(valid_users)} / {len(users)}")
            
            # 重置進度
            with self.progress_lock:
                self.total_processed = 0
                self.total_failed = 0
            
            # 分割成批次
            valid_user_data = {"users": valid_users}
            batches = self.split_user_batches(valid_user_data, batch_size)
            logger.info(f"📦 分割成 {len(batches)} 個批次（每批次 {batch_size} 個用戶）")
            
            # 多執行緒處理所有批次
            with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
                futures = []
                for batch_index, batch_data in enumerate(batches):
                    future = executor.submit(
                        self.run_batch,
                        batch_index,
                        batch_data,
                        legislator_name,
                        positive_party,
                        negative_party,
                        mode
                    )
                    futures.append(future)
                
                # 等待所有批次完成
                for future in as_completed(futures):
                    try:
                        future.result()
                    except Exception as e:
                        logger.error(f"❌ 批次處理失敗: {e}")
            
            logger.info(f"✅ {legislator_name} 情感分析完成！")
            logger.info(f"  - 總處理: {self.total_processed} 個用戶")
            logger.info(f"  - 失敗: {self.total_failed} 個用戶")
            return True
            
        except Exception as e:
            logger.error(f"❌ {legislator_name} 情感分析失敗: {e}")
            return False
    
    def merge_temp_results(self, target: str, target_type: str = "legislator") -> bool:
        """
        合併臨時結果檔案（與 GeminiAnalyzer 介面相容）
        
        參數：
        - target: 目標名稱（立委、事件或政治人物）
        - target_type: 目標類型（legislator, event, politician）
        """
        try:
            temp_files = [f for f in os.listdir(self.temp_dir) 
                         if f.startswith(f"{target}_batch_") and f.endswith(".json")]
            
            if not temp_files:
                logger.warning(f"⚠️  沒有找到 {target} 的臨時結果檔案")
                return False
            
            all_results = []
            for temp_file in temp_files:
                file_path = os.path.join(self.temp_dir, temp_file)
                results = read_json_file(file_path)
                if results:
                    all_results.extend(results)
            
            # 儲存最終結果 - 按 target_type 分類儲存（與 gemini_analyzer.py 一致）
            safe_target_name = target.replace(" ", "_").replace("/", "_")
            target_type_dir = os.path.join(self.final_data_dir, target_type)
            os.makedirs(target_type_dir, exist_ok=True)
            final_file = os.path.join(target_type_dir, f"{safe_target_name}_使用者分析.json")
            append_json_data(final_file, all_results)
            
            logger.info(f"✅ 合併完成: {len(all_results)} 筆結果")
            logger.info(f"📁 儲存位置: {final_file}")
            return True
            
        except Exception as e:
            logger.error(f"❌ 合併結果失敗: {e}")
            return False
    
    def analyze_mongodb_records(self, targets: List[str] = None, target_type: str = "legislator",
                               positive_party: str = "國民黨", negative_party: str = "民進黨",
                               batch_size: int = 1000) -> bool:
        """
        分析 MongoDB 中的記錄（與 GeminiAnalyzer 介面相容）
        
        🔥 優化：不再按立委分開處理，所有用戶一起處理，提高並行度
        
        Args:
            targets: 目標列表（可選，用於過濾）
            target_type: 目標類型
            positive_party: 正面政黨
            negative_party: 負面政黨
            batch_size: 批次大小
            
        Returns:
            是否成功
        """
        try:
            # 🔥 優化：一次查詢所有需要分析的用戶，不分立委
            # 查詢條件：需要重新分析 或 情感標籤/情緒為空或不存在 或 非標準值
            valid_sentiments = {"POSITIVE", "NEGATIVE", "NEUTRAL"}
            base_query = {
                "target_type": target_type
            }
            
            # 如果指定了 targets，加入過濾條件
            if targets:
                base_query["target"] = {"$in": targets}
            
            query = {
                **base_query,
                "$or": [
                    {"need_reRun": True},
                    {"need_reRun": {"$exists": False}},  # 新插入的資料可能沒有這個欄位
                    {"情感標籤": {"$in": [None, ""]}},
                    {"情感標籤": {"$exists": False}},  # 新插入的資料可能沒有這個欄位
                    {"情感標籤": {"$nin": list(valid_sentiments)}},  # 非標準值（如 UNKNOWN, Failed 等）
                    {"情緒": {"$in": [None, ""]}},
                    {"情緒": {"$exists": False}}  # 新插入的資料可能沒有這個欄位
                ]
            }
            
            # 先統計總數
            total_count = self.crawler_data_collection.count_documents(base_query)
            query_count = self.crawler_data_collection.count_documents(query)
            logger.info(f"📊 {target_type} 總記錄數: {total_count}，符合查詢條件: {query_count}")
            
            # 🔥 一次載入所有需要分析的用戶（不分立委）
            # 使用 batch_size 和 max_time_ms 避免 cursor 超時（處理大量數據時）
            all_users_data = {}  # key: (user_name, target), value: user_info
            processed_docs = 0
            empty_content_count = 0
            
            # 🔥 使用 batch_size 和 no_cursor_timeout 避免 cursor 超時
            # batch_size: 每次從 MongoDB 獲取 1000 條記錄
            # no_cursor_timeout: 禁用 cursor 超時（處理大量數據時必需）
            logger.info(f"🔄 開始遍歷 {query_count} 筆記錄，載入用戶資料...")
            cursor = self.crawler_data_collection.find(query, no_cursor_timeout=True).batch_size(1000).max_time_ms(3600000)
            try:
                # 🔥 添加進度日誌，每處理 10000 筆記錄輸出一次
                progress_interval = 10000
                last_log_time = time.time()
                start_time = time.time()
                
                for doc in cursor:
                    processed_docs += 1
                    
                    # 🔥 每處理一定數量的記錄就輸出進度
                    if processed_docs % progress_interval == 0:
                        elapsed = time.time() - last_log_time
                        total_elapsed = time.time() - start_time
                        rate = progress_interval / elapsed if elapsed > 0 else 0
                        progress_pct = (processed_docs / query_count * 100) if query_count > 0 else 0
                        eta_seconds = (query_count - processed_docs) / rate if rate > 0 else 0
                        eta_minutes = eta_seconds / 60
                        logger.info(f"📊 已處理 {processed_docs}/{query_count} 筆記錄（{progress_pct:.1f}%，{rate:.1f} 筆/秒），有效用戶數: {len(all_users_data)}，預計剩餘時間: {eta_minutes:.1f} 分鐘")
                        last_log_time = time.time()
                    
                    user_name = doc.get("user_name", "")
                    target = doc.get("target", "")
                    if not user_name or not target:
                        continue
                    
                    # 🔥 使用 (user_name, target) 作為唯一鍵，因為同一用戶可能針對不同立委
                    user_key = (user_name, target)
                    
                    # 🔥 收集用戶的所有留言（統一使用 comments_history 格式）
                    combined_content = ""
                    
                    # 從 comments_history 中提取所有內容
                    comments_history = doc.get("comments_history", [])
                    if comments_history:
                        # 從 comments_history 中提取所有內容
                        all_contents = [c.get('content', '').strip() for c in comments_history if c.get('content')]
                        combined_content = "\n---\n".join(all_contents) if all_contents else ""
                        
                        # 🔥 延遲構建分層結構：先快速載入數據，分層結構在分析時再構建
                        # 這樣可以避免在載入時對每筆記錄都查詢 MongoDB
                    
                    if not combined_content or not combined_content.strip():
                        empty_content_count += 1
                        logger.debug(f"⚠️  用戶 {user_name} ({target}) 沒有留言內容，跳過")
                        continue
                    
                    if user_key not in all_users_data:
                        all_users_data[user_key] = {
                            "user_name": user_name,
                            "target": target,
                            "combined_content": combined_content,
                            "comments_history": comments_history,  # 保存原始 comments_history，用於後續構建分層結構
                            "doc_id": doc.get("_id"),
                            "doc_ids": [doc.get("_id")]
                        }
                    else:
                        # 合併同一用戶（同一立委）的多筆留言
                        all_users_data[user_key]["combined_content"] += "\n---\n" + combined_content
                        # 合併 comments_history
                        if comments_history:
                            if "comments_history" not in all_users_data[user_key]:
                                all_users_data[user_key]["comments_history"] = []
                            all_users_data[user_key]["comments_history"].extend(comments_history)
                        # 記錄所有相關的 doc_id
                        all_users_data[user_key]["doc_ids"].append(doc.get("_id"))
            finally:
                # 確保關閉 cursor，釋放資源
                try:
                    cursor.close()
                except:
                    pass
            
            logger.info(f"📊 處理了 {processed_docs} 筆記錄，有效用戶數: {len(all_users_data)}，空內容: {empty_content_count}")
            
            if not all_users_data:
                logger.warning(f"⚠️  沒有需要分析的用戶（查詢條件可能太嚴格）")
                return True
            
            # 🔥 根據 target_type 決定 mode
            if target_type == "event":
                mode = "events"
            elif target_type == "politician":
                mode = "politician"
            else:
                mode = "legislators"
            
            # 🔥 轉換為舊格式（為了兼容 analyze_legislator_emotions）
            # 但我們需要修改 analyze_legislator_emotions 來處理多個 target
            # 或者直接在這裡處理所有用戶，不分立委
            
            # 🔥 直接處理所有用戶，不分立委，統一分批次處理
            logger.info(f"📊 找到 {len(all_users_data)} 個需要分析的用戶（模式: {mode}），將一起分批次處理")
            
            # 🔥 優化：直接使用 all_users_data，避免不必要的複製
            # 分割成批次（不分立委，所有用戶一起分批次）
            user_list = list(all_users_data.items())
            batches = []
            for i in range(0, len(user_list), batch_size):
                batch_users = dict(user_list[i:i+batch_size])
                batches.append(batch_users)
            
            logger.info(f"📦 分割成 {len(batches)} 個批次（每批次 {batch_size} 個用戶）")
            
            # 🔥 優化：限制並行批次數量，避免創建過多執行緒
            # 使用較小的並行度處理批次，因為每個批次內部已經是多執行緒的
            max_concurrent_batches = min(len(batches), max(1, self.max_workers // 2))
            logger.info(f"🔄 將使用 {max_concurrent_batches} 個並行批次（每個批次內部使用 {self.max_workers} 個執行緒）")
            
            # 🔥 多執行緒處理所有批次（不分立委）
            with ThreadPoolExecutor(max_workers=max_concurrent_batches) as executor:
                futures = []
                for batch_index, batch_users in enumerate(batches):
                    # 提交批次任務
                    future = executor.submit(
                        self._process_batch_users,
                        batch_index, batch_users, positive_party, negative_party, mode
                    )
                    futures.append((future, batch_index))
                
                # 等待所有批次完成，並顯示進度
                completed_batches = 0
                for future, batch_index in as_completed(futures):
                    try:
                        batch_results = future.result()
                        completed_batches += 1
                        logger.info(f"✅ 批次進度: {completed_batches}/{len(batches)} 完成")
                        # 批次結果已經在 _process_batch_users 中即時更新 MongoDB
                    except Exception as e:
                        logger.error(f"❌ 批次 {batch_index} 處理失敗: {e}")
                        completed_batches += 1
            
            # 🔥 按 target 分組結果，用於合併臨時檔案
            # 收集所有唯一的 target
            unique_targets = set()
            for user_key, user_info in all_users_data.items():
                unique_targets.add(user_info["target"])
            
            # 合併臨時檔案（按 target 分組）
            for target in unique_targets:
                self.merge_temp_results(target, target_type=target_type)
            
            return True
            
        except Exception as e:
            logger.error(f"❌ 分析 MongoDB 記錄失敗: {e}")
            return False
    
    def _update_mongodb_immediately(self, doc_ids: List, user_name: str, target: str, 
                                    label: str, emotion: str) -> bool:
        """
        即時更新 MongoDB（與 Gemini 相同邏輯）
        每個用戶分析完成後立即更新，而不是等待所有批次完成
        
        🔒 線程安全說明：
        - MongoDB 的 update_many 操作是原子性的，支援並發更新
        - 每個用戶的 doc_ids 是獨立的，不會互相衝突
        - 即使多個執行緒同時更新同一個用戶，MongoDB 會正確處理（最後寫入獲勝）
        
        Args:
            doc_ids: 要更新的文檔 ID 列表
            user_name: 用戶名稱
            target: 目標（立委或事件名稱）
            label: 情感標籤
            emotion: 情緒
            
        Returns:
            是否成功
        """
        try:
            if not doc_ids or not label:
                return False
            
            # 🔒 MongoDB update_many 是原子操作，支援並發更新
            # 即使多個執行緒同時更新，MongoDB 會正確處理
            update_result = self.crawler_data_collection.update_many(
                {
                    "_id": {"$in": doc_ids},
                    "user_name": user_name,
                    "target": target
                },
                {
                    "$set": {
                        "情感標籤": label,
                        "情緒": emotion,
                        "need_reRun": False,
                        "updated_at": datetime.now()
                    }
                }
            )
            
            if update_result.modified_count > 0:
                logger.debug(f"✅ 即時更新 MongoDB: {user_name} ({update_result.modified_count} 筆記錄)")
                return True
            else:
                logger.debug(f"⚠️  即時更新 MongoDB: {user_name} (沒有記錄被更新)")
                return False
                
        except Exception as e:
            logger.warning(f"⚠️  即時更新 MongoDB 失敗 ({user_name}): {e}")
            return False
    
    def _update_mongodb_results(self, target: str):
        """
        批次更新 MongoDB 中的分析結果（備用方法）
        注意：現在主要使用即時更新，此方法僅作為備份
        """
        try:
            temp_files = [f for f in os.listdir(self.temp_dir) 
                         if f.startswith(f"{target}_batch_") and f.endswith(".json")]
            
            if not temp_files:
                logger.debug(f"📋 {target} 沒有臨時結果檔案（可能已即時更新）")
                return
            
            updated_count = 0
            for temp_file in temp_files:
                file_path = os.path.join(self.temp_dir, temp_file)
                results = read_json_file(file_path)
                
                for result in results:
                    user_name = result.get("user_name", "")
                    label = result.get("Label", "")
                    emotion = result.get("Emotion", "")
                    
                    if not user_name or not label:
                        continue
                    
                    # 更新 MongoDB（更新所有需要更新的記錄，包括非標準值）
                    # 標準情感標籤值
                    valid_sentiments = {"POSITIVE", "NEGATIVE", "NEUTRAL"}
                    update_result = self.crawler_data_collection.update_many(
                        {
                            "user_name": user_name, 
                            "target": target,
                            "$or": [
                                {"情感標籤": {"$in": [None, ""]}},
                                {"情感標籤": {"$exists": False}},
                                {"情感標籤": {"$nin": list(valid_sentiments)}},  # 非標準值（如 UNKNOWN, Failed 等）
                                {"need_reRun": True}
                            ]
                        },
                        {
                            "$set": {
                                "情感標籤": label,
                                "情緒": emotion,
                                "need_reRun": False,
                                "updated_at": datetime.now()
                            }
                        }
                    )
                    updated_count += update_result.modified_count
            
            if updated_count > 0:
                logger.info(f"✅ {target} MongoDB 批次更新完成: {updated_count} 筆記錄")
            else:
                logger.debug(f"📋 {target} MongoDB 無需更新（可能已即時更新）")
            
        except Exception as e:
            logger.error(f"❌ 批次更新 MongoDB 失敗: {e}")
    
    def close(self):
        """關閉連接"""
        if self.mongo_client:
            self.mongo_client.close()
            logger.info("✅ MongoDB 連接已關閉")


# 測試用主函數
if __name__ == "__main__":
    analyzer = OllamaAnalyzer(base_dir=".")
    
    # 測試分析
    test_result = analyzer.analyze_user_comments(
        user_name="測試用戶",
        combined_content="加油！支持你！",
        target="徐巧芯",
        positive_party="國民黨",
        negative_party="民進黨",
        output_path="",
        log_path="",
        mode="legislators"
    )
    
    print(f"測試結果: {test_result}")

