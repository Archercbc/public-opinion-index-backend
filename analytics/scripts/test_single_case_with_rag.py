#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
單條測試案例 RAG 模式測試腳本（Debug 思考模式）
用於測試單條 CSV 數據並查看 AI 的思考鏈
"""

import sys
import csv
import random
from pathlib import Path
from typing import Optional, List

# 添加項目根目錄到路徑
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.analytics.scripts.ai_model_benchmark_test import ModelTester, TestCase
import logging

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)

def test_single_case_from_csv(csv_path: str = "sentiment_rerun_test_20260101_142056.csv", row_index: int = 0, use_rag: bool = True, use_golden_rag: bool = False, debug_mode: bool = True, target: Optional[str] = None, random_rows: Optional[int] = None, previous_results_path: Optional[str] = None, force_rag_display: bool = False):
    """
    從 CSV 測試集中載入單條數據並測試
    
    Args:
        csv_path: CSV 檔案路徑
        row_index: 要測試的行索引（從 0 開始）
        use_rag: 是否使用主 RAG
        use_golden_rag: 是否使用 Golden RAG（黃金知識庫）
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
    
    # 🔥 v9.1：載入之前的測試結果（如果提供）
    previous_results = {}
    if previous_results_path:
        prev_file = Path(previous_results_path)
        if not prev_file.is_absolute():
            test_results_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "test_results"
            prev_file = test_results_dir / previous_results_path
        
        if prev_file.exists():
            try:
                import json
                with open(prev_file, 'r', encoding='utf-8') as f:
                    prev_data = json.load(f)
                    # 建立映射：csv_row_index -> previous_result
                    for result in prev_data.get("test_results", []):
                        row_idx = result.get("csv_row_index")
                        if row_idx is not None:
                            previous_results[row_idx] = {
                                "ai_label": result.get("ai_label"),
                                "is_correct": result.get("is_correct", False),
                                "confidence": result.get("confidence"),
                                "reasoning": result.get("reasoning", "")
                            }
                logger.info(f"📚 載入之前的測試結果: {len(previous_results)} 筆（來自 {prev_file.name}）")
            except Exception as e:
                logger.warning(f"⚠️  無法載入之前的測試結果: {e}")
        else:
            logger.warning(f"⚠️  之前的測試結果檔案不存在: {prev_file}")
    
    # 🔥 載入所有有效的測試案例
    all_test_cases = []
    try:
        with open(csv_file, 'r', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            for idx, row in enumerate(reader):
                # 🔥 修復：清理所有欄位名稱的前後空格（CSV 可能有前導/後導空格）
                cleaned_row = {k.strip(): v for k, v in row.items()}
                
                # 標準化欄位映射
                current_message = (
                    cleaned_row.get("當前留言", "") or 
                    cleaned_row.get("留言內容", "") or
                    cleaned_row.get("current_message", "")
                ).strip()
                
                # 🔥 修復：處理欄位名稱前後可能有空格的情況
                correct_label = (
                    cleaned_row.get("人工修正後情感標籤", "") or 
                    cleaned_row.get("判斷後情感標籤", "") or
                    cleaned_row.get("正確標籤", "") or
                    cleaned_row.get("correct_label", "") or
                    cleaned_row.get("ground_truth", "")
                ).strip().upper()
                
                if current_message and correct_label in ["POSITIVE", "NEGATIVE"]:
                    all_test_cases.append((idx, cleaned_row))  # 使用清理後的 row
        
        if not all_test_cases:
            logger.error(f"❌ CSV 檔案中沒有有效的測試案例")
            return
        
        # 🔥 確定要測試的行
        if random_rows is not None:
            # 隨機測試模式：隨機選擇 0-10 行（或指定的行數）
            max_rows = min(random_rows, len(all_test_cases))
            selected_indices = random.sample(range(len(all_test_cases)), max_rows)
            selected_rows = [all_test_cases[i] for i in selected_indices]
            logger.info(f"🎲 隨機選擇 {max_rows} 行進行測試：{[idx for idx, _ in selected_rows]}")
        else:
            # 單行測試模式：只測試指定的行
            if row_index >= len(all_test_cases):
                logger.error(f"❌ 行索引 {row_index} 超出範圍（CSV 共有 {len(all_test_cases)} 行有效數據）")
                return
            selected_rows = [all_test_cases[row_index]]
        
        # 🔥 收集所有測試結果
        all_test_results = []
        
        # 🔥 遍歷選中的行進行測試
        for test_idx, (csv_row_idx, row) in enumerate(selected_rows):
            if len(selected_rows) > 1:
                logger.info(f"\n{'='*80}")
                logger.info(f"📝 測試案例 {test_idx + 1}/{len(selected_rows)}（CSV 第 {csv_row_idx} 行）")
                logger.info(f"{'='*80}")
            
            # 載入測試案例
            test_cases = []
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
            
            user_name = row.get("用戶名稱", "").strip()
            
            # 🔥 嘗試從 CSV 讀取 target（如果有的話）
            csv_target = (
                row.get("目標立委", "") or 
                row.get("target", "") or
                row.get("立委", "")
            ).strip()
            
            # 🔥 重新讀取 correct_label（確保使用當前行的正確標籤）
            correct_label = (
                row.get("人工修正後情感標籤", "") or 
                row.get("判斷後情感標籤", "") or
                row.get("正確標籤", "") or
                row.get("correct_label", "") or
                row.get("ground_truth", "")
            ).strip().upper()
            
            test_case = TestCase(
                stage=1,
                stage_name=f"test_single_{user_name}_{csv_row_idx}",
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
            
            if not test_cases:
                logger.error(f"❌ 無法載入第 {csv_row_idx} 行數據")
                continue
            
            test_case = test_cases[0]
            
            # 🔥 確定 target：優先使用 CSV 中的，其次使用參數，最後使用預設值（國民黨立委）
            final_target = target or getattr(test_case, 'csv_target', None) or "徐巧芯"  # 預設為國民黨立委
            
            if len(selected_rows) == 1:
                logger.info(f"\n{'='*80}")
                logger.info(f"📝 測試案例（第 {csv_row_idx} 行）")
                logger.info(f"{'='*80}")
            logger.info(f"目標立委: {final_target}")
            logger.info(f"用戶名稱: {test_case.user_name}")
            logger.info(f"留言內容: {test_case.current_message}")
            logger.info(f"上下文: {test_case.reply_history if test_case.reply_history else '無'}")
            logger.info(f"正確標籤: {test_case.expected_label}")
            if len(selected_rows) == 1:
                logger.info(f"{'='*80}\n")
            
            # 創建測試器（啟用 RAG 和 Debug 模式）
            # 🔥 注意：如果所有測試案例的 target 相同，可以在循環外創建一次以提高效率
            # 但為了支持每個案例可能有不同的 target，我們在循環內創建
            tester = ModelTester(
                target=final_target,
                positive_party="國民黨",
                negative_party="民進黨",
                use_rag=use_rag,
                use_golden_rag=use_golden_rag,  # 🔥 v7.4：支援 Golden RAG
                show_prompt=False,  # 🔥 v9.0：關閉提示詞輸出，減少日誌噪音
                debug_mode=debug_mode  # 🔥 啟用 Debug 模式
            )
            
            if test_idx == 0:  # 只在第一次顯示配置
                logger.info(f"🔧 測試配置:")
                logger.info(f"  - 主 RAG 模式: {'啟用' if use_rag else '關閉'}")
                logger.info(f"  - Golden RAG 模式: {'啟用' if use_golden_rag else '關閉'}")
                logger.info(f"  - Debug 模式: {'啟用' if debug_mode else '關閉'}")

                # 檢查 RAG 實際狀態
                if hasattr(tester, 'use_rag') and hasattr(tester, 'use_golden_rag'):
                    actual_rag = tester.use_rag
                    actual_golden_rag = tester.use_golden_rag
                    if actual_rag != use_rag or actual_golden_rag != use_golden_rag:
                        logger.warning("⚠️ RAG 狀態不一致（可能 ChromaDB 未安裝）:")
                        logger.warning(f"  - 請求主 RAG: {'啟用' if use_rag else '關閉'} → 實際: {'啟用' if actual_rag else '關閉'}")
                        logger.warning(f"  - 請求黃金 RAG: {'啟用' if use_golden_rag else '關閉'} → 實際: {'啟用' if actual_golden_rag else '關閉'}")

                if use_rag and hasattr(tester, 'rag_total_count'):
                    logger.info(f"  - 主 RAG 集合總數: {tester.rag_total_count} 筆")
                if use_golden_rag and hasattr(tester, 'golden_rag_collection') and tester.golden_rag_collection:
                    try:
                        golden_count = len(tester.golden_rag_collection.get().get('ids', []))
                        logger.info(f"  - Golden RAG 集合總數: {golden_count} 筆")
                    except:
                        pass
                logger.info("")
            
            # 執行測試
            if len(selected_rows) == 1:
                logger.info(f"🚀 開始測試...\n")
            else:
                logger.info(f"🚀 開始測試案例 {test_idx + 1}/{len(selected_rows)}...\n")
            
            model_config = tester.models["Qwen2.5-14B"]
            result = tester.test_model(model_config, test_case)
            
            # 🔥 收集 RAG 查詢信息（如果可用）
            rag_info = {}
            if hasattr(tester, 'last_rag_query_info'):
                rag_info = tester.last_rag_query_info.copy()

            # 🔥 輸出 RAG 檢索結果
            logger.info("📚 RAG 檢索結果:")
            if rag_info.get('rag_text'):
                logger.info(f"   ✅ RAG 已啟用並檢索到內容")
                logger.info(f"   相似度: {rag_info.get('max_similarity', 0):.3f}")
                logger.info(f"   檢索到的內容: {rag_info.get('rag_text', '')[:200]}...")
                if rag_info.get('contrastive_examples'):
                    pos_example = rag_info['contrastive_examples'].get('positive')
                    neg_example = rag_info['contrastive_examples'].get('negative')
                    if pos_example:
                        logger.info(f"   正面對照案例: {pos_example[0][:100]}...")
                    if neg_example:
                        logger.info(f"   負面對照案例: {neg_example[0][:100]}...")
            logger.info("")

            # 🔥 獲取 Prompt（如果可用）
            prompt_text = ""
            if hasattr(tester, 'last_prompt'):
                prompt_text = tester.last_prompt
            
            # 🔥 構建簡化的測試結果記錄（只保留兩個 LABEL）
            predicted_label = result.response_json.get("Label", "UNKNOWN") if result.success else None
            is_correct = predicted_label == test_case.expected_label if result.success else False
            
            # 🔥 v9.1：比較與之前的結果
            comparison_info = None
            if csv_row_idx in previous_results:
                prev_result = previous_results[csv_row_idx]
                prev_correct = prev_result.get("is_correct", False)
                prev_label = prev_result.get("ai_label")
                
                # 判斷改善情況
                if not prev_correct and is_correct:
                    comparison_status = "改善：從錯誤變正確"
                elif prev_correct and not is_correct:
                    comparison_status = "退步：從正確變錯誤"
                elif prev_correct and is_correct:
                    comparison_status = "維持正確"
                elif not prev_correct and not is_correct:
                    comparison_status = "維持錯誤"
                else:
                    comparison_status = "未知"
                
                comparison_info = {
                    "previous_label": prev_label,
                    "previous_correct": prev_correct,
                    "previous_confidence": prev_result.get("confidence"),
                    "previous_reasoning": prev_result.get("reasoning", ""),
                    "comparison_status": comparison_status,
                    "has_previous_result": True
                }
            else:
                comparison_info = {
                    "has_previous_result": False
                }
            
            test_result_record = {
                "test_index": test_idx + 1,
                "csv_row_index": csv_row_idx,
                "user_name": test_case.user_name,
                "message": test_case.current_message,
                "correct_label": test_case.expected_label,  # 正確標籤（來自 CSV）
                "ai_label": predicted_label,  # AI 判斷標籤
                "is_correct": is_correct,
                "confidence": result.response_json.get("Confidence", None) if result.success else None,
                "reasoning": result.response_json.get("Reasoning", "") if result.success else "",
                "response_time": result.response_time if result.success else None,
                "error": result.error if not result.success else None,
                "rag_info": rag_info,  # 🔥 新增：RAG 檢索信息
                "comparison": comparison_info  # 🔥 v9.1：新增比較信息
            }
            
            # 🔥 Debug 模式：額外保存詳細信息（RAG、Prompt、完整 JSON）
            if debug_mode:
                test_result_record["rag_info"] = rag_info
                test_result_record["prompt"] = prompt_text
                test_result_record["full_response"] = result.response_json if result.success else None
            
            all_test_results.append(test_result_record)
            
            # 顯示結果
            if len(selected_rows) > 1:
                logger.info(f"\n{'='*80}")
                logger.info(f"📊 測試結果 {test_idx + 1}/{len(selected_rows)}（CSV 第 {csv_row_idx} 行）")
                logger.info(f"{'='*80}")
            else:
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
                
                # 🔥 v9.1：顯示與之前結果的比較
                if csv_row_idx in previous_results:
                    prev_result = previous_results[csv_row_idx]
                    prev_label = prev_result.get("ai_label", "N/A")
                    prev_correct = prev_result.get("is_correct", False)
                    comparison_status = test_result_record.get("comparison", {}).get("comparison_status", "")
                    
                    logger.info(f"\n🔄 與之前結果比較:")
                    logger.info(f"  之前標籤: {prev_label} ({'✅ 正確' if prev_correct else '❌ 錯誤'})")
                    logger.info(f"  現在標籤: {predicted_label} ({'✅ 正確' if is_correct else '❌ 錯誤'})")
                    if comparison_status == "改善：從錯誤變正確":
                        logger.info(f"  狀態: 🎉 {comparison_status}")
                    elif comparison_status == "退步：從正確變錯誤":
                        logger.info(f"  狀態: ⚠️  {comparison_status}")
                    else:
                        logger.info(f"  狀態: {comparison_status}")
                
                logger.info(f"  推理: {reasoning}")
                logger.info(f"  信心度: {confidence:.3f}" if confidence is not None else "  信心度: N/A")
                logger.info(f"  回應時間: {result.response_time:.2f} 秒")
                
                # 顯示完整 JSON（只在單行測試或 Debug 模式時顯示）
                if len(selected_rows) == 1 or debug_mode:
                    logger.info(f"\n📄 完整 JSON 回應:")
                    import json
                    logger.info(json.dumps(result.response_json, ensure_ascii=False, indent=2))
            else:
                logger.error(f"❌ 測試失敗: {result.error}")
                logger.error(f"  錯誤訊息: {result.error}")
            
            logger.info(f"{'='*80}\n")
        
        # 🔥 如果測試了多行，顯示統計摘要
        if len(selected_rows) > 1:
            logger.info(f"\n{'='*80}")
            logger.info(f"📊 測試摘要")
            logger.info(f"{'='*80}")
            logger.info(f"總共測試: {len(selected_rows)} 行")
            
            # 計算統計信息
            successful_tests = [r for r in all_test_results if r.get("error") is None]
            correct_predictions = [r for r in successful_tests if r.get("is_correct", False)]
            
            logger.info(f"成功測試: {len(successful_tests)}/{len(selected_rows)}")
            logger.info(f"正確預測: {len(correct_predictions)}/{len(successful_tests)}" if successful_tests else "正確預測: 0/0")
            if successful_tests:
                accuracy = len(correct_predictions) / len(successful_tests) * 100
                logger.info(f"準確率: {accuracy:.2f}%")
            
            # 🔥 v9.1：顯示與之前結果的比較統計
            if previous_results:
                comparison_stats = {
                    "improved": 0,  # 從錯誤變正確
                    "regressed": 0,  # 從正確變錯誤
                    "maintained_correct": 0,  # 維持正確
                    "maintained_error": 0,  # 維持錯誤
                    "new_tests": 0  # 新測試（之前沒有）
                }
                
                for result in successful_tests:
                    comparison = result.get("comparison", {})
                    if comparison.get("has_previous_result"):
                        status = comparison.get("comparison_status", "")
                        if status == "改善：從錯誤變正確":
                            comparison_stats["improved"] += 1
                        elif status == "退步：從正確變錯誤":
                            comparison_stats["regressed"] += 1
                        elif status == "維持正確":
                            comparison_stats["maintained_correct"] += 1
                        elif status == "維持錯誤":
                            comparison_stats["maintained_error"] += 1
                    else:
                        comparison_stats["new_tests"] += 1
                
                logger.info(f"\n🔄 與之前結果比較統計:")
                logger.info(f"  🎉 改善（從錯誤變正確）: {comparison_stats['improved']} 筆")
                logger.info(f"  ⚠️  退步（從正確變錯誤）: {comparison_stats['regressed']} 筆")
                logger.info(f"  ✅ 維持正確: {comparison_stats['maintained_correct']} 筆")
                logger.info(f"  ❌ 維持錯誤: {comparison_stats['maintained_error']} 筆")
                logger.info(f"  🆕 新測試（之前沒有）: {comparison_stats['new_tests']} 筆")
                
                # 計算淨改善
                net_improvement = comparison_stats["improved"] - comparison_stats["regressed"]
                if net_improvement > 0:
                    logger.info(f"  📈 淨改善: +{net_improvement} 筆")
                elif net_improvement < 0:
                    logger.info(f"  📉 淨退步: {net_improvement} 筆")
                else:
                    logger.info(f"  ➡️  無變化")
            
            logger.info(f"{'='*80}\n")
        
        # 🔥 保存測試結果到 JSON 檔案
        import json
        from datetime import datetime
        
        output_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "test_results"
        output_dir.mkdir(parents=True, exist_ok=True)
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        csv_name = Path(csv_path).stem
        output_file = output_dir / f"test_results_{csv_name}_{timestamp}.json"
        
        # 構建完整的輸出結構
        output_data = {
            "metadata": {
                "test_time": datetime.now().isoformat(),
                "csv_file": str(csv_file),
                "test_mode": "random" if random_rows else "single",
                "random_rows": random_rows if random_rows else None,
                "row_index": row_index if not random_rows else None,
                "use_rag": use_rag,
                "use_golden_rag": use_golden_rag,
                "debug_mode": debug_mode,
                "target": target or "徐巧芯",
                "previous_results_path": previous_results_path if previous_results_path else None
            },
            "test_config": {
                "use_rag": use_rag,
                "use_golden_rag": use_golden_rag,
                "debug_mode": debug_mode
            },
            "statistics": {
                "total_tests": len(selected_rows),
                "successful_tests": len([r for r in all_test_results if r.get("error") is None]),
                "correct_predictions": len([r for r in all_test_results if r.get("error") is None and r.get("is_correct", False)]),
                "accuracy": len([r for r in all_test_results if r.get("error") is None and r.get("is_correct", False)]) / len([r for r in all_test_results if r.get("error") is None]) * 100 if len([r for r in all_test_results if r.get("error") is None]) > 0 else 0
            },
            "test_results": all_test_results
        }
        
        # 保存到 JSON 檔案
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(output_data, f, ensure_ascii=False, indent=2)
        
        logger.info(f"💾 測試結果已保存到: {output_file}")
        logger.info(f"   總共 {len(all_test_results)} 筆測試結果")
        logger.info(f"   成功測試: {output_data['statistics']['successful_tests']}/{output_data['statistics']['total_tests']}")
        logger.info(f"   正確預測: {output_data['statistics']['correct_predictions']}/{output_data['statistics']['successful_tests']}")
        if output_data['statistics']['successful_tests'] > 0:
            logger.info(f"   準確率: {output_data['statistics']['accuracy']:.2f}%")
        
    except Exception as e:
        logger.error(f"❌ 測試失敗: {e}")
        import traceback
        logger.error(traceback.format_exc())

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description="單條測試案例 RAG 模式測試（Debug 思考模式）")
    parser.add_argument("csv_path", type=str, nargs='?', default="sentiment_rerun_test_20260101_142056.csv", help="CSV 檔案路徑（預設使用 sentiment_rerun_test_20260101_142056.csv）")
    parser.add_argument("--row", type=int, default=0, help="要測試的行索引（從 0 開始，預設 0）")
    parser.add_argument("--random", type=int, metavar="N", help="隨機測試 N 行（0-10 行，會從 CSV 中隨機選擇）")
    parser.add_argument("--target", type=str, default=None, help="目標立委名稱（如果 CSV 中沒有，則使用此參數，預設為「徐巧芯」）")
    parser.add_argument("--no-rag", action="store_true", help="不使用主 RAG")
    parser.add_argument("--golden-rag", action="store_true", help="使用 Golden RAG（黃金知識庫）", default=True)
    parser.add_argument("--no-debug", action="store_true", help="不啟用 Debug 模式")
    parser.add_argument("--show-rag-info", action="store_true", help="強制顯示 RAG 檢索信息（用於調試）", default=True)
    parser.add_argument("--compare-with", type=str, default=None, help="與之前的測試結果比較（提供 JSON 檔案名稱或路徑）")
    
    args = parser.parse_args()
    
    # 🔥 驗證 random 參數
    if args.random is not None:
        if args.random < 1 or args.random > 10:
            logger.error(f"❌ --random 參數必須在 1-10 之間，當前值：{args.random}")
            sys.exit(1)
    
    test_single_case_from_csv(
        csv_path=args.csv_path,
        row_index=args.row,
        use_rag=not args.no_rag,
        use_golden_rag=args.golden_rag,  # 🔥 v7.4：支援 Golden RAG
        debug_mode=not args.no_debug,
        target=args.target,
        random_rows=args.random,  # 🔥 隨機測試模式
        previous_results_path=args.compare_with,  # 🔥 v9.1：與之前的結果比較
        force_rag_display=args.show_rag_info  # 🔥 新增：強制顯示 RAG 信息
    )

