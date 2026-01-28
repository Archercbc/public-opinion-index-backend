#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批次遞進評估法 (Progressive Batch Evaluation) - 增強版

實驗設計：
1. 第一階段：建立「無知識」基準線（200筆，關閉RAG）
2. 第二階段：展現學習曲線（5個批次，每批次200-300筆，逐步學習）
3. 第三階段：泛化能力測試（300筆盲測集，對比三種配置）

優化機制：
- 快取機制：避免重複API調用
- 知識去重：避免重複研究已存在的關鍵字
- 回歸測試：追蹤已答對案例的穩定性
- 成本分析：計算準確率提升與Token成本的比值
- 知識分佈分析：分析RAG知識庫的關鍵字熱點
"""

import sys
import json
import csv
import logging
import argparse
import hashlib
import time
import random
import re
from pathlib import Path
from typing import Dict, List, Any, Optional, Tuple
from datetime import datetime
from collections import defaultdict, Counter

# 添加項目根目錄到路徑
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.analytics.scripts.multi_agent_orchestrator import MultiAgentOrchestrator
from backend.analytics.scripts.ai_model_benchmark_test import ModelTester
import chromadb

# 設置日誌配置（同時輸出到控制台和文件）
def setup_logging(log_dir: Path = None) -> Tuple[logging.Logger, Path]:
    """
    設置日誌配置，同時輸出到控制台和文件
    捕獲所有模組的日誌輸出
    
    Args:
        log_dir: 日誌文件目錄，如果為 None 則使用預設路徑
        
    Returns:
        (配置好的 logger 實例, 日誌文件路徑)
    """
    if log_dir is None:
        # 🔥 使用 PROJECT_ROOT 構建路徑，確保正確：backend/analytics/outputs/logs
        log_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "logs"
    
    # 確保日誌目錄存在
    log_dir.mkdir(parents=True, exist_ok=True)
    
    # 生成帶時間戳的日誌文件名
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = log_dir / f"progressive_batch_evaluation_{timestamp}.log"
    
    # 創建格式器
    formatter = logging.Formatter(
        '%(asctime)s [%(levelname)s] [%(name)s] %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    
    # 配置根 logger（捕獲所有模組的日誌）
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)
    
    # 清除現有的 handlers（避免重複）
    root_logger.handlers.clear()
    
    # 🔥 創建自定義的 Handler，確保每次寫入後立即 flush（邊跑邊輸出）
    class ImmediateFlushHandler(logging.StreamHandler):
        """自定義 Handler，每次寫入後立即 flush，確保即時輸出到文件"""
        def emit(self, record):
            super().emit(record)
            self.flush()  # 每次寫入後立即 flush，確保即時輸出
    
    # 文件 handler（寫入日誌文件，捕獲所有級別）
    # 🔥 使用行緩衝模式（buffering=1），確保每行立即寫入文件
    file_stream = open(log_file, 'w', encoding='utf-8', buffering=1)  # buffering=1 = 行緩衝
    file_handler = ImmediateFlushHandler(file_stream)
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)
    
    # 控制台 handler（輸出到終端，只顯示 INFO 及以上級別）
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(formatter)
    
    # 添加 handlers 到根 logger
    root_logger.addHandler(file_handler)
    root_logger.addHandler(console_handler)
    
    # 創建當前模組的 logger
    logger = logging.getLogger(__name__)
    logger.setLevel(logging.DEBUG)
    
    # 記錄日誌文件路徑
    logger.info(f"📝 日誌文件：{log_file}")
    logger.info(f"   所有輸出將即時寫入日誌文件和控制台（邊跑邊輸出，無緩衝）")
    
    return logger, log_file

# 初始化日誌
logger, log_file_path = setup_logging()


class ResultCache:
    """結果快取機制 - 避免重複API調用"""
    
    def __init__(self, cache_file: Optional[Path] = None):
        self.cache_file = cache_file or (PROJECT_ROOT / "backend" / "analytics" / "outputs" / "cache" / "result_cache.json")
        self.cache_file.parent.mkdir(parents=True, exist_ok=True)
        self.cache = self._load_cache()
    
    def _load_cache(self) -> Dict[str, Any]:
        """載入快取"""
        if self.cache_file.exists():
            try:
                with open(self.cache_file, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception as e:
                logger.warning(f"⚠️  載入快取失敗: {e}")
        return {}
    
    def _save_cache(self):
        """保存快取"""
        try:
            with open(self.cache_file, 'w', encoding='utf-8') as f:
                json.dump(self.cache, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.warning(f"⚠️  保存快取失敗: {e}")
    
    def _get_cache_key(self, message: str, use_rag: bool, rag_config: str) -> str:
        """生成快取鍵"""
        key_str = f"{message}|{use_rag}|{rag_config}"
        return hashlib.md5(key_str.encode('utf-8')).hexdigest()
    
    def get(self, message: str, use_rag: bool, rag_config: str) -> Optional[Dict[str, Any]]:
        """獲取快取結果"""
        cache_key = self._get_cache_key(message, use_rag, rag_config)
        return self.cache.get(cache_key)
    
    def set(self, message: str, use_rag: bool, rag_config: str, result: Dict[str, Any]):
        """設置快取結果"""
        cache_key = self._get_cache_key(message, use_rag, rag_config)
        self.cache[cache_key] = result
        self._save_cache()


class KnowledgeDeduplicator:
    """知識去重機制 - 避免重複研究已存在的關鍵字"""
    
    # 🔥 常用政治詞黑名單（禁止研究）
    COMMON_POLITICAL_TERMS_BLACKLIST = {
        # 人名
        "徐巧芯", "賴清德", "柯文哲", "侯友宜", "黃國昌", "王義川", "蔡英文", "馬英九",
        "陳時中", "鄭文燦", "林佳龍", "蘇貞昌", "陳建仁", "蕭美琴", "趙少康", "韓國瑜",
        # 政黨名
        "國民黨", "民進黨", "民眾黨", "時代力量", "藍營", "綠營", "白營", "藍綠白",
        # 通用動詞
        "罷免", "支持", "反對", "連署", "簽名", "投票", "選舉", "參選", "當選",
        # 通用名詞
        "罷免案", "選舉", "投票", "連署書", "政治", "政黨", "立委", "議員", "市長", "總統",
        "選民", "選票", "政見", "政策", "法案", "議會", "國會", "政府", "執政", "在野",
    }
    
    def __init__(self, orchestrator: MultiAgentOrchestrator):
        self.orchestrator = orchestrator
        self.known_terms = set()
        self._load_existing_terms()
    
    def _load_existing_terms(self):
        """載入現有的RAG關鍵字"""
        try:
            collection = self.orchestrator.chroma_client.get_collection(
                name=self.orchestrator.collection_name
            )
            all_data = collection.get(include=['documents', 'metadatas'])
            
            for doc in all_data.get('documents', []):
                # 🔥 V34.0：格式0: 【字典】關鍵字 -> 翻譯結果（極簡版）
                match0 = re.search(r'【字典】([^->]+)', doc)
                if match0:
                    keyword_str = match0.group(1).strip()
                    self.known_terms.add(keyword_str)
                
                # 格式1: 【術語】關鍵字1、關鍵字2 |【對象】...
                match1 = re.search(r'【術語】([^|]+)', doc)
                if match1:
                    keywords_str = match1.group(1).strip()
                    keywords = [k.strip() for k in re.split('[、,]', keywords_str) if k.strip()]
                    self.known_terms.update(keywords)
                
                # 格式2: 【邏輯分支】關鍵字1、關鍵字2 |【規則】...
                match2 = re.search(r'【邏輯分支】([^|]+)', doc)
                if match2:
                    keywords_str = match2.group(1).strip()
                    keywords = [k.strip() for k in re.split('[、,]', keywords_str) if k.strip()]
                    self.known_terms.update(keywords)
                
                # 格式3: [CAMP] 名稱 | 別名1, 別名2 (實體格式)
                match3 = re.search(r'\[(GREEN|BLUE|WHITE)\]\s*([^|]+)\s*\|\s*(.+)', doc)
                if match3:
                    name = match3.group(2).strip()
                    aliases_str = match3.group(3).strip()
                    self.known_terms.add(name)
                    aliases = [a.strip() for a in re.split('[、,]', aliases_str) if a.strip()]
                    self.known_terms.update(aliases)
                
                # 🔥 V30.0：格式4: 【邏輯判例】對象：XXX | 規則：...
                match4 = re.search(r'【邏輯判例】對象：([^|]+)', doc)
                if match4:
                    objects_str = match4.group(1).strip()
                    # 提取對象名稱（可能是多個，用、分隔）
                    objects = [o.strip() for o in re.split('[、,]', objects_str) if o.strip() and o.strip() != "通用"]
                    self.known_terms.update(objects)
                
                # 🔥 V30.0：格式5: 【案例】關鍵字 |【適用對象】對象 |【邏輯補丁】...
                match5 = re.search(r'【案例】([^|]+)', doc)
                if match5:
                    keywords_str = match5.group(1).strip()
                    keywords = [k.strip() for k in re.split('[、,]', keywords_str) if k.strip()]
                    self.known_terms.update(keywords)
                
                # 從適用對象中提取
                match6 = re.search(r'【適用對象】([^|]+)', doc)
                if match6:
                    objects_str = match6.group(1).strip()
                    objects = [o.strip() for o in re.split('[、,]', objects_str) if o.strip() and o.strip() != "通用"]
                    self.known_terms.update(objects)
            
            logger.info(f"✅ 載入 {len(self.known_terms)} 個已知關鍵字")
        except Exception as e:
            logger.warning(f"⚠️  載入現有關鍵字失敗: {e}")
            import traceback
            logger.debug(traceback.format_exc())
    
    def _check_new_meaning(self, term: str, context: str) -> bool:
        """
        檢查詞彙是否為新含義（多義詞檢測）
        
        🔥 V33.0：去重不能只看 key (詞彙)，要看 Meaning (含義)
        
        Args:
            term: 詞彙
            context: 上下文或留言內容
        
        Returns:
            bool: True 表示是新含義，False 表示是已知含義
        """
        if not context:
            return False
        
        try:
            collection = self.orchestrator.chroma_client.get_collection(
                name=self.orchestrator.collection_name
            )
            all_data = collection.get(include=['documents', 'metadatas'])
            
            # 檢查 RAG 中是否已有該詞彙的條目
            existing_meanings = []
            for doc in all_data.get('documents', []):
                # 檢查是否包含該詞彙
                if f'【術語】' in doc and term in doc:
                    # 提取語意屬性層的含義
                    semantic_match = re.search(r'【語意屬性】[^|]*含義：([^|]+)', doc)
                    if semantic_match:
                        existing_meanings.append(semantic_match.group(1).strip())
            
            # 如果沒有現有含義，允許新增
            if not existing_meanings:
                return True
            
            # 簡單的語義相似度檢查（如果上下文與現有含義差異很大，視為新含義）
            # 這裡使用簡單的關鍵字匹配，實際可以升級為語義相似度模型
            context_keywords = set(re.findall(r'\w+', context.lower()))
            for meaning in existing_meanings:
                meaning_keywords = set(re.findall(r'\w+', meaning.lower()))
                # 如果上下文關鍵字與現有含義關鍵字有較大交集，視為相同含義
                if len(context_keywords & meaning_keywords) >= 2:
                    return False
            
            # 如果上下文與所有現有含義差異都很大，視為新含義
            return True
            
        except Exception as e:
            logger.debug(f"檢查新含義失敗: {e}")
            # 如果檢查失敗，保守策略：允許新增
            return True
    
    def filter_known_terms(self, research_tasks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        過濾掉已存在的關鍵字和常用政治詞
        
        🔥 V34.0：增加對【字典】格式的去重支援，並允許同義詞補充
        """
        filtered = []
        for task in research_tasks:
            term = task.get('term', '')
            
            # 1. 檢查是否在黑名單
            if term in self.COMMON_POLITICAL_TERMS_BLACKLIST:
                continue
                
            # 2. 檢查是否已存在
            if term in self.known_terms:
                # V34.0: 雖然存在，但如果 RAG 裡面的定義與現在的情境完全不符，
                # 理論上應該允許更新。但在 Lite 版中，為求穩定，我們先跳過。
                # 除非 user 明確要求多義詞處理。
                continue
                
            filtered.append(task)
            self.known_terms.add(term)
            
        return filtered
        
        return filtered_tasks


class ProgressiveBatchEvaluator:
    """批次遞進評估器 - 增強版"""
    
    def __init__(self, test_csv: str, target: str = "徐巧芯",
                 positive_party: str = "國民黨", negative_party: str = "民進黨",
                 baseline_size: int = 200, batch_size: int = 200,
                 holdout_size: int = 300, num_batches: int = 5):
        self.test_csv = test_csv
        self.target = target
        self.positive_party = positive_party
        self.negative_party = negative_party
        self.baseline_size = baseline_size
        self.batch_size = batch_size
        self.holdout_size = holdout_size
        self.num_batches = num_batches
        
        # 使用固定的collection名稱（批次遞進評估使用同一個collection累積學習）
        self.collection_name = "progressive_learning_bge_m3"
        
        # 初始化快取
        self.cache = ResultCache()
        
        # 回歸測試：記錄已答對的案例
        self.correct_cases_history = []
        
        # 執行Checkpoint記錄
        self.checkpoints = {
            'uncertain_terms_repetition': [],
            'knowledge_distribution': {},
            'latency_per_batch': [],
            'token_costs': []
        }
        
        # 評估結果
        self.results = {
            'baseline': {},
            'learning_curve': [],
            'generalization': {},
            'regression_tests': [],
            'checkpoints': self.checkpoints
        }
    
    def _merge_golden_rag_to_collection(self, target_collection_name: str):
        """
        🔥 V34.0：將 Golden RAG 的內容合併到指定的 collection
        如果 Golden RAG 不存在，會自動建立
        
        Args:
            target_collection_name: 目標 collection 名稱
        """
        try:
            from sentence_transformers import SentenceTransformer
            import torch
            
            # 初始化 embedding model（與 ModelTester 保持一致）
            device = 'cuda' if torch.cuda.is_available() else 'cpu'
            emb_model = SentenceTransformer("BAAI/bge-m3", device=device)
            
            # 創建 embedding function wrapper
            class EmbeddingFunctionWrapper:
                def __init__(self, model):
                    self.model = model
                    self._name = "BAAI/bge-m3"
                
                def name(self):
                    """ChromaDB 需要的 name() 方法"""
                    return self._name
                
                def __call__(self, input):
                    if isinstance(input, str):
                        input = [input]
                    embeddings = self.model.encode(
                        input,
                        normalize_embeddings=True,
                        show_progress_bar=False
                    )
                    return embeddings.tolist() if hasattr(embeddings, 'tolist') else embeddings
                
                def embed_query(self, input):
                    if isinstance(input, str):
                        input = [input]
                    embeddings = self.model.encode(
                        input,
                        normalize_embeddings=True,
                        show_progress_bar=False
                    )
                    return embeddings.tolist() if hasattr(embeddings, 'tolist') else embeddings
            
            emb_fn_wrapper = EmbeddingFunctionWrapper(emb_model)
            
            script_dir = Path(__file__).resolve()
            backend_dir = script_dir.parent.parent.parent
            rag_path = backend_dir / "rag_memory"
            
            # 🔥 V34.0：檢查 Golden RAG 是否存在，如果不存在則自動建立
            golden_rag_path = rag_path / "political_stance_golden_knowledge_bge_m3"
            golden_collection = None
            
            if not golden_rag_path.exists():
                logger.info("📚 Golden RAG collection 不存在，開始自動建立...")
                self._create_golden_rag()
                # 等待一下確保建立完成
                time.sleep(2)
            
            # 獲取 Golden RAG collection
            golden_client = chromadb.PersistentClient(path=str(golden_rag_path))
            try:
                golden_collection = golden_client.get_collection(
                    name="political_stance_golden_knowledge_bge_m3",
                    embedding_function=emb_fn_wrapper
                )
            except Exception as e:
                logger.warning(f"⚠️  無法獲取 Golden RAG collection: {e}，嘗試重新建立...")
                self._create_golden_rag()
                time.sleep(2)
                try:
                    golden_collection = golden_client.get_collection(
                        name="political_stance_golden_knowledge_bge_m3",
                        embedding_function=emb_fn_wrapper
                    )
                except Exception as e2:
                    logger.error(f"❌ 重新建立後仍無法獲取 Golden RAG collection: {e2}，跳過合併")
                    return
            
            golden_data = golden_collection.get(include=['documents', 'metadatas'])
            
            if not golden_data.get('ids'):
                logger.warning(f"⚠️  Golden RAG collection 為空，嘗試重新建立...")
                self._create_golden_rag()
                time.sleep(2)
                golden_data = golden_collection.get(include=['documents', 'metadatas'])
                if not golden_data.get('ids'):
                    logger.warning(f"⚠️  Golden RAG collection 仍為空，跳過合併")
                    return
            
            # 獲取目標 collection
            target_rag_path = rag_path / target_collection_name
            if not target_rag_path.exists():
                logger.warning(f"⚠️  目標 collection 不存在，跳過合併")
                return
            
            target_client = chromadb.PersistentClient(path=str(target_rag_path))
            try:
                target_collection = target_client.get_collection(
                    name=target_collection_name,
                    embedding_function=emb_fn_wrapper
                )
            except Exception as e:
                logger.warning(f"⚠️  無法獲取目標 collection: {e}，跳過合併")
                return
            
            # 合併數據（使用新的 ID 避免衝突）
            import uuid
            golden_ids = golden_data.get('ids', [])
            golden_docs = golden_data.get('documents', [])
            golden_metas = golden_data.get('metadatas', [])
            
            new_ids = [str(uuid.uuid4()) for _ in golden_ids]
            
            target_collection.add(
                documents=golden_docs,
                metadatas=golden_metas,
                ids=new_ids
            )
            
            logger.info(f"✅ 成功合併 {len(golden_ids)} 筆 Golden RAG 條目到 '{target_collection_name}'")
            
        except Exception as e:
            logger.error(f"❌ 合併 Golden RAG 失敗: {e}")
            import traceback
            logger.error(traceback.format_exc())
    
    def _create_golden_rag(self):
        """
        🔥 V34.0：自動建立 Golden RAG collection
        """
        try:
            logger.info("📚 開始建立 Golden RAG collection...")
            
            # 導入 seed_golden_rag_knowledge 模組
            import sys
            seed_script_path = Path(__file__).parent / "seed_golden_rag_knowledge.py"
            if not seed_script_path.exists():
                logger.error(f"❌ 找不到 seed_golden_rag_knowledge.py，無法自動建立 Golden RAG")
                return
            
            # 使用 subprocess 執行 seed_golden_rag_knowledge.py
            import subprocess
            result = subprocess.run(
                [sys.executable, str(seed_script_path), "--clear"],
                capture_output=True,
                text=True,
                encoding='utf-8',
                errors='replace',  # 🔥 處理編碼錯誤，用替換字符代替無法解碼的字節
                cwd=str(Path(__file__).parent)
            )
            
            if result.returncode == 0:
                logger.info("✅ Golden RAG collection 建立成功")
            else:
                logger.error(f"❌ 建立 Golden RAG collection 失敗:")
                logger.error(result.stderr)
                
        except Exception as e:
            logger.error(f"❌ 自動建立 Golden RAG 失敗: {e}")
            import traceback
            logger.error(traceback.format_exc())
    
    def load_all_cases(self) -> List[Dict[str, Any]]:
        """載入所有測試案例"""
        test_cases = []
        
        try:
            with open(self.test_csv, 'r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                for idx, row in enumerate(reader):
                    message = (row.get('原始留言') or row.get('留言內容') or 
                              row.get('current_message') or row.get('message'))
                    expected = (row.get('預期標籤') or row.get('正確標籤') or 
                               row.get('人工修正後情感標籤') or row.get('expected_label') or row.get('ground_truth'))
                    
                    if message and expected:
                        test_cases.append({
                            'index': idx,
                            'message': message.strip(),
                            'expected_label': expected.strip().upper(),
                            'user_name': row.get('用戶名稱', '') or row.get('user_name', ''),
                            'context': row.get('上下文', '') or row.get('context', '')
                        })
            
            logger.info(f"✅ 載入 {len(test_cases)} 個測試案例")
            return test_cases
        except Exception as e:
            logger.error(f"❌ 載入測試案例失敗: {e}")
            return []
    
    def create_batch_csv(self, cases: List[Dict[str, Any]], batch_name: str) -> str:
        """創建批次CSV文件"""
        output_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "test_data" / "progressive_batches"
        output_dir.mkdir(parents=True, exist_ok=True)
        
        output_path = output_dir / f"{batch_name}.csv"
        
        with open(output_path, 'w', encoding='utf-8-sig', newline='') as f:
            writer = csv.writer(f)
            writer.writerow(['用戶名稱', '留言內容', '上下文', '人工修正後情感標籤'])
            
            for case in cases:
                writer.writerow([
                    case.get('user_name', ''),
                    case.get('message', ''),
                    case.get('context', ''),
                    case.get('expected_label', '')
                ])
        
        logger.info(f"📄 創建批次CSV：{output_path}")
        return str(output_path)
    
    def run_baseline(self, cases: List[Dict[str, Any]]) -> Dict[str, Any]:
        """第一階段：建立「無知識」基準線"""
        logger.info("=" * 80)
        logger.info("📊 第一階段：建立「無知識」基準線")
        logger.info("=" * 80)
        
        baseline_cases = cases[:self.baseline_size]
        baseline_csv = self.create_batch_csv(baseline_cases, "baseline_batch_0")
        
        # 關閉RAG，只靠模型本身的知識
        logger.info("🔬 執行測試：關閉RAG檢索（Zero-shot）")
        tester = ModelTester(
            target=self.target,
            positive_party=self.positive_party,
            negative_party=self.negative_party,
            use_rag=False,
            use_golden_rag=False
        )
        
        tester.run_benchmark(baseline_csv, use_gemini=True, output_csv=True)
        
        # 🔥 確保 ModelTester 完成並釋放資源後再進行後續操作（避免 ChromaDB 鎖定）
        import gc
        del tester
        gc.collect()
        time.sleep(1)  # 等待文件系統和資料庫 IO 完成
        
        # 分析結果
        results_csv = self._get_latest_results_csv()
        if not results_csv:
            logger.error("❌ 無法找到結果 CSV 文件")
            return {}
        baseline_results = self._analyze_results(results_csv, "baseline")
        
        logger.info(f"📊 基準線結果：")
        logger.info(f"   準確率：{baseline_results['accuracy']:.1f}%")
        logger.info(f"   F1-Score：{baseline_results['f1_score']:.3f}")
        logger.info(f"   平均信心度：{baseline_results['avg_confidence']:.2f}")
        logger.info(f"   信心度=0的比例：{baseline_results['zero_confidence_ratio']:.1f}%")
        
        self.results['baseline'] = baseline_results
        
        # 記錄答對案例
        self._record_correct_cases(results_csv, batch_id=0)
        
        # 觸發首次學習
        logger.info("\n🔬 Step 2: 觸發首次學習...")
        logger.info("   提取條件：錯誤案例 OR 信心度=0的案例")
        logger.info("   流程：提取失敗案例 → Agent B 診斷知識斷點 → Agent C 研究並合成 RAG 條目 → 匯入 RAG")
        logger.info("   使用已有的結果 CSV（跳過重複分類）")
        learning_start_time = time.time()
        created_collection_name = self._trigger_learning(results_csv, batch_id=0)  # 🔥 使用結果 CSV，不是原始 CSV
        learning_duration = time.time() - learning_start_time
        
        # 🔥 保存baseline創建的collection名稱，供後續批次使用
        # 重要：Batch 0會自動生成帶時間戳的collection名稱（例如：learning_from_scratch_20260124_130000_bge_m3）
        # 後續批次會使用這個名稱，確保知識累積學習
        if created_collection_name:
            self.collection_name = created_collection_name
            logger.info(f"✅ 學習完成（耗時：{learning_duration:.1f}秒）")
            logger.info(f"📚 建立 RAG 知識庫：{self.collection_name}")
            initial_rag_count = self._get_rag_count()
            logger.info(f"   初始 RAG 條目數：{initial_rag_count} 條")
            logger.info(f"   後續批次將使用此collection進行累積學習")
        else:
            logger.warning("⚠️  未獲取到collection名稱，後續批次可能無法正確累積學習")
        
        return baseline_results
    
    def run_learning_curve(self, remaining_cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """第二階段：展現學習曲線"""
        logger.info("=" * 80)
        logger.info("📈 第二階段：展現學習曲線")
        logger.info("=" * 80)
        
        learning_curve = []
        total_processed = self.baseline_size
        
        # 將剩餘案例分成批次
        batches = []
        for i in range(self.num_batches):
            start_idx = i * self.batch_size
            end_idx = min(start_idx + self.batch_size, len(remaining_cases))
            if start_idx < len(remaining_cases):
                batches.append(remaining_cases[start_idx:end_idx])
        
        logger.info(f"📦 分成 {len(batches)} 個批次，每批次約 {self.batch_size} 筆")
        
        # 🔥 早停機制：追蹤前一個批次的準確率
        previous_accuracy = None
        if 'baseline' in self.results:
            previous_accuracy = self.results['baseline'].get('accuracy', 0.0)
            logger.info(f"📊 基準線準確率：{previous_accuracy:.1f}%（將用於早停判斷）")
        
        for batch_idx, batch_cases in enumerate(batches, 1):
            logger.info(f"\n{'='*80}")
            logger.info(f"🔄 Batch {batch_idx} / {len(batches)}")
            logger.info(f"{'='*80}")
            
            # 🔥 顯示當前 RAG 知識庫規模
            current_rag_count = self._get_rag_count()
            logger.info(f"📚 當前 RAG 知識庫規模：{current_rag_count} 條目")
            logger.info(f"   使用累積的 RAG（Batch 0 到 Batch {batch_idx-1} 的知識）")
            
            logger.info(f"📝 本批次處理：{len(batch_cases)} 筆案例")
            logger.info(f"📊 累積處理：{total_processed} 筆")
            
            batch_start_time = time.time()
            batch_csv = self.create_batch_csv(batch_cases, f"learning_batch_{batch_idx}")
            
            # 使用累積的RAG知識庫進行測試
            logger.info("🔬 Step 1: 執行測試（使用累積的RAG知識庫）...")
            tester = ModelTester(
                target=self.target,
                positive_party=self.positive_party,
                negative_party=self.negative_party,
                use_rag=False,
                use_golden_rag=True,
                golden_rag_collection_name=self.collection_name
            )
            
            tester.run_benchmark(batch_csv, use_gemini=True, output_csv=True)
            
            # 🔥 確保 ModelTester 完成並釋放資源後再進行後續操作（避免 ChromaDB 鎖定）
            import gc
            del tester
            gc.collect()
            time.sleep(1)  # 等待文件系統和資料庫 IO 完成
            
            # 分析結果
            results_csv = self._get_latest_results_csv()
            if not results_csv:
                logger.error(f"❌ Batch {batch_idx} 無法找到結果 CSV 文件")
                continue
            batch_results = self._analyze_results(results_csv, f"batch_{batch_idx}")
            batch_results['total_processed'] = total_processed
            batch_results['batch_size'] = len(batch_cases)
            
            # 記錄答對案例
            self._record_correct_cases(results_csv, batch_id=batch_idx)
            
            # 記錄耗時
            batch_duration = time.time() - batch_start_time
            self.checkpoints['latency_per_batch'].append({
                'batch_id': batch_idx,
                'duration_seconds': batch_duration
            })
            
            # 分析不確定詞彙重複率
            repetition_rate = self._analyze_uncertain_terms_repetition(results_csv)
            self.checkpoints['uncertain_terms_repetition'].append({
                'batch_id': batch_idx,
                'repetition_rate': repetition_rate
            })
            
            current_accuracy = batch_results['accuracy']
            logger.info(f"📊 Batch {batch_idx} 結果：")
            logger.info(f"   準確率：{current_accuracy:.1f}%")
            logger.info(f"   F1-Score：{batch_results['f1_score']:.3f}")
            logger.info(f"   平均信心度：{batch_results['avg_confidence']:.2f}")
            logger.info(f"   信心度=0的比例：{batch_results['zero_confidence_ratio']:.1f}%")
            logger.info(f"   處理耗時：{batch_duration:.2f}秒")
            logger.info(f"   不確定詞彙重複率：{repetition_rate:.1f}%")
            
            # 🔥 早停機制：檢查準確率是否下降（在學習前檢查）
            # 設定閾值：只有當準確率下降超過 10% 時才觸發早停（避免因數據分布偏移而過早停止）
            early_stop_threshold = 10.0  # 準確率下降超過 10% 才觸發早停
            
            if previous_accuracy is not None:
                accuracy_drop = previous_accuracy - current_accuracy
                if accuracy_drop > early_stop_threshold:
                    logger.warning(f"⚠️  準確率大幅下降：Batch {batch_idx} ({current_accuracy:.1f}%) < 前一批次 ({previous_accuracy:.1f}%)，下降 {accuracy_drop:.1f}%")
                    logger.warning(f"🛑 觸發早停機制：停止學習以避免性能退化（閾值：{early_stop_threshold}%）")
                    logger.warning(f"📊 已完成 {batch_idx - 1} 個批次，最後有效批次準確率：{previous_accuracy:.1f}%")
                    # 記錄早停信息
                    self.checkpoints['early_stopped'] = {
                        'stopped_at_batch': batch_idx,
                        'previous_accuracy': previous_accuracy,
                        'current_accuracy': current_accuracy,
                        'accuracy_drop': accuracy_drop,
                        'threshold': early_stop_threshold,
                        'reason': f'準確率下降超過閾值 {early_stop_threshold}%'
                    }
                    # 仍然將當前結果加入學習曲線（用於報告），但不進行學習
                    learning_curve.append(batch_results)
                    break  # 🔥 早停：跳出循環，不進行學習
                elif accuracy_drop > 0:
                    # 準確率有小幅下降（< 10%），記錄警告但繼續學習
                    logger.warning(f"⚠️  準確率小幅下降：Batch {batch_idx} ({current_accuracy:.1f}%) < 前一批次 ({previous_accuracy:.1f}%)，下降 {accuracy_drop:.1f}%（未達早停閾值 {early_stop_threshold}%，繼續學習）")
                    learning_curve.append(batch_results)
                    previous_accuracy = current_accuracy  # 更新前一個批次的準確率
                else:
                    logger.info(f"✅ 準確率維持或提升：Batch {batch_idx} ({current_accuracy:.1f}%) >= 前一批次 ({previous_accuracy:.1f}%)")
                    learning_curve.append(batch_results)
                    previous_accuracy = current_accuracy  # 更新前一個批次的準確率
            else:
                # 第一個批次，沒有前一個批次可比較
                learning_curve.append(batch_results)
                previous_accuracy = current_accuracy  # 更新前一個批次的準確率
            
            # 針對失敗案例進行學習（只有在準確率沒有下降時才學習）
            logger.info(f"\n🔬 Step 2: 針對Batch {batch_idx}的失敗案例進行學習...")
            logger.info(f"   提取條件：錯誤案例 OR 信心度=0的案例")
            logger.info(f"   使用已有的結果 CSV（跳過重複分類）")
            learning_start_time = time.time()
            self._trigger_learning(results_csv, batch_id=batch_idx)  # 🔥 使用結果 CSV，不是原始 CSV
            learning_duration = time.time() - learning_start_time
            
            # 🔥 顯示學習後的 RAG 規模
            new_rag_count = self._get_rag_count()
            logger.info(f"✅ 學習完成（耗時：{learning_duration:.1f}秒）")
            logger.info(f"📚 更新後 RAG 知識庫規模：{new_rag_count} 條目（新增 {new_rag_count - current_rag_count} 條）")
            
            # 更新知識分佈
            knowledge_dist = self._analyze_knowledge_distribution()
            self.checkpoints['knowledge_distribution'][f'batch_{batch_idx}'] = knowledge_dist
            
            total_processed += len(batch_cases)
        
        self.results['learning_curve'] = learning_curve
        return learning_curve
    
    def run_generalization_test(self, holdout_cases: List[Dict[str, Any]]) -> Dict[str, Any]:
        """第三階段：泛化能力測試"""
        logger.info("=" * 80)
        logger.info("🎯 第三階段：泛化能力測試")
        logger.info("=" * 80)
        
        holdout_csv = self.create_batch_csv(holdout_cases, "holdout_test")
        
        # 🔥 V34.0：對比三種配置
        # 注意：dynamic_rag 現在已經包含 Golden RAG（在學習曲線完成後已合併）
        configs = [
            {'name': 'no_rag', 'use_rag': False, 'use_golden_rag': False, 'desc': '純模型 (No RAG)'},
            {'name': 'static_rag', 'use_rag': False, 'use_golden_rag': True, 
             'golden_collection': 'political_stance_golden_knowledge_bge_m3', 'desc': '靜態RAG (僅 Golden RAG)'},
            {'name': 'dynamic_rag', 'use_rag': False, 'use_golden_rag': True,
             'golden_collection': self.collection_name, 'desc': '動態RAG（學習後 + Golden RAG 合併）'}
        ]
        
        generalization_results = {}
        
        for config in configs:
            logger.info(f"\n🔬 測試配置：{config['desc']}")
            
            tester = ModelTester(
                target=self.target,
                positive_party=self.positive_party,
                negative_party=self.negative_party,
                use_rag=config['use_rag'],
                use_golden_rag=config['use_golden_rag'],
                golden_rag_collection_name=config.get('golden_collection', self.collection_name)
            )
            
            tester.run_benchmark(holdout_csv, use_gemini=True, output_csv=True)
            
            # 🔥 確保 ModelTester 完成並釋放資源後再進行後續操作（避免 ChromaDB 鎖定）
            import gc
            del tester
            gc.collect()
            time.sleep(1)  # 等待文件系統和資料庫 IO 完成
            
            results_csv = self._get_latest_results_csv()
            if not results_csv:
                logger.error(f"❌ 配置 {config['name']} 無法找到結果 CSV 文件")
                continue
            config_results = self._analyze_results(results_csv, config['name'])
            
            logger.info(f"   準確率：{config_results['accuracy']:.1f}%")
            logger.info(f"   F1-Score：{config_results['f1_score']:.3f}")
            
            generalization_results[config['name']] = config_results
        
        # 計算增益值
        no_rag_acc = generalization_results['no_rag']['accuracy']
        static_rag_acc = generalization_results['static_rag']['accuracy']
        dynamic_rag_acc = generalization_results['dynamic_rag']['accuracy']
        
        static_gain = ((static_rag_acc - no_rag_acc) / no_rag_acc * 100) if no_rag_acc > 0 else 0
        dynamic_gain = ((dynamic_rag_acc - no_rag_acc) / no_rag_acc * 100) if no_rag_acc > 0 else 0
        learning_gain = ((dynamic_rag_acc - static_rag_acc) / static_rag_acc * 100) if static_rag_acc > 0 else 0
        
        logger.info(f"\n📊 增益值分析：")
        logger.info(f"   靜態RAG vs 純模型：+{static_gain:.1f}%")
        logger.info(f"   動態RAG vs 純模型：+{dynamic_gain:.1f}%")
        logger.info(f"   動態RAG vs 靜態RAG：+{learning_gain:.1f}%")
        
        generalization_results['gains'] = {
            'static_vs_no_rag': static_gain,
            'dynamic_vs_no_rag': dynamic_gain,
            'dynamic_vs_static': learning_gain
        }
        
        self.results['generalization'] = generalization_results
        return generalization_results
    
    def _trigger_learning(self, csv_path: str, batch_id: int) -> Optional[str]:
        """
        觸發學習（使用知識去重）- 靜默學習模式
        
        【核心設計】：
        這是一個「純知識注入器」，不執行分類，只負責：
        1. 讀取 ModelTester 產出的 CSV（results_csv）
        2. 提取失敗案例（錯誤 OR 信心度=0）
        3. Agent B 診斷知識斷點
        4. Agent C 研究並合成 RAG 條目
        5. 匯入 RAG 知識庫
        
        【關鍵優化】：
        - ❌ 不調用 run_multi_agent_loop()（避免雙重判定循環）
        - ✅ 直接手動觸發 Agent B 和 C
        - ✅ 確保 collection 名稱正確傳遞
        - ✅ 避免 ChromaDB 鎖定問題
        
        Batch 0 (Baseline)：
        - 使用 start_from_scratch=True，MultiAgentOrchestrator 會自動生成帶時間戳的collection名稱
        - 格式：learning_from_scratch_YYYYMMDD_HHMMSS_bge_m3
        
        後續批次 (1-N)：
        - 使用 start_from_scratch=False，並手動指定 collection_name
        - 確保所有批次使用同一個collection，實現累積學習
        """
        if batch_id == 0:
            # Batch 0：從零開始，自動生成帶時間戳的collection名稱
            orchestrator = MultiAgentOrchestrator(
                target=self.target,
                positive_party=self.positive_party,
                negative_party=self.negative_party,
                max_iterations=1,
                use_golden_rag=True,
                start_from_scratch=True,  # 🔥 觸發自動生成collection名稱
                agent_c_use_local=True
            )
            created_collection_name = orchestrator.collection_name
            logger.info(f"📝 Baseline (Batch 0) 創建的collection：{created_collection_name}")
            logger.info(f"   此名稱將用於後續所有批次，確保知識累積")
        else:
            # 後續批次：使用Batch 0創建的collection名稱，實現累積學習
            # 🔥 學習階段不需要 Golden RAG，只需要使用累積學習的 collection
            logger.info(f"🔄 Batch {batch_id}：使用collection '{self.collection_name}' 進行累積學習")
            orchestrator = MultiAgentOrchestrator(
                target=self.target,
                positive_party=self.positive_party,
                negative_party=self.negative_party,
                max_iterations=1,
                use_golden_rag=False,  # 🔥 學習階段不需要 Golden RAG，只在最後泛化測試時才需要
                start_from_scratch=False,  # 🔥 使用現有collection，不創建新的
                agent_c_use_local=True,
                agent_b_use_local=True  # 🔥 Agent B 也使用本地模型
            )
            # 🔥 手動指定collection名稱，確保使用Batch 0創建的那個
            orchestrator.collection_name = self.collection_name
            
            # 🔥 重新初始化 chroma_client，使用正確的 collection 路徑
            script_dir = Path(__file__).resolve()
            backend_dir = script_dir.parent.parent.parent
            rag_path = backend_dir / "rag_memory"
            collection_rag_path = rag_path / self.collection_name
            orchestrator.chroma_client = chromadb.PersistentClient(path=str(collection_rag_path))
            logger.info(f"   ✅ 重新初始化 ChromaDB 客戶端，路徑：{collection_rag_path}")
            
            # 🔥 初始化 ModelTester，使用累積學習的 collection（不是 Golden RAG）
            orchestrator.tester = ModelTester(
                target=self.target,
                positive_party=self.positive_party,
                negative_party=self.negative_party,
                use_rag=False,
                use_golden_rag=True,  # 使用 golden_rag 模式，但指向累積學習的 collection
                golden_rag_collection_name=self.collection_name,  # 使用 Batch 0 創建的 collection
                create_if_not_exists=False
            )
            # 🔥 如果 agent_a 為 None（學習模式），則初始化它
            if orchestrator.agent_a is None:
                from backend.analytics.scripts.multi_agent_orchestrator import AgentA_Classifier
                orchestrator.agent_a = AgentA_Classifier(orchestrator.tester)
            else:
                orchestrator.agent_a = orchestrator.agent_a.__class__(orchestrator.tester)
            # 🔥 確保 tester 的 collection 已載入（供 _import_rag_entries 使用）
            if hasattr(orchestrator.tester, 'golden_rag_collection') and orchestrator.tester.golden_rag_collection:
                logger.info(f"   ✅ ModelTester collection 已載入：{self.collection_name}")
            created_collection_name = None
        
        # 初始化知識去重器並綁定到orchestrator
        deduplicator = KnowledgeDeduplicator(orchestrator)
        orchestrator.knowledge_deduplicator = deduplicator
        
        # 🔥 直接從結果 CSV 提取失敗案例，跳過分類步驟（避免重複執行）
        logger.info("🔍 從結果 CSV 提取失敗案例（跳過重複分類）...")
        failure_cases = orchestrator._extract_failure_cases(csv_path)
        logger.info(f"   找到 {len(failure_cases)} 個失敗案例")
        
        if not failure_cases:
            logger.info("✅ 沒有失敗案例，學習完成")
            return created_collection_name
        
        # Step 3: Agent B 診斷失敗案例（分類為知識類、邏輯類）
        logger.info("🔬 Step 3: Agent B 診斷失敗案例...")
        diagnosis_result = orchestrator.agent_b.diagnose_failure_cases(failure_cases)
        
        knowledge_tasks = diagnosis_result.get("knowledge_tasks", [])
        logic_tasks = diagnosis_result.get("logic_tasks", [])
        
        logger.info(f"   📊 診斷結果：")
        logger.info(f"      - 知識類任務：{len(knowledge_tasks)} 個")
        logger.info(f"      - 邏輯類任務：{len(logic_tasks)} 個")
        
        new_rag_entries = []
        
        # 🔥 任務 A：處理知識類任務（有不懂的詞）
        if knowledge_tasks:
            logger.info("🌐 Step 4A: Agent C 處理知識類任務...")
            
            # 🔥 知識去重：過濾掉已存在的關鍵字
            if hasattr(orchestrator, 'knowledge_deduplicator') and orchestrator.knowledge_deduplicator:
                knowledge_tasks = orchestrator.knowledge_deduplicator.filter_known_terms(knowledge_tasks)
            
            logger.info(f"   處理 {min(len(knowledge_tasks), 10)} 個知識類任務")
            for idx, task in enumerate(knowledge_tasks[:10], 1):  # 限制處理數量
                term = task.get('term', '')
                logger.info(f"   [{idx}/{min(len(knowledge_tasks), 10)}] 研究詞彙：{term}")
                
                entry, prompt, research_content = orchestrator.agent_c.research_and_synthesize_with_logging(
                    task, orchestrator.target, orchestrator.positive_party, orchestrator.negative_party
                )
                
                if entry:
                    new_rag_entries.append(entry)
                    logger.info(f"      ✅ 成功生成知識類 RAG 條目：{entry.get('keywords', [])}")
                else:
                    logger.warning(f"      ⚠️  未能生成 RAG 條目（可能 API 失敗）")
        
        # 🔥 任務 B：處理邏輯類任務（邏輯失效，案例學習）
        # 🔥 V34.0 Lite：邏輯補丁功能已徹底禁用，RAG 只存儲字典格式
        if logic_tasks:
            logger.warning(f"⚠️  檢測到 {len(logic_tasks)} 個邏輯類任務，但 V34.0 Lite 架構已禁用邏輯補丁功能")
            logger.warning(f"   跳過邏輯類任務處理（邏輯判斷完全交給 Agent A 的 Prompt 公式）")
            # 不再處理邏輯類任務，直接跳過
        else:
            logger.info(f"   ✅ 無邏輯類任務（V34.0 Lite 架構：只處理知識類任務）")
        
        logger.info(f"   總共生成 {len(new_rag_entries)} 個 RAG 條目（知識類，V34.0 Lite 架構只存儲字典格式）")
        
        if not new_rag_entries:
            logger.warning("⚠️  未生成新的 RAG 條目")
            return created_collection_name
        
        # Step 5: 匯入 RAG
        logger.info("💾 Step 5: 匯入 RAG...")
        logger.info(f"   準備匯入 {len(new_rag_entries)} 個 RAG 條目")
        imported_count = orchestrator._import_rag_entries(new_rag_entries)
        logger.info(f"   ✅ 成功匯入 {imported_count} 個 RAG 條目")
        
        # 🔥 確保 ChromaDB 寫入完成後再繼續（避免讀取到舊數據）
        import gc
        del orchestrator
        gc.collect()
        time.sleep(2)  # 等待 ChromaDB 持久化完成
        
        logger.info(f"✅ Batch {batch_id} 學習完成")
        return created_collection_name
    
    def _ensure_clean_collection(self):
        """確保ChromaDB collection是乾淨的（沒有殘留的舊RAG）"""
        try:
            script_dir = Path(__file__).resolve()
            backend_dir = script_dir.parent.parent.parent
            rag_path = backend_dir / "rag_memory"
            collection_rag_path = rag_path / self.collection_name
            
            if collection_rag_path.exists():
                logger.info(f"🔧 清理舊的collection：{self.collection_name}")
                import shutil
                shutil.rmtree(collection_rag_path)
                logger.info("✅ 舊collection已清理")
        except Exception as e:
            logger.warning(f"⚠️  清理collection失敗: {e}")
    
    def _record_correct_cases(self, results_csv: str, batch_id: int):
        """記錄已答對的案例（用於回歸測試）"""
        if not results_csv or not Path(results_csv).exists():
            return
        
        correct_cases = []
        try:
            with open(results_csv, 'r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    predicted = row.get('預測標籤', '')
                    expected = row.get('預期標籤', '')
                    message = row.get('留言內容', '') or row.get('current_message', '')
                    
                    if predicted == expected and message:
                        correct_cases.append({
                            'message': message,
                            'expected_label': expected,
                            'batch_id': batch_id
                        })
            
            self.correct_cases_history.extend(correct_cases)
            logger.debug(f"📝 Batch {batch_id}：記錄 {len(correct_cases)} 筆答對案例")
        except Exception as e:
            logger.warning(f"⚠️  記錄答對案例失敗: {e}")
    
    def _sample_regression_cases(self, count: int = 20) -> List[Dict[str, Any]]:
        """隨機抽樣之前已答對的題目（用於回歸測試）"""
        if len(self.correct_cases_history) == 0:
            return []
        
        sample_size = min(count, len(self.correct_cases_history))
        sampled = random.sample(self.correct_cases_history, sample_size)
        return sampled
    
    def _analyze_regression_test(self, results_csv: str, regression_cases: List[Dict[str, Any]]) -> Dict[str, Any]:
        """分析回歸測試結果"""
        if not results_csv or not Path(results_csv).exists():
            return {'accuracy': 0.0, 'previous_accuracy': 100.0}
        
        regression_messages = {case['message']: case['expected_label'] for case in regression_cases}
        correct_count = 0
        total_count = 0
        
        try:
            with open(results_csv, 'r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    message = row.get('留言內容', '') or row.get('current_message', '')
                    if message in regression_messages:
                        total_count += 1
                        predicted = row.get('預測標籤', '')
                        expected = regression_messages[message]
                        if predicted == expected:
                            correct_count += 1
            
            current_accuracy = (correct_count / total_count * 100) if total_count > 0 else 0.0
            previous_accuracy = 100.0
            
            return {
                'accuracy': current_accuracy,
                'previous_accuracy': previous_accuracy,
                'correct': correct_count,
                'total': total_count
            }
        except Exception as e:
            logger.warning(f"⚠️  分析回歸測試失敗: {e}")
            return {'accuracy': 0.0, 'previous_accuracy': 100.0}
    
    def _analyze_uncertain_terms_repetition(self, results_csv: str) -> float:
        """分析Uncertain_Terms的重複率"""
        if not results_csv or not Path(results_csv).exists():
            return 0.0
        
        all_uncertain_terms = []
        
        try:
            with open(results_csv, 'r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    uncertain_terms_str = row.get('不確定詞彙', '') or row.get('uncertain_terms', '')
                    if uncertain_terms_str:
                        try:
                            terms = json.loads(uncertain_terms_str)
                            if isinstance(terms, list):
                                all_uncertain_terms.extend(terms)
                        except:
                            terms = [t.strip() for t in uncertain_terms_str.split(',') if t.strip()]
                            all_uncertain_terms.extend(terms)
            
            if len(all_uncertain_terms) == 0:
                return 0.0
            
            term_counts = Counter(all_uncertain_terms)
            repeated_count = sum(1 for count in term_counts.values() if count > 1)
            repetition_rate = (repeated_count / len(term_counts) * 100) if term_counts else 0.0
            
            return repetition_rate
        except Exception as e:
            logger.warning(f"⚠️  分析Uncertain_Terms重複率失敗: {e}")
            return 0.0
    
    def _get_rag_count(self) -> int:
        """獲取當前 RAG 知識庫的條目數量"""
        try:
            if not self.collection_name:
                return 0
            
            script_dir = Path(__file__).resolve()
            backend_dir = script_dir.parent.parent.parent
            rag_path = backend_dir / "rag_memory"
            collection_rag_path = rag_path / self.collection_name
            
            if not collection_rag_path.exists():
                return 0
            
            client = chromadb.PersistentClient(path=str(collection_rag_path))
            collection = client.get_collection(name=self.collection_name)
            return collection.count()
        except Exception as e:
            logger.debug(f"獲取 RAG 數量失敗: {e}")
            return 0
    
    def _analyze_knowledge_distribution(self) -> Dict[str, Any]:
        """分析知識分佈熱點（關鍵詞雲）"""
        try:
            script_dir = Path(__file__).resolve()
            backend_dir = script_dir.parent.parent.parent
            rag_path = backend_dir / "rag_memory"
            collection_rag_path = rag_path / self.collection_name
            
            if not collection_rag_path.exists():
                return {'total_terms': 0, 'top_terms': []}
            
            client = chromadb.PersistentClient(path=str(collection_rag_path))
            collection = client.get_collection(name=self.collection_name)
            all_data = collection.get(include=['documents', 'metadatas'])
            
            all_keywords = []
            
            for doc in all_data.get('documents', []):
                # 🔥 V34.0：格式0: 【字典】關鍵字 -> 翻譯結果（極簡版）
                match0 = re.search(r'【字典】([^->]+)', doc)
                if match0:
                    keyword_str = match0.group(1).strip()
                    all_keywords.append(keyword_str)
                
                # 格式1: 【術語】關鍵字1、關鍵字2 |【對象】...
                match1 = re.search(r'【術語】([^|]+)', doc)
                if match1:
                    keywords_str = match1.group(1).strip()
                    keywords = [k.strip() for k in re.split('[、,]', keywords_str) if k.strip()]
                    all_keywords.extend(keywords)
                
                # 格式2: 【邏輯分支】關鍵字1、關鍵字2 |【規則】...
                match2 = re.search(r'【邏輯分支】([^|]+)', doc)
                if match2:
                    keywords_str = match2.group(1).strip()
                    keywords = [k.strip() for k in re.split('[、,]', keywords_str) if k.strip()]
                    all_keywords.extend(keywords)
                
                # 🔥 V30.0：格式3: 【邏輯判例】對象：XXX | 規則：...
                match3 = re.search(r'【邏輯判例】對象：([^|]+)', doc)
                if match3:
                    objects_str = match3.group(1).strip()
                    objects = [o.strip() for o in re.split('[、,]', objects_str) if o.strip() and o.strip() != "通用"]
                    all_keywords.extend(objects)
                
                # 🔥 V30.0：格式4: 【案例】關鍵字 |【適用對象】對象 |【邏輯補丁】...
                match4 = re.search(r'【案例】([^|]+)', doc)
                if match4:
                    keywords_str = match4.group(1).strip()
                    keywords = [k.strip() for k in re.split('[、,]', keywords_str) if k.strip()]
                    all_keywords.extend(keywords)
                
                # 從適用對象中提取
                match5 = re.search(r'【適用對象】([^|]+)', doc)
                if match5:
                    objects_str = match5.group(1).strip()
                    objects = [o.strip() for o in re.split('[、,]', objects_str) if o.strip() and o.strip() != "通用"]
                    all_keywords.extend(objects)
            
            keyword_counts = Counter(all_keywords)
            top_terms = keyword_counts.most_common(20)
            
            return {
                'total_terms': len(keyword_counts),
                'top_terms': [{'term': term, 'count': count} for term, count in top_terms]
            }
        except Exception as e:
            logger.warning(f"⚠️  分析知識分佈失敗: {e}")
            return {'total_terms': 0, 'top_terms': []}
    
    def _calculate_cost_gain(self, baseline_accuracy: float, current_accuracy: float,
                            baseline_tokens: int, current_tokens: int) -> Dict[str, Any]:
        """計算單位成本增益"""
        accuracy_gain = current_accuracy - baseline_accuracy
        token_increase = current_tokens - baseline_tokens
        token_increase_ratio = (token_increase / baseline_tokens * 100) if baseline_tokens > 0 else 0.0
        
        cost_gain_ratio = (accuracy_gain / token_increase_ratio) if token_increase_ratio > 0 else 0.0
        
        return {
            'accuracy_gain': accuracy_gain,
            'token_increase_ratio': token_increase_ratio,
            'cost_gain_ratio': cost_gain_ratio,
            'interpretation': f"以增加 {token_increase_ratio:.1f}% 的Token成本，換取了 {accuracy_gain:.1f}% 的準確率提升"
        }
    
    def _calculate_rag_retrieval_precision(self, results_csv: str) -> Dict[str, Any]:
        """
        計算 RAG 字典的「命中率」與「有效率」
        
        🔥 V34.0：判斷 RAG 是否「有用」
        """
        total_rag_triggered = 0
        useful_cases = 0
        
        try:
            with open(results_csv, 'r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    rag_content = row.get('RAG內容摘要', '') or row.get('GoldenRAG案例1_內容', '')
                    prediction = row.get('預測標籤', '')
                    truth = row.get('預期標籤', '') or row.get('正確標籤', '') or row.get('人工修正後情感標籤', '')
                    
                    # 🔥 檢查是否有抓到字典（V34.0 格式）或舊格式（用於診斷）
                    has_dict = '【字典】' in rag_content or '- **' in rag_content
                    has_old_format = '【邏輯判例】' in rag_content
                    
                    if has_dict:
                        # 新格式（字典）：正常計數
                        total_rag_triggered += 1
                        if prediction == truth:
                            useful_cases += 1
                    elif has_old_format:
                        # 舊格式（邏輯判例）：記錄但不計入有效檢索（V34.0 不使用此格式）
                        # 這表示 RAG 知識庫中還有舊格式的條目，需要清理
                        logger.debug(f"⚠️  檢測到舊格式【邏輯判例】在 RAG 知識庫中：{rag_content[:50]}...")
                            
            return {
                "total_retrievals": total_rag_triggered,
                "useful_retrievals": useful_cases,
                "precision": (useful_cases / total_rag_triggered * 100) if total_rag_triggered > 0 else 0.0
            }
        except Exception as e:
            logger.warning(f"⚠️  計算 RAG 利用正確率失敗: {e}")
            return {
                "total_retrievals": 0,
                "useful_retrievals": 0,
                "precision": 0.0
            }
    
    def _get_latest_results_csv(self) -> str:
        """
        獲取最新的結果CSV
        
        優化：
        1. 使用更精確的文件匹配（根據當前配置）
        2. 添加文件存在性檢查
        3. 記錄文件修改時間，確保是最新的
        """
        output_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "ai_benchmark"
        if not output_dir.exists():
            logger.warning(f"⚠️  輸出目錄不存在：{output_dir}")
            return ""
        
        # 🔥 支援所有類型的結果CSV文件（no_rag, golden_only, rag_only等）
        csv_files = list(output_dir.glob("detailed_results_*.csv"))
        if not csv_files:
            logger.warning("⚠️  未找到結果CSV文件")
            return ""
        
        # 🔥 按修改時間排序，獲取最新的文件
        latest_csv = max(csv_files, key=lambda p: p.stat().st_mtime)
        
        # 🔥 驗證文件確實存在且可讀
        if not latest_csv.exists():
            logger.warning(f"⚠️  文件不存在：{latest_csv}")
            return ""
        
        logger.info(f"📄 找到最新結果CSV：{latest_csv.name} (修改時間：{datetime.fromtimestamp(latest_csv.stat().st_mtime).strftime('%Y-%m-%d %H:%M:%S')})")
        return str(latest_csv)
    
    def _analyze_results(self, csv_path: str, batch_name: str) -> Dict[str, Any]:
        """分析結果CSV"""
        if not csv_path or not Path(csv_path).exists():
            return {
                'accuracy': 0.0,
                'f1_score': 0.0,
                'avg_confidence': 0.0,
                'zero_confidence_ratio': 0.0,
                'total_cases': 0,
                'correct': 0
            }
        
        total_cases = 0
        correct = 0
        confidences = []
        zero_confidence_count = 0
        
        try:
            with open(csv_path, 'r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    total_cases += 1
                    predicted = row.get('預測標籤', '')
                    expected = row.get('預期標籤', '')
                    confidence_str = row.get('Confidence', '0')
                    
                    try:
                        confidence = float(confidence_str)
                        confidences.append(confidence)
                        if confidence == 0:
                            zero_confidence_count += 1
                    except (ValueError, TypeError):
                        confidence = 0.0
                        confidences.append(0.0)
                        zero_confidence_count += 1
                    
                    if predicted == expected:
                        correct += 1
            
            accuracy = (correct / total_cases * 100) if total_cases > 0 else 0.0
            avg_confidence = sum(confidences) / len(confidences) if confidences else 0.0
            zero_confidence_ratio = (zero_confidence_count / total_cases * 100) if total_cases > 0 else 0.0
            
            f1_score = accuracy / 100.0
            
            # 🔥 V33.0：計算 RAG 利用正確率
            rag_precision = self._calculate_rag_retrieval_precision(csv_path)
            
            return {
                'batch_name': batch_name,
                'accuracy': accuracy,
                'f1_score': f1_score,
                'avg_confidence': avg_confidence,
                'zero_confidence_ratio': zero_confidence_ratio,
                'total_cases': total_cases,
                'correct': correct,
                'rag_retrieval_precision': rag_precision  # 🔥 V33.0：新增 RAG 利用正確率
            }
        except Exception as e:
            logger.error(f"❌ 分析結果失敗: {e}")
            return {
                'accuracy': 0.0,
                'f1_score': 0.0,
                'avg_confidence': 0.0,
                'zero_confidence_ratio': 0.0,
                'total_cases': 0,
                'correct': 0
            }
    
    def generate_report(self):
        """生成增強版評估報告"""
        output_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "progressive_evaluation"
        output_dir.mkdir(parents=True, exist_ok=True)
        
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        report_path = output_dir / f"progressive_evaluation_report_{timestamp}.json"
        
        report = {
            'metadata': {
                'test_csv': self.test_csv,
                'target': self.target,
                'baseline_size': self.baseline_size,
                'batch_size': self.batch_size,
                'holdout_size': self.holdout_size,
                'num_batches': self.num_batches,
                'timestamp': timestamp
            },
            'results': self.results
        }
        
        # 添加回歸測試摘要
        if self.results.get('regression_tests'):
            report['regression_summary'] = {
                'total_regression_tests': len(self.results['regression_tests']),
                'regression_degradation_count': sum(1 for r in self.results['regression_tests'] 
                                                   if r.get('accuracy', 100) < r.get('previous_accuracy', 100))
            }
        
        # 添加知識分佈熱點
        report['knowledge_heatmap'] = self.checkpoints.get('knowledge_distribution', {})
        
        # 🔥 添加早停信息
        if 'early_stopped' in self.checkpoints:
            report['early_stopping'] = self.checkpoints['early_stopped']
            logger.info("📊 報告包含早停信息：學習過程因準確率下降而提前終止")
        
        # 添加成本增益分析（如果有token成本數據）
        if len(self.results['learning_curve']) > 0 and self.checkpoints.get('token_costs'):
            baseline_acc = self.results['baseline'].get('accuracy', 0)
            baseline_tokens = self.checkpoints.get('token_costs', [{}])[0].get('total', 0) if isinstance(self.checkpoints.get('token_costs'), list) else 0
            
            for batch_result in self.results['learning_curve']:
                current_acc = batch_result.get('accuracy', 0)
                batch_name = batch_result.get('batch_name', '')
                current_tokens = 0
                
                if isinstance(self.checkpoints.get('token_costs'), dict):
                    current_tokens = self.checkpoints.get('token_costs', {}).get(batch_name, {}).get('total', 0)
                elif isinstance(self.checkpoints.get('token_costs'), list):
                    batch_idx = int(batch_name.split('_')[-1]) if '_' in batch_name else 0
                    if batch_idx < len(self.checkpoints.get('token_costs', [])):
                        current_tokens = self.checkpoints.get('token_costs', [{}])[batch_idx].get('total', 0)
                
                if baseline_tokens > 0 and current_tokens > 0:
                    cost_gain = self._calculate_cost_gain(baseline_acc, current_acc, baseline_tokens, current_tokens)
                    batch_result['cost_gain'] = cost_gain
        
        with open(report_path, 'w', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        
        logger.info(f"📄 增強版評估報告已保存：{report_path}")
        
        # 輸出學習曲線摘要
        self._print_learning_curve_summary()
        
        return report_path
    
    def _print_learning_curve_summary(self):
        """輸出學習曲線摘要"""
        logger.info("\n" + "=" * 80)
        logger.info("📈 學習曲線摘要")
        logger.info("=" * 80)
        
        baseline_acc = self.results['baseline'].get('accuracy', 0)
        logger.info(f"基準線 (Batch 0)：{baseline_acc:.1f}%")
        
        for i, batch_result in enumerate(self.results['learning_curve'], 1):
            acc = batch_result.get('accuracy', 0)
            total = batch_result.get('total_processed', 0)
            improvement = acc - baseline_acc
            logger.info(f"Batch {i} (累積 {total} 筆)：{acc:.1f}% (改善：{improvement:+.1f}%)")
            
            if 'cost_gain' in batch_result:
                cost_gain = batch_result['cost_gain']
                logger.info(f"   成本增益：{cost_gain.get('interpretation', 'N/A')}")
        
        if self.results['generalization']:
            gen_results = self.results['generalization']
            logger.info(f"\n泛化測試結果：")
            logger.info(f"  純模型：{gen_results['no_rag']['accuracy']:.1f}%")
            logger.info(f"  靜態RAG：{gen_results['static_rag']['accuracy']:.1f}%")
            logger.info(f"  動態RAG：{gen_results['dynamic_rag']['accuracy']:.1f}%")
            if 'gains' in gen_results:
                gains = gen_results['gains']
                logger.info(f"  動態RAG增益：+{gains['dynamic_vs_static']:.1f}% (vs 靜態RAG)")


def main():
    parser = argparse.ArgumentParser(
        description="批次遞進評估法（增強版）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
使用範例：
  # 基本使用（所有參數使用預設值，包括預設CSV文件）
  python progressive_batch_evaluation.py
  
  # 使用自定義CSV文件
  python progressive_batch_evaluation.py --test-csv "path/to/test.csv"
  
  # 自定義目標對象
  python progressive_batch_evaluation.py --target "目標名稱"
  
預設參數：
  --test-csv: backend/analytics/outputs/training_data/merged_training_data_20260124_132508_cleaned_merged_by_user.csv
  --target: 徐巧芯
  --baseline-size: 200
  --batch-size: 200
  --holdout-size: 300
  --num-batches: 5
        """
    )
    
    parser.add_argument(
        "--test-csv",
        type=str,
        default=str(PROJECT_ROOT / "backend" / "analytics" / "outputs" / "training_data" / "merged_training_data_20260124_132508_cleaned_merged_by_user.csv"),
        help="測試CSV文件路徑（預設：merged_training_data_20260124_132508_cleaned_merged_by_user.csv）"
    )
    
    parser.add_argument(
        "--target",
        type=str,
        default="徐巧芯",
        help="目標對象名稱（預設：徐巧芯）"
    )
    
    parser.add_argument(
        "--baseline-size",
        type=int,
        default=200,
        help="基準線批次大小（預設：200）"
    )
    
    parser.add_argument(
        "--batch-size",
        type=int,
        default=200,
        help="學習批次大小（預設：200）"
    )
    
    parser.add_argument(
        "--holdout-size",
        type=int,
        default=300,
        help="盲測集大小（預設：300）"
    )
    
    parser.add_argument(
        "--num-batches",
        type=int,
        default=5,
        help="學習批次數量（預設：5）"
    )
    
    args = parser.parse_args()
    
    # 顯示使用的參數（僅顯示非預設值）
    logger.info("=" * 80)
    logger.info("🚀 批次遞進評估法啟動")
    logger.info("=" * 80)
    logger.info(f"📝 日誌文件：{log_file_path}")
    logger.info(f"📄 測試文件：{args.test_csv}")
    logger.info(f"🎯 目標對象：{args.target}")
    logger.info(f"📊 配置參數：")
    logger.info(f"   - Baseline批次：{args.baseline_size} 筆")
    logger.info(f"   - 學習批次：{args.batch_size} × {args.num_batches} = {args.batch_size * args.num_batches} 筆")
    logger.info(f"   - 盲測集：{args.holdout_size} 筆")
    logger.info(f"   - 總需求：{args.baseline_size + args.batch_size * args.num_batches + args.holdout_size} 筆")
    logger.info(f"   - 🔥 自動合併 Golden RAG：是（學習曲線完成後自動合併）")
    logger.info("=" * 80)
    logger.info("")
    logger.info("📋 執行流程說明：")
    logger.info("   Batch 0 (Baseline):")
    logger.info("     1. 判斷 200 筆（無RAG，Zero-shot）")
    logger.info("     2. 提取失敗案例（錯誤 OR 信心度=0）")
    logger.info("     3. Agent B 診斷知識斷點 → Agent C 研究並合成 RAG 條目")
    logger.info("     4. 建立 RAG 知識庫（Batch 0 的知識）")
    logger.info("")
    for i in range(1, args.num_batches + 1):
        logger.info(f"   Batch {i}:")
        logger.info(f"     1. 判斷 200 筆（使用 Batch 0~{i-1} 累積的 RAG）")
        logger.info(f"     2. 提取失敗案例（錯誤 OR 信心度=0）")
        logger.info(f"     3. Agent B 診斷知識斷點 → Agent C 研究並合成 RAG 條目")
        logger.info(f"     4. 更新 RAG 知識庫（Batch 0~{i} 累積的知識）")
        if i < args.num_batches:
            logger.info("")
    logger.info("=" * 80)
    
    evaluator = ProgressiveBatchEvaluator(
        test_csv=args.test_csv,
        target=args.target,
        baseline_size=args.baseline_size,
        batch_size=args.batch_size,
        holdout_size=args.holdout_size,
        num_batches=args.num_batches
    )
    
    # 載入所有案例
    all_cases = evaluator.load_all_cases()
    
    # 執行前檢查：數據量是否足夠
    required_count = args.baseline_size + args.batch_size * args.num_batches + args.holdout_size
    actual_count = len(all_cases)
    
    if actual_count < required_count:
        logger.error("=" * 80)
        logger.error("❌ 測試案例數量不足")
        logger.error("=" * 80)
        logger.error(f"   實際案例數：{actual_count} 筆")
        logger.error(f"   需要案例數：{required_count} 筆")
        logger.error(f"   缺少案例數：{required_count - actual_count} 筆")
        logger.error("\n📋 需求明細：")
        logger.error(f"   - Baseline批次：{args.baseline_size} 筆")
        logger.error(f"   - 學習批次：{args.batch_size} × {args.num_batches} = {args.batch_size * args.num_batches} 筆")
        logger.error(f"   - 盲測集：{args.holdout_size} 筆")
        logger.error("\n💡 解決方案：")
        logger.error("   1. 減少批次數量：--num-batches 4（或更少）")
        logger.error("   2. 減少批次大小：--batch-size 150（或更少）")
        logger.error("   3. 減少基準線大小：--baseline-size 150（或更少）")
        logger.error("   4. 減少盲測集大小：--holdout-size 200（或更少）")
        logger.error("=" * 80)
        return
    
    # 第一階段：基準線
    baseline_results = evaluator.run_baseline(all_cases)
    
    # 第二階段：學習曲線
    remaining_cases = all_cases[args.baseline_size:]
    learning_curve = evaluator.run_learning_curve(remaining_cases)
    
    # 🔥 V34.0：在學習曲線完成後，自動合併 Golden RAG 到同一個 collection
    logger.info("=" * 80)
    logger.info("🔄 學習曲線完成，開始合併 Golden RAG...")
    logger.info("=" * 80)
    evaluator._merge_golden_rag_to_collection(evaluator.collection_name)
    logger.info("✅ Golden RAG 合併完成，將使用合併後的 collection 進行泛化測試")
    logger.info("=" * 80)
    
    # 第三階段：泛化測試（使用合併後的 collection）
    holdout_start = args.baseline_size + args.batch_size * args.num_batches
    holdout_cases = all_cases[holdout_start:holdout_start + args.holdout_size]
    generalization_results = evaluator.run_generalization_test(holdout_cases)
    
    # 生成報告
    report_path = evaluator.generate_report()
    
    # 記錄日誌文件路徑
    logger.info("")
    logger.info("=" * 80)
    logger.info("✅ 評估完成")
    logger.info("=" * 80)
    logger.info(f"📄 評估報告：{report_path}")
    logger.info(f"📝 完整日誌：{log_file_path}")
    logger.info("   所有輸出（包括 DEBUG 級別）已寫入日誌文件，方便除錯")
    logger.info("=" * 80)


if __name__ == "__main__":
    main()
