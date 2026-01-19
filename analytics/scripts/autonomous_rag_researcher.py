#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
閉迴路主動學習主控腳本 v1.0

功能：
1. 自動從 MongoDB 讀取所有立委
2. 為每個立委運行 auto_daily_slang_rag.py 生成 RAG
3. 將生成的 RAG 轉換為 Golden RAG 格式並匯入
4. 生成多種數量集（200, 400, 800等）並進行規模化測試
"""

import sys
import json
import logging
import argparse
import subprocess
from pathlib import Path
from typing import List, Dict, Any, Optional
from datetime import datetime

# 添加項目根目錄到路徑
PROJECT_ROOT = Path(__file__).parent.parent.parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from backend.analytics.scripts.auto_daily_slang_rag import (
    get_all_legislators_from_mongodb,
    Config as SlangConfig
)
from backend.analytics.scripts.seed_golden_rag_knowledge import create_rag_item
from backend.analytics.scripts.ai_model_benchmark_test import ModelTester
from backend.analytics.scripts.test_golden_rag_scaling import GoldenRAGScaler
import chromadb
from chromadb.config import Settings

logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)


class AutonomousRAGResearcher:
    """閉迴路主動學習研究器"""
    
    def __init__(self, base_collection_name: str = "political_stance_golden_knowledge_bge_m3"):
        self.base_collection_name = base_collection_name
        self.chroma_client = chromadb.PersistentClient(
            path=str(PROJECT_ROOT / "backend" / "analytics" / "chroma_db"),
            settings=Settings(anonymized_telemetry=False)
        )
    
    def run_auto_slang_rag_for_all(self) -> Dict[str, List[Dict]]:
        """
        為所有立委運行 auto_daily_slang_rag.py
        
        Returns:
            Dict[str, List[Dict]]: {立委名稱: RAG條目列表}
        """
        logger.info("🔄 步驟 1: 為所有立委生成 RAG...")
        
        # 獲取所有立委
        legislators = get_all_legislators_from_mongodb()
        if not legislators:
            logger.error("❌ 無法從 MongoDB 讀取立委列表")
            return {}
        
        logger.info(f"   找到 {len(legislators)} 位立委")
        
        # 運行 auto_daily_slang_rag.py
        script_path = PROJECT_ROOT / "backend" / "analytics" / "scripts" / "auto_daily_slang_rag.py"
        
        try:
            result = subprocess.run(
                [sys.executable, str(script_path), "--all"],
                capture_output=True,
                text=True,
                cwd=str(PROJECT_ROOT / "backend")
            )
            
            if result.returncode != 0:
                logger.error(f"❌ auto_daily_slang_rag.py 執行失敗: {result.stderr}")
                return {}
            
            logger.info("✅ auto_daily_slang_rag.py 執行成功")
            
            # 讀取生成的 JSON 文件
            date_str = datetime.now().strftime("%Y%m%d")
            merged_file = SlangConfig.OUTPUT_DIR / f"enhanced_slang_all_{date_str}.json"
            
            if not merged_file.exists():
                logger.warning(f"⚠️  未找到合併文件: {merged_file}")
                return {}
            
            with open(merged_file, 'r', encoding='utf-8') as f:
                all_results = json.load(f)
            
            logger.info(f"✅ 讀取到 {len(all_results)} 位立委的 RAG 數據")
            return all_results
            
        except Exception as e:
            logger.error(f"❌ 執行 auto_daily_slang_rag.py 失敗: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return {}
    
    def convert_to_golden_rag_format(self, rag_data: Dict[str, List[Dict]]) -> List[Dict]:
        """
        將 auto_daily_slang_rag 的輸出轉換為 Golden RAG 格式
        
        Args:
            rag_data: {立委名稱: RAG條目列表}
        
        Returns:
            List[Dict]: Golden RAG 格式的條目列表（可直接用於 create_rag_item）
        """
        logger.info("🔄 步驟 2: 轉換為 Golden RAG 格式...")
        
        golden_items = []
        
        for person_name, items in rag_data.items():
            for item in items:
                # 提取關鍵字列表
                keywords = item.get('keywords', [])
                if not keywords:
                    # 如果沒有 keywords，嘗試從 keyword 欄位獲取
                    keyword = item.get('keyword', '')
                    if keyword:
                        keywords = [keyword]
                
                if not keywords or not keywords[0]:
                    continue
                
                # 確定標籤
                label = item.get('label', 'NEGATIVE')
                if label not in ['POSITIVE', 'NEGATIVE', 'NEUTRAL', 'LOGIC_GATE']:
                    # 根據 bias 轉換
                    bias = item.get('bias', 'NEGATIVE')
                    if bias == 'NEGATIVE':
                        label = 'NEGATIVE'
                    elif bias == 'POSITIVE':
                        label = 'POSITIVE'
                    elif bias == 'NEUTRAL':
                        label = 'NEUTRAL'
                    else:
                        label = 'NEGATIVE'
                
                # 處理 LOGIC_GATE
                logic_gate = item.get('logic_gate', '')
                if logic_gate:
                    label = 'LOGIC_GATE'
                
                # 提取含義
                meaning = item.get('meaning', '')
                if not meaning:
                    meaning = item.get('explanation', '')
                if not meaning:
                    meaning = f"{keywords[0]} 相關政治黑話"
                
                # 確定重要性
                importance = item.get('importance', 'high')
                if importance not in ['high', 'medium', 'low']:
                    importance = 'high'
                
                # 使用 create_rag_item 創建 Golden RAG 格式
                try:
                    rag_items = create_rag_item(
                        keywords=keywords,
                        label=label,
                        meaning=meaning,
                        category="dictionary",
                        importance=importance,
                        reason=f"自動研究補強：{person_name} - {keywords[0]}"
                    )
                    
                    golden_items.extend(rag_items)
                except Exception as e:
                    logger.warning(f"⚠️  轉換條目失敗 [{keywords[0]}]: {e}")
                    continue
        
        logger.info(f"✅ 轉換完成，共 {len(golden_items)} 個 Golden RAG 條目")
        return golden_items
    
    def import_to_golden_rag(self, golden_items: List[Dict], 
                            append: bool = True) -> int:
        """
        將 Golden RAG 條目匯入到 collection
        
        Args:
            golden_items: Golden RAG 格式的條目列表
            append: 是否增量匯入（True）還是清空後匯入（False）
        
        Returns:
            int: 成功匯入的條目數
        """
        logger.info(f"🔄 步驟 3: 匯入 Golden RAG ({'增量' if append else '清空後'}匯入)...")
        
        try:
            # 獲取或創建 collection
            try:
                collection = self.chroma_client.get_collection(name=self.base_collection_name)
                if not append:
                    # 清空現有數據
                    all_data = collection.get()
                    if all_data['ids']:
                        collection.delete(ids=all_data['ids'])
                        logger.info(f"🗑️  已清空現有 {len(all_data['ids'])} 筆數據")
            except:
                # Collection 不存在，創建新的
                collection = self.chroma_client.create_collection(
                    name=self.base_collection_name,
                    metadata={"description": "Golden RAG knowledge base"}
                )
                logger.info(f"✅ 創建新的 collection: {self.base_collection_name}")
            
            # 準備批量插入數據
            batch_documents = []
            batch_metadatas = []
            batch_ids = []
            
            import uuid
            
            for idx, item in enumerate(golden_items):
                try:
                    document_text = item["text"]
                    
                    metadata = {
                        "label": item["label"],
                        "category": item.get("category", "dictionary"),
                        "importance": item.get("importance", "high"),
                        "reason": item.get("reason", ""),
                        "full_rule": item.get("full_rule", document_text),
                        "message_type": "PROACTIVE",
                        "structured_format": "true"
                    }
                    
                    batch_documents.append(document_text)
                    batch_metadatas.append(metadata)
                    batch_ids.append(str(uuid.uuid4()))
                    
                except Exception as e:
                    logger.warning(f"⚠️  準備數據失敗 [{idx}]: {e}")
                    continue
            
            # 批量插入
            if batch_documents:
                collection.add(
                    documents=batch_documents,
                    metadatas=batch_metadatas,
                    ids=batch_ids
                )
                logger.info(f"✅ 成功匯入 {len(batch_documents)} 筆 Golden RAG 條目")
                return len(batch_documents)
            else:
                logger.warning("⚠️  沒有可匯入的條目")
                return 0
                
        except Exception as e:
            logger.error(f"❌ 匯入失敗: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return 0
    
    def run_scaling_tests(self, test_csv: str, sizes: List[int] = [200, 400, 800]):
        """
        運行規模化測試
        
        Args:
            test_csv: 測試 CSV 文件路徑
            sizes: 要測試的規模列表
        """
        logger.info(f"🔄 步驟 4: 運行規模化測試...")
        
        scaler = GoldenRAGScaler(base_collection_name=self.base_collection_name)
        
        # 獲取所有條目
        all_items = scaler.get_all_golden_rag_items()
        if not all_items:
            logger.error("❌ 無法獲取 Golden RAG 條目")
            return
        
        logger.info(f"   當前 Golden RAG 總數: {len(all_items)} 筆")
        
        # 對每個規模運行測試
        results_summary = []
        
        for size in sorted(sizes):
            if len(all_items) < size:
                logger.warning(f"⚠️  可用條目數 ({len(all_items)}) 少於目標數量 ({size})，跳過")
                continue
            
            logger.info(f"\n📊 測試規模: {size} 筆")
            
            # 創建臨時 collection
            temp_collection_name = scaler.create_temp_collection(all_items, size, seed=42)
            if not temp_collection_name:
                logger.error(f"❌ 無法創建臨時 collection，跳過規模 {size}")
                continue
            
            # 運行測試
            output_csv = scaler.run_benchmark(
                collection_name=temp_collection_name,
                csv_path=test_csv,
                output_suffix=f"_golden_{size}"
            )
            
            if output_csv:
                results_summary.append({
                    'size': size,
                    'collection': temp_collection_name,
                    'output_csv': output_csv
                })
                logger.info(f"✅ 規模 {size} 測試完成")
            
            # 清理臨時 collection
            scaler.cleanup_temp_collection(temp_collection_name)
        
        # 輸出總結
        logger.info(f"\n{'='*80}")
        logger.info("📈 規模化測試結果總結")
        logger.info(f"{'='*80}")
        
        for result in results_summary:
            logger.info(f"規模 {result['size']} 筆: {result['output_csv']}")


def main():
    """主函數"""
    parser = argparse.ArgumentParser(description="閉迴路主動學習主控腳本")
    parser.add_argument(
        "--test-csv",
        type=str,
        default="backend/analytics/outputs/test_data/test_data_clean170.csv",
        help="測試 CSV 文件路徑"
    )
    parser.add_argument(
        "--sizes",
        nargs="+",
        type=int,
        default=[200, 400, 800],
        help="要測試的 Golden RAG 數量列表（預設：200 400 800）"
    )
    parser.add_argument(
        "--skip-research",
        action="store_true",
        help="跳過研究階段（直接使用現有的 RAG 數據）"
    )
    parser.add_argument(
        "--skip-import",
        action="store_true",
        help="跳過匯入階段（只運行規模化測試）"
    )
    parser.add_argument(
        "--clear",
        action="store_true",
        help="清空現有 Golden RAG 後重新匯入"
    )
    
    args = parser.parse_args()
    
    logger.info("="*80)
    logger.info("🚀 閉迴路主動學習主控腳本")
    logger.info("="*80)
    
    researcher = AutonomousRAGResearcher()
    
    # 步驟 1: 為所有立委生成 RAG
    rag_data = {}
    if not args.skip_research:
        rag_data = researcher.run_auto_slang_rag_for_all()
        if not rag_data:
            logger.error("❌ 無法生成 RAG 數據，退出")
            return 1
    
    # 步驟 2: 轉換為 Golden RAG 格式
    golden_items = []
    if rag_data:
        golden_items = researcher.convert_to_golden_rag_format(rag_data)
    
    # 步驟 3: 匯入到 Golden RAG
    if not args.skip_import and golden_items:
        imported_count = researcher.import_to_golden_rag(
            golden_items, 
            append=not args.clear
        )
        if imported_count == 0:
            logger.warning("⚠️  沒有匯入任何條目")
    
    # 步驟 4: 運行規模化測試
    if args.test_csv:
        researcher.run_scaling_tests(args.test_csv, args.sizes)
    
    logger.info(f"\n✅ 所有步驟完成！")
    return 0


if __name__ == "__main__":
    exit(main())
