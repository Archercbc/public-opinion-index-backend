#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
智能多代理人測試腳本 - 支援不同規模測試、Token 追蹤、失敗案例標記

功能：
1. 支援不同規模的測試集（小/中/大）
2. 追蹤 Token 花費（Agent A/B/C）
3. 記錄詳細數據（準確率、改善情況、學習效率）
4. 實現「錯兩次沒改善就標記並不再判斷」的邏輯
5. 生成詳細的測試報告

設計理念：
- 小規模（5-10 題）：快速驗證功能，低 Token 成本
- 中規模（15-30 題）：平衡測試覆蓋率和成本
- 大規模（50+ 題）：完整測試，但會標記持續失敗案例
"""

import sys
import json
import csv
import logging
import argparse
from pathlib import Path
from typing import Dict, List, Any, Optional, Tuple
from datetime import datetime
from collections import defaultdict, Counter

# 添加項目根目錄到路徑
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.analytics.scripts.multi_agent_orchestrator import MultiAgentOrchestrator

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)


class TokenTracker:
    """Token 使用追蹤器"""
    
    def __init__(self):
        self.usage = {
            'agent_a': {'input': 0, 'output': 0, 'count': 0},
            'agent_b': {'input': 0, 'output': 0, 'count': 0},
            'agent_c': {'input': 0, 'output': 0, 'count': 0},
            'search_queries': {'count': 0, 'estimated_tokens': 0}
        }
    
    def estimate_tokens(self, text: str) -> int:
        """粗略估算 Token 數量（中文約 1.5 字元 = 1 token，英文約 4 字元 = 1 token）"""
        if not text:
            return 0
        # 簡化估算：中文字元數 / 1.5
        chinese_chars = sum(1 for c in text if '\u4e00' <= c <= '\u9fff')
        other_chars = len(text) - chinese_chars
        return int(chinese_chars / 1.5 + other_chars / 4)
    
    def record_agent_a(self, prompt: str, response: str):
        """記錄 Agent A 的 Token 使用"""
        self.usage['agent_a']['input'] += self.estimate_tokens(prompt)
        self.usage['agent_a']['output'] += self.estimate_tokens(response)
        self.usage['agent_a']['count'] += 1
    
    def record_agent_b(self, prompt: str, response: str):
        """記錄 Agent B 的 Token 使用"""
        self.usage['agent_b']['input'] += self.estimate_tokens(prompt)
        self.usage['agent_b']['output'] += self.estimate_tokens(response)
        self.usage['agent_b']['count'] += 1
    
    def record_agent_c(self, prompt: str, response: str, research_content: str = ""):
        """記錄 Agent C 的 Token 使用"""
        self.usage['agent_c']['input'] += self.estimate_tokens(prompt) + self.estimate_tokens(research_content)
        self.usage['agent_c']['output'] += self.estimate_tokens(response)
        self.usage['agent_c']['count'] += 1
    
    def record_search(self, query_count: int, estimated_tokens: int = 0):
        """記錄搜尋查詢的 Token 使用"""
        self.usage['search_queries']['count'] += query_count
        self.usage['search_queries']['estimated_tokens'] += estimated_tokens
    
    def get_total_tokens(self) -> int:
        """計算總 Token 使用量"""
        total = 0
        for agent in ['agent_a', 'agent_b', 'agent_c']:
            total += self.usage[agent]['input'] + self.usage[agent]['output']
        total += self.usage['search_queries']['estimated_tokens']
        return total
    
    def get_report(self) -> Dict[str, Any]:
        """生成 Token 使用報告"""
        total = self.get_total_tokens()
        return {
            'total_tokens': total,
            'agent_a': {
                'input': self.usage['agent_a']['input'],
                'output': self.usage['agent_a']['output'],
                'total': self.usage['agent_a']['input'] + self.usage['agent_a']['output'],
                'count': self.usage['agent_a']['count']
            },
            'agent_b': {
                'input': self.usage['agent_b']['input'],
                'output': self.usage['agent_b']['output'],
                'total': self.usage['agent_b']['input'] + self.usage['agent_b']['output'],
                'count': self.usage['agent_b']['count']
            },
            'agent_c': {
                'input': self.usage['agent_c']['input'],
                'output': self.usage['agent_c']['output'],
                'total': self.usage['agent_c']['input'] + self.usage['agent_c']['output'],
                'count': self.usage['agent_c']['count']
            },
            'search_queries': {
                'count': self.usage['search_queries']['count'],
                'estimated_tokens': self.usage['search_queries']['estimated_tokens']
            }
        }


class FailureTracker:
    """失敗案例追蹤器 - 追蹤哪些案例連續失敗兩次且沒有改善"""
    
    def __init__(self):
        self.case_history = {}  # {message: [{'iteration': int, 'predicted': str, 'expected': str, 'improved': bool}]}
        self.marked_cases = set()  # 標記為「不再判斷」的案例
    
    def record_case(self, message: str, iteration: int, predicted: str, expected: str):
        """記錄案例的判斷結果"""
        if message not in self.case_history:
            self.case_history[message] = []
        
        # 檢查是否有改善
        improved = False
        if len(self.case_history[message]) > 0:
            last_result = self.case_history[message][-1]
            # 如果上次錯誤，這次正確，則為改善
            if last_result['predicted'] != last_result['expected'] and predicted == expected:
                improved = True
        
        self.case_history[message].append({
            'iteration': iteration,
            'predicted': predicted,
            'expected': expected,
            'is_correct': predicted == expected,
            'improved': improved
        })
        
        # 檢查是否需要標記
        if len(self.case_history[message]) >= 2:
            last_two = self.case_history[message][-2:]
            # 如果連續兩次都錯誤，且沒有改善
            if (not last_two[0]['is_correct'] and 
                not last_two[1]['is_correct'] and 
                not last_two[1]['improved']):
                self.marked_cases.add(message)
                logger.warning(f"⚠️  案例已標記為「不再判斷」：{message[:50]}...")
    
    def is_marked(self, message: str) -> bool:
        """檢查案例是否已被標記"""
        return message in self.marked_cases
    
    def get_marked_count(self) -> int:
        """獲取已標記的案例數量"""
        return len(self.marked_cases)
    
    def get_report(self) -> Dict[str, Any]:
        """生成失敗追蹤報告"""
        total_cases = len(self.case_history)
        marked_cases = len(self.marked_cases)
        
        # 統計改善情況
        improved_cases = 0
        still_failing = 0
        
        for message, history in self.case_history.items():
            if len(history) >= 2:
                if any(h['improved'] for h in history):
                    improved_cases += 1
                elif not history[-1]['is_correct']:
                    still_failing += 1
        
        return {
            'total_tracked_cases': total_cases,
            'marked_cases': marked_cases,
            'improved_cases': improved_cases,
            'still_failing_cases': still_failing,
            'marked_case_messages': list(self.marked_cases)
        }


class SmartMultiAgentTester:
    """智能多代理人測試器"""
    
    def __init__(self, test_csv: str, target: str = "徐巧芯", 
                 positive_party: str = "國民黨", negative_party: str = "民進黨",
                 max_iterations: int = 2, start_from_scratch: bool = True,
                 agent_c_use_local: bool = True, agent_c_ollama_url: str = "http://localhost:11434",
                 agent_c_qwen_model: str = "qwen2.5:14b"):
        self.test_csv = test_csv
        self.target = target
        self.positive_party = positive_party
        self.negative_party = negative_party
        self.max_iterations = max_iterations
        self.start_from_scratch = start_from_scratch
        
        # 初始化追蹤器
        self.token_tracker = TokenTracker()
        self.failure_tracker = FailureTracker()
        
        # 初始化 Orchestrator（傳入 token_tracker）
        self.orchestrator = MultiAgentOrchestrator(
            target=target,
            positive_party=positive_party,
            negative_party=negative_party,
            max_iterations=max_iterations,
            start_from_scratch=start_from_scratch,
            agent_c_use_local=agent_c_use_local,
            agent_c_ollama_url=agent_c_ollama_url,
            agent_c_qwen_model=agent_c_qwen_model,
            token_tracker=self.token_tracker  # 傳入 token_tracker
        )
        
        # 測試結果
        self.test_results = []
        self.iteration_results = []
    
    def load_test_cases(self, max_cases: Optional[int] = None) -> List[Dict[str, Any]]:
        """載入測試案例（支援不同規模）"""
        test_cases = []
        
        try:
            with open(self.test_csv, 'r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                for idx, row in enumerate(reader):
                    if max_cases and idx >= max_cases:
                        break
                    
                    # 支援多種 CSV 格式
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
    
    def create_test_csv_subset(self, test_cases: List[Dict[str, Any]], 
                               subset_name: str) -> str:
        """創建測試 CSV 子集"""
        output_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "test_data"
        output_dir.mkdir(parents=True, exist_ok=True)
        
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        output_path = output_dir / f"{subset_name}_{timestamp}.csv"
        
        with open(output_path, 'w', encoding='utf-8-sig', newline='') as f:
            writer = csv.writer(f)
            # 🔥 使用 ModelTester 能識別的欄位名稱
            # ModelTester 期望：留言內容（或當前留言）、人工修正後情感標籤（或正確標籤）
            writer.writerow(['用戶名稱', '留言內容', '上下文', '人工修正後情感標籤'])
            
            for case in test_cases:
                writer.writerow([
                    case.get('user_name', ''),
                    case.get('message', ''),
                    case.get('context', ''),
                    case.get('expected_label', '')
                ])
        
        logger.info(f"📄 創建測試子集：{output_path}")
        return str(output_path)
    
    def run_test(self, test_size: str = "medium", skip_marked: bool = True):
        """
        執行測試
        
        Args:
            test_size: "small" (5-10), "medium" (15-30), "large" (50+), "all" (全部)
            skip_marked: 是否跳過已標記的案例
        """
        logger.info("=" * 80)
        logger.info("🚀 智能多代理人測試開始")
        logger.info("=" * 80)
        logger.info(f"   測試規模：{test_size}")
        logger.info(f"   目標對象：{self.target}")
        logger.info(f"   最大迭代次數：{self.max_iterations}")
        logger.info(f"   跳過已標記案例：{skip_marked}")
        
        # 載入測試案例
        all_cases = self.load_test_cases()
        
        if not all_cases:
            logger.error("❌ 沒有測試案例")
            return
        
        # 根據規模選擇案例
        size_limits = {
            'small': 10,
            'medium': 30,
            'large': 50,
            'all': None
        }
        
        max_cases = size_limits.get(test_size, 30)
        selected_cases = all_cases[:max_cases] if max_cases else all_cases
        
        # 過濾已標記的案例
        if skip_marked:
            filtered_cases = [c for c in selected_cases if not self.failure_tracker.is_marked(c['message'])]
            skipped_count = len(selected_cases) - len(filtered_cases)
            if skipped_count > 0:
                logger.info(f"⏭️  跳過 {skipped_count} 個已標記的案例")
            selected_cases = filtered_cases
        
        logger.info(f"📊 實際測試案例數：{len(selected_cases)}")
        
        # 創建測試 CSV
        test_csv_path = self.create_test_csv_subset(selected_cases, f"smart_test_{test_size}")
        
        # 執行多代理人循環
        try:
            iteration_csvs = self.orchestrator.run_multi_agent_loop(
                test_csv_path,
                failure_tracker=self.failure_tracker,
                token_tracker=self.token_tracker
            )
            
            # 分析結果（從迭代 CSV 中提取）
            if iteration_csvs:
                for idx, csv_path in enumerate(iteration_csvs):
                    self._analyze_iteration_results(csv_path, idx + 1)
            
            # 生成報告
            self._generate_report(test_size)
            
        except Exception as e:
            logger.error(f"❌ 測試執行失敗: {e}")
            import traceback
            logger.error(traceback.format_exc())
    
    
    def _analyze_iteration_results(self, csv_path: str, iteration: int) -> Dict[str, Any]:
        """分析單次迭代的結果"""
        results = {
            'iteration': iteration,
            'total_cases': 0,
            'correct': 0,
            'incorrect': 0,
            'accuracy': 0.0,
            'failure_cases': []
        }
        
        try:
            with open(csv_path, 'r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                for row in reader:
                    message = row.get('原始留言', '')
                    expected = row.get('預期標籤', '')
                    predicted = row.get('預測標籤', '')
                    is_correct = row.get('是否正確', '')
                    
                    if message and expected:
                        results['total_cases'] += 1
                        is_correct_bool = (is_correct in ['是', 'True', '1', '正確', 'TRUE'] or 
                                          predicted == expected)
                        
                        if is_correct_bool:
                            results['correct'] += 1
                        else:
                            results['incorrect'] += 1
                            results['failure_cases'].append({
                                'message': message,
                                'expected': expected,
                                'predicted': predicted
                            })
                        
                        # 記錄到失敗追蹤器
                        self.failure_tracker.record_case(message, iteration, predicted, expected)
            
            if results['total_cases'] > 0:
                results['accuracy'] = results['correct'] / results['total_cases'] * 100
            
            logger.info(f"   準確率：{results['accuracy']:.1f}% ({results['correct']}/{results['total_cases']})")
            logger.info(f"   失敗案例：{results['incorrect']} 個")
            
        except Exception as e:
            logger.warning(f"⚠️  分析結果失敗: {e}")
            import traceback
            logger.debug(traceback.format_exc())
        
        return results
    
    def _generate_report(self, test_size: str):
        """生成測試報告"""
        output_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "smart_test_reports"
        output_dir.mkdir(parents=True, exist_ok=True)
        
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        report_path = output_dir / f"smart_test_report_{test_size}_{timestamp}.json"
        
        # 獲取 Token 報告
        token_report = self.token_tracker.get_report()
        
        # 獲取失敗追蹤報告
        failure_report = self.failure_tracker.get_report()
        
        # 構建完整報告
        report = {
            'metadata': {
                'test_size': test_size,
                'target': self.target,
                'positive_party': self.positive_party,
                'negative_party': self.negative_party,
                'max_iterations': self.max_iterations,
                'timestamp': timestamp,
                'test_csv': self.test_csv
            },
            'token_usage': token_report,
            'failure_tracking': failure_report,
            'iteration_results': self.iteration_results,
            'summary': {
                'total_tokens': token_report['total_tokens'],
                'marked_cases': failure_report['marked_cases'],
                'improved_cases': failure_report['improved_cases'],
                'still_failing_cases': failure_report['still_failing_cases'],
                'final_accuracy': self.iteration_results[-1]['accuracy'] if self.iteration_results else 0.0,
                'initial_accuracy': self.iteration_results[0]['accuracy'] if self.iteration_results else 0.0,
                'accuracy_improvement': (self.iteration_results[-1]['accuracy'] - self.iteration_results[0]['accuracy']) 
                                       if len(self.iteration_results) >= 2 else 0.0
            }
        }
        
        # 保存報告
        with open(report_path, 'w', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        
        logger.info(f"📄 測試報告已保存：{report_path}")
        
        # 輸出摘要
        logger.info("\n" + "=" * 80)
        logger.info("📊 測試摘要")
        logger.info("=" * 80)
        logger.info(f"   總 Token 使用量：{token_report['total_tokens']:,}")
        logger.info(f"   Agent A：{token_report['agent_a']['total']:,} tokens ({token_report['agent_a']['count']} 次調用)")
        logger.info(f"   Agent B：{token_report['agent_b']['total']:,} tokens ({token_report['agent_b']['count']} 次調用)")
        logger.info(f"   Agent C：{token_report['agent_c']['total']:,} tokens ({token_report['agent_c']['count']} 次調用)")
        logger.info(f"   已標記案例：{failure_report['marked_cases']} 個")
        logger.info(f"   改善案例：{failure_report['improved_cases']} 個")
        logger.info(f"   仍失敗案例：{failure_report['still_failing_cases']} 個")


def main():
    parser = argparse.ArgumentParser(description="智能多代理人測試腳本")
    
    parser.add_argument(
        "--test-csv",
        type=str,
        default=None,
        help="測試 CSV 文件路徑（預設：使用 research_demo_loop.csv）"
    )
    
    parser.add_argument(
        "--test-size",
        type=str,
        choices=['small', 'medium', 'large', 'all'],
        default='medium',
        help="測試規模：small(10), medium(30), large(50), all(全部)"
    )
    
    parser.add_argument(
        "--target",
        type=str,
        default="徐巧芯",
        help="目標對象（預設：徐巧芯）"
    )
    
    parser.add_argument(
        "--max-iterations",
        type=int,
        default=2,
        help="最大迭代次數（預設：2）"
    )
    
    parser.add_argument(
        "--start-from-scratch",
        action="store_true",
        help="從零開始學習（創建新的 RAG collection）"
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
    
    parser.add_argument(
        "--skip-marked",
        action="store_true",
        default=True,
        help="跳過已標記的案例（預設：True）"
    )
    
    args = parser.parse_args()
    
    # 確定測試 CSV
    if args.test_csv:
        test_csv = args.test_csv
    else:
        # 使用預設的測試文件
        default_csv = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "test_data" / "research_demo_loop.csv"
        if default_csv.exists():
            test_csv = str(default_csv)
            logger.info(f"📂 使用預設測試文件：{default_csv.name}")
        else:
            logger.error("❌ 找不到預設測試文件，請使用 --test-csv 指定")
            return
    
    # 創建測試器
    tester = SmartMultiAgentTester(
        test_csv=test_csv,
        target=args.target,
        max_iterations=args.max_iterations,
        start_from_scratch=args.start_from_scratch,
        agent_c_use_local=not args.agent_c_gemini,
        agent_c_ollama_url=args.ollama_url,
        agent_c_qwen_model=args.qwen_model
    )
    
    # 執行測試
    tester.run_test(test_size=args.test_size, skip_marked=args.skip_marked)


if __name__ == "__main__":
    main()
