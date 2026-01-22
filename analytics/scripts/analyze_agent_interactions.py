#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
分析 Agent 交互記錄 JSON，評估系統改善情況
"""

import json
import sys
import os
from pathlib import Path
from typing import Dict, Any, List
from collections import defaultdict

# Windows 終端編碼問題處理
if sys.platform == 'win32':
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8')

PROJECT_ROOT = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))


def analyze_improvement(json_path: str):
    """分析 Agent 交互記錄，評估改善情況"""
    
    with open(json_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    iterations = data.get('iterations', [])
    
    if len(iterations) < 2:
        print("⚠️  需要至少 2 次迭代才能進行比較分析")
        return
    
    print("=" * 80)
    print("📊 Agent 交互記錄分析報告")
    print("=" * 80)
    
    # 1. Agent A 記錄狀態
    print("\n【1. Agent A 記錄狀態】")
    agent_a_counts = []
    for i, iter_data in enumerate(iterations, 1):
        agent_a_count = len(iter_data.get('agent_a', []))
        agent_a_counts.append(agent_a_count)
        status = "✅ 有記錄" if agent_a_count > 0 else "❌ 無記錄"
        print(f"   迭代 {i}: {agent_a_count} 筆記錄 - {status}")
    
    if all(count == 0 for count in agent_a_counts):
        print("   ⚠️  警告：所有迭代的 Agent A 記錄都為空，可能記錄功能未正常運作")
    
    # 2. Agent B 處理的失敗案例數量
    print("\n【2. Agent B 處理的失敗案例數量變化】")
    failure_case_counts = []
    for i, iter_data in enumerate(iterations, 1):
        agent_b = iter_data.get('agent_b')
        if agent_b:
            failure_cases = agent_b.get('input', {}).get('failure_cases', [])
            task_count = agent_b.get('output', {}).get('task_count', 0)
            failure_case_counts.append(len(failure_cases))
            print(f"   迭代 {i}: {len(failure_cases)} 個失敗案例 → {task_count} 個研究任務")
        else:
            failure_case_counts.append(0)
            print(f"   迭代 {i}: 無 Agent B 記錄")
    
    if len(failure_case_counts) >= 2:
        reduction = failure_case_counts[0] - failure_case_counts[-1]
        reduction_pct = (reduction / failure_case_counts[0] * 100) if failure_case_counts[0] > 0 else 0
        print(f"\n   📈 改善：失敗案例從 {failure_case_counts[0]} 減少到 {failure_case_counts[-1]}（減少 {reduction} 個，{reduction_pct:.1f}%）")
    
    # 3. Agent C 生成的 RAG 條目
    print("\n【3. Agent C 生成的 RAG 條目數量】")
    rag_entry_counts = []
    all_terms = set()
    for i, iter_data in enumerate(iterations, 1):
        agent_c_list = iter_data.get('agent_c', [])
        successful_entries = [entry for entry in agent_c_list if entry.get('output', {}).get('success', False)]
        rag_entry_counts.append(len(successful_entries))
        
        # 收集所有學習到的詞彙
        for entry in successful_entries:
            rag_entry = entry.get('output', {}).get('rag_entry', {})
            keywords = rag_entry.get('keywords', [])
            if keywords:
                all_terms.update(keywords)
        
        print(f"   迭代 {i}: {len(successful_entries)} 個成功生成的 RAG 條目")
    
    print(f"\n   📚 總共學習到 {len(all_terms)} 個關鍵詞彙")
    
    # 4. 失敗案例詳細分析
    print("\n【4. 失敗案例詳細分析】")
    
    # 收集所有失敗案例的訊息
    all_failure_messages = {}
    for i, iter_data in enumerate(iterations, 1):
        agent_b = iter_data.get('agent_b')
        if agent_b:
            failure_cases = agent_b.get('input', {}).get('failure_cases', [])
            for case in failure_cases:
                message = case.get('message', '')
                expected = case.get('expected_label', '')
                predicted = case.get('predicted_label', '')
                confidence = case.get('confidence', 0)
                
                if message not in all_failure_messages:
                    all_failure_messages[message] = []
                
                all_failure_messages[message].append({
                    'iteration': i,
                    'expected': expected,
                    'predicted': predicted,
                    'confidence': confidence,
                    'is_correct': expected == predicted
                })
    
    # 分析改善情況
    improved_cases = []
    still_failing_cases = []
    new_failing_cases = []
    
    for message, history in all_failure_messages.items():
        if len(history) == 1:
            # 只在一個迭代中出現
            if history[0]['iteration'] == len(iterations):
                new_failing_cases.append(message)
            else:
                still_failing_cases.append(message)
        else:
            # 在多個迭代中出現
            first_iter = history[0]
            last_iter = history[-1]
            
            if not first_iter['is_correct'] and last_iter['is_correct']:
                improved_cases.append({
                    'message': message,
                    'from': f"{first_iter['predicted']} (信心度: {first_iter['confidence']})",
                    'to': f"{last_iter['predicted']} (信心度: {last_iter['confidence']})",
                    'expected': last_iter['expected']
                })
            elif not last_iter['is_correct']:
                still_failing_cases.append(message)
    
    print(f"\n   ✅ 改善案例：{len(improved_cases)} 個")
    for case in improved_cases[:5]:  # 只顯示前 5 個
        print(f"      - 「{case['message'][:50]}...」")
        print(f"        從 {case['from']} → {case['to']} (預期: {case['expected']})")
    
    print(f"\n   ❌ 仍失敗案例：{len(still_failing_cases)} 個")
    for msg in still_failing_cases[:5]:  # 只顯示前 5 個
        print(f"      - 「{msg[:50]}...」")
    
    if new_failing_cases:
        print(f"\n   ⚠️  新失敗案例：{len(new_failing_cases)} 個")
        for msg in new_failing_cases[:3]:
            print(f"      - 「{msg[:50]}...」")
    
    # 5. RAG 條目品質分析
    print("\n【5. RAG 條目品質分析】")
    
    label_distribution = defaultdict(int)
    logic_gate_count = 0
    
    for iter_data in iterations:
        agent_c_list = iter_data.get('agent_c', [])
        for entry in agent_c_list:
            rag_entry = entry.get('output', {}).get('rag_entry')
            if rag_entry:
                label = rag_entry.get('label', '')
                label_distribution[label] += 1
                if label == 'LOGIC_GATE':
                    logic_gate_count += 1
    
    print(f"   標籤分布：")
    for label, count in sorted(label_distribution.items(), key=lambda x: x[1], reverse=True):
        print(f"      {label}: {count} 個")
    
    total_entries = sum(label_distribution.values())
    if total_entries > 0:
        logic_gate_ratio = logic_gate_count / total_entries * 100
        print(f"\n   邏輯門比例：{logic_gate_ratio:.1f}% ({logic_gate_count}/{total_entries})")
    
    # 6. 總結
    print("\n" + "=" * 80)
    print("📈 總結")
    print("=" * 80)
    
    if len(failure_case_counts) >= 2:
        if failure_case_counts[-1] < failure_case_counts[0]:
            improvement_rate = (failure_case_counts[0] - failure_case_counts[-1]) / failure_case_counts[0] * 100
            print(f"✅ 系統有明顯改善：")
            print(f"   - 失敗案例減少 {improvement_rate:.1f}%")
            print(f"   - {len(improved_cases)} 個案例從錯誤變正確")
            print(f"   - 學習到 {len(all_terms)} 個關鍵詞彙")
        else:
            print(f"⚠️  系統改善有限：")
            print(f"   - 失敗案例數量未減少")
            print(f"   - 仍有 {len(still_failing_cases)} 個案例持續失敗")
    
    if all(count == 0 for count in agent_a_counts):
        print(f"\n⚠️  注意：Agent A 記錄功能可能未正常運作，建議檢查 `_log_agent_a_from_csv` 方法")


if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="分析 Agent 交互記錄 JSON")
    parser.add_argument("json_path", help="JSON 文件路徑")
    
    args = parser.parse_args()
    
    analyze_improvement(args.json_path)
