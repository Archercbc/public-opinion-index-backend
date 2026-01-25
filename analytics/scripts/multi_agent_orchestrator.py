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
from pymongo import MongoClient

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
                # 移除 Markdown 代碼塊標記（如果有）
                text_cleaned = re.sub(r'```json\s*', '', thought_text)
                text_cleaned = re.sub(r'```\s*', '', text_cleaned)
                text_cleaned = text_cleaned.strip()
                
                # 嘗試直接解析 JSON
                if text_cleaned.startswith('{'):
                    try:
                        parsed = json.loads(text_cleaned)
                        # 如果解析出來的是嵌套結構（Thought 是對象）
                        if isinstance(parsed, dict) and 'Thought' in parsed:
                            return parsed['Thought']
                        return parsed
                    except json.JSONDecodeError:
                        # JSON 解析失敗，繼續使用正則提取
                        pass
                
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
    """Agent B：邏輯診斷代理人（診斷官）- 後設認知版本
    
    職責轉變：從「提取者」轉向「診斷者」
    - 任務 A (知識類)：有不懂的詞 → 產生搜尋關鍵字
    - 任務 B (邏輯類)：全都懂但判錯了 → 分析失敗原因（誤判受詞、沒聽出反諷等）
    - 任務 C (衝突解決)：寫出「邏輯補丁」
    """
    
    def __init__(self, gemini_api_key: Optional[str], target: str = "徐巧芯", 
                 positive_party: str = "國民黨", negative_party: str = "民進黨",
                 orchestrator=None, use_local_model: bool = False,
                 ollama_url: str = "http://localhost:11434",
                 qwen_model: str = "qwen2.5:14b"):
        self.target = target
        self.positive_party = positive_party
        self.negative_party = negative_party
        self.orchestrator = orchestrator
        self.use_local_model = use_local_model
        self.ollama_url = ollama_url
        self.qwen_model = qwen_model
        
        if use_local_model:
            # 使用本地 Qwen 模型
            logger.info(f"🤖 Agent B: 使用本地模型 {qwen_model}")
            self._check_ollama_service()
            self.client = None
            self.model_id = qwen_model
        else:
            # 使用 Gemini API
            from google import genai
            if not gemini_api_key:
                logger.error("Agent B: 未提供有效的 Gemini API key")
                self.client = None
            else:
                try:
                    self.client = genai.Client(api_key=gemini_api_key)
                except Exception as e:
                    logger.error(f"Agent B: 初始化 Gemini client 失敗: {e}")
                    self.client = None
            self.model_id = "gemini-2.5-flash-lite"
    
    def _check_ollama_service(self):
        """檢查 Ollama 服務是否可用"""
        try:
            import requests
            response = requests.get(f"{self.ollama_url}/api/tags", timeout=5)
            if response.status_code == 200:
                models = response.json().get('models', [])
                model_names = [m.get('name', '') for m in models]
                if self.qwen_model not in model_names:
                    logger.warning(f"⚠️  模型 {self.qwen_model} 未找到，可用模型：{model_names}")
                else:
                    logger.info(f"✅ 找到本地模型：{self.qwen_model}")
            else:
                raise Exception(f"Ollama 服務不可用：HTTP {response.status_code}")
        except Exception as e:
            raise Exception(f"無法連接到 Ollama 服務 ({self.ollama_url}): {e}")
    
    def diagnose_failure_cases(self, failure_cases: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        診斷失敗案例，分類為知識類、邏輯類、衝突解決類
        
        Returns:
            Dict: {
                "knowledge_tasks": [...],  # 有不懂的詞，需要搜尋
                "logic_tasks": [...],      # 邏輯失效，需要案例學習
                "conflict_tasks": [...]    # 衝突解決，需要邏輯補丁
            }
        """
        logger.info(f"🔍 Agent B：診斷 {len(failure_cases)} 個失敗案例...")
        
        # 分類失敗案例
        knowledge_cases = []  # 有 Uncertain_Terms
        logic_cases = []      # 沒有 Uncertain_Terms 但判錯
        
        for case in failure_cases:
            uncertain_terms = case.get('uncertain_terms', [])
            if uncertain_terms:
                knowledge_cases.append(case)
            else:
                logic_cases.append(case)
        
        logger.info(f"   📊 分類結果：")
        logger.info(f"      - 知識類（有不懂的詞）：{len(knowledge_cases)} 個")
        logger.info(f"      - 邏輯類（邏輯失效）：{len(logic_cases)} 個")
        
        result = {
            "knowledge_tasks": [],
            "logic_tasks": [],
            "conflict_tasks": []
        }
        
        # 任務 A：知識類 - 提取關鍵字並生成搜尋指令
        if knowledge_cases:
            logger.info(f"   🔬 任務 A：處理知識類案例...")
            result["knowledge_tasks"] = self._extract_knowledge_gaps(knowledge_cases)
        
        # 任務 B：邏輯類 - 分析失敗原因並生成案例學習任務
        if logic_cases:
            logger.info(f"   🔬 任務 B：處理邏輯類案例...")
            result["logic_tasks"] = self._diagnose_logic_failures(logic_cases)
        
        # 任務 C：衝突解決 - 分析衝突並生成邏輯補丁
        # （暫時合併到邏輯類中處理）
        
        return result
    
    def _extract_knowledge_gaps(self, failure_cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        任務 A：提取知識斷點（有不懂的詞）
        
        Returns:
            List[Dict]: [{"term": "900", "context": "...", "research_focus": "...", "type": "knowledge"}]
        """
        research_tasks = []
        
        # 如果 client 未初始化，直接從失敗案例中提取 Uncertain_Terms
        if not self.client and not self.use_local_model:
            logger.warning("⚠️  Agent B client 未初始化，直接從失敗案例提取 Uncertain_Terms")
            return self._extract_terms_from_failures(failure_cases)
        
        # 批量處理（每10個一組）
        batch_size = 10
        for i in range(0, len(failure_cases), batch_size):
            batch = failure_cases[i:i+batch_size]
            batch_tasks = self._analyze_batch(batch)
            research_tasks.extend(batch_tasks)
        
        # 如果 Agent B 分析失敗，回退到直接提取
        if not research_tasks:
            logger.warning("⚠️  Agent B 分析失敗，回退到直接提取 Uncertain_Terms")
            return self._extract_terms_from_failures(failure_cases)
        
        # 去重並添加 expected_label 和 type
        seen_terms = {}
        unique_tasks = []
        for task in research_tasks:
            term = task.get('term', '')
            if term and term not in seen_terms:
                seen_terms[term] = task
                task['type'] = 'knowledge'  # 標記為知識類
                unique_tasks.append(task)
        
        # 🔥 為每個 research_task 添加 expected_label（從 failure_cases 中提取）
        term_to_expected_labels = {}
        for case in failure_cases:
            uncertain_terms = case.get('uncertain_terms', [])
            expected_label = case.get('expected_label', '')
            if expected_label:
                for term in uncertain_terms:
                    if term not in term_to_expected_labels:
                        term_to_expected_labels[term] = []
                    term_to_expected_labels[term].append(expected_label)
        
        # 為每個 task 添加 expected_label（使用最常見的標籤）
        for task in unique_tasks:
            term = task.get('term', '')
            if term in term_to_expected_labels:
                labels = term_to_expected_labels[term]
                # 使用最常見的標籤
                from collections import Counter
                label_counts = Counter(labels)
                most_common_label = label_counts.most_common(1)[0][0]
                task['expected_label'] = most_common_label
                logger.debug(f"   詞彙「{term}」的預期標籤：{most_common_label}（出現 {label_counts[most_common_label]} 次）")
            else:
                # 如果找不到，設為空（Agent C 會自己判斷）
                task['expected_label'] = ''
        
        logger.info(f"   ✅ 提取到 {len(unique_tasks)} 個知識類研究任務")
        return unique_tasks
    
    def _diagnose_logic_failures(self, failure_cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        任務 B：診斷邏輯失效（沒有不懂的詞但判錯了）
        
        Returns:
            List[Dict]: [{"type": "logic", "case": {...}, "failure_reason": "...", "correct_logic": "..."}]
        """
        logic_tasks = []
        
        # 如果 client 未初始化，使用簡單模板
        if not self.client and not self.use_local_model:
            logger.warning("⚠️  Agent B client 未初始化，使用簡單模板生成邏輯任務")
            for case in failure_cases[:10]:  # 限制處理數量
                logic_tasks.append({
                    'type': 'logic',
                    'case': case,
                    'failure_reason': '需要分析失敗原因',
                    'correct_logic': f"正確標籤應為 {case.get('expected_label', '')}，但模型判為 {case.get('predicted_label', '')}"
                })
            return logic_tasks
        
        # 批量診斷邏輯失效
        batch_size = 5  # 邏輯診斷需要更詳細的分析，批次較小
        for i in range(0, min(len(failure_cases), 20), batch_size):  # 最多處理 20 個
            batch = failure_cases[i:i+batch_size]
            batch_tasks = self._analyze_logic_batch(batch)
            logic_tasks.extend(batch_tasks)
        
        logger.info(f"   ✅ 診斷到 {len(logic_tasks)} 個邏輯失效案例")
        return logic_tasks
    
    def _analyze_logic_batch(self, batch: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """批量分析邏輯失效案例"""
        batch_summary = []
        for case in batch:
            batch_summary.append({
                "原始留言": case.get('message', ''),
                "預期標籤": case.get('expected_label', ''),
                "預測標籤": case.get('predicted_label', ''),
                "信心度": case.get('confidence', 0),
                "思考過程": case.get('thought', '')
            })
        
        prompt = f"""
# Role: 政治輿情診斷專家 (Agent B - 邏輯診斷模式)

# Task: 分析 AI 判定錯誤的原因，產出「邏輯補丁」

# Input:
失敗案例（沒有不懂的詞，但判錯了）：
{json.dumps(batch_summary, ensure_ascii=False, indent=2)[:3000]}

目標對象：{self.target}罷免案
- 友方陣營：{self.positive_party}（被罷免方）
- 敵方陣營：{self.negative_party}（支持罷免方）

# 診斷任務：
請分析每個案例的失敗原因，可能的原因包括：
1. **誤判受詞**：模型誤判了留言攻擊或支持的對象（例如：攻擊范雲不代表支持徐巧芯）
2. **沒聽出反諷**：模型沒理解反諷語氣
3. **陣營連鎖失效**：模型誤用了「罵綠=挺藍」的規則
4. **上下文缺失**：模型沒考慮到回覆鏈或歷史背景
5. **邏輯補丁需求**：需要特殊的判斷條件（例如：范雲被攻擊不代表發言者支持徐巧芯）

# 邏輯補丁格式要求（必須簡潔，50 字內）：
邏輯補丁必須遵循以下格式：
```
對象：[受詞名稱] | 規則：[簡潔規則]
```

範例：
- 錯誤情境：模型認為「攻擊范雲 = POSITIVE」（因為范雲是綠營）
- 邏輯補丁：「對象：范雲 | 規則：攻擊范雲不等於支持國民黨」

**重要**：
- 補丁必須專注於「受詞偏差」，寫出「如果是罵 A，標籤應改為 B」
- 禁止長篇大論的檢討報告，只保留核心規則
- 格式必須是「對象：XXX | 規則：...」，總長度不超過 50 字

# Output (JSON):
{{
  "logic_tasks": [
    {{
      "case_index": 0,
      "diagnosis": "為什麼錯了（簡要說明）",
      "failure_reason": "失敗原因分類（誤判受詞/沒聽出反諷/陣營連鎖失效/上下文缺失/邏輯補丁需求）",
      "failure_details": "詳細說明為什麼會失敗",
      "correct_logic": "正確的邏輯鏈應該是什麼",
      "logic_patch": "注意：[描述錯誤情境]。正確判斷邏輯應為：[邏輯說明]。",
      "example_message": "原始留言",
      "expected_label": "預期標籤"
    }}
  ]
}}

輸出 JSON 格式（僅輸出 JSON，不要其他文字）：
"""
        
        try:
            if self.use_local_model:
                # 使用本地 Qwen 模型
                import requests
                payload = {
                    "model": self.qwen_model,
                    "prompt": prompt,
                    "stream": False,
                    "format": "json",
                    "options": {
                        "temperature": 0.0,
                        "num_predict": 2048,
                    }
                }
                response = requests.post(
                    f"{self.ollama_url}/api/generate",
                    json=payload,
                    timeout=300
                )
                response.raise_for_status()
                result = response.json()
                response_text = result.get('response', '').strip()
            else:
                # 使用 Gemini API
                if not self.client:
                    return []
                response = self.client.models.generate_content(
                    model=self.model_id,
                    contents=prompt
                )
                response_text = response.text.strip()
            
            # 解析 JSON
            logic_tasks = self._parse_logic_tasks(response_text)
            
            # 將 case_index 映射回實際的 case
            for task in logic_tasks:
                case_idx = task.get('case_index', 0)
                if 0 <= case_idx < len(batch):
                    task['case'] = batch[case_idx]
                    task['type'] = 'logic'
            
            return logic_tasks
            
        except Exception as e:
            logger.warning(f"⚠️  Agent B 邏輯診斷失敗: {e}")
            import traceback
            logger.debug(traceback.format_exc())
            return []
    
    def _parse_logic_tasks(self, response_text: str) -> List[Dict[str, Any]]:
        """解析邏輯任務的回應（支援 Markdown 代碼塊包裹的 JSON）"""
        try:
            # 1. 移除 Markdown 代碼塊標記
            text_cleaned = re.sub(r'```json\s*', '', response_text)
            text_cleaned = re.sub(r'```\s*', '', text_cleaned)
            text_cleaned = text_cleaned.strip()
            
            # 2. 嘗試直接解析清理後的文本
            try:
                parsed = json.loads(text_cleaned)
                if isinstance(parsed, dict) and 'logic_tasks' in parsed:
                    tasks = parsed.get('logic_tasks', [])
                    return tasks if isinstance(tasks, list) else [tasks]
            except json.JSONDecodeError:
                pass
            
            # 3. 使用正則表達式提取包含 "logic_tasks" 的 JSON 物件
            # 匹配從第一個 { 開始到對應的 } 結束（處理嵌套）
            # 先嘗試簡單匹配
            simple_pattern = r'\{[^{}]*"logic_tasks"[^{}]*\}'
            match = re.search(simple_pattern, text_cleaned, re.DOTALL)
            if match:
                try:
                    parsed = json.loads(match.group())
                    if isinstance(parsed, dict) and 'logic_tasks' in parsed:
                        tasks = parsed.get('logic_tasks', [])
                        return tasks if isinstance(tasks, list) else [tasks]
                except json.JSONDecodeError:
                    pass
            
            # 4. 嘗試匹配嵌套的 JSON 結構（更寬鬆的匹配）
            # 尋找包含 "logic_tasks" 的完整 JSON 物件
            nested_pattern = r'\{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*"logic_tasks"(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\}'
            nested_matches = re.findall(nested_pattern, text_cleaned, re.DOTALL)
            
            for match in nested_matches:
                try:
                    parsed = json.loads(match)
                    if isinstance(parsed, dict) and 'logic_tasks' in parsed:
                        tasks = parsed.get('logic_tasks', [])
                        return tasks if isinstance(tasks, list) else [tasks]
                except json.JSONDecodeError:
                    continue
            
            # 5. 如果以上都失敗，嘗試提取 logic_tasks 陣列本身
            array_pattern = r'"logic_tasks"\s*:\s*\[(?:[^\[\]]|\[[^\[\]]*\])*\]'
            array_match = re.search(array_pattern, text_cleaned, re.DOTALL)
            if array_match:
                try:
                    # 構建完整的 JSON 物件
                    json_str = '{' + array_match.group() + '}'
                    parsed = json.loads(json_str)
                    tasks = parsed.get('logic_tasks', [])
                    return tasks if isinstance(tasks, list) else [tasks]
                except json.JSONDecodeError:
                    pass
            
            logger.warning(f"⚠️  無法解析邏輯任務回應：{response_text[:200]}")
            logger.debug(f"   清理後的文本前500字元：{text_cleaned[:500]}")
            return []
        except Exception as e:
            logger.warning(f"❌ 解析邏輯任務錯誤：{e}")
            import traceback
            logger.debug(traceback.format_exc())
            return []
    
    def extract_knowledge_gaps(self, failure_cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        舊版接口：保持向後兼容，內部調用新的診斷方法
        """
        result = self.diagnose_failure_cases(failure_cases)
        return result.get("knowledge_tasks", [])
    
    def _extract_terms_from_failures(self, failure_cases: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """直接從失敗案例中提取 Uncertain_Terms（當 Agent B 無法使用時的備用方案）"""
        research_tasks = []
        seen_terms = set()
        
        # 🔥 情緒詞黑名單
        emotion_words = {"垃圾", "爛黨", "無能", "廢物", "白癡", "智障", "綠共", "綠圾", "塔綠班"}
        
        for case in failure_cases:
            uncertain_terms = case.get('uncertain_terms', [])
            message = case.get('message', '')
            expected_label = case.get('expected_label', '')
            
            # 🔥 限制每則留言最多提取 2 個關鍵詞
            extracted_count = 0
            for term in uncertain_terms:
                if extracted_count >= 2:
                    break
                    
                if not term or term in seen_terms:
                    continue
                
                # 🔥 過濾情緒詞
                if term in emotion_words:
                    logger.debug(f"   ⏭️  跳過情緒詞：{term}")
                    continue
                
                # 🔥 過濾完整句子（超過 10 字）
                if len(term) > 10:
                    logger.debug(f"   ⏭️  跳過完整句子：{term[:30]}...")
                    continue
                
                seen_terms.add(term)
                extracted_count += 1
                
                # 備用方案：使用簡單模板生成搜尋指令
                research_tasks.append({
                    'term': term,
                    'context': f"台灣政治/{self.target}罷免案（來自留言：{message[:50]}...）",
                    'research_focus': f"{term}在政治嘲諷中的具體指代對象與立場極性",
                    'news_queries': [f"{term} 爭議 新聞", f"{term} 意思 事件"],
                    'slang_queries': [f"{term} 意思 PTT", f"{term} 黑話"],
                    'case_index': case.get('index', 0),
                    'expected_label': expected_label  # 🔥 添加預期標籤
                })
        
        logger.info(f"✅ 直接提取到 {len(research_tasks)} 個研究任務（從 Uncertain_Terms，使用模板搜尋，已過濾情緒詞和完整句子）")
        return research_tasks
    
    def _analyze_batch(self, batch: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """批量分析失敗案例 - 政治意圖解碼器版本"""
        # 構建輸入資料
        batch_summary = []
        for case in batch:
            message = case.get('message', '')
            uncertain_terms = case.get('uncertain_terms', [])
            expected_label = case.get('expected_label', '')
            batch_summary.append({
                "原始留言": message,
                "困惑詞彙": uncertain_terms,
                "預期標籤": expected_label
            })
        
        prompt = f"""
# Role: 政治輿情診斷專家 (Agent B)

# Task: 分析 AI 判定錯誤的原因，並產出「搜尋指令」或「邏輯補丁」

# Input:
失敗案例：
{json.dumps(batch_summary, ensure_ascii=False, indent=2)[:4000]}

目標對象：{self.target}罷免案
- 友方陣營：{self.positive_party}（被罷免方）
- 敵方陣營：{self.negative_party}（支持罷免方）

# 診斷邏輯：

## 情境一：Agent A 有提供 Uncertain_Terms（困惑詞彙）

你的工作：**檢查這些詞是否真的是「黑話」**，並生成精確的搜尋指令。

### 🔥 關鍵字黑名單（禁止研究）
**嚴格禁止提取以下通用詞彙**，這些詞彙模型應該已經知道，不需要研究：
- **人名**：{self.target}、賴清德、柯文哲、侯友宜、黃國昌、王義川等所有政治人物姓名
- **政黨名**：{self.positive_party}、{self.negative_party}、民眾黨、時代力量、藍營、綠營、白營
- **通用動詞**：罷免、支持、反對、連署、簽名、投票、選舉
- **通用名詞**：罷免案、選舉、投票、連署書、政治、政黨、立委、議員
- **完整句子**：禁止將整句話（超過 10 個字）當作關鍵字
- **明顯的立場情緒詞**：垃圾、爛黨、無能、廢物、白癡、智障 等純情緒詞彙

### ✅ 只准提取以下類型的詞彙：
- **數字代號**：900、466、817、1450 等數字黑話
- **動植物代號**：青鳥、割草、塔綠班、冥浸洞 等代號
- **特定事件名稱**：捷克案、大姑案、賴皮寮 等具體事件
- **具備知識門檻的代號**：文總、凱達格蘭朝廷 等需要背景知識才能理解的詞彙

### 過濾規則：
1. 如果詞彙在「黑名單」中，**直接跳過**，不要生成 research_task
2. 如果詞彙是明顯的立場情緒詞，**直接跳過**
3. 每則留言最多提取 2 個關鍵詞，優先提取最具知識門檻的詞彙

### 搜尋指令生成原則：
- **新聞類**：關鍵字 + "爭議" + "事件" + "來源"。例如：「900 黑話 意思 爭議」
- **社群類**：關鍵字 + "意思" + "PTT" + "黑話" + "懶人包」。例如：「900 黑話 PTT 意思」
- **不要包含人名或政黨名**：搜尋指令中不要包含「{self.target}」、「{self.positive_party}」、「{self.negative_party}」等通用名詞

## 情境二：Agent A 沒有提供 Uncertain_Terms 但判定錯誤

你的工作：**進行「邏輯斷點分析」**，產出邏輯補丁。

### 邏輯補丁格式（必須簡潔，50 字內）：
```
對象：[受詞名稱] | 規則：[簡潔規則]
```

### 範例：
- 錯誤情境：模型認為「攻擊范雲 = POSITIVE」（因為范雲是綠營）
- 邏輯補丁：「對象：范雲 | 規則：攻擊范雲不等於支持國民黨」

**重要**：
- 補丁必須專注於「受詞偏差」，寫出「如果是罵 A，標籤應改為 B」
- 禁止長篇大論的檢討報告，只保留核心規則
- 格式必須是「對象：XXX | 規則：...」，總長度不超過 50 字

# Output (JSON):
{{
  "diagnosis": "為什麼錯了（簡要說明）",
  "research_tasks": [
    {{
      "term": "詞彙（僅限黑話，已過濾通用詞）",
      "context": "上下文",
      "research_focus": "研究重點",
      "news_queries": ["新聞搜尋關鍵字"],
      "slang_queries": ["社群搜尋關鍵字"]
    }}
  ],
  "logic_patch": "邏輯補丁（如果沒有 Uncertain_Terms 但判錯）"
}}

**重要提示**：
- 如果有 Uncertain_Terms，只輸出 research_tasks，logic_patch 為空字串
- 如果沒有 Uncertain_Terms 但判錯，只輸出 logic_patch，research_tasks 為空陣列
- 搜尋指令要精確但不過於狹窄，確保能找到相關資訊
- news_queries 和 slang_queries 各至少 1 個，最多 3 個

輸出 JSON 格式（僅輸出 JSON，不要其他文字）：
"""
        
        try:
            # 🔥 支持本地模型和 Gemini API
            if self.use_local_model:
                # 使用本地 Qwen 模型
                import requests
                payload = {
                    "model": self.qwen_model,
                    "prompt": prompt,
                    "stream": False,
                    "format": "json",
                    "options": {
                        "temperature": 0.0,
                        "num_predict": 2048,
                    }
                }
                response = requests.post(
                    f"{self.ollama_url}/api/generate",
                    json=payload,
                    timeout=300
                )
                response.raise_for_status()
                result = response.json()
                response_text = result.get('response', '').strip()
            elif not self.client:
                logger.error("Agent B: Gemini client 未初始化，跳過分析")
                return []
            else:
                # 使用 Gemini API
                # 添加重試機制（最多重試 3 次）
                max_retries = 3
                for attempt in range(max_retries):
                    try:
                        response = self.client.models.generate_content(
                            model=self.model_id,
                            contents=prompt
                        )
                        response_text = response.text.strip()
                        break
                    except Exception as retry_error:
                        error_msg = str(retry_error)
                        # 如果是 503 錯誤，等待後重試
                        if attempt < max_retries - 1 and ('503' in error_msg or 'overloaded' in error_msg.lower() or 'UNAVAILABLE' in error_msg):
                            wait_time = (attempt + 1) * 2  # 2秒、4秒、6秒
                            logger.warning(f"⚠️  Gemini API 過載，等待 {wait_time} 秒後重試 ({attempt + 1}/{max_retries})...")
                            import time
                            time.sleep(wait_time)
                            continue
                        # 最後一次嘗試或非 503 錯誤，拋出異常
                        raise retry_error
                else:
                    # 所有重試都失敗
                    return []
            
            # 解析 JSON（統一處理）
            text = response_text if self.use_local_model else text
            
            # 🔥 新的輸出格式：包含 diagnosis, research_tasks, logic_patch
            try:
                parsed = json.loads(text)
                # 如果包含 diagnosis 欄位，說明是新格式
                if isinstance(parsed, dict) and 'diagnosis' in parsed:
                    research_tasks = parsed.get('research_tasks', [])
                    # 如果有 research_tasks，返回它們
                    if research_tasks:
                        return research_tasks if isinstance(research_tasks, list) else [research_tasks]
                    # 如果沒有 research_tasks 但有 logic_patch，說明是邏輯類任務
                    # 這種情況應該在 _diagnose_logic_failures 中處理，這裡不應該出現
                    return []
            except:
                pass
            
            # 舊格式兼容：只包含 research_tasks
            match = re.search(r'\{{[^}}]*"research_tasks"[^}}]*\}}', text, re.DOTALL)
            if match:
                try:
                    parsed = json.loads(match.group())
                    tasks = parsed.get('research_tasks', [])
                    return tasks if isinstance(tasks, list) else [tasks]
                except:
                    pass
            
            # 再嘗試解析 JSON 陣列
            match = re.search(r'\[.*\]', text, re.DOTALL)
            if match:
                try:
                    tasks = json.loads(match.group())
                    # 如果是 research_tasks 格式，提取 tasks
                    if isinstance(tasks, dict) and 'research_tasks' in tasks:
                        tasks = tasks['research_tasks']
                    return tasks if isinstance(tasks, list) else [tasks]
                except:
                    pass
            
            # 嘗試直接解析整個文本
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict) and 'research_tasks' in parsed:
                    return parsed['research_tasks']
                elif isinstance(parsed, list):
                    return parsed
            except:
                pass
            
            logger.warning(f"⚠️  Agent B 輸出格式無法解析，原始輸出：{text[:200]}")
            return []
        except Exception as e:
            logger.error(f"Agent B 分析失敗: {e}")
            import traceback
            logger.debug(traceback.format_exc())
            return []


class AgentC_Researcher:
    """Agent C：情報研究代理人（情報官）
    
    職責：
    1. 知識類任務：搜尋詞彙背景，產出字典 RAG 條目
    2. 邏輯類任務：將邏輯失效案例轉化為案例 RAG 條目（CORRECT_EXAMPLE）
    """
    
    def __init__(self, gemini_api_key: Optional[str] = None, 
                 use_local_model: bool = True,  # 🔥 預設使用本地 Qwen2.5 14B
                 ollama_url: str = "http://localhost:11434",
                 qwen_model: str = "qwen2.5:14b"):
        self.research_pipeline = SlangPipeline()
        self.use_local_model = use_local_model
        self.ollama_url = ollama_url
        self.qwen_model = qwen_model
        
        if use_local_model:
            # 使用本地 Qwen2.5 14B 模型
            logger.info(f"🤖 Agent C: 使用本地模型 {qwen_model}")
            self._check_ollama_service()
            self.client = None  # 本地模型不需要 Gemini client
            self.model_id = qwen_model
        else:
            # 使用 Gemini API
            from google import genai
            if not gemini_api_key:
                logger.error("Agent C: 未提供有效的 Gemini API key")
                self.client = None
            else:
                try:
                    self.client = genai.Client(api_key=gemini_api_key)
                except Exception as e:
                    logger.error(f"Agent C: 初始化 Gemini client 失敗: {e}")
                    self.client = None
            self.model_id = "gemini-2.5-flash-lite"
    
    def _check_ollama_service(self):
        """檢查 Ollama 服務是否可用"""
        try:
            import requests
            response = requests.get(f"{self.ollama_url}/api/tags", timeout=5)
            if response.status_code == 200:
                models = response.json().get('models', [])
                model_names = [m.get('name', '') for m in models]
                if self.qwen_model not in model_names:
                    logger.warning(f"⚠️  模型 {self.qwen_model} 未找到，可用模型：{model_names}")
                    logger.info(f"💡 請執行：ollama pull {self.qwen_model}")
                else:
                    logger.info(f"✅ 找到本地模型：{self.qwen_model}")
            else:
                raise Exception(f"Ollama 服務不可用：HTTP {response.status_code}")
        except Exception as e:
            raise Exception(f"無法連接到 Ollama 服務 ({self.ollama_url}): {e}")
    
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
        
        # 🔥 優先使用 Agent B 提供的精確搜尋指令
        news_queries = research_task.get('news_queries', [])
        slang_queries = research_task.get('slang_queries', [])
        
        # 如果沒有提供精確搜尋指令，回退到模板方案
        if not news_queries or not slang_queries:
            logger.info(f"   使用模板搜尋（Agent B 未提供精確指令）")
            news_queries = [f"{person_name} {term} 爭議 新聞"]
            slang_queries = [f"{person_name} {term} {context} PTT Threads"]
        else:
            logger.info(f"   ✅ 使用 Agent B 提供的精確搜尋指令")
            logger.info(f"   新聞搜尋：{news_queries}")
            logger.info(f"   社群搜尋：{slang_queries}")
        
        # 🔥 V30.0：分類搜尋，分別處理維基百科、新聞、PTT（無長度限制）
        
        # 1. 搜尋維基百科（用於介紹人物/事件）
        wiki_content = ""
        wiki_queries = slang_queries[:2] if slang_queries else [f"{person_name} {term} 維基百科"]
        for query in wiki_queries:
            content = self.research_pipeline.harvester.fetch_wiki_and_social(
                query, is_social=False  # 🔥 維基百科模式
            )
            if content:
                wiki_content += f"\n\n【維基百科搜尋：{query}】\n{content}"
        
        # 2. 搜尋新聞（用於介紹人物/事件）
        news_content = ""
        for query in news_queries:
            content = self.research_pipeline.harvester.fetch_news_api(query)
            if content:
                news_content += f"\n\n【新聞搜尋：{query}】\n{content}"
        
        # 3. 搜尋 PTT/Threads（用於介紹人物/事件）
        social_content = ""
        for query in slang_queries:
            content = self.research_pipeline.harvester.fetch_wiki_and_social(
                query, is_social=True  # 🔥 社群模式
            )
            if content:
                social_content += f"\n\n【PTT/Threads 搜尋：{query}】\n{content}"
        
        # 4. 情報統整：分類標示三個來源
        raw_material = f"""
## 【維基百科】人物/事件介紹
{wiki_content if wiki_content else "（無維基百科資料）"}

## 【新聞】人物/事件介紹
{news_content if news_content else "（無新聞資料）"}

## 【PTT/Threads】人物/事件介紹
{social_content if social_content else "（無社群討論資料）"}
"""
        
        # 🔥 如果使用本地模型，不需要限制 token（本地模型可以處理更長的內容）
        # 如果使用 Gemini API，限制在 5000 字元內以避免 token 爆炸
        if not self.use_local_model:
            if len(raw_material) > 5000:
                raw_material = raw_material[:5000]
                logger.info(f"   ⚠️  內容過長，已截斷至 5000 字元（Gemini API 限制）")
        else:
            logger.info(f"   ✅ 使用本地模型，無 token 限制（內容長度：{len(raw_material)} 字元）")
        
        # 🔥 從 research_task 中獲取 expected_label
        expected_label = research_task.get('expected_label', '')
        
        logic_entry = self._synthesize_logic_entry(
            term=term,
            research_content=raw_material,
            research_focus=research_focus,
            person_name=person_name,
            positive_party=positive_party,
            negative_party=negative_party,
            expected_label=expected_label  # 🔥 傳遞預期標籤
        )
        
        return logic_entry
    
    def synthesize_case_example(self, logic_task: Dict[str, Any], 
                               person_name: str, positive_party: str, 
                               negative_party: str) -> Optional[Dict[str, Any]]:
        """
        將邏輯失效案例轉化為案例 RAG 條目（FEW_SHOT_EXAMPLE 類型）
        
        Args:
            logic_task: 來自 Agent B 的邏輯任務，包含：
                - case: 失敗案例
                - failure_reason: 失敗原因
                - correct_logic: 正確的邏輯鏈
                - logic_patch: 邏輯補丁（必須）
        
        Returns:
            Dict: FEW_SHOT_EXAMPLE 類型的 RAG 條目
        """
        case = logic_task.get('case', {})
        message = case.get('message', '')
        expected_label = case.get('expected_label', '')
        failure_reason = logic_task.get('failure_reason', '')
        correct_logic = logic_task.get('correct_logic', '')
        logic_patch = logic_task.get('logic_patch', '')
        diagnosis = logic_task.get('diagnosis', failure_reason)
        
        logger.info(f"📝 Agent C：將邏輯失效案例轉化為案例 RAG 條目...")
        logger.info(f"   留言：{message[:50]}...")
        logger.info(f"   診斷：{diagnosis}")
        
        # 🔥 使用 logic_patch 作為核心內容（如果沒有則使用 correct_logic）
        patch_text = logic_patch if logic_patch else correct_logic
        
        # 🔥 V30.0：精簡補丁內容，限制在 50 字內，只保留關鍵規則
        # 從長篇診斷中提取核心規則（格式：如果是罵 A，標籤應改為 B）
        simplified_patch = self._extract_core_rule(patch_text, message, expected_label)
        
        # 構建案例 RAG 條目（添加適用對象標籤，防止過度擬合）
        keywords = self._extract_keywords_from_message(message)
        
        # 提取適用對象（從關鍵字中分離出人名/政黨名）
        applicable_objects = []
        common_names = [
            "徐巧芯", "賴清德", "柯文哲", "侯友宜", "黃國昌", "王義川", "蔡英文", "馬英九",
            "范雲", "鄭麗文", "文總", "國民黨", "民進黨", "民眾黨", "時代力量"
        ]
        for name in common_names:
            if name in message:
                applicable_objects.append(name)
        
        # 🔥 V30.0：優化格式為「對象：XXX | 規則：...」（限制在 50 字內）
        objects_str = "、".join(applicable_objects) if applicable_objects else "通用"
        # 格式：【邏輯判例】對象：范雲 | 規則：攻擊范雲不等於支持國民黨
        document_text = f"【邏輯判例】對象：{objects_str} | 規則：{simplified_patch}"
        
        # 構建 RAG 條目（使用 FEW_SHOT_EXAMPLE 類型，包含適用對象）
        rag_entry = {
            "keywords": keywords,
            "label": expected_label,
            "meaning": simplified_patch,  # 🔥 V30.0：只保留精簡規則，不包含長篇診斷
            "object": objects_str,  # 🔥 適用對象標籤
            "action": "邏輯修正",
            "importance": "high",
            "type": "FEW_SHOT_EXAMPLE",  # 🔥 標記為 Few-shot 案例類型
            "example_message": message,
            "diagnosis": diagnosis,  # 保留完整診斷用於日誌
            "failure_reason": failure_reason,
            "correct_logic": correct_logic,
            "logic_patch": simplified_patch,  # 🔥 使用精簡版本
            "applicable_objects": applicable_objects  # 🔥 適用對象列表（用於檢索時過濾）
        }
        
        logger.info(f"   ✅ 成功生成案例 RAG 條目（FEW_SHOT_EXAMPLE）")
        return rag_entry
    
    def _extract_core_rule(self, patch_text: str, message: str, expected_label: str) -> str:
        """
        從長篇補丁中提取核心規則（限制在 50 字內）
        
        格式：如果是罵 A，標籤應改為 B
        範例：攻擊范雲不等於支持國民黨
        """
        # 如果補丁已經很簡短（50 字內），直接返回
        if len(patch_text) <= 50:
            return patch_text
        
        # 嘗試從補丁中提取核心規則
        # 尋找「如果是...則...」或「攻擊...不等於...」等模式
        import re
        
        # 模式1：如果是罵 A，標籤應改為 B
        pattern1 = r'如果是[^，,。]+，[^，,。]*標籤[^，,。]*[改為|應為|是]([^，,。]+)'
        match1 = re.search(pattern1, patch_text)
        if match1:
            rule = match1.group(0)
            if len(rule) <= 50:
                return rule
        
        # 模式2：攻擊 A 不等於 B
        pattern2 = r'攻擊[^，,。]+不等於[^，,。]+'
        match2 = re.search(pattern2, patch_text)
        if match2:
            rule = match2.group(0)
            if len(rule) <= 50:
                return rule
        
        # 模式3：提取「正確判斷邏輯應為」後面的內容
        pattern3 = r'正確判斷邏輯應為[：:]([^，,。]+)'
        match3 = re.search(pattern3, patch_text)
        if match3:
            rule = match3.group(1).strip()
            if len(rule) <= 50:
                return rule
        
        # 如果都找不到，截取前 50 字
        return patch_text[:50] + "..."
    
    def _extract_keywords_from_message(self, message: str) -> List[str]:
        """從留言中提取關鍵字和適用對象（用於案例 RAG，防止過度擬合）"""
        keywords = []
        applicable_objects = []
        
        if message:
            # 提取適用對象（人名、政黨名）
            import re
            # 常見政治人物和政黨名（簡化版本，實際可以更完整）
            common_names = [
                "徐巧芯", "賴清德", "柯文哲", "侯友宜", "黃國昌", "王義川", "蔡英文", "馬英九",
                "范雲", "鄭麗文", "文總", "國民黨", "民進黨", "民眾黨", "時代力量"
            ]
            
            for name in common_names:
                if name in message:
                    applicable_objects.append(name)
            
            # 提取關鍵詞（使用留言的前 30 字作為關鍵字）
            keyword = message[:30].strip()
            if keyword:
                keywords.append(keyword)
        
        # 如果找到適用對象，將其加入關鍵字（用於檢索時過濾）
        if applicable_objects:
            keywords.extend(applicable_objects)
        
        return keywords if keywords else ["案例"]
    
    def research_and_synthesize_with_logging(self, research_task: Dict[str, Any], 
                                            person_name: str, positive_party: str, 
                                            negative_party: str) -> Tuple[Optional[Dict[str, Any]], str, str]:
        """
        調用搜尋引擎，產出邏輯條目（帶記錄功能）
        
        Returns:
            Tuple: (邏輯條目, prompt, research_content)
        """
        term = research_task.get('term', '')
        context = research_task.get('context', '')
        research_focus = research_task.get('research_focus', '')
        
        logger.info(f"🌐 Agent C：研究詞彙「{term}」...")
        
        # 🔥 優先使用 Agent B 提供的精確搜尋指令
        news_queries = research_task.get('news_queries', [])
        slang_queries = research_task.get('slang_queries', [])
        
        # 如果沒有提供精確搜尋指令，回退到模板方案
        if not news_queries or not slang_queries:
            logger.info(f"   使用模板搜尋（Agent B 未提供精確指令）")
            news_queries = [f"{person_name} {term} 爭議 新聞"]
            slang_queries = [f"{person_name} {term} {context} PTT Threads"]
        else:
            logger.info(f"   ✅ 使用 Agent B 提供的精確搜尋指令")
            logger.info(f"   新聞搜尋：{news_queries}")
            logger.info(f"   社群搜尋：{slang_queries}")
        
        # 🔥 V30.0：分類搜尋，分別處理維基百科、新聞、PTT（無長度限制）
        
        # 1. 搜尋維基百科（用於介紹人物/事件）
        wiki_content = ""
        wiki_queries = slang_queries[:2] if slang_queries else [f"{person_name} {term} 維基百科"]
        for query in wiki_queries:
            content = self.research_pipeline.harvester.fetch_wiki_and_social(
                query, is_social=False  # 🔥 維基百科模式
            )
            if content:
                wiki_content += f"\n\n【維基百科搜尋：{query}】\n{content}"
        
        # 2. 搜尋新聞（用於介紹人物/事件）
        news_content = ""
        for query in news_queries:
            content = self.research_pipeline.harvester.fetch_news_api(query)
            if content:
                news_content += f"\n\n【新聞搜尋：{query}】\n{content}"
        
        # 3. 搜尋 PTT/Threads（用於介紹人物/事件）
        social_content = ""
        for query in slang_queries:
            content = self.research_pipeline.harvester.fetch_wiki_and_social(
                query, is_social=True  # 🔥 社群模式
            )
            if content:
                social_content += f"\n\n【PTT/Threads 搜尋：{query}】\n{content}"
        
        # 4. 情報統整：分類標示三個來源
        raw_material = f"""
## 【維基百科】人物/事件介紹
{wiki_content if wiki_content else "（無維基百科資料）"}

## 【新聞】人物/事件介紹
{news_content if news_content else "（無新聞資料）"}

## 【PTT/Threads】人物/事件介紹
{social_content if social_content else "（無社群討論資料）"}
"""
        
        logger.info(f"   ✅ 搜尋完成（維基百科：{len(wiki_content)} 字元，新聞：{len(news_content)} 字元，PTT/Threads：{len(social_content)} 字元，總計：{len(raw_material)} 字元）")
        
        # 🔥 從 research_task 中獲取 expected_label
        expected_label = research_task.get('expected_label', '')
        
        # 🔥 構建 prompt（用於記錄）
        prompt = self._build_synthesis_prompt(
            term=term,
            research_content=raw_material,
            research_focus=research_focus,
            person_name=person_name,
            positive_party=positive_party,
            negative_party=negative_party,
            expected_label=expected_label  # 🔥 傳遞預期標籤
        )
        
        # 🔥 從 research_task 中獲取 expected_label
        expected_label = research_task.get('expected_label', '')
        
        logic_entry = self._synthesize_logic_entry(
            term=term,
            research_content=raw_material,
            research_focus=research_focus,
            person_name=person_name,
            positive_party=positive_party,
            negative_party=negative_party,
            expected_label=expected_label  # 🔥 傳遞預期標籤
        )
        
        return logic_entry, prompt, raw_material
    
    def _build_synthesis_prompt(self, term: str, research_content: str, 
                               research_focus: str, person_name: str,
                               positive_party: str, negative_party: str,
                               expected_label: str = '') -> str:
        """構建 Agent C 的 synthesis prompt（用於記錄）"""
        
        # 🔥 如果有預期標籤，在 prompt 中明確告知
        label_instruction = ""
        if expected_label:
            label_instruction = f"\n⚠️ **標籤要求**：標籤欄位必須使用「{expected_label}」，這是測試數據的預期標籤，不要自行判斷。"
        
        # 🔥 衝突處理邏輯：矛盾識別指令
        conflict_detection_instruction = """
⚠️ **重要：矛盾識別規則**
在分析研究內容時，請特別注意是否存在「嚴重對立的立場解讀」：

1. **矛盾檢測**：如果搜尋結果中同時存在：
   - 支持 {positive_party} 的正面解讀
   - 攻擊 {positive_party} 的負面解讀
   - 或對同一事件有截然不同的立場詮釋

2. **強制LOGIC_GATE**：如果檢測到嚴重對立，必須：
   - 將 label 設為 "LOGIC_GATE"
   - 在 logic 欄位中明確列出雙方的「攻擊受詞」和判斷條件
   - 避免RAG變成單一立場的偏見庫

3. **範例**：
   - 「捷克案」可能同時有「洩密」和「公開透明」兩種解讀
   - 此時應設為 LOGIC_GATE，並說明：攻擊 {positive_party} 時為 NEGATIVE，攻擊 {negative_party} 時為 POSITIVE

4. **單一立場確認**：只有在研究內容明確指向單一立場時，才使用 POSITIVE 或 NEGATIVE
""".format(positive_party=positive_party, negative_party=negative_party)
        
        # 🔥 邏輯脫水原則說明
        logic_dehydration_instruction = f"""
#### 【🔥 邏輯脫水原則（禁止存入特定言論）】
**BAD（錯誤範例）**：
- ❌ {{"keyword": "{person_name}", "logic": "支持者用來反擊{negative_party}，判定為 POSITIVE"}} 
  → 這會導致所有提到{person_name}的留言都變 POSITIVE，這是錯誤的教條
- ❌ {{"keyword": "一般的法搞不死柯", "logic": "攻擊柯文哲，判定為 NEGATIVE"}}
  → 這是特定言論，不是邏輯規則，會干擾模型對類似結構但不同對象言論的判斷

**GOOD（正確範例）**：
- ✅ {{"keyword": "900", "logic": "IF 攻擊 900 THEN NEGATIVE; IF 支持 900 THEN POSITIVE"}}
  → 這是對象中立的邏輯，可以根據受詞動態判斷
- ✅ {{"keyword": "捷克案", "logic": "IF 攻擊 {positive_party} 洩密 THEN NEGATIVE; IF 支持 {positive_party} 公開透明 THEN POSITIVE"}}
  → 明確列出攻擊受詞和判斷條件

**必須遵守的規則**：
1. **禁止存入通用名詞**：不要將人名、政黨名、通用動詞當作關鍵字
2. **禁止存入完整句子**：不要將特定言論（如「一般的法搞不死柯」）當作關鍵字
3. **必須是邏輯元組**：logic 欄位必須包含「IF...THEN...」的條件判斷，明確列出攻擊受詞
4. **對象中立**：邏輯規則應該能夠根據留言的實際受詞（攻擊誰、支持誰）動態判斷
"""
        
        if self.use_local_model:
            prompt = f"""你是一位台灣政治分析專家。根據以下**分類研究內容**，為詞彙「{term}」產出 Golden RAG 邏輯條目。

研究重點：{research_focus}
上下文：{person_name} 屬於 {positive_party} 陣營，{positive_party} 為友方，{negative_party} 為敵方。

**研究內容（已分類）**：
{research_content[:5000]}

**重要**：研究內容已按來源分類（維基百科、新聞、PTT/Threads），請分別理解每個來源的資訊：
- **維基百科**：用於了解人物/事件的基本背景和事實
- **新聞**：用於了解人物/事件的爭議和時事脈絡
- **PTT/Threads**：用於了解網路社群對人物/事件的討論和黑話用法

{conflict_detection_instruction}
{logic_dehydration_instruction}
{label_instruction}

請嚴格按照以下 JSON 格式輸出，不要輸出任何其他文字：
{{
  "keywords": ["{term}", "相關詞1", "相關詞2"],
  "label": "{expected_label if expected_label else 'POSITIVE/NEGATIVE/LOGIC_GATE'}",
  "meaning": "詞彙的具體含義和指代對象",
  "logic": "如果是 LOGIC_GATE，這裡是邏輯規則（需列出雙方的攻擊受詞和判斷條件，格式：IF 攻擊/支持 [受詞] THEN [標籤]）",
  "importance": "high/medium/low",
  "conflict_detected": true/false,
  "conflict_details": "如果檢測到矛盾，說明雙方的立場差異"
}}"""
        else:
            prompt = f"""你是一位台灣政治分析專家。根據以下**分類研究內容**，為詞彙「{term}」產出 Golden RAG 邏輯條目。

研究重點：{research_focus}
上下文：{person_name} 屬於 {positive_party} 陣營，{positive_party} 為友方，{negative_party} 為敵方。

**研究內容（已分類）**：
{research_content[:3000]}

**重要**：研究內容已按來源分類（維基百科、新聞、PTT/Threads），請分別理解每個來源的資訊：
- **維基百科**：用於了解人物/事件的基本背景和事實
- **新聞**：用於了解人物/事件的爭議和時事脈絡
- **PTT/Threads**：用於了解網路社群對人物/事件的討論和黑話用法

{conflict_detection_instruction}
{logic_dehydration_instruction}
{label_instruction}

請嚴格按照以下 JSON 格式輸出，不要輸出任何其他文字：
{{
  "keywords": ["{term}", "相關詞1", "相關詞2"],
  "label": "{expected_label if expected_label else 'POSITIVE/NEGATIVE/LOGIC_GATE'}",
  "meaning": "詞彙的具體含義和指代對象",
  "logic": "如果是 LOGIC_GATE，這裡是邏輯規則（需列出雙方的攻擊受詞和判斷條件，格式：IF 攻擊/支持 [受詞] THEN [標籤]）",
  "importance": "high/medium/low",
  "conflict_detected": true/false,
  "conflict_details": "如果檢測到矛盾，說明雙方的立場差異"
}}"""
        return prompt
    
    def _synthesize_logic_entry(self, term: str, research_content: str, 
                                research_focus: str, person_name: str,
                                positive_party: str, negative_party: str,
                                expected_label: str = '') -> Optional[Dict[str, Any]]:
        """將研究內容轉化為邏輯條目（帶重試機制）"""
        
        # 🔥 如果有預期標籤，在 prompt 中明確告知 Agent C 使用該標籤
        label_instruction = ""
        if expected_label:
            label_instruction = f"""
⚠️ **重要：標籤繼承規則**
根據測試數據，當留言包含「{term}」時，預期標籤為「{expected_label}」。
你必須使用此標籤，不要自行判斷。你的任務是：
1. 理解為什麼這個標籤是正確的（根據研究內容）
2. 生成合適的 meaning、object、action 欄位
3. 如果需要條件判斷，使用 LOGIC_GATE 類型，但最終標籤必須符合預期

預期標籤：{expected_label}
"""
        else:
            label_instruction = """
⚠️ **標籤判斷規則**
如果這則留言出現「{term}」，請判斷它對 {person_name} 罷免案的立場是支持還是反對。
如果有複雜情況會導致立場反轉，使用 LOGIC_GATE 類型。
"""
        
        # 🔥 衝突處理邏輯：矛盾識別指令
        conflict_detection_instruction = f"""
⚠️ **重要：矛盾識別規則**
在分析研究內容時，請特別注意是否存在「嚴重對立的立場解讀」：

1. **矛盾檢測**：如果搜尋結果中同時存在：
   - 支持 {positive_party} 的正面解讀
   - 攻擊 {positive_party} 的負面解讀
   - 或對同一事件有截然不同的立場詮釋

2. **強制LOGIC_GATE**：如果檢測到嚴重對立，必須：
   - 將 label 設為 "LOGIC_GATE"（即使有預期標籤，也要優先考慮邏輯衝突）
   - 在 logic 欄位中明確列出雙方的「攻擊受詞」和判斷條件
   - 避免RAG變成單一立場的偏見庫

3. **範例**：
   - 「捷克案」可能同時有「洩密」和「公開透明」兩種解讀
   - 此時應設為 LOGIC_GATE，並說明：攻擊 {positive_party} 時為 NEGATIVE，攻擊 {negative_party} 時為 POSITIVE

4. **單一立場確認**：只有在研究內容明確指向單一立場時，才使用 POSITIVE 或 NEGATIVE
"""
        
        # 🔥 根據使用的模型調整 prompt
        if self.use_local_model:
            # Qwen2.5 14B 專用 prompt：強調只輸出 JSON，不要額外文字
            prompt = f"""你是一位台灣政治分析專家。根據以下**分類研究內容**，為詞彙「{term}」產出 Golden RAG 邏輯條目。

研究重點：{research_focus}
上下文：{person_name} 屬於 {positive_party} 陣營，{positive_party} 為友方，{negative_party} 為敵方。

**研究內容（已分類）**：
{research_content}

**重要**：研究內容已按來源分類（維基百科、新聞、PTT/Threads），請分別理解每個來源的資訊：
- **維基百科**：用於了解人物/事件的基本背景和事實
- **新聞**：用於了解人物/事件的爭議和時事脈絡
- **PTT/Threads**：用於了解網路社群對人物/事件的討論和黑話用法

{conflict_detection_instruction}
{label_instruction}

#### 【🔥 事實定義 + 對象極性原則（禁止通用邏輯）】
**RAG 的職責是「提供知識」，讓 Agent A 負責「根據知識判斷」**

**BAD（錯誤範例 - 過於空泛的邏輯）**：
- ❌ {{"keyword": "文總", "logic": "IF 支持國民黨 THEN Label = POSITIVE ELSE Label = NEGATIVE"}}
  → 這是廢話邏輯，沒有提供任何知識，只是重複了模型本來就知道的分類規則
- ❌ {{"keyword": "{person_name}", "logic": "支持者用來反擊{negative_party}，判定為 POSITIVE"}} 
  → 這會導致所有提到{person_name}的留言都變 POSITIVE，這是錯誤的教條
- ❌ {{"keyword": "一般的法搞不死柯", "logic": "攻擊柯文哲，判定為 NEGATIVE"}}
  → 這是特定言論，不是邏輯規則，會干擾模型對類似結構但不同對象言論的判斷

**GOOD（正確範例 - 事實定義 + 對象極性）**：
- ✅ {{"keyword": "文總", "meaning": "中華文化總會，指國民黨相關的文化組織。若攻擊此對象，通常代表對國民黨不滿。", "object": "國民黨相關組織", "action": "攻擊此對象表示對國民黨不滿"}}
  → 提供事實定義（文總是什麼）+ 對象極性（攻擊此對象的意義）
- ✅ {{"keyword": "900", "meaning": "數字代號，指特定政治人物或事件。需根據上下文判斷具體指代對象。", "object": "需根據上下文判斷", "action": "需根據攻擊/支持的對象判斷立場"}}
  → 提供事實定義（900 是什麼）+ 說明需要根據上下文判斷
- ✅ {{"keyword": "凱達格蘭朝廷", "meaning": "指民進黨執政當局，源自凱達格蘭大道（總統府所在地）。若攻擊此對象，通常代表對執政黨不滿。", "object": "民進黨執政當局", "action": "攻擊此對象表示對執政黨不滿"}}
  → 提供事實定義（凱達格蘭朝廷是什麼）+ 對象極性（攻擊此對象的意義）

**必須遵守的規則**：
1. **禁止存入通用名詞**：不要將人名、政黨名、通用動詞當作關鍵字
2. **禁止存入完整句子**：不要將特定言論（如「一般的法搞不死柯」）當作關鍵字
3. **禁止通用邏輯**：不要產出「IF 支持 X THEN Y」這種廢話邏輯，這只是重複分類規則
4. **必須是事實定義 + 對象極性**：
   - meaning 欄位：提供詞彙的具體含義和指代對象（事實定義）
   - object 欄位：說明該詞彙指代的對象（如：民進黨執政當局、國民黨相關組織）
   - action 欄位：說明攻擊/支持此對象的意義（對象極性）
5. **讓 Agent A 負責判斷**：RAG 只提供知識，不提供分類規則。Agent A 會根據 meaning、object、action 自行判斷立場

⚠️ 重要：請嚴格遵守以下格式要求：
- 僅輸出 JSON 格式，不要任何額外文字
- 不要包含 Markdown 代碼塊標記（如 ```json 或 ```）
- 不要添加解釋、說明或註釋
- 直接輸出純 JSON 物件
{"- 標籤欄位必須使用「" + expected_label + "」（這是測試數據的預期標籤）" if expected_label else ""}

輸出格式（嚴格遵守 - 事實定義 + 對象極性）：
{{
    "keywords": ["{term}", "相關關鍵字1", "相關關鍵字2"],
    "label": "{expected_label if expected_label else 'POSITIVE | NEGATIVE | NEUTRAL'}",
    "meaning": "50字內解釋此詞彙在政治語境下的具體含義和指代對象（事實定義）",
    "object": "該詞彙指代的對象（如：民進黨執政當局、國民黨相關組織、特定人物）",
    "action": "攻擊/支持此對象的意義（對象極性，如：攻擊此對象表示對執政黨不滿）",
    "importance": "high"
}}

⚠️ **重要**：
- 不要使用 LOGIC_GATE 類型，除非該詞彙確實存在嚴重對立的解讀
- 不要產出「IF 支持 X THEN Y」這種通用邏輯，這只是重複分類規則
- meaning、object、action 必須提供具體的事實定義和對象極性，讓 Agent A 自行判斷

現在請直接輸出 JSON（不要任何額外文字）："""
        else:
            # Gemini API 專用 prompt
            prompt = f"""
任務：根據以下**分類研究內容**，為詞彙「{term}」產出 Golden RAG 邏輯條目。
研究重點：{research_focus}
上下文：{person_name} 屬於 {positive_party} 陣營，{positive_party} 為友方，{negative_party} 為敵方。

**研究內容（已分類）**：
{research_content[:5000]}

**重要**：研究內容已按來源分類（維基百科、新聞、PTT/Threads），請分別理解每個來源的資訊：
- **維基百科**：用於了解人物/事件的基本背景和事實
- **新聞**：用於了解人物/事件的爭議和時事脈絡
- **PTT/Threads**：用於了解網路社群對人物/事件的討論和黑話用法

{conflict_detection_instruction}
{label_instruction}

#### 【🔥 事實定義 + 對象極性原則（禁止通用邏輯）】
**RAG 的職責是「提供知識」，讓 Agent A 負責「根據知識判斷」**

**BAD（錯誤範例 - 過於空泛的邏輯）**：
- ❌ {{"keyword": "文總", "logic": "IF 支持國民黨 THEN Label = POSITIVE ELSE Label = NEGATIVE"}}
  → 這是廢話邏輯，沒有提供任何知識，只是重複了模型本來就知道的分類規則

**GOOD（正確範例 - 事實定義 + 對象極性）**：
- ✅ {{"keyword": "文總", "meaning": "中華文化總會，指國民黨相關的文化組織。若攻擊此對象，通常代表對國民黨不滿。", "object": "國民黨相關組織", "action": "攻擊此對象表示對國民黨不滿"}}
  → 提供事實定義（文總是什麼）+ 對象極性（攻擊此對象的意義）

**必須遵守的規則**：
1. **禁止通用邏輯**：不要產出「IF 支持 X THEN Y」這種廢話邏輯，這只是重複分類規則
2. **必須是事實定義 + 對象極性**：
   - meaning 欄位：提供詞彙的具體含義和指代對象（事實定義）
   - object 欄位：說明該詞彙指代的對象（如：民進黨執政當局、國民黨相關組織）
   - action 欄位：說明攻擊/支持此對象的意義（對象極性）
3. **讓 Agent A 負責判斷**：RAG 只提供知識，不提供分類規則

{("⚠️ **標籤要求**：標籤欄位必須使用「" + expected_label + "」，這是測試數據的預期標籤，不要自行判斷。") if expected_label else ("請回答：" + chr(10) + "1. 如果這則留言出現「" + term + "」，它對 " + person_name + " 罷免案的立場是支持還是反對？" + chr(10) + "2. 有沒有什麼情況會導致立場反轉？（例如：受詞不同、語氣不同）")}

輸出 JSON 格式（事實定義 + 對象極性）：
{{
    "keywords": ["{term}", "相關關鍵字1", "相關關鍵字2"],
    "label": "{expected_label if expected_label else 'POSITIVE | NEGATIVE | NEUTRAL'}",
    "meaning": "50字內解釋此詞彙在政治語境下的具體含義和指代對象（事實定義）",
    "object": "該詞彙指代的對象（如：民進黨執政當局、國民黨相關組織、特定人物）",
    "action": "攻擊/支持此對象的意義（對象極性，如：攻擊此對象表示對執政黨不滿）",
    "importance": "high"
}}

⚠️ **重要**：
- 不要使用 LOGIC_GATE 類型，除非該詞彙確實存在嚴重對立的解讀
- 不要產出「IF 支持 X THEN Y」這種通用邏輯，這只是重複分類規則
- meaning、object、action 必須提供具體的事實定義和對象極性，讓 Agent A 自行判斷
"""
        
        if self.use_local_model:
            # 使用本地 Qwen2.5 14B 模型
            return self._synthesize_with_qwen(prompt, term)
        else:
            # 使用 Gemini API
            if not self.client:
                logger.error("Agent C: Gemini client 未初始化，跳過研究")
                return None
            
            # 🔥 添加重試機制（最多重試 5 次，處理 503 錯誤）
            max_retries = 5
            for attempt in range(max_retries):
                try:
                    response = self.client.models.generate_content(
                        model=self.model_id,
                        contents=prompt
                    )
                    
                    match = re.search(r'\{.*\}', response.text, re.DOTALL)
                    if match:
                        entry = json.loads(match.group())
                        logger.info(f"   ✅ Agent C 成功合成 RAG 條目：{term}")
                        return entry
                    logger.warning(f"   ⚠️  Agent C 輸出格式無法解析：{term}")
                    return None
                    
                except Exception as retry_error:
                    error_msg = str(retry_error)
                    error_str = str(retry_error)
                    
                    # 檢查是否為可重試的錯誤（503、429、服務過載）
                    is_retryable_error = (
                        '503' in error_msg or 
                        '429' in error_msg or
                        'RESOURCE_EXHAUSTED' in error_msg or
                        'Resource exhausted' in error_msg or
                        'UNAVAILABLE' in error_msg or 
                        'overloaded' in error_msg.lower() or
                        'Service Unavailable' in error_msg or
                        'Too Many Requests' in error_msg
                    )
                    
                    if attempt < max_retries - 1 and is_retryable_error:
                        # 可重試錯誤：指數退避（2秒、4秒、8秒、16秒、32秒）
                        wait_time = min(2 ** attempt, 30)  # 最多等待 30 秒
                        error_type = "429" if '429' in error_msg or 'RESOURCE_EXHAUSTED' in error_msg else "503"
                        logger.warning(
                            f"   ⚠️  Gemini API 過載（{error_type}），等待 {wait_time} 秒後重試 "
                            f"({attempt + 1}/{max_retries})..."
                        )
                        import time
                        time.sleep(wait_time)
                        continue
                    else:
                        # 其他錯誤或最後一次嘗試失敗
                        if attempt == max_retries - 1:
                            logger.error(f"Agent C 合成失敗 [{term}]（已重試 {max_retries} 次）: {error_str}")
                        else:
                            logger.warning(f"Agent C 合成失敗 [{term}]（嘗試 {attempt + 1}/{max_retries}）: {error_str}")
                        return None
            
            return None
    
    def _synthesize_with_qwen(self, prompt: str, term: str) -> Optional[Dict[str, Any]]:
        """使用本地 Qwen2.5 14B 模型合成邏輯條目（改進的 JSON 解析）"""
        try:
            import requests
            
            payload = {
                "model": self.qwen_model,
                "prompt": prompt,
                "stream": False,
                "temperature": 0.0,  # 與 Gemini 保持一致
                "options": {
                    "num_predict": 1024,  # 限制輸出長度，避免生成過多額外文字
                }
            }
            
            response = requests.post(
                f"{self.ollama_url}/api/generate",
                json=payload,
                timeout=300  # 5 分鐘超時
            )
            response.raise_for_status()
            result = response.json()
            text = result.get('response', '').strip()
            
            # 🔥 改進的 JSON 解析邏輯（多層次嘗試）
            # 1. 先嘗試直接解析整個文本（如果已經是純 JSON）
            try:
                entry = json.loads(text)
                if 'keywords' in entry and 'label' in entry:
                    logger.info(f"   ✅ Agent C (Qwen2.5 14B) 成功合成 RAG 條目：{term}")
                    return entry
            except json.JSONDecodeError:
                pass
            
            # 2. 移除 Markdown 代碼塊標記
            text_cleaned = re.sub(r'```json\s*', '', text)
            text_cleaned = re.sub(r'```\s*', '', text_cleaned)
            text_cleaned = text_cleaned.strip()
            
            # 3. 嘗試解析清理後的文本
            try:
                entry = json.loads(text_cleaned)
                if 'keywords' in entry and 'label' in entry:
                    logger.info(f"   ✅ Agent C (Qwen2.5 14B) 成功合成 RAG 條目：{term}")
                    return entry
            except json.JSONDecodeError:
                pass
            
            # 4. 使用正則表達式提取第一個完整的 JSON 物件
            # 匹配從第一個 { 開始到對應的 } 結束（處理嵌套）
            json_pattern = r'\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}'
            matches = re.findall(json_pattern, text_cleaned, re.DOTALL)
            
            for match in matches:
                try:
                    entry = json.loads(match)
                    # 驗證是否包含必要欄位
                    if 'keywords' in entry and 'label' in entry:
                        logger.info(f"   ✅ Agent C (Qwen2.5 14B) 成功合成 RAG 條目：{term}")
                        return entry
                except json.JSONDecodeError:
                    continue
            
            # 5. 如果以上都失敗，嘗試更寬鬆的匹配（匹配嵌套的 JSON）
            nested_json_pattern = r'\{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\}'
            nested_matches = re.findall(nested_json_pattern, text_cleaned, re.DOTALL)
            
            for match in nested_matches:
                try:
                    entry = json.loads(match)
                    if 'keywords' in entry and 'label' in entry:
                        logger.info(f"   ✅ Agent C (Qwen2.5 14B) 成功合成 RAG 條目：{term}")
                        return entry
                except json.JSONDecodeError:
                    continue
            
            # 所有解析嘗試都失敗
            logger.warning(f"   ⚠️  Agent C (Qwen2.5 14B) 輸出格式無法解析：{term}")
            logger.debug(f"   原始輸出前500字元：{text[:500]}")
            return None
            
        except Exception as e:
            logger.error(f"Agent C (Qwen2.5 14B) 合成失敗 [{term}]: {e}")
            import traceback
            logger.debug(traceback.format_exc())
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


class AgentInteractionLogger:
    """Agent 交互記錄器 - 記錄 A、B、C 三個 Agent 的輸入和輸出"""
    
    def __init__(self):
        self.logs = {
            'iterations': [],
            'metadata': {
                'created_at': datetime.now().isoformat(),
                'total_iterations': 0
            }
        }
    
    def log_agent_a(self, iteration: int, case: Dict[str, Any], 
                   prompt: str, response: Dict[str, Any], duration: float):
        """記錄 Agent A 的輸入和輸出"""
        if len(self.logs['iterations']) <= iteration:
            self.logs['iterations'].append({
                'iteration': iteration + 1,
                'agent_a': [],
                'agent_b': None,
                'agent_c': []
            })
        
        self.logs['iterations'][iteration]['agent_a'].append({
            'input': {
                'case': case,
                'prompt': prompt[:2000] if len(prompt) > 2000 else prompt  # 限制長度避免過大
            },
            'output': {
                'response': response.get('response', {}),
                'duration': duration,
                'success': response.get('success', False),
                'label': response.get('response', {}).get('Label', ''),
                'confidence': response.get('response', {}).get('Confidence', 0),
                'uncertain_terms': response.get('structured_thought', {}).get('Uncertain_Terms', []),
                'structured_thought': response.get('structured_thought', {})
            }
        })
    
    def log_agent_b(self, iteration: int, input_cases: List[Dict[str, Any]], 
                   prompt: str, output_tasks: List[Dict[str, Any]]):
        """記錄 Agent B 的輸入和輸出"""
        if len(self.logs['iterations']) <= iteration:
            self.logs['iterations'].append({
                'iteration': iteration + 1,
                'agent_a': [],
                'agent_b': None,
                'agent_c': []
            })
        
        self.logs['iterations'][iteration]['agent_b'] = {
            'input': {
                'failure_cases': input_cases,
                'prompt': prompt[:3000] if len(prompt) > 3000 else prompt  # 限制長度
            },
            'output': {
                'research_tasks': output_tasks,
                'task_count': len(output_tasks)
            }
        }
    
    def log_agent_c(self, iteration: int, task: Dict[str, Any], 
                   prompt: str, output_entry: Optional[Dict[str, Any]], 
                   research_content: str = ""):
        """記錄 Agent C 的輸入和輸出"""
        if len(self.logs['iterations']) <= iteration:
            self.logs['iterations'].append({
                'iteration': iteration + 1,
                'agent_a': [],
                'agent_b': None,
                'agent_c': []
            })
        
        self.logs['iterations'][iteration]['agent_c'].append({
            'input': {
                'research_task': task,
                'prompt': prompt[:3000] if len(prompt) > 3000 else prompt,  # 限制長度
                'research_content_length': len(research_content),
                'research_content_preview': research_content[:500] if research_content else ""  # 預覽前500字
            },
            'output': {
                'rag_entry': output_entry,
                'success': output_entry is not None
            }
        })
    
    def save(self, output_path: Path):
        """保存記錄到 JSON 文件"""
        self.logs['metadata']['total_iterations'] = len(self.logs['iterations'])
        output_path.parent.mkdir(parents=True, exist_ok=True)
        
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(self.logs, f, ensure_ascii=False, indent=2)
        
        logger.info(f"📝 Agent 交互記錄已保存至：{output_path}")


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
    
    def __init__(self, target: str = "徐巧芯", positive_party: Optional[str] = None, 
                 negative_party: Optional[str] = None, max_iterations: int = 5,
                 use_golden_rag: bool = True, start_from_scratch: bool = False,
                 agent_c_use_local: bool = False, agent_c_ollama_url: str = "http://localhost:11434",
                 agent_c_qwen_model: str = "qwen2.5:14b", 
                 agent_b_use_local: bool = False, agent_b_ollama_url: str = "http://localhost:11434",
                 agent_b_qwen_model: str = "qwen2.5:14b",
                 token_tracker=None):
        """
        Args:
            target: 目標立委名稱（會從 MongoDB 查詢該立委的政黨資訊）
            positive_party: 正面陣營（如果為 None，會從 MongoDB 查詢）
            negative_party: 負面陣營（如果為 None，預設為 "民主進步黨"）
            max_iterations: 最大迭代次數
            use_golden_rag: 是否使用 Golden RAG（預設 True）
            start_from_scratch: 是否從零開始學習（預設 False）
                             如果為 True，會創建新的 collection 並從空知識庫開始
            agent_c_use_local: Agent C 是否使用本地 Qwen2.5 14B 模型（預設 False，使用 Gemini API）
            agent_c_ollama_url: Ollama 服務 URL（預設：http://localhost:11434）
            agent_c_qwen_model: Qwen 模型名稱（預設：qwen2.5:14b）
        """
        self.target = target
        
        # 從 MongoDB 獲取立委資訊
        legislator_info = self._get_legislator_info_from_mongodb(target)
        
        if legislator_info:
            # 使用 MongoDB 中的 party 作為 positive_party
            self.positive_party = positive_party or legislator_info.get('party', '國民黨')
            logger.info(f"✅ 從 MongoDB 獲取 {target} 的政黨資訊：{self.positive_party}")
        else:
            # 如果查詢失敗，使用預設值或提供的值
            self.positive_party = positive_party or "國民黨"
            logger.warning(f"⚠️  無法從 MongoDB 獲取 {target} 的政黨資訊，使用預設值：{self.positive_party}")
        
        # negative_party 預設為 "民主進步黨"（支持罷免的陣營）
        self.negative_party = negative_party or "民主進步黨"
        self.max_iterations = max_iterations
        self.use_golden_rag = use_golden_rag
        self.start_from_scratch = start_from_scratch
        
        import os
        from dotenv import load_dotenv
        load_dotenv(Path(__file__).parent.parent.parent / ".env")
        # 處理多個 API key（與 ModelTester 一致）
        keys_str = os.environ.get("GEMINI_API_KEY", "")
        self.gemini_api_keys = [k.strip() for k in keys_str.split(',') if k.strip()]
        # 使用第一個有效的 key（Agent B 需要單個 key）
        self.gemini_api_key = self.gemini_api_keys[0] if self.gemini_api_keys else None
        if not self.gemini_api_key:
            logger.warning("⚠️  未找到有效的 Gemini API key，Agent B 和 Agent C 可能無法正常工作")
        
        # 🔥 先設定 collection 名稱（在初始化 ModelTester 之前）
        if start_from_scratch:
            # 從零開始：創建新的 collection，使用時間戳避免衝突
            from datetime import datetime
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            self.collection_name = f"learning_from_scratch_{timestamp}_bge_m3"
            logger.info(f"🆕 從零開始學習模式：將創建新 collection '{self.collection_name}'")
        else:
            # 使用現有的 Golden RAG
            self.collection_name = "political_stance_golden_knowledge_bge_m3"
            logger.info(f"📚 使用現有 Golden RAG：'{self.collection_name}'")
        
        # 🔥 先初始化 ModelTester，讓它創建 ChromaDB 客戶端和 collection
        # 然後從 ModelTester 獲取客戶端，避免重複創建導致實例衝突
        tester = ModelTester(
            target=self.target,
            positive_party=self.positive_party,
            negative_party=self.negative_party,
            use_rag=False,
            use_golden_rag=use_golden_rag,
            golden_rag_collection_name=self.collection_name,
            create_if_not_exists=start_from_scratch  # 從零開始時允許創建新 collection
        )
        
        # 🔥 從 ModelTester 獲取 ChromaDB 客戶端（避免重複創建）
        # ModelTester 在 _init_rag_system 中為每個 collection 創建獨立的客戶端
        # 我們需要從 tester.golden_rag_collection 獲取對應的客戶端
        # 但 ChromaDB 的 collection 對象沒有直接訪問客戶端的方法
        # 所以我們需要重新創建客戶端，但使用相同的路徑（這應該不會衝突，因為路徑相同）
        script_dir = Path(__file__).resolve()
        backend_dir = script_dir.parent.parent.parent  # backend/analytics/scripts -> backend
        rag_path = backend_dir / "rag_memory"
        collection_rag_path = rag_path / self.collection_name
        
        # 🔥 重要：使用與 ModelTester 完全相同的路徑和設置（無 Settings）
        # ModelTester 在 _init_rag_system 中創建 golden_client 時使用的路徑是：
        # golden_rag_path = rag_path / golden_collection_name
        # golden_client = chromadb.PersistentClient(path=str(golden_rag_path))
        # 所以我們使用相同的路徑和相同的創建方式
        self.chroma_client = chromadb.PersistentClient(path=str(collection_rag_path))
        logger.info(f"   ChromaDB 路徑（獨立目錄）：{collection_rag_path}")
        
        # 🔥 保存 tester 的引用，以便後續使用其 collection
        self.tester = tester
        
        self.agent_a = AgentA_Classifier(tester)
        self.agent_b = AgentB_Extractor(
            gemini_api_key=self.gemini_api_key if not agent_b_use_local else None,
            target=self.target,
            positive_party=self.positive_party,
            negative_party=self.negative_party,
            orchestrator=self,  # 傳遞引用以便記錄
            use_local_model=agent_b_use_local,
            ollama_url=agent_b_ollama_url,
            qwen_model=agent_b_qwen_model
        )
        # 🔥 Agent C 預設使用本地 Qwen2.5 14B（無 token 限制）
        self.agent_c = AgentC_Researcher(
            gemini_api_key=self.gemini_api_key if not agent_c_use_local else None,
            use_local_model=agent_c_use_local,  # 預設為 True（使用本地模型）
            ollama_url=agent_c_ollama_url,
            qwen_model=agent_c_qwen_model
        )
        self.re_evaluator = ReEvaluator(tester)
        self.knowledge_tracker = KnowledgeMaturityTracker()
        
        # 🔥 初始化 Agent 交互記錄器
        self.interaction_logger = AgentInteractionLogger()
        
        # 🔥 Token 追蹤器（可選）
        self.token_tracker = token_tracker
        
        # 🔥 知識去重器（可選，用於批次遞進評估）
        self.knowledge_deduplicator = None
    
    def _get_legislator_info_from_mongodb(self, person_name: str) -> Optional[Dict[str, Any]]:
        """
        從 MongoDB 獲取立委資訊
        
        Args:
            person_name: 立委名稱
            
        Returns:
            Dict: 包含 name 和 party 的字典，如果查詢失敗則返回 None
        """
        try:
            import os
            from dotenv import load_dotenv
            load_dotenv(Path(__file__).parent.parent.parent / ".env")
            
            mongo_uri = os.environ.get("MONGO_URI", "mongodb://localhost:27017/")
            db_name = os.environ.get("DB_NAME", "legislator_recall")
            collection_name = "legislators"
            
            client = MongoClient(mongo_uri)
            db = client[db_name]
            collection = db[collection_name]
            
            legislator = collection.find_one({'name': person_name})
            client.close()
            
            if legislator:
                return {
                    'name': legislator.get('name', person_name),
                    'party': legislator.get('party', '')
                }
            else:
                logger.warning(f"⚠️  MongoDB 中未找到立委：{person_name}")
                return None
        except Exception as e:
            logger.warning(f"⚠️  查詢 MongoDB 失敗 [{person_name}]: {e}")
            return None
    
    def run_multi_agent_loop(self, test_csv: str, failure_tracker=None, token_tracker=None):
        """
        執行多代理人自我修正循環
        
        Args:
            test_csv: 測試 CSV 文件路徑
            failure_tracker: 失敗案例追蹤器（可選）
            token_tracker: Token 追蹤器（可選）
        """
        logger.info("="*80)
        logger.info("🚀 多代理人自我修正循環開始")
        logger.info("="*80)
        
        iteration = 0
        iteration_csvs = []  # 記錄每次迭代的 CSV 結果路徑
        
        while iteration < self.max_iterations:
            logger.info(f"\n{'='*80}")
            logger.info(f"🔄 迭代 {iteration + 1}/{self.max_iterations}")
            logger.info(f"{'='*80}")
            
            # Step 1: Agent A 執行分類
            logger.info("📊 Step 1: Agent A 執行分類...")
            logger.info(f"   目標對象：{self.target}")
            logger.info(f"   友方陣營：{self.positive_party}，敵方陣營：{self.negative_party}")
            results_csv = self._run_agent_a_classification(test_csv, iteration)
            if not results_csv:
                logger.error("❌ Agent A 分類失敗，退出循環")
                break
            logger.info(f"   ✅ 分類結果已保存至：{results_csv}")
            iteration_csvs.append(results_csv)  # 記錄 CSV 路徑
            
            # 🔥 記錄 Agent A 的結果（從 CSV 讀取）
            self._log_agent_a_from_csv(results_csv, iteration)
            
            # 🔥 如果有 failure_tracker，更新失敗案例追蹤
            if failure_tracker:
                self._update_failure_tracker(results_csv, iteration, failure_tracker)
            
            # Step 2: 提取失敗案例
            logger.info("🔍 Step 2: 提取失敗案例...")
            failure_cases = self._extract_failure_cases(results_csv)
            logger.info(f"   找到 {len(failure_cases)} 個失敗案例")
            if failure_cases:
                logger.info("   失敗案例詳情：")
                for idx, case in enumerate(failure_cases[:5], 1):  # 只顯示前5個
                    logger.info(f"      {idx}. 留言：{case.get('message', '')[:50]}...")
                    logger.info(f"         不確定詞彙：{case.get('uncertain_terms', [])}")
                    logger.info(f"         信心度：{case.get('confidence', 0)}")
            
            if not failure_cases:
                logger.info("✅ 沒有失敗案例，學習完成")
                break
            
            # Step 3: Agent B 診斷知識斷點
            logger.info("🔬 Step 3: Agent B 診斷知識斷點...")
            # 🔥 記錄 Agent B 的輸入（在調用前獲取 prompt）
            agent_b_prompt = self._build_prompt_for_logging(failure_cases)
            research_tasks = self.agent_b.extract_knowledge_gaps(failure_cases)
            
            # 🔥 知識去重：過濾掉已存在的關鍵字
            if hasattr(self, 'knowledge_deduplicator') and self.knowledge_deduplicator:
                research_tasks = self.knowledge_deduplicator.filter_known_terms(research_tasks)
            
            # 🔥 記錄 Agent B 的輸出
            self.interaction_logger.log_agent_b(iteration, failure_cases, agent_b_prompt, research_tasks)
            
            # 🔥 記錄 Token 使用（如果有 token_tracker）
            if self.token_tracker:
                response_text = json.dumps(research_tasks, ensure_ascii=False)
                self.token_tracker.record_agent_b(agent_b_prompt, response_text)
            
            logger.info(f"   生成 {len(research_tasks)} 個研究任務")
            if research_tasks:
                logger.info("   研究任務詳情：")
                for idx, task in enumerate(research_tasks[:5], 1):  # 只顯示前5個
                    logger.info(f"      {idx}. 詞彙：{task.get('term', '')}")
                    logger.info(f"         新聞搜尋：{task.get('news_queries', [])}")
                    logger.info(f"         社群搜尋：{task.get('slang_queries', [])}")
            
            if not research_tasks:
                logger.warning("⚠️  未提取到研究任務")
                iteration += 1
                continue
            
            # Step 4: Agent C 研究並合成邏輯條目
            logger.info("🌐 Step 4: Agent C 研究並合成邏輯條目...")
            logger.info(f"   處理 {min(len(research_tasks), 10)} 個研究任務")
            new_rag_entries = []
            for idx, task in enumerate(research_tasks[:10], 1):  # 限制處理數量
                # 記錄學習輪次（從 1 開始，因為這是第一次學習）
                self.knowledge_tracker.record_learning_round(task.get('term', ''), iteration + 1)
                term = task.get('term', '')
                logger.info(f"   [{idx}/{min(len(research_tasks), 10)}] 研究詞彙：{term}")
                
                # 🔥 記錄 Agent C 的輸入和輸出
                entry, prompt, research_content = self.agent_c.research_and_synthesize_with_logging(
                    task, self.target, self.positive_party, self.negative_party
                )
                # 🔥 記錄 Agent C 的交互
                self.interaction_logger.log_agent_c(iteration, task, prompt, entry, research_content)
                
                # 🔥 記錄 Token 使用（如果有 token_tracker）
                if self.token_tracker:
                    response_text = json.dumps(entry, ensure_ascii=False) if entry else ""
                    self.token_tracker.record_agent_c(prompt, response_text, research_content)
                    
                    # 記錄搜尋查詢（估算）
                    news_queries = task.get('news_queries', [])
                    slang_queries = task.get('slang_queries', [])
                    query_count = len(news_queries) + len(slang_queries)
                    estimated_tokens = query_count * 50  # 每個查詢約 50 tokens
                    self.token_tracker.record_search(query_count, estimated_tokens)
                
                if entry:
                    new_rag_entries.append(entry)
                    logger.info(f"      ✅ 成功生成 RAG 條目：{entry.get('keywords', [])}")
                else:
                    logger.warning(f"      ⚠️  未能生成 RAG 條目（可能 API 失敗）")
            
            logger.info(f"   總共生成 {len(new_rag_entries)} 個 RAG 條目")
            if not new_rag_entries:
                logger.warning("⚠️  未生成新的 RAG 條目")
                iteration += 1
                continue
            
            # Step 5: 匯入 RAG
            logger.info("💾 Step 5: 匯入 RAG...")
            logger.info(f"   準備匯入 {len(new_rag_entries)} 個 RAG 條目")
            imported_count = self._import_rag_entries(new_rag_entries)
            logger.info(f"   ✅ 成功匯入 {imported_count} 個 RAG 條目")
            
            # Step 6: 更新知識成熟度指標
            logger.info("📈 Step 6: 更新知識成熟度指標...")
            try:
                collection = self.chroma_client.get_collection(name=self.collection_name)
                self.knowledge_tracker.update_metrics(collection)
                metrics = self.knowledge_tracker.get_report()
                logger.info(f"   知識庫規模：{metrics['knowledge_breadth']} 條目")
                logger.info(f"   邏輯門比例：{metrics['knowledge_depth']}")
            except Exception as e:
                logger.warning(f"   ⚠️  更新知識成熟度指標失敗：{e}")
            
            # Step 7: 二次判斷（可選）
            logger.info("🔄 Step 7: 二次判斷驗證...")
            self._re_evaluate_sample_cases(failure_cases[:5], new_rag_entries)
            
            iteration += 1
        
        # 輸出最終報告
        self._generate_final_report()
        
        # 🔥 保存 Agent 交互記錄
        self._save_interaction_logs()
        
        # 🔥 返回迭代結果 CSV 路徑列表（供外部分析使用）
        return iteration_csvs
    
    def _update_failure_tracker(self, csv_path: str, iteration: int, failure_tracker):
        """更新失敗案例追蹤器"""
        try:
            with open(csv_path, 'r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    message = row.get('原始留言', '')
                    expected = row.get('預期標籤', '')
                    predicted = row.get('預測標籤', '')
                    
                    if message and expected:
                        failure_tracker.record_case(message, iteration, predicted, expected)
        except Exception as e:
            logger.warning(f"⚠️  更新失敗追蹤器失敗: {e}")
    
    def _run_agent_a_classification(self, test_csv: str, iteration: int) -> Optional[str]:
        """Agent A 執行分類"""
        try:
            # 使用 ModelTester 運行基準測試
            tester = ModelTester(
                target=self.target,
                positive_party=self.positive_party,
                negative_party=self.negative_party,
                use_rag=False,
                use_golden_rag=self.use_golden_rag,
                golden_rag_collection_name=self.collection_name,
                create_if_not_exists=self.start_from_scratch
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
                    # 檢查多種可能的欄位名稱和值
                    is_correct_str = (
                        str(row.get('是否正確', '')).strip() or 
                        str(row.get('is_correct', '')).strip() or
                        str(row.get('正確', '')).strip()
                    )
                    # 判斷是否正確：'是'/'True'/'1'/'正確' 為 True，其他為 False
                    is_correct = is_correct_str in ['是', 'True', '1', '正確', 'TRUE']
                    
                    confidence = float(row.get('Confidence', row.get('信心度', 1.0)))
                    thought = str(row.get('Thought', row.get('思考', '')))
                    
                    # 條件：錯誤或信心度為 0
                    if not is_correct or confidence == 0:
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
        """
        匯入 RAG 條目到 ChromaDB
        
        支持兩種類型：
        1. 知識類（字典 RAG）：keywords, meaning, object, action
        2. 案例類（CORRECT_EXAMPLE）：example_message, failure_reason, correct_logic
        """
        """匯入 RAG 條目"""
        try:
            # 🔥 直接使用 ModelTester 的 collection（避免重複創建客戶端）
            # ModelTester 已經創建了 collection，我們直接使用它
            collection = None
            if hasattr(self, 'tester') and self.tester.golden_rag_collection:
                collection = self.tester.golden_rag_collection
                logger.info(f"   ✅ 使用 ModelTester 的 collection: {self.collection_name}")
            else:
                # 如果沒有 tester 的 collection，嘗試從 chroma_client 獲取
                try:
                    collection = self.chroma_client.get_collection(name=self.collection_name)
                    logger.info(f"   ✅ 從 chroma_client 獲取 collection: {self.collection_name}")
                except Exception as e:
                    # 如果 collection 不存在，直接創建它
                    logger.warning(f"   ⚠️  Collection '{self.collection_name}' 不存在，嘗試創建...")
                    logger.debug(f"   錯誤詳情：{e}")
                    
                    # 直接創建 collection，使用與 ModelTester 相同的 embedding function
                    try:
                        # 獲取 embedding function（與 ModelTester 一致）
                        from sentence_transformers import SentenceTransformer
                        import torch
                        
                        device = "cuda" if torch.cuda.is_available() else "cpu"
                        emb_model = SentenceTransformer("BAAI/bge-m3", device=device)
                        
                        # 創建 embedding function wrapper（與 ModelTester 一致）
                        class EmbeddingFunctionWrapper:
                            def __init__(self, model):
                                self.model = model
                                self._name = "BAAI/bge-m3"
                            
                            def __call__(self, input):
                                if isinstance(input, str):
                                    input = [input]
                                embeddings = self.model.encode(input, normalize_embeddings=True, show_progress_bar=False)
                                return embeddings.tolist() if hasattr(embeddings, 'tolist') else embeddings
                            
                            def embed_query(self, input):
                                if isinstance(input, str):
                                    input = [input]
                                embeddings = self.model.encode(input, normalize_embeddings=True, show_progress_bar=False)
                                return embeddings.tolist() if hasattr(embeddings, 'tolist') else embeddings
                        
                        emb_fn_wrapper = EmbeddingFunctionWrapper(emb_model)
                        
                        # 使用 get_or_create_collection 創建 collection
                        collection = self.chroma_client.get_or_create_collection(
                            name=self.collection_name,
                            embedding_function=emb_fn_wrapper
                        )
                        logger.info(f"   ✅ Collection '{self.collection_name}' 創建成功")
                    except Exception as create_error:
                        logger.error(f"   ❌ 創建 collection 失敗: {create_error}")
                        import traceback
                        logger.error(traceback.format_exc())
                        raise Exception(f"無法創建 collection '{self.collection_name}': {create_error}")
            
            if collection is None:
                raise Exception(f"無法獲取或創建 collection: {self.collection_name}")
            
            batch_documents = []
            batch_metadatas = []
            batch_ids = []
            
            import uuid
            
            for entry in entries:
                entry_type = entry.get('type', 'knowledge')  # 'knowledge' 或 'logic' (CORRECT_EXAMPLE)
                
                if entry_type == 'logic' or entry.get('type') in ['CORRECT_EXAMPLE', 'FEW_SHOT_EXAMPLE']:
                    # 🔥 案例類 RAG 條目（FEW_SHOT_EXAMPLE）
                    example_message = entry.get('example_message', '')
                    diagnosis = entry.get('diagnosis', entry.get('failure_reason', ''))
                    correct_logic = entry.get('correct_logic', '')
                    logic_patch = entry.get('logic_patch', correct_logic)  # 🔥 優先使用 logic_patch
                    label = entry.get('label', 'NEGATIVE')
                    keywords = entry.get('keywords', [])
                    
                    # 如果沒有關鍵字，從留言中提取關鍵字（簡單版本）
                    if not keywords:
                        # 簡單提取：使用留言的前 50 字作為關鍵字
                        keywords = [example_message[:50] + "..."] if example_message else ["案例"]
                    
                    # 提取適用對象（從 entry 中獲取，如果沒有則從關鍵字中提取）
                    applicable_objects = entry.get('applicable_objects', [])
                    if not applicable_objects:
                        # 從關鍵字中提取對象（如果關鍵字包含常見人名/政黨名）
                        common_names = [
                            "徐巧芯", "賴清德", "柯文哲", "侯友宜", "黃國昌", "王義川", "蔡英文", "馬英九",
                            "范雲", "鄭麗文", "文總", "國民黨", "民進黨", "民眾黨", "時代力量"
                        ]
                        for name in common_names:
                            if any(name in kw for kw in keywords):
                                applicable_objects.append(name)
                    
                    # 構建案例 RAG 文檔（包含適用對象標籤）
                    # 🔥 V30.0：精簡補丁內容
                    simplified_patch = logic_patch
                    if len(simplified_patch) > 50:
                        # 如果補丁太長，截取前 50 字
                        simplified_patch = simplified_patch[:50] + "..."
                    
                    # 構建案例 RAG 文檔（格式：對象：XXX | 規則：...）
                    objects_str = "、".join(applicable_objects) if applicable_objects else "通用"
                    document_text = f"【邏輯判例】對象：{objects_str} | 規則：{simplified_patch}"
                    
                    # 構建 metadata（包含適用對象）
                    metadata = {
                        "label": label,
                        "category": "few_shot_example",
                        "importance": "high",
                        "reason": f"案例學習：{diagnosis}",
                        "full_rule": f"案例：{example_message[:100]}... | 邏輯補丁：{logic_patch}",
                        "example_message": example_message,
                        "diagnosis": diagnosis,
                        "applicable_objects": "、".join(applicable_objects) if applicable_objects else "通用",  # 🔥 適用對象標籤
                        "correct_logic": correct_logic,
                        "logic_patch": logic_patch,
                        "type": "FEW_SHOT_EXAMPLE",  # 🔥 使用 FEW_SHOT_EXAMPLE 類型
                        "message_type": "PROACTIVE",
                        "structured_format": "true"
                    }
                    
                    batch_documents.append(document_text)
                    batch_metadatas.append(metadata)
                    batch_ids.append(str(uuid.uuid4()))
                    
                    logger.debug(f"   ✅ 匯入案例類 RAG 條目（FEW_SHOT_EXAMPLE）：{example_message[:50]}...")
                else:
                    # 🔥 知識類 RAG 條目（字典類型）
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
                try:
                    collection.add(
                        documents=batch_documents,
                        metadatas=batch_metadatas,
                        ids=batch_ids
                    )
                    logger.info(f"   ✅ 成功匯入 {len(batch_documents)} 筆條目到 collection '{self.collection_name}'")
                    return len(batch_documents)
                except Exception as add_error:
                    logger.error(f"   ❌ 添加條目到 collection 失敗: {add_error}")
                    # 嘗試重新獲取 collection
                    try:
                        import time
                        time.sleep(0.5)
                        collection = self.chroma_client.get_collection(name=self.collection_name)
                        collection.add(
                            documents=batch_documents,
                            metadatas=batch_metadatas,
                            ids=batch_ids
                        )
                        logger.info(f"   ✅ 重新獲取 collection 後成功匯入 {len(batch_documents)} 筆條目")
                        return len(batch_documents)
                    except Exception as retry_error:
                        logger.error(f"   ❌ 重新獲取 collection 後仍然失敗: {retry_error}")
                        import traceback
                        logger.error(traceback.format_exc())
                        return 0
            
            return 0
        except Exception as e:
            logger.error(f"   ❌ 匯入失敗: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return 0
    
    def _re_evaluate_sample_cases(self, cases: List[Dict[str, Any]], new_entries: List[Dict[str, Any]]):
        """二次判斷驗證"""
        if not cases or not new_entries:
            logger.info(f"   跳過驗證（無案例或新條目）")
            return
        
        logger.info(f"   驗證 {len(cases)} 個案例的改進情況...")
        logger.info(f"   本次新增 {len(new_entries)} 個 RAG 條目")
        
        # 記錄學習效率：本次學習的詞彙數量
        learned_terms = [entry.get('keywords', [entry.get('term', '')])[0] if isinstance(entry.get('keywords'), list) else entry.get('term', '') for entry in new_entries]
        logger.info(f"   學習到的詞彙：{learned_terms[:5]}..." if len(learned_terms) > 5 else f"   學習到的詞彙：{learned_terms}")
        
        # 注意：實際的二次判斷需要重新運行 Agent A，這裡只記錄統計信息
        
    def _generate_final_report(self):
        """生成最終報告"""
        logger.info(f"\n{'='*80}")
        logger.info("📊 知識成熟度報告")
        logger.info(f"{'='*80}")
        
        report = self.knowledge_tracker.get_report()
        for key, value in report.items():
            logger.info(f"  {key}: {value}")
    
    def _save_interaction_logs(self):
        """保存 Agent 交互記錄到 JSON 文件"""
        output_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "agent_interactions"
        output_dir.mkdir(parents=True, exist_ok=True)
        
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        output_path = output_dir / f"agent_interactions_{timestamp}.json"
        
        self.interaction_logger.save(output_path)
    
    def _log_agent_a_from_csv(self, csv_path: str, iteration: int):
        """從 CSV 結果中記錄 Agent A 的輸入和輸出"""
        try:
            with open(csv_path, 'r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                row_count = 0
                for row in reader:
                    row_count += 1
                    # 構建 case 對象（CSV 可能沒有「用戶名稱」欄位，使用索引）
                    user_name = row.get('用戶名稱', row.get('索引', ''))
                    if not user_name:
                        user_name = f"Case_{row.get('索引', row_count)}"
                    
                    case = {
                        'user_name': user_name,
                        'current_message': row.get('原始留言', ''),
                        'expected_label': row.get('預期標籤', ''),
                        'stage': 0,
                        'stage_name': 'test'
                    }
                    
                    # 構建 prompt（使用 ModelTester 的 build_prompt）
                    prompt = self.tester.build_prompt(case)
                    
                    # 構建 response
                    duration_str = row.get('回應時間(秒)', row.get('回應時間', '0'))
                    try:
                        duration = float(duration_str) if duration_str else 0.0
                    except (ValueError, TypeError):
                        duration = 0.0
                    
                    confidence_str = row.get('Confidence', row.get('信心度', '0'))
                    try:
                        confidence = float(confidence_str) if confidence_str else 0.0
                    except (ValueError, TypeError):
                        confidence = 0.0
                    
                    response = {
                        'response': {
                            'Label': row.get('預測標籤', ''),
                            'Confidence': confidence,
                            'Thought': row.get('Thought', row.get('思考', ''))
                        },
                        'duration': duration,
                        'success': True,
                        'error': None,
                        'structured_thought': self.agent_a._parse_structured_thought(
                            row.get('Thought', row.get('思考', ''))
                        )
                    }
                    
                    # 記錄到 logger
                    self.interaction_logger.log_agent_a(
                        iteration, case, prompt, response, response['duration']
                    )
                    
                    # 🔥 記錄 Token 使用（如果有 token_tracker）
                    if self.token_tracker:
                        response_text = json.dumps(response.get('response', {}), ensure_ascii=False)
                        self.token_tracker.record_agent_a(prompt, response_text)
                
                if row_count == 0:
                    logger.warning(f"⚠️  CSV 文件為空或無法讀取：{csv_path}")
                else:
                    logger.info(f"✅ 已記錄 {row_count} 筆 Agent A 結果")
        except Exception as e:
            logger.warning(f"⚠️  記錄 Agent A 結果失敗: {e}")
            import traceback
            logger.debug(traceback.format_exc())
    
    def _build_prompt_for_logging(self, failure_cases: List[Dict[str, Any]]) -> str:
        """構建 Agent B 的 prompt（用於記錄）"""
        batch_summary = []
        for case in failure_cases:
            message = case.get('message', '')
            uncertain_terms = case.get('uncertain_terms', [])
            expected_label = case.get('expected_label', '')
            batch_summary.append({
                "原始留言": message,
                "困惑詞彙": uncertain_terms,
                "預期標籤": expected_label
            })
        
        prompt = f"""
### 任務：政治黑話與意圖診斷 (Agent B)

你是一位資深的台灣政治評論員與數據科學家。你的任務是分析 Agent A 判定失敗的留言，找出知識斷層，並生成精確的搜尋指令給 Agent C。

#### 【輸入資料】
失敗案例：
{json.dumps(batch_summary, ensure_ascii=False, indent=2)[:4000]}

目標對象：{self.target}罷免案
- 友方陣營：{self.positive_party}（被罷免方）
- 敵方陣營：{self.negative_party}（支持罷免方）

#### 【分析邏輯】
1. **實體識別**：判斷該詞彙是「人名變體」、「數字代號」、「特定事件」還是「地理位置」。
2. **極性預判**：從上下文語氣判斷，該詞彙出現在此處是為了「美化」還是「醜化」？
3. **關係映射**：該詞彙涉及的人物與「{self.target}/{self.positive_party}」是盟友、敵人還是競爭者？

#### 【輸出 JSON 格式要求】
請回傳以下格式，嚴禁輸出多餘文字：
{{
  "research_tasks": [
    {{
      "term": "詞彙名稱",
      "research_focus": "該詞彙在台灣政治嘲諷中的具體指代對象及其立場極性",
      "news_queries": ["精準搜尋指令(新聞類)"],
      "slang_queries": ["社群搜尋指令(PTT/Threads)"]
    }}
  ]
}}

#### 【搜尋指令生成原則】
- **新聞類**：關鍵字 + "爭議" + "事件" + "來源"。例如：「賴皮寮 意思 賴清德 爭議」
- **社群類**：關鍵字 + "意思" + "PTT" + "黑話" + "懶人包」。例如：「900 黑話 徐巧芯 PTT」

#### 【重要提示】
- 每個 uncertain_term 都應該生成一個 research_task
- news_queries 和 slang_queries 各至少 1 個，最多 3 個
- 搜尋指令要精確但不過於狹窄，確保能找到相關資訊
- 如果詞彙是數字代號（如 900、466），優先搜尋「黑話」、「代號」
- 如果詞彙是人名變體（如 清德宗、落趾牆），優先搜尋「意思」、「爭議」

輸出 JSON 格式（僅輸出 JSON，不要其他文字）：
"""
        return prompt
    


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
        default=2,
        help="最大迭代次數"
    )
    parser.add_argument(
        "--agent-c-gemini",
        action="store_true",
        help="Agent C 使用 Gemini API（預設：使用本地 Qwen2.5 14B 模型）"
    )
    parser.add_argument(
        "--ollama-url",
        type=str,
        default="http://localhost:11434",
        help="Ollama 服務 URL（預設：http://localhost:11434）"
    )
    parser.add_argument(
        "--qwen-model",
        type=str,
        default="qwen2.5:14b",
        help="Qwen 模型名稱（預設：qwen2.5:14b）"
    )
    
    args = parser.parse_args()
    
    orchestrator = MultiAgentOrchestrator(
        target=args.target,
        max_iterations=args.max_iterations,
        agent_c_use_local=not args.agent_c_gemini,  # 如果指定 --agent-c-gemini，則不使用本地模型
        agent_c_ollama_url=args.ollama_url,
        agent_c_qwen_model=args.qwen_model
    )
    
    orchestrator.run_multi_agent_loop(args.test_csv)
    
    return 0


if __name__ == "__main__":
    exit(main())
