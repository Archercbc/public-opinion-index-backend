#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI 模型基準測試腳本 v15.0 - 完美邏輯版
解決 NoneType 與 429 報錯，保留完整提示詞與判斷邏輯

核心改進：
- _safe_json_decode：確保永遠回傳 dict，解決 NoneType 報錯
- 智慧 429 退讓：API 配額限制時自動延遲重試
- 保留所有 Reasoning Gate、鋼鐵規則等完整邏輯
- 每一則留言都經過 AI 真實判斷（不走關鍵字捷徑）
"""

import json
import csv
import time
import logging
import requests
import re
import os
import multiprocessing
import random
import argparse
from typing import Dict, List, Any, Optional, Tuple
from dataclasses import dataclass
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
from dotenv import load_dotenv

# 第三方庫載入
try:
    import google.generativeai as genai
    GEMINI_AVAILABLE = True
except ImportError:
    GEMINI_AVAILABLE = False

try:
    import chromadb
    CHROMADB_AVAILABLE = True
except ImportError:
    CHROMADB_AVAILABLE = False

# 日誌設定
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

@dataclass
class TestCase:
    stage: int
    stage_name: str
    proactive_history: str
    reply_history: str
    current_message: str
    expected_label: str
    expected_emotion: str = ""
    description: str = ""
    user_name: str = ""

@dataclass
class ModelResponse:
    model_name: str
    test_case: TestCase
    response_json: Dict[str, Any]
    response_time: float
    success: bool
    error: Optional[str] = None
    rag_context_info: Optional[Dict[str, Any]] = None  # 🔥 RAG 上下文信息（用於 CSV 輸出）

class ModelTester:
    """AI 模型測試器 v15.0 - 完美邏輯版 (不走關鍵字捷徑，保留完整提示詞)"""

    def __init__(self, **kwargs):
        # 載入 backend/.env 文件
        backend_env_path = Path(__file__).resolve().parent.parent.parent / ".env"
        load_dotenv(backend_env_path)

        self.target = kwargs.get('target', "徐巧芯")
        self.positive_party = kwargs.get('positive_party', "國民黨")
        self.negative_party = kwargs.get('negative_party', "民進黨")
        self.use_rag = kwargs.get('use_rag', True) and CHROMADB_AVAILABLE
        self.use_golden_rag = kwargs.get('use_golden_rag', False) and CHROMADB_AVAILABLE
        self.production_mode = kwargs.get('production_mode', True)  # True = 完整推理，False = 簡化推理

        # Gemini 多 Key 管理
        keys_str = os.getenv('GEMINI_API_KEY', '')
        self.gemini_api_keys = [k.strip() for k in keys_str.split(',') if k.strip()]
        self._current_key_idx = 0

        # 調試信息
        logger.info(f"🔍 環境變數 GEMINI_API_KEY: {'***' + keys_str[-10:] if keys_str else 'NOT FOUND'}")
        logger.info(f"✅ 載入 {len(self.gemini_api_keys)} 個 Gemini API keys")

        if not self.gemini_api_keys:
            logger.warning("⚠️  沒有找到 Gemini API keys，請檢查 backend/.env 文件中的 GEMINI_API_KEY 設定")

        # Ollama 配置
        self.ollama_base_url = "http://localhost:11434"

        # RAG 初始化
        self.rag_collection = None
        self.golden_rag_collection = None
        if self.use_rag or self.use_golden_rag:
            self._init_rag_system(
                kwargs.get('rag_collection_name'),
                kwargs.get('golden_rag_collection_name', 'political_stance_golden_knowledge_bge_m3'),
                kwargs.get('create_if_not_exists', False)  # 🔥 預設為 False（測試模式），user_impact_audit.py 會傳入 True
            )

    def _init_rag_system(self, collection_name=None, golden_collection_name='political_stance_golden_knowledge_bge_m3', create_if_not_exists=False):
        """
        BGE-M3 RAG 初始化 - 效能優化版
        
        Args:
            collection_name: 一般 RAG collection 名稱
            golden_collection_name: Golden RAG collection 名稱
            create_if_not_exists: 如果為 True，當 collection 不存在時會創建新的（用於 user_impact_audit.py）
                                 如果為 False，當 collection 不存在時會拋出異常（用於測試模式）
        """
        try:
            from sentence_transformers import SentenceTransformer

            # 🔥 效能優化：檢查 CUDA 可用性
            import torch
            if torch.cuda.is_available():
                device = 'cuda'
                logger.info("🎯 使用 CUDA 加速 RAG 向量計算 (推薦用於大數據量)")
            else:
                device = 'cpu'
                logger.warning("⚠️  使用 CPU 進行向量計算，在大數據量時會較慢 (2000+ 筆測試資料建議使用 CUDA)")

            # 初始化 BGE-M3 模型（優先使用本地緩存）
            import os
            # 設置 Hugging Face 環境變數，增加超時時間
            os.environ['HF_HUB_DOWNLOAD_TIMEOUT'] = '300'  # 5分鐘超時
            
            # 檢查本地緩存是否存在
            cache_dir = Path.home() / ".cache" / "huggingface" / "hub"
            model_cache_path = cache_dir / "models--BAAI--bge-m3"
            
            # 如果本地緩存存在，設置離線模式避免遠端檢查
            if model_cache_path.exists():
                logger.info(f"✅ 發現本地模型緩存，將使用本地模型（跳過遠端檢查）")
                # 設置離線模式，避免檢查遠端更新
                os.environ['TRANSFORMERS_OFFLINE'] = '1'
            else:
                logger.info(f"📥 未找到本地模型緩存，將從 Hugging Face 下載")
                os.environ['TRANSFORMERS_OFFLINE'] = '0'
            
            # 初始化模型
            self.emb_model = SentenceTransformer("BAAI/bge-m3", device=device)
            
            # 恢復離線模式設置（避免影響其他操作）
            if 'TRANSFORMERS_OFFLINE' in os.environ:
                del os.environ['TRANSFORMERS_OFFLINE']

            # 🔥 修正路徑：從 backend/analytics/scripts 到 backend 目錄需要 3 層 parent
            # __file__ = backend/analytics/scripts/ai_model_benchmark_test.py
            # parent.parent.parent = backend 目錄
            script_dir = Path(__file__).resolve()
            backend_dir = script_dir.parent.parent.parent  # backend/analytics/scripts -> backend
            rag_path = backend_dir / "rag_memory"
            # 🔥 注意：這裡不使用 "stance_rag" 子目錄，因為每個 collection 都有獨立目錄
            # 如果指定了 collection_name，會在創建 collection 時使用獨立目錄
            # 這裡只是初始化 db_client，實際的 collection 路徑會在創建時指定
            self.db_client = chromadb.PersistentClient(path=str(rag_path))

            # 🔥 創建包裝類，避免 lambda 函數的 name 屬性問題（在函數級別定義，供所有 collection 使用）
            class EmbeddingFunctionWrapper:
                def __init__(self, model):
                    self.model = model
                    self._name = "BAAI/bge-m3"
                
                def __getattr__(self, name):
                    """動態屬性訪問，支持 name 作為屬性和方法（與 user_impact_audit.py 保持一致）"""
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
                    embeddings = self.model.encode(
                        input,
                        normalize_embeddings=True,
                        show_progress_bar=False
                    )
                    return embeddings.tolist() if hasattr(embeddings, 'tolist') else embeddings
            
            # 創建 embedding function wrapper（用於所有 collection）
            self.emb_fn_wrapper = EmbeddingFunctionWrapper(self.emb_model)

            # 初始化一般 RAG collection（如果啟用）
            if self.use_rag:
                # 如果沒有指定 collection 名稱，預設使用 "all"（全部資料）
                default_collection_name = "political_stance_fixes_bge_m3_all"
                target_collection_name = collection_name or default_collection_name
                
                # 🔥 為每個 collection 創建獨立目錄（與 user_impact_audit.py 保持一致）
                collection_rag_path = rag_path / target_collection_name
                
                # 🔥 根據 create_if_not_exists 參數決定行為
                if create_if_not_exists:
                    # 創建模式：如果目錄不存在，創建它
                    collection_rag_path.mkdir(parents=True, exist_ok=True)
                    # 為這個 collection 創建獨立的 ChromaDB 客戶端
                    collection_client = chromadb.PersistentClient(path=str(collection_rag_path))
                    # 使用 get_or_create_collection 創建或獲取 collection
                    self.rag_collection = collection_client.get_or_create_collection(
                        name=target_collection_name,
                        embedding_function=self.emb_fn_wrapper
                    )
                    collection_count = self.rag_collection.count()
                    logger.info(f"✅ 一般 RAG Collection 初始化: {target_collection_name} ({collection_count} 筆數據, 路徑: {collection_rag_path})")
                else:
                    # 測試模式：只讀取已存在的 RAG，不創建新的
                    if not collection_rag_path.exists():
                        raise FileNotFoundError(
                            f"❌ RAG Collection 不存在: {target_collection_name}\n"
                            f"   路徑: {collection_rag_path}\n"
                            f"   💡 請先執行以下命令建立 RAG:\n"
                            f"      python backend/analytics/scripts/user_impact_audit.py"
                        )
                    
                    # 為這個 collection 創建獨立的 ChromaDB 客戶端
                    collection_client = chromadb.PersistentClient(path=str(collection_rag_path))
                    
                    # 🔥 測試模式：使用 get_collection 而不是 get_or_create_collection
                    # 如果 collection 不存在，會拋出異常，提醒用戶先建立 RAG
                    try:
                        self.rag_collection = collection_client.get_collection(
                            name=target_collection_name,
                            embedding_function=self.emb_fn_wrapper
                        )
                        # 檢查 collection 是否有數據
                        collection_count = self.rag_collection.count()
                        if collection_count == 0:
                            logger.warning(f"⚠️  RAG Collection {target_collection_name} 存在但為空")
                            logger.warning(f"   💡 請先執行 user_impact_audit.py 來建立訓練數據")
                        else:
                            logger.info(f"✅ 一般 RAG Collection 載入成功: {target_collection_name} ({collection_count} 筆數據, 路徑: {collection_rag_path})")
                    except Exception as e:
                        raise FileNotFoundError(
                            f"❌ 無法載入 RAG Collection: {target_collection_name}\n"
                            f"   錯誤: {e}\n"
                            f"   💡 請先執行以下命令建立 RAG:\n"
                            f"      python backend/analytics/scripts/user_impact_audit.py"
                        ) from e
            
            # 初始化 Golden RAG collection（如果啟用）
            if self.use_golden_rag:
                # 🔥 Golden RAG 使用獨立的目錄
                golden_rag_path = rag_path / golden_collection_name
                
                # 🔥 根據 create_if_not_exists 參數決定行為
                if create_if_not_exists:
                    # 創建模式：如果目錄不存在，創建它
                    golden_rag_path.mkdir(parents=True, exist_ok=True)
                    # 為 Golden RAG 創建獨立的 ChromaDB 客戶端
                    golden_client = chromadb.PersistentClient(path=str(golden_rag_path))
                    # 使用 get_or_create_collection 創建或獲取 collection
                    self.golden_rag_collection = golden_client.get_or_create_collection(
                        name=golden_collection_name,
                        embedding_function=self.emb_fn_wrapper
                    )
                    golden_count = self.golden_rag_collection.count()
                    logger.info(f"✅ Golden RAG Collection 初始化: {golden_collection_name} ({golden_count} 筆數據, 路徑: {golden_rag_path})")
                else:
                    # 測試模式：只讀取已存在的 Golden RAG，不創建新的
                    if not golden_rag_path.exists():
                        raise FileNotFoundError(
                            f"❌ Golden RAG Collection 不存在: {golden_collection_name}\n"
                            f"   路徑: {golden_rag_path}\n"
                            f"   💡 請先執行以下命令建立 Golden RAG:\n"
                            f"      python backend/analytics/scripts/seed_golden_rag_knowledge.py"
                        )
                    
                    # 為 Golden RAG 創建獨立的 ChromaDB 客戶端
                    golden_client = chromadb.PersistentClient(path=str(golden_rag_path))
                    
                    # 🔥 測試模式：使用 get_collection 而不是 get_or_create_collection
                    # 如果 collection 不存在，會拋出異常，提醒用戶先建立 Golden RAG
                    try:
                        self.golden_rag_collection = golden_client.get_collection(
                            name=golden_collection_name,
                            embedding_function=self.emb_fn_wrapper
                        )
                        # 檢查 collection 是否有數據
                        golden_count = self.golden_rag_collection.count()
                        if golden_count == 0:
                            logger.warning(f"⚠️  Golden RAG Collection {golden_collection_name} 存在但為空")
                            logger.warning(f"   💡 請先執行 seed_golden_rag_knowledge.py 來建立規則知識庫")
                        else:
                            logger.info(f"✅ Golden RAG Collection 載入成功: {golden_collection_name} ({golden_count} 筆數據, 路徑: {golden_rag_path})")
                    except Exception as e:
                        raise FileNotFoundError(
                            f"❌ 無法載入 Golden RAG Collection: {golden_collection_name}\n"
                            f"   錯誤: {e}\n"
                            f"   💡 請先執行以下命令建立 Golden RAG:\n"
                            f"      python backend/analytics/scripts/seed_golden_rag_knowledge.py"
                        ) from e
            
            # 向後兼容：如果只有 use_rag，設置 rag_col 為 rag_collection
            if self.use_rag and not hasattr(self, 'rag_col'):
                self.rag_col = self.rag_collection
            
            logger.info(f"✅ ChromaDB RAG 系統初始化完成 (Device: {device})")
        except Exception as e:
            logger.warning(f"⚠️ RAG 初始化失敗: {e}")
            logger.info("💡 如需 RAG 功能，請安裝: pip install sentence-transformers torch chromadb")

    def save_correction(self, proactive_history: str = "", reply_history: str = "", 
                       current_message: str = "", correct_label: str = "", 
                       message_type: str = "PROACTIVE", reason: str = "",
                       original_message: str = "", dehydrated_logic: str = ""):
        """
        將人工確認的案例存入 RAG 資料庫
        
        🔥 生產環境優化方案（整合版）：
        - 方案一：雙重索引儲存 - Document = 原始留言，Metadata = 脫水特徵
        - 方案二：混合 Document 構造 - Document = 原始留言 + 特徵標註
        - 方案五：BGE-M3 稀疏檢索 - 啟用 Hybrid Search（Dense + Sparse）
        
        Args:
            proactive_history: 主動留言歷史（不使用，僅為兼容性保留）
            reply_history: 回覆互動歷史（不使用，僅為兼容性保留）
            current_message: 當前留言內容（已脫水，格式：對象|行為|態度|語氣）
            correct_label: 正確標籤（POSITIVE/NEGATIVE）
            message_type: 留言類型（不使用，僅為兼容性保留）
            reason: 判斷原因（可選）
            original_message: 原始留言（用於混合 Document 構造）
            dehydrated_logic: 脫水後的邏輯特徵（如果提供，優先使用；否則使用 current_message）
        """
        if not self.use_rag or not self.rag_collection:
            logger.warning("⚠️ RAG 未啟用或 collection 不存在，無法存入")
            return
        
        try:
            import hashlib
            
            # 🔥 確定脫水後的邏輯特徵
            logic_feature = dehydrated_logic.strip() if dehydrated_logic else current_message.strip()
            
            if not logic_feature:
                logger.warning("⚠️ 脫水後的訊息為空，跳過存入")
                return
            
            # 🔥 方案二：混合 Document 構造
            # Document = "[原始留言] 特徵:[脫水結果]"
            # 如果沒有原始留言，使用脫水結果作為 Document
            if original_message and original_message.strip():
                # 有原始留言：使用混合格式
                document_text = f"{original_message.strip()} 特徵:{logic_feature}"
            else:
                # 沒有原始留言：使用脫水結果（向後兼容）
                document_text = logic_feature
            
            # 🔥 方案一：雙重索引儲存
            # Metadata 存儲純淨的脫水特徵（供 Prompt 使用）
            metadata = {
                "label": correct_label,
                "logic": logic_feature,  # 🔥 純淨的脫水特徵，供 Prompt 使用
                "reason": reason if reason else ""
            }
            
            # 使用原始留言 + 脫水特徵的 hash 作為 ID，避免重複
            content_hash = hashlib.md5(document_text.encode('utf-8')).hexdigest()
            msg_id = f"{correct_label}_{content_hash}"
            
            # 存入 RAG collection
            self.rag_collection.add(
                documents=[document_text],  # 🔥 混合格式：原始留言 + 特徵標註
                metadatas=[metadata],  # 🔥 Metadata 包含純淨的脫水特徵
                ids=[msg_id]
            )
            
            logger.debug(f"✅ 已將案例存入 RAG: {document_text[:50]}... (標籤: {correct_label}, 邏輯: {logic_feature})")
            
        except Exception as e:
            logger.warning(f"⚠️ RAG 儲存失敗: {e}")
            import traceback
            logger.debug(traceback.format_exc())

    def _safe_json_decode(self, text: str) -> Dict[str, Any]:
        """終極強健 JSON 解析：加入 re.DOTALL 與更精準的欄位提取，確保永遠返回 dict"""
        fail_res = {"Label": "UNKNOWN", "Confidence": 0.0, "Thought": "解析完全失敗"}
        if not text: return fail_res

        # 1. 先處理可能的 Markdown 標記
        text = re.sub(r'```json\s*|\s*```', '', text).strip()

        try:
            parsed = json.loads(text)
            # 🔥 確保返回的是 dict，如果是 list 則取第一個元素（如果是 dict）
            if isinstance(parsed, dict):
                return parsed
            elif isinstance(parsed, list) and len(parsed) > 0 and isinstance(parsed[0], dict):
                return parsed[0]
            else:
                # 如果是 list 但第一個元素不是 dict，或 list 為空，返回 fail_res
                return fail_res
        except:
            # 2. 嘗試抓取第一個 { 到最後一個 } 之間的內容 (支援多行)
            match = re.search(r'\{.*\}', text, re.DOTALL)
            if match:
                json_str = match.group()
                try:
                    # 補救括號不對稱問題
                    if json_str.count('{') > json_str.count('}'): json_str += '}'
                    parsed = json.loads(json_str)
                    # 🔥 確保返回的是 dict
                    if isinstance(parsed, dict):
                        return parsed
                    elif isinstance(parsed, list) and len(parsed) > 0 and isinstance(parsed[0], dict):
                        return parsed[0]
                except:
                    pass

            # 3. 最終手段：正則強制提取 (不依賴 JSON 結構)
            label_match = re.search(r'"Label":\s*"(\w+)"', text, re.IGNORECASE)
            conf_match = re.search(r'"Confidence":\s*([0-9.]+)', text)
            if label_match:
                return {
                    "Label": label_match.group(1).upper(),
                    "Confidence": float(conf_match.group(1)) if conf_match else 0.5,
                    "Thought": "Regex 強制提取成功"
                }
        return fail_res

    def build_prompt(self, case: TestCase) -> str:
        """
        構建優化後的提示詞（精簡版）
        
        🔥 優化重點：
        - 移除 10 步 Reasoning Gate（避免注意力分散）
        - 提高 RAG 檢索門檻到 0.25（只檢索高度相似案例）
        - 簡化輸出格式（移除 Logic_Trace、Reasoning）
        - 優先使用原始留言而非脫水特徵（Few-shot 效果）
        """
        
        # ============================================================================
        # 第一階段：RAG 檢索（如果啟用）
        # ============================================================================
        rag_context = ""
        
        # 1.1 檢索一般 RAG（訓練案例）
        if self.use_rag and self.rag_collection:
            rag_context = self._retrieve_training_rag(case.current_message)
        
        # 1.2 檢索 Golden RAG（規則知識庫）- 優先級最高
        # 🔥 V31.0：使用特徵標籤進行檢索（優化檢索鍵）
        if self.use_golden_rag and self.golden_rag_collection:
            # 生成特徵標籤（Subject, Action, Sentiment）
            feature_tags = self._extract_feature_tags(case.current_message)
            # 使用特徵標籤進行檢索（而不是原始留言）
            retrieval_key = self._generate_retrieval_key(feature_tags)
            golden_context = self._retrieve_golden_rag(retrieval_key, original_message=case.current_message)
            if golden_context:
                # Golden RAG 命中時，清空一般 RAG（避免衝突）
                rag_context = golden_context
        
        # ============================================================================
        # 第二階段：構建提示詞
        # ============================================================================
        prompt = self._build_core_prompt(case, rag_context)
        
        return prompt
    
    def _retrieve_training_rag(self, query_text: str) -> str:
        """
        檢索一般 RAG（訓練案例）- v18.1 優化版
        
        🔥 V18.1 優化重點：
        - 門檻調整：0.60（相似度 40%+），對於短句政治留言，向量相似度很難達到 0.75 以上
        - 檢索筆數：1（對於政治判斷，一個精準的黑話定義比兩個相似例句更有用）
        - 格式優化：包裝成 Few-shot 範例，明確標註「參考」並加強權重說明，顯示相似度
        - 衝突處理：明確告知模型，若案例與規則或政治術語解碼衝突，以規則為準
        """
        try:
            # 清理查詢文本
            cleaned_query = self._clean_query_text(query_text)
            if not cleaned_query:
                return ""
            
            # 🔥 V17.0：檢索 1 筆（精準的黑話定義比相似例句更有用）
            results = self.rag_collection.query(
                query_texts=[cleaned_query],
                n_results=1,  # 改為 1 筆，確保精準度
                include=['documents', 'metadatas', 'distances']
            )
            
            # 🔥 V18.1：調整門檻邏輯 - 對於一般 RAG，使用相對寬鬆的門檻
            # 對於短句政治留言，向量相似度很難達到 0.75 (dist 0.25) 以上
            # 改為 dist < 0.50（相似度 50%+），確保有用的案例能被檢索到
            if not results['documents'] or len(results['documents'][0]) == 0:
                return ""
            
            dist = results['distances'][0][0]
            similarity = 1 - dist
            
            # 門檻：相似度超過 0.4 (dist < 0.6) 才考慮，但優先使用相似度高的
            if dist >= 0.60:  # 相似度低於 40%，過濾掉
                return ""
            
            doc = results['documents'][0][0]
            metadata = results['metadatas'][0][0]
            
            # 從 Document 中提取原始留言
            if " 特徵:" in doc:
                original_message = doc.split(" 特徵:")[0]
            else:
                original_message = doc
            
            label = metadata.get('label', 'UNKNOWN')
            reason = metadata.get('reason', '')
            
            # 🔥 V18.1：Few-shot 格式，明確標註「參考」並加強權重說明，顯示相似度
            similarity_display = f"{similarity:.2f}"
            case_str = f'留言：「{original_message}」 -> 判定：{label}'
            if reason:
                case_str += f' (理由：{reason})'
            
            return f"""
【歷史案例與黑話參考】(RAG 知識庫，相似度：{similarity_display})
以下為歷史相似案例，僅供參考語感。若案例標籤與【立場分類規則】或【政治術語解碼】衝突，請無視案例，以規則為準。

{case_str}
"""
            
        except Exception as e:
            logger.debug(f"一般 RAG 檢索失敗: {e}")
            return ""
    
    def _retrieve_training_rag_all(self, query_text: str, max_results: int = 3) -> List[Dict[str, Any]]:
        """
        檢索一般 RAG（訓練案例）- 返回所有結果（用於 CSV 輸出）
        
        返回所有檢索結果，即使相似度低也取出，用於分析
        
        Returns:
            List[Dict]: 每個 Dict 包含：
                - original_message: 原始留言
                - label: 標籤
                - reason: 理由
                - similarity: 相似度
                - distance: 距離
        """
        try:
            cleaned_query = self._clean_query_text(query_text)
            if not cleaned_query:
                return []
            
            # 檢索多筆結果（用於分析）
            results = self.rag_collection.query(
                query_texts=[cleaned_query],
                n_results=max_results,
                include=['documents', 'metadatas', 'distances']
            )
            
            if not results['documents']:
                return []
            
            retrieved_cases = []
            for i in range(len(results['documents'][0])):
                doc = results['documents'][0][i]
                metadata = results['metadatas'][0][i]
                distance = results['distances'][0][i]
                similarity = 1 - distance
                
                # 從 Document 中提取原始留言
                if " 特徵:" in doc:
                    original_message = doc.split(" 特徵:")[0]
                else:
                    original_message = doc
                
                retrieved_cases.append({
                    "original_message": original_message,
                    "label": metadata.get('label', 'UNKNOWN'),
                    "reason": metadata.get('reason', ''),
                    "similarity": similarity,
                    "distance": distance
                })
            
            return retrieved_cases
            
        except Exception as e:
            logger.debug(f"一般 RAG 檢索失敗: {e}")
            return []
    
    def _extract_objects_from_message(self, message: str) -> List[str]:
        """
        從留言中提取受詞（對象）名稱
        
        Returns:
            List[str]: 提取到的對象名稱列表
        """
        objects = []
        # 常見政治人物和政黨名
        common_names = [
            "徐巧芯", "賴清德", "柯文哲", "侯友宜", "黃國昌", "王義川", "蔡英文", "馬英九",
            "范雲", "鄭麗文", "文總", "國民黨", "民進黨", "民眾黨", "時代力量",
            "陳時中", "鄭文燦", "林佳龍", "蘇貞昌", "陳建仁", "蕭美琴", "趙少康", "韓國瑜",
            "藍營", "綠營", "白營", "執政黨", "在野黨"
        ]
        
        for name in common_names:
            if name in message:
                objects.append(name)
        
        return objects
    
    def _check_object_alignment(self, rag_doc: str, message: str) -> bool:
        """
        檢查 RAG 條目的對象是否與留言的受詞匹配（受詞強制對齊）
        
        Args:
            rag_doc: RAG 文檔內容
            message: 當前留言
            
        Returns:
            bool: True 表示對象匹配，False 表示不匹配
        """
        import re
        # 從 RAG 文檔中提取適用對象
        rag_objects = []
        
        # 格式1: 【邏輯判例】對象：XXX | 規則：...
        match1 = re.search(r'【邏輯判例】對象：([^|]+)', rag_doc)
        if match1:
            objects_str = match1.group(1).strip()
            rag_objects = [o.strip() for o in re.split('[、,]', objects_str) if o.strip() and o.strip() != "通用"]
        
        # 格式2: 【適用對象】XXX |...
        match2 = re.search(r'【適用對象】([^|]+)', rag_doc)
        if match2:
            objects_str = match2.group(1).strip()
            rag_objects.extend([o.strip() for o in re.split('[、,]', objects_str) if o.strip() and o.strip() != "通用"])
        
        # 如果 RAG 沒有標註對象（舊格式或通用規則），允許通過
        if not rag_objects:
            return True
        
        # 從留言中提取受詞
        message_objects = self._extract_objects_from_message(message)
        
        # 如果留言中沒有明確的對象，允許通過（可能是通用規則）
        if not message_objects:
            return True
        
        # 檢查是否有交集（至少有一個對象匹配）
        return bool(set(rag_objects) & set(message_objects))
    
    def _extract_feature_tags(self, message: str) -> Dict[str, str]:
        """
        從留言中提取特徵標籤（Subject, Action, Sentiment）
        
        🔥 V31.0：優化檢索鍵 - 生成結構化特徵標籤，而不是用原始留言去搜
        
        Returns:
            Dict[str, str]: {"subject": "...", "action": "...", "sentiment": "..."}
        """
        subject = "未知"
        action = "未知"
        sentiment = "未知"
        
        # 提取受詞（Subject）
        objects = self._extract_objects_from_message(message)
        if objects:
            subject = "、".join(objects[:3])  # 最多取前3個
        
        # 提取動作（Action）
        action_keywords = {
            "攻擊": ["攻擊", "罵", "批評", "指責", "痛批", "痛罵", "譴責", "砲轟"],
            "支持": ["支持", "讚", "讚美", "力挺", "聲援", "支持", "挺"],
            "質疑": ["質疑", "懷疑", "問", "為什麼", "怎麼"],
            "抱怨": ["抱怨", "不滿", "不爽", "討厭", "恨"]
        }
        
        for action_type, keywords in action_keywords.items():
            if any(kw in message for kw in keywords):
                action = action_type
                break
        
        # 提取情緒（Sentiment）
        negative_keywords = ["爛", "垃圾", "無能", "廢物", "白癡", "智障", "誇張", "過分"]
        positive_keywords = ["好", "棒", "讚", "優秀", "厲害", "支持"]
        
        if any(kw in message for kw in negative_keywords):
            sentiment = "負面"
        elif any(kw in message for kw in positive_keywords):
            sentiment = "正面"
        else:
            sentiment = "中性"
        
        return {
            "subject": subject,
            "action": action,
            "sentiment": sentiment
        }
    
    def _generate_retrieval_key(self, feature_tags: Dict[str, str]) -> str:
        """
        根據特徵標籤生成檢索鍵（Query Transformation）
        
        🔥 V33.0：優化檢索策略 - 不要搜整句話，搜 Entity + Action
        
        修正方向：
        - 原做法：直接把原始留言拿去向量資料庫搜 Top-K（檢索污染）
        - 新做法：Query Transformation - 搜 Entity:徐巧芯 + Action:罷免
        
        Returns:
            str: 檢索鍵（例如："Entity: 徐巧芯, Action: 批評"）
        """
        # 只使用 Subject 和 Action，移除 Sentiment（減少雜訊）
        subject = feature_tags.get('subject', '未知')
        action = feature_tags.get('action', '未知')
        
        # 構建精簡的檢索鍵：Entity + Action
        retrieval_key = f"Entity: {subject}, Action: {action}"
        
        return retrieval_key
    
    def _rerank_rag_results(self, query_text: str, results: Dict[str, Any], top_k: int = 3) -> List[Dict[str, Any]]:
        """
        Rerank RAG 檢索結果（Cross-Encoder 重排序）
        
        🔥 V31.0：引入 Rerank 機制 - 先用向量檢索抓回 Top-20，再用邏輯相關性重排序選 Top-3
        
        Args:
            query_text: 原始查詢文本
            results: ChromaDB 檢索結果
            top_k: 最終返回的條目數量
        
        Returns:
            List[Dict]: 重排序後的結果列表
        """
        if not results['documents'] or len(results['documents'][0]) == 0:
            return []
        
        scored_results = []
        
        # 從原始留言中提取關鍵信息
        query_objects = set(self._extract_objects_from_message(query_text))
        query_keywords = set(re.findall(r'\d+|[a-zA-Z]+', query_text))  # 提取數字和英文關鍵字
        
        for idx in range(len(results['documents'][0])):
            doc = results['documents'][0][idx]
            metadata = results['metadatas'][0][idx]
            dist = results['distances'][0][idx]
            similarity = 1 - dist
            
            # 計算邏輯相關性分數
            relevance_score = similarity  # 基礎分數：向量相似度
            
            # 對象匹配加分
            doc_objects = set(self._extract_objects_from_message(doc))
            if query_objects & doc_objects:  # 有交集
                relevance_score += 0.2
            
            # 關鍵字匹配加分
            doc_keywords = set(re.findall(r'\d+|[a-zA-Z]+', doc))
            if query_keywords & doc_keywords:  # 有交集
                relevance_score += 0.1
            
            # 重要性權重
            importance = metadata.get('importance', 'medium')
            if importance == 'high':
                relevance_score += 0.1
            elif importance == 'low':
                relevance_score -= 0.1
            
            scored_results.append({
                'document': doc,
                'metadata': metadata,
                'distance': dist,
                'similarity': similarity,
                'relevance_score': relevance_score,
                'index': idx
            })
        
        # 按相關性分數排序
        scored_results.sort(key=lambda x: x['relevance_score'], reverse=True)
        
        # 返回 Top-K
        return scored_results[:top_k]
    
    def _retrieve_golden_rag(self, query_text: str, original_message: str = None) -> str:
        """
        檢索 Golden RAG（規則知識庫）- v31.0 混合檢索與分層策略版
        
        🔥 V31.0 優化重點：
        - 混合檢索：關鍵字精確匹配 + 向量相似度 + Rerank 重排序
        - 相似度門檻：45%+（更嚴格過濾）
        - 受詞強制對齊：檢查 RAG 條目的對象是否與留言的受詞匹配
        - Rerank 機制：Top-20 向量檢索 + 邏輯相關性重排序選 Top-3
        - 優化檢索鍵：使用特徵標籤而不是原始留言
        """
        try:
            # 如果沒有提供原始留言，使用查詢文本作為原始留言
            if original_message is None:
                original_message = query_text
            
            # 清理查詢文本
            cleaned_query = self._clean_query_text(query_text)
            if not cleaned_query:
                return ""
            
            # 🔥 V30.1：第一步 - 關鍵字精確匹配（優先級最高）+ 受詞強制對齊
            keyword_matches = self._keyword_exact_match(cleaned_query)
            if keyword_matches:
                # 關鍵字匹配成功，檢查對象對齊
                for match in keyword_matches:
                    doc = match['document']
                    # 🔥 V30.1：受詞強制對齊檢查
                    if self._check_object_alignment(doc, original_message):
                        metadata = match['metadata']
                        label = metadata.get('label', 'UNKNOWN')
                        importance = metadata.get('importance', 'medium')
                        
                        # 🔥 V34.0：極簡版 - RAG 只提供字典翻譯
                        # 解析字典條目格式：【字典】關鍵字 -> 翻譯結果
                        dict_match = re.search(r'【字典】([^->]+)->(.+)', doc)
                        if dict_match:
                            keyword = dict_match.group(1).strip()
                            value = dict_match.group(2).strip()
                            return f"""
【外部字典】(關鍵字精確匹配)：

這是系統自動檢索出的字典條目，請用於翻譯留言。

- {keyword} -> {value}

*注意：RAG 只提供字典翻譯，不提供規則或判斷結果。請在「步驟 1：翻譯」中使用這些字典條目。*
"""
                        else:
                            # 兼容舊格式
                            return f"""
【外部字典】(關鍵字精確匹配)：

這是系統自動檢索出的字典條目，請用於翻譯留言。

- 字典條目：{doc}

*注意：RAG 只提供字典翻譯，不提供規則或判斷結果。請在「步驟 1：翻譯」中使用這些字典條目。*
"""
                # 如果所有關鍵字匹配都未通過對象對齊檢查，繼續向量檢索
            
            # 🔥 V31.0：第二步 - 向量相似度檢索 + Rerank 重排序
            # 先用向量檢索抓回 Top-20
            top_k_initial = 20
            
            results = self.golden_rag_collection.query(
                query_texts=[cleaned_query],
                n_results=top_k_initial,
                include=['documents', 'metadatas', 'distances']
            )
            
            if not results['documents'] or len(results['documents'][0]) == 0:
                return ""
            
            # 🔥 V31.0：Rerank 重排序 - 用邏輯相關性重排序選 Top-3
            reranked_results = self._rerank_rag_results(original_message, results, top_k=3)
            
            # 🔥 V34.0：格式化輸出 - 解析【字典】格式並美化輸出
            formatted_context = []
            seen_terms = set()
            
            for result in reranked_results:
                doc = result['document']
                dist = result['distance']
                similarity = result['similarity']
                
                # 🔥 V30.1：門檻收緊到 0.55（相似度 45%+），更嚴格過濾
                if dist >= 0.55:  # 相似度低於 45%，過濾掉（嚴格過濾雜訊）
                    continue
                
                # 🔥 V30.1：受詞強制對齊檢查
                if self._check_object_alignment(doc, original_message):
                    # 解析 V34.0 【字典】格式（優先）
                    dict_match = re.search(r'【字典】(.+?)->(.+)', doc)
                    if dict_match:
                        term = dict_match.group(1).strip()
                        meaning = dict_match.group(2).strip()
                        if term not in seen_terms:
                            formatted_context.append(f"- **{term}**: {meaning}")
                            seen_terms.add(term)
                    else:
                        # 🔥 兼容舊格式【邏輯判例】（但僅用於分析，不作為字典使用）
                        # 舊格式不應該出現在 V34.0 的知識庫中，但如果存在，記錄但不格式化
                        logic_match = re.search(r'【邏輯判例】', doc)
                        if logic_match:
                            # 舊格式：記錄但不格式化（因為 V34.0 只使用字典格式）
                            logger.debug(f"⚠️  檢索到舊格式【邏輯判例】，跳過（V34.0 只使用【字典】格式）")
                            continue
            
            if not formatted_context:
                return ""
            
            return "\n".join(formatted_context)
            
        except Exception as e:
            logger.debug(f"Golden RAG 檢索失敗: {e}")
            return ""
    
    def _keyword_exact_match(self, query_text: str) -> List[Dict[str, Any]]:
        """
        關鍵字精確匹配（解決檢索衝突問題）
        
        從查詢文本中提取可能的關鍵字（數字、專有名詞），然後在 RAG 中精確匹配
        
        Returns:
            List[Dict]: 匹配的條目列表（按優先級排序）
        """
        try:
            # 提取可能的關鍵字（數字、短詞）
            import re
            
            # 提取數字（如：900、466、10W）
            numbers = re.findall(r'\d+[W萬]?', query_text)
            
            # 提取可能的專有名詞（2-5個字）
            # 這裡簡化處理，實際可以更複雜
            potential_keywords = numbers + [
                word for word in query_text.split() 
                if 2 <= len(word) <= 5 and word not in ['的', '是', '在', '有', '了', '也', '都']
            ]
            
            if not potential_keywords:
                return []
            
            # 獲取所有 RAG 條目（用於關鍵字匹配）
            all_data = self.golden_rag_collection.get(include=['documents', 'metadatas'])
            
            matches = []
            for i, doc in enumerate(all_data['documents']):
                # 檢查文檔中是否包含關鍵字
                for keyword in potential_keywords:
                    # 🔥 V34.0：支持極簡版格式【字典】關鍵字 -> 翻譯結果
                    if f'【字典】' in doc and keyword in doc:
                        # 提取關鍵字所在的部分
                        dict_match = re.search(r'【字典】([^->]+)', doc)
                        if dict_match:
                            keyword_str = dict_match.group(1).strip()
                            if keyword in keyword_str:
                                matches.append({
                                    'document': doc,
                                    'metadata': all_data['metadatas'][i],
                                    'matched_keyword': keyword,
                                    'priority': 1 if keyword in numbers else 2  # 數字優先級更高
                                })
                                break  # 每個文檔只匹配一次
                    # 兼容舊格式【術語】
                    elif f'【術語】' in doc and keyword in doc:
                        # 提取關鍵字所在的部分
                        term_match = re.search(r'【術語】([^|]+)', doc)
                        if term_match:
                            terms_str = term_match.group(1)
                            if keyword in terms_str:
                                matches.append({
                                    'document': doc,
                                    'metadata': all_data['metadatas'][i],
                                    'matched_keyword': keyword,
                                    'priority': 1 if keyword in numbers else 2  # 數字優先級更高
                                })
                                break  # 每個文檔只匹配一次
            
            # 按優先級排序（數字關鍵字優先）
            matches.sort(key=lambda x: x['priority'])
            
            return matches[:3]  # 返回前3個最佳匹配
            
        except Exception as e:
            logger.debug(f"關鍵字匹配失敗: {e}")
            return []
    
    def _retrieve_golden_rag_all(self, query_text: str, max_results: int = 3) -> List[Dict[str, Any]]:
        """
        檢索 Golden RAG（規則知識庫）- 返回所有結果（用於 CSV 輸出）
        
        返回所有檢索結果，即使相似度低也取出，用於分析
        
        Returns:
            List[Dict]: 每個 Dict 包含：
                - document: 文檔內容
                - label: 標籤
                - importance: 重要性
                - similarity: 相似度
                - distance: 距離
        """
        try:
            cleaned_query = self._clean_query_text(query_text)
            if not cleaned_query:
                return []
            
            # 檢索多筆結果（用於分析）
            results = self.golden_rag_collection.query(
                query_texts=[cleaned_query],
                n_results=max_results,
                include=['documents', 'metadatas', 'distances']
            )
            
            if not results['documents']:
                return []
            
            retrieved_cases = []
            for i in range(len(results['documents'][0])):
                doc = results['documents'][0][i]
                metadata = results['metadatas'][0][i]
                distance = results['distances'][0][i]
                similarity = 1 - distance
                
                retrieved_cases.append({
                    "document": doc,
                    "label": metadata.get('label', 'UNKNOWN'),
                    "importance": metadata.get('importance', 'medium'),
                    "similarity": similarity,
                    "distance": distance
                })
            
            return retrieved_cases
            
        except Exception as e:
            logger.debug(f"Golden RAG 檢索失敗: {e}")
            return []
    
    def _clean_query_text(self, query_text: str) -> str:
        """
        清理查詢文本
        
        移除：
        - 時間戳記
        - 編號後綴
        - 常見前綴（標題、新聞、轉貼等）
        """
        if not query_text:
            return ""
        
        # 移除時間戳記
        query_text = re.sub(r'時間：\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}', '', query_text)
        
        # 移除編號後綴
        query_text = re.sub(r'\s+\d+$', '', query_text)
        
        # 移除常見前綴
        prefixes_to_remove = [
            r"^標題：\s*", r"^\[新聞\]\s*", r"^\[轉貼\]\s*", r"^\[分享\]\s*",
            r"^用戶歷史：\s*", r"^回覆背景：\s*", r"^當前留言：\s*"
        ]
        for pattern in prefixes_to_remove:
            query_text = re.sub(pattern, "", query_text, flags=re.IGNORECASE)
        
        return query_text.strip()
    
    def _build_core_prompt(self, case: TestCase, rag_context: str) -> str:
        """
        構建核心提示詞 - v34.0 極簡版
        
        🔥 V34.0 極簡版重點：
        - RAG 只存字典（Key -> Value），不存規則
        - 兩段式思考：翻譯 + 判斷
        - 簡化流程：AI 不缺邏輯，缺的是「翻譯」
        """
        prompt = f"""
你是一位台灣政治評論分析師。你的任務是精準判斷留言對於「目標對象」的政治立場。

# 核心邏輯 (憲法)
- 目標對象 (我方): {self.target} / {self.positive_party} (以及同陣營盟友)
- 敵對陣營 (敵方): {self.negative_party} (以及該陣營人物)
- **判定公式**：
  1. 攻擊 我方 = **NEGATIVE**
  2. 攻擊 敵方 = **POSITIVE** (敵人的敵人是朋友)
  3. 幫 敵方 說話 = **NEGATIVE**
  4. 自稱 敵方支持者 = **NEGATIVE**

# 參考資料 (外部字典)
{rag_context if rag_context else "(無匹配字典，請依常識與上下文判斷)"}

# 思考與輸出流程 (Chain of Thought)
請務必依照以下步驟進行，不要跳步：
1. **Translation (翻譯)**：參考字典，將留言中的「黑話/代號」替換為「本名/白話文」。保留原始語氣，不要過度修飾。
2. **Analysis (分析)**：拆解句子結構 -> [誰] 對 [誰] 做了 [什麼動作]。
3. **Label (結論)**：根據核心邏輯產出最終標籤。

# Few-Shot Examples (範例學習)

<Example 1>
Input: "塔綠班整天只會抹黑 900，可憐哪"
RAG: 塔綠班->民進黨支持者(敵方); 900->徐巧芯(我方)
Output:
{{
  "Translation": "民進黨支持者(敵方)整天只會抹黑 徐巧芯(我方)，可憐哪",
  "Analysis": "主詞是敵方，動作是攻擊我方(徐巧芯)，但發文者在嘲笑敵方(可憐哪) -> 幫我方說話",
  "Label": "POSITIVE",
  "Confidence": 1.0,
  "Uncertain_Terms": []
}}
</Example 1>

<Example 2>
Input: "巧芯這次真的翻車了，連我也挺不下去"
RAG: 巧芯->徐巧芯(我方); 翻車->發生醜聞/失誤
Output:
{{
  "Translation": "徐巧芯(我方)這次真的發生醜聞了，連我也挺不下去",
  "Analysis": "發文者表示無法支持我方(徐巧芯)，屬於失望/批評",
  "Label": "NEGATIVE",
  "Confidence": 1.0,
  "Uncertain_Terms": []
}}
</Example 2>

<Example 3>
Input: "支持阿北，下架哥布林"
RAG: 阿北->柯文哲(友軍); 哥布林->民進黨(敵方)
Output:
{{
  "Translation": "支持 柯文哲(友軍)，下架 民進黨(敵方)",
  "Analysis": "支持友軍 + 攻擊敵方 -> 符合我方利益",
  "Label": "POSITIVE",
  "Confidence": 0.9,
  "Uncertain_Terms": []
}}
</Example 3>

---

# 正式輸入
Input: "{case.current_message}"
Output (JSON):

"""
        
        return prompt

    def call_gemini_model(self, prompt: str) -> Tuple[Dict[str, Any], float, bool, Optional[str]]:
        """Gemini 調用：支援多執行緒 API key 輪詢"""
        start_t = time.time()

        # 最多嘗試所有 Key
        for attempt in range(len(self.gemini_api_keys)):
            key = self.gemini_api_keys[self._current_key_idx % len(self.gemini_api_keys)]
            self._current_key_idx += 1

            try:
                genai.configure(api_key=key)
                model = genai.GenerativeModel("gemini-2.5-flash-lite")
                response = model.generate_content(prompt, generation_config={"temperature": 0})

                res_json = self._safe_json_decode(response.text)
                return res_json, time.time() - start_t, True, None

            except Exception as e:
                err_msg = str(e)
                logger.warning(f"🔍 API Key #{attempt + 1} 詳細錯誤: {err_msg}")

                if "429" in err_msg or "quota" in err_msg.lower() or "rate limit" in err_msg.lower():
                    wait_time = 2 + (attempt * 0.5)  # 遞增延遲
                    logger.warning(f"⚠️ API 配額限制 (429)，等待 {wait_time:.1f}s 後換 Key...")
                    time.sleep(wait_time)
                    continue
                elif "model" in err_msg.lower() or "not found" in err_msg.lower():
                    logger.error(f"❌ 模型不存在或無權限訪問: {err_msg}")
                    # 對於模型錯誤，直接返回失敗，不再嘗試其他 keys
                    return {"Label": "UNKNOWN"}, time.time() - start_t, False, f"模型錯誤: {err_msg}"
                else:
                    logger.warning(f"⚠️ 其他錯誤，嘗試下一個 Key: {err_msg}")
                    continue

        # 所有 keys 都失敗了
        final_error = f"所有 {len(self.gemini_api_keys)} 個 API Key 均已耗盡或報錯"
        logger.error(f"❌ {final_error}")
        return {"Label": "UNKNOWN"}, time.time() - start_t, False, final_error

    def call_ollama_model(self, model_name: str, prompt: str, timeout: int = 300) -> Tuple[Dict[str, Any], float, bool, Optional[str]]:
        """Ollama 調用 (保留原有邏輯)"""
        start_time = time.time()

        try:
            response = requests.post(
                f"{self.ollama_base_url}/api/generate",
                json={"model": model_name, "prompt": prompt, "stream": False},
                timeout=timeout
            )

            if response.status_code != 200:
                return {}, time.time() - start_time, False, f"HTTP {response.status_code}"

            result = response.json()
            response_text = result.get("response", "")

            # 使用統一的 JSON 解析器
            response_json = self._safe_json_decode(response_text)

            return response_json, time.time() - start_time, True, None

        except requests.exceptions.Timeout:
            return {}, time.time() - start_time, False, "請求超時"
        except Exception as e:
            logger.error(f"調用 Ollama 模型時發生錯誤: {e}")
            return {}, time.time() - start_time, False, str(e)

    def run_benchmark(self, csv_path: str, use_gemini: bool = True, output_csv: bool = True):
        """執行基準測試：每一則留言都真實調用判斷"""

        test_cases = self.load_test_cases_from_csv(csv_path)
        logger.info(f"🚀 開始執行測試，共 {len(test_cases)} 筆留言 (模式: 全模型判斷)")

        all_results = []

        # 同時並行的數量不超過 Key 的數量，以降低 429 風險
        max_workers = len(self.gemini_api_keys) if use_gemini and self.gemini_api_keys else 8

        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {
                executor.submit(self._task_unit, case, use_gemini): case
                for case in test_cases
            }

            completed_count = 0
            total_count = len(futures)
            for future in as_completed(futures):
                try:
                    result = future.result()
                    all_results.append(result)
                    completed_count += 1
                    # 🔥 減少日誌輸出：每 20 個或每 10% 進度才輸出一次（減少日誌噪音）
                    if completed_count % 20 == 0 or completed_count == total_count or (completed_count % 10 == 0 and total_count <= 50):
                        logger.info(f"📊 處理進度：{completed_count}/{total_count} ({completed_count/total_count*100:.1f}%)")
                    # 完全移除單筆案例的處理完成日誌，只保留進度信息
                except Exception as e:
                    logger.error(f"❌ 任務執行失敗: {e}")

        self._print_stats(all_results)
        
        # 🔥 保存詳細 CSV 結果
        if output_csv:
            self._save_detailed_csv(all_results, csv_path)

    def _task_unit(self, case, use_gemini):
        """單一測試任務單元"""
        # 🔥 獲取 RAG 上下文信息（用於 CSV 輸出）
        rag_context_info = self._get_rag_context_info(case.current_message)
        prompt = self.build_prompt(case)

        if use_gemini:
            res_json, duration, success, err = self.call_gemini_model(prompt)
            response = ModelResponse("Gemini-2.5-Flash", case, res_json, duration, success, err)
            # 🔥 將 RAG 上下文信息附加到 response
            response.rag_context_info = rag_context_info
            return response
        else:
            # 使用第一個可用的 Ollama 模型
            ollama_models = ["qwen2.5:14b"]
            for model in ollama_models:
                res_json, duration, success, err = self.call_ollama_model(model, prompt)
                if success:
                    response = ModelResponse(f"Ollama-{model}", case, res_json, duration, success, err)
                    response.rag_context_info = rag_context_info
                    return response

            response = ModelResponse("Ollama", case, {"Label": "UNKNOWN"}, 0, False, "所有 Ollama 模型調用失敗")
            response.rag_context_info = rag_context_info
            return response
    
    def _get_rag_context_info(self, query_text: str) -> Dict[str, Any]:
        """
        獲取 RAG 上下文信息（用於 CSV 輸出）- v17.1 增強版
        
        返回：
        - has_rag: 是否使用了 RAG（通過門檻的）
        - rag_type: RAG 類型（training/golden/both/none）
        - rag_content: RAG 內容摘要（通過門檻的）
        - training_rag_cases: 一般 RAG 檢索到的所有案例（包含低相似度）
        - golden_rag_cases: Golden RAG 檢索到的所有案例（包含低相似度）
        """
        rag_info = {
            "has_rag": False,
            "rag_type": "none",
            "rag_content": "",
            "training_rag_cases": [],  # 🔥 新增：所有檢索到的訓練案例
            "golden_rag_cases": []     # 🔥 新增：所有檢索到的 Golden 案例
        }
        
        # 檢查一般 RAG（用於提示詞）
        training_rag = ""
        if self.use_rag and self.rag_collection:
            training_rag = self._retrieve_training_rag(query_text)
            if training_rag:
                rag_info["has_rag"] = True
                rag_info["rag_type"] = "training"
                rag_info["rag_content"] = training_rag.strip()[:200]  # 限制長度
            
            # 🔥 獲取所有檢索結果（包含低相似度，用於 CSV 分析）
            rag_info["training_rag_cases"] = self._retrieve_training_rag_all(query_text, max_results=3)
        
        # 檢查 Golden RAG（用於提示詞）
        golden_rag = ""
        if self.use_golden_rag and self.golden_rag_collection:
            golden_rag = self._retrieve_golden_rag(query_text)
            if golden_rag:
                rag_info["has_rag"] = True
                if rag_info["rag_type"] == "training":
                    rag_info["rag_type"] = "both"
                else:
                    rag_info["rag_type"] = "golden"
                rag_info["rag_content"] = golden_rag.strip()[:200]  # Golden RAG 優先
            
            # 🔥 獲取所有檢索結果（包含低相似度，用於 CSV 分析）
            rag_info["golden_rag_cases"] = self._retrieve_golden_rag_all(query_text, max_results=3)
        
        return rag_info

    def load_test_cases_from_csv(self, path: str) -> List[TestCase]:
        """從 CSV 載入資料 (支援多種格式)"""
        test_cases = []
        try:
            with open(path, 'r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                for i, row in enumerate(reader):
                    # 支援多種 CSV 格式
                    msg = (row.get("當前留言") or row.get("current_message") or
                          row.get("留言內容") or row.get("message_content"))
                    lbl = (row.get("正確標籤") or row.get("ground_truth") or
                          row.get("人工修正後情感標籤") or row.get("corrected_sentiment_label"))

                    if msg and lbl:
                        test_cases.append(TestCase(
                            stage=i,
                            stage_name=f"Case_{i}",
                            proactive_history=row.get("用戶過去發言", ""),
                            reply_history=row.get("回覆背景", "") or row.get("上下文", ""),
                            current_message=msg.strip(),
                            expected_label=lbl.strip().upper(),
                            user_name=row.get("用戶名稱", "") or row.get("username", "")
                        ))
            logger.info(f"✅ 成功載入 {len(test_cases)} 筆測試案例")
            return test_cases
        except Exception as e:
            logger.error(f"❌ CSV 載入失敗: {e}")
            logger.info(f"💡 檢查 CSV 文件格式，支援的列名：留言內容, 人工修正後情感標籤, 上下文, 用戶名稱")
            return []

    def _print_stats(self, results):
        """總結統計結果"""
        success_results = [r for r in results if r.success]
        # 🔥 防護：確保 response_json 是 dict，如果是 list 則取第一個元素
        def get_label(response_json):
            if isinstance(response_json, dict):
                return response_json.get("Label")
            elif isinstance(response_json, list) and len(response_json) > 0 and isinstance(response_json[0], dict):
                return response_json[0].get("Label")
            return None
        
        correct = sum(1 for r in success_results if get_label(r.response_json) == r.test_case.expected_label)
        total = len(results)

        logger.info("\n" + "="*60)
        logger.info(f"📊 最終測試報告 (v17.0 混合版)")
        logger.info(f"   總處理數量: {total}")
        logger.info(f"   成功回應數: {len(success_results)}")
        if success_results:
            accuracy = correct / len(success_results) * 100
            logger.info(f"   標籤正確率: {accuracy:.2f}% ({correct}/{len(success_results)})")
        logger.info("="*60)
    
    def _save_detailed_csv(self, results: List[ModelResponse], input_csv_path: str):
        """
        保存詳細 CSV 結果
        
        包含欄位：
        - 原始留言
        - 預期標籤
        - 預測標籤
        - 是否正確
        - 是否使用 RAG
        - RAG 類型
        - RAG 內容
        - 預測情緒
        - Thought
        - Reasoning
        - Confidence
        - 回應時間
        - 錯誤信息
        """
        from datetime import datetime
        
        # 確定輸出目錄
        SCRIPT_DIR = Path(__file__).resolve().parent
        PROJECT_ROOT = SCRIPT_DIR.parent.parent.parent
        output_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "ai_benchmark"
        output_dir.mkdir(parents=True, exist_ok=True)
        
        # 生成文件名
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        config_name = "unknown"
        if not self.use_rag and not self.use_golden_rag:
            config_name = "no_rag"
        elif self.use_golden_rag and not self.use_rag:
            config_name = "golden_only"
        elif self.use_rag and not self.use_golden_rag:
            config_name = "rag_only"
        else:
            config_name = "rag_golden"
        
        output_csv_path = output_dir / f"detailed_results_{config_name}_{timestamp}.csv"
        
        try:
            with open(output_csv_path, 'w', encoding='utf-8-sig', newline='') as f:
                writer = csv.writer(f)
                
                # 寫入標題行
                writer.writerow([
                    "索引",
                    "原始留言",
                    "回覆背景",
                    "預期標籤",
                    "預測標籤",
                    "是否正確",
                    "預測情緒",
                    "Thought",
                    "Reasoning",
                    "Confidence",
                    "是否使用RAG",
                    "RAG類型",
                    "RAG內容摘要",
                    "一般RAG案例1_留言",
                    "一般RAG案例1_標籤",
                    "一般RAG案例1_相似度",
                    "一般RAG案例2_留言",
                    "一般RAG案例2_標籤",
                    "一般RAG案例2_相似度",
                    "一般RAG案例3_留言",
                    "一般RAG案例3_標籤",
                    "一般RAG案例3_相似度",
                    "GoldenRAG案例1_內容",
                    "GoldenRAG案例1_標籤",
                    "GoldenRAG案例1_相似度",
                    "GoldenRAG案例2_內容",
                    "GoldenRAG案例2_標籤",
                    "GoldenRAG案例2_相似度",
                    "GoldenRAG案例3_內容",
                    "GoldenRAG案例3_標籤",
                    "GoldenRAG案例3_相似度",
                    "回應時間(秒)",
                    "處理狀態",
                    "錯誤信息"
                ])
                
                # 寫入數據行
                for i, result in enumerate(results):
                    case = result.test_case
                    response_json = result.response_json
                    
                    # 獲取 RAG 信息
                    rag_info = result.rag_context_info if result.rag_context_info else {
                        "has_rag": False,
                        "rag_type": "none",
                        "rag_content": "",
                        "training_rag_cases": [],
                        "golden_rag_cases": []
                    }
                    
                    # 🔥 防護：確保 response_json 是 dict
                    if isinstance(response_json, list) and len(response_json) > 0 and isinstance(response_json[0], dict):
                        response_json = response_json[0]
                    elif not isinstance(response_json, dict):
                        response_json = {"Label": "UNKNOWN", "Confidence": 0.0, "Emotion": "", "Thought": "", "Reasoning": ""}
                    
                    # 判斷是否正確
                    
                    predicted_label = response_json.get("Label", "")
                    expected_label = case.expected_label
                    is_correct = "正確" if predicted_label == expected_label else "錯誤"
                    
                    # 🔥 提取一般 RAG 案例（最多 3 個）
                    training_cases = rag_info.get("training_rag_cases", [])
                    training_case1 = training_cases[0] if len(training_cases) > 0 else {}
                    training_case2 = training_cases[1] if len(training_cases) > 1 else {}
                    training_case3 = training_cases[2] if len(training_cases) > 2 else {}
                    
                    # 🔥 提取 Golden RAG 案例（最多 3 個）
                    golden_cases = rag_info.get("golden_rag_cases", [])
                    golden_case1 = golden_cases[0] if len(golden_cases) > 0 else {}
                    golden_case2 = golden_cases[1] if len(golden_cases) > 1 else {}
                    golden_case3 = golden_cases[2] if len(golden_cases) > 2 else {}
                    
                    # 寫入行
                    writer.writerow([
                        i + 1,
                        case.current_message,
                        case.reply_history or "無",
                        expected_label,
                        predicted_label,
                        is_correct,
                        response_json.get("Emotion", ""),
                        response_json.get("Thought", ""),
                        response_json.get("Reasoning", ""),
                        response_json.get("Confidence", ""),
                        "是" if rag_info["has_rag"] else "否",
                        rag_info["rag_type"],
                        rag_info["rag_content"],
                        # 一般 RAG 案例
                        training_case1.get("original_message", ""),
                        training_case1.get("label", ""),
                        f"{training_case1.get('similarity', 0):.3f}" if training_case1.get("similarity") else "",
                        training_case2.get("original_message", ""),
                        training_case2.get("label", ""),
                        f"{training_case2.get('similarity', 0):.3f}" if training_case2.get("similarity") else "",
                        training_case3.get("original_message", ""),
                        training_case3.get("label", ""),
                        f"{training_case3.get('similarity', 0):.3f}" if training_case3.get("similarity") else "",
                        # Golden RAG 案例
                        golden_case1.get("document", ""),
                        golden_case1.get("label", ""),
                        f"{golden_case1.get('similarity', 0):.3f}" if golden_case1.get("similarity") else "",
                        golden_case2.get("document", ""),
                        golden_case2.get("label", ""),
                        f"{golden_case2.get('similarity', 0):.3f}" if golden_case2.get("similarity") else "",
                        golden_case3.get("document", ""),
                        golden_case3.get("label", ""),
                        f"{golden_case3.get('similarity', 0):.3f}" if golden_case3.get("similarity") else "",
                        f"{result.response_time:.2f}",
                        "成功" if result.success else "失敗",
                        result.error or ""
                    ])
            
            logger.info(f"📄 詳細 CSV 結果已保存至: {output_csv_path}")
            
        except Exception as e:
            logger.error(f"❌ 保存 CSV 失敗: {e}")
            import traceback
            logger.debug(traceback.format_exc())

def main():
    """主函數：支援多種 RAG 配置測試"""
    parser = argparse.ArgumentParser(description="AI 模型基準測試 - RAG 配置比較 v15.1")
    parser.add_argument(
        "--config",
        choices=["no_rag", "golden_only", "rag_2000", "rag_2000_golden"],
        help="單項 RAG 配置測試 (用於手動測試)"
    )
    parser.add_argument(
        "--rag_size",
        type=str,
        choices=["200", "600", "1000", "all"],
        default="all",
        help="RAG collection 大小 (只在選擇 rag_2000 時有效): 200/600/1000/all"
    )
    parser.add_argument(
        "--target",
        default="徐巧芯",
        help="測試目標人物"
    )
    parser.add_argument(
        "--production_mode",
        action="store_true",
        default=False,
        help="使用完整推理模式 (包含 Logic_Trace)"
    )
    parser.add_argument(
        "--csv_file",
        help="指定測試 CSV 文件路徑 (預設自動尋找最新)"
    )
    parser.add_argument(
        "--list_configs",
        action="store_true",
        help="列出所有可用的 RAG 配置"
    )
    parser.add_argument(
        "--gemini",
        action="store_true",
        help="🚀 自動比較所有四種 RAG 配置 (無RAG/黃金RAG/一般RAG2000/雙重RAG) 並生成綜合報告"
    )

    args = parser.parse_args()

    # 列出配置選項
    if args.list_configs:
        print("🔧 可用的 RAG 配置:")
        print("  no_rag          - 不使用任何 RAG")
        print("  golden_only     - 只使用黃金知識庫 RAG")
        print("  rag_2000        - 使用一般 RAG (2000 筆案例)")
        print("  rag_2000_golden - 使用一般 RAG (2000) + 黃金知識庫")
        print()
        print("📊 測試命令範例:")
        print("  python ai_model_benchmark_test.py --config no_rag")
        print("  python ai_model_benchmark_test.py --config golden_only")
        print("  python ai_model_benchmark_test.py --config rag_2000")
        print("  python ai_model_benchmark_test.py --config rag_2000_golden")
        print("  python ai_model_benchmark_test.py --gemini  # 自動比較所有配置")
        return

    # 🚀 自動比較模式：執行所有四種配置並生成綜合報告（只有在沒有指定 --config 時才執行）
    if args.gemini and not args.config:
        run_gemini_comparison(args)
        return

    # 如果指定了 --config，執行單一配置測試
    if not args.config:
        logger.error("❌ 請指定 --config 參數來測試單一配置，或使用 --gemini 來比較所有配置")
        logger.info("💡 使用 --list_configs 查看所有可用配置")
        return

    # 根據配置設置參數
    config_name = args.config
    if config_name == "no_rag":
        use_rag = False
        use_golden_rag = False
        rag_collection_name = None
        config_desc = "無 RAG"
    elif config_name == "golden_only":
        use_rag = False
        use_golden_rag = True
        rag_collection_name = None
        config_desc = "只用黃金 RAG"
    elif config_name == "rag_2000":
        use_rag = True
        use_golden_rag = False
        # 格式：political_stance_fixes_bge_m3_{size}，其中 size 為 20/600/1000/all
        rag_collection_name = f"political_stance_fixes_bge_m3_{args.rag_size}"
        size_desc = "全部" if args.rag_size == "all" else f"{args.rag_size} 筆"
        config_desc = f"一般 RAG {size_desc}"
    elif config_name == "rag_2000_golden":
        use_rag = True
        use_golden_rag = True
        # 格式：political_stance_fixes_bge_m3_{size}，其中 size 為 20/600/1000/all
        rag_collection_name = f"political_stance_fixes_bge_m3_{args.rag_size}"
        size_desc = "全部" if args.rag_size == "all" else f"{args.rag_size} 筆"
        config_desc = f"一般 RAG {size_desc} + 黃金 RAG"

    logger.info(f"🚀 開始測試配置: {config_desc}")
    logger.info(f"   Target: {args.target}")
    logger.info(f"   Production Mode: {args.production_mode}")

    # 獲取專案根目錄
    SCRIPT_DIR = Path(__file__).resolve().parent
    PROJECT_ROOT = SCRIPT_DIR.parent.parent.parent

    # 確定測試文件
    if args.csv_file:
        test_csv = args.csv_file
        if not Path(test_csv).exists():
            logger.error(f"❌ 指定文件不存在: {test_csv}")
            return
    else:
        # 自動尋找最新的測試集
        test_data_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "test_data"
        test_csv_files = list(test_data_dir.glob("test_data_clean*.csv"))

        if test_csv_files:
            test_csv = str(max(test_csv_files, key=lambda p: p.stat().st_mtime))
            logger.info(f"📂 自動選擇最新測試集: {Path(test_csv).name}")
        else:
            logger.error("❌ 找不到測試集 CSV 文件")
            logger.info(f"💡 請確保測試文件位於: {test_data_dir}")
            logger.info("💡 文件命名格式: sentiment_rerun_test_*.csv")
            return

    # 初始化測試器
    tester = ModelTester(
        target=args.target,
        use_rag=use_rag,
        use_golden_rag=use_golden_rag,
        rag_collection_name=rag_collection_name,
        production_mode=args.production_mode
    )

    # 執行測試
    tester.run_benchmark(test_csv, use_gemini=True)

def run_gemini_comparison(args):
    """🚀 自動比較所有四種 RAG 配置並生成綜合報告"""

    # 四種配置定義（支援 20/600/1000/all）
    rag_size_str = args.rag_size
    size_desc = "全部" if rag_size_str == "all" else f"{rag_size_str} 筆"
    rag_collection_name = f"political_stance_fixes_bge_m3_{rag_size_str}"
    
    configs = [
        {"name": "no_rag", "use_rag": False, "use_golden_rag": False, "rag_collection_name": None, "desc": "無 RAG"},
        {"name": "golden_only", "use_rag": False, "use_golden_rag": True, "rag_collection_name": None, "desc": "只用黃金 RAG"},
        {"name": "rag_2000", "use_rag": True, "use_golden_rag": False, "rag_collection_name": rag_collection_name, "desc": f"一般 RAG {size_desc}"},
        {"name": "rag_2000_golden", "use_rag": True, "use_golden_rag": True, "rag_collection_name": rag_collection_name, "desc": f"一般 RAG {size_desc} + 黃金 RAG"},
    ]

    logger.info("🚀 開始 Gemini RAG 配置自動比較測試")
    logger.info(f"   Target: {args.target}")
    logger.info(f"   Production Mode: {args.production_mode}")
    logger.info(f"   將測試 {len(configs)} 種配置")
    logger.info("=" * 80)

    # 獲取測試數據
    SCRIPT_DIR = Path(__file__).resolve().parent
    PROJECT_ROOT = SCRIPT_DIR.parent.parent.parent

    if args.csv_file:
        test_csv = args.csv_file
    else:
        test_data_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "test_data"
        test_csv_files = list(test_data_dir.glob("sentiment_rerun_test_*.csv"))
        if test_csv_files:
            test_csv = str(max(test_csv_files, key=lambda p: p.stat().st_mtime))
        else:
            logger.error("❌ 找不到測試 CSV 文件")
            return

    logger.info(f"📂 測試數據: {Path(test_csv).name}")

    # 執行所有配置測試
    comparison_results = []

    for i, config in enumerate(configs, 1):
        logger.info(f"\n🔄 [{i}/{len(configs)}] 測試配置: {config['desc']}")
        logger.info("-" * 60)

        try:
            # 創建測試器
            tester = ModelTester(
                target=args.target,
                use_rag=config["use_rag"],
                use_golden_rag=config["use_golden_rag"],
                rag_collection_name=config["rag_collection_name"],
                production_mode=args.production_mode
            )

            # 載入測試案例
            test_cases = tester.load_test_cases_from_csv(test_csv)
            if not test_cases:
                logger.error(f"❌ 配置 {config['name']} 無法載入測試案例")
                continue

            logger.info(f"✅ 載入 {len(test_cases)} 筆測試案例")

            # 實際執行測試
            all_results = []
            successful_tests = 0
            correct_predictions = 0
            total_response_time = 0

            logger.info(f"🚀 開始測試 {len(test_cases)} 筆案例...")

            # 使用 ThreadPoolExecutor 來執行測試 (限制並發數避免過載)
            max_workers = min(3, len(tester.gemini_api_keys)) if tester.gemini_api_keys else 1

            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = {executor.submit(tester._task_unit, case, True): case for case in test_cases}

                completed_count = 0
                for future in as_completed(futures):
                    try:
                        result = future.result()
                        all_results.append(result)
                        completed_count += 1

                        # 每處理 10 個案例顯示進度
                        if completed_count % 10 == 0:
                            logger.info(f"📊 已完成 {completed_count}/{len(test_cases)} 筆案例")

                        # 調試信息
                        if result.success:
                            successful_tests += 1
                            total_response_time += result.response_time

                            # 檢查預測是否正確
                            # 🔥 防護：確保 response_json 是 dict
                            response_json = result.response_json
                            if isinstance(response_json, list) and len(response_json) > 0 and isinstance(response_json[0], dict):
                                response_json = response_json[0]
                            elif not isinstance(response_json, dict):
                                response_json = {"Label": "UNKNOWN"}
                            
                            predicted = response_json.get("Label", "")
                            expected = result.test_case.expected_label

                            if predicted == expected:
                                correct_predictions += 1

                            logger.debug(f"✅ 成功: {predicted} == {expected}")
                        else:
                            logger.debug(f"❌ 失敗: {result.error}")

                    except Exception as e:
                        logger.error(f"測試執行異常: {e}")
                        completed_count += 1

            logger.info(f"✅ 測試完成: {successful_tests}/{len(test_cases)} 成功")

            # 計算統計
            accuracy = correct_predictions / successful_tests if successful_tests > 0 else 0
            avg_response_time = total_response_time / successful_tests if successful_tests > 0 else 0

            result = {
                "config_name": config["name"],
                "description": config["desc"],
                "total_cases": len(test_cases),
                "successful_tests": successful_tests,
                "correct_predictions": correct_predictions,
                "accuracy": accuracy,
                "avg_response_time": avg_response_time,
                "all_results": all_results  # 🔥 保存詳細結果用於 CSV 輸出
            }

            comparison_results.append(result)
            
            # 🔥 為每個配置保存詳細 CSV
            tester._save_detailed_csv(all_results, test_csv)

            logger.info("✅ 配置測試完成")
            logger.info(f"   準確率: {accuracy:.2f}")
            logger.info(f"   平均響應時間: {avg_response_time:.2f} 秒")

        except Exception as e:
            logger.error(f"❌ 配置 {config['name']} 測試失敗: {e}")
            continue

    # 生成綜合比較報告
    generate_comparison_report(comparison_results, args)

def generate_comparison_report(results, args):
    """生成綜合比較報告"""

    logger.info("\n" + "=" * 80)
    logger.info("📊 Gemini RAG 配置比較報告")
    logger.info("=" * 80)

    # 表格格式輸出
    header = "| 配置 | 說明 | 測試案例 | 成功數 | 正確預測 | 準確率 | 平均時間 |"
    separator = "|------|------|----------|--------|----------|--------|----------|"

    print(header)
    print(separator)

    # 數據行
    for result in results:
        desc = result["description"]
        total = result["total_cases"]
        success = result["successful_tests"]
        correct = result["correct_predictions"]
        accuracy = result["accuracy"]
        time = result["avg_response_time"]

        row = f"| {result['config_name']} | {desc} | {total} | {success} | {correct} | {accuracy:.2f} | {time:.2f}s |"
        print(row)

    print()

    # 分析總結
    if results:
        best_config = max(results, key=lambda x: x["accuracy"])
        logger.info("🎯 最佳配置:")
        logger.info(f"   {best_config['description']} (準確率: {best_config['accuracy']:.2f})")
        logger.info(f"   提升幅度: +{(best_config['accuracy'] - min(r['accuracy'] for r in results)):.1f} vs 最低配置")
        # 效能分析
        logger.info("\n⚡ 效能分析:")
        for result in sorted(results, key=lambda x: x["accuracy"], reverse=True):
            logger.info(f"   {result['description']}: {result['accuracy']:.1f} ({result['avg_response_time']:.2f}s)")
        # 建議
        logger.info("\n💡 建議:")
        logger.info("   • 使用最佳配置進行生產環境部署")
        logger.info("   • 考慮準確率 vs 效能的權衡")
        logger.info("   • RAG 組合通常提供最佳平衡")

    # 保存報告到文件
    from datetime import datetime
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    report_file = f"rag_comparison_report_{timestamp}.txt"

    try:
        with open(report_file, 'w', encoding='utf-8') as f:
            f.write("Gemini RAG 配置比較報告\n")
            f.write(f"測試時間: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
            f.write(f"目標人物: {args.target}\n")
            f.write(f"推理模式: {'完整' if args.production_mode else '簡化'}\n\n")

            f.write("配置比較結果:\n")
            for result in results:
                f.write(f"• {result['description']}: 準確率 {result['accuracy']:.2f} ({result['correct_predictions']}/{result['successful_tests']})\n")

            if results:
                best = max(results, key=lambda x: x["accuracy"])
                f.write(f"\n最佳配置: {best['description']} (準確率: {best['accuracy']:.2f})\n")

        logger.info(f"📄 詳細報告已保存至: {report_file}")

    except Exception as e:
        logger.error(f"❌ 無法保存報告文件: {e}")

    logger.info("=" * 80)
    logger.info("🎉 RAG 配置比較測試完成！")

if __name__ == "__main__":
    main()
