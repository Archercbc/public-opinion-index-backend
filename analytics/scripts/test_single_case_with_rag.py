#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
單條測試案例 RAG 模式測試腳本（Debug 思考模式）
用於測試單條 CSV 數據並查看 AI 的思考鏈
"""

import sys
import csv
from pathlib import Path
from typing import Optional

# 添加項目根目錄到路徑
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.analytics.scripts.ai_model_benchmark_test import ModelTester, TestCase
import logging

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

def test_single_case_from_csv(csv_path: str, row_index: int = 0, use_rag: bool = True, debug_mode: bool = True, target: Optional[str] = None):
    """
    從 CSV 測試集中載入單條數據並測試
    
    Args:
        csv_path: CSV 檔案路徑
        row_index: 要測試的行索引（從 0 開始）
        use_rag: 是否使用 RAG
        debug_mode: 是否啟用 Debug 模式（顯示思考鏈）
        target: 目標立委名稱（如果 CSV 中沒有，則使用此參數，預設為「徐巧芯」）
    """
    csv_file = Path(csv_path)
    if not csv_file.is_absolute():
        # 嘗試從 test_data 目錄解析
        test_data_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "test_data"
        csv_file = test_data_dir / csv_path
    
    if not csv_file.exists():
        logger.error(f"❌ CSV 檔案不存在: {csv_file}")
        return
    
    logger.info(f"📂 載入 CSV: {csv_file.name}")
    
    # 載入測試案例
    test_cases = []
    try:
        with open(csv_file, 'r', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            for idx, row in enumerate(reader):
                if idx == row_index:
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
                    
                    correct_label = (
                        row.get("人工修正後情感標籤", "") or 
                        row.get("判斷後情感標籤", "") or
                        row.get("正確標籤", "") or
                        row.get("correct_label", "") or
                        row.get("ground_truth", "")
                    ).strip().upper()
                    
                    user_name = row.get("用戶名稱", "").strip()
                    
                    # 🔥 嘗試從 CSV 讀取 target（如果有的話）
                    csv_target = (
                        row.get("目標立委", "") or 
                        row.get("target", "") or
                        row.get("立委", "")
                    ).strip()
                    
                    if not current_message or correct_label not in ["POSITIVE", "NEGATIVE"]:
                        logger.error(f"❌ 第 {row_index} 行數據無效：缺少留言或標籤")
                        return
                    
                    test_case = TestCase(
                        stage=1,
                        stage_name=f"test_single_{user_name}_{row_index}",
                        proactive_history="",
                        reply_history=reply_history,
                        current_message=current_message,
                        expected_label=correct_label,
                        expected_emotion="",
                        description=f"單條測試：用戶 {user_name}"
                    )
                    test_case.user_name = user_name
                    test_case.csv_target = csv_target  # 儲存 CSV 中的 target
                    test_cases.append(test_case)
                    break
        
        if not test_cases:
            logger.error(f"❌ 無法載入第 {row_index} 行數據")
            return
        
        test_case = test_cases[0]
        
        # 🔥 確定 target：優先使用 CSV 中的，其次使用參數，最後使用預設值（國民黨立委）
        final_target = target or getattr(test_case, 'csv_target', None) or "徐巧芯"  # 預設為國民黨立委
        
        logger.info(f"\n{'='*80}")
        logger.info(f"📝 測試案例（第 {row_index} 行）")
        logger.info(f"{'='*80}")
        logger.info(f"目標立委: {final_target}")
        logger.info(f"用戶名稱: {test_case.user_name}")
        logger.info(f"留言內容: {test_case.current_message}")
        logger.info(f"上下文: {test_case.reply_history if test_case.reply_history else '無'}")
        logger.info(f"正確標籤: {test_case.expected_label}")
        logger.info(f"{'='*80}\n")
        
        # 創建測試器（啟用 RAG 和 Debug 模式）
        tester = ModelTester(
            target=final_target,
            positive_party="國民黨",
            negative_party="民進黨",
            use_rag=use_rag,
            show_prompt=True,  # 顯示完整提示詞
            debug_mode=debug_mode  # 🔥 啟用 Debug 模式
        )
        
        logger.info(f"🔧 測試配置:")
        logger.info(f"  - RAG 模式: {'啟用' if use_rag else '關閉'}")
        logger.info(f"  - Debug 模式: {'啟用' if debug_mode else '關閉'}")
        if use_rag and hasattr(tester, 'rag_total_count'):
            logger.info(f"  - RAG 集合總數: {tester.rag_total_count} 筆")
        logger.info("")
        
        # 執行測試
        logger.info(f"🚀 開始測試...\n")
        model_config = tester.models["Qwen2.5-14B"]
        result = tester.test_model(model_config, test_case)
        
        # 顯示結果
        logger.info(f"\n{'='*80}")
        logger.info(f"📊 測試結果")
        logger.info(f"{'='*80}")
        
        if result.success:
            predicted_label = result.response_json.get("Label", "UNKNOWN")
            reasoning = result.response_json.get("Reasoning", "")
            confidence = result.response_json.get("Confidence", None)
            
            # 🔥 Debug 模式：顯示思考鏈
            if debug_mode and "Reasoning_Process" in result.response_json:
                reasoning_process = result.response_json["Reasoning_Process"]
                logger.info(f"\n🔍 思考鏈（Reasoning Process）:")
                logger.info(f"  Step0_RAG_Check: {reasoning_process.get('Step0_RAG_Check', 'N/A')}")
                logger.info(f"  Step1_Slang: {reasoning_process.get('Step1_Slang', 'N/A')}")
                logger.info(f"  Step2_Persona: {reasoning_process.get('Step2_Persona', 'N/A')}")
                logger.info(f"  Step3_Entity: {reasoning_process.get('Step3_Entity', 'N/A')}")
                logger.info(f"  Step4_Final_Decision: {reasoning_process.get('Step4_Final_Decision', 'N/A')}")
            
            logger.info(f"\n📋 判斷結果:")
            logger.info(f"  預測標籤: {predicted_label}")
            logger.info(f"  正確標籤: {test_case.expected_label}")
            logger.info(f"  判斷: {'✅ 正確' if predicted_label == test_case.expected_label else '❌ 錯誤'}")
            logger.info(f"  推理: {reasoning}")
            logger.info(f"  信心度: {confidence:.3f}" if confidence is not None else "  信心度: N/A")
            logger.info(f"  回應時間: {result.response_time:.2f} 秒")
            
            # 顯示完整 JSON
            logger.info(f"\n📄 完整 JSON 回應:")
            import json
            logger.info(json.dumps(result.response_json, ensure_ascii=False, indent=2))
        else:
            logger.error(f"❌ 測試失敗: {result.error}")
            logger.error(f"  錯誤訊息: {result.error}")
        
        logger.info(f"{'='*80}\n")
        
    except Exception as e:
        logger.error(f"❌ 測試失敗: {e}")
        import traceback
        logger.error(traceback.format_exc())

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="單條測試案例 RAG 模式測試（Debug 思考模式）")
    parser.add_argument("csv_path", type=str, help="CSV 檔案路徑（相對於 test_data 目錄或絕對路徑）")
    parser.add_argument("--row", type=int, default=0, help="要測試的行索引（從 0 開始，預設 0）")
    parser.add_argument("--target", type=str, default=None, help="目標立委名稱（如果 CSV 中沒有，則使用此參數，預設為「徐巧芯」）")
    parser.add_argument("--no-rag", action="store_true", help="不使用 RAG")
    parser.add_argument("--no-debug", action="store_true", help="不啟用 Debug 模式")
    
    args = parser.parse_args()
    
    test_single_case_from_csv(
        csv_path=args.csv_path,
        row_index=args.row,
        use_rag=not args.no_rag,
        debug_mode=not args.no_debug,
        target=args.target
    )

