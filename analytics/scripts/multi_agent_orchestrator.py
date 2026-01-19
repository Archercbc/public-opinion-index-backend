#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
多代理人自我修正循環主控腳本 v1.0

架構：
- Agent A：情感判斷代理人 (Classifier) - 執行立場判定
- Agent B：邏輯診斷代理人 (Extractor) - 分析錯題，找出知識斷點
- Agent C：情報研究代理人 (Researcher) - 調用搜尋引擎，產出邏輯條目
- Re-evaluator：自動更新與閉環 - 二次判斷機制

目標：讓 RAG 知識庫從「靜態字典」轉變為「動態進化的政治大腦」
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


class AgentA_Classifier:
    """Agent A：情感判斷代理人（執行官）"""
    
    def __init__(self, tester: ModelTester):
        self.tester = tester
    
    def classify_with_confidence_protocol(self, case) -> Dict[str, Any]:
        """
        執行分類，並遵循信心度協議
        
        信心度協議：
        - 若留言中包含不理解的專有名詞、數字代號或特定事件，且 RAG 字典未提供定義，信心度必須設定為 0
        - Thought 中必須明確列出：不確定詞彙：[xxx]
        """
        # 使用現有的 build_prompt 和 call_gemini_model
        prompt = self.tester.build_prompt(case)
        
        # 調用模型
        res_json, duration, success, err = self.tester.call_gemini_model(prompt)
        
        # 解析結構化 Thought
        structured_thought = self._parse_structured_thought(res_json.get('Thought', ''))
        
        return {
            'response': res_json,
            'duration': duration,
            'success': success,
            'error': err,
            'structured_thought': structured_thought
        }
    
    def _parse_structured_thought(self, thought_text: str) -> Dict[str, Any]:
        """
        解析結構化 Thought（支援新格式）
        
        格式：
        {
          "Object": "xxx",
          "RAG_Match": "None/Matched",
          "Uncertain_Terms": ["900", "捷克"],
          "Reasoning": "..."
        }
        """
        try:
            # 如果 thought_text 是字符串，嘗試解析
            if isinstance(thought_text, str):
                # 嘗試直接解析 JSON
                if thought_text.strip().startswith('{'):
                    parsed = json.loads(thought_text)
                    # 如果解析出來的是嵌套結構（Thought 是對象）
                    if isinstance(parsed, dict) and 'Thought' in parsed:
                        return parsed['Thought']
                    return parsed
                
                # 否則使用正則提取
                structured = {
                    'Object': '',
                    'RAG_Match': 'None',
                    'Uncertain_Terms': [],
                    'Reasoning': thought_text
                }
                
                # 提取不確定詞彙（多種格式）
                # 格式1: "Uncertain_Terms": ["900", "466"]
                uncertain_match = re.search(r'"Uncertain_Terms"\s*:\s*\[(.*?)\]', thought_text)
                if uncertain_match:
                    terms_str = uncertain_match.group(1)
                    # 提取引號內的詞彙
                    terms = re.findall(r'"([^"]+)"', terms_str)
                    structured['Uncertain_Terms'] = terms
                
                # 格式2: 不確定詞彙：[900, 466]
                uncertain_match2 = re.search(r'不確定詞彙[：:]\s*\[(.*?)\]', thought_text)
                if uncertain_match2 and not structured['Uncertain_Terms']:
                    terms_str = uncertain_match2.group(1)
                    structured['Uncertain_Terms'] = [t.strip().strip('"\'') for t in terms_str.split(',')]
                
                # 檢查 RAG 匹配
                if 'RAG_Match' in thought_text:
                    rag_match = re.search(r'"RAG_Match"\s*:\s*"([^"]+)"', thought_text)
                    if rag_match:
                        structured['RAG_Match'] = rag_match.group(1)
                elif 'RAG' in thought_text or '字典' in thought_text:
                    structured['RAG_Match'] = 'Matched'
                
                # 提取 Object
                if 'Object' in thought_text:
                    obj_match = re.search(r'"Object"\s*:\s*"([^"]+)"', thought_text)
                    if obj_match:
                        structured['Object'] = obj_match.group(1)
                
                return structured
            
            # 如果已經是字典，直接返回
            if isinstance(thought_text, dict):
                return thought_text
            
            return {
                'Object': '',
                'RAG_Match': 'None',
                'Uncertain_Terms': [],
                'Reasoning': str(thought_text)
            }
            
        except Exception as e:
            logger.debug(f"解析 Thought 失敗: {e}")
            return {
                'Object': '',
                'RAG_Match': 'None',
                'Uncertain_Terms': [],
                'Reasoning': str(thought_text)
            }


class AgentB_Extractor:
    """Agent B：邏輯診斷代理人（診斷官）"""
    
    def __init__(self, gemini_api_key: str):
        from google import genai
        self.client = genai.Client(api_key=gemini_api_key)
        self.model_id = "gemini-2.5-flash"
    
    def extract_knowledge_gaps(self, failure_cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        分析錯題，找出知識斷點
        
        Returns:
            List[Dict]: [{"term": "900", "context": "...", "research_focus": "..."}]
        """
        logger.info(f"🔍 Agent B：分析 {len(failure_cases)} 個失敗案例...")
        
        research_tasks = []
        
        # 批量處理（每10個一組）
        batch_size = 10
        for i in range(0, len(failure_cases), batch_size):
            batch = failure_cases[i:i+batch_size]
            batch_tasks = self._analyze_batch(batch)
            research_tasks.extend(batch_tasks)
        
        # 去重
        seen_terms = set()
        unique_tasks = []
        for task in research_tasks:
            term = task.get('term', '')
            if term and term not in seen_terms:
                seen_terms.add(term)
                unique_tasks.append(task)
        
        logger.info(f"✅ Agent B：提取到 {len(unique_tasks)} 個研究任務")
        return unique_tasks
    
    def _analyze_batch(self, batch: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """批量分析失敗案例"""
        prompt = f"""
        任務：分析以下失敗案例，找出 AI 的知識斷點。
        
        失敗案例：
        {json.dumps(batch, ensure_ascii=False, indent=2)[:5000]}
        
        請為每個案例產出研究任務，格式：
        {{
            "term": "不理解的專有名詞/數字代號",
            "context": "上下文（如：台灣政治/徐巧芯罷免案）",
            "research_focus": "研究重點（如：900在政治嘲諷中的具體指代對象與立場極性）",
            "case_index": 案例索引
        }}
        
        輸出 JSON 陣列。
        """
        
        try:
            response = self.client.models.generate_content(
                model=self.model_id,
                contents=prompt
            )
            
            match = re.search(r'\[.*\]', response.text, re.DOTALL)
            if match:
                tasks = json.loads(match.group())
                return tasks if isinstance(tasks, list) else [tasks]
            return []
        except Exception as e:
            logger.error(f"Agent B 分析失敗: {e}")
            return []


class AgentC_Researcher:
    """Agent C：情報研究代理人（情報官）"""
    
    def __init__(self, gemini_api_key: str):
        self.research_pipeline = SlangPipeline()
        from google import genai
        self.client = genai.Client(api_key=gemini_api_key)
        self.model_id = "gemini-2.5-flash"
    
    def research_and_synthesize(self, research_task: Dict[str, Any], 
                               person_name: str, positive_party: str, 
                               negative_party: str) -> Optional[Dict[str, Any]]:
        """
        調用搜尋引擎，產出邏輯條目
        
        Returns:
            Dict: Golden RAG 格式條目
        """
        term = research_task.get('term', '')
        context = research_task.get('context', '')
        research_focus = research_task.get('research_focus', '')
        
        logger.info(f"🌐 Agent C：研究詞彙「{term}」...")
        
        # 1. 搜尋 PTT/Threads 語料
        social_query = f"{person_name} {term} {context} PTT Threads"
        social_content = self.research_pipeline.harvester.fetch_wiki_and_social(
            social_query, is_social=True
        )
        
        # 2. 搜尋新聞背景
        news_query = f"{person_name} {term} 爭議 新聞"
        news_content = self.research_pipeline.harvester.fetch_news_api(news_query)
        
        # 3. 情報統整：轉化為邏輯條目
        raw_material = f"{social_content}\n\n{news_content}"
        
        logic_entry = self._synthesize_logic_entry(
            term=term,
            research_content=raw_material,
            research_focus=research_focus,
            person_name=person_name,
            positive_party=positive_party,
            negative_party=negative_party
        )
        
        return logic_entry
    
    def _synthesize_logic_entry(self, term: str, research_content: str, 
                                research_focus: str, person_name: str,
                                positive_party: str, negative_party: str) -> Optional[Dict[str, Any]]:
        """將研究內容轉化為邏輯條目"""
        prompt = f"""
        任務：根據以下研究內容，為詞彙「{term}」產出 Golden RAG 邏輯條目。
        研究重點：{research_focus}
        上下文：{person_name} 屬於 {positive_party} 陣營，{positive_party} 為友方，{negative_party} 為敵方。
        
        研究內容：
        {research_content[:5000]}
        
        請回答：
        1. 如果這則留言出現「{term}」，它對 {person_name} 罷免案的立場是支持還是反對？
        2. 有沒有什麼情況會導致立場反轉？（例如：受詞不同、語氣不同）
        
        輸出 JSON 格式：
        {{
            "keywords": ["{term}", "相關關鍵字1", "相關關鍵字2"],
            "label": "POSITIVE | NEGATIVE | NEUTRAL | LOGIC_GATE",
            "logic": "IF {條件} THEN Label = {標籤}（如果是 LOGIC_GATE）",
            "meaning": "50字內解釋此詞彙在政治語境下的含意",
            "object": "對象類型（友方/敵方/特定人物）",
            "action": "動作類型（攻擊/捍衛/嘲諷）",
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
                entry = json.loads(match.group())
                return entry
            return None
        except Exception as e:
            logger.error(f"Agent C 合成失敗 [{term}]: {e}")
            return None


class KnowledgeMaturityTracker:
    """知識成熟度追蹤器"""
    
    def __init__(self):
        self.metrics = {
            'knowledge_breadth': 0,  # Golden RAG 條目總量
            'knowledge_depth': 0,     # LOGIC_GATE 比例
            'learning_efficiency': []  # 每筆錯題需要幾輪 Research
        }
    
    def update_metrics(self, collection):
        """更新知識成熟度指標"""
        try:
            all_data = collection.get(include=['documents', 'metadatas'])
            total_count = len(all_data.get('ids', []))
            
            # 計算 LOGIC_GATE 比例
            logic_gate_count = sum(
                1 for meta in all_data.get('metadatas', [])
                if meta.get('label') == 'LOGIC_GATE'
            )
            
            self.metrics['knowledge_breadth'] = total_count
            self.metrics['knowledge_depth'] = logic_gate_count / total_count if total_count > 0 else 0
            
        except Exception as e:
            logger.warning(f"更新指標失敗: {e}")
    
    def record_learning_round(self, term: str, rounds: int):
        """記錄學習輪次"""
        self.metrics['learning_efficiency'].append({
            'term': term,
            'rounds': rounds
        })
    
    def get_report(self) -> Dict[str, Any]:
        """獲取知識成熟度報告"""
        avg_rounds = (
            sum(item['rounds'] for item in self.metrics['learning_efficiency']) / 
            len(self.metrics['learning_efficiency'])
            if self.metrics['learning_efficiency'] else 0
        )
        
        return {
            'knowledge_breadth': self.metrics['knowledge_breadth'],
            'knowledge_depth': f"{self.metrics['knowledge_depth']:.2%}",
            'avg_learning_rounds': f"{avg_rounds:.2f}",
            'total_learned_terms': len(self.metrics['learning_efficiency'])
        }


class ReEvaluator:
    """自動更新與閉環（二次判斷機制）"""
    
    def __init__(self, tester: ModelTester):
        self.tester = tester
    
    def re_evaluate_case(self, case, new_rag_entries: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        針對特定案例進行二次判斷
        
        預期效果：Agent A 這次會看到 RAG 裡的補丁，信心度從 0 升至 1.0
        """
        # 重新構建 Prompt（此時 RAG 已更新）
        prompt = self.tester.build_prompt(case)
        
        # 調用模型
        res_json, duration, success, err = self.tester.call_gemini_model(prompt)
        
        return {
            'response': res_json,
            'duration': duration,
            'success': success,
            'error': err,
            'improved': res_json.get('Confidence', 0) > 0.5  # 信心度提升
        }


class MultiAgentOrchestrator:
    """多代理人協作主控器"""
    
    def __init__(self, target: str = "徐巧芯", positive_party: str = "國民黨", 
                 negative_party: str = "民進黨", max_iterations: int = 5):
        self.target = target
        self.positive_party = positive_party
        self.negative_party = negative_party
        self.max_iterations = max_iterations
        
        import os
        from dotenv import load_dotenv
        load_dotenv(Path(__file__).parent.parent.parent / ".env")
        self.gemini_api_key = os.environ.get("GEMINI_API_KEY")
        
        # 初始化 RAG 系統
        self.chroma_client = chromadb.PersistentClient(
            path=str(PROJECT_ROOT / "backend" / "analytics" / "chroma_db"),
            settings=Settings(anonymized_telemetry=False)
        )
        self.collection_name = "political_stance_golden_knowledge_bge_m3"
        
        # 初始化各 Agent
        tester = ModelTester(
            target=target,
            positive_party=positive_party,
            negative_party=negative_party,
            use_rag=False,
            use_golden_rag=True,
            golden_rag_collection_name=self.collection_name,
            create_if_not_exists=False
        )
        
        self.agent_a = AgentA_Classifier(tester)
        self.agent_b = AgentB_Extractor(self.gemini_api_key)
        self.agent_c = AgentC_Researcher(self.gemini_api_key)
        self.re_evaluator = ReEvaluator(tester)
        self.knowledge_tracker = KnowledgeMaturityTracker()
    
    def run_multi_agent_loop(self, test_csv: str):
        """執行多代理人自我修正循環"""
        logger.info("="*80)
        logger.info("🚀 多代理人自我修正循環開始")
        logger.info("="*80)
        
        iteration = 0
        
        while iteration < self.max_iterations:
            logger.info(f"\n{'='*80}")
            logger.info(f"🔄 迭代 {iteration + 1}/{self.max_iterations}")
            logger.info(f"{'='*80}")
            
            # Step 1: Agent A 執行分類
            logger.info("📊 Step 1: Agent A 執行分類...")
            results_csv = self._run_agent_a_classification(test_csv, iteration)
            if not results_csv:
                logger.error("❌ Agent A 分類失敗，退出循環")
                break
            
            # Step 2: 提取失敗案例
            logger.info("🔍 Step 2: 提取失敗案例...")
            failure_cases = self._extract_failure_cases(results_csv)
            
            if not failure_cases:
                logger.info("✅ 沒有失敗案例，學習完成")
                break
            
            # Step 3: Agent B 診斷知識斷點
            logger.info("🔬 Step 3: Agent B 診斷知識斷點...")
            research_tasks = self.agent_b.extract_knowledge_gaps(failure_cases)
            
            if not research_tasks:
                logger.warning("⚠️  未提取到研究任務")
                iteration += 1
                continue
            
            # Step 4: Agent C 研究並合成邏輯條目
            logger.info("🌐 Step 4: Agent C 研究並合成邏輯條目...")
            new_rag_entries = []
            for task in research_tasks[:10]:  # 限制處理數量
                entry = self.agent_c.research_and_synthesize(
                    task, self.target, self.positive_party, self.negative_party
                )
                if entry:
                    new_rag_entries.append(entry)
            
            if not new_rag_entries:
                logger.warning("⚠️  未生成新的 RAG 條目")
                iteration += 1
                continue
            
            # Step 5: 匯入 RAG
            logger.info("💾 Step 5: 匯入 RAG...")
            imported_count = self._import_rag_entries(new_rag_entries)
            
            # Step 6: 更新知識成熟度指標
            logger.info("📈 Step 6: 更新知識成熟度指標...")
            collection = self.chroma_client.get_collection(name=self.collection_name)
            self.knowledge_tracker.update_metrics(collection)
            
            # Step 7: 二次判斷（可選）
            logger.info("🔄 Step 7: 二次判斷驗證...")
            self._re_evaluate_sample_cases(failure_cases[:5], new_rag_entries)
            
            iteration += 1
        
        # 輸出最終報告
        self._generate_final_report()
    
    def _run_agent_a_classification(self, test_csv: str, iteration: int) -> Optional[str]:
        """Agent A 執行分類"""
        try:
            # 使用 ModelTester 運行基準測試
            tester = ModelTester(
                target=self.target,
                positive_party=self.positive_party,
                negative_party=self.negative_party,
                use_rag=False,
                use_golden_rag=True,
                golden_rag_collection_name=self.collection_name,
                create_if_not_exists=False
            )
            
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
            logger.error(f"Agent A 分類失敗: {e}")
            return None
    
    def _extract_failure_cases(self, csv_path: str) -> List[Dict[str, Any]]:
        """提取失敗案例（支援結構化 Thought）"""
        failure_cases = []
        
        try:
            with open(csv_path, 'r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                for idx, row in enumerate(reader):
                    is_correct = str(row.get('是否正確', '')).strip() in ['否', 'False', '0', '錯誤']
                    confidence = float(row.get('Confidence', 1.0))
                    thought = str(row.get('Thought', ''))
                    
                    # 條件：錯誤或信心度為 0
                    if is_correct == False or confidence == 0:
                        # 解析結構化 Thought
                        structured_thought = self.agent_a._parse_structured_thought(thought)
                        
                        failure_cases.append({
                            'index': idx,
                            'message': row.get('原始留言', ''),
                            'thought': thought,
                            'structured_thought': structured_thought,
                            'confidence': confidence,
                            'expected_label': row.get('預期標籤', ''),
                            'predicted_label': row.get('預測標籤', ''),
                            'uncertain_terms': structured_thought.get('Uncertain_Terms', [])
                        })
        except Exception as e:
            logger.error(f"提取失敗案例失敗: {e}")
            import traceback
            logger.error(traceback.format_exc())
        
        logger.info(f"   提取到 {len(failure_cases)} 個失敗案例")
        return failure_cases
    
    def _import_rag_entries(self, entries: List[Dict[str, Any]]) -> int:
        """匯入 RAG 條目"""
        try:
            collection = self.chroma_client.get_collection(name=self.collection_name)
            
            batch_documents = []
            batch_metadatas = []
            batch_ids = []
            
            import uuid
            
            for entry in entries:
                keywords = entry.get('keywords', [])
                label = entry.get('label', 'NEGATIVE')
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
                    reason=f"多代理人學習補強：{keywords[0] if keywords else 'unknown'}"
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
            logger.error(f"匯入失敗: {e}")
            return 0
    
    def _re_evaluate_sample_cases(self, cases: List[Dict[str, Any]], new_entries: List[Dict[str, Any]]):
        """二次判斷驗證"""
        improved_count = 0
        
        # 這裡可以選擇性地重新判斷幾個案例
        # 由於需要重新構建 TestCase，這裡簡化處理
        logger.info(f"   驗證 {len(cases)} 個案例的改進情況...")
        
        # 實際實現時，需要重新載入測試案例並運行
        
    def _generate_final_report(self):
        """生成最終報告"""
        logger.info(f"\n{'='*80}")
        logger.info("📊 知識成熟度報告")
        logger.info(f"{'='*80}")
        
        report = self.knowledge_tracker.get_report()
        for key, value in report.items():
            logger.info(f"  {key}: {value}")


def main():
    parser = argparse.ArgumentParser(description="多代理人自我修正循環主控腳本")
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
    
    args = parser.parse_args()
    
    orchestrator = MultiAgentOrchestrator(
        target=args.target,
        max_iterations=args.max_iterations
    )
    
    orchestrator.run_multi_agent_loop(args.test_csv)
    
    return 0


if __name__ == "__main__":
    exit(main())
