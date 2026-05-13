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
from pathlib import Path
import pymongo
from pymongo import MongoClient
from crawler.pipeline.json_utils import append_json_data, read_json_file
from datetime import datetime
import multiprocessing
try:
    from crawler.pipeline.paths import resolve_crawler_layout
except ImportError:
    from pipeline.paths import resolve_crawler_layout

# ChromaDB RAG 系統（可選，需要安裝 chromadb）
try:
    import chromadb
    from chromadb.utils import embedding_functions
    CHROMADB_AVAILABLE = True
except ImportError:
    CHROMADB_AVAILABLE = False

# 獲取專案根目錄
PIPELINE_DIR = Path(__file__).resolve().parent
CRAWLER_ROOT = PIPELINE_DIR.parent
BACKEND_ROOT = CRAWLER_ROOT.parent
PROJECT_ROOT = BACKEND_ROOT.parent

# 設置日誌
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

class OllamaAnalyzer:
    """Ollama 情感分析器（本地模型）"""
    
    def __init__(self, base_dir=".", model_name: str = "qwen2.5:14b", max_workers: int = None, use_rag: bool = True):
        self.base_dir, self.crawler_dir, _ = resolve_crawler_layout(base_dir)
        self.model_name = model_name
        self.ollama_base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
        self.use_rag = use_rag and CHROMADB_AVAILABLE
        
        # ChromaDB RAG 系統初始化（可選）
        self.rag_collection = None
        if self.use_rag:
            self._init_rag_system()
        
        self.temp_dir = os.path.join(self.crawler_dir, "temp")
        self.final_data_dir = os.path.join(self.crawler_dir, "processed", "final_data")
        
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
        logger.info(f"  - 模型: {self.model_name} (🔥 生產環境推薦：Qwen2.5-14B)")
        logger.info(f"  - Ollama 服務: {self.ollama_base_url}")
        logger.info(f"  - 最大並行數: {self.max_workers}")
        logger.info(f"  - 批次大小: {self.batch_size}")
        logger.info(f"  - RAG 系統: {'啟用' if self.use_rag else '關閉'}")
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
    
    def _init_rag_system(self):
        """初始化 ChromaDB RAG 系統（升級至 BGE-M3）"""
        if not CHROMADB_AVAILABLE:
            logger.warning("⚠️ ChromaDB 未安裝，RAG 功能將被禁用。安裝方式：pip install chromadb sentence-transformers")
            self.use_rag = False
            return
        
        try:
            # 🔥 升級至 BGE-M3 Embedding（支援 Dense + Sparse + Multi-vector）
            try:
                from sentence_transformers import SentenceTransformer
                model_name = "BAAI/bge-m3"
                self.embedding_model = SentenceTransformer(model_name)
                
                # 🔥 創建包裝類，讓它符合 ChromaDB 的接口
                # 使用 __getattr__ 來同時支持 name 作為屬性和方法
                class BGE_M3_EmbeddingFunction:
                    def __init__(self, model):
                        self.model = model
                        self._name = "BAAI/bge-m3"  # 存儲名稱
                    
                    def __getattr__(self, name):
                        """動態屬性訪問，支持 name 作為屬性和方法"""
                        if name == "name":
                            # 返回一個可調用的對象，同時也可以作為屬性訪問
                            class NameCallable:
                                def __init__(self, value):
                                    self.value = value
                                
                                def __call__(self):
                                    return self.value
                                
                                def __str__(self):
                                    return self.value
                                
                                def __eq__(self, other):
                                    return str(self) == str(other)
                            
                            return NameCallable(self._name)
                        raise AttributeError(f"'{self.__class__.__name__}' object has no attribute '{name}'")
                    
                    def __call__(self, input):
                        """
                        ChromaDB 0.4.16+ 接口：參數名必須為 'input'
                        注意：在函數作用域內，參數名 'input' 會覆蓋內建的 input() 函數，這是允許的
                        """
                        # ChromaDB 可能會傳入單個字符串或列表
                        if isinstance(input, str):
                            input = [input]
                        # 使用 dense 向量（normalize_embeddings=True 提升檢索效果）
                        embeddings = self.model.encode(
                            input, 
                            normalize_embeddings=True,
                            show_progress_bar=False
                        )
                        return embeddings.tolist() if hasattr(embeddings, 'tolist') else embeddings
                    
                    def embed_query(self, input):
                        """
                        ChromaDB 查詢接口：用於查詢時的 embedding
                        參數名必須為 'input' 以匹配 ChromaDB 的調用方式
                        """
                        # 處理單個字符串或列表
                        if isinstance(input, str):
                            input = [input]
                        # 使用 dense 向量（normalize_embeddings=True 提升檢索效果）
                        embeddings = self.model.encode(
                            input,
                            normalize_embeddings=True,
                            show_progress_bar=False
                        )
                        return embeddings.tolist() if hasattr(embeddings, 'tolist') else embeddings
                
                emb_fn = BGE_M3_EmbeddingFunction(self.embedding_model)
                logger.info(f"✅ 已升級至 BGE-M3 Embedding 系統")
            except ImportError:
                logger.warning("⚠️ sentence-transformers 未安裝，使用預設 MiniLM-L12-v2")
                logger.warning("💡 升級建議：pip install -U sentence-transformers")
                emb_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
                    model_name="paraphrase-multilingual-MiniLM-L12-v2"
                )
            except Exception as e:
                logger.warning(f"⚠️ BGE-M3 載入失敗，回退至 MiniLM-L12-v2: {e}")
                emb_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
                    model_name="paraphrase-multilingual-MiniLM-L12-v2"
                )
            
            # RAG 資料庫放在 backend/ 目錄下，方便與 gemini_analyzer.py 共享
            rag_path = CRAWLER_ROOT / "rag_memory"
            rag_path.mkdir(parents=True, exist_ok=True)
            client = chromadb.PersistentClient(path=str(rag_path))
            
            # 🔥 使用 BGE-M3 時，建議使用新 collection 名稱避免污染舊數據
            collection_name = "political_stance_fixes_bge_m3"
            
            # 🔥 如果 collection 已存在但使用不同的 embedding function，先刪除再創建
            try:
                existing_collection = client.get_collection(name=collection_name)
                # 檢查 embedding function 是否匹配（通過 metadata 或直接比較）
                # 如果名稱不匹配，刪除舊 collection
                if hasattr(existing_collection, 'metadata') and existing_collection.metadata:
                    existing_emb_name = existing_collection.metadata.get('embedding', '')
                    # 🔥 支持 name 作為方法或屬性
                    name_attr = getattr(emb_fn, 'name', None)
                    if name_attr:
                        current_emb_name = name_attr() if callable(name_attr) else str(name_attr)
                    else:
                        current_emb_name = 'unknown'
                    if existing_emb_name != current_emb_name:
                        logger.info(f"⚠️ Collection {collection_name} 已存在但使用不同的 embedding function ({existing_emb_name} vs {current_emb_name})，將重新創建")
                        client.delete_collection(name=collection_name)
            except Exception:
                # Collection 不存在，繼續創建
                pass
            
            self.rag_collection = client.get_or_create_collection(
                name=collection_name,
                embedding_function=emb_fn
            )
            logger.info(f"✅ ChromaDB RAG 系統初始化完成（Collection: {collection_name}）")
        except Exception as e:
            logger.warning(f"⚠️ ChromaDB RAG 系統初始化失敗: {e}")
            self.use_rag = False
            self.rag_collection = None
    
    def get_dynamic_few_shot(self, context: str, current_message: str, similarity_threshold: float = 0.7) -> Tuple[str, float]:
        """
        根據當前留言和上下文，從 RAG 抓取最相關的案例（v6.1：加入相似度閾值過濾）
        
        Args:
            context: 上下文
            current_message: 當前留言
            similarity_threshold: 相似度閾值（低於此值不進入 Prompt，避免誤導模型）
        
        Returns:
            Tuple[str, float]: (few_shot_text, max_similarity_score)
            - few_shot_text: 格式化的案例文本
            - max_similarity_score: 最高相似度分數（0-1），如果沒有結果則返回 0.0
        """
        if not self.use_rag or not self.rag_collection:
            return "", 0.0
        
        try:
            # 🔥 關鍵優化：使用 Context + Message 進行查詢，保持上下文關聯
            if context:
                query_text = f"{context} | {current_message}"
            else:
                query_text = current_message
            
            results = self.rag_collection.query(
                query_texts=[query_text],
                n_results=5,  # 🔥 增加查詢數量，然後過濾低相似度的
                include=['documents', 'metadatas', 'distances']
            )
            
            few_shot_text = ""
            max_similarity = 0.0
            
            if results['documents'] and len(results['documents'][0]) > 0:
                distances = results.get('distances', [[]])
                if distances and len(distances[0]) > 0:
                    # 轉換為相似度
                    similarities = [max(0.0, min(1.0, 1.0 - dist)) for dist in distances[0]]
                    max_similarity = max(similarities) if similarities else 0.0
                    
                    # 🔥 v6.1 新增：過濾低相似度案例，避免誤導模型
                    valid_cases = []
                    for idx, (doc, meta) in enumerate(zip(results['documents'][0], results['metadatas'][0])):
                        similarity = similarities[idx] if idx < len(similarities) else 0.0
                        
                        # 只使用相似度 >= threshold 的案例
                        if similarity >= similarity_threshold:
                            # 檢查是否有 Context（優先使用有 Context 的案例）
                            has_context = bool(meta.get('context', '') or meta.get('reply_history', ''))
                            valid_cases.append({
                                'doc': doc,
                                'meta': meta,
                                'similarity': similarity,
                                'has_context': has_context
                            })
                    
                    # 按相似度排序，優先使用有 Context 的案例
                    valid_cases.sort(key=lambda x: (x['has_context'], x['similarity']), reverse=True)
                    
                    # 只取前 2 個高品質案例
                    for case in valid_cases[:2]:
                        display_context = case['meta'].get('context', '') or case['meta'].get('reply_history', '')
                        display_message = case['meta'].get('message', case['doc'])
                        similarity = case['similarity']
                        
                        if display_context:
                            few_shot_text += f"案例：上下文「{display_context}」+ 留言「{display_message}」→ 標籤：{case['meta'].get('label', 'N/A')}（原因：{case['meta'].get('reason', 'N/A')}，相似度：{similarity:.3f}）\n"
                        else:
                            few_shot_text += f"案例：留言「{display_message}」→ 標籤：{case['meta'].get('label', 'N/A')}（原因：{case['meta'].get('reason', 'N/A')}，相似度：{similarity:.3f}）\n"
            
            return few_shot_text, max_similarity
        except Exception as e:
            logger.warning(f"⚠️ RAG 查詢失敗: {e}")
            return "", 0.0
    
    def save_correction(self, context: str, message: str, correct_label: str, reason: str, 
                       user_id: Optional[str] = None, confidence: Optional[float] = None):
        """
        當發現誤判時，將案例存入 RAG 資料庫（存儲 Context + Message 以保持上下文關聯）
        
        Args:
            context: 上下文
            message: 留言內容
            correct_label: 正確標籤
            reason: 判斷原因
            user_id: 用戶 ID（可選，用於多樣性檢查）
            confidence: 信心度（可選，用於記錄）
        """
        if not self.use_rag or not self.rag_collection:
            return
        
        # 🔥 資料品質檢查
        message_length = len(message.strip()) if message else 0
        
        # 短句檢查：如果字數 < 5 且信心度不足，記錄警告但不阻止（因為這是人工確認的）
        if message_length < 5 and (confidence is None or confidence < 0.98):
            logger.debug(f"⚠️ 短句警告：留言長度 {message_length} 字，信心度 {confidence}")
        
        try:
            # 🔥 v6.1 優化：提取「對象」信息，優化 RAG 存儲格式
            # 分析留言中的對象（國民黨/民進黨人物）
            target_entity = self._extract_target_entity(message, context)
            
            # 🔥 關鍵優化：將 Context + Message 拼接存儲，保持上下文關聯
            # 如果檢測到對象，加入對象標記
            if context:
                if target_entity:
                    full_text = f"[對象:{target_entity}] {context} | {message}"
                else:
                    full_text = f"{context} | {message}"
            else:
                if target_entity:
                    full_text = f"[對象:{target_entity}] {message}"
                else:
                    full_text = message
            
            # 🔥 歧義衝突檢查（在存入前再次確認）
            if self._check_ambiguity_conflict(full_text, correct_label):
                logger.warning(f"⚠️ 存入 RAG 前檢測到歧義衝突，但這是人工確認的案例，仍會存入")
            
            # 構建 Metadata（擴展版，包含更多資訊）
            metadata = {
                "label": correct_label,
                "reason": reason,
                "context": context,
                "message": message,
                "message_length": message_length,
                "context_available": bool(context),
                "target_entity": target_entity  # 🔥 v6.1 新增：對象信息
            }
            
            # 可選欄位
            if user_id:
                metadata["user_id"] = user_id
            if confidence is not None:
                metadata["confidence"] = confidence
            
            # 使用完整文本的 hash 作為 ID，避免重複
            msg_id = str(hash(full_text))
            self.rag_collection.add(
                documents=[full_text],
                metadatas=[metadata],
                ids=[msg_id]
            )
            logger.debug(f"✅ 已將案例存入 RAG: {full_text[:50]}... (標籤: {correct_label}, 長度: {message_length} 字)")
        except Exception as e:
            logger.warning(f"⚠️ RAG 儲存失敗: {e}")
    
    def _extract_target_entity(self, message: str, context: str = "") -> str:
        """
        提取留言中的目標對象（國民黨/民進黨人物）
        
        Args:
            message: 留言內容
            context: 上下文
        
        Returns:
            對象標記（如：國民黨/趙少康、民進黨/賴清德），如果無法識別則返回空字串
        """
        # 藍營人物（國民黨）
        blue_entities = ["趙少康", "韓國瑜", "傅崐萁", "羅智強", "徐巧芯", "朱立倫", "馬英九", "江啟臣", "蔣萬安", "國民黨", "藍營"]
        # 綠營人物（民進黨）
        green_entities = ["賴清德", "柯建銘", "王義川", "沈伯洋", "黃捷", "林智堅", "陳時中", "蘇貞昌", "民進黨", "綠營", "青鳥", "1450"]
        
        combined_text = f"{context} {message}".lower()
        
        # 檢查藍營人物
        for entity in blue_entities:
            if entity.lower() in combined_text:
                return f"國民黨/{entity}"
        
        # 檢查綠營人物
        for entity in green_entities:
            if entity.lower() in combined_text:
                return f"民進黨/{entity}"
        
        return ""
    
    def _check_ambiguity_conflict(self, query_text: str, current_label: str) -> bool:
        """
        檢查是否存在歧義衝突（相似案例標籤不一致）
        
        Args:
            query_text: 查詢文本（context | message）
            current_label: 當前判斷的標籤
        
        Returns:
            bool: True 表示存在歧義衝突，False 表示無衝突
        """
        if not self.use_rag or not self.rag_collection:
            return False
        
        try:
            # 檢索相似度最高的前 5 名
            results = self.rag_collection.query(
                query_texts=[query_text],
                n_results=5,
                include=['metadatas', 'distances']
            )
            
            if not results['metadatas'] or len(results['metadatas'][0]) == 0:
                return False
            
            # 統計標籤分布
            labels = []
            distances = results.get('distances', [[]])
            if distances and len(distances[0]) > 0:
                # 只考慮高相似度的案例（相似度 >= 0.70）
                for idx, meta in enumerate(results['metadatas'][0]):
                    similarity = 1.0 - distances[0][idx] if idx < len(distances[0]) else 0.0
                    if similarity >= 0.70:
                        label = meta.get('label', '')
                        if label in ['POSITIVE', 'NEGATIVE']:
                            labels.append(label)
            
            if len(labels) == 0:
                return False
            
            # 如果標籤不統一（存在衝突）
            unique_labels = set(labels)
            if len(unique_labels) > 1:
                logger.debug(f"⚠️ 檢測到歧義衝突：查詢文本相似案例標籤不一致 {unique_labels}")
                return True
            
            # 如果當前標籤與檢索結果不一致，也視為衝突
            if current_label and current_label in ['POSITIVE', 'NEGATIVE']:
                if current_label not in unique_labels:
                    logger.debug(f"⚠️ 檢測到標籤不一致：當前標籤 {current_label} 與相似案例標籤 {unique_labels} 不一致")
                    return True
            
            return False
        except Exception as e:
            logger.warning(f"⚠️ 歧義衝突檢查失敗: {e}")
            return False  # 檢查失敗時，保守處理，不自動採用
    
    def _count_similar_user_messages(self, query_text: str, user_id: Optional[str] = None, 
                                     similarity_threshold: float = 0.95) -> int:
        """
        統計同一用戶的相似留言數量（用於多樣性檢查）
        
        Args:
            query_text: 查詢文本
            user_id: 用戶 ID（可選）
            similarity_threshold: 相似度閾值
        
        Returns:
            int: 相似留言數量
        """
        if not self.use_rag or not self.rag_collection or not user_id:
            return 0
        
        try:
            # 檢索相似案例
            results = self.rag_collection.query(
                query_texts=[query_text],
                n_results=10,  # 查詢更多結果以統計
                include=['metadatas', 'distances']
            )
            
            if not results['metadatas'] or len(results['metadatas'][0]) == 0:
                return 0
            
            # 統計同一用戶的高相似度案例
            count = 0
            distances = results.get('distances', [[]])
            if distances and len(distances[0]) > 0:
                for idx, meta in enumerate(results['metadatas'][0]):
                    similarity = 1.0 - distances[0][idx] if idx < len(distances[0]) else 0.0
                    if similarity >= similarity_threshold:
                        meta_user_id = meta.get('user_id', '')
                        if meta_user_id == user_id:
                            count += 1
            
            return count
        except Exception as e:
            logger.debug(f"⚠️ 多樣性檢查失敗: {e}")
            return 0
    
    def should_auto_adopt(self, confidence: Optional[float], similarity: float, 
                          message: str = "", context: str = "", 
                          current_label: str = "", user_id: Optional[str] = None,
                          confidence_threshold: float = 0.95, similarity_threshold: float = 0.95) -> bool:
        """
        判斷是否應該自動採納（存入 RAG）- 增強版，包含語意歧義處理
        
        Args:
            confidence: 模型信心度分數 (0.0-1.0)
            similarity: RAG 相似度分數 (0.0-1.0)
            message: 當前留言內容（用於字數檢查）
            context: 上下文（用於歧義檢查）
            current_label: 當前判斷的標籤（用於衝突檢查）
            user_id: 用戶 ID（用於多樣性檢查）
            confidence_threshold: 信心度門檻（預設 0.95）
            similarity_threshold: 相似度門檻（預設 0.95）
        
        Returns:
            bool: True 表示應該自動採納，False 表示需要人工覆核
        """
        if confidence is None:
            return False
        
        # 1. 基礎條件檢查：高信心度 + 高相似度
        if confidence < confidence_threshold or similarity < similarity_threshold:
            return False
        
        # 2. 字數過濾：短句需要更高門檻
        message_length = len(message.strip()) if message else 0
        if message_length < 5:
            # 短句（< 5 字）需要極高信心度（>= 0.98）
            if confidence < 0.98:
                logger.debug(f"⚠️ 短句字數不足（{message_length} 字），信心度 {confidence:.3f} < 0.98，禁止自動採用")
                return False
        
        # 3. 歧義衝突檢查
        if message or context:
            query_text = f"{context} | {message}" if context else message
            if self._check_ambiguity_conflict(query_text, current_label):
                logger.debug(f"⚠️ 檢測到歧義衝突，禁止自動採用")
                return False
        
        # 4. 多樣性檢查：同一用戶相似留言數限制
        if user_id and message:
            query_text = f"{context} | {message}" if context else message
            similar_count = self._count_similar_user_messages(
                query_text, user_id, similarity_threshold=0.95
            )
            if similar_count >= 5:
                logger.debug(f"⚠️ 用戶 {user_id} 已有 {similar_count} 筆極度相似的留言，達到多樣性上限，禁止自動採用")
                return False
        
        # 通過所有檢查，可以自動採用
        return True
    
    def should_require_manual_review(self, confidence: Optional[float], similarity: float,
                                     low_threshold: float = 0.70, high_threshold: float = 0.85) -> bool:
        """
        判斷是否應該需要人工覆核
        
        Args:
            confidence: 模型信心度分數 (0.0-1.0)
            similarity: RAG 相似度分數 (0.0-1.0)
            low_threshold: 低信心度門檻（預設 0.70）
            high_threshold: 高信心度門檻（預設 0.85）
        
        Returns:
            bool: True 表示需要人工覆核（中低信心度），False 表示可以自動處理
        """
        if confidence is None:
            return True  # 沒有信心度，需要人工覆核
        
        # 中低信心度（0.70-0.85）→ 需要人工覆核
        if low_threshold <= confidence < high_threshold:
            return True
        
        # 低相似度 + 中等信心度 → 需要人工覆核
        if similarity < 0.85 and low_threshold <= confidence < high_threshold:
            return True
        
        return False
    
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
    
    def _extract_context_and_message(self, combined_content: str, layered_comments: Dict = None) -> Tuple[str, str]:
        """
        從分層留言中提取 context 和 current_message
        
        🔥 上下文處理邏輯：
        - 如果有分層結構（layered_comments），從中提取：前面的留言是 context，最後一則是 current_message
        - 🔥 新增：構建完整的回覆鏈（A → B → C）作為上下文
        - 如果沒有分層結構，但 combined_content 包含多條留言（用 \n---\n 分隔），最後一則是 current_message，前面的是 context
        - 如果只有一條留言，context 為空，整個內容作為 current_message
        
        Returns:
            (context, current_message)
        """
        if layered_comments:
            # 從分層結構中提取
            layer_order = ['主留言', '第一層回覆', '第二層回覆', '第三層回覆', '第四層回覆', '第五層回覆']
            all_layers = []
            for layer_key in layer_order:
                layer_comments = layered_comments.get(layer_key, [])
                if layer_comments:
                    for comment in layer_comments:
                        comment_content = comment.get('內容', '').strip()
                        if comment_content:
                            # 🔥 格式化留言，包含完整的回覆鏈
                            formatted_content = self._format_comment_with_reply_chain(comment)
                            all_layers.append(formatted_content)
            
            if all_layers:
                # 最後一則是 current_message，前面的是 context
                if len(all_layers) == 1:
                    return "", all_layers[0]
                else:
                    context = "\n---\n".join(all_layers[:-1])
                    current_message = all_layers[-1]
                    return context, current_message
        
        # 沒有分層結構，檢查 combined_content 是否包含多條留言（用 \n---\n 分隔）
        if combined_content and "---" in combined_content:
            parts = [p.strip() for p in combined_content.split("\n---\n") if p.strip()]
            if len(parts) > 1:
                # 最後一則是 current_message，前面的是 context
                context = "\n---\n".join(parts[:-1])
                current_message = parts[-1]
                return context, current_message
        
        # 只有一條留言，整個內容作為 current_message
        return "", combined_content
    
    def build_prompt(self, combined_content: str, user_name: str, target: str, 
                     positive_party: str = "國民黨", negative_party: str = "民進黨", 
                     mode: str = "legislators", layered_comments: Dict = None) -> str:
        """
        構建優化後的提示詞（v5 產線級完全體：網路黑話解碼表 + 主動/回覆留言區分 + 立場與情緒獨立判斷 + 政黨對抗邏輯）
        
        Reasoning Gate（推理邏輯門）說明：
        - 這是一個結構化的 8 步驟推理流程，採用「邏輯推理 + 案例對照」模式
        - 目的：讓模型先進行嚴密的邏輯推導，最後再參考歷史經驗（RAG）作為糾錯本
        """
        # 從分層留言中提取 context 和 current_message
        context, current_message = self._extract_context_and_message(combined_content, layered_comments)
        
        # 🔥 v5：準備 RAG 查詢文本（f-string 中不能直接使用 \n）
        combined_context = context if context else ""
        
        if mode == "legislators":
            # 🔥 v5 產線級完全體：網路黑話解碼表 + 主動/回覆留言區分 + 立場與情緒獨立判斷 + 政黨對抗邏輯
            return f"""你是一位專業的語意理解與輿情分析員。任務是根據政治留言的語意、情緒與立場，判斷其對於「立法委員 {target} 罷免案」的立場與情緒，並回傳 JSON 結果。

【分析任務】

請根據下列使用者的所有留言內容進行多維度判斷：

1. 立場判斷 (Label)：
   - NEGATIVE：支持罷免 {target}。
   - POSITIVE：反對罷免 {target}。

2. 情緒判斷 (Emotion)：從指定的八種情緒中選擇。
   ⚠️ 重要：請先獨立判斷立場，再獨立判斷情緒。兩者互不隸屬。
   - 支持者可能因罷免進度而「joy(開心)」，反對者可能因政策被抹黑而「anger(生氣)」。
   - 情緒應純粹基於文字中的能量和語氣。

【核心身分與政黨邏輯】

- 目標人物：{target} (隸屬 {positive_party})

- 關鍵邏輯：
  * 批評 {negative_party} (民進黨)、綠營、總統 (賴清德) = POSITIVE (反對罷免)
  * 支持 {positive_party} (國民黨)、{target} 本人 = POSITIVE (反對罷免)
  * 批評 {positive_party} (國民黨)、{target} 本人 = NEGATIVE (支持罷免)
  * 支持 {negative_party} (民進黨) 或其立場 = NEGATIVE (支持罷免)
  * 特別注意：若留言在回覆一個「批評民進黨」的留言且表示認同，則應判斷為 POSITIVE。
  * 強調 {positive_party} 與共產黨合作、親中者 = NEGATIVE。

【網路用語解碼表 (Slang Dictionary)】

- 挺藍/反罷免目標詞：青鳥、1450、側翼、綠共、垃圾部長、老柯、全黨80、搞分裂、青眠鳥、檢調無恥。
- 挺綠/支持罷免目標詞：小草、白營、藍白拖、巧芯下去、割草、簽名、大罷免大成功。
- 諷刺語：猥瑣慾為 (諷刺執政權力擴張)、次元切割 (嘲諷陣營甩鍋)。

【黑話權重表 (Slang Weight Table)】

以下黑話具有極高權重，出現即代表明確立場（JSON 格式）：

{{
  "極高權重_POSITIVE": {{
    "塔綠班": "100% POSITIVE - 最強標記，看到此詞必為挺藍反罷免",
    "冥浸洞": "100% POSITIVE - 最強標記，看到此詞必為挺藍反罷免",
    "萬惡綠共": "100% POSITIVE - 強烈反綠營標記",
    "青眠鳥": "POSITIVE - 罵青鳥（綠營），所以是挺藍",
    "青鳥看不懂": "POSITIVE - 嘲諷綠營，挺藍立場",
  }},
  "極高權重_NEGATIVE": {{
    "大罷免大成功": "100% NEGATIVE - 直接口號，支持罷免",
    "巧芯下去": "NEGATIVE - 明確支持罷免目標"
  }},
  "中等權重_POSITIVE": {{
    "1450": "POSITIVE - 指稱綠營網軍",
    "側翼": "POSITIVE - 指稱綠營側翼",
    "綠共": "POSITIVE - 批評綠營",
    "肥貓": "POSITIVE - 通常指綠營官員"
  }},
  "中等權重_NEGATIVE": {{
    "小草": "NEGATIVE - 指稱白營支持者",
    "藍白拖": "NEGATIVE - 嘲諷藍白合作",
    "割草": "NEGATIVE - 支持罷免行動"
  }}
}}

⚠️ 重要規則：
1. 若留言包含「塔綠班」或「冥浸洞」，100% 判斷為 POSITIVE（反對罷免）。
2. 若留言包含「大罷免大成功」，100% 判斷為 NEGATIVE（支持罷免）。
3. 其他黑話需結合上下文判斷，但權重較高。
4. 若留言包含多個黑話，以最高權重者為準。

【判讀規則強化】

- 嘲諷偵測：若出現反話、雙關語，須還原其真實立場。
- 對事不對人：若質疑「罷免行為」本身合法性 (如：浪費公帑、鬧劇、撕裂社會)，立場為 POSITIVE。
- 忽略新聞網站來源文字。

【UNKNOWN 判斷規則】

以下情況應判斷為 UNKNOWN（減少模型雜訊）：

1. 生活/無關內容：
   - 悼念藝人過世（如：悼念國哥）
   - 遊戲攻略、遊戲心得
   - 與罷免案完全無關的生活話題

2. 語意模糊且無上下文：
   - 若留言無具體主語（如：「混吃等死」），且無上下文可判斷對象，應為 UNKNOWN
   - 若留言過於簡短（如：「笑死」），且無回覆鏈上下文，應為 UNKNOWN

3. 未提及罷免案相關內容：
   - 留言完全未提及政治、罷免、立委、政黨等相關內容

⚠️ 重要：回覆類留言若無 Parent Content（回覆鏈上下文），容易誤判為 UNKNOWN。請務必檢查 <reply_interaction_context> 是否有完整上下文。

【情緒分類規則】

- anger(氣)、disgust(噁心/爛)、fear(擔憂)、surprise(震驚)、joy(太好了/爽)、trust(支持/加油)、anticipation(期待/等著瞧)、sadness(失望/心碎)。

【用戶行為證據清單】

<user_proactive_history>
(該用戶過去的主動留言，反映其一貫立場風格)
{context if context else "無主動發言紀錄"}
</user_proactive_history>

<reply_interaction_context>
(當前留言所針對的回覆對象內容，用來判斷「+1」或「反對」的對象)
⚠️ 重要：回覆類留言必須包含完整的回覆鏈（Parent Content），否則無法準確判斷立場。
例如：「笑死」若無上下文，會誤判為 UNKNOWN；但若上下文是「用這招逼白營？」，則可判斷為 POSITIVE（嘲諷白營）。
{self._get_reply_context_from_layered(layered_comments) if layered_comments else "無對話背景"}
</reply_interaction_context>

<target_message>
(當前要判斷的目標留言)
{current_message}
</target_message>

「⚠️ 注意：請以 <target_message> 為核心判斷對象，其餘 <user_proactive_history> 與 <reply_interaction_context> 僅作為釐清語意與立場背景之用途。」

【推理邏輯門 (Reasoning Gate)】

請依序進行推導，並在 Reasoning 欄位記錄 15 字內結論：

Step 1. 語意解碼：檢查留言是否包含【解碼表】或【黑話權重表】中的黑話？
   - 若出現「塔綠班」或「冥浸洞」，直接判斷為 POSITIVE（100% 權重）。
   - 若出現「大罷免大成功」，直接判斷為 NEGATIVE（100% 權重）。
   - 其他黑話需結合上下文判斷，但權重較高。

Step 2. 人格畫像：分析 <user_proactive_history>，該用戶平時反感哪個陣營？

Step 3. 關係校對：分析 <reply_interaction_context>，目標留言是認同還是反駁上文？

Step 4. 雙重否定與反諷檢測：還原「不是不...」或「做得真好(酸)」的真實意圖。

Step 5. 獨立情緒提取：文字能量屬於哪種 Emotion？(排除立場干擾)

Step 6. 最終動作檢查：留言最後是叫人「去簽名」還是「別亂搞罷免」？

Step 7. 經驗校院校對：
{self.get_dynamic_few_shot(combined_context, current_message)[0] if self.use_rag else "(無歷史經驗參考)"} (參考 RAG 歷史修正案例)

Step 8. 最終判定與信心度評估。

請回傳 JSON：
{{
  "Label": "POSITIVE" | "NEGATIVE" | "UNKNOWN",
  "Emotion": "anger" | "disgust" | "fear" | "surprise" | "joy" | "trust" | "anticipation" | "sadness",
  "Reasoning": "15字內核心理由",
  "Confidence": 0.0-1.0
}}

【信心度評分標準 (Confidence Score)】
請根據以下標準評估你的判斷信心度（0.0-1.0）：
- 0.95-1.0：極高信心度
  * 包含明確黑話標記（如「塔綠班」、「大罷免大成功」）
  * 語意清晰、立場明確、無歧義
  * 上下文完整且支持判斷
- 0.85-0.94：高信心度
  * 語意清晰、立場明確
  * 有足夠上下文支持判斷
  * 無明顯歧義或反諷
- 0.70-0.84：中等信心度
  * 語意基本清晰，但可能有輕微歧義
  * 需要依賴上下文推斷
  * 可能存在反諷或雙關語
- 0.50-0.69：低信心度
  * 語意模糊、立場不明確
  * 上下文不足或矛盾
  * 需要大量推測
- 0.0-0.49：極低信心度
  * 完全無法判斷
  * 內容與政治無關
  * 語意極度模糊

重要：直接輸出 JSON，Reasoning 嚴格限制 15 字，Confidence 必須是 0.0-1.0 之間的浮點數。"""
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
        
        🔥 優化：遞迴構建完整的回覆鏈（A → B → C），提供完整上下文
        
        Args:
            comments_history: comments_history 陣列
            target: 目標名稱（用於查詢 MongoDB）
            
        Returns:
            Dict: 分層留言結構，包含完整的回覆鏈信息
        """
        layered_comments = {
            '主留言': [],
            '第一層回覆': [],
            '第二層回覆': [],
            '第三層回覆': [],
            '第四層回覆': [],
            '第五層回覆': []
        }
        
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
            
            # 🔥 構建完整的回覆鏈（A → B → C）
            parent_comment_info = None
            reply_chain = []  # 完整的回覆鏈
            
            if reply_path:
                parent_path = reply_path[0]  # 直接父留言
                parent_user = parent_path.get('user_name', '')
                parent_comment_id = parent_path.get('comment_id')
                
                # 查詢父留言內容
                parent_content = None
                if parent_user and self.crawler_data_collection:
                    parent_content = self._fetch_parent_content_from_mongodb(
                        target=target,
                        parent_user=parent_user,
                        comment_id=parent_comment_id
                    )
                    
                    # 🔥 遞迴構建完整的回覆鏈
                    if parent_content:
                        reply_chain = self._build_reply_chain(
                            target=target,
                            parent_user=parent_user,
                            parent_comment_id=parent_comment_id,
                            max_depth=5
                        )
                        # 將直接父留言加入鏈的開頭
                        reply_chain.insert(0, {
                            '用戶': parent_user,
                            '內容': parent_content
                        })
                
                parent_comment_info = {
                    '用戶': parent_user,
                    '層級': parent_path.get('layer', layer - 1),
                    '內容': parent_content  # 🔥 新增：父留言內容
                }
            
            layered_comments[layer_key].append({
                '內容': content,
                '日期': comment.get('date', ''),
                '父留言': parent_comment_info,
                '回覆鏈': reply_chain,  # 🔥 新增：完整的回覆鏈
                '層級': layer
            })
        
        return layered_comments
    
    def _format_comment_with_reply_chain(self, comment: Dict[str, Any]) -> str:
        """
        格式化留言，包含完整的回覆鏈上下文
        
        範例：
        - 如果 C 回覆 B，B 回覆 A：
          "[A: A的留言] → [B: B的留言] → C的留言"
        
        Args:
            comment: 留言字典，包含 內容, 父留言, 回覆鏈
        
        Returns:
            格式化後的留言字串
        """
        content = comment.get('內容', '')
        reply_chain = comment.get('回覆鏈', [])
        parent_comment = comment.get('父留言')
        
        # 🔥 構建完整的回覆鏈上下文
        if reply_chain:
            # 有完整的回覆鏈（A → B → C）
            chain_parts = []
            for chain_item in reply_chain:
                chain_user = chain_item.get('用戶', '')
                chain_content = chain_item.get('內容', '')
                if chain_user and chain_content:
                    chain_parts.append(f"[{chain_user}: {chain_content}]")
            
            # 組合完整的上下文
            if chain_parts:
                return " → ".join(chain_parts) + f" → {content}"
            else:
                # 如果回覆鏈為空，但還有直接父留言
                if parent_comment and parent_comment.get('內容'):
                    parent_user = parent_comment.get('用戶', '')
                    parent_content = parent_comment.get('內容', '')
                    return f"[{parent_user}: {parent_content}] → {content}"
                elif parent_comment and parent_comment.get('用戶'):
                    return f"[回覆 {parent_comment.get('用戶')}] {content}"
                else:
                    return content
        elif parent_comment and parent_comment.get('內容'):
            # 只有直接父留言，沒有完整回覆鏈
            parent_user = parent_comment.get('用戶', '')
            parent_content = parent_comment.get('內容', '')
            return f"[{parent_user}: {parent_content}] → {content}"
        elif parent_comment and parent_comment.get('用戶'):
            # 只有父用戶名，沒有內容
            return f"[回覆 {parent_comment.get('用戶')}] {content}"
        else:
            # 主留言（沒有回覆對象）
            return content
    
    def _get_reply_context_from_layered(self, layered_comments: Dict) -> str:
        """
        從分層留言中提取回覆上下文（用於提示詞中的 reply_interaction_context）
        
        Args:
            layered_comments: 分層留言字典
        
        Returns:
            回覆上下文字串
        """
        if not layered_comments:
            return "無對話背景"
        
        # 找出最後一則留言（current_message）的父留言
        layer_order = ['主留言', '第一層回覆', '第二層回覆', '第三層回覆', '第四層回覆', '第五層回覆']
        all_comments = []
        
        for layer_key in layer_order:
            layer_comments = layered_comments.get(layer_key, [])
            if layer_comments:
                for comment in layer_comments:
                    all_comments.append(comment)
        
        if not all_comments:
            return "無對話背景"
        
        # 最後一則是 current_message，倒數第二則是其父留言
        if len(all_comments) >= 2:
            parent_comment = all_comments[-2]
            parent_user = parent_comment.get('用戶', '')
            parent_content = parent_comment.get('內容', '')
            if parent_content:
                return f"[{parent_user}: {parent_content}]"
        
        return "無對話背景"
    
    def _build_reply_chain(
        self,
        target: str,
        parent_user: str,
        parent_comment_id: Optional[str] = None,
        max_depth: int = 5,
        current_depth: int = 0
    ) -> List[Dict[str, str]]:
        """
        遞迴構建完整的回覆鏈（A → B → C）
        
        範例：如果 C 回覆 B，B 回覆 A，則返回：
        [
            {"用戶": "A", "內容": "A的留言"},
            {"用戶": "B", "內容": "B的留言"}
        ]
        
        Args:
            target: 目標立委名稱
            parent_user: 父留言用戶名稱
            parent_comment_id: 父留言的 comment_id
            max_depth: 最大追蹤深度（防止無限遞迴）
            current_depth: 當前深度
        
        Returns:
            回覆鏈列表（從最早的留言到最近的留言）
        """
        if current_depth >= max_depth or not parent_user or not self.crawler_data_collection:
            return []
        
        try:
            # 查詢父留言的文檔
            parent_doc = None
            if parent_comment_id:
                # 方法 1: 使用 comment_id 精確查詢
                parent_doc = self.crawler_data_collection.find_one({
                    "target": target,
                    "comments_history.comment_id": parent_comment_id
                })
            
            if not parent_doc:
                # 方法 2: 使用 user_name 查詢
                parent_doc = self.crawler_data_collection.find_one({
                    "target": target,
                    "user_name": parent_user
                })
            
            if not parent_doc:
                return []
            
            # 找到父留言
            parent_comment = None
            comments_history = parent_doc.get("comments_history", [])
            
            if parent_comment_id:
                # 精確匹配 comment_id
                for comment in comments_history:
                    if comment.get("comment_id") == parent_comment_id:
                        parent_comment = comment
                        break
            else:
                # 使用最新的留言（備選）
                if comments_history:
                    parent_comment = comments_history[-1]
            
            if not parent_comment:
                return []
            
            # 檢查父留言是否也有回覆對象（遞迴）
            parent_reply_path = parent_comment.get("reply_path", [])
            chain = []
            
            if parent_reply_path:
                # 父留言也有回覆對象，繼續遞迴
                grandparent_info = parent_reply_path[0]
                grandparent_user = grandparent_info.get("user_name", "")
                grandparent_comment_id = grandparent_info.get("comment_id")
                
                if grandparent_user:
                    # 遞迴查詢祖父留言
                    chain = self._build_reply_chain(
                        target=target,
                        parent_user=grandparent_user,
                        parent_comment_id=grandparent_comment_id,
                        max_depth=max_depth,
                        current_depth=current_depth + 1
                    )
                    
                    # 將祖父留言加入鏈
                    grandparent_content = self._fetch_parent_content_from_mongodb(
                        target=target,
                        parent_user=grandparent_user,
                        comment_id=grandparent_comment_id
                    )
                    
                    if grandparent_content:
                        chain.append({
                            "用戶": grandparent_user,
                            "內容": grandparent_content
                        })
            
            return chain
            
        except Exception as e:
            logger.debug(f"⚠️  構建回覆鏈失敗（用戶：{parent_user}, depth: {current_depth}）: {e}")
            return []
    
    def _fetch_parent_content_from_mongodb(
        self, 
        target: str, 
        parent_user: str, 
        comment_id: Optional[str] = None
    ) -> Optional[str]:
        """
        從 MongoDB 補抓父留言內容
        
        🔥 MongoDB 設計說明：
        - reply_path 中不包含 content，只包含 user_name、layer、comment_id
        - 必須通過 comment_id 或 user_name 查詢 MongoDB 獲取父留言內容
        
        Args:
            target: 目標立委名稱
            parent_user: 父留言用戶名稱
            comment_id: 父留言的 comment_id（可選，如果有則精確匹配）
        
        Returns:
            父留言內容，如果找不到則返回 None
        """
        if not parent_user or not self.crawler_data_collection:
            return None
        
        try:
            # 方法 1: 如果有 comment_id，精確匹配（推薦）
            if comment_id:
                # 查詢包含該 comment_id 的文檔
                parent_doc = self.crawler_data_collection.find_one({
                    "target": target,
                    "comments_history.comment_id": comment_id
                }, {
                    "comments_history": 1
                })
                
                if parent_doc:
                    comments_history = parent_doc.get("comments_history", [])
                    for comment in comments_history:
                        if comment.get("comment_id") == comment_id:
                            content = comment.get("content", "").strip()
                            if content:
                                return content
            
            # 方法 2: 如果沒有 comment_id 或找不到，使用 user_name 查詢（備選）
            query = {
                "target": target,
                "user_name": parent_user,
                "comments_history": {"$exists": True, "$ne": []}
            }
            
            parent_doc = self.crawler_data_collection.find_one(query, {
                "comments_history": 1
            })
            
            if not parent_doc:
                return None
            
            comments_history = parent_doc.get("comments_history", [])
            if not comments_history:
                return None
            
            # 如果有多條留言，優先返回最新的（最後一條）
            return comments_history[-1].get("content", "").strip()
            
        except Exception as e:
            logger.debug(f"⚠️  補抓父留言內容失敗（用戶：{parent_user}, comment_id: {comment_id}）: {e}")
            return None
    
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
                
                # 🔥 產線級優化參數（邏輯推理 + 案例對照模式）
                cpu_count = multiprocessing.cpu_count()
                options = {
                    "temperature": 0,  # 絕對穩定，嚴格遵守 Reasoning Gate
                    "top_p": 0.9,
                    "top_k": 10,  # 🔥 讓模型更快下決定
                    "num_predict": 150,  # 🔥 關鍵：8 步推理需要足夠 Token，模型輸出 } 後會自動停止，不會影響速度
                    "num_ctx": 2048,  # 縮小上下文窗口，節省顯存運算
                    "num_thread": min(cpu_count, 8),
                }
                
                payload = {
                    "model": self.model_name,
                    "prompt": prompt,
                    "stream": False,
                    "format": "json",  # 🔥 強制 JSON 輸出，Qwen 系列格式極穩
                    "options": options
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
            
            # 嘗試直接解析 JSON（優化：與 ai_model_benchmark_test.py 一致）
            try:
                # 嘗試找到 JSON 部分（從最後一個 { 開始，確保是完整的 JSON）
                if "{" in response_text and "}" in response_text:
                    json_start = response_text.rfind("{")
                    json_end = response_text.rfind("}") + 1
                    if json_end > json_start:
                        response_text = response_text[json_start:json_end]
                    else:
                        # 如果找不到匹配的 }，嘗試從第一個 { 開始
                        json_start = response_text.find("{")
                        json_end = response_text.rfind("}") + 1
                        response_text = response_text[json_start:json_end]
                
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
                    "Confidence": None,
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
                    "Confidence": None,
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
                        "Confidence": None,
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
                    "Confidence": None,
                    "error": f"JSON 回應格式錯誤（期望 dict，實際 {type(result).__name__}）"
                }
            
            # 標準化結果格式（與 Gemini 相同）
            label = result.get("Label", "")
            emotion = result.get("Emotion", "")
            confidence = result.get("Confidence", None)
            
            # 驗證 Confidence 格式
            if confidence is not None:
                try:
                    confidence = float(confidence)
                    # 確保在 0.0-1.0 範圍內
                    confidence = max(0.0, min(1.0, confidence))
                except (ValueError, TypeError):
                    logger.debug(f"⚠️  用戶 {user_name} 的 Confidence 格式錯誤，設為 None")
                    confidence = None
            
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
                    "Confidence": confidence,
                    "error": "Label 和 Emotion 都為空"
                }
            elif not label:
                return {
                    "user_name": user_name,
                    "Label": None,
                    "Emotion": emotion.lower() if emotion else None,
                    "Confidence": confidence,
                    "error": "Label 為空"
                }
            elif not emotion:
                return {
                    "user_name": user_name,
                    "Label": label.upper() if label else None,
                    "Emotion": None,
                    "Confidence": confidence,
                    "error": "Emotion 為空"
                }
            
            return {
                "user_name": user_name,
                "Label": label.upper() if label else None,
                "Emotion": emotion.lower() if emotion else None,
                "Confidence": confidence
            }
            
        except Exception as e:
            logger.error(f"分析用戶 {user_name} 時發生錯誤: {e}")
            return {
                "user_name": user_name,
                "Label": None,
                "Emotion": None,
                "Confidence": None,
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

