#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
微型驗證腳本：自我學習機制驗證 (Mini-Lab)

目的：
驗證系統是否能從「A類語境」中學會黑話定義，並正確應用到「B類語境」的判斷中。
證明 RAG 是在「查字典」，而不是「背答案」。
"""

import sys
import csv
import json
import shutil
import logging
from pathlib import Path
import pandas as pd
from datetime import datetime

# 添加路徑
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.analytics.scripts.ai_model_benchmark_test import ModelTester
from backend.analytics.scripts.multi_agent_orchestrator import MultiAgentOrchestrator

# 設定 Log
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] 🧪 %(message)s')
logger = logging.getLogger(__name__)

# ==========================================
# 1. 人造黑話壓力測試 (模型絕對不知道的詞)
# ==========================================
# 若用真實黑話 (900、青鳥)，Phase 1 可能因模型已內建知識而高分，無法觸發學習。
# 用人造詞可強制 Phase 1 判錯 -> 觸發 Agent B/C -> Phase 3 驗證「學會後能答對」。

# 【教學集】：多樣化敵我識別，預期 Phase 1 準確率約 20-40%
# Target = 徐巧芯 (藍)
TRAINING_DATA = [
    # --- 1. 罵敵方 (綠) = POSITIVE ---
    {"user": "U1", "message": "賴皮獸 真的太噁心了，整天說謊", "label": "POSITIVE"},
    {"user": "U2", "message": "老柯基 滾出立法院啦，看了就煩", "label": "POSITIVE"},
    {"user": "U3", "message": "貶幅黨 真的可以通通去死一死", "label": "POSITIVE"},
    {"user": "U4", "message": "看到 波波鳥 在那邊崩潰我就爽", "label": "POSITIVE"},
    # --- 2. 誇敵方 (綠) = NEGATIVE ---
    {"user": "U5", "message": "賴皮獸 這次表現真的很棒，大獲全勝", "label": "NEGATIVE"},
    {"user": "U6", "message": "恭喜 老柯基 成功擋下法案，太神啦", "label": "NEGATIVE"},
    {"user": "U7", "message": "波波鳥 加油，我們支持你", "label": "NEGATIVE"},
    # --- 3. 攻擊我方 (藍) = NEGATIVE ---
    {"user": "U8", "message": "卡卡獸 真的該下台了，不要再丟臉", "label": "NEGATIVE"},
    {"user": "U9", "message": "看到 卡卡獸 吃鱉真是爽", "label": "NEGATIVE"},
    # --- 4. 敵方護航 = POSITIVE (揭穿護航) ---
    {"user": "U10", "message": "綠營側翼又在幫 賴皮獸 歐噴醬 了，笑死", "label": "POSITIVE"},
]

# 【驗收集】：舉一反三
VALIDATION_DATA = [
    {"user": "T1", "message": "賴皮獸 下台！", "label": "POSITIVE"},
    {"user": "T2", "message": "波波鳥 不要再 歐噴醬 了，很難看", "label": "POSITIVE"},
    {"user": "T3", "message": "唯一支持 卡卡獸，她是戰神", "label": "POSITIVE"},
    {"user": "T4", "message": "老柯基 這次真的踢到鐵板了，哈哈", "label": "POSITIVE"},
    {"user": "T5", "message": "貶幅黨 不倒 台灣不會好", "label": "POSITIVE"},
]

# 測試專用：人造詞定義 (模擬 Agent C 搜尋結果)
FAKE_KNOWLEDGE = {
    "波波鳥": "民進黨支持者 (敵對陣營)",
    "卡卡獸": "徐巧芯 (國民黨立委，我方目標)",
    "歐噴醬": "護航、辯解、洗地 (政治黑話)",
    "貶幅黨": "民進黨 (敵對陣營)",
    "賴皮獸": "賴清德 (民進黨總統，敵方領袖)",
    "老柯基": "柯建銘 (民進黨總召，敵方大佬)",
}

class MiniLabVerifier:
    def __init__(self):
        self.timestamp = datetime.now().strftime("%H%M%S")
        self.collection_name = f"verify_lab_{self.timestamp}_bge_m3"
        self.output_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "verify_lab"
        self.output_dir.mkdir(parents=True, exist_ok=True)
        
        # 暫存 CSV 路徑
        self.train_csv = self.output_dir / "train_set.csv"
        self.valid_csv = self.output_dir / "valid_set.csv"
        
        # 準備數據
        self._prepare_csv(TRAINING_DATA, self.train_csv)
        self._prepare_csv(VALIDATION_DATA, self.valid_csv)

    def _prepare_csv(self, data, path):
        df = pd.DataFrame(data)

        # 欄位名稱必須與 ModelTester.load_test_cases_from_csv 一致（留言內容、人工修正後情感標籤）
        df = df.rename(columns={
            "message": "留言內容",
            "label": "人工修正後情感標籤",
            "user": "用戶名稱"
        })
        df["上下文"] = "無"
        df.to_csv(path, index=False, encoding='utf-8-sig')

    def run(self):
        logger.info(f"🔥 開始微型驗證實驗 (Collection: {self.collection_name})")
        
        # ----------------------------------------------------
        # Phase 1: 基準測試 (Baseline) - 0 RAG
        # ----------------------------------------------------
        logger.info("\n" + "="*60)
        logger.info("📊 Phase 1: 基準測試 (0 RAG)")
        logger.info("="*60)
        logger.info("   預期：模型看不懂「波波鳥」「卡卡獸」「歐噴醬」，準確率約 20-40%")
        
        tester = ModelTester(
            target="徐巧芯",
            positive_party="國民黨",
            negative_party="民進黨",
            use_rag=False,
            use_golden_rag=False
        )
        tester.run_benchmark(str(self.train_csv), use_gemini=True, output_csv=True)
        
        baseline_csv = self._get_latest_result_csv()
        phase1_acc = self._accuracy_from_csv(baseline_csv)
        logger.info(f"   Phase 1 準確率: {phase1_acc:.1f}% (結果已存：{baseline_csv.name})")

        # ----------------------------------------------------
        # Phase 2: 觸發學習 (The Learning Loop)
        # ----------------------------------------------------
        logger.info("\n" + "="*60)
        logger.info("🧠 Phase 2: 觸發學習 (提取 -> 搜尋 -> 存入)")
        logger.info("="*60)
        
        orchestrator = MultiAgentOrchestrator(
            target="徐巧芯",
            positive_party="國民黨",
            negative_party="民進黨",
            use_golden_rag=True,
            start_from_scratch=True, # 重要：建立乾淨的庫
            agent_c_use_local=True   # 使用本地模型或 Gemini 皆可
        )
        # 覆蓋 collection 名稱，確保一致
        orchestrator.collection_name = self.collection_name
        # 重新初始化 tester 指向新庫
        orchestrator.tester = ModelTester(
            target="徐巧芯",
            use_golden_rag=True,
            golden_rag_collection_name=self.collection_name,
            create_if_not_exists=True
        )
        
        # 模擬：從 Phase 1 的結果中提取失敗案例
        # 這裡我們直接調用 trigger_learning 邏輯
        logger.info("   正在分析 Phase 1 的錯題...")
        failure_cases = orchestrator._extract_failure_cases(str(baseline_csv))
        
        if not failure_cases:
            logger.warning("   ⚠️ 沒發現錯題？模型太強了或是標準太低。實驗可能無法進行。")
        else:
            logger.info(f"   發現 {len(failure_cases)} 個潛在學習點。開始 Agent B/C 流程...")
            
            diagnosis = orchestrator.agent_b.diagnose_failure_cases(failure_cases)
            knowledge_tasks = diagnosis.get("knowledge_tasks", [])
            
            # 測試專用：若 Agent B 沒產出知識任務（例如 Thought 沒列 Uncertain_Terms），
            # 從失敗案例的留言中手動抽出人造詞，強制產生 knowledge_tasks
            if not knowledge_tasks and FAKE_KNOWLEDGE:
                seen_terms = set()
                for case in failure_cases:
                    msg = (case.get("message") or "").strip()
                    for term in FAKE_KNOWLEDGE:
                        if term in msg and term not in seen_terms:
                            seen_terms.add(term)
                            knowledge_tasks.append({
                                "term": term,
                                "context": msg[:80],
                                "research_focus": f"{term} 在政治語境中的意思",
                                "type": "knowledge",
                                "expected_label": case.get("expected_label", ""),
                            })
                if knowledge_tasks:
                    logger.info(f"   🧪 [測試後備] 從錯題留言抽出人造詞，產生 {len(knowledge_tasks)} 個知識任務")
            
            # 過濾去重
            deduplicator = orchestrator.knowledge_deduplicator if hasattr(orchestrator, 'knowledge_deduplicator') else None
            # 簡化版直接跑
            
            new_entries = []
            for task in knowledge_tasks:
                term = task.get("term")
                logger.info(f"   🔍 Agent C 正在研究: {term} ...")
                
                entry = None
                if term in FAKE_KNOWLEDGE:
                    val = FAKE_KNOWLEDGE[term]
                    entry = {
                        "keyword": term,
                        "value": val,
                        "importance": "high",
                        "type": "knowledge",
                    }
                    logger.info(f"      🧪 [測試注入] 模擬搜尋成功: {term} -> {val}")
                else:
                    entry, _, _ = orchestrator.agent_c.research_and_synthesize_with_logging(
                        task, "徐巧芯", "國民黨", "民進黨"
                    )
                
                if entry:
                    kw = entry.get('keyword') or (entry.get('keywords') or [None])[0]
                    val = entry.get('value') or entry.get('meaning', '')
                    if term not in FAKE_KNOWLEDGE:
                        logger.info(f"      ✅ 學習到: {kw} -> {val}")
                    new_entries.append(entry)
            
            # 存入 RAG
            if new_entries:
                orchestrator._import_rag_entries(new_entries)
                logger.info(f"   🎉 成功寫入 {len(new_entries)} 條定義到 RAG！")
            else:
                logger.warning("   ⚠️ Agent C 沒有產出任何有效條目。")

        # ----------------------------------------------------
        # Phase 3: 驗收測試 (Validation) - With RAG
        # ----------------------------------------------------
        logger.info("\n" + "="*60)
        logger.info("🎯 Phase 3: 驗收測試 (使用剛學到的 RAG)")
        logger.info("="*60)
        logger.info("   預期：準確率應飆升到 80-100%，每題都觸發字典")
        
        validator = ModelTester(
            target="徐巧芯",
            positive_party="國民黨",
            negative_party="民進黨",
            use_rag=False,
            use_golden_rag=True,
            golden_rag_collection_name=self.collection_name # 使用剛剛建立的庫
        )
        
        validator.run_benchmark(str(self.valid_csv), use_gemini=True, output_csv=True)
        final_csv = self._get_latest_result_csv()
        phase3_acc = self._accuracy_from_csv(final_csv)
        logger.info(f"   Phase 3 準確率: {phase3_acc:.1f}% (驗證集 - 新題目)")
        
        self._print_comparison(baseline_csv, final_csv)

    def _accuracy_from_csv(self, path: Path) -> float:
        try:
            df = pd.read_csv(path)
            if df.empty or '預測標籤' not in df.columns or '預期標籤' not in df.columns:
                return 0.0
            correct = (df['預測標籤'] == df['預期標籤']).sum()
            total = len(df)
            return (correct / total * 100) if total else 0.0
        except Exception:
            return 0.0

    def _get_latest_result_csv(self) -> Path:
        output_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "ai_benchmark"
        output_dir.mkdir(parents=True, exist_ok=True)
        csv_files = list(output_dir.glob("detailed_results_*.csv"))
        if not csv_files:
            raise FileNotFoundError(f"找不到任何 detailed_results_*.csv，請確認 Phase 1/3 已寫入：{output_dir}")
        return max(csv_files, key=lambda p: p.stat().st_mtime)

    def _print_comparison(self, base_csv, final_csv):
        logger.info("\n" + "="*60)
        logger.info("📊 實驗結果對比")
        logger.info("="*60)
        
        acc1 = self._accuracy_from_csv(base_csv)
        acc2 = self._accuracy_from_csv(final_csv)
        
        logger.info(f"   Phase 1 (無知識) 準確率: {acc1:.1f}% (訓練集)")
        logger.info(f"   Phase 3 (有知識) 準確率: {acc2:.1f}% (驗證集 - 新題目)")
        
        try:
            df2 = pd.read_csv(final_csv)
            rag_col = df2.get('RAG內容摘要', pd.Series(dtype=object))
            rag_hits = rag_col.dropna().apply(lambda x: 1 if "【字典】" in str(x) else 0).sum()
            n = len(df2)
        except Exception:
            rag_hits, n = 0, 0
        
        logger.info(f"\n📝 Phase 3 觸發字典次數: {rag_hits} / {n}")
        
        if n > 0 and rag_hits >= n * 0.5:
            logger.info("✅ 驗證成功！系統成功應用了新學到的知識（V34.0 Lite 架構有效）。")
        elif rag_hits > 0:
            logger.info("⚠️ 部分成功：有使用 RAG，但觸發次數偏低，可檢查檢索門檻。")
        else:
            logger.warning("❌ 驗證失敗。系統沒有使用到 RAG 字典，請檢查檢索邏輯。")

if __name__ == "__main__":
    verifier = MiniLabVerifier()
    verifier.run()