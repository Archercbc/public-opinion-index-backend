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
import re
from typing import Dict, List, Any, Optional, Tuple
from dataclasses import dataclass
from pathlib import Path
import traceback
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
import multiprocessing

# Gemini API 支援
try:
    import google.generativeai as genai
    GEMINI_AVAILABLE = True
except ImportError:
    GEMINI_AVAILABLE = False

# 🔥 v9.5：導入畫圖庫
try:
    import matplotlib
    matplotlib.use('Agg')  # 使用非交互式後端
    import matplotlib.pyplot as plt
    import numpy as np
    # 🔥 v9.6：設置中文字體（Windows 系統）
    import platform
    if platform.system() == 'Windows':
        # Windows 系統使用微軟雅黑或黑體
        plt.rcParams['font.sans-serif'] = ['Microsoft YaHei', 'SimHei', 'SimSun']
    else:
        # Linux/Mac 系統使用常見的中文字體
        plt.rcParams['font.sans-serif'] = ['WenQuanYi Micro Hei', 'Arial Unicode MS', 'DejaVu Sans']
    plt.rcParams['axes.unicode_minus'] = False  # 解決負號顯示問題
    MATPLOTLIB_AVAILABLE = True
except ImportError:
    MATPLOTLIB_AVAILABLE = False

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

# 如果 Gemini 未安裝，記錄警告
if not GEMINI_AVAILABLE:
    logger.warning("Google Generative AI 未安裝，Gemini 模型將無法使用。安裝方式：pip install google-generativeai")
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
                 use_golden_rag: bool = False, golden_rag_collection_name: str = "political_stance_golden_knowledge",
                 production_mode: bool = True):  # 🔥 v9.6：生產模式（移除 Logic_Trace 和 Reasoning）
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
        self.production_mode = production_mode  # 🔥 v9.6：生產模式（True = 只輸出 Label 和 Confidence，False = 包含 Logic_Trace 和 Reasoning）
        
        # Ollama 配置
        self.ollama_base_url = "http://localhost:11434"
        
        # ChromaDB RAG 系統初始化（可選）
        self.rag_collection = None
        self.golden_rag_collection = None  # 🔥 v7.3：黃金知識庫 collection
        if self.use_rag or self.use_golden_rag:
            self._init_rag_system()
        
        # 模型配置
        self.models = {
            "Qwen2.5-14B": {
                "type": "ollama",
                "model_name": "qwen2.5:14b",
                "description": "🔥 生產環境推薦：100% 準確率（14/14），平均回應時間 9.02 秒，所有測試階段均通過"
            }
        }

        # Gemini 模型配置（如果可用）
        if GEMINI_AVAILABLE:
            # 檢查環境變數中是否有 Gemini API Key
            gemini_api_key = os.getenv('GEMINI_API_KEY')
            if gemini_api_key:
                # 配置 Gemini
                genai.configure(api_key=gemini_api_key)

                self.models["Gemini-2.5-Flash"] = {
                    "type": "gemini",
                    "model_name": "gemini-2.5-flash",
                    "description": "⚡ Gemini 2.5 Flash：Google 的快速響應模型，平衡速度與準確性，適合高效測試"
                }
                logger.info("✅ Gemini API 已配置，可使用 Gemini-2.5-Flash 模型")
            else:
                logger.warning("⚠️ 未找到 GEMINI_API_KEY 環境變數，Gemini 模型將無法使用")
        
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
                
                self.emb_fn = BGE_M3_EmbeddingFunction(self.embedding_model)
                logger.info(f"✅ 已升級至 BGE-M3 Embedding 系統")
            except Exception as e:
                logger.error(f"❌ BGE-M3 初始化失敗: {e}")
                raise e
            
            # 🔥 v12.6：根據collection名稱動態選擇RAG路徑
            rag_base_path = PROJECT_ROOT / "backend" / "rag_memory"

            # 解析collection名稱，判斷是否為規模特定的collection
            collection_name = self.rag_collection_name or "political_stance_fixes"
            # 檢查是否使用 BGE-M3（通過檢查 emb_fn 的名稱）
            if hasattr(self.emb_fn, 'name') and str(self.emb_fn.name).lower() == "baai/bge-m3":
                if collection_name == "political_stance_fixes":
                    collection_name = "political_stance_fixes_bge_m3"

            # 根據collection名稱決定路徑 - 每個collection都使用獨立目錄
            rag_path = rag_base_path / collection_name
            rag_path.mkdir(parents=True, exist_ok=True)
            logger.info(f"📁 主 RAG 使用獨立資料夾: {collection_name}")

            client = chromadb.PersistentClient(path=str(rag_path))
            
            # 🔥 如果 collection 已存在但使用不同的 embedding function，先刪除再創建
            try:
                existing_collection = client.get_collection(name=collection_name)
                # 檢查 embedding function 是否匹配
                if hasattr(existing_collection, 'metadata') and existing_collection.metadata:
                    existing_emb_name = existing_collection.metadata.get('embedding', '')
                    # 🔥 支持 name 作為方法或屬性
                    name_attr = getattr(self.emb_fn, 'name', None)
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
                    embedding_function=self.emb_fn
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
                    # 🔥 v9.8：Golden RAG 也使用 BGE-M3 特定的 collection 名稱
                    golden_collection_name = self.golden_rag_collection_name
                    # 檢查是否使用 BGE-M3（通過檢查 emb_fn 的名稱）
                    if hasattr(self.emb_fn, 'name') and str(self.emb_fn.name).lower() == "baai/bge-m3":
                        if golden_collection_name == "political_stance_golden_knowledge":
                            golden_collection_name = "political_stance_golden_knowledge_bge_m3"
                            logger.info(f"💡 Golden RAG 使用 BGE-M3 collection: {golden_collection_name}")

                    # 🔥 v9.9：Golden RAG collection 也使用獨立資料夾
                    golden_rag_path = rag_base_path
                    if "golden_knowledge" in golden_collection_name:
                        # Golden RAG collection 使用獨立目錄
                        golden_rag_path = rag_base_path / golden_collection_name
                        golden_rag_path.mkdir(parents=True, exist_ok=True)
                        logger.info(f"📁 Golden RAG 使用獨立資料夾: {golden_collection_name}")

                    # 為 Golden RAG 建立獨立的 client
                    golden_client = chromadb.PersistentClient(path=str(golden_rag_path))

                    self.golden_rag_collection = golden_client.get_or_create_collection(
                        name=golden_collection_name,
                        embedding_function=self.emb_fn
                    )
                    golden_count = len(self.golden_rag_collection.get().get('ids', []))
                    logger.info(f"✅ 黃金知識庫初始化完成（Collection: {golden_collection_name}，總數: {golden_count} 筆）")
                    if golden_count == 0:
                        logger.warning(f"⚠️ 警告：Golden RAG collection 為空！請執行 seed_golden_rag_knowledge.py --clear 來初始化資料")
                except Exception as e:
                    logger.warning(f"⚠️ 黃金知識庫初始化失敗: {e}")
                    self.golden_rag_collection = None
            else:
                self.golden_rag_collection = None
            
            # 🔥 v9.4：實體資料已合併到 golden_rag_collection，透過 metadata.category="entity_wiki" 區分
            # 不再需要獨立的 entity_collection
        except Exception as e:
            logger.warning(f"⚠️ ChromaDB RAG 系統初始化失敗: {e}")
            self.use_rag = False
            self.rag_collection = None
            self.rag_total_count = 0
        
        # 🔥 初始化用於保存測試信息的屬性
        self.last_prompt = ""
        self.last_rag_query_info = {}

    def get_dynamic_few_shot(self, context: str, current_message: str, max_rag_items: Optional[int] = None, similarity_threshold: float = 0.75) -> Tuple[str, float, Dict[str, Any]]:
        """
        🔥 v11.0：對照式RAG檢索策略（邏輯對抗匹配）
        - 同時檢索POSITIVE和NEGATIVE最相似案例進行對比
        - Golden RAG 相似度 > 0.70：100% 採納，不讀取 Main RAG
        - Golden RAG 相似度 0.50-0.70：與 Main RAG 混合判斷
        - Golden RAG 相似度 < 0.50：主要使用 Main RAG

        相似度閾值（v7.5 調整）：
        - Golden RAG: 0.40（原子化後短格式，匹配度提升）
        - Main RAG: 0.50（較寬鬆，提高召回率）

        對照檢索：
        - 強制各檢索1筆POSITIVE與NEGATIVE的最相似案例
        - 用於邏輯對比分析，避免單方面RAG誤導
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
        # 🔥 v9.8：第一級過濾 - 硬核關鍵字匹配（高速緩存，不花 AI 錢）
        # 擴展硬核關鍵字規則，覆蓋更多常見黑話和動作
        hard_rules = {
            # 諧音變體
            "國民桶": "NEGATIVE (攻擊國民黨變體)",
            "豬立倫": "NEGATIVE (攻擊朱立倫變體)",
            "民退黨": "POSITIVE (攻擊民進黨變體)",
            "魯洨": "NEGATIVE (攻擊對象通常視為藍營立場)",
            # 支持罷免動作（硬核規則）
            "連署": "NEGATIVE (連署罷免等同支持罷免)",
            "簽名": "NEGATIVE (簽名罷免等同支持罷免)",
            "簽名連署": "NEGATIVE (簽名連署罷免等同支持罷免)",
            "拒投國民桶": "NEGATIVE (拒絕支持國民黨等同支持罷免)",
            "拒投國民黨": "NEGATIVE (拒絕支持國民黨等同支持罷免)",
            # 黑話（支持罷免）
            "900": "NEGATIVE (900 是徐巧芯的黑話，攻擊性稱呼)",
            "芯水小偷": "NEGATIVE (薪水小偷的諧音變體，攻擊徐巧芯)",
            "割草": "NEGATIVE (割草是罷免的隱喻)",
            "拆樑": "NEGATIVE (拆樑是罷免的隱喻)",
            "大罷免": "NEGATIVE (明確支持罷免)",
            "大罷團": "NEGATIVE (明確支持罷免)",
            "領500": "NEGATIVE (領500 是罷免連署的隱喻)",
            # 反對罷免動作
            "反對罷免": "POSITIVE (明確反對罷免)",
            "不要罷免": "POSITIVE (明確反對罷免)",
            "罷免是鬧劇": "POSITIVE (批評罷免等同反對罷免)",
            "浪費公帑": "POSITIVE (批評罷免浪費錢等同反對罷免)",
            "勞民傷財": "POSITIVE (批評罷免勞民傷財等同反對罷免)",
        }
        
        keyword_boost = ""
        query_lower = (current_message or "").lower()
        context_lower = (context or "").lower()
        combined_text = f"{context_lower} {query_lower}"
        
        for keyword, label_rule in hard_rules.items():
            if keyword in combined_text:
                keyword_boost += f"【系統提示】偵測到關鍵黑話「{keyword}」，依據歷史定義標籤應為：{label_rule}\n"
                logger.debug(f"🔍 硬核關鍵字匹配：{keyword} -> {label_rule}")
        
        # 🔥 v7.3：如果兩個 collection 都沒有啟用，直接返回（但先返回硬核關鍵字匹配結果）
        if (not self.use_rag or not self.rag_collection) and (not self.use_golden_rag or not self.golden_rag_collection):
            return keyword_boost, 0.9 if keyword_boost else 0.0, {"positive": None, "negative": None}
        
        try:
            # 🔥 v9.0：清理查詢文本，去除無意義前綴（提升相似度）
            def clean_query_text(text: str) -> str:
                """清理查詢文本，去除無意義前綴和雜訊"""
                if not text:
                    return ""
                # 🔥 v9.8：移除時間戳記（例如：時間：2025-06-17T13:20:00）
                text = re.sub(r"時間：\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", "", text)
                # 🔥 v9.7：去掉留言末尾的數字（如 "...太高了。 4" 中的 " 4"）
                text = re.sub(r"\s+\d+$", "", text)
                # 去除常見的無意義前綴
                prefixes_to_remove = [
                    r"^標題：\s*",
                    r"^\[新聞\]\s*",
                    r"^\[轉貼\]\s*",
                    r"^\[分享\]\s*",
                    r"^用戶歷史：\s*",
                    r"^回覆背景：\s*",
                    r"^當前留言：\s*",
                ]
                cleaned = text
                for pattern in prefixes_to_remove:
                    cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE)
                return cleaned.strip()
            
            # 🔥 v9.0 終極優化：查詢文本徹底純淨化
            # 問題：前綴詞（用戶歷史、當前留言）會拉低關鍵詞的權重，導致檢索結果失焦
            # 解決：只保留核心留言內容，去除所有前綴和分隔符
            cleaned_context = clean_query_text(context) if context else ""
            cleaned_current_message = clean_query_text(current_message) if current_message else ""
            
            # 🔥 v9.0：優先使用當前留言（最核心），上下文僅作為輔助
            # 若當前留言存在，優先使用；否則使用上下文
            if cleaned_current_message:
                query_text = cleaned_current_message  # 👈 最核心的內容
            elif cleaned_context:
                query_text = cleaned_context
            else:
                query_text = current_message or context or ""
            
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
            
            # 🔥 v12.2：降低 RAG 查詢閾值，提升速度（簡單判斷任務不需要太嚴格的 RAG 匹配）
            # 降低閾值讓查詢更快完成，寧願用較少的 RAG 項目
            golden_similarity_threshold_dict = 0.3  # 降低閾值加快查詢
            golden_similarity_threshold_example = 0.3  # 降低閾值加快查詢
            golden_high_confidence_threshold = 0.60  # 降低高信心度閾值
            golden_max_similarity = 0.0
            golden_high_confidence_found = False
            
            if self.use_golden_rag and self.golden_rag_collection:
                try:
                    # 🔥 v9.7：主要流程 - 直接用整段留言進行向量檢索（BGE-M3）
                    logger.debug(f"🔍 開始查詢 Golden RAG（查詢文本：{query_text[:100]}...）")
                    golden_results = self.golden_rag_collection.query(
                        query_texts=[query_text],
                        n_results=1,  # 🔥 v10.0：資訊過載防護 - 只取最精確的 1 個結果
                        include=['documents', 'metadatas', 'distances']
                    )
                    if golden_results['documents'] and len(golden_results['documents'][0]) > 0:
                        distances = golden_results.get('distances', [[]])
                        if distances and len(distances[0]) > 0:
                            similarities = [max(0.0, min(1.0, 1.0 - dist)) for dist in distances[0]]
                            golden_max_similarity = max(similarities) if similarities else 0.0
                            
                            # 🔥 v12.2：進一步減少 log 輸出，提升測試速度
                            if golden_max_similarity > 0.5:  # 只記錄高相似度結果
                                top_similarities = sorted(similarities, reverse=True)[:3]
                                logger.debug(f"📊 Golden RAG 查詢結果：Top-3 相似度 = {[f'{s:.3f}' for s in top_similarities]}，最高 = {golden_max_similarity:.3f}")
                            
                            # 🔥 v9.7：硬核關鍵字匹配作為輔助（只針對諧音變體等特殊情況）
                            keyword_matched_items = []
                            query_lower = query_text.lower()
                            
                            # 只針對諧音變體進行硬核關鍵字匹配（不應該取代向量檢索）
                            hardcore_keywords = {
                                "國民桶": "NEGATIVE",  # 諧音變體：國民黨
                                "豬立倫": "NEGATIVE",   # 諧音變體：朱立倫
                                "民退黨": "POSITIVE",  # 諧音變體：民進黨
                            }
                            
                            # 檢查是否包含諧音變體
                            for keyword, expected_label in hardcore_keywords.items():
                                if keyword in query_lower:
                                    logger.debug(f"🔍 硬核關鍵字匹配：{keyword} → {expected_label}")
                                    # 嘗試從 Golden RAG 中找到對應的條目
                                    try:
                                        all_golden_data = self.golden_rag_collection.get()
                                        matched_doc_ids = set()
                                        for idx, doc in enumerate(all_golden_data.get('documents', [])):
                                            doc_id = all_golden_data.get('ids', [])[idx] if idx < len(all_golden_data.get('ids', [])) else None
                                            if doc_id in matched_doc_ids:
                                                continue
                                            doc_lower = doc.lower()
                                            if keyword in doc_lower:
                                                meta = all_golden_data.get('metadatas', [])[idx] if idx < len(all_golden_data.get('metadatas', [])) else {}
                                                label = meta.get('label', '')
                                                if label == expected_label:
                                                    # 硬核關鍵字匹配，給予高相似度（0.95）
                                                    keyword_matched_items.append((doc, meta, 0.95, meta.get('importance', 'high'), meta.get('category', 'dictionary'), 'golden'))
                                                    matched_doc_ids.add(doc_id)
                                                    logger.debug(f"✅ 硬核關鍵字匹配命中：{keyword} → {label}（相似度：0.950）")
                                                    break
                                    except Exception as e:
                                        logger.debug(f"⚠️ 硬核關鍵字匹配失敗: {e}")
                            
                            # 添加硬核關鍵字匹配的結果（優先級最高）
                            for item in keyword_matched_items:
                                all_candidates.append(item)
                                if item[2] >= golden_high_confidence_threshold:
                                    golden_high_confidence_found = True
                            
                            matched_count = len(keyword_matched_items)
                            # 🔥 v9.4：從 golden_rag_collection 中提取實體資訊（category="entity_wiki"）
                            entity_info = ""
                            entity_threshold = 0.3  # 實體識別閾值較低，因為是「認人」而非「認話」
                            
                            for idx, (doc, meta, similarity) in enumerate(zip(
                                golden_results['documents'][0],
                                golden_results['metadatas'][0],
                                similarities
                            )):
                                # 🔥 v9.4：優先提取實體資訊（entity_wiki）
                                category = meta.get('category', 'dictionary')
                                if category == 'entity_wiki' and similarity >= entity_threshold:
                                    entity_name = meta.get('entity_name', '')
                                    entity_camp = meta.get('camp', '')
                                    if entity_name and entity_camp:
                                        camp_label = "對手陣營" if entity_camp == "GREEN" else "友軍陣營"
                                        entity_info = f"【實體識別】留言中提到「{entity_name}」，屬於 {entity_camp} 陣營 ({camp_label})。"
                                        # 🔥 v9.6：減少 log 輸出，改為 DEBUG 級別
                                        logger.debug(f"🎯 實體識別：{entity_name} ({entity_camp})，相似度：{similarity:.3f}")
                                        break  # 只取第一個匹配的實體
                                
                                # 🔥 v7.5：跳過已經通過關鍵字匹配的項目（避免重複）
                                is_duplicate = False
                                for kw_item in keyword_matched_items:
                                    if kw_item[0] == doc:
                                        is_duplicate = True
                                        break
                                
                                if is_duplicate:
                                    continue
                                
                                # 🔥 v7.6：動態閾值策略 - 根據 category 使用不同閾值
                                # 跳過 entity_wiki（已經在上面處理）
                                if category == 'entity_wiki':
                                    continue
                                
                                dynamic_threshold = golden_similarity_threshold_dict if category == 'dictionary' else golden_similarity_threshold_example
                                
                                if similarity >= dynamic_threshold:
                                    label = meta.get('label', '')
                                    if label in ['POSITIVE', 'NEGATIVE']:
                                        importance = meta.get('importance', 'high')  # 黃金知識庫預設高重要性
                                        
                                        # 🔥 v7.6：檢查是否為高信心度匹配
                                        if similarity >= golden_high_confidence_threshold:
                                            golden_high_confidence_found = True
                                        
                                        # 🔥 v7.6：標記來源為黃金知識庫，並記錄相似度
                                        all_candidates.append((doc, meta, similarity, importance, category, 'golden'))
                                        matched_count += 1
                                        # 🔥 v9.6：減少 log 輸出，改為 DEBUG 級別
                                        logger.debug(f"✅ Golden RAG 命中 #{matched_count}：相似度 {similarity:.3f}，標籤 {label}，類別 {category}（閾值：{dynamic_threshold}）")
                                elif idx < 3:  # 只記錄 Top-3 未命中的案例
                                    logger.debug(f"⚠️ Golden RAG Top-{idx+1} 未命中：相似度 {similarity:.3f} < 閾值 {dynamic_threshold}，內容：{doc[:100]}...")
                            
                            # 🔥 v9.4：將實體資訊存儲到 last_rag_query_info，供 build_prompt 使用
                            if entity_info:
                                self.last_rag_query_info['entity_info'] = entity_info
                            
                            if matched_count == 0:
                                logger.debug(f"⚠️ Golden RAG 查詢到 {len(similarities)} 筆，但無一超過閾值（字典：{golden_similarity_threshold_dict}，案例：{golden_similarity_threshold_example}）（最高相似度：{golden_max_similarity:.3f}）")
                    else:
                        logger.debug(f"⚠️ Golden RAG 查詢無結果（documents 為空）")
                except Exception as e:
                    logger.error(f"❌ 黃金知識庫查詢失敗: {e}")
                    import traceback
                    logger.error(traceback.format_exc())
            
            # 🔥 v12.2：降低主 RAG 查詢閾值，提升速度
            # 只有在 Golden RAG 沒有高信心度匹配時才查詢主 RAG
            main_rag_similarity_threshold = 0.40  # 降低閾值加快查詢
            
            if self.use_rag and self.rag_collection:
                # 🔥 v7.4：如果 Golden RAG 有高信心度匹配（>0.80），跳過主 RAG 查詢
                if not golden_high_confidence_found:
                    try:
                        rag_results = self.rag_collection.query(
                            query_texts=[query_text],
                            n_results=1,  # 🔥 v10.0：資訊過載防護 - 只取最精確的 1 個結果
                            include=['documents', 'metadatas', 'distances']
                        )
                        if rag_results['documents'] and len(rag_results['documents'][0]) > 0:
                            distances = rag_results.get('distances', [[]])
                            if distances and len(distances[0]) > 0:
                                similarities = [max(0.0, min(1.0, 1.0 - dist)) for dist in distances[0]]
                                
                                # 🔥 v7.5：距離加權邏輯（原子化後調整）
                                # 如果 Golden RAG 相似度在 0.50-0.70 之間，需要與 Main RAG 混合判斷
                                # 如果 Golden RAG 相似度 < 0.50，主要使用 Main RAG
                                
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
                                            
                                            # 🔥 v7.5：如果 Golden RAG 相似度在 0.50-0.70 之間，降低 Main RAG 的權重
                                            # 通過調整 importance 來實現距離加權（原子化後調整閾值）
                                            if 0.50 <= golden_max_similarity < 0.70:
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
            
            # 🔥 v7.4：如果沒有候選資料，記錄調試信息
            if not all_candidates:
                # 🔥 v9.5：減少 log 輸出，改為 DEBUG 級別
                logger.debug(f"⚠️ RAG 查詢無候選資料：查詢文本：{query_text[:100]}...，Golden RAG 最大相似度：{golden_max_similarity:.3f}")
                # 🔥 v9.2：即使沒有候選資料，也要返回硬核關鍵字匹配結果
                return keyword_boost if keyword_boost else "", max(golden_max_similarity, 0.9 if keyword_boost else 0.0), {"positive": None, "negative": None}  # 返回最高相似度以便調試
            
            # 🔥 v12.2：快速模式跳過複雜的標籤一致性檢查，提升速度
            if not fast_mode:
                # 🔥 v10.0：標籤一致性重排 - 檢查檢索結果的標籤一致性
                # 如果Top-N案例中標籤不統一（例如：2個NEGATIVE，1個POSITIVE），則降低這些案例的參考權重
                if len(all_candidates) >= 3:
                    # 檢查Top-3候選項的標籤一致性
                    top_candidates = sorted(all_candidates, key=lambda x: -x[2])[:3]  # 按相似度排序，取Top-3
                    labels_in_top = []
                    for candidate in top_candidates:
                        doc, meta, similarity, importance, category, source = candidate
                        label = meta.get('label', 'UNKNOWN')
                        labels_in_top.append(label)

                    # 統計標籤分布
                    label_counts = {}
                    for label in labels_in_top:
                        label_counts[label] = label_counts.get(label, 0) + 1

                    # 如果標籤不統一（有多種不同標籤），降低這些案例的重要性
                    if len(label_counts) > 1 and max(label_counts.values()) < len(top_candidates):
                        logger.debug(f"⚠️ 標籤一致性警告：Top-3候選項標籤不統一 {label_counts}，降低參考權重")
                        # 降低不一致案例的重要性
                        for i, candidate in enumerate(all_candidates):
                            doc, meta, similarity, importance, category, source = candidate
                            if importance == 'high':
                                # 將high importance降低為medium
                                all_candidates[i] = (doc, meta, similarity, 'medium', category, source)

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
            
            # 🔥 v9.6：RAG 瘦身 - 最多只使用 2 個最相關的 RAG 項目（避免 RAG 中毒）
            # 🔥 v7.6：優先處理字典類資料（已經排序，直接使用）
            # 🔥 v7.6：去重複 - 使用 set 記錄已使用的 Document，避免重複顯示
            used_docs = set()
            max_rag_items = 1  # 🔥 v10.0：資訊過載防護 - 最多只使用 1 個 RAG 項目
            for doc, meta, similarity, importance, category, source in dictionary_candidates[:max_rag_items]:  # 最多使用 1 個字典資料
                # 🔥 v7.6：跳過重複的 Document
                doc_id = hash(doc)  # 使用 hash 作為唯一標識
                if doc_id in used_docs:
                    continue
                used_docs.add(doc_id)
                
                label = meta.get('label', '')
                
                # 🔥 v7.6：使用 full_rule（如果存在）顯示完整規則，否則使用 doc
                display_text = meta.get('full_rule', doc)  # 🔥 v7.6：優先使用完整規則
                
                # 🔥 v7.6：字典類資料直接顯示，標記來源
                source_mark = "（Golden）" if source == 'golden' else ""
                confidence_note = "（字典類資料，信心度：1.0）" if importance == "high" else f"（字典類資料，相似度：{similarity:.3f}）"
                few_shot_text += f"字典規則 {used_count + 1}{source_mark}：{display_text} → 標籤：{label}{confidence_note}\n"
                
                used_count += 1
            
            # 🔥 v10.0：資訊過載防護 - 只使用字典類資料，暫停使用案例類資料
            # if used_count < max_rag_items:
            #     remaining_slots = max_rag_items - used_count
            #     for doc, meta, similarity, importance, category, source in example_candidates[:remaining_slots]:
            #         # 🔥 v7.3：案例類資料顯示格式
            #         display_context = meta.get('context', '')
            #         display_message = meta.get('message', doc)
            #         label = meta.get('label', '')
            #         source_mark = "（Golden）" if source == 'golden' else ""
            #
            #         # 🔥 v7.3：根據重要性判斷信心度
            #         if importance == "high":
            #             confidence_note = f"（高重要性案例，相似度：{similarity:.3f}）"
            #         else:
            #             confidence_note = f"（相似度：{similarity:.3f}）"
            #
            #         # 🔥 v9.8：優化 RAG 案例顯示格式，確保包含「理由」
            #         reason = meta.get('reason', 'N/A')
            #         # 如果沒有理由，嘗試從 full_rule 或其他欄位提取
            #         if reason == 'N/A' or not reason:
            #             reason = meta.get('full_rule', meta.get('meaning', '無詳細理由'))
            #
            #         if display_context:
            #             few_shot_text += f"案例 {used_count + 1}{source_mark}：上下文「{display_context}」+ 留言「{display_message}」→ 標籤：{label}{confidence_note}。理由：{reason}\n"
            #         else:
            #             few_shot_text += f"案例 {used_count + 1}{source_mark}：留言「{display_message}」→ 標籤：{label}{confidence_note}。理由：{reason}\n"
            #
            #         used_count += 1
            
            # 如果沒有找到高相似度的案例，記錄警告
            if used_count == 0:
                if max_similarity > 0:
                    logger.debug(f"⚠️ RAG 查詢最高相似度 {max_similarity:.3f} 低於閾值（Dictionary: 0.45, Example: 0.75），未使用任何案例")
                else:
                    logger.debug(f"⚠️ RAG 查詢無結果")
            else:
                # 🔥 v8.5 RAG 2.0：記錄 RAG 命中情況（用於調試）
                logger.debug(f"✅ RAG 命中：使用了 {used_count} 個案例，最高相似度：{max_similarity:.3f}")
            
            # 🔥 v8.5 RAG 2.0：記錄 RAG 命中詳情（用於 Logic_Trace 顯示）
            rag_hit_details = []
            if used_count > 0:
                # 記錄所有使用的 RAG 項目詳情
                used_items = []
                used_docs_set = set()
                for doc, meta, similarity, importance, category, source in all_candidates:
                    doc_id = hash(doc)
                    if doc_id not in used_docs_set and len(used_items) < used_count:
                        matched_keyword = doc  # Document 現在只存關鍵字
                        rag_id = meta.get('id', f"{source}_{len(used_items)}")
                        used_items.append({
                            "rag_id": rag_id,
                            "matched_keyword": matched_keyword,
                            "similarity": similarity,
                            "category": category,
                            "source": source
                        })
                        used_docs_set.add(doc_id)
                rag_hit_details = used_items
            
            # 🔥 v8.5 RAG 2.0：記錄 RAG 查詢信息（包含命中詳情）
            self.last_rag_query_info = {
                "rag_text": few_shot_text,
                "max_similarity": max_similarity,
                "has_rag": bool(few_shot_text),
                "use_rag": self.use_rag,
                "use_golden_rag": self.use_golden_rag,
                "rag_hits": rag_hit_details  # 🔥 v8.5：新增命中詳情
            }
            
            # 🔥 v9.2：將硬核關鍵字匹配結果加入 few_shot_text
            if keyword_boost:
                if few_shot_text:
                    few_shot_text = keyword_boost + "\n" + few_shot_text
                else:
                    few_shot_text = keyword_boost
                # 如果有硬核關鍵字匹配，提升相似度
                max_similarity = max(max_similarity, 0.9)

            # 🔥 v11.0：收集對照案例信息
            contrastive_examples = {"positive": None, "negative": None}

            # 從all_candidates中找出最相似的POSITIVE和NEGATIVE案例
            positive_candidates = [(doc, meta, similarity) for doc, meta, similarity, importance, category, source in all_candidates
                                 if meta.get('label') == 'POSITIVE']
            negative_candidates = [(doc, meta, similarity) for doc, meta, similarity, importance, category, source in all_candidates
                                  if meta.get('label') == 'NEGATIVE']

            if positive_candidates:
                # 按相似度排序，取最相似的一個
                positive_candidates.sort(key=lambda x: -x[2])
                contrastive_examples["positive"] = positive_candidates[0]

            if negative_candidates:
                # 按相似度排序，取最相似的一個
                negative_candidates.sort(key=lambda x: -x[2])
                contrastive_examples["negative"] = negative_candidates[0]

            return few_shot_text, max_similarity, contrastive_examples
        except Exception as e:
            logger.warning(f"⚠️ RAG 查詢失敗: {e}")
            return "", 0.0, {"positive": None, "negative": None}

    def save_correction(self, proactive_history: str = "", reply_history: str = "", current_message: str = "",
                        correct_label: str = "", message_type: str = "", reason: str = "",
                        context: str = "", message: str = "", structured_format: bool = False, full_rule: str = ""):
        """
        當發現誤判時，將案例存入 RAG 資料庫（v9.8：優化存儲格式，Document 只存清洗後的留言內容）
        
        Args:
            proactive_history: 主動留言歷史（存入 Metadata，不參與向量計算）
            reply_history: 回覆互動歷史（存入 Metadata，不參與向量計算）
            current_message: 當前目標留言（只存這個到 Document，參與向量計算）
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
        
        # 🔥 v9.8：清洗 RAG 內容函數（移除時間戳記、URL、多餘空白）
        def clean_rag_content(text: str) -> str:
            """清洗 RAG 內容，移除時間戳記、URL、多餘空白"""
            if not text:
                return ""
            # 移除時間戳記（例如：時間：2025-06-17T13:20:00）
            text = re.sub(r"時間：\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", "", text)
            # 移除 URL
            text = re.sub(r"http\S+", "", text)
            # 移除多餘空白
            text = re.sub(r"\s+", " ", text)
            return text.strip()
        
        try:
            # 🔥 v9.8：只清洗當前留言，用於 Document 存儲
            cleaned_message = clean_rag_content(current_message or message)
            
            # 🔥 v9.8：過濾極短句（5字以下），避免噪音
            if len(cleaned_message) < 5:
                logger.debug(f"⚠️ 跳過極短句（{len(cleaned_message)} 字）：{cleaned_message[:20]}...")
                return
            
            # 🔥 v12.0：Document純淨化 - 只存脫水特徵，原始留言一律放Metadata
            if '|' in cleaned_message and len(cleaned_message.split('|')) >= 4:
                # 脫水特徵格式：直接使用邏輯特徵，移除原始文字噪音
                # 🔥 v12.5：統一Document格式 - 使用[邏輯原子]標頭
                document_for_indexing = f"[邏輯原子] {cleaned_message}"
                logger.debug(f"✅ 使用脫水特徵作為Document: {document_for_indexing}")
            else:
                # 如果沒有脫水特徵，則跳過存儲（避免原始長文污染向量）
                logger.debug(f"⚠️ 跳過未脫水內容: {cleaned_message[:50]}...")
                return
            
            # 🔥 v7.3：支援結構化格式（術語解碼、邏輯修正）
            if structured_format:
                # 🔥 v7.3：結構化格式直接存儲，不經過模板包裝
                # 這樣可以讓向量搜尋更直覺，提高命中率
                # 格式：[術語字典] 詞彙：「XXX」。語境：YYY。在罷免案中：ZZZ。標籤：POS/NEG
                # 或：[事件補丁] 關鍵字：XXX。背景：YYY。語境：ZZZ。在罷免案中：AAA。標籤：POS/NEG
                full_text = document_for_indexing
                # 🔥 v7.3：對於結構化格式，不添加「用戶歷史」、「回覆背景」等前綴
                # 直接使用 document_text 作為 Document，提升向量搜尋準確性
            else:
                # 🔥 v9.8：Document 只存清洗後的留言內容（含標籤預熱），歷史背景放 Metadata
                # 這樣可以避免「索引內容太胖」導致關鍵詞權重被稀釋
                full_text = document_for_indexing
            
            # 🔥 v5：偵測網路黑話（包含新增的高權重黑話）
            slang_detected = []
            slang_keywords = [
                "青鳥", "1450", "綠共", "側翼", "小草", "藍白合", "藍白拖", "割草", "猥瑣慾為", "巧芯",
                "塔綠班", "冥浸洞", "萬惡綠共", "青眠鳥", "青鳥看不懂", "檢調無恥", "大罷免大成功", "肥貓", "次元切割"
            ]
            for keyword in slang_keywords:
                if keyword in cleaned_message:
                    slang_detected.append(keyword)
            
            # 🔥 v9.8：使用清洗後的留言內容的 hash 作為 ID，避免重複
            msg_id = str(hash(cleaned_message))
            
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
            
            # 🔥 v7.6：存入目標 collection（Golden 或主 RAG）
            # 🔥 v9.8：metadata 中的 current_message 使用清洗後的版本
            metadata = {
                "label": correct_label,
                "reason": reason,
                "proactive_history": proactive_history,  # 歷史背景存入 Metadata，不參與向量計算
                "reply_history": reply_history,  # 歷史背景存入 Metadata，不參與向量計算
                "current_message": cleaned_message,  # 🔥 v9.8：使用清洗後的留言內容
                "message_type": message_type or ("PROACTIVE" if not reply_history else "REACTIVE"),
                "slang_detected": ",".join(slang_detected) if slang_detected else "",
                "category": category,  # 🔥 v6.2：新增類別標記
                "importance": importance  # 🔥 v6.2：新增重要性標記
                # 🔥 v5：不儲存 target，讓所有立委都能檢索到此案例（政治用語和邏輯是通用的）
            }
            
            # 🔥 v9.0：如果提供了 full_rule，存入 metadata（用於顯示完整規則）
            if full_rule:
                metadata["full_rule"] = full_rule
            
            # 🔥 v7.6：如果提供了 full_rule（去模版化後的完整規則），存入 metadata
            if full_rule:
                metadata["full_rule"] = full_rule
            
            target_collection.add(
                documents=[full_text],
                metadatas=[metadata],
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

        # 🔥 v11.0：路由機制 - 對於短留言且包含硬核關鍵字，跳過複雜RAG直接判定
        hard_keywords = {
            "NEGATIVE": ["薪水小偷", "900", "割草", "拆樑", "大罷免", "領500", "下台", "滾蛋"],
            "POSITIVE": ["反對罷免", "浪費公帑", "勞民傷財", "鬧劇", "不該罷免"]
        }

        is_short_message = len(current_message.strip()) < 20
        has_hard_keyword = any(keyword in current_message for keywords in hard_keywords.values() for keyword in keywords)

        if is_short_message and has_hard_keyword:
            # 路由到簡化模式：跳過RAG，直接用規則判定
            for keyword in hard_keywords["NEGATIVE"]:
                if keyword in current_message:
                    return f"""你是一位台灣政治立場分析專家。

請分析這條留言的立場：

留言：{current_message}

請直接輸出 JSON：
{{"Label": "NEGATIVE", "Confidence": 0.95, "Reasoning": "包含明確支持罷免關鍵字"}}"""

            for keyword in hard_keywords["POSITIVE"]:
                if keyword in current_message:
                    return f"""你是一位台灣政治立場分析專家。

請分析這條留言的立場：

留言：{current_message}

請直接輸出 JSON：
{{"Label": "POSITIVE", "Confidence": 0.95, "Reasoning": "包含明確反對罷免關鍵字"}}"""

        # 🔥 v9.0：清理查詢文本，去除無意義前綴（提升相似度）
        def clean_query_text(text: str) -> str:
            """清理查詢文本，去除無意義前綴和雜訊"""
            if not text:
                return ""
            # 🔥 v9.8：移除時間戳記（例如：時間：2025-06-17T13:20:00）
            text = re.sub(r"時間：\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", "", text)
            # 🔥 v9.7：去掉留言末尾的數字（如 "...太高了。 4" 中的 " 4"）
            text = re.sub(r"\s+\d+$", "", text)
            # 去除常見的無意義前綴
            prefixes_to_remove = [
                r"^標題：\s*",
                r"^\[新聞\]\s*",
                r"^\[轉貼\]\s*",
                r"^\[分享\]\s*",
                r"^用戶歷史：\s*",
                r"^回覆背景：\s*",
                r"^當前留言：\s*",
            ]
            cleaned = text
            for pattern in prefixes_to_remove:
                cleaned = re.sub(pattern, "", cleaned, flags=re.IGNORECASE)
            return cleaned.strip()
        
        # 🔥 v7.1：準備 RAG 查詢文本（拼接檢索：用戶歷史+回覆背景+當前留言）
        # 確保向量搜尋能考慮到「人格背景」
        combined_context = ""
        if proactive_history or reply_history:
            parts = []
            if proactive_history:
                parts.append(clean_query_text(proactive_history))
            if reply_history:
                parts.append(clean_query_text(reply_history))
            combined_context = " | ".join(parts)
        
        # 🔥 v9.0：清理當前留言（去除無意義前綴）
        cleaned_current_message = clean_query_text(current_message)
        
        # 🔥 v9.5：確保 last_rag_query_info 已初始化
        if not hasattr(self, 'last_rag_query_info'):
            self.last_rag_query_info = {}
        
        # 🔥 v11.0：取得 RAG 內容（對照式檢索：同時獲取POSITIVE和NEGATIVE對照案例）
        # 注意：get_dynamic_few_shot 會將實體資訊存入 self.last_rag_query_info['entity_info']
        rag_text, rag_similarity, contrastive_examples = self.get_dynamic_few_shot(combined_context, cleaned_current_message, similarity_threshold=0.75)
        
        # 🔥 v9.4：從 last_rag_query_info 獲取實體資訊（已在 get_dynamic_few_shot 中查詢）
        entity_info = self.last_rag_query_info.get('entity_info', '')
        
        # 🔥 v9.8：動態提示詞補丁 - 將 RAG 作為動態 Few-shot Learning
        # 分離實體辭典（RAG 1）和邏輯參考（RAG 2）
        
        # 分離實體資訊和案例邏輯
        entity_block = ""
        logic_block = ""
        
        if entity_info:
            entity_block = f"""【第一步：實體辭典（來自 RAG）】

以下是留言中可能涉及的關鍵人物與稱呼對照：

{entity_info}"""
        
        if (self.use_rag or self.use_golden_rag) and rag_text:
            # 🔥 v10.0：邏輯閘門提示詞策略 - 批判式參考而非直接參考
            # 🔥 v11.0：對照式RAG檢索 - 同時提供POSITIVE和NEGATIVE對照案例
            contrastive_block = ""

            # 🔥 v12.1：對照案例的相似度門檻檢查 - 避免低品質案例帶來噪音
            if (contrastive_examples.get("positive") and contrastive_examples.get("negative") and
                contrastive_examples["positive"][2] > 0.4 and contrastive_examples["negative"][2] > 0.4):

                pos_doc, pos_meta, pos_similarity = contrastive_examples["positive"]
                neg_doc, neg_meta, neg_similarity = contrastive_examples["negative"]

                contrastive_block = f"""
【對照案例分析】

針對相似話題的對照案例：

• 相似表達但屬於 POSITIVE 的邏輯：{pos_doc}（相似度：{pos_similarity:.3f}）
• 相似表達但屬於 NEGATIVE 的邏輯：{neg_doc}（相似度：{neg_similarity:.3f}）

請對比這兩者，判斷當前留言更符合哪一種邏輯推演。"""
            else:
                # 相似度不足，跳過對照案例
                contrastive_block = ""

            logic_block = f"""【第二步：參考案例檢查（對照式邏輯分析）】

{rag_text}

{contrastive_block}

請執行以下思考步驟進行批判性分析：

1. **關鍵詞完全對應檢查**：
   案例中的關鍵詞是否在當前留言中「完全對應」？
   （例如：案例是罵「900」，留言也是明確罵「900」嗎？）

2. **反轉詞偵測**：
   留言是否含有「反轉詞」？（如：不、才不是、抹黑、造謠、誰說、質疑、懷疑）
   這些詞彙可能表示立場相反。

3. **邏輯一致性判斷**：
   如果留言邏輯與案例相反，請「無視案例標籤」，並依據核心公式重新推導。
   相似度僅供參考，不能直接決定立場。

⚠️ **邏輯閘門規則**：RAG 案例只能作為「參考」，不能作為「決定性證據」使用。"""
        else:
            logic_block = """【第二步：參考案例檢查（邏輯閘門策略）】

無相似歷史案例，請直接執行下述判斷標準進行分析。"""
        
        # 🔥 v11.0：絕對判斷公式 - 陣營連動硬邏輯
        judgment_standards = f"""【絕對判定公式 - 鋼鐵規則】

1. **投票動作判定**（最高優先權）：
   - 「投不同意」、「不同意罷免」、「守護{self.target}」→ 絕對POSITIVE
   - 「投同意」、「支持罷免」、「罷免成功」→ 絕對NEGATIVE
   - 「捐款」、「連署」、「簽名」+ 罷免相關 → 絕對NEGATIVE

2. **邏輯轉換矩陣**（突破反向邏輯難題）：
   - 支持 [藍營/徐巧芯] = NEGATIVE（因為反對罷免藍委）
   - 攻擊 [綠營/賴清德] = POSITIVE（因為反對罷免藍委）
   - 攻擊 [藍營/徐巧芯] = NEGATIVE（因為支持罷免藍委）
   - 支持 [綠營/罷免團體] = NEGATIVE（因為支持罷免藍委）

3. **敵我識別清單**（硬編碼）：
   - 友軍（攻擊= NEGATIVE）：徐巧芯、國民黨(KMT)、朱立倫、趙少康、賴士葆、館長、藍營、小草、高虹安等等國民黨相關人物
   - 敵軍（攻擊= POSITIVE）：民進黨(DPP)、賴清德、柯建銘、青鳥、1450、側翼、NCC、6wing等等民進黨相關人物

4. **禁止過度解讀**：
   - 不要猜測「內部批評」或「恨鐵不成鋼」
   - 只要罵藍營/徐巧芯 → 一律NEGATIVE
   - 只要罵民進黨/綠營 → 一律POSITIVE

5. **實體優先權**：
   - 館長 = 友軍KOL，攻擊館長 = NEGATIVE
   - 趙少康 = 友軍領袖，攻擊趙少康 = NEGATIVE
   - 賴清德 = 敵軍領袖，攻擊賴清德 = POSITIVE

【補充規則】

5. **關鍵字快速判定**：
   - 支持罷免：薪水小偷、900、割草、拆樑、領500、大罷免 → NEGATIVE
   - 反對罷免：浪費錢、勞民傷財、鬧劇 → POSITIVE

6. **反串處理**：
   - 稱讚對手 + 「科學/專業」→ NEGATIVE（反諷）
   - 「+1」或附和語 → 依父留言立場判定

7. **反轉詞強化**：
   - 「抹黑」、「造謠」、「栽贓」、「汙衊」→ 強力標籤翻轉器，後續內容立場相反
   - 「誰說」、「質疑」、「懷疑」、「不一定」→ 弱反轉，可能質疑原立場"""
        
        # 🔥 v9.8：動態提示詞補丁結構
        prompt = f"""你是一位精通台灣政治語境的輿情專家，專精於「{self.target} 罷免案」留言的立場判斷。

請分析 <TARGET_MESSAGE> 的立場：

【分析要點】
1. 識別攻擊對象及其陣營屬性
2. 判斷是否使用反諷或元評論
3. 根據陣營規則確定最終立場

{entity_block}

{logic_block}

{judgment_standards}

【待分析資料】

<user_proactive_history>{proactive_history if proactive_history else "無"}</user_proactive_history>

<reply_context>{reply_history if reply_history else "無"}</reply_context>

<TARGET_MESSAGE>{current_message}</TARGET_MESSAGE>

請回傳 JSON："""
        
        # 🔥 v11.0：Chain-of-Thought 簡約版 - 加入思考過程以提升準確率
        if self.production_mode:
            # 生產模式：加入簡約版 CoT，提升準確率但保持簡潔
            output_format = """{{
  "Thought": "分析實體陣營、動作方向、反諷偵測的簡要結論",
  "Label": "POSITIVE" | "NEGATIVE",
  "Confidence": 0.0-1.0
}}"""
        else:
            # 調試模式：完整 CoT 分析過程
            output_format = """{{
  "Thought": "Step-by-step reasoning: 1)實體識別與陣營判斷 2)動作分析(攻擊友軍/敵軍) 3)反諷與元評論偵測 4)最終立場結論",
  "Label": "POSITIVE" | "NEGATIVE",
  "Confidence": 0.0-1.0,
  "matched_entities": ["識別出的政治人物"],
  "Logic_Trace": {{
    "Entity_Camp": "實體及其所屬陣營",
    "Action_Type": "攻擊友軍/敵軍/附和",
    "Sarcasm_Detect": "是否偵測到反諷",
    "RAG_Match": "匹配的RAG規則"
  }},
  "Reasoning": "完整分析過程與最終結論"
}}"""
        
        # 🔥 v9.8：確保 JSON 格式正確，移除可能導致解析失敗的內容
        prompt += f"""
{output_format}

⚠️ **強制選邊**：禁止 UNKNOWN。若留言模稜兩可，優先參考 <user_proactive_history>。"""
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
            
            # 🔥 v12.1：鎖定 Qwen2.5 系列作為生產標配，簡化代碼路徑
            cpu_count = multiprocessing.cpu_count()
            
            # 🔥 Qwen 系列產線級優化參數（邏輯推理 + 案例對照模式）
            # 🔥 v12.2：降低 num_predict 提升速度，簡單判斷任務不需要太多 tokens
            if hasattr(self, 'production_mode') and self.production_mode:
                num_predict = 200  # 生產模式：Thought + Label + Confidence，200 tokens 足夠
            else:
                num_predict = 300  # 調試模式：完整分析過程，300 tokens 足夠
            
            options = {
                "temperature": 0,  # 絕對穩定，嚴格遵守 Reasoning Gate
                "top_p": 0.9,
                "top_k": 10,  # 🔥 讓模型更快下決定
                "num_predict": num_predict,  # 🔥 v9.6：根據模式動態調整 Token 數量
                "num_ctx": 2048,  # 縮小上下文窗口，節省顯存運算
                "num_thread": min(cpu_count, 8),
            }
            
            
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

            # 🔥 v12.0：使用 Ollama 提供的精確時間統計，而非總時間
            # total_duration 是納秒，需要轉換為秒
            total_duration_ns = result.get("total_duration", 0)
            if total_duration_ns > 0:
                # 轉換為秒，並只計算實際生成時間（扣除載入時間）
                load_duration_ns = result.get("load_duration", 0)
                prompt_eval_duration_ns = result.get("prompt_eval_duration", 0)
                # 實際生成時間 = 總時間 - 載入時間 - prompt評估時間
                actual_generation_time_ns = total_duration_ns - load_duration_ns - prompt_eval_duration_ns
                response_time = actual_generation_time_ns / 1_000_000_000  # 納秒轉秒
            else:
                # 回退到舊的計算方式
                response_time = time.time() - start_time
            
            
            # 嘗試解析 JSON（簡化邏輯，因為所有模型都使用 format: json）
            try:
                import re
                
                # 移除可能的 markdown 代碼塊標記
                if response_text.startswith("```json"):
                    response_text = response_text.replace("```json", "").replace("```", "").strip()
                elif response_text.startswith("```"):
                    response_text = response_text.replace("```", "").strip()
                
                # 🔥 v7.6：改進 JSON 解析邏輯，處理不完整的 JSON 和截斷的字符串
                # 嘗試找到 JSON 部分（從第一個 { 開始，找到匹配的 }）
                if "{" in response_text and "}" in response_text:
                    json_start = response_text.find("{")
                    # 計算匹配的括號（考慮字符串內的字符）
                    brace_count = 0
                    json_end = json_start
                    in_string = False
                    escape_next = False
                    
                    for i in range(json_start, len(response_text)):
                        char = response_text[i]
                        
                        # 🔥 v7.6：處理轉義字符
                        if escape_next:
                            escape_next = False
                            continue
                        
                        if char == '\\':
                            escape_next = True
                            continue
                        
                        # 🔥 v7.6：處理字符串開始/結束
                        if char == '"' and not escape_next:
                            in_string = not in_string
                            continue
                        
                        # 🔥 v7.6：只在字符串外計算括號
                        if not in_string:
                            if char == '{':
                                brace_count += 1
                            elif char == '}':
                                brace_count -= 1
                                if brace_count == 0:
                                    json_end = i + 1
                                    break
                    
                    if json_end > json_start:
                        response_text = response_text[json_start:json_end]
                    else:
                        # 🔥 v7.6：如果找不到匹配的 }，嘗試修復截斷的字符串
                        json_start = response_text.rfind("{")
                        # 嘗試找到最後一個完整的 }
                        json_end = response_text.rfind("}") + 1
                        if json_end > json_start:
                            response_text = response_text[json_start:json_end]
                        else:
                            # 🔥 v7.6：如果仍然找不到，嘗試修復截斷的字符串
                            # 找到最後一個未閉合的字符串並補上引號和閉合括號
                            if '"' in response_text[json_start:]:
                                # 找到最後一個未閉合的字符串
                                last_unclosed_quote = None
                                in_string = False
                                for i in range(len(response_text) - 1, json_start - 1, -1):
                                    if response_text[i] == '"' and (i == 0 or response_text[i-1] != '\\'):
                                        if not in_string:
                                            last_unclosed_quote = i
                                            break
                                        in_string = False
                                    elif response_text[i] == '"':
                                        in_string = True
                                
                                if last_unclosed_quote:
                                    # 補上閉合引號和閉合括號
                                    response_text = response_text[:last_unclosed_quote+1] + '"' + '}'
                                else:
                                    # 如果找不到未閉合的字符串，直接補上閉合括號
                                    response_text = response_text + '}'
                            else:
                                # 如果沒有字符串，直接補上閉合括號
                                response_text = response_text + '}'
                
                # 🔥 v7.6：嘗試解析 JSON，如果失敗則嘗試修復
                try:
                    response_json = json.loads(response_text)
                except json.JSONDecodeError as parse_error:
                    # 🔥 v7.6：嘗試修復常見的 JSON 錯誤
                    import re
                    
                    # 🔥 v9.6：生產模式下跳過 Logic_Trace 修復邏輯（因為沒有 Logic_Trace）
                    if hasattr(self, 'production_mode') and self.production_mode:
                        # 生產模式：只修復基本的 JSON 錯誤（缺少閉合括號等）
                        try:
                            # 簡單修復：補上缺失的閉合括號
                            if response_text.count('{') > response_text.count('}'):
                                response_text = response_text + '}'
                            if response_text.count('[') > response_text.count(']'):
                                response_text = response_text + ']'
                            response_json = json.loads(response_text)
                        except json.JSONDecodeError:
                            raise parse_error
                    else:
                        # 調試模式：執行完整的 Logic_Trace 修復邏輯
                        # 1. 修復不完整的 Logic_Trace（如果只有一個字段且未閉合）
                        if '"Logic_Trace"' in response_text and '"Logic_Trace"' in response_text:
                        # 檢查 Logic_Trace 是否完整
                            logic_trace_start = response_text.find('"Logic_Trace"')
                        if logic_trace_start > 0:
                            # 找到 Logic_Trace 的開始位置
                            logic_trace_brace = response_text.find('{', logic_trace_start)
                            if logic_trace_brace > 0:
                                # 檢查是否有閉合的 }
                                remaining = response_text[logic_trace_brace:]
                                brace_count = 0
                                in_string = False
                                escape_next = False
                                found_closing = False
                                
                                for i, char in enumerate(remaining):
                                    if escape_next:
                                        escape_next = False
                                        continue
                                    if char == '\\':
                                        escape_next = True
                                        continue
                                    if char == '"' and not escape_next:
                                        in_string = not in_string
                                        continue
                                    if not in_string:
                                        if char == '{':
                                            brace_count += 1
                                        elif char == '}':
                                            brace_count -= 1
                                            if brace_count == 0:
                                                found_closing = True
                                                break
                                
                                # 如果 Logic_Trace 未閉合，補上缺失的字段和閉合括號
                                if not found_closing:
                                    # 檢查已有的字段
                                    logic_trace_content = response_text[logic_trace_brace:]
                                    missing_fields = []
                                    # 🔥 v8.0：新格式只有三個字段
                                    if '"Target"' not in logic_trace_content:
                                        missing_fields.append('"Target": ""')
                                    if '"Action"' not in logic_trace_content:
                                        missing_fields.append('"Action": ""')
                                    if '"RAG_Status"' not in logic_trace_content:
                                        missing_fields.append('"RAG_Status": ""')
                                    if '"Entity_Mapping"' not in logic_trace_content:
                                        missing_fields.append('"Entity_Mapping": ""')
                                    if '"Rule_Applied"' not in logic_trace_content:
                                        missing_fields.append('"Rule_Applied": ""')
                                    
                                    # 找到最後一個字段的位置
                                    last_field_end = logic_trace_content.rfind('"')
                                    if last_field_end > 0:
                                        # 補上缺失的字段
                                        if missing_fields:
                                            # 檢查是否需要添加逗號
                                            before_last = logic_trace_content[:last_field_end].rstrip()
                                            if not before_last.endswith(','):
                                                response_text = response_text[:logic_trace_brace + len(logic_trace_content)] + ', ' + ', '.join(missing_fields) + '}'
                                            else:
                                                response_text = response_text[:logic_trace_brace + len(logic_trace_content)] + ', '.join(missing_fields) + '}'
                                        else:
                                            # 只需要補上閉合括號
                                            response_text = response_text + '}'
                    
                    # 2. 修復字段之間缺少逗號的問題（特別是在 Logic_Trace 中）
                    # 修復模式：`"Field": "" "NextField":` -> `"Field": "", "NextField":`
                    if '"Logic_Trace"' in response_text:
                        logic_trace_start = response_text.find('"Logic_Trace"')
                        if logic_trace_start > 0:
                            logic_trace_brace = response_text.find('{', logic_trace_start)
                            if logic_trace_brace > 0:
                                logic_trace_end = response_text.find('}', logic_trace_brace)
                                if logic_trace_end > logic_trace_brace:
                                    logic_trace_section = response_text[logic_trace_brace:logic_trace_end+1]
                                    original_section = logic_trace_section
                                    
                                    # 修復缺少逗號的情況：`"Field": "" "NextField":` -> `"Field": "", "NextField":`
                                    # 匹配模式：`"FieldName": "" "NextFieldName":`
                                    fixed_section = re.sub(r'("([^"]+)":\s*"")\s+("([^"]+)":)', r'\1, \3', logic_trace_section)
                                    
                                    # 修復缺少逗號的情況：`"Field": "" "NextField"` -> `"Field": "", "NextField"`
                                    fixed_section = re.sub(r'("([^"]+)":\s*"")\s+("([^"]+)")', r'\1, \3', fixed_section)
                                    
                                    # 🔥 修復錯誤格式：`"Field": "value", ""` -> `"Field": "value",`
                                    # 移除字段值後面的空字符串（如果後面跟著另一個字段）
                                    fixed_section = re.sub(r'("([^"]+)":\s*"[^"]*"),\s*""\s*,', r'\1,', fixed_section)
                                    fixed_section = re.sub(r'("([^"]+)":\s*"[^"]*"),\s*""\s+("([^"]+)":)', r'\1, \3', fixed_section)
                                    
                                    # 🔥 修復錯誤格式：`"Field": "value", "" "NextField":` -> `"Field": "value", "NextField":`
                                    fixed_section = re.sub(r'("([^"]+)":\s*"[^"]*"),\s*""\s+("([^"]+)":)', r'\1, \3', fixed_section)
                                    
                                    if fixed_section != original_section:
                                        response_text = response_text[:logic_trace_brace] + fixed_section + response_text[logic_trace_end+1:]
                    
                    # 3. 修復截斷的字符串
                    # 找到所有未閉合的字符串（以 " 開始但沒有對應的 "）
                    pattern = r'"([^"]*?)(?=\s*[,}\]])'
                    matches = list(re.finditer(pattern, response_text))
                    for match in reversed(matches):
                        # 檢查這個字符串是否被閉合
                        after_match = response_text[match.end():].strip()
                        if after_match and not after_match.startswith(('"', ':', ',', '}')):
                            # 字符串未閉合，補上引號
                            response_text = response_text[:match.end()] + '"' + response_text[match.end():]
                            break
                    
                    # 4. 修復 Logic_Trace 不完整的情況（特別處理字段值為空字符串後直接跟著 } 的情況）
                    if '"Logic_Trace"' in response_text:
                        logic_trace_start = response_text.find('"Logic_Trace"')
                        if logic_trace_start > 0:
                            logic_trace_brace = response_text.find('{', logic_trace_start)
                            if logic_trace_brace > 0:
                                # 找到 Logic_Trace 的結束位置
                                logic_trace_end = response_text.find('}', logic_trace_brace)
                                if logic_trace_end > logic_trace_brace:
                                    logic_trace_content = response_text[logic_trace_brace+1:logic_trace_end]
                                    # 🔥 v8.5 RAG 2.0：檢查已有的字段（新格式有四個字段）
                                    existing_fields = set()
                                    for field_name in ["Slang", "Persona", "Action", "RAG_Source"]:
                                        if f'"{field_name}"' in logic_trace_content:
                                            existing_fields.add(field_name)
                                    
                                    # 補上缺失的字段
                                    missing_fields = []
                                    for field_name in ["Slang", "Persona", "Action", "RAG_Source"]:
                                        if field_name not in existing_fields:
                                            missing_fields.append(f'"{field_name}": ""')
                                    
                                    if missing_fields:
                                        # 在 Logic_Trace 結束前補上缺失的字段
                                        # 檢查最後一個字符是否是引號或逗號
                                        before_brace = logic_trace_content.rstrip()
                                        if before_brace and not before_brace.endswith(','):
                                            # 需要添加逗號
                                            response_text = response_text[:logic_trace_end] + ', ' + ', '.join(missing_fields) + response_text[logic_trace_end:]
                                        else:
                                            # 直接添加字段
                                            response_text = response_text[:logic_trace_end] + ', '.join(missing_fields) + response_text[logic_trace_end:]
                    
                    # 5. 修復 Logic_Trace 中所有字段之間缺少逗號的問題（更全面的修復）
                    if '"Logic_Trace"' in response_text:
                        # 🔥 修復錯誤格式：`"Field": "value", "" "NextField":` -> `"Field": "value", "NextField":`
                        response_text = re.sub(r'("([^"]+)":\s*"[^"]*"),\s*""\s+("([^"]+)":)', r'\1, \3', response_text)
                        # 🔥 修復錯誤格式：`"Field": "value", ""` -> `"Field": "value",`（如果後面跟著另一個字段）
                        response_text = re.sub(r'("([^"]+)":\s*"[^"]*"),\s*""\s*,', r'\1,', response_text)
                        # 使用正則表達式修復所有缺少逗號的情況
                        # 模式1: `"Field": "" "NextField":` -> `"Field": "", "NextField":`
                        response_text = re.sub(r'("([^"]+)":\s*"")\s+("([^"]+)":)', r'\1, \3', response_text)
                        # 模式2: `"Field": "" "NextField"` -> `"Field": "", "NextField"`
                        response_text = re.sub(r'("([^"]+)":\s*"")\s+("([^"]+)")', r'\1, \3', response_text)
                    
                    # 6. 修復 Logic_Trace 中的錯誤格式：`"Field": "value", "" "NextField":` -> `"Field": "value", "NextField":`
                    if '"Logic_Trace"' in response_text:
                        # 修復模式：`"Field": "value", "" "NextField":` -> `"Field": "value", "NextField":`
                        response_text = re.sub(r'("([^"]+)":\s*"[^"]*"),\s*""\s+("([^"]+)":)', r'\1, \3', response_text)
                        # 修復模式：`"Field": "value", ""` -> `"Field": "value",`（如果後面跟著另一個字段）
                        response_text = re.sub(r'("([^"]+)":\s*"[^"]*"),\s*""\s*,', r'\1,', response_text)
                        # 修復模式：`"Field": "value", ""}` -> `"Field": "value"}`（如果是最後一個字段）
                        response_text = re.sub(r'("([^"]+)":\s*"[^"]*"),\s*""\s*}', r'\1}', response_text)
                    
                    # 7. 再次嘗試解析
                    try:
                        response_json = json.loads(response_text)
                    except json.JSONDecodeError as second_error:
                        # 如果仍然失敗，嘗試更激進的修復：直接補全 Logic_Trace
                        if '"Logic_Trace"' in response_text:
                            # 找到 Logic_Trace 的位置
                            logic_trace_start = response_text.find('"Logic_Trace"')
                            if logic_trace_start > 0:
                                logic_trace_brace = response_text.find('{', logic_trace_start)
                                if logic_trace_brace > 0:
                                    # 找到 Logic_Trace 的結束位置（最後一個 }）
                                    logic_trace_end = response_text.rfind('}', logic_trace_brace)
                                    if logic_trace_end > logic_trace_brace:
                                        # 提取 Logic_Trace 內容
                                        logic_trace_content = response_text[logic_trace_brace+1:logic_trace_end]
                                        # 🔥 v8.5 RAG 2.0：檢查已有的字段（新格式有四個字段）
                                        existing_fields = set()
                                        for field_name in ["Slang", "Persona", "Action", "RAG_Source"]:
                                            if f'"{field_name}"' in logic_trace_content:
                                                existing_fields.add(field_name)
                                        
                                        # 補上缺失的字段
                                        missing_fields = []
                                        for field_name in ["Slang", "Persona", "Action", "RAG_Source"]:
                                            if field_name not in existing_fields:
                                                missing_fields.append(f'"{field_name}": ""')
                                        
                                        if missing_fields:
                                            # 在 Logic_Trace 結束前補上缺失的字段
                                            before_brace = logic_trace_content.rstrip()
                                            if before_brace and not before_brace.endswith(','):
                                                response_text = response_text[:logic_trace_end] + ', ' + ', '.join(missing_fields) + response_text[logic_trace_end:]
                                            else:
                                                response_text = response_text[:logic_trace_end] + ', '.join(missing_fields) + response_text[logic_trace_end:]
                                        
                                        # 確保 Logic_Trace 正確閉合
                                        if not response_text[logic_trace_end:logic_trace_end+1] == '}':
                                            # 如果 Logic_Trace 沒有正確閉合，補上 }
                                            response_text = response_text[:logic_trace_end] + '}' + response_text[logic_trace_end:]
                        
                        # 最後一次嘗試解析
                        try:
                            response_json = json.loads(response_text)
                        except json.JSONDecodeError:
                            # 🔥 v9.8：如果仍然失敗，嘗試從原始回應中提取 Label 和 Confidence（不需要 Logic_Trace）
                            import re
                            # 嘗試提取 Label
                            label_match = re.search(r'"Label":\s*"([^"]+)"', response_text)
                            # 嘗試提取 Confidence
                            confidence_match = re.search(r'"Confidence":\s*([0-9.]+)', response_text)
                            
                            if label_match:
                                # 成功提取 Label，創建簡化的 JSON（不需要 Logic_Trace）
                                response_json = {
                                    "Label": label_match.group(1).upper(),
                                    "Confidence": float(confidence_match.group(1)) if confidence_match else 0.5
                                }
                                logger.debug(f"✅ 從原始回應中提取 Label: {response_json['Label']}, Confidence: {response_json['Confidence']}")
                            else:
                                # 如果仍然失敗，記錄錯誤並使用預設值
                                raise parse_error
                
                # 🔥 v9.6：根據生產模式檢查必要欄位
                if hasattr(self, 'production_mode') and self.production_mode:
                    # 生產模式：只需要 Label 和 Confidence
                    if "Label" not in response_json:
                        response_json["Label"] = "UNKNOWN"
                    if "Confidence" not in response_json:
                        response_json["Confidence"] = 0.5  # 預設信心度
                else:
                    # 調試模式：檢查所有欄位（包含 Logic_Trace 和 Reasoning）
                    # 補全 Logic_Trace 的缺失字段（新格式只有三個字段）
                    if "Logic_Trace" in response_json:
                        logic_trace = response_json.get("Logic_Trace", {})
                        required_fields = ["Slang", "Persona", "Action", "RAG_Source"]
                        for field in required_fields:
                            if field not in logic_trace:
                                logic_trace[field] = ""

                    # 🔥 v9.8：修復 UNKNOWN 問題 - 確保 Label 有值
                    if not response_json.get("Label") or response_json["Label"] == "":
                        # 🔥 v8.5：嘗試從 Logic_Trace 推斷 Label
                        if "Logic_Trace" in response_json:
                            logic_trace = response_json.get("Logic_Trace", {})
                            action = logic_trace.get("Action", "")
                            # 簡單推斷：如果 Action 包含「攻擊」或「負面」
                            if "攻擊" in action or "負面" in action:
                                response_json["Label"] = "NEGATIVE"
                            else:
                                response_json["Label"] = "POSITIVE"  # 預設值
                        else:
                            response_json["Label"] = "UNKNOWN"

                    if response_json.get("Confidence") is None or response_json["Confidence"] == "":
                        response_json["Confidence"] = 0.5  # 預設中等信心度
                    
                    if "Reasoning" not in response_json:
                        response_json["Reasoning"] = response_json.get("Logic_Trace", {}).get("Action", "")[:10] if "Logic_Trace" in response_json else ""
                
                return response_json, response_time, True, None
            except json.JSONDecodeError as e:
                # 🔥 v9.8：JSON 解析失敗時，嘗試從原始回應中提取 Label 和 Confidence（不需要 Logic_Trace）
                import re
                logger.warning(f"JSON 解析失敗: {e}")
                logger.warning(f"原始回應長度: {len(response_text)} 字元")
                logger.warning(f"原始回應前 500 字元: {response_text[:500]}")
                
                # 嘗試從原始回應中提取 Label 和 Confidence
                label_match = re.search(r'"Label":\s*"([^"]+)"', response_text)
                confidence_match = re.search(r'"Confidence":\s*([0-9.]+)', response_text)
                
                if label_match:
                    # 成功提取 Label，創建簡化的 JSON（不需要 Logic_Trace 和 Reasoning）
                    response_json = {
                        "Label": label_match.group(1).upper(),
                        "Confidence": float(confidence_match.group(1)) if confidence_match else 0.5
                    }
                    logger.info(f"✅ 從原始回應中提取 Label: {response_json['Label']}, Confidence: {response_json['Confidence']}")
                    return response_json, response_time, True, None
                else:
                    # 無法提取 Label，返回錯誤
                    response_json = {
                        "Label": "UNKNOWN",
                        "Confidence": 0.0
                    }
                    return response_json, response_time, False, f"JSON 解析失敗且無法提取 Label: {e}"
        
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

    def call_gemini_model(self, model_name: str, prompt: str, timeout: int = 300) -> Tuple[Dict[str, Any], float, bool, Optional[str]]:
        """
        調用 Gemini 模型

        Args:
            model_name: Gemini 模型名稱（如 "gemini-1.5-pro"）
            prompt: 提示詞
            timeout: 超時時間（秒）

        Returns:
            (response_json, response_time, success, error_message)
        """
        start_time = time.time()

        try:
            # 創建 Gemini 模型實例
            model = genai.GenerativeModel(model_name)

            # 配置生成參數
            generation_config = genai.types.GenerationConfig(
                temperature=0,  # 絕對穩定
                top_p=0.9,
                top_k=10,
                max_output_tokens=2000,  # 限制輸出長度
            )

            # 調用模型
            response = model.generate_content(
                prompt,
                generation_config=generation_config,
                request_options={"timeout": timeout}
            )

            response_time = time.time() - start_time
            response_text = response.text.strip()

            # 移除可能的 markdown 代碼塊標記
            if response_text.startswith("```json"):
                response_text = response_text.replace("```json", "").replace("```", "").strip()
            elif response_text.startswith("```"):
                response_text = response_text.replace("```", "").strip()

            # 嘗試解析 JSON
            try:
                response_json = json.loads(response_text)
            except json.JSONDecodeError as parse_error:
                # 嘗試修復常見的 JSON 錯誤
                import re

                # 移除可能的 markdown 代碼塊標記
                response_text = re.sub(r'```\w*\n?', '', response_text)

                # 嘗試找到 JSON 部分
                if "{" in response_text and "}" in response_text:
                    json_start = response_text.find("{")
                    json_end = response_text.rfind("}") + 1
                    if json_end > json_start:
                        response_text = response_text[json_start:json_end]

                # 再次嘗試解析
                try:
                    response_json = json.loads(response_text)
                except json.JSONDecodeError:
                    # 如果仍然失敗，嘗試從原始回應中提取 Label 和 Confidence
                    label_match = re.search(r'"Label":\s*"([^"]+)"', response_text)
                    confidence_match = re.search(r'"Confidence":\s*([0-9.]+)', response_text)

                    if label_match:
                        response_json = {
                            "Label": label_match.group(1).upper(),
                            "Confidence": float(confidence_match.group(1)) if confidence_match else 0.5
                        }
                        logger.debug(f"✅ 從 Gemini 回應中提取 Label: {response_json['Label']}, Confidence: {response_json['Confidence']}")
                    else:
                        raise parse_error

            # 確保必要欄位存在
            if "Label" not in response_json:
                response_json["Label"] = "UNKNOWN"
            if "Confidence" not in response_json:
                response_json["Confidence"] = 0.5

            return response_json, response_time, True, None

        except Exception as e:
            response_time = time.time() - start_time
            logger.error(f"調用 Gemini 模型時發生錯誤: {e}")
            return {}, response_time, False, f"Gemini API 錯誤: {e}"
    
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
        
        # 🔥 v9.5：減少 log 輸出，改為 DEBUG 級別
        logger.debug(f"測試 {model_display_name} - 階段 {test_case.stage}: {test_case.stage_name}")
        
        # 🔥 v5：構建提示詞（使用三維度輸入：proactive_history, reply_history, current_message）
        prompt = self.build_prompt(
            proactive_history=test_case.proactive_history,
            reply_history=test_case.reply_history,
            current_message=test_case.current_message
        )
        
        # 🔥 保存 Prompt 供後續使用
        self.last_prompt = prompt
        
        # 🔥 獲取 RAG 查詢信息（如果啟用了 RAG）
        # 🔥 v9.5：確保 last_rag_query_info 始終初始化
        if not hasattr(self, 'last_rag_query_info'):
            self.last_rag_query_info = {}
        if self.use_rag or self.use_golden_rag:
            try:
                rag_text, rag_similarity, contrastive_examples = self.get_dynamic_few_shot(
                    context=test_case.reply_history,
                    current_message=test_case.current_message
                )
                self.last_rag_query_info = {
                    "rag_text": rag_text,
                    "max_similarity": rag_similarity,
                    "contrastive_examples": contrastive_examples,
                    "has_rag": bool(rag_text),
                    "use_rag": self.use_rag,
                    "use_golden_rag": self.use_golden_rag
                }
            except Exception as e:
                logger.warning(f"獲取 RAG 查詢信息失敗: {e}")
                self.last_rag_query_info = {
                    "error": str(e),
                    "has_rag": False
                }
        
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
        elif model_config["type"] == "gemini":
            response_json, response_time, success, error = self.call_gemini_model(model_name, prompt)
        else:
            # 不支援的模型類型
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

    def run_advanced_rag_comparison(self, output_dir: Optional[str] = None, test_dataset_csv: Optional[str] = None, golden_only: bool = False, real_time_output: bool = True, fast_mode: bool = False, use_gemini: bool = False) -> str:
        """
        執行進階 RAG 比對測試：比對不用 RAG vs RAG 300筆 vs RAG 500筆 vs RAG 1000筆 vs RAG 2000筆

        Args:
            output_dir: 輸出目錄
            test_dataset_csv: 測試集 CSV 檔案路徑（如果指定，則使用測試集；否則使用硬編碼 + training_data）
            golden_only: 是否只測試 Golden RAG（預設 False）
            real_time_output: 是否即時輸出結果（預設 False）

        Returns:
            總結檔案路徑
        """
        logger.info("="*80)
        if golden_only:
            logger.info("開始進階 RAG 比對測試（Golden RAG 專屬模式）")
            logger.info("比對配置：")
            logger.info("  🎯 只用 Golden RAG（黃金知識庫）")
        else:
            logger.info("開始進階 RAG 比對測試（v7.3：多種配置組合）")
            logger.info("比對配置：")
            logger.info("  1. 不用 RAG")
            logger.info("  2. RAG 300/500/1000/2000筆")
            logger.info("  3. 只用 Golden RAG（黃金知識庫）")
            logger.info("  4. RAG 300/500/1000/2000筆 + Golden RAG")
            if use_gemini:
                logger.info("🤖 啟用 Gemini 模型測試")

        if real_time_output:
            logger.info("  📊 即時輸出：每個配置測試完就輸出結果")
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
        if golden_only:
            logger.info(f"⏱️  預計測試時間: 約 {len(test_cases) * 5 / 32 * 60 / 60:.1f} 小時（Golden RAG 專屬模式）")
        else:
            logger.info(f"⏱️  預計測試時間: 約 {len(test_cases) * 5 / 32 * 60 / 60:.1f} - {len(test_cases) * 5 / 16 * 60 / 60:.1f} 小時（取決於並行度和模型回應時間）")

        # 🔥 根據參數決定測試配置
        if golden_only:
            # 只運行 Golden RAG
            test_configs = [
                {"name": "Golden_RAG", "use_rag": False, "use_golden_rag": True, "max_rag_items": None}
            ]
        else:
            # 運行所有配置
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
        Path(output_dir).mkdir(parents=True, exist_ok=True)

        # 執行 Golden RAG 測試配置
        for config in test_configs:
            logger.info(f"\n{'='*80}")
            logger.info(f"🎯 執行 Golden RAG 測試：{config['name']}")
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
                golden_rag_collection_name="political_stance_golden_knowledge",  # 🔥 v7.3：黃金知識庫 collection 名稱
                production_mode=True  # 🔥 v9.6：生產模式（移除 Logic_Trace 和 Reasoning，加速測試）
            )
            # 🔥 v9.5：確保 last_rag_query_info 已初始化
            if not hasattr(tester, 'last_rag_query_info'):
                tester.last_rag_query_info = {}
            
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
            rag_status = '啟用' if (config['use_rag'] or config.get('use_golden_rag', False)) else '關閉'
            logger.info(f"RAG 狀態: {rag_status}{rag_count_info}")
            
            # 🔥 v9.5：明確顯示兩個 RAG 的載入狀態
            if config.get("use_golden_rag", False) and hasattr(tester, 'golden_rag_collection') and tester.golden_rag_collection:
                try:
                    golden_count = len(tester.golden_rag_collection.get().get('ids', []))
                    logger.info(f"  ✅ Golden RAG 已載入: {golden_count} 筆")
                except:
                    logger.warning(f"  ⚠️ Golden RAG 載入失敗")
            if config["use_rag"] and hasattr(tester, 'rag_collection') and tester.rag_collection:
                logger.info(f"  ✅ 主 RAG 已載入: {tester.rag_total_count} 筆")
            
            # 🔥 優化：使用多執行緒並行處理測試案例（適度並行避免 Ollama 過載）
            results = []
            # 🔥 v12.2：降低並行度，Ollama 同時處理太多請求會變慢
            # 最多 8 個並行請求，避免服務器過載
            max_workers = min(8, len(test_cases))  # 最多 8 個並行，適應測試案例數量
            
            logger.info(f"🚀 使用 {max_workers} 個執行緒並行處理測試案例（測試案例數: {len(test_cases)}）")
            
            # 準備所有測試任務
            test_tasks = []
            for test_case in test_cases:
                for model_display_name, model_config in tester.models.items():
                    # 如果沒有指定使用 Gemini，則跳過 Gemini 模型
                    if not use_gemini and model_config.get("type") == "gemini":
                        continue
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
                        
                        # 🔥 v7.4：記錄 RAG 數量（主 RAG + Golden RAG）
                        rag_count = tester.rag_total_count if hasattr(tester, 'rag_total_count') else 0
                        golden_rag_count = 0
                        if config.get("use_golden_rag", False) and hasattr(tester, 'golden_rag_collection') and tester.golden_rag_collection:
                            try:
                                golden_rag_count = len(tester.golden_rag_collection.get().get('ids', []))
                            except:
                                pass
                        
                        results.append({
                            "config": config["name"],
                            "test_case": test_case,
                            "result": result,
                            "rag_count": rag_count,
                            "golden_rag_count": golden_rag_count
                        })
                        
                        if completed % 10 == 0:
                            logger.info(f"  進度: {completed}/{len(test_tasks)}")
                    except Exception as e:
                        logger.error(f"❌ 測試失敗 ({model_display_name} - {test_case.stage_name}): {e}")
            
            all_comparison_results.extend(results)

            # 🔥 即時輸出：每個配置測試完就生成結果
            if real_time_output:
                logger.info(f"\n📊 {config['name']} 測試完成 - 即時輸出結果：")

                # 統計當前配置的結果
                config_results = [r for r in results]
                config_stats = self._calculate_config_stats(config_results, test_cases)

                # 即時輸出統計信息
                self._print_config_stats(config['name'], config_stats)

                # 生成當前配置的詳細結果 CSV
                config_detailed_path = self._generate_config_detailed_csv(config_results, test_cases, output_dir, config['name'])
                logger.info(f"   📄 詳細結果 CSV: {config_detailed_path}")

        # 生成最終總結
        logger.info(f"\n{'='*80}")
        logger.info("🎉 所有 Golden RAG 測試完成！")
        logger.info(f"{'='*80}")

        # 生成最終總結檔案
        summary_path = self.generate_comparison_summary(all_comparison_results, test_cases, output_dir)

        # 🔥 生成詳細結果 CSV（包含所有測試集留言和每個 RAG 規模的判斷結果）
        detailed_path = self.generate_detailed_results_csv(all_comparison_results, test_cases, output_dir)

        # 🔥 v9.5：生成正確率圖表
        chart_path = self.generate_accuracy_chart(all_comparison_results, output_dir)

        logger.info(f"\n✅ Golden RAG 專屬測試完成！")
        logger.info(f"   📊 總結檔案: {summary_path}")
        logger.info(f"   📄 詳細結果: {detailed_path}")
        if chart_path:
            logger.info(f"   📈 正確率圖表: {chart_path}")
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
                # 🔥 v7.4：記錄主 RAG 和 Golden RAG 的數量
                rag_count = item.get("rag_count", 0)
                golden_rag_count = item.get("golden_rag_count", 0)
                total_rag_count = rag_count + golden_rag_count
                
                config_stats[config_name] = {
                    "total": 0,
                    "success": 0,
                    "label_correct": 0,
                    "total_confidence": 0.0,
                    "confidence_count": 0,
                    "avg_response_time": 0.0,
                    "response_time_count": 0,
                    "rag_count": rag_count,
                    "golden_rag_count": golden_rag_count,
                    "total_rag_count": total_rag_count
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
            
            # 🔥 v7.4：寫入標題行（包含主 RAG 和 Golden RAG 數量）
            writer.writerow([
                "測試配置",
                "主RAG數量",
                "Golden_RAG數量",
                "總RAG數量",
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
                golden_rag_count = stats.get("golden_rag_count", 0)
                total_rag_count = stats.get("total_rag_count", 0)
                
                writer.writerow([
                    config_name,
                    rag_count,
                    golden_rag_count,
                    total_rag_count,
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
            golden_rag_count = stats.get("golden_rag_count", 0)
            total_rag_count = stats.get("total_rag_count", 0)
            logger.info(f"\n{config_name}:")
            if rag_count > 0:
                logger.info(f"  主 RAG 數量: {rag_count} 筆")
            if golden_rag_count > 0:
                logger.info(f"  Golden RAG 數量: {golden_rag_count} 筆")
            logger.info(f"  總 RAG 數量: {total_rag_count} 筆")
            logger.info(f"  總測試數: {stats['total']}")
            logger.info(f"  成功回應率: {stats['success']/stats['total']*100:.1f}%")
            logger.info(f"  標籤正確率: {stats['label_correct']/stats['total']*100:.1f}%")
            if stats['avg_confidence'] is not None:
                logger.info(f"  平均信心度: {stats['avg_confidence']:.3f}")
            logger.info(f"  平均回應時間: {stats['avg_response_time']:.2f} 秒")
        
        return str(summary_path)
    
    def generate_accuracy_chart(self, all_results: List[Dict], output_dir: str) -> Optional[str]:
        """
        🔥 v9.5：生成正確率圖表（橫軸：RAG 筆數，縱軸：正確率）
        
        Args:
            all_results: 所有測試結果
            output_dir: 輸出目錄
        
        Returns:
            圖表檔案路徑（如果成功），否則返回 None
        """
        if not MATPLOTLIB_AVAILABLE:
            logger.warning("⚠️ matplotlib 未安裝，跳過圖表生成")
            return None
        
        try:
            # 統計每個配置的正確率
            config_stats = {}
            for item in all_results:
                config_name = item["config"]
                result = item["result"]
                test_case = item["test_case"]
                
                if config_name not in config_stats:
                    rag_count = item.get("rag_count", 0)
                    golden_rag_count = item.get("golden_rag_count", 0)
                    total_rag_count = rag_count + golden_rag_count
                    
                    config_stats[config_name] = {
                        "total_rag_count": total_rag_count,
                        "total": 0,
                        "correct": 0
                    }
                
                stats = config_stats[config_name]
                stats["total"] += 1
                
                if result.success:
                    predicted_label = result.response_json.get("Label", "UNKNOWN")
                    if predicted_label == test_case.expected_label:
                        stats["correct"] += 1
            
            # 準備繪圖數據
            config_names = []
            rag_counts = []
            accuracies = []
            
            # 按照 RAG 筆數排序
            sorted_configs = sorted(config_stats.items(), key=lambda x: x[1]["total_rag_count"])
            
            for config_name, stats in sorted_configs:
                accuracy = (stats["correct"] / stats["total"] * 100) if stats["total"] > 0 else 0
                config_names.append(config_name)
                rag_counts.append(stats["total_rag_count"])
                accuracies.append(accuracy)
            
            # 繪圖
            plt.figure(figsize=(12, 6))
            plt.plot(rag_counts, accuracies, marker='o', linewidth=2, markersize=8, color='#2E86AB')
            
            # 添加數據標籤
            for i, (rag_count, accuracy, config_name) in enumerate(zip(rag_counts, accuracies, config_names)):
                plt.annotate(f'{accuracy:.1f}%', (rag_count, accuracy), 
                           textcoords="offset points", xytext=(0,10), ha='center', fontsize=9)
                # 在 x 軸下方顯示配置名稱
                plt.annotate(config_name, (rag_count, 0), 
                           textcoords="offset points", xytext=(0,-25), ha='center', 
                           fontsize=8, rotation=45, rotation_mode='anchor')
            
            # 添加目標線（90%）
            plt.axhline(y=90, color='r', linestyle='--', linewidth=1.5, label='目標：90%', alpha=0.7)
            
            # 設置標題和標籤
            plt.title('RAG 筆數 vs 正確率', fontsize=16, fontweight='bold', pad=20)
            plt.xlabel('RAG 筆數（主 RAG + Golden RAG）', fontsize=12)
            plt.ylabel('正確率 (%)', fontsize=12)
            plt.grid(True, alpha=0.3, linestyle='--')
            plt.legend(fontsize=10)
            
            # 設置 y 軸範圍（0-100%）
            plt.ylim(0, 100)
            
            # 調整佈局
            plt.tight_layout()
            
            # 保存圖表
            Path(output_dir).mkdir(parents=True, exist_ok=True)
            timestamp = time.strftime("%Y%m%d_%H%M%S")
            chart_path = Path(output_dir) / f"rag_accuracy_chart_{timestamp}.png"
            plt.savefig(chart_path, dpi=300, bbox_inches='tight')
            plt.close()
            
            logger.info(f"✅ 正確率圖表已生成: {chart_path}")
            return str(chart_path)
            
        except Exception as e:
            logger.error(f"❌ 生成圖表失敗: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return None
    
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

    def _calculate_config_stats(self, config_results: List[Dict], test_cases: List[TestCase]) -> Dict:
        """
        計算單個配置的統計信息

        Args:
            config_results: 配置的測試結果
            test_cases: 測試案例列表

        Returns:
            統計信息字典
        """
        stats = {
            "total": len(config_results),
            "success": 0,
            "label_correct": 0,
            "total_confidence": 0.0,
            "confidence_count": 0,
            "total_time": 0.0,
            "rag_count": 0,
            "golden_rag_count": 0
        }

        for item in config_results:
            result = item["result"]
            test_case = item["test_case"]

            # RAG 數量統計
            stats["rag_count"] = max(stats["rag_count"], item.get("rag_count", 0))
            stats["golden_rag_count"] = max(stats["golden_rag_count"], item.get("golden_rag_count", 0))

            if result.success:
                stats["success"] += 1
                predicted_label = result.response_json.get("Label", "UNKNOWN")
                confidence = result.response_json.get("Confidence", None)

                if predicted_label == test_case.expected_label:
                    stats["label_correct"] += 1

                if confidence is not None:
                    stats["total_confidence"] += confidence
                    stats["confidence_count"] += 1

                stats["total_time"] += result.response_time

        # 計算平均值
        if stats["confidence_count"] > 0:
            stats["avg_confidence"] = stats["total_confidence"] / stats["confidence_count"]
        else:
            stats["avg_confidence"] = None

        if stats["success"] > 0:
            stats["avg_time"] = stats["total_time"] / stats["success"]
        else:
            stats["avg_time"] = 0.0

        return stats

    def _print_config_stats(self, config_name: str, stats: Dict):
        """
        打印配置統計信息

        Args:
            config_name: 配置名稱
            stats: 統計信息
        """
        logger.info(f"📈 {config_name} 統計結果：")
        logger.info(f"   總測試數: {stats['total']}")
        logger.info(f"   成功回應: {stats['success']} ({stats['success']/stats['total']*100:.1f}%)")
        logger.info(f"   標籤正確: {stats['label_correct']} ({stats['label_correct']/stats['total']*100:.1f}%)")
        if stats.get('avg_confidence') is not None:
            logger.info(f"   平均信心度: {stats['avg_confidence']:.3f}")
        logger.info(f"   平均回應時間: {stats['avg_time']:.2f} 秒")
        if stats['rag_count'] > 0:
            logger.info(f"   主 RAG 數量: {stats['rag_count']} 筆")
        if stats['golden_rag_count'] > 0:
            logger.info(f"   Golden RAG 數量: {stats['golden_rag_count']} 筆")

    def _generate_config_detailed_csv(self, config_results: List[Dict], test_cases: List[TestCase], output_dir: str, config_name: str) -> str:
        """
        生成單個配置的詳細結果 CSV

        Args:
            config_results: 配置的測試結果
            test_cases: 測試案例列表
            output_dir: 輸出目錄
            config_name: 配置名稱

        Returns:
            詳細結果 CSV 檔案路徑
        """
        timestamp = time.strftime("%Y%m%d_%H%M%S")
        safe_config_name = config_name.replace("/", "_").replace("\\", "_")
        detailed_path = Path(output_dir) / f"config_{safe_config_name}_detailed_{timestamp}.csv"

        with open(detailed_path, 'w', newline='', encoding='utf-8-sig') as f:
            writer = csv.writer(f)

            # 寫入標題行
            writer.writerow([
                "用戶名稱", "留言內容", "上下文", "原始標籤",
                "判斷標籤", "信心度", "回應時間", "是否正確"
            ])

            # 寫入數據行
            for item in config_results:
                result = item["result"]
                test_case = item["test_case"]

                # 提取用戶名稱
                user_name = getattr(test_case, 'user_name', "")
                if not user_name and "test_dataset" in test_case.stage_name:
                    parts = test_case.stage_name.split("_")
                    if len(parts) > 2:
                        user_name = parts[2] if parts[2] else ""

                # 提取結果
                if result.success:
                    predicted_label = result.response_json.get("Label", "UNKNOWN")
                    confidence = result.response_json.get("Confidence", None)
                    confidence_str = f"{confidence:.3f}" if confidence is not None else ""
                    is_correct = "是" if predicted_label == test_case.expected_label else "否"
                else:
                    predicted_label = "ERROR"
                    confidence_str = ""
                    is_correct = "否"

                response_time_str = f"{result.response_time:.2f}" if result.response_time else ""

                writer.writerow([
                    user_name,
                    test_case.current_message[:500] if test_case.current_message else "",
                    test_case.reply_history[:500] if test_case.reply_history else "",
                    test_case.expected_label,
                    predicted_label,
                    confidence_str,
                    response_time_str,
                    is_correct
                ])

        return str(detailed_path)

def main():
    """主函數（固定參數，執行進階 RAG 比對測試）"""
    import sys

    # 🔥 檢查命令列參數
    golden_only = "--golden-only" in sys.argv or "-golden-only" in sys.argv or "-g" in sys.argv
    real_time_output = "--real-time" in sys.argv or "-rt" in sys.argv
    fast_mode = "--fast-mode" in sys.argv or "-fm" in sys.argv
    use_gemini = "--gemini" in sys.argv or "-gemini" in sys.argv or "-gem" in sys.argv

    # 🔥 檢查是否指定了測試集 CSV
    test_dataset_csv = None
    if "--test-dataset" in sys.argv:
        idx = sys.argv.index("--test-dataset")
        if idx + 1 < len(sys.argv):
            test_dataset_csv = sys.argv[idx + 1]
    else:
        # 🔥 v9.7：預設使用指定的測試集 CSV（sentiment_rerun_test_20260101_142056.csv）
        test_data_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "test_data"
        if test_data_dir.exists():
            # 優先使用指定的測試集
            specified_csv = test_data_dir / "sentiment_rerun_test_20260101_142056.csv"
            if specified_csv.exists():
                test_dataset_csv = "sentiment_rerun_test_20260101_142056.csv"
                logger.info(f"📁 使用指定的測試集: {test_dataset_csv}")
            else:
                # 如果指定的文件不存在，則使用最新的測試集 CSV
                test_csv_files = list(test_data_dir.glob("sentiment_rerun_test_*.csv"))
                if test_csv_files:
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
        show_prompt=False,
        production_mode=True  # 🔥 v9.6：生產模式（移除 Logic_Trace 和 Reasoning，加速測試）
    )

    # 執行進階 RAG 比對測試
    summary_path = tester.run_advanced_rag_comparison(
        output_dir=default_output_dir,
        test_dataset_csv=test_dataset_csv,
        golden_only=golden_only,
        real_time_output=real_time_output,
        fast_mode=fast_mode,
        use_gemini=use_gemini
    )

    if golden_only:
        logger.info(f"\n✅ Golden RAG 專屬測試完成！")
        logger.info(f"   📊 總結檔案已保存至: {summary_path}")
        logger.info(f"\n💡 Golden RAG 專屬測試特點：")
        logger.info(f"   - 僅測試 Golden RAG（黃金知識庫）")
        if real_time_output:
            logger.info(f"   - 每個測試配置跑完就即時輸出結果")
        logger.info(f"   - 包含統計信息和詳細結果 CSV")
    else:
        logger.info(f"\n✅ 進階 RAG 比對測試完成！")
        logger.info(f"   📊 總結檔案已保存至: {summary_path}")
        logger.info(f"\n💡 測試包含多種配置比較：")
        logger.info(f"   - 不用RAG vs RAG_300筆 vs RAG_500筆 vs RAG_1000筆 vs RAG_2000筆")
        logger.info(f"   - 比較項目：準確率、信心度、回應時間")
        if real_time_output:
            logger.info(f"   - 即時輸出：每個配置測試完就輸出結果")
        if use_gemini:
            logger.info(f"   - 包含 Gemini 模型測試")


if __name__ == "__main__":
    main()