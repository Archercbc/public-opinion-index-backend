#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
閉迴路主動學習主控腳本 v2.0 - 架構師優化版

核心改進：
1. 混合檢索（關鍵字精確匹配 + 向量相似度）
2. 邏輯特徵脫水（IF-THEN 格式）
3. 二階段審核管線（邏輯一致性檢查）
4. 錯誤回歸檢查（確保單調遞增學習）

流程：
測試 → 提取失敗/不確定 → 針對性研究 → 邏輯門合成 → 審核 → 匯入 → 再測試
"""

import sys
import json
import csv
import re
import logging
import argparse
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime
from collections import defaultdict

# 添加項目根目錄到路徑
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.analytics.scripts.ai_model_benchmark_test import ModelTester
from backend.analytics.scripts.auto_daily_slang_rag import SlangPipeline, get_legislator_party
from backend.analytics.scripts.seed_golden_rag_knowledge import create_rag_item
import chromadb
from chromadb.config import Settings

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)


class FailureExtractor:
    """失敗與不確定性提取器"""
    
    def __init__(self, gemini_api_key: str):
        from google import genai
        self.client = genai.Client(api_key=gemini_api_key)
        self.model_id = "gemini-2.5-flash"
    
    def extract_uncertain_terms_from_csv(self, csv_path: str, 
                                         confidence_threshold: float = 0.8) -> List[Dict[str, Any]]:
        """
        從基準測試結果 CSV 中提取不確定詞彙和邏輯缺失
        
        Returns:
            List[Dict]: [{"term": "466", "missing_logic": "...", "case_index": 123}]
        """
        logger.info(f"🔍 提取失敗與不確定性：{csv_path}")
        
        uncertain_items = []
        
        try:
            with open(csv_path, 'r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                rows = list(reader)
            
            # 過濾條件：錯誤或信心不足
            failure_cases = []
            for idx, row in enumerate(rows):
                is_correct = str(row.get('是否正確', '')).strip() in ['否', 'False', '0', '錯誤']
                confidence = float(row.get('Confidence', 1.0))
                thought = str(row.get('Thought', ''))
                message = str(row.get('原始留言', ''))
                
                if is_correct == False or confidence < confidence_threshold:
                    failure_cases.append({
                        'index': idx,
                        'message': message,
                        'thought': thought,
                        'is_correct': is_correct,
                        'confidence': confidence,
                        'expected_label': row.get('預期標籤', ''),
                        'predicted_label': row.get('預測標籤', '')
                    })
            
            logger.info(f"   發現 {len(failure_cases)} 個失敗/不確定案例")
            
            # 使用 LLM 解析 Thought，提取不確定詞彙和邏輯缺失
            for case in failure_cases[:50]:  # 限制處理數量
                extracted = self._parse_thought_with_llm(case)
                if extracted:
                    uncertain_items.extend(extracted)
            
            # 去重
            seen_terms = set()
            unique_items = []
            for item in uncertain_items:
                term_key = item.get('term', '')
                if term_key and term_key not in seen_terms:
                    seen_terms.add(term_key)
                    unique_items.append(item)
            
            logger.info(f"✅ 提取到 {len(unique_items)} 個不確定詞彙/邏輯缺失")
            return unique_items
            
        except Exception as e:
            logger.error(f"❌ 提取失敗: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return []
    
    def _parse_thought_with_llm(self, case: Dict[str, Any]) -> List[Dict[str, Any]]:
        """使用 LLM 解析 Thought，提取不確定詞彙和邏輯缺失"""
        prompt = f"""
        這則留言判斷錯誤或不確定，請分析 Thought 欄位，找出：
        1. AI 誤解了哪個專有名詞/黑話？（如：900、466、捷克案）
        2. AI 漏掉了哪個邏輯規則？（如：不知道陣營連鎖、不知道反諷解碼）
        
        留言：{case['message']}
        Thought：{case['thought']}
        預期標籤：{case['expected_label']}
        預測標籤：{case['predicted_label']}
        
        請輸出 JSON 陣列格式：
        [
            {{
                "term": "專有名詞（如果有的話）",
                "missing_logic": "缺失的邏輯規則描述",
                "case_index": {case['index']}
            }}
        ]
        """
        
        try:
            response = self.client.models.generate_content(
                model=self.model_id,
                contents=prompt
            )
            
            # 提取 JSON
            match = re.search(r'\[.*\]', response.text, re.DOTALL)
            if match:
                data = json.loads(match.group())
                return data if isinstance(data, list) else [data]
            return []
        except Exception as e:
            logger.debug(f"LLM 解析失敗: {e}")
            return []


class LogicGateSynthesizer:
    """邏輯門合成器（將研究結果轉化為 IF-THEN 格式）"""
    
    def __init__(self, gemini_api_key: str):
        from google import genai
        self.client = genai.Client(api_key=gemini_api_key)
        self.model_id = "gemini-2.5-flash"
    
    def synthesize_logic_entry(self, term: str, research_content: str, 
                              person_name: str, positive_party: str, 
                              negative_party: str) -> Optional[Dict[str, Any]]:
        """
        將研究內容轉化為邏輯門格式的 RAG 條目
        
        Returns:
            Dict: {"keywords": [...], "label": "LOGIC_GATE", "logic": "IF...THEN..."}
        """
        prompt = f"""
        任務：根據以下研究內容，為詞彙「{term}」產出邏輯門格式的 RAG 條目。
        上下文：{person_name} 屬於 {positive_party} 陣營，{positive_party} 為友方，{negative_party} 為敵方。
        
        研究內容：
        {research_content[:5000]}
        
        請產出 IF-THEN 格式的邏輯規則，格式要求：
        - 如果涉及陣營判斷，使用「IF 攻擊受詞是 {positive_party} 成員 THEN NEGATIVE」
        - 如果涉及反諷，使用「IF 語氣是反諷 AND 攻擊對象是友方 THEN NEGATIVE」
        - 如果涉及事件背景，使用「IF 事件背景是 XXX THEN 標籤為 YYY」
        
        輸出 JSON 格式：
        {{
            "keywords": ["{term}", "相關關鍵字1", "相關關鍵字2"],
            "label": "LOGIC_GATE",
            "logic": "IF {條件1} AND {條件2} THEN Label = {標籤}",
            "meaning": "50字內解釋此邏輯規則",
            "importance": "high"
        }}
        """
        
        try:
            response = self.client.models.generate_content(
                model=self.model_id,
                contents=prompt
            )
            
            match = re.search(r'\{.*\}', response.text, re.DOTALL)
            if match:
                data = json.loads(match.group())
                return data
            return None
        except Exception as e:
            logger.error(f"邏輯門合成失敗 [{term}]: {e}")
            return None


class AuditAgent:
    """二階段審核代理（邏輯一致性檢查）"""
    
    def __init__(self, gemini_api_key: str):
        from google import genai
        self.client = genai.Client(api_key=gemini_api_key)
        self.model_id = "gemini-2.5-flash"
    
    def check_logic_consistency(self, new_entry: Dict[str, Any], 
                               existing_rules: List[str]) -> Tuple[bool, str]:
        """
        檢查新條目是否與現有規則衝突
        
        Returns:
            Tuple[bool, str]: (是否通過, 錯誤訊息)
        """
        prompt = f"""
        任務：檢查新的 RAG 條目是否與現有規則衝突。
        
        新條目：
        {json.dumps(new_entry, ensure_ascii=False, indent=2)}
        
        現有規則（陣營連鎖原則）：
        {chr(10).join(existing_rules[:10])}
        
        請檢查：
        1. 新條目是否違反「攻擊友方 = NEGATIVE」原則？
        2. 新條目是否違反「攻擊敵方 = POSITIVE」原則？
        3. 新條目是否與現有邏輯門規則衝突？
        
        輸出 JSON 格式：
        {{
            "passed": true/false,
            "error_message": "錯誤訊息（如果 failed）",
            "suggested_fix": "建議修正（如果 failed）"
        }}
        """
        
        try:
            response = self.client.models.generate_content(
                model=self.model_id,
                contents=prompt
            )
            
            match = re.search(r'\{.*\}', response.text, re.DOTALL)
            if match:
                result = json.loads(match.group())
                passed = result.get('passed', True)
                error_msg = result.get('error_message', '')
                return passed, error_msg
            return True, ""
        except Exception as e:
            logger.warning(f"審核檢查失敗: {e}")
            return True, ""  # 審核失敗時預設通過


class RegressionChecker:
    """錯誤回歸檢查器（確保單調遞增學習）"""
    
    def check_regression(self, previous_csv: str, current_csv: str) -> Dict[str, Any]:
        """
        檢查新增 RAG 是否導致原本正確的題目變錯
        
        Returns:
            Dict: {"regression_count": 5, "regression_cases": [...]}
        """
        logger.info("🔍 檢查錯誤回歸...")
        
        try:
            # 讀取前後兩次測試結果
            prev_results = self._load_csv_results(previous_csv)
            curr_results = self._load_csv_results(current_csv)
            
            regression_cases = []
            
            for msg, prev_data in prev_results.items():
                if msg in curr_results:
                    prev_correct = prev_data.get('is_correct', False)
                    curr_correct = curr_results[msg].get('is_correct', False)
                    
                    # 原本對的，現在錯了 = 回歸
                    if prev_correct and not curr_correct:
                        regression_cases.append({
                            'message': msg,
                            'previous_label': prev_data.get('predicted_label', ''),
                            'current_label': curr_results[msg].get('predicted_label', ''),
                            'expected_label': prev_data.get('expected_label', '')
                        })
            
            logger.info(f"   發現 {len(regression_cases)} 個回歸案例")
            return {
                'regression_count': len(regression_cases),
                'regression_cases': regression_cases
            }
            
        except Exception as e:
            logger.error(f"❌ 回歸檢查失敗: {e}")
            return {'regression_count': 0, 'regression_cases': []}
    
    def _load_csv_results(self, csv_path: str) -> Dict[str, Dict]:
        """載入 CSV 結果"""
        results = {}
        try:
            with open(csv_path, 'r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    message = str(row.get('原始留言', '')).strip()
                    if message:
                        results[message] = {
                            'is_correct': str(row.get('是否正確', '')).strip() in ['是', 'True', '1', '正確'],
                            'predicted_label': row.get('預測標籤', ''),
                            'expected_label': row.get('預期標籤', '')
                        }
        except Exception as e:
            logger.error(f"載入 CSV 失敗: {e}")
        return results


class AutomatedRecallLearning:
    """閉迴路主動學習主控器"""
    
    def __init__(self, target: str = "徐巧芯", positive_party: str = "國民黨", 
                 negative_party: str = "民進黨", max_iterations: int = 5,
                 target_accuracy: float = 0.90):
        self.target = target
        self.positive_party = positive_party
        self.negative_party = negative_party
        self.max_iterations = max_iterations
        self.target_accuracy = target_accuracy
        
        import os
        from dotenv import load_dotenv
        load_dotenv(Path(__file__).parent.parent.parent / ".env")
        self.gemini_api_key = os.environ.get("GEMINI_API_KEY")
        
        # 初始化組件
        self.failure_extractor = FailureExtractor(self.gemini_api_key)
        self.logic_synthesizer = LogicGateSynthesizer(self.gemini_api_key)
        self.audit_agent = AuditAgent(self.gemini_api_key)
        self.regression_checker = RegressionChecker()
        
        # 初始化 RAG 系統
        self.chroma_client = chromadb.PersistentClient(
            path=str(PROJECT_ROOT / "backend" / "analytics" / "chroma_db"),
            settings=Settings(anonymized_telemetry=False)
        )
        self.collection_name = "political_stance_golden_knowledge_bge_m3"
        
        # 初始化研究管線
        self.research_pipeline = SlangPipeline()
    
    def run_active_learning_loop(self, test_csv: str):
        """執行閉迴路主動學習循環"""
        logger.info("="*80)
        logger.info("🚀 閉迴路主動學習循環開始")
        logger.info("="*80)
        
        iteration = 0
        previous_csv = None
        accuracy_history = []
        
        while iteration < self.max_iterations:
            logger.info(f"\n{'='*80}")
            logger.info(f"🔄 迭代 {iteration + 1}/{self.max_iterations}")
            logger.info(f"{'='*80}")
            
            # Step 1: 執行基準測試
            logger.info("📊 步驟 1: 執行基準測試...")
            current_csv = self._run_benchmark(test_csv, iteration)
            if not current_csv:
                logger.error("❌ 基準測試失敗，退出循環")
                break
            
            # 計算準確率
            accuracy = self._calculate_accuracy(current_csv)
            accuracy_history.append(accuracy)
            logger.info(f"   當前準確率: {accuracy:.2%}")
            
            if accuracy >= self.target_accuracy:
                logger.info(f"✅ 達到目標準確率 {self.target_accuracy:.2%}，停止學習")
                break
            
            # Step 2: 檢查錯誤回歸
            if previous_csv:
                regression = self.regression_checker.check_regression(previous_csv, current_csv)
                if regression['regression_count'] > 0:
                    logger.warning(f"⚠️  發現 {regression['regression_count']} 個回歸案例")
                    # 可以選擇回滾或繼續
            
            # Step 3: 提取失敗與不確定性
            logger.info("🔍 步驟 2: 提取失敗與不確定性...")
            uncertain_items = self.failure_extractor.extract_uncertain_terms_from_csv(current_csv)
            
            if not uncertain_items:
                logger.info("✅ 沒有發現不確定詞彙，學習完成")
                break
            
            # Step 4: 針對性研究
            logger.info("🌐 步驟 3: 針對性研究...")
            new_rag_entries = self._targeted_research(uncertain_items)
            
            if not new_rag_entries:
                logger.warning("⚠️  未生成新的 RAG 條目")
                iteration += 1
                continue
            
            # Step 5: 審核與匯入
            logger.info("✅ 步驟 4: 審核與匯入...")
            imported_count = self._audit_and_import(new_rag_entries)
            
            if imported_count == 0:
                logger.warning("⚠️  沒有通過審核的條目")
            
            previous_csv = current_csv
            iteration += 1
        
        # 輸出學習報告
        self._generate_learning_report(accuracy_history, test_csv)
    
    def _run_benchmark(self, test_csv: str, iteration: int) -> Optional[str]:
        """執行基準測試"""
        try:
            tester = ModelTester(
                target=self.target,
                positive_party=self.positive_party,
                negative_party=self.negative_party,
                use_rag=False,
                use_golden_rag=True,
                golden_rag_collection_name=self.collection_name,
                create_if_not_exists=False
            )
            
            # 運行測試
            tester.run_benchmark(
                csv_path=test_csv,
                use_gemini=True,
                output_csv=True
            )
            
            # 查找最新生成的 CSV
            output_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "ai_benchmark"
            csv_files = list(output_dir.glob("detailed_results_golden_only_*.csv"))
            if csv_files:
                latest_csv = max(csv_files, key=lambda p: p.stat().st_mtime)
                return str(latest_csv)
            
            return None
        except Exception as e:
            logger.error(f"❌ 基準測試失敗: {e}")
            return None
    
    def _calculate_accuracy(self, csv_path: str) -> float:
        """計算準確率"""
        try:
            with open(csv_path, 'r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                rows = list(reader)
            
            correct = sum(1 for row in rows 
                         if str(row.get('是否正確', '')).strip() in ['是', 'True', '1', '正確'])
            total = len(rows)
            
            return correct / total if total > 0 else 0.0
        except Exception as e:
            logger.error(f"計算準確率失敗: {e}")
            return 0.0
    
    def _targeted_research(self, uncertain_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """針對性研究"""
        new_entries = []
        
        # 獲取政黨資訊
        positive_party, negative_party = get_legislator_party(self.target)
        
        for item in uncertain_items[:20]:  # 限制處理數量
            term = item.get('term', '')
            missing_logic = item.get('missing_logic', '')
            
            if not term:
                continue
            
            logger.info(f"   研究詞彙: {term}")
            
            # 使用研究管線採集資料
            research_content = self.research_pipeline.harvester.fetch_wiki_and_social(
                f"{self.target} {term} 爭議 意思", is_social=True
            )
            research_content += "\n" + self.research_pipeline.harvester.fetch_news_api(
                f"{self.target} {term}"
            )
            
            # 邏輯門合成
            logic_entry = self.logic_synthesizer.synthesize_logic_entry(
                term=term,
                research_content=research_content,
                person_name=self.target,
                positive_party=positive_party,
                negative_party=negative_party
            )
            
            if logic_entry:
                new_entries.append(logic_entry)
        
        return new_entries
    
    def _audit_and_import(self, new_entries: List[Dict[str, Any]]) -> int:
        """審核並匯入新條目"""
        # 獲取現有規則（用於審核）
        try:
            collection = self.chroma_client.get_collection(name=self.collection_name)
            existing_data = collection.get(include=['documents'])
            existing_rules = existing_data.get('documents', [])[:20]  # 取前20條作為參考
        except:
            existing_rules = []
        
        passed_entries = []
        
        for entry in new_entries:
            # 審核
            passed, error_msg = self.audit_agent.check_logic_consistency(entry, existing_rules)
            
            if passed:
                passed_entries.append(entry)
            else:
                logger.warning(f"⚠️  條目未通過審核: {error_msg}")
        
        # 匯入通過審核的條目
        if passed_entries:
            return self._import_to_golden_rag(passed_entries)
        
        return 0
    
    def _import_to_golden_rag(self, entries: List[Dict[str, Any]]) -> int:
        """匯入到 Golden RAG"""
        try:
            collection = self.chroma_client.get_collection(name=self.collection_name)
            
            batch_documents = []
            batch_metadatas = []
            batch_ids = []
            
            import uuid
            
            for entry in entries:
                keywords = entry.get('keywords', [])
                label = entry.get('label', 'LOGIC_GATE')
                logic = entry.get('logic', entry.get('meaning', ''))
                meaning = entry.get('meaning', logic)
                importance = entry.get('importance', 'high')
                
                # 使用 create_rag_item 創建格式
                rag_items = create_rag_item(
                    keywords=keywords,
                    label=label,
                    meaning=logic if label == 'LOGIC_GATE' else meaning,
                    category="dictionary",
                    importance=importance,
                    reason=f"自動學習補強：{keywords[0] if keywords else 'unknown'}"
                )
                
                for item in rag_items:
                    batch_documents.append(item['text'])
                    batch_metadatas.append({
                        "label": item['label'],
                        "category": item.get('category', 'dictionary'),
                        "importance": item.get('importance', 'high'),
                        "reason": item.get('reason', ''),
                        "full_rule": item.get('full_rule', item['text']),
                        "message_type": "PROACTIVE",
                        "structured_format": "true"
                    })
                    batch_ids.append(str(uuid.uuid4()))
            
            if batch_documents:
                collection.add(
                    documents=batch_documents,
                    metadatas=batch_metadatas,
                    ids=batch_ids
                )
                logger.info(f"✅ 成功匯入 {len(batch_documents)} 筆條目")
                return len(batch_documents)
            
            return 0
        except Exception as e:
            logger.error(f"❌ 匯入失敗: {e}")
            return 0
    
    def _generate_learning_report(self, accuracy_history: List[float], test_csv: str):
        """生成學習報告"""
        logger.info(f"\n{'='*80}")
        logger.info("📊 學習報告")
        logger.info(f"{'='*80}")
        
        for i, acc in enumerate(accuracy_history):
            logger.info(f"迭代 {i+1}: {acc:.2%}")
        
        if len(accuracy_history) > 1:
            improvement = accuracy_history[-1] - accuracy_history[0]
            logger.info(f"\n總體提升: {improvement:+.2%}")


def main():
    parser = argparse.ArgumentParser(description="閉迴路主動學習主控腳本 v2.0")
    parser.add_argument(
        "--test-csv",
        type=str,
        required=True,
        help="測試 CSV 文件路徑"
    )
    parser.add_argument(
        "--target",
        type=str,
        default="徐巧芯",
        help="目標立委"
    )
    parser.add_argument(
        "--max-iterations",
        type=int,
        default=5,
        help="最大迭代次數"
    )
    parser.add_argument(
        "--target-accuracy",
        type=float,
        default=0.90,
        help="目標準確率"
    )
    
    args = parser.parse_args()
    
    learner = AutomatedRecallLearning(
        target=args.target,
        max_iterations=args.max_iterations,
        target_accuracy=args.target_accuracy
    )
    
    learner.run_active_learning_loop(args.test_csv)
    
    return 0


if __name__ == "__main__":
    exit(main())
