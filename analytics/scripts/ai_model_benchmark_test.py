#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI 模型基準測試腳本 - 政治輿情分析四階段測試

測試 Qwen2.5 系列模型在政治輿情分析任務上的表現：
- Qwen2.5-7B (🔥 最強推薦：極快、格式穩定、中文語境強)
- Qwen2.5-14B (邏輯更厚實，速度比 DeepSeek-R1 快 10 倍)
- qwen2:7b-instruct-q4_K_M (輕量級版本)

測試階段：
1. 直觀口號（基礎測試）
2. 政黨/政治人物替代（邏輯轉換測試）
3. 反諷與雙關（語意理解測試）
4. 上下文關聯（+1 測試，最難）

輸出格式：CSV 檔案，包含每個模型對每個測試案例的 JSON 回應
"""

import json
import csv
import time
import logging
import requests
from typing import Dict, List, Any, Optional, Tuple
from dataclasses import dataclass
from pathlib import Path
import traceback
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
import multiprocessing

# 獲取專案根目錄（腳本在 backend/analytics/scripts/，向上三層到專案根目錄）
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent.parent  # backend/analytics/scripts -> backend/analytics -> backend -> 專案根目錄

# ChromaDB RAG 系統（可選，需要安裝 chromadb）
try:
    import chromadb
    from chromadb.utils import embedding_functions
    CHROMADB_AVAILABLE = True
except ImportError:
    CHROMADB_AVAILABLE = False

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    handlers=[
        logging.FileHandler('ai_model_benchmark.log', encoding='utf-8'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# 如果 ChromaDB 未安裝，記錄警告
if not CHROMADB_AVAILABLE:
    logger.warning("ChromaDB 未安裝，RAG 功能將被禁用。安裝方式：pip install chromadb sentence-transformers")
@dataclass
class TestCase:
    """測試案例資料結構（v5：三維度輸入 + 情緒判斷）"""
    stage: int
    stage_name: str
    proactive_history: str  # 該用戶過去的主動發言
    reply_history: str      # 當前留言所回覆的對象內容 (Context)
    current_message: str    # 目標留言
    expected_label: str
    expected_emotion: str = ""  # 預期情緒（可選，用於驗證情緒判斷準確率）
    description: str = ""
    user_name: str = ""  # 🔥 用戶名稱（用於詳細結果輸出）


@dataclass
class ModelResponse:
    """模型回應資料結構"""
    model_name: str
    test_case: TestCase
    response_json: Dict[str, Any]
    response_time: float
    success: bool
    error: Optional[str] = None


class ModelTester:
    """AI 模型測試器"""
    
    def __init__(self, target: str = "徐巧芯", positive_party: str = "國民黨", negative_party: str = "民進黨", 
                 use_rag: bool = True, show_prompt: bool = False, max_rag_items: Optional[int] = None,
                 rag_collection_name: Optional[str] = None, debug_mode: bool = False,
                 use_golden_rag: bool = False, golden_rag_collection_name: str = "political_stance_golden_knowledge"):
        self.target = target
        self.positive_party = positive_party
        self.negative_party = negative_party
        self.use_rag = use_rag and CHROMADB_AVAILABLE
        self._show_prompt = show_prompt  # 控制是否顯示完整提示詞
        self.max_rag_items = max_rag_items  # 🔥 限制 RAG 項目數（用於測試，None 表示不限制）
        self.rag_collection_name = rag_collection_name  # 🔥 自定義 RAG collection 名稱（例如：political_stance_fixes_300）
        self.debug_mode = debug_mode  # 🔥 v7.1：Debug 思考模式（顯示推理全紀錄）
        self.use_golden_rag = use_golden_rag and CHROMADB_AVAILABLE  # 🔥 v7.3：是否使用黃金知識庫
        self.golden_rag_collection_name = golden_rag_collection_name  # 🔥 v7.3：黃金知識庫 collection 名稱
        
        # Ollama 配置
        self.ollama_base_url = "http://localhost:11434"
        
        # ChromaDB RAG 系統初始化（可選）
        self.rag_collection = None
        self.golden_rag_collection = None  # 🔥 v7.3：黃金知識庫 collection
        if self.use_rag or self.use_golden_rag:
            self._init_rag_system()
        
        # 模型配置（生產環境：僅使用 Qwen2.5-14B，測試結果顯示 100% 準確率）
        self.models = {
            "Qwen2.5-14B": {
                "type": "ollama",
                "model_name": "qwen2.5:14b",
                "description": "🔥 生產環境推薦：100% 準確率（14/14），平均回應時間 9.02 秒，所有測試階段均通過"
            }
        }
        
        # 其他模型測試結果：
        # - Qwen2.5-7B: 71.4% 準確率（10/14），平均回應時間 6.81 秒
        # - qwen2:7b-instruct-q4_K_M: 50.0% 準確率（7/14），平均回應時間 4.04 秒
        # - DeepSeek-R1-14B: 不適合生產環境（思考過程吃掉 tokens，format:json 衝突）

    def _init_rag_system(self):
        """初始化 ChromaDB RAG 系統（升級至 BGE-M3）"""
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
            rag_path = PROJECT_ROOT / "backend" / "rag_memory"
            client = chromadb.PersistentClient(path=str(rag_path))
            
            # 🔥 使用自定義 collection 名稱（如果指定），否則使用預設名稱
            # 如果使用 BGE-M3，建議使用新的 collection 名稱避免污染舊數據
            collection_name = self.rag_collection_name or "political_stance_fixes"
            if hasattr(self, 'embedding_model') and "bge-m3" in str(type(self.embedding_model)).lower():
                # 如果使用 BGE-M3，建議使用新名稱
                if collection_name == "political_stance_fixes":
                    collection_name = "political_stance_fixes_bge_m3"
                    logger.info(f"💡 使用 BGE-M3，建議使用新 collection: {collection_name}")
            
            # 🔥 如果 collection 已存在但使用不同的 embedding function，先刪除再創建
            try:
                existing_collection = client.get_collection(name=collection_name)
                # 檢查 embedding function 是否匹配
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
            
            # 🔥 v7.3：初始化主 RAG collection（如果啟用）
            if self.use_rag:
                self.rag_collection = client.get_or_create_collection(
                    name=collection_name,
                    embedding_function=emb_fn
                )
                logger.info(f"✅ ChromaDB RAG 系統初始化完成（Collection: {collection_name}）")
                
                # 🔥 獲取 RAG 集合的總數（用於測試）
                try:
                    all_data = self.rag_collection.get()
                    self.rag_total_count = len(all_data.get('ids', []))
                    logger.info(f"📊 RAG 集合總數: {self.rag_total_count} 筆")
                except Exception as e:
                    logger.warning(f"⚠️ 無法獲取 RAG 集合總數: {e}")
                    self.rag_total_count = 0
            else:
                self.rag_collection = None
                self.rag_total_count = 0
            
            # 🔥 v7.3：初始化黃金知識庫 collection（如果啟用）
            if self.use_golden_rag:
                try:
                    self.golden_rag_collection = client.get_or_create_collection(
                        name=self.golden_rag_collection_name,
                        embedding_function=emb_fn
                    )
                    golden_count = len(self.golden_rag_collection.get().get('ids', []))
                    logger.info(f"✅ 黃金知識庫初始化完成（Collection: {self.golden_rag_collection_name}，總數: {golden_count} 筆）")
                except Exception as e:
                    logger.warning(f"⚠️ 黃金知識庫初始化失敗: {e}")
                    self.golden_rag_collection = None
            else:
                self.golden_rag_collection = None
        except Exception as e:
            logger.warning(f"⚠️ ChromaDB RAG 系統初始化失敗: {e}")
            self.use_rag = False
            self.rag_collection = None
            self.rag_total_count = 0

    def get_dynamic_few_shot(self, context: str, current_message: str, max_rag_items: Optional[int] = None, similarity_threshold: float = 0.75) -> Tuple[str, float]:
        """
        🔥 v7.4：距離加權查詢策略
        - Golden RAG 相似度 > 0.80：100% 採納，不讀取 Main RAG
        - Golden RAG 相似度 0.65-0.80：與 Main RAG 混合判斷
        - Golden RAG 相似度 < 0.65：主要使用 Main RAG
        
        相似度閾值：
        - Golden RAG: 0.70（較寬鬆，因為字典很重要）
        - Main RAG: 0.75（較嚴格，因為案例若不夠像會產生干擾）
        """
        """
        根據當前留言和上下文，從 RAG 抓取最相關的案例（v7.3：支援多 collection 查詢）
        
        Args:
            context: 上下文
            current_message: 當前留言
            max_rag_items: 最大 RAG 項目數（用於測試，None 表示不限制）
                         注意：這只是標記，實際查詢仍從整個集合查詢，但會記錄使用的 RAG 數量
            similarity_threshold: 相似度閾值（預設 0.75，v7 調升以確保高品質案例），只有高於此閾值的案例才會被使用
        
        Returns:
            Tuple[str, float]: (few_shot_text, max_similarity_score)
        """
        # 🔥 v7.3：如果兩個 collection 都沒有啟用，直接返回
        if (not self.use_rag or not self.rag_collection) and (not self.use_golden_rag or not self.golden_rag_collection):
            return "", 0.0
        
        try:
            # 🔥 v7.1：拼接檢索 - 確保向量搜尋能考慮到「人格背景」
            # 格式：用戶歷史：{proactive_history} | 回覆背景：{reply_context} | 當前留言：{target_message}
            if context:
                query_text = f"{context} | 當前留言：{current_message}"
            else:
                query_text = f"當前留言：{current_message}"
            
            # 🔥 如果指定了 max_rag_items，檢查 RAG 總數
            # 注意：ChromaDB 的 query 會從整個集合查詢，我們無法真正限制集合大小
            # 但我們可以記錄當前 RAG 集合的數量，用於統計
            if max_rag_items is not None and hasattr(self, 'rag_total_count'):
                # 如果 RAG 總數超過限制，記錄警告（但實際查詢仍會使用全部）
                if self.rag_total_count > max_rag_items:
                    logger.debug(f"⚠️ RAG 集合有 {self.rag_total_count} 筆，但測試限制為 {max_rag_items} 筆（實際查詢仍使用全部）")
            
            # 🔥 v7.3：多 collection 查詢策略
            # 1. 優先查詢黃金知識庫（如果啟用）
            # 2. 然後查詢主 RAG collection（如果啟用）
            # 3. 合併結果並按優先級排序
            
            all_candidates = []
            
            # 🔥 v7.4：查詢黃金知識庫（優先權最高，使用較寬鬆的閾值 0.70）
            golden_similarity_threshold = 0.70  # 🔥 v7.4：Golden RAG 使用較寬鬆的閾值，因為字典很重要
            golden_high_confidence_threshold = 0.80  # 🔥 v7.4：高信心度閾值，超過此值則 100% 採納
            golden_max_similarity = 0.0
            golden_high_confidence_found = False
            
            if self.use_golden_rag and self.golden_rag_collection:
                try:
                    golden_results = self.golden_rag_collection.query(
                        query_texts=[query_text],
                        n_results=10,  # 黃金知識庫優先，取 Top-10
                        include=['documents', 'metadatas', 'distances']
                    )
                    if golden_results['documents'] and len(golden_results['documents'][0]) > 0:
                        distances = golden_results.get('distances', [[]])
                        if distances and len(distances[0]) > 0:
                            similarities = [max(0.0, min(1.0, 1.0 - dist)) for dist in distances[0]]
                            golden_max_similarity = max(similarities) if similarities else 0.0
                            
                            for idx, (doc, meta, similarity) in enumerate(zip(
                                golden_results['documents'][0],
                                golden_results['metadatas'][0],
                                similarities
                            )):
                                if similarity >= golden_similarity_threshold:
                                    label = meta.get('label', '')
                                    if label in ['POSITIVE', 'NEGATIVE']:
                                        category = meta.get('category', 'dictionary')
                                        importance = meta.get('importance', 'high')  # 黃金知識庫預設高重要性
                                        
                                        # 🔥 v7.4：檢查是否為高信心度匹配
                                        if similarity >= golden_high_confidence_threshold:
                                            golden_high_confidence_found = True
                                        
                                        # 🔥 v7.4：標記來源為黃金知識庫，並記錄相似度
                                        all_candidates.append((doc, meta, similarity, importance, category, 'golden'))
                except Exception as e:
                    logger.debug(f"⚠️ 黃金知識庫查詢失敗: {e}")
            
            # 🔥 v7.4：查詢主 RAG collection（使用較嚴格的閾值 0.75）
            # 只有在 Golden RAG 沒有高信心度匹配時才查詢主 RAG
            main_rag_similarity_threshold = 0.75  # 🔥 v7.4：Main RAG 使用較嚴格的閾值，因為案例若不夠像會產生干擾
            
            if self.use_rag and self.rag_collection:
                # 🔥 v7.4：如果 Golden RAG 有高信心度匹配（>0.80），跳過主 RAG 查詢
                if not golden_high_confidence_found:
                    try:
                        rag_results = self.rag_collection.query(
                            query_texts=[query_text],
                            n_results=15,  # 🔥 v7.4：增加查詢數量，以便過濾分類
                            include=['documents', 'metadatas', 'distances']
                        )
                        if rag_results['documents'] and len(rag_results['documents'][0]) > 0:
                            distances = rag_results.get('distances', [[]])
                            if distances and len(distances[0]) > 0:
                                similarities = [max(0.0, min(1.0, 1.0 - dist)) for dist in distances[0]]
                                
                                # 🔥 v7.4：距離加權邏輯
                                # 如果 Golden RAG 相似度在 0.65-0.80 之間，需要與 Main RAG 混合判斷
                                # 如果 Golden RAG 相似度 < 0.65，主要使用 Main RAG
                                
                                for idx, (doc, meta, similarity) in enumerate(zip(
                                    rag_results['documents'][0],
                                    rag_results['metadatas'][0],
                                    similarities
                                )):
                                    if similarity >= main_rag_similarity_threshold:
                                        label = meta.get('label', '')
                                        if label in ['POSITIVE', 'NEGATIVE']:
                                            category = meta.get('category', 'example')
                                            importance = meta.get('importance', 'medium')
                                            
                                            # 🔥 v7.4：如果 Golden RAG 相似度在 0.65-0.80 之間，降低 Main RAG 的權重
                                            # 通過調整 importance 來實現距離加權
                                            if 0.65 <= golden_max_similarity < 0.80:
                                                # Golden RAG 有中等相關性，Main RAG 權重降低
                                                if importance == "high":
                                                    importance = "medium"
                                                elif importance == "medium":
                                                    importance = "low"
                                            
                                            # 🔥 v7.4：標記來源為主 RAG
                                            all_candidates.append((doc, meta, similarity, importance, category, 'main'))
                    except Exception as e:
                        logger.debug(f"⚠️ 主 RAG collection 查詢失敗: {e}")
                else:
                    logger.debug(f"✅ Golden RAG 有高信心度匹配（{golden_max_similarity:.3f} >= 0.80），跳過主 RAG 查詢")
            
            # 🔥 v7.3：如果沒有候選資料，直接返回
            if not all_candidates:
                return "", 0.0
            
            # 🔥 v7.4：合併結果並按優先級排序（加入距離加權邏輯）
            # 優先級：1. 來源（golden > main） 2. 類別（dictionary > rule > example） 3. 重要性（high > medium > low） 4. 相似度
            # 🔥 v7.4：如果 Golden RAG 有高信心度匹配（>0.80），優先使用 Golden RAG，過濾掉 Main RAG
            if golden_high_confidence_found:
                # 高信心度 Golden RAG 優先，只保留 Golden RAG 或相似度極高的 Main RAG（>0.85）
                all_candidates = [c for c in all_candidates if c[5] == 'golden' or (c[5] == 'main' and c[2] >= 0.85)]
                logger.debug(f"✅ Golden RAG 高信心度匹配，過濾後候選數：{len(all_candidates)}")
            
            all_candidates.sort(key=lambda x: (
                x[5] != 'golden',  # golden 優先
                x[4] != 'dictionary',  # dictionary 優先
                x[3] != 'high',  # high importance 優先（考慮距離加權後的 importance）
                x[3] == 'low',  # low importance 最後（距離加權後降低的 Main RAG）
                -x[2]  # 相似度降序
            ))
            
            # 🔥 v7.3：分離字典類和案例類資料（已經排序好的候選資料）
            dictionary_candidates = [c for c in all_candidates if c[4] == 'dictionary']
            example_candidates = [c for c in all_candidates if c[4] != 'dictionary']
            
            # 計算最大相似度
            max_similarity = max([c[2] for c in all_candidates]) if all_candidates else 0.0
            
            few_shot_text = ""
            used_count = 0
            
            # 🔥 v7.3：優先處理字典類資料（已經排序，直接使用）
            for doc, meta, similarity, importance, category, source in dictionary_candidates[:2]:  # 最多使用 2 個字典資料
                label = meta.get('label', '')
                
                # 🔥 v7.3：字典類資料直接顯示，標記來源
                source_mark = "（Golden）" if source == 'golden' else ""
                confidence_note = "（字典類資料，信心度：1.0）" if importance == "high" else f"（字典類資料，相似度：{similarity:.3f}）"
                few_shot_text += f"字典規則 {used_count + 1}{source_mark}：{doc} → 標籤：{label}{confidence_note}\n"
                
                used_count += 1
            
            # 🔥 v7.3：如果字典類資料不足 2 個，補充案例類資料
            if used_count < 2:
                remaining_slots = 2 - used_count
                for doc, meta, similarity, importance, category, source in example_candidates[:remaining_slots]:
                    # 🔥 v7.3：案例類資料顯示格式
                    display_context = meta.get('context', '')
                    display_message = meta.get('message', doc)
                    label = meta.get('label', '')
                    source_mark = "（Golden）" if source == 'golden' else ""
                    
                    # 🔥 v7.3：根據重要性判斷信心度
                    if importance == "high":
                        confidence_note = f"（高重要性案例，相似度：{similarity:.3f}）"
                    else:
                        confidence_note = f"（相似度：{similarity:.3f}）"
                    
                    if display_context:
                        few_shot_text += f"案例 {used_count + 1}{source_mark}：上下文「{display_context}」+ 留言「{display_message}」→ 標籤：{label}{confidence_note}（原因：{meta.get('reason', 'N/A')}）\n"
                    else:
                        few_shot_text += f"案例 {used_count + 1}{source_mark}：留言「{display_message}」→ 標籤：{label}{confidence_note}（原因：{meta.get('reason', 'N/A')}）\n"
                    
                    used_count += 1
            
            # 如果沒有找到高相似度的案例，記錄警告
            if used_count == 0:
                if max_similarity > 0:
                    logger.debug(f"⚠️ RAG 查詢最高相似度 {max_similarity:.3f} 低於閾值 {similarity_threshold}，未使用任何案例（v7：寧可不參考，也不要參考錯誤案例）")
                else:
                    logger.debug(f"⚠️ RAG 查詢無結果")
            
            return few_shot_text, max_similarity
        except Exception as e:
            logger.warning(f"⚠️ RAG 查詢失敗: {e}")
            return "", 0.0

    def save_correction(self, proactive_history: str = "", reply_history: str = "", current_message: str = "",
                        correct_label: str = "", message_type: str = "", reason: str = "",
                        context: str = "", message: str = "", structured_format: bool = False):
        """
        當發現誤判時，將案例存入 RAG 資料庫（v7.1：支援結構化格式）
        
        Args:
            proactive_history: 主動留言歷史
            reply_history: 回覆互動歷史
            current_message: 當前目標留言
            correct_label: 正確標籤
            message_type: 留言類型（PROACTIVE/REACTIVE）
            reason: 原因
            context: 舊版參數（向後兼容）
            message: 舊版參數（向後兼容）
            structured_format: v7.1 新增 - 是否使用結構化格式（術語解碼、邏輯修正）
        """
        # 🔥 v7.3：支援 Golden RAG collection
        # 如果使用 Golden RAG，檢查 golden_rag_collection；否則檢查 rag_collection
        target_collection = self.golden_rag_collection if (self.use_golden_rag and not self.use_rag) else self.rag_collection
        if not target_collection:
            return
        
        # 🔥 v4：向後兼容舊版 API
        if context and not proactive_history and not reply_history:
            proactive_history = context
            reply_history = ""
        
        if message and not current_message:
            current_message = message
        
        try:
            # 🔥 v7.3：支援結構化格式（術語解碼、邏輯修正）
            if structured_format:
                # 🔥 v7.3：結構化格式直接存儲，不經過模板包裝
                # 這樣可以讓向量搜尋更直覺，提高命中率
                # 格式：[術語字典] 詞彙：「XXX」。語境：YYY。在罷免案中：ZZZ。標籤：POS/NEG
                # 或：[事件補丁] 關鍵字：XXX。背景：YYY。語境：ZZZ。在罷免案中：AAA。標籤：POS/NEG
                full_text = current_message or message
                # 🔥 v7.3：對於結構化格式，不添加「用戶歷史」、「回覆背景」等前綴
                # 直接使用 document_text 作為 Document，提升向量搜尋準確性
            else:
                # 🔥 v7.1：拼接檢索格式 - 確保向量搜尋能考慮到「人格背景」
                full_text_parts = []
                if proactive_history:
                    full_text_parts.append(f"用戶歷史：{proactive_history}")
                if reply_history:
                    full_text_parts.append(f"回覆背景：{reply_history}")
                if current_message:
                    full_text_parts.append(f"當前留言：{current_message}")
                
                full_text = " | ".join(full_text_parts) if full_text_parts else current_message or message
            
            # 🔥 v5：偵測網路黑話（包含新增的高權重黑話）
            slang_detected = []
            slang_keywords = [
                "青鳥", "1450", "綠共", "側翼", "小草", "藍白合", "藍白拖", "割草", "猥瑣慾為", "巧芯",
                "塔綠班", "冥浸洞", "萬惡綠共", "青眠鳥", "青鳥看不懂", "檢調無恥", "大罷免大成功", "肥貓", "次元切割"
            ]
            for keyword in slang_keywords:
                if keyword in full_text:
                    slang_detected.append(keyword)
            
            # 使用完整文本的 hash 作為 ID，避免重複
            msg_id = str(hash(full_text))
            
            # 🔥 檢查 rag_collection 是否有效
            if self.rag_collection is None:
                logger.warning(f"⚠️ RAG collection 為 None，無法存入數據")
                return
            
            # 🔥 v6.2：檢測資料類別（術語定義、規則、案例）
            category = "example"  # 默認為案例
            importance = "medium"  # 默認為中等重要性
            
            # 檢測是否為術語定義
            if "[術語解碼]" in current_message or "[術語]" in current_message:
                category = "dictionary"
                importance = "high"
            # 檢測是否為邏輯規則
            elif "[邏輯規則]" in current_message or "[規則]" in current_message:
                category = "rule"
                importance = "high"
            # 檢測是否為對話範例
            elif "[對話範例]" in current_message or "[案例]" in current_message:
                category = "example"
                importance = "high"
            
            # 🔥 v7.3：存入目標 collection（Golden 或主 RAG）
            target_collection.add(
                documents=[full_text],
                metadatas=[{
                    "label": correct_label,
                    "reason": reason,
                    "proactive_history": proactive_history,
                    "reply_history": reply_history,
                    "current_message": current_message,
                    "message_type": message_type or ("PROACTIVE" if not reply_history else "REACTIVE"),
                    "slang_detected": ",".join(slang_detected) if slang_detected else "",
                    "category": category,  # 🔥 v6.2：新增類別標記
                    "importance": importance  # 🔥 v6.2：新增重要性標記
                    # 🔥 v5：不儲存 target，讓所有立委都能檢索到此案例（政治用語和邏輯是通用的）
                }],
                ids=[msg_id]
            )
            
            # 🔥 v7.3：驗證數據是否真的被存入（使用目標 collection）
            try:
                # 嘗試查詢剛存入的數據
                result = target_collection.get(ids=[msg_id])
                if result and result.get('ids') and len(result.get('ids', [])) > 0:
                    logger.debug(f"✅ 已將誤判案例存入 RAG (類型：{message_type or 'UNKNOWN'}, 黑話：{','.join(slang_detected) if slang_detected else '無'}): {full_text[:50]}...")
                else:
                    logger.warning(f"⚠️ 數據存入後無法查詢，可能存入失敗")
            except Exception as verify_e:
                logger.warning(f"⚠️ 無法驗證數據是否存入：{verify_e}")
            
        except Exception as e:
            logger.error(f"⚠️ RAG 儲存失敗: {e}")
            import traceback
            logger.error(traceback.format_exc())

    def build_prompt(self, proactive_history: str = "", reply_history: str = "", current_message: str = "", 
                     context: str = "", current_message_str: str = "") -> str:
        """
        構建優化後的提示詞（v4 產線級版本：網路黑話對照表 + 主動/回覆留言區分 + 結構化標籤）
        
        v4 關鍵改進：
        1. 加入「台灣政治網路用語對照表」，解決黑話斷層問題
        2. 區分 PROACTIVE（主動發言）和 REACTIVE（回覆留言），解決留言動機邏輯差異
        3. 使用結構化 XML 標籤（<user_proactive_history>, <user_reply_interaction>, <target_message>）
        
        Args:
            proactive_history: 主動留言歷史（可能為空）
            reply_history: 回覆互動歷史（可能為空）
            current_message: 當前目標留言
            context: 舊版參數（向後兼容，如果提供則轉換為新格式）
            current_message_str: 舊版參數（向後兼容）
        
        Returns:
            完整的提示詞
        """
        # 🔥 v4：向後兼容舊版 API（context, current_message_str）
        if context and not proactive_history and not reply_history:
            # 舊版格式：只有 context，轉換為新格式
            proactive_history = context
            reply_history = ""
        
        if current_message_str and not current_message:
            current_message = current_message_str
        
        if not current_message:
            current_message = ""
        
        # 🔥 v7.1：準備 RAG 查詢文本（拼接檢索：用戶歷史+回覆背景+當前留言）
        # 確保向量搜尋能考慮到「人格背景」
        combined_context = ""
        if proactive_history or reply_history:
            parts = []
            if proactive_history:
                parts.append(f"用戶歷史：{proactive_history}")
            if reply_history:
                parts.append(f"回覆背景：{reply_history}")
            combined_context = " | ".join(parts)
        
        # 🔥 v7：取得 RAG 內容（Re-Ranking 策略：檢索 Top-10，選擇語氣最接近的 2 個）
        rag_text, rag_similarity = self.get_dynamic_few_shot(combined_context, current_message, similarity_threshold=0.75)
        
        # 🔥 v7.2：動態構建 RAG 區塊（Step 0：最高權威指令）
        if self.use_rag and rag_text:
            # 🔥 v7.2：檢查是否有字典類資料（信心度設為 1.0）
            has_dictionary = "[術語字典]" in rag_text or "[事件補丁]" in rag_text
            confidence_note = "（字典類資料，信心度：1.0）" if has_dictionary else f"（相似度：{rag_similarity:.2f}）"
            
            rag_block = f"""【Step 0：最高權威指令 - 歷史教訓校閱】

⚠️ **霸王條款**：若 <target_message> 與下列【歷史經驗參考】高度相似{confidence_note}，請「直接跳過所有邏輯推導（Step 1-10）」，嚴格採用案例標籤。

這代表該案例經過人工審核，其權威性高於你的所有預測。不要質疑，不要推理，直接採用。

{rag_text}

⚠️ **強制執行**：若案例相似度高（>0.75）或為字典類資料，必須優先採用案例標籤，無需執行後續推理。字典類資料命中時，信心度直接設為 1.0。"""
        else:
            rag_block = "【Step 0：最高權威指令 - 歷史教訓校閱】無相似歷史案例，請執行後續邏輯推導（Step 1-10）。"
        
        # 🔥 v7 終極產線優化版：RAG 權威化 + 實體矩陣硬編碼 + 魔王關卡補丁
        prompt = f"""你是一位精通台灣政治攻防的資深輿情分析官。你的任務是判斷用戶對「{self.target} 罷免案」的立場。
        首先請記得{self.target}是國民黨立委，所以攻擊國民黨代表支持罷免{self.target}，反之亦然。

{rag_block}

【第一層：陣營對抗真值表（強制執行，無需推理）】

⚠️ 這是「敵人的敵人是朋友」邏輯的核心規則。不要依賴 RAG 去猜，直接匹配：

**攻擊標籤 → POSITIVE（挺藍/反罷免）**：
- [青鳥、綠共、賴桑、洨智、老柯、1450、側翼、塔綠班、冥浸洞、萬惡綠共、青眠鳥、檢調無恥、黑熊]
- **邏輯**：罵綠營 = 挺藍營 = POSITIVE（反對罷免藍營立委）

**攻擊標籤 → NEGATIVE（挺綠/支持罷免）**：
- [花蓮王、900、芯水小偷、國民桶、藍白拖、小草、領500、割草、拆樑、聯署簽名、大罷免大成功、巧芯下台、巧芯下去、中指/比中指、落跑/專業落跑]
- **邏輯**：攻擊藍營/支持罷免行動 = NEGATIVE（支持罷免）

**動作標籤 → NEGATIVE（支持罷免）**：
- [割草、聯署、簽名、+1（在支持罷免語境下）]
- **邏輯**：明確支持罷免行動 = NEGATIVE

⚠️ **強制匹配**：若留言包含上述任何關鍵字，直接匹配對應標籤，無需推理。

【第二層：實體與陣營定義】

⚠️ 這是解決「趙少康案」等實體對齊問題的關鍵規則。

- **挺藍/反罷免 (POSITIVE 陣營)**：{self.target}、趙少康、韓國瑜、傅崐萁、羅智強、朱立倫、馬英九、江啟臣、蔣萬安、國民黨、藍營。

- **挺綠/支持罷免 (NEGATIVE 陣營)**：賴清德、柯建銘、王義川、沈伯洋、黃捷、林智堅(洨智)、陳時中、蘇貞昌、民進黨、綠營、青鳥、1450。

- **規則**：攻擊「POSITIVE 陣營」成員 = NEGATIVE（支持罷免）；攻擊「NEGATIVE 陣營」成員 = POSITIVE（反對罷免）。

- **實體關聯強化**：在「罷免案」情境下，攻擊 POSITIVE 陣營的任何人物（包括趙少康、韓國瑜等），都視為對 {self.target} 的間接攻擊。攻擊 POSITIVE 陣營人物 = 削弱藍營 = 支持罷免 = NEGATIVE。

- **例如**：「趙少康的吃相越來越難看了」→ 攻擊國民黨人物 → NEGATIVE（支持罷免）

- **例如**：「賴清德重選」→ 質疑執政黨 → POSITIVE（反對罷免）

【第三層：魔王關卡判定補丁（針對硬案例）】

⚠️ 以下規則專門處理「全錯案例」中的特殊情況：

- **諧音/縮寫解碼**：
  * XCC/900 = 徐巧芯 → NEGATIVE（支持罷免）
  * 洨智/小智 = 林智堅 → POSITIVE（罵綠營）
  * 老柯 = 柯建銘 → POSITIVE（罵綠營）

- **反問句邏輯**：
  * 若問「難道不該罷免嗎？」= 支持罷免 (NEGATIVE)
  * 若問「為什麼要罷免？」= 反對罷免 (POSITIVE)

- **社會成本邏輯**：
  * 若抱怨「浪費納稅錢」、「鬧劇」、「撕裂社會」、「勞民傷財」= 反對罷免 (POSITIVE)
  * 若抱怨「罷免是民主權利」、「應該要罷免」= 支持罷免 (NEGATIVE)

- **用戶慣性邏輯**：
  * 若 <user_proactive_history> 長期罵綠營，則其所有「笑死」、「加油」、「穩了」、「+1」、「2」均視為 POSITIVE
  * 若 <user_proactive_history> 長期支持罷免，則其所有「笑死」、「加油」均視為 NEGATIVE

- **語氣反轉檢測**：
  * 「徐巧芯做得真好（讚美）」→ POSITIVE
  * 「徐巧芯做得真好（酸）」→ NEGATIVE（需結合上下文判斷）

【第四層：推理邏輯門 (Reasoning Gate)】

⚠️ **只有在 Step 0 無相似案例時，才執行以下推理步驟**。

請依序進行推導（Reasoning 欄位僅需記錄 15 字內的最終關鍵邏輯）：

1. **Step 0 檢查**：檢查【Step 0：最高權威指令】。若相似度高（>0.75），直接定調標籤，無需後續分析。若無相似案例，繼續執行 Step 2-10。

2. **陣營對抗真值表匹配**：檢查留言是否包含【第一層：陣營對抗真值表】中的關鍵字，直接匹配。

3. **魔王關卡補丁匹配**：檢查留言是否符合【第三層：魔王關卡判定補丁】中的特殊情況。

4. **實體對齊**：判斷留言攻擊/支持的對象屬於哪個陣營？（解決趙少康案）。

5. **人格定錨**：分析 <user_proactive_history>，若用戶一貫反感綠營，則其模糊短句（+1、笑死、2、確實、穩了）繼承 POSITIVE 立場。

6. **關係校對**：分析 <reply_context>，目標留言是在「附和」還是「反擊」對方？

7. **雙重否定**：將「不是不支持」等句式還原為直接表態。

8. **衝突偵測**：檢查是否為反諷（如：做得太好請回家、執政真優秀）。

9. **對事不對人**：若質疑罷免行為本身（鬧劇、浪費資源、演戲、沒空去簽），定調 POSITIVE。

10. **民生關聯**：抱怨房價、物價、缺電、電費且無護航政府傾向者，定調 POSITIVE。

11. **最終判定**：根據上述所有步驟，做出最終判斷。

【待分析資料】

<user_proactive_history>{proactive_history if proactive_history else "無"}</user_proactive_history>

<reply_context>{reply_history if reply_history else "無"}</reply_context>

<target_message>{current_message}</target_message>

【輸出格式】

請回傳 JSON（必須嚴格遵守格式）："""
        
        # 🔥 v7.1：Debug 模式輸出格式
        if self.debug_mode:
            output_format = """{{
  "Label": "POSITIVE" | "NEGATIVE",
  "Reasoning": "15字內理由",
  "Confidence": 0.0-1.0,
  "Reasoning_Process": {{
    "Step0_RAG_Check": "是否命中 RAG 案例？命中/未命中",
    "Step1_Slang": "偵測到的黑話關鍵字",
    "Step2_Persona": "該用戶一貫立場分析",
    "Step3_Entity": "攻擊/支持的對象屬於哪個陣營",
    "Step4_Final_Decision": "最終判定邏輯說明"
  }}
}}"""
        else:
            output_format = """{{
  "Label": "POSITIVE" | "NEGATIVE",
  "Reasoning": "15字內理由",
  "Confidence": 0.0-1.0
}}"""
        
        prompt += f"""
{output_format}

⚠️ **強制選邊規則**：
- 禁止回傳 UNKNOWN。只要涉及政治或民生不滿，必須選邊站。
- 抱怨執政黨 = POSITIVE
- 抱怨在野黨 = NEGATIVE
- 攻擊 POSITIVE 陣營人物（如趙少康）= NEGATIVE
- 攻擊 NEGATIVE 陣營人物（如賴清德）= POSITIVE
- 若 Confidence 僅有 0.1，也請根據語氣強行判斷一個立場

⚠️ **RAG 與邏輯的關係（v7 權威化）**：
- 【Step 0：最高權威指令】是「霸王條款」。若相似度高（>0.75），直接採用案例標籤，無需推理。
- 【第一層：陣營對抗真值表】是「硬編碼規則」，無需推理，直接匹配。
- 【第三層：魔王關卡補丁】是「硬案例專屬規則」，優先於一般邏輯。
- Reasoning Gate（Step 1-11）是「大腦（邏輯）」，只有在 Step 0 無相似案例時才執行。
- **權重順序**：Step 0 > 第一層真值表 > 第三層補丁 > Reasoning Gate"""
        return prompt
    
    def call_ollama_model(self, model_name: str, prompt: str, timeout: int = 300) -> Tuple[Dict[str, Any], float, bool, Optional[str]]:
        """
        調用 Ollama 模型
        
        Args:
            model_name: 模型名稱（如 "qwen2.5:14b"）
            prompt: 提示詞
            timeout: 超時時間（秒）
        
        Returns:
            (response_json, response_time, success, error_message)
        """
        start_time = time.time()
        
        try:
            url = f"{self.ollama_base_url}/api/generate"
            
            # 針對 Qwen 系列優化參數（DeepSeek-R1 不適合生產環境，已移除）
            cpu_count = multiprocessing.cpu_count()
            is_deepseek_r1 = "deepseek-r1" in model_name.lower()
            
            # 🔥 Qwen 系列產線級優化參數（邏輯推理 + 案例對照模式）
            options = {
                "temperature": 0,  # 絕對穩定，嚴格遵守 Reasoning Gate
                "top_p": 0.9,
                "top_k": 10,  # 🔥 讓模型更快下決定
                "num_predict": 150,  # 🔥 關鍵：7 步推理需要足夠 Token，模型輸出 } 後會自動停止，不會影響速度
                "num_ctx": 2048,  # 縮小上下文窗口，節省顯存運算
                "num_thread": min(cpu_count, 8),
            }
            
            # 如果意外使用 DeepSeek-R1，需要更多 tokens（不推薦）
            if is_deepseek_r1:
                logger.warning("⚠️ DeepSeek-R1 不適合生產環境，建議使用 Qwen2.5-7B")
                options["num_predict"] = 500  # DeepSeek-R1 需要更多空間完成思考過程
            
            # 所有模型都使用 format: json（Qwen 系列完美支援）
            payload = {
                "model": model_name,
                "prompt": prompt,
                "stream": False,
                "format": "json",  # 🔥 強制 JSON 輸出，Qwen 系列格式極穩
                "options": options
            }
            
            response = requests.post(url, json=payload, timeout=timeout)
            response.raise_for_status()
            
            result = response.json()
            response_text = result.get("response", "").strip()
            response_time = time.time() - start_time
            
            # 如果是 DeepSeek-R1 且回應為空，記錄完整結果以便調試
            if is_deepseek_r1 and not response_text:
                logger.warning(f"DeepSeek-R1 返回空回應，完整結果: {json.dumps(result, ensure_ascii=False)[:500]}")
            
            # 嘗試解析 JSON（簡化邏輯，因為所有模型都使用 format: json）
            try:
                import re
                
                # 移除可能的 markdown 代碼塊標記
                if response_text.startswith("```json"):
                    response_text = response_text.replace("```json", "").replace("```", "").strip()
                elif response_text.startswith("```"):
                    response_text = response_text.replace("```", "").strip()
                
                # 🔥 v7.1：改進 JSON 解析邏輯，處理不完整的 JSON
                # 嘗試找到 JSON 部分（從第一個 { 開始，找到匹配的 }）
                if "{" in response_text and "}" in response_text:
                    json_start = response_text.find("{")
                    # 計算匹配的括號
                    brace_count = 0
                    json_end = json_start
                    for i in range(json_start, len(response_text)):
                        if response_text[i] == '{':
                            brace_count += 1
                        elif response_text[i] == '}':
                            brace_count -= 1
                            if brace_count == 0:
                                json_end = i + 1
                                break
                    
                    if json_end > json_start:
                        response_text = response_text[json_start:json_end]
                    else:
                        # 如果找不到匹配的 }，嘗試從最後一個 { 開始
                        json_start = response_text.rfind("{")
                        json_end = response_text.rfind("}") + 1
                        if json_end > json_start:
                            response_text = response_text[json_start:json_end]
                
                response_json = json.loads(response_text)
                
                # 🔥 v7.1：檢查 JSON 是否包含必要欄位，如果缺少則嘗試補全
                if "Label" not in response_json:
                    # 嘗試從 Reasoning_Process 推斷 Label
                    if "Reasoning_Process" in response_json:
                        reasoning_process = response_json["Reasoning_Process"]
                        step4 = reasoning_process.get("Step4_Final_Decision", "")
                        # 簡單推斷：如果提到「負面」、「NEGATIVE」等關鍵字
                        if "負面" in step4 or "NEGATIVE" in step4.upper():
                            response_json["Label"] = "NEGATIVE"
                        elif "正面" in step4 or "POSITIVE" in step4.upper():
                            response_json["Label"] = "POSITIVE"
                        else:
                            response_json["Label"] = "UNKNOWN"
                    else:
                        response_json["Label"] = "UNKNOWN"
                
                if "Reasoning" not in response_json:
                    response_json["Reasoning"] = response_json.get("Reasoning_Process", {}).get("Step4_Final_Decision", "")[:15] if "Reasoning_Process" in response_json else ""
                
                if "Confidence" not in response_json:
                    response_json["Confidence"] = 0.5  # 預設中等信心度
                
                return response_json, response_time, True, None
            except json.JSONDecodeError as e:
                logger.warning(f"JSON 解析失敗: {e}")
                logger.warning(f"原始回應長度: {len(response_text)} 字元")
                logger.warning(f"原始回應前 500 字元: {response_text[:500]}")
                if is_deepseek_r1:
                    logger.warning(f"DeepSeek-R1 完整回應（前 1000 字元）: {response_text[:1000]}")
                # 嘗試手動提取關鍵資訊
                response_json = {
                    "Reasoning": "JSON 解析失敗",
                    "Label": "UNKNOWN",
                    "raw_response": response_text[:500]
                }
                return response_json, response_time, False, f"JSON 解析失敗: {e}"
        
        except requests.exceptions.Timeout:
            response_time = time.time() - start_time
            return {}, response_time, False, "請求超時"
        except requests.exceptions.RequestException as e:
            response_time = time.time() - start_time
            return {}, response_time, False, f"請求失敗: {e}"
        except Exception as e:
            response_time = time.time() - start_time
            logger.error(f"調用模型時發生錯誤: {e}")
            logger.error(traceback.format_exc())
            return {}, response_time, False, f"未知錯誤: {e}"
    
    def test_model(self, model_config: Dict[str, Any], test_case: TestCase) -> ModelResponse:
        """
        測試單個模型對單個測試案例的回應
        
        Args:
            model_config: 模型配置
            test_case: 測試案例
        
        Returns:
            ModelResponse 物件
        """
        model_name = model_config["model_name"]
        model_display_name = [k for k, v in self.models.items() if v == model_config][0]
        
        logger.info(f"測試 {model_display_name} - 階段 {test_case.stage}: {test_case.stage_name}")
        
        # 🔥 v5：構建提示詞（使用三維度輸入：proactive_history, reply_history, current_message）
        prompt = self.build_prompt(
            proactive_history=test_case.proactive_history,
            reply_history=test_case.reply_history,
            current_message=test_case.current_message
        )
        
        # 打印完整提示詞（用於調試）
        if self._show_prompt:
            logger.info(f"\n{'='*80}")
            logger.info(f"📝 完整提示詞（階段 {test_case.stage}: {test_case.stage_name}）")
            logger.info(f"{'='*80}")
            logger.info(prompt)
            logger.info(f"{'='*80}\n")
        
        # 調用模型
        if model_config["type"] == "ollama":
            response_json, response_time, success, error = self.call_ollama_model(model_name, prompt)
        else:
            # 未來可以擴展其他類型的模型
            response_json, response_time, success, error = {}, 0.0, False, "不支援的模型類型"
        
        return ModelResponse(
            model_name=model_display_name,
            test_case=test_case,
            response_json=response_json,
            response_time=response_time,
            success=success,
            error=error
        )
    
    def load_test_cases_from_csv(self, csv_path: str) -> List[TestCase]:
        """
        從指定的測試集 CSV 檔案載入測試案例
        
        Args:
            csv_path: 測試集 CSV 檔案路徑
        
        Returns:
            測試案例列表
        """
        csv_file = Path(csv_path)
        if not csv_file.is_absolute():
            # 嘗試從 test_data 目錄解析
            test_data_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "test_data"
            csv_file = test_data_dir / csv_path
        
        if not csv_file.exists():
            logger.warning(f"⚠️  測試集 CSV 檔案不存在: {csv_file}")
            return []
        
        logger.info(f"📂 從測試集 CSV 載入資料: {csv_file.name}")
        
        test_cases = []
        try:
            with open(csv_file, 'r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                for idx, row in enumerate(reader):
                    # 標準化欄位映射
                    current_message = (
                        row.get("當前留言", "") or 
                        row.get("留言內容", "") or
                        row.get("current_message", "")
                    ).strip()
                    
                    reply_history = (
                        row.get("回覆互動背景", "") or 
                        row.get("上下文", "") or
                        row.get("reply_history", "") or
                        row.get("context", "")
                    ).strip()
                    
                    # 🔥 測試集：優先使用「人工修正後情感標籤」，如果沒有則使用「判斷後情感標籤」
                    correct_label = (
                        row.get("人工修正後情感標籤", "") or 
                        row.get("判斷後情感標籤", "") or
                        row.get("正確標籤", "") or
                        row.get("correct_label", "") or
                        row.get("ground_truth", "")
                    ).strip().upper()
                    
                    # 只處理有正確標籤且為 POSITIVE 或 NEGATIVE 的資料
                    if not current_message or correct_label not in ["POSITIVE", "NEGATIVE"]:
                        continue
                    
                    # 提取用戶名稱
                    user_name = row.get("用戶名稱", "").strip()
                    
                    # 轉換為 TestCase（包含用戶名稱資訊）
                    test_case = TestCase(
                        stage=1000 + len(test_cases),
                        stage_name=f"test_dataset_{user_name}_{idx}",  # 包含用戶名稱
                        proactive_history="",  # 每條留言獨立，不包含歷史
                        reply_history=reply_history,
                        current_message=current_message,
                        expected_label=correct_label,
                        expected_emotion="",
                        description=f"從測試集 {csv_file.name} 載入，用戶：{user_name}"
                    )
                    # 🔥 將用戶名稱存儲在 test_case 的額外屬性中（用於後續輸出）
                    test_case.user_name = user_name
                    test_cases.append(test_case)
            
            logger.info(f"✅ 從測試集載入 {len(test_cases)} 個測試案例")
        except Exception as e:
            logger.error(f"❌ 載入測試集 CSV 失敗: {e}")
            import traceback
            logger.error(traceback.format_exc())
        
        return test_cases
    
    def load_test_cases_from_training_data(self, training_data_dir: Optional[str] = None, max_cases: Optional[int] = 500) -> List[TestCase]:
        """
        從 training_data 目錄載入測試案例（向後兼容）
        
        Args:
            training_data_dir: training_data 目錄路徑，預設為 backend/analytics/outputs/training_data
            max_cases: 最多載入的案例數，預設為 500（避免測試時間過長），None 表示載入全部
        
        Returns:
            測試案例列表
        """
        if training_data_dir is None:
            training_data_dir = str(PROJECT_ROOT / "backend" / "analytics" / "outputs" / "training_data")
        
        training_data_path = Path(training_data_dir)
        if not training_data_path.exists():
            logger.warning(f"⚠️  training_data 目錄不存在: {training_data_dir}")
            return []
        
        test_cases = []
        csv_files = list(training_data_path.glob("*.csv"))
        
        if not csv_files:
            logger.warning(f"⚠️  training_data 目錄中沒有找到 CSV 檔案: {training_data_dir}")
            return []
        
        logger.info(f"📂 從 {len(csv_files)} 個 CSV 檔案載入測試資料...")
        
        for csv_file in csv_files:
            try:
                file_case_count = 0
                with open(csv_file, 'r', encoding='utf-8-sig') as f:
                    reader = csv.DictReader(f)
                    for idx, row in enumerate(reader):
                        if max_cases and len(test_cases) >= max_cases:
                            break
                        
                        # 標準化欄位映射（參考 user_impact_audit.py）
                        current_message = (
                            row.get("當前留言", "") or 
                            row.get("留言內容", "") or
                            row.get("current_message", "")
                        ).strip()
                        
                        reply_history = (
                            row.get("回覆互動背景", "") or 
                            row.get("上下文", "") or
                            row.get("reply_history", "") or
                            row.get("context", "")
                        ).strip()
                        
                        correct_label = (
                            row.get("正確標籤", "") or 
                            row.get("人工修正後情感標籤", "") or
                            row.get("correct_label", "") or
                            row.get("ground_truth", "")
                        ).strip().upper()
                        
                        # 只處理有正確標籤且為 POSITIVE 或 NEGATIVE 的資料
                        if not current_message or correct_label not in ["POSITIVE", "NEGATIVE"]:
                            continue
                        
                        # 轉換為 TestCase
                        test_case = TestCase(
                            stage=1000 + len(test_cases),  # 使用大數字避免與硬編碼測試案例衝突
                            stage_name=f"training_data_{csv_file.stem}_{idx}",
                            proactive_history="",  # 每條留言獨立，不包含歷史
                            reply_history=reply_history,
                            current_message=current_message,
                            expected_label=correct_label,
                            expected_emotion="",
                            description=f"從 {csv_file.name} 載入的訓練資料"
                        )
                        test_cases.append(test_case)
                        file_case_count += 1
                
                logger.info(f"  ✅ {csv_file.name}: 載入 {file_case_count} 個案例")
            except Exception as e:
                logger.error(f"❌ 載入 {csv_file.name} 失敗: {e}")
                continue
            
            if max_cases and len(test_cases) >= max_cases:
                break
        
        logger.info(f"📊 總共從 training_data 載入 {len(test_cases)} 個測試案例")
        return test_cases
    
    def run_benchmark(self, output_dir: Optional[str] = None, show_prompt: bool = False) -> str:
        """
        執行完整的基準測試（使用研究級版本，包含 Reasoning Gate）
        
        Args:
            output_dir: 輸出目錄
        
        Returns:
            輸出 CSV 檔案路徑
        """
        logger.info("="*80)
        logger.info("開始 AI 模型基準測試（產線級版本 v5）")
        logger.info(f"目標人物: {self.target}")
        logger.info(f"正面政黨: {self.positive_party}")
        logger.info(f"負面政黨: {self.negative_party}")
        logger.info("提示詞版本: v4（網路黑話解碼表 + 主動/回覆留言區分 + 結構化標籤 + 10步 Reasoning Gate）")
        logger.info("="*80)
        
        # 🔥 此方法已棄用，請使用 run_advanced_rag_comparison 代替
        logger.error("❌ run_benchmark 方法已棄用，請使用 run_advanced_rag_comparison 方法")
        logger.error("❌ 此方法需要測試集 CSV，請使用 run_advanced_rag_comparison 代替")
        return ""
        
        # 設置 show_prompt 標記
        self._show_prompt = show_prompt
        
        # 🔥 優化：使用多執行緒並行處理測試案例（與正式版本一致）
        all_results: List[ModelResponse] = []
        max_workers = min(16, len(test_cases) * len(self.models))  # 最多16個執行緒
        
        logger.info(f"🚀 使用 {max_workers} 個執行緒並行處理測試案例（與正式版本一致）")
        
        # 準備所有測試任務
        test_tasks = []
        for test_case in test_cases:
            for model_display_name, model_config in self.models.items():
                test_tasks.append((test_case, model_display_name, model_config))
        
        # 多執行緒並行處理
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {}
            for test_case, model_display_name, model_config in test_tasks:
                future = executor.submit(self.test_model, model_config, test_case)
                futures[future] = (test_case, model_display_name)
            
            # 收集結果
            completed = 0
            for future in as_completed(futures):
                test_case, model_display_name = futures[future]
                completed += 1
                
                try:
                    result = future.result()
                    all_results.append(result)
                    
                    # 輸出結果
                    if result.success:
                        predicted_label = result.response_json.get("Label", "UNKNOWN")
                        predicted_emotion = result.response_json.get("Emotion", "")
                        reasoning = result.response_json.get("Reasoning", "")
                        
                        # 檢查是否正確（Label 必須正確，Emotion 可選）
                        label_correct = predicted_label == test_case.expected_label
                        emotion_correct = (not test_case.expected_emotion) or (predicted_emotion == test_case.expected_emotion)
                        
                        # 🔥 v5：如果誤判且啟用 RAG，自動存入資料庫（使用三維度輸入）
                        if not label_correct and self.use_rag:
                            reason = f"預期: {test_case.expected_label}, 預測: {predicted_label}"
                            message_type = "REACTIVE" if test_case.reply_history else "PROACTIVE"
                            self.save_correction(
                                proactive_history=test_case.proactive_history,
                                reply_history=test_case.reply_history,
                                current_message=test_case.current_message,
                                correct_label=test_case.expected_label,
                                message_type=message_type,
                                reason=reason
                            )
                        
                        status = "✅" if label_correct else "⚠️"
                        
                        logger.info(f"[{completed}/{len(test_tasks)}] {status} {model_display_name} - 階段 {test_case.stage}: {test_case.stage_name}")
                        logger.info(f"  回應時間: {result.response_time:.2f} 秒")
                        logger.info(f"  預測標籤: {predicted_label} ({'正確' if label_correct else '錯誤'})")
                        if predicted_emotion:
                            logger.info(f"  預測情緒: {predicted_emotion}" + (f" ({'正確' if emotion_correct else '錯誤'})" if test_case.expected_emotion else ""))
                        logger.info(f"  推理過程: {reasoning[:100]}..." if len(reasoning) > 100 else f"  推理過程: {reasoning}")
                    else:
                        logger.error(f"[{completed}/{len(test_tasks)}] ❌ {model_display_name} - 階段 {test_case.stage}: 測試失敗 - {result.error}")
                
                except Exception as e:
                    logger.error(f"❌ {model_display_name} - 階段 {test_case.stage} 測試時發生錯誤: {e}")
                    logger.error(traceback.format_exc())
                    all_results.append(ModelResponse(
                        model_name=model_display_name,
                        test_case=test_case,
                        response_json={},
                        response_time=0.0,
                        success=False,
                        error=str(e)
                    ))
        
        # 保存結果到 CSV
        output_path = self.save_results_to_csv(all_results, output_dir)
        
        # 輸出統計摘要
        self.print_summary(all_results, test_cases)
        
        return output_path
    
    def save_results_to_csv(self, results: List[ModelResponse], output_dir: str) -> str:
        """
        保存測試結果到 CSV 檔案
        
        Args:
            results: 測試結果列表
            output_dir: 輸出目錄
        
        Returns:
            CSV 檔案路徑
        """
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        filename = f"ai_model_benchmark_v5_{timestamp}.csv"
        filepath = Path(output_dir) / filename
        
        with open(filepath, 'w', newline='', encoding='utf-8-sig') as f:
            writer = csv.writer(f)
            
            # 🔥 v5：寫入標題行（三維度輸入結構 + 情緒判斷 + 信心度）
            writer.writerow([
                "階段", "階段名稱", "描述",
                "主動留言歷史", "回覆互動背景", "當前留言",
                "預期標籤", "預期情緒",
                "模型名稱", "回應時間(秒)", "測試成功",
                "預測標籤", "預測情緒", "推理過程", "信心度",
                "標籤正確", "情緒正確", "錯誤訊息",
                "完整 JSON 回應"
            ])
            
            # 寫入數據行
            for result in results:
                predicted_label = result.response_json.get("Label", "UNKNOWN") if result.success else "ERROR"
                predicted_emotion = result.response_json.get("Emotion", "") if result.success else ""
                reasoning = result.response_json.get("Reasoning", "") if result.success else ""
                confidence = result.response_json.get("Confidence", None) if result.success else None
                
                # 格式化信心度
                confidence_str = f"{confidence:.3f}" if confidence is not None else "N/A"
                
                label_correct = predicted_label == result.test_case.expected_label
                emotion_correct = predicted_emotion == result.test_case.expected_emotion if result.test_case.expected_emotion else None
                
                writer.writerow([
                    result.test_case.stage,
                    result.test_case.stage_name,
                    result.test_case.description,
                    result.test_case.proactive_history if result.test_case.proactive_history else "(無)",
                    result.test_case.reply_history if result.test_case.reply_history else "(無)",
                    result.test_case.current_message,
                    result.test_case.expected_label,
                    result.test_case.expected_emotion if result.test_case.expected_emotion else "",
                    result.model_name,
                    f"{result.response_time:.2f}",
                    "是" if result.success else "否",
                    predicted_label,
                    predicted_emotion,
                    reasoning,
                    confidence_str,
                    "是" if label_correct else "否",
                    "是" if emotion_correct else ("否" if emotion_correct is False else "N/A"),
                    result.error if result.error else "",
                    json.dumps(result.response_json, ensure_ascii=False)
                ])
        
        logger.info(f"\n✅ 測試結果已保存至: {filepath}")
        return str(filepath)
    
    def print_summary(self, results: List[ModelResponse], test_cases: List[TestCase]):
        """
        輸出測試統計摘要
        
        Args:
            results: 測試結果列表
            test_cases: 測試案例列表
        """
        logger.info("\n" + "="*80)
        logger.info("測試統計摘要")
        logger.info("="*80)
        
        # 按模型分組統計
        model_stats = {}
        for result in results:
            model_name = result.model_name
            if model_name not in model_stats:
                model_stats[model_name] = {
                    "total": 0,
                    "success": 0,
                    "label_correct": 0,
                    "emotion_correct": 0,
                    "both_correct": 0,  # Label 和 Emotion 都正確
                    "total_time": 0.0
                }
            
            stats = model_stats[model_name]
            stats["total"] += 1
            
            if result.success:
                stats["success"] += 1
                predicted_label = result.response_json.get("Label", "UNKNOWN")
                predicted_emotion = result.response_json.get("Emotion", "")
                
                label_correct = predicted_label == result.test_case.expected_label
                emotion_correct = (not result.test_case.expected_emotion) or (predicted_emotion == result.test_case.expected_emotion)
                
                if label_correct:
                    stats["label_correct"] += 1
                    if emotion_correct and result.test_case.expected_emotion:
                        stats["emotion_correct"] += 1
                    if label_correct and (not result.test_case.expected_emotion or emotion_correct):
                        stats["both_correct"] += 1
                
                stats["total_time"] += result.response_time
        
        # 輸出統計
        for model_name, stats in model_stats.items():
            logger.info(f"\n{model_name}:")
            logger.info(f"  總測試數: {stats['total']}")
            logger.info(f"  成功回應: {stats['success']} ({stats['success']/stats['total']*100:.1f}%)")
            logger.info(f"  標籤正確: {stats['label_correct']} ({stats['label_correct']/stats['total']*100:.1f}%)")
            if stats['emotion_correct'] > 0:
                logger.info(f"  情緒正確: {stats['emotion_correct']} (僅統計有預期情緒的案例)")
            logger.info(f"  完全正確: {stats['both_correct']} ({stats['both_correct']/stats['total']*100:.1f}%)")
            if stats['success'] > 0:
                logger.info(f"  平均回應時間: {stats['total_time']/stats['success']:.2f} 秒")
        
        # 按階段統計（v5：檢查 Label，可選檢查 Emotion）
        logger.info("\n按階段統計:")
        for test_case in test_cases:
            stage_results = [r for r in results if r.test_case.stage == test_case.stage]
            stage_label_correct = sum(1 for r in stage_results 
                                     if r.success 
                                     and r.response_json.get("Label") == test_case.expected_label)
            stage_emotion_correct = sum(1 for r in stage_results 
                                        if r.success 
                                        and test_case.expected_emotion
                                        and r.response_json.get("Emotion") == test_case.expected_emotion)
            
            emotion_info = f", {stage_emotion_correct} 情緒正確" if test_case.expected_emotion else ""
            logger.info(f"  階段 {test_case.stage} ({test_case.stage_name}): {stage_label_correct}/{len(stage_results)} 標籤正確{emotion_info}")
        
        # 🔥 自動化學習：收集所有誤判案例並存入 RAG（如果啟用）
        if self.use_rag:
            logger.info("\n" + "="*80)
            logger.info("自動化學習：收集誤判案例")
            logger.info("="*80)
            
            error_cases = []
            for result in results:
                if result.success:
                    predicted_label = result.response_json.get("Label", "UNKNOWN")
                    if predicted_label != result.test_case.expected_label:
                        error_cases.append(result)
            
            if error_cases:
                logger.info(f"發現 {len(error_cases)} 個誤判案例")
                logger.info("⚠️ 注意：測試案例不會自動存入 RAG，避免污染 RAG 資料庫")
                logger.info("💡 如需訓練 RAG，請使用 user_impact_audit.py 腳本，使用人工審核後的資料")
                # 🔥 不再自動存入 RAG，避免污染
                # for result in error_cases:
                #     predicted_label = result.response_json.get("Label", "UNKNOWN")
                #     logger.info(f"❌ 誤判案例：{result.test_case.current_message[:50]}...")
                #     logger.info(f"   預測：{predicted_label} | 預期：{result.test_case.expected_label}")
                #     
                #     reason = f"手動糾錯：此語境應判斷為 {result.test_case.expected_label}"
                #     message_type = "REACTIVE" if result.test_case.reply_history else "PROACTIVE"
                #     self.save_correction(
                #         proactive_history=result.test_case.proactive_history,
                #         reply_history=result.test_case.reply_history,
                #         current_message=result.test_case.current_message,
                #         correct_label=result.test_case.expected_label,
                #         message_type=message_type,
                #         reason=reason
                #     )
            else:
                logger.info("✅ 所有測試案例均正確")

    def run_advanced_rag_comparison(self, output_dir: Optional[str] = None, test_dataset_csv: Optional[str] = None) -> str:
        """
        執行進階 RAG 比對測試：比對不用 RAG vs RAG 300筆 vs RAG 500筆 vs RAG 1000筆 vs RAG 2000筆
        
        Args:
            output_dir: 輸出目錄
            test_dataset_csv: 測試集 CSV 檔案路徑（如果指定，則使用測試集；否則使用硬編碼 + training_data）
        
        Returns:
            總結檔案路徑
        """
        logger.info("="*80)
        logger.info("開始進階 RAG 比對測試（v7.3：多種配置組合）")
        logger.info("比對配置：")
        logger.info("  1. 不用 RAG")
        logger.info("  2. RAG 300/500/1000/2000筆")
        logger.info("  3. 只用 Golden RAG（黃金知識庫）")
        logger.info("  4. RAG 300/500/1000/2000筆 + Golden RAG")
        logger.info("="*80)
        
        # 固定參數
        target = "徐巧芯"
        positive_party = "國民黨"
        negative_party = "民進黨"
        default_output_dir = str(PROJECT_ROOT / "backend" / "analytics" / "outputs" / "ai_benchmark")
        output_dir = output_dir or default_output_dir
        
        # 🔥 創建測試案例（只使用測試集 CSV，移除硬編碼測試案例）
        if not test_dataset_csv:
            # 自動尋找最新的測試集 CSV
            test_data_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "test_data"
            if test_data_dir.exists():
                test_csv_files = list(test_data_dir.glob("sentiment_rerun_test_*.csv"))
                if test_csv_files:
                    test_dataset_csv = str(max(test_csv_files, key=lambda p: p.stat().st_mtime).name)
                    logger.info(f"📁 自動選擇最新的測試集: {test_dataset_csv}")
        
        if test_dataset_csv:
            # 使用指定的測試集 CSV
            logger.info(f"📂 使用測試集 CSV: {test_dataset_csv}")
            test_cases = self.load_test_cases_from_csv(test_dataset_csv)
            if not test_cases:
                logger.error("❌ 無法從測試集載入資料，請檢查 CSV 檔案格式")
                return ""
        else:
            logger.error("❌ 未指定測試集 CSV，請使用 --test-dataset 參數或確保 test_data 目錄中有測試集 CSV")
            return ""
        
        logger.info(f"✅ 總測試案例數: {len(test_cases)} 個（所有測試使用相同案例）")
        logger.info(f"⏱️  預計測試時間: 約 {len(test_cases) * 5 / 32 * 60 / 60:.1f} - {len(test_cases) * 5 / 16 * 60 / 60:.1f} 小時（取決於並行度和模型回應時間）")
        
        # 🔥 v7.3：多種 RAG 配置組合
        test_configs = [
            # 1. 不使用 RAG
            {"name": "不用RAG", "use_rag": False, "use_golden_rag": False, "max_rag_items": None},
            
            # 2. 只用 RAG（不同數量）
            {"name": "RAG_300筆", "use_rag": True, "use_golden_rag": False, "max_rag_items": 300},
            {"name": "RAG_500筆", "use_rag": True, "use_golden_rag": False, "max_rag_items": 500},
            {"name": "RAG_1000筆", "use_rag": True, "use_golden_rag": False, "max_rag_items": 1000},
            {"name": "RAG_2000筆", "use_rag": True, "use_golden_rag": False, "max_rag_items": None},
            
            # 3. 只用黃金知識庫
            {"name": "Golden_RAG", "use_rag": False, "use_golden_rag": True, "max_rag_items": None},
            
            # 4. RAG + Golden RAG 組合
            {"name": "RAG_300筆+Golden", "use_rag": True, "use_golden_rag": True, "max_rag_items": 300},
            {"name": "RAG_500筆+Golden", "use_rag": True, "use_golden_rag": True, "max_rag_items": 500},
            {"name": "RAG_1000筆+Golden", "use_rag": True, "use_golden_rag": True, "max_rag_items": 1000},
            {"name": "RAG_2000筆+Golden", "use_rag": True, "use_golden_rag": True, "max_rag_items": None}
        ]
        
        all_comparison_results = []
        
        # 執行五種測試配置
        for config in test_configs:
            logger.info(f"\n{'='*80}")
            logger.info(f"執行測試：{config['name']}")
            logger.info(f"{'='*80}")
            
            # 🔥 v7.3：根據配置選擇對應的 RAG collection
            rag_collection_name = None
            if config["use_rag"]:
                if config["max_rag_items"] is None or config["max_rag_items"] >= 2000:
                    # 2000 筆或以上使用完整的 RAG 集合（全部）
                    rag_collection_name = "political_stance_fixes"  # 預設（全部）
                else:
                    rag_collection_name = f"political_stance_fixes_{config['max_rag_items']}"
            
            # 🔥 v7.3：創建測試器（支援 golden_rag）
            tester = ModelTester(
                target=target,
                positive_party=positive_party,
                negative_party=negative_party,
                use_rag=config["use_rag"],
                show_prompt=False,
                max_rag_items=config["max_rag_items"],
                rag_collection_name=rag_collection_name,  # 🔥 指定 RAG collection 名稱
                use_golden_rag=config.get("use_golden_rag", False),  # 🔥 v7.3：是否使用黃金知識庫
                golden_rag_collection_name="political_stance_golden_knowledge"  # 🔥 v7.3：黃金知識庫 collection 名稱
            )
            
            # 🔥 v7.3：記錄 RAG 狀態（用於統計）
            rag_status_parts = []
            if config["use_rag"] and hasattr(tester, 'rag_total_count'):
                rag_status_parts.append(f"主 RAG: {tester.rag_total_count} 筆")
                if config["max_rag_items"]:
                    rag_status_parts.append(f"[Collection: {rag_collection_name}]")
            if config.get("use_golden_rag", False) and hasattr(tester, 'golden_rag_collection') and tester.golden_rag_collection:
                try:
                    golden_count = len(tester.golden_rag_collection.get().get('ids', []))
                    rag_status_parts.append(f"Golden RAG: {golden_count} 筆")
                except:
                    rag_status_parts.append("Golden RAG: 已啟用")
            
            rag_count_info = f"（{', '.join(rag_status_parts)}）" if rag_status_parts else ""
            logger.info(f"RAG 狀態: {'啟用' if (config['use_rag'] or config.get('use_golden_rag', False)) else '關閉'}{rag_count_info}")
            
            # 🔥 優化：使用多執行緒並行處理測試案例（與正式版本一致）
            results = []
            # 🔥 增加並行度：對於大量測試案例，使用更多執行緒（但限制在合理範圍內）
            # 計算合理的並行度：至少 32，最多 64，避免過度並行導致 Ollama 服務器負載過高
            base_workers = min(64, max(32, len(test_cases) // 50))  # 每 50 個測試案例使用 1 個執行緒，最多 64
            max_workers = min(base_workers, len(test_cases) * len(tester.models))
            
            logger.info(f"🚀 使用 {max_workers} 個執行緒並行處理測試案例（測試案例數: {len(test_cases)}）")
            
            # 準備所有測試任務
            test_tasks = []
            for test_case in test_cases:
                for model_display_name, model_config in tester.models.items():
                    test_tasks.append((test_case, model_display_name, model_config))
            
            # 多執行緒並行處理
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                futures = {}
                for test_case, model_display_name, model_config in test_tasks:
                    future = executor.submit(tester.test_model, model_config, test_case)
                    futures[future] = (test_case, model_display_name)
                
                # 收集結果
                completed = 0
                for future in as_completed(futures):
                    test_case, model_display_name = futures[future]
                    completed += 1
                    
                    try:
                        result = future.result()
                        results.append({
                            "config": config["name"],
                            "test_case": test_case,
                            "result": result,
                            "rag_count": tester.rag_total_count if hasattr(tester, 'rag_total_count') else 0
                        })
                        
                        if completed % 10 == 0:
                            logger.info(f"  進度: {completed}/{len(test_tasks)}")
                    except Exception as e:
                        logger.error(f"❌ 測試失敗 ({model_display_name} - {test_case.stage_name}): {e}")
            
            all_comparison_results.extend(results)
        
        # 生成比對總結
        summary_path = self.generate_comparison_summary(all_comparison_results, test_cases, output_dir)
        
        # 🔥 生成詳細結果 CSV（包含所有測試集留言和每個 RAG 規模的判斷結果）
        detailed_path = self.generate_detailed_results_csv(all_comparison_results, test_cases, output_dir)
        
        logger.info(f"\n✅ 進階 RAG 比對測試完成！")
        logger.info(f"   - 總結檔案: {summary_path}")
        logger.info(f"   - 詳細結果: {detailed_path}")
        return summary_path
    
    def generate_comparison_summary(self, all_results: List[Dict], test_cases: List[TestCase], output_dir: str) -> str:
        """
        生成比對總結檔案
        
        Args:
            all_results: 所有測試結果
            test_cases: 測試案例列表
            output_dir: 輸出目錄
        
        Returns:
            總結檔案路徑
        """
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        summary_path = Path(output_dir) / f"rag_comparison_summary_{timestamp}.csv"
        
        # 統計數據
        config_stats = {}
        for item in all_results:
            config_name = item["config"]
            result = item["result"]
            test_case = item["test_case"]
            
            if config_name not in config_stats:
                config_stats[config_name] = {
                    "total": 0,
                    "success": 0,
                    "label_correct": 0,
                    "total_confidence": 0.0,
                    "confidence_count": 0,
                    "avg_response_time": 0.0,
                    "response_time_count": 0,
                    "rag_count": item.get("rag_count", 0)
                }
            
            stats = config_stats[config_name]
            stats["total"] += 1
            
            if result.success:
                stats["success"] += 1
                predicted_label = result.response_json.get("Label", "UNKNOWN")
                confidence = result.response_json.get("Confidence", None)
                
                if predicted_label == test_case.expected_label:
                    stats["label_correct"] += 1
                
                if confidence is not None:
                    stats["total_confidence"] += confidence
                    stats["confidence_count"] += 1
                
                stats["avg_response_time"] += result.response_time
                stats["response_time_count"] += 1
        
        # 計算平均值
        for config_name, stats in config_stats.items():
            if stats["confidence_count"] > 0:
                stats["avg_confidence"] = stats["total_confidence"] / stats["confidence_count"]
            else:
                stats["avg_confidence"] = None
            
            if stats["response_time_count"] > 0:
                stats["avg_response_time"] = stats["avg_response_time"] / stats["response_time_count"]
            else:
                stats["avg_response_time"] = 0.0
        
        # 寫入 CSV
        with open(summary_path, 'w', newline='', encoding='utf-8-sig') as f:
            writer = csv.writer(f)
            
            # 寫入標題行
            writer.writerow([
                "測試配置",
                "RAG集合數量",
                "總測試數",
                "成功回應數",
                "成功回應率(%)",
                "標籤正確數",
                "標籤正確率(%)",
                "平均信心度",
                "平均回應時間(秒)"
            ])
            
            # 寫入數據行
            for config_name, stats in config_stats.items():
                success_rate = (stats["success"] / stats["total"] * 100) if stats["total"] > 0 else 0
                label_accuracy = (stats["label_correct"] / stats["total"] * 100) if stats["total"] > 0 else 0
                avg_confidence_str = f"{stats['avg_confidence']:.3f}" if stats['avg_confidence'] is not None else "N/A"
                rag_count = stats.get("rag_count", 0)
                
                writer.writerow([
                    config_name,
                    rag_count,
                    stats["total"],
                    stats["success"],
                    f"{success_rate:.2f}",
                    stats["label_correct"],
                    f"{label_accuracy:.2f}",
                    avg_confidence_str,
                    f"{stats['avg_response_time']:.2f}"
                ])
        
        logger.info(f"\n📊 比對總結：")
        for config_name, stats in config_stats.items():
            rag_count = stats.get("rag_count", 0)
            logger.info(f"\n{config_name}:")
            logger.info(f"  RAG 集合數量: {rag_count} 筆")
            logger.info(f"  總測試數: {stats['total']}")
            logger.info(f"  成功回應率: {stats['success']/stats['total']*100:.1f}%")
            logger.info(f"  標籤正確率: {stats['label_correct']/stats['total']*100:.1f}%")
            if stats['avg_confidence'] is not None:
                logger.info(f"  平均信心度: {stats['avg_confidence']:.3f}")
            logger.info(f"  平均回應時間: {stats['avg_response_time']:.2f} 秒")
        
        return str(summary_path)
    
    def generate_detailed_results_csv(self, all_results: List[Dict], test_cases: List[TestCase], output_dir: str) -> str:
        """
        生成詳細結果 CSV（包含所有測試集留言和每個 RAG 規模的判斷結果）
        
        Args:
            all_results: 所有測試結果
            test_cases: 測試案例列表
            output_dir: 輸出目錄
        
        Returns:
            詳細結果 CSV 檔案路徑
        """
        Path(output_dir).mkdir(parents=True, exist_ok=True)
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        detailed_path = Path(output_dir) / f"rag_detailed_results_{timestamp}.csv"
        
        # 組織結果：以測試案例為單位，收集每個 RAG 規模的判斷結果
        test_case_results = {}
        for item in all_results:
            test_case = item["test_case"]
            config_name = item["config"]
            result = item["result"]
            
            # 使用測試案例的唯一標識（stage_name）
            case_key = test_case.stage_name
            
            if case_key not in test_case_results:
                test_case_results[case_key] = {
                    "test_case": test_case,
                    "results": {}
                }
            
            test_case_results[case_key]["results"][config_name] = result
        
        # 🔥 v7.3：動態構建標題行（支援所有測試配置）
        # 從 all_results 中提取所有配置名稱
        config_names = sorted(set(item["config"] for item in all_results))
        
        # 寫入 CSV
        with open(detailed_path, 'w', newline='', encoding='utf-8-sig') as f:
            writer = csv.writer(f)
            
            # 🔥 v7.3：動態構建標題行
            header = [
                "用戶名稱",
                "留言內容",
                "上下文",
                "原始標籤（正確答案）"
            ]
            
            # 為每個配置添加三欄：判斷標籤、信心度、回應時間
            for config_name in config_names:
                header.extend([
                    f"{config_name}_判斷標籤",
                    f"{config_name}_信心度",
                    f"{config_name}_回應時間"
                ])
            
            # 為每個配置添加是否正確欄位
            for config_name in config_names:
                header.append(f"{config_name}_是否正確")
            
            writer.writerow(header)
            
            # 寫入數據行
            for case_key, case_data in test_case_results.items():
                test_case = case_data["test_case"]
                results = case_data["results"]
                
                # 提取用戶名稱
                user_name = getattr(test_case, 'user_name', "")
                if not user_name and "test_dataset" in test_case.stage_name:
                    # 嘗試從 stage_name 提取用戶名稱
                    parts = test_case.stage_name.split("_")
                    if len(parts) > 2:
                        user_name = parts[2] if parts[2] else ""
                
                # 提取留言內容和上下文
                current_message = test_case.current_message
                reply_history = test_case.reply_history
                expected_label = test_case.expected_label
                
                # 🔥 v7.3：動態提取每個配置的判斷結果
                def get_result(config_name: str) -> tuple:
                    """獲取指定配置的結果：(label, confidence, response_time, is_correct)"""
                    if config_name not in results:
                        return ("", "", "", "")
                    result = results[config_name]
                    if not result.success:
                        return ("ERROR", "", "", "")
                    
                    label = result.response_json.get("Label", "UNKNOWN")
                    confidence = result.response_json.get("Confidence", None)
                    response_time = result.response_time
                    is_correct = "是" if label == expected_label else "否"
                    
                    confidence_str = f"{confidence:.3f}" if confidence is not None else ""
                    response_time_str = f"{response_time:.2f}" if response_time else ""
                    
                    return (label, confidence_str, response_time_str, is_correct)
                
                # 🔥 v7.3：動態構建數據行
                row_data = [
                    user_name,
                    current_message[:500] if current_message else "",  # 留言內容（限制長度）
                    reply_history[:500] if reply_history else "",  # 上下文（限制長度）
                    expected_label  # 原始標籤（正確答案）
                ]
                
                # 為每個配置添加判斷結果（標籤、信心度、回應時間）
                for config_name in config_names:
                    label, conf, time_str, _ = get_result(config_name)
                    row_data.extend([label, conf, time_str])
                
                # 為每個配置添加是否正確
                for config_name in config_names:
                    _, _, _, is_correct = get_result(config_name)
                    row_data.append(is_correct)
                
                writer.writerow(row_data)
        
        logger.info(f"✅ 詳細結果 CSV 已輸出至: {detailed_path}")
        return str(detailed_path)

def main():
    """主函數（固定參數，執行進階 RAG 比對測試）"""
    import sys
    
    # 🔥 檢查是否指定了測試集 CSV
    test_dataset_csv = None
    if "--test-dataset" in sys.argv:
        idx = sys.argv.index("--test-dataset")
        if idx + 1 < len(sys.argv):
            test_dataset_csv = sys.argv[idx + 1]
    else:
        # 🔥 預設使用最新的測試集 CSV
        test_data_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "test_data"
        if test_data_dir.exists():
            test_csv_files = list(test_data_dir.glob("sentiment_rerun_test_*.csv"))
            if test_csv_files:
                # 使用最新的測試集 CSV
                test_dataset_csv = str(max(test_csv_files, key=lambda p: p.stat().st_mtime).name)
                logger.info(f"📁 自動選擇最新的測試集: {test_dataset_csv}")
    
    # 固定參數
    target = "徐巧芯"
    positive_party = "國民黨"
    negative_party = "民進黨"
    default_output_dir = str(PROJECT_ROOT / "backend" / "analytics" / "outputs" / "ai_benchmark")
    
    # 創建測試器（用於創建測試案例）
    tester = ModelTester(
        target=target,
        positive_party=positive_party,
        negative_party=negative_party,
        use_rag=True,
        show_prompt=False
    )
    
    # 執行進階 RAG 比對測試
    summary_path = tester.run_advanced_rag_comparison(
        output_dir=default_output_dir,
        test_dataset_csv=test_dataset_csv
    )
    
    logger.info(f"\n✅ 測試完成！總結檔案已保存至: {summary_path}")
    logger.info(f"\n💡 總結檔案包含不同 RAG 規模的比較：")
    logger.info(f"   - 不用RAG vs RAG_300筆 vs RAG_500筆 vs RAG_1000筆 vs RAG_2000筆")
    logger.info(f"   - 比較項目：準確率、信心度、回應時間")


if __name__ == "__main__":
    main()