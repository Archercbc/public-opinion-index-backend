#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
標註 Test Dataset 腳本

功能：
1. 讀取 test_dataset CSV
2. 使用 AI 模型重新判斷（包含信心度）
3. 輸出標註後的 CSV（包含信心度）
"""

import csv
import logging
import os
import sys
from typing import Dict, List, Any, Optional
from pathlib import Path
from datetime import datetime

# 添加 backend 目錄到路徑
SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"

sys.path.insert(0, str(BACKEND_DIR))
sys.path.insert(0, str(BACKEND_DIR / "crawler"))

from ollama_analyzer import OllamaAnalyzer

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s'
)
logger = logging.getLogger(__name__)

# 輸出目錄
TEST_DATA_DIR = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "test_dataset"
TEST_DATA_DIR.mkdir(parents=True, exist_ok=True)


class TestDatasetAnnotator:
    """測試集標註器"""
    
    def __init__(self, model_name: str = "qwen2.5:14b", use_rag: bool = True):
        """
        初始化
        
        Args:
            model_name: Ollama 模型名稱
            use_rag: 是否使用 RAG 系統
        """
        self.analyzer = OllamaAnalyzer(model_name=model_name, use_rag=use_rag)
    
    def read_test_dataset(self, csv_path: Path) -> List[Dict[str, Any]]:
        """
        讀取測試集 CSV
        
        Args:
            csv_path: CSV 檔案路徑
        
        Returns:
            資料列表
        """
        logger.info(f"正在讀取測試集: {csv_path}")
        
        data = []
        with open(csv_path, 'r', encoding='utf-8-sig') as f:
            reader = csv.DictReader(f)
            for row in reader:
                data.append(row)
        
        logger.info(f"✅ 成功讀取 {len(data)} 筆資料")
        return data
    
    def annotate_with_confidence(self, row: Dict[str, Any], 
                                target: str = "徐巧芯",
                                positive_party: str = "國民黨",
                                negative_party: str = "民進黨") -> Dict[str, Any]:
        """
        使用 AI 模型標註信心度
        
        Args:
            row: CSV 行資料
            target: 目標人物
            positive_party: 正面政黨
            negative_party: 負面政黨
        
        Returns:
            標註結果（包含信心度）
        """
        try:
            user_name = row.get("用戶名稱", "")
            current_message = row.get("留言內容", "")
            context = row.get("上下文", "")
            
            # 構建 combined_content
            if context:
                combined_content = f"{context}\n{current_message}"
            else:
                combined_content = current_message
            
            # 構建 Prompt
            prompt = self.analyzer.build_prompt(
                combined_content=combined_content,
                user_name=user_name,
                target=target,
                positive_party=positive_party,
                negative_party=negative_party,
                mode="legislators",
                layered_comments=None
            )
            
            # 調用 Ollama
            response_text = self.analyzer.call_ollama(prompt, max_retries=2)
            
            if not response_text:
                return {
                    "success": False,
                    "error": "Ollama API 無回應"
                }
            
            # 解析 JSON
            result = self.analyzer.parse_json_response(response_text)
            
            if not result:
                return {
                    "success": False,
                    "error": "無法解析 JSON 回應"
                }
            
            # 獲取 RAG 相似度
            _, similarity = self.analyzer.get_dynamic_few_shot(context, current_message)
            
            return {
                "success": True,
                "label": result.get("Label", ""),
                "emotion": result.get("Emotion", ""),
                "reasoning": result.get("Reasoning", ""),
                "confidence": result.get("Confidence", None),
                "similarity": similarity
            }
            
        except Exception as e:
            logger.error(f"❌ 標註失敗: {e}")
            return {
                "success": False,
                "error": str(e)
            }
    
    def export_annotated_csv(self, data: List[Dict[str, Any]], 
                            original_path: Path, output_suffix: str = "annotated") -> Path:
        """
        輸出標註後的 CSV
        
        Args:
            data: 標註後的資料列表
            original_path: 原始 CSV 路徑
            output_suffix: 輸出檔案後綴
        
        Returns:
            輸出檔案路徑
        """
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        output_filename = original_path.stem + f"_{output_suffix}_{timestamp}.csv"
        output_path = TEST_DATA_DIR / output_filename
        
        with open(output_path, 'w', newline='', encoding='utf-8-sig') as f:
            writer = csv.writer(f)
            
            # 寫入標題行
            writer.writerow([
                "用戶名稱",
                "留言內容",
                "上下文",
                "正確標籤",
                "AI判斷標籤",
                "留言類型",
                "原因",
                "信心度",
                "相似度",
                "AI判斷原因"
            ])
            
            # 寫入數據行
            for row in data:
                annotation = row.get("annotation", {})
                
                writer.writerow([
                    row.get("用戶名稱", ""),
                    row.get("留言內容", ""),
                    row.get("上下文", ""),
                    row.get("正確標籤", ""),
                    annotation.get("label", ""),
                    row.get("留言類型", ""),
                    row.get("原因", ""),
                    f"{annotation.get('confidence', ''):.3f}" if annotation.get('confidence') is not None else "",
                    f"{annotation.get('similarity', 0.0):.3f}" if annotation.get('similarity') is not None else "0.000",
                    annotation.get("reasoning", "")
                ])
        
        logger.info(f"✅ 標註後的 CSV 已輸出至: {output_path} (共 {len(data)} 筆)")
        return output_path
    
    def run(self, csv_path: str, target: str = "徐巧芯",
            positive_party: str = "國民黨", negative_party: str = "民進黨"):
        """
        執行標註流程
        
        Args:
            csv_path: 測試集 CSV 路徑
            target: 目標人物
            positive_party: 正面政黨
            negative_party: 負面政黨
        """
        logger.info("="*80)
        logger.info("開始標註 Test Dataset（包含信心度）")
        logger.info("="*80)
        
        # 1. 讀取測試集
        csv_file = Path(csv_path)
        if not csv_file.is_absolute():
            csv_file = TEST_DATA_DIR / csv_path
        
        if not csv_file.exists():
            logger.error(f"❌ 檔案不存在: {csv_file}")
            return
        
        data = self.read_test_dataset(csv_file)
        
        # 2. 標註每筆資料
        logger.info(f"\n開始標註 {len(data)} 筆資料...")
        annotated_data = []
        success_count = 0
        error_count = 0
        
        for i, row in enumerate(data, 1):
            if i % 50 == 0:
                logger.info(f"已處理 {i}/{len(data)} 筆...")
            
            annotation = self.annotate_with_confidence(
                row, target, positive_party, negative_party
            )
            
            if annotation.get("success"):
                row["annotation"] = annotation
                annotated_data.append(row)
                success_count += 1
            else:
                logger.warning(f"⚠️ 第 {i} 筆標註失敗: {annotation.get('error')}")
                error_count += 1
        
        logger.info(f"\n標註完成：成功 {success_count} 筆，失敗 {error_count} 筆")
        
        # 3. 輸出標註後的 CSV
        if annotated_data:
            output_path = self.export_annotated_csv(annotated_data, csv_file)
            logger.info(f"\n✅ 標註完成！輸出檔案: {output_path}")
        else:
            logger.warning("⚠️ 沒有成功標註任何資料")


def main():
    """主函數"""
    import argparse
    
    parser = argparse.ArgumentParser(description="標註 Test Dataset")
    parser.add_argument("csv_path", help="測試集 CSV 檔案路徑")
    parser.add_argument("--target", default="徐巧芯", help="目標人物")
    parser.add_argument("--positive-party", default="國民黨", help="正面政黨")
    parser.add_argument("--negative-party", default="民進黨", help="負面政黨")
    parser.add_argument("--model", default="qwen2.5:14b", help="Ollama 模型名稱")
    parser.add_argument("--no-rag", action="store_true", help="不使用 RAG")
    
    args = parser.parse_args()
    
    annotator = TestDatasetAnnotator(
        model_name=args.model,
        use_rag=not args.no_rag
    )
    
    annotator.run(
        csv_path=args.csv_path,
        target=args.target,
        positive_party=args.positive_party,
        negative_party=args.negative_party
    )


if __name__ == "__main__":
    main()

