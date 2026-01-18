#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
錯誤題目專用測試腳本

用途：只針對錯誤分析 CSV 中的錯誤題目進行測試
使用相同的 AI 邏輯，但只處理錯誤題目
"""

import csv
import argparse
import logging
import sys
from pathlib import Path
from typing import List, Dict, Set
from dataclasses import dataclass

# 添加當前目錄到路徑，以便導入 ai_model_benchmark_test
script_dir = Path(__file__).resolve().parent
sys.path.insert(0, str(script_dir))

from ai_model_benchmark_test import ModelTester, TestCase, ModelResponse

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)


@dataclass
class ErrorCase:
    """錯誤案例數據結構"""
    message: str
    expected_label: str
    error_type: str
    original_configs: List[str]  # 原始測試中的配置列表


def load_error_cases(csv_path: str) -> List[ErrorCase]:
    """
    從錯誤分析 CSV 中載入錯誤題目
    
    Args:
        csv_path: 錯誤分析 CSV 文件路徑
        
    Returns:
        錯誤案例列表（已去重）
    """
    error_cases = []
    seen_messages: Set[str] = set()
    message_to_configs: Dict[str, List[str]] = {}
    
    with open(csv_path, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        for row in reader:
            message = row.get('留言', '').strip()
            expected_label = row.get('預期標籤', '').strip()
            error_type = row.get('錯誤類型', '').strip()
            config = row.get('配置', '').strip()
            
            if not message or not expected_label:
                continue
            
            # 記錄每個留言出現的配置
            if message not in message_to_configs:
                message_to_configs[message] = []
            if config and config not in message_to_configs[message]:
                message_to_configs[message].append(config)
            
            # 去重：每個留言只保留一次
            if message not in seen_messages:
                seen_messages.add(message)
                error_cases.append(ErrorCase(
                    message=message,
                    expected_label=expected_label,
                    error_type=error_type,
                    original_configs=message_to_configs[message]
                ))
    
    logger.info(f"📊 載入 {len(error_cases)} 筆錯誤題目（已去重）")
    return error_cases


def convert_to_test_cases(error_cases: List[ErrorCase]) -> List[TestCase]:
    """
    將錯誤案例轉換為 TestCase 格式
    
    Args:
        error_cases: 錯誤案例列表
        
    Returns:
        TestCase 列表
    """
    test_cases = []
    for idx, error_case in enumerate(error_cases):
        test_case = TestCase(
            stage=idx + 1,
            stage_name=f"錯誤題目_{idx + 1}",
            proactive_history="",
            reply_history="無",
            current_message=error_case.message,
            expected_label=error_case.expected_label,
            expected_emotion="",
            description=f"錯誤類型: {error_case.error_type}",
            user_name=""
        )
        test_cases.append(test_case)
    
    return test_cases


def main():
    parser = argparse.ArgumentParser(description='錯誤題目專用測試腳本')
    
    # 預設錯誤分析 CSV 路徑
    default_error_csv = Path(__file__).parent.parent / "outputs" / "ai_benchmark" / "error_analysis_all_20260118_184414.csv"
    
    parser.add_argument(
        '--error-csv',
        type=str,
        default=str(default_error_csv),
        help=f'錯誤分析 CSV 文件路徑（預設：{default_error_csv.name}）'
    )
    parser.add_argument(
        '--config',
        type=str,
        default='golden_only',
        choices=['no_rag', 'rag_only', 'golden_only', 'rag_golden'],
        help='RAG 配置（預設：golden_only）'
    )
    parser.add_argument(
        '--output-dir',
        type=str,
        default=None,
        help='輸出目錄（預設：backend/analytics/outputs/ai_benchmark/error_cases/）'
    )
    
    args = parser.parse_args()
    
    # 解析配置
    use_rag = args.config in ['rag_only', 'rag_golden']
    use_golden_rag = args.config in ['golden_only', 'rag_golden']
    
    logger.info(f"🔧 配置: {args.config}")
    logger.info(f"   - use_rag: {use_rag}")
    logger.info(f"   - use_golden_rag: {use_golden_rag}")
    
    # 載入錯誤題目
    error_csv_path = Path(args.error_csv)
    if not error_csv_path.exists():
        logger.error(f"❌ 找不到錯誤分析 CSV 文件: {error_csv_path}")
        return
    
    error_cases = load_error_cases(str(error_csv_path))
    if not error_cases:
        logger.error("❌ 沒有載入任何錯誤題目")
        return
    
    # 轉換為 TestCase
    test_cases = convert_to_test_cases(error_cases)
    
    # 初始化 ModelTester
    tester = ModelTester(
        use_rag=use_rag,
        use_golden_rag=use_golden_rag
    )
    
    # 執行測試
    logger.info(f"🚀 開始測試 {len(test_cases)} 筆錯誤題目...")
    
    # 使用 run_benchmark 的邏輯，但只處理這些錯誤題目
    all_results = []
    for case in test_cases:
        logger.info(f"📝 處理: {case.current_message[:50]}...")
        result = tester._task_unit(case, use_gemini=True)
        all_results.append(result)
    
    # 統計結果
    tester._print_stats(all_results)
    
    # 保存結果
    if args.output_dir:
        output_dir = Path(args.output_dir)
    else:
        output_dir = Path(__file__).parent.parent / "outputs" / "ai_benchmark" / "error_cases"
    
    output_dir.mkdir(parents=True, exist_ok=True)
    
    # 生成輸出文件名
    from datetime import datetime
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_csv_path = output_dir / f"error_cases_{args.config}_{timestamp}.csv"
    
    # 保存詳細 CSV
    tester._save_detailed_csv(all_results, str(output_csv_path))
    
    logger.info(f"✅ 測試完成！結果已保存至: {output_csv_path}")
    
    # 額外統計：錯誤類型分布
    error_type_stats = {}
    for error_case, result in zip(error_cases, all_results):
        error_type = error_case.error_type
        if error_type not in error_type_stats:
            error_type_stats[error_type] = {'total': 0, 'correct': 0}
        
        error_type_stats[error_type]['total'] += 1
        predicted_label = result.response_json.get('Label', 'UNKNOWN')
        if predicted_label == error_case.expected_label:
            error_type_stats[error_type]['correct'] += 1
    
    logger.info("\n📊 錯誤類型統計：")
    for error_type, stats in error_type_stats.items():
        accuracy = (stats['correct'] / stats['total']) * 100 if stats['total'] > 0 else 0
        logger.info(f"  {error_type}: {stats['correct']}/{stats['total']} ({accuracy:.2f}%)")


if __name__ == "__main__":
    main()

