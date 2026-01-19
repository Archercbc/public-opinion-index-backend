#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Golden RAG 規模化測試自動化腳本

功能：
1. 從完整的 Golden RAG collection 中隨機選取不同數量（200, 400, 800等）
2. 創建臨時的 Golden RAG collection（只包含選取的條目）
3. 運行基準測試
4. 比較不同規模下的準確率
5. 與 auto_daily_slang_rag.py 串接（可選）

目的：驗證 Golden RAG 數量與準確率的關係
"""

import sys
import random
import logging
import argparse
from pathlib import Path
from typing import List, Dict, Any, Optional
from datetime import datetime

# 添加項目根目錄到路徑
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.analytics.scripts.ai_model_benchmark_test import ModelTester
import chromadb
from chromadb.config import Settings

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)


class GoldenRAGScaler:
    """Golden RAG 規模化測試器"""
    
    def __init__(self, base_collection_name: str = "political_stance_golden_knowledge_bge_m3"):
        """
        初始化
        
        Args:
            base_collection_name: 基礎 Golden RAG collection 名稱
        """
        self.base_collection_name = base_collection_name
        self.chroma_client = chromadb.PersistentClient(
            path=str(PROJECT_ROOT / "backend" / "analytics" / "chroma_db"),
            settings=Settings(anonymized_telemetry=False)
        )
        
    def get_all_golden_rag_items(self) -> List[Dict[str, Any]]:
        """
        獲取所有 Golden RAG 條目
        
        Returns:
            List[Dict]: 包含所有條目的列表，每個條目包含 id, document, metadata
        """
        try:
            base_collection = self.chroma_client.get_collection(name=self.base_collection_name)
            all_data = base_collection.get(include=['documents', 'metadatas'])
            
            items = []
            for i, doc_id in enumerate(all_data['ids']):
                items.append({
                    'id': doc_id,
                    'document': all_data['documents'][i],
                    'metadata': all_data['metadatas'][i]
                })
            
            logger.info(f"✅ 從 {self.base_collection_name} 獲取 {len(items)} 筆 Golden RAG 條目")
            return items
            
        except Exception as e:
            logger.error(f"❌ 獲取 Golden RAG 條目失敗: {e}")
            return []
    
    def create_temp_collection(self, items: List[Dict[str, Any]], size: int, 
                               seed: int = 42) -> str:
        """
        創建臨時的 Golden RAG collection（包含隨機選取的條目）
        
        Args:
            items: 所有可用的 Golden RAG 條目
            size: 要選取的條目數量
            seed: 隨機種子（確保可重現）
        
        Returns:
            str: 臨時 collection 名稱
        """
        if len(items) < size:
            logger.warning(f"⚠️  可用條目數 ({len(items)}) 少於目標數量 ({size})，使用所有條目")
            selected_items = items
        else:
            random.seed(seed)
            selected_items = random.sample(items, size)
        
        temp_collection_name = f"{self.base_collection_name}_temp_{size}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        
        try:
            # 創建臨時 collection
            temp_collection = self.chroma_client.create_collection(
                name=temp_collection_name,
                metadata={"description": f"Temporary Golden RAG collection with {size} items"}
            )
            
            # 添加選取的條目
            documents = [item['document'] for item in selected_items]
            metadatas = [item['metadata'] for item in selected_items]
            ids = [item['id'] for item in selected_items]
            
            temp_collection.add(
                documents=documents,
                metadatas=metadatas,
                ids=ids
            )
            
            logger.info(f"✅ 創建臨時 collection: {temp_collection_name} ({len(selected_items)} 筆)")
            return temp_collection_name
            
        except Exception as e:
            logger.error(f"❌ 創建臨時 collection 失敗: {e}")
            return None
    
    def cleanup_temp_collection(self, collection_name: str):
        """清理臨時 collection"""
        try:
            self.chroma_client.delete_collection(name=collection_name)
            logger.info(f"🗑️  已刪除臨時 collection: {collection_name}")
        except Exception as e:
            logger.warning(f"⚠️  刪除臨時 collection 失敗: {e}")
    
    def run_benchmark(self, collection_name: str, csv_path: str, 
                     output_suffix: str = "") -> Optional[str]:
        """
        運行基準測試
        
        Args:
            collection_name: Golden RAG collection 名稱
            csv_path: 測試 CSV 文件路徑
            output_suffix: 輸出文件後綴
        
        Returns:
            str: 輸出 CSV 文件路徑（用於後續分析）
        """
        try:
            tester = ModelTester(
                target="徐巧芯",
                positive_party="國民黨",
                negative_party="民進黨",
                use_rag=False,  # 不使用 training RAG
                use_golden_rag=True,  # 只使用 Golden RAG
                golden_rag_collection_name=collection_name,
                create_if_not_exists=False
            )
            
            # 運行測試（run_benchmark 會自動保存 CSV）
            # 先記錄時間戳，用於查找輸出文件
            timestamp_before = datetime.now()
            
            tester.run_benchmark(
                csv_path=csv_path,
                use_gemini=True,
                output_csv=True
            )
            
            # 查找最新生成的 CSV 文件（在 ai_benchmark 目錄中）
            output_dir = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "ai_benchmark"
            output_dir.mkdir(parents=True, exist_ok=True)
            
            # 查找包含 "golden" 的最新 CSV 文件
            csv_files = list(output_dir.glob("detailed_results_*.csv"))
            if csv_files:
                # 按修改時間排序，取最新的
                latest_csv = max(csv_files, key=lambda p: p.stat().st_mtime)
                # 檢查是否在測試後生成（時間戳在測試開始後）
                if latest_csv.stat().st_mtime >= timestamp_before.timestamp():
                    return str(latest_csv)
            
            logger.warning(f"⚠️  無法找到輸出 CSV 文件")
            return None
            
        except Exception as e:
            logger.error(f"❌ 基準測試失敗: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return None


def run_auto_daily_slang_rag(person: str = "徐巧芯"):
    """
    運行 auto_daily_slang_rag.py 生成新的 Golden RAG 條目
    
    Args:
        person: 目標人物名稱
    
    Returns:
        bool: 是否成功
    """
    try:
        import subprocess
        script_path = PROJECT_ROOT / "backend" / "analytics" / "scripts" / "auto_daily_slang_rag.py"
        
        logger.info(f"🔄 運行 auto_daily_slang_rag.py (目標: {person})...")
        result = subprocess.run(
            [sys.executable, str(script_path), "--person", person],
            capture_output=True,
            text=True,
            cwd=str(PROJECT_ROOT / "backend")
        )
        
        if result.returncode == 0:
            logger.info("✅ auto_daily_slang_rag.py 執行成功")
            return True
        else:
            logger.error(f"❌ auto_daily_slang_rag.py 執行失敗: {result.stderr}")
            return False
            
    except Exception as e:
        logger.error(f"❌ 運行 auto_daily_slang_rag.py 失敗: {e}")
        return False


def main():
    """主函數"""
    parser = argparse.ArgumentParser(description="Golden RAG 規模化測試自動化腳本")
    parser.add_argument(
        "--sizes",
        nargs="+",
        type=int,
        default=[200, 400, 800],
        help="要測試的 Golden RAG 數量列表（預設：200 400 800）"
    )
    parser.add_argument(
        "--csv",
        type=str,
        default="backend/analytics/outputs/test_data/test_data_clean170.csv",
        help="測試 CSV 文件路徑"
    )
    parser.add_argument(
        "--base-collection",
        type=str,
        default="political_stance_golden_knowledge_bge_m3",
        help="基礎 Golden RAG collection 名稱"
    )
    parser.add_argument(
        "--run-daily-slang",
        action="store_true",
        help="是否先運行 auto_daily_slang_rag.py 生成新的條目"
    )
    parser.add_argument(
        "--person",
        type=str,
        default="徐巧芯",
        help="目標人物名稱（用於 auto_daily_slang_rag.py）"
    )
    parser.add_argument(
        "--keep-temp",
        action="store_true",
        help="保留臨時 collection（預設會刪除）"
    )
    
    args = parser.parse_args()
    
    logger.info("="*80)
    logger.info("🎯 Golden RAG 規模化測試自動化腳本")
    logger.info("="*80)
    
    # 1. 可選：運行 auto_daily_slang_rag.py
    if args.run_daily_slang:
        logger.info("\n📝 第一步：運行 auto_daily_slang_rag.py 生成新的 Golden RAG 條目...")
        if not run_auto_daily_slang_rag(args.person):
            logger.warning("⚠️  auto_daily_slang_rag.py 執行失敗，繼續使用現有條目...")
    
    # 2. 初始化測試器
    logger.info("\n📊 第二步：初始化 Golden RAG 規模化測試器...")
    scaler = GoldenRAGScaler(base_collection_name=args.base_collection)
    
    # 3. 獲取所有 Golden RAG 條目
    logger.info("\n📚 第三步：獲取所有 Golden RAG 條目...")
    all_items = scaler.get_all_golden_rag_items()
    
    if not all_items:
        logger.error("❌ 沒有找到任何 Golden RAG 條目，請先運行 seed_golden_rag_knowledge.py")
        return 1
    
    max_size = max(args.sizes)
    if len(all_items) < max_size:
        logger.warning(f"⚠️  可用條目數 ({len(all_items)}) 少於最大測試數量 ({max_size})")
        logger.warning(f"   將調整測試數量為: {[s for s in args.sizes if s <= len(all_items)]}")
        args.sizes = [s for s in args.sizes if s <= len(all_items)]
    
    # 4. 對每個規模運行測試
    logger.info(f"\n🧪 第四步：開始測試不同規模的 Golden RAG...")
    logger.info(f"   測試規模: {args.sizes}")
    logger.info(f"   測試文件: {args.csv}")
    
    results_summary = []
    temp_collections = []
    
    for size in sorted(args.sizes):
        logger.info(f"\n{'='*60}")
        logger.info(f"📊 測試規模: {size} 筆")
        logger.info(f"{'='*60}")
        
        # 創建臨時 collection
        temp_collection_name = scaler.create_temp_collection(all_items, size, seed=42)
        if not temp_collection_name:
            logger.error(f"❌ 無法創建臨時 collection，跳過規模 {size}")
            continue
        
        temp_collections.append(temp_collection_name)
        
        # 運行測試
        output_csv = scaler.run_benchmark(
            collection_name=temp_collection_name,
            csv_path=args.csv,
            output_suffix=f"_golden_{size}"
        )
        
        if output_csv:
            results_summary.append({
                'size': size,
                'collection': temp_collection_name,
                'output_csv': output_csv
            })
            logger.info(f"✅ 規模 {size} 測試完成，結果保存至: {output_csv}")
        else:
            logger.error(f"❌ 規模 {size} 測試失敗")
    
    # 5. 輸出總結
    logger.info(f"\n{'='*80}")
    logger.info("📈 測試結果總結")
    logger.info(f"{'='*80}")
    
    summary_csv_path = PROJECT_ROOT / "backend" / "analytics" / "outputs" / "ai_benchmark" / f"golden_rag_scaling_summary_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
    summary_csv_path.parent.mkdir(parents=True, exist_ok=True)
    
    import csv
    with open(summary_csv_path, 'w', encoding='utf-8-sig', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['規模', 'Collection名稱', '輸出CSV路徑'])
        
        for result in results_summary:
            size = result['size']
            logger.info(f"\n規模 {size} 筆:")
            logger.info(f"  Collection: {result['collection']}")
            logger.info(f"  輸出 CSV: {result['output_csv']}")
            writer.writerow([size, result['collection'], result['output_csv']])
    
    logger.info(f"\n📄 總結 CSV 已保存至: {summary_csv_path}")
    
    # 6. 清理臨時 collection
    if not args.keep_temp:
        logger.info(f"\n🗑️  清理臨時 collections...")
        for collection_name in temp_collections:
            scaler.cleanup_temp_collection(collection_name)
    
    logger.info(f"\n✅ 所有測試完成！")
    return 0


if __name__ == "__main__":
    exit(main())

