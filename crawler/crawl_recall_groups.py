#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
使用罷團團體名稱作為關鍵字，使用 main.py 完整流程處理資料

邏輯：
- target_type = 罷團名稱（例如："罷洪刻不容楷"）
- target = 立委名稱（例如："洪孟楷"）
- keywords = 罷團名稱列表（用於搜尋）
"""

import json
import logging
from pathlib import Path
from typing import List, Dict, Optional
import sys
import os

# 添加 backend 目錄到路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
backend_dir = os.path.dirname(current_dir)
sys.path.insert(0, backend_dir)

# 導入 main.py 的 IntelligentSocialMediaAnalyzer
from main import IntelligentSocialMediaAnalyzer

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


def load_enriched_data(file_path: str = "unseat_data_enriched.json") -> List[Dict]:
    """
    載入豐富後的罷免資料
    
    參數：
    - file_path: 資料檔案路徑
    
    返回：
    - 立委資料列表
    """
    data_path = Path(file_path)
    if not data_path.exists():
        logger.error(f"❌ 找不到資料檔案: {file_path}")
        return []
    
    with open(data_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    logger.info(f"📊 載入 {len(data)} 筆立委資料")
    return data


def process_recall_groups(data: List[Dict], platforms: List[str] = None, days: int = None, 
                          skip_url_collection: bool = False, full_pipeline: bool = True,
                          base_dir: str = "."):
    """
    使用 main.py 的完整流程處理罷團資料
    
    參數：
    - data: 立委資料列表
    - platforms: 要爬取的平台列表（預設：['youtube', 'threads']）
    - days: 爬取天數（None 表示爬取所有天數）
    - skip_url_collection: 是否跳過 URL 收集階段
    - full_pipeline: 是否執行完整流程（包含分析、MongoDB 更新等）
    - base_dir: 基礎目錄路徑
    
    邏輯：
    - target_type = "legislator"（固定）
    - target = 立委名稱（例如："洪孟楷"）
    - keywords = 罷團名稱列表（用於搜尋，透過 event_keywords 傳遞）
    """
    if platforms is None:
        platforms = ['youtube', 'threads']
    
    # 初始化分析器
    analyzer = IntelligentSocialMediaAnalyzer(base_dir)
    
    logger.info("=" * 60)
    logger.info("🚀 開始使用罷團團體名稱處理資料（使用 main.py 完整流程）")
    logger.info("=" * 60)
    
    # 為每個立委的每個罷團建立任務
    tasks = []
    for item in data:
        legislator_name = item.get("立委名稱", "")
        recall_groups = item.get("罷免團體", [])
        
        if not recall_groups:
            logger.warning(f"⚠️ {legislator_name} 沒有罷免團體資訊，跳過")
            continue
        
        # 為每個罷團建立一個任務
        for recall_group in recall_groups:
            # 提取 Threads URL（如果有的話）
            threads_url = item.get("threads")
            threads_username = None
            if threads_url:
                # 從 URL 中提取 username，例如：https://www.threads.net/@getridofred -> getridofred
                import re
                match = re.search(r'@([^/?]+)', threads_url)
                if match:
                    threads_username = match.group(1)
                    logger.info(f"📱 {legislator_name} 的 Threads username: {threads_username}")
            
            tasks.append({
                "legislator": legislator_name,
                "recall_group": recall_group,
                "keywords": [recall_group],  # 使用罷團名稱作為關鍵字（用於 YouTube）
                "threads_username": threads_username,  # Threads 個人檔案 username（如果有）
                "threads_url": threads_url,  # Threads URL（如果有）
                "item": item
            })
    
    logger.info(f"📋 共 {len(tasks)} 個任務待處理")
    
    # 處理每個任務
    for i, task in enumerate(tasks, 1):
        legislator_name = task["legislator"]
        recall_group = task["recall_group"]
        keywords = task["keywords"]
        
        logger.info("=" * 60)
        logger.info(f"📺 處理任務 {i}/{len(tasks)}: {legislator_name} (罷團: {recall_group})")
        logger.info(f"   target_type: legislator")
        logger.info(f"   target: {legislator_name}")
        logger.info(f"   keywords (罷團名稱): {keywords}")
        logger.info("=" * 60)
        
        try:
            # 建立 event_keywords 字典，用於傳遞關鍵字（用於 YouTube）
            # key = target (立委名稱), value = keywords (罷團名稱列表)
            event_keywords = {legislator_name: keywords}
            
            # 建立 threads_urls 字典，用於傳遞 Threads 個人檔案 username（如果有）
            # 注意：只有當 JSON 中有 threads URL 時才使用個人檔案，否則使用關鍵字搜尋
            threads_username = task.get("threads_username")
            threads_urls = {}
            if threads_username:
                threads_urls[legislator_name] = threads_username
                logger.info(f"📱 {legislator_name} 將使用 Threads 個人檔案（從 JSON）: @{threads_username}")
            else:
                logger.info(f"🔍 {legislator_name} 將使用關鍵字搜尋 Threads（JSON 中沒有 threads URL）")
            
            # 注意：target_type 固定為 "legislator"，關鍵字透過 event_keywords 傳遞
            # run_intelligent_pipeline 內部會調用 run_crawling_stage，但沒有 event_keywords 參數
            # 所以我們需要手動執行各個階段，或者只使用 run_crawling_stage
            
            if full_pipeline:
                # 完整流程：手動執行各個階段，確保 event_keywords 能正確傳遞
                # 1. 爬蟲階段（包含 URL 收集和資料爬取）
                success = analyzer.run_crawling_stage(
                    days=days,
                    platforms=platforms,
                    targets=[legislator_name],  # target = 立委名稱
                    target_type="legislator",   # target_type = "legislator"（固定）
                    use_proxy=False,
                    skip_url_collection=skip_url_collection,
                    url_collection_platforms=platforms if not skip_url_collection else None,
                    event_keywords=event_keywords,  # 傳遞關鍵字（罷團名稱，用於 YouTube）
                    threads_urls=threads_urls if threads_urls else None  # 傳遞 Threads 個人檔案（如果有，直接從個人檔案抓取；否則使用關鍵字搜尋）
                )
                
                if not success:
                    logger.error(f"❌ {legislator_name} ({recall_group}) 爬蟲階段失敗")
                    continue
                
                # 2. 數據整合階段
                success = analyzer.run_data_integration_stage(
                    targets=[legislator_name],
                    target_type="legislator"
                )
                
                if not success:
                    logger.error(f"❌ {legislator_name} ({recall_group}) 數據整合階段失敗")
                    continue
                
                # 3. MongoDB智能更新階段
                success = analyzer.run_mongodb_smart_update_stage(
                    targets=[legislator_name],
                    target_type="legislator"
                )
                
                if not success:
                    logger.error(f"❌ {legislator_name} ({recall_group}) MongoDB更新階段失敗")
                    continue
                
                # 4. 情感分析階段（預設使用 Ollama）
                success = analyzer.run_gemini_analysis_stage(
                    targets=[legislator_name],
                    target_type="legislator",
                    use_ollama=True,  # 預設使用 Ollama
                    ollama_model="qwen2:7b-instruct-q4_K_M"  # 預設模型
                )
                
                if not success:
                    logger.error(f"❌ {legislator_name} ({recall_group}) 情感分析階段失敗")
                    continue
                
                # 5. 情感標籤更新階段
                success = analyzer.run_sentiment_update_stage(
                    targets=[legislator_name],
                    target_type="legislator"
                )
                
                if not success:
                    logger.error(f"❌ {legislator_name} ({recall_group}) 情感標籤更新階段失敗")
                    continue
                
                # 6. 最終數據處理階段
                success = analyzer.run_final_processing_stage(
                    targets=[legislator_name],
                    target_type="legislator"
                )
                
                if success:
                    logger.info(f"✅ {legislator_name} ({recall_group}) 完整流程執行成功")
                else:
                    logger.error(f"❌ {legislator_name} ({recall_group}) 最終處理階段失敗")
            else:
                # 只執行爬蟲階段
                success = analyzer.run_crawling_stage(
                    days=days,
                    platforms=platforms,
                    targets=[legislator_name],  # target = 立委名稱
                    target_type="legislator",   # target_type = "legislator"（固定）
                    use_proxy=False,
                    skip_url_collection=skip_url_collection,
                    url_collection_platforms=platforms if not skip_url_collection else None,
                    event_keywords=event_keywords,  # 傳遞關鍵字（罷團名稱，用於 YouTube）
                    threads_urls=threads_urls if threads_urls else None  # 傳遞 Threads 個人檔案（如果有，直接從個人檔案抓取；否則使用關鍵字搜尋）
                )
                
                if success:
                    logger.info(f"✅ {legislator_name} ({recall_group}) 爬蟲階段執行成功")
                else:
                    logger.error(f"❌ {legislator_name} ({recall_group}) 爬蟲階段執行失敗")
                    
        except Exception as e:
            logger.error(f"❌ {legislator_name} ({recall_group}) 處理失敗: {e}")
            import traceback
            logger.error(traceback.format_exc())


def main():
    """主函數"""
    import argparse
    
    parser = argparse.ArgumentParser(
        description="使用罷團團體名稱，透過 main.py 完整流程處理資料"
    )
    parser.add_argument(
        "--data-file",
        type=str,
        default="unseat_data_enriched.json",
        help="豐富後的資料檔案路徑"
    )
    parser.add_argument(
        "--platforms",
        type=str,
        nargs="+",
        default=["youtube", "threads"],
        help="要爬取的平台列表（預設: youtube threads）"
    )
    parser.add_argument(
        "--days",
        type=int,
        help="爬取天數（不指定則爬取所有天數）"
    )
    parser.add_argument(
        "--skip-url-collection",
        action="store_true",
        help="跳過 URL 收集階段"
    )
    parser.add_argument(
        "--crawl-only",
        action="store_true",
        help="只執行爬蟲階段，不執行完整流程"
    )
    parser.add_argument(
        "--legislator",
        type=str,
        help="只處理指定立委的資料（可選）"
    )
    parser.add_argument(
        "--base-dir",
        type=str,
        default=".",
        help="基礎目錄路徑（預設: 當前目錄）"
    )
    
    args = parser.parse_args()
    
    # 載入資料
    data = load_enriched_data(args.data_file)
    
    if not data:
        logger.error("❌ 沒有資料可處理")
        return 1
    
    # 如果指定立委，只處理該立委
    if args.legislator:
        data = [item for item in data if item.get("立委名稱") == args.legislator]
        if not data:
            logger.error(f"❌ 找不到立委: {args.legislator}")
            return 1
        logger.info(f"📋 只處理立委: {args.legislator}")
    
    # 處理資料
    process_recall_groups(
        data=data,
        platforms=args.platforms,
        days=args.days,
        skip_url_collection=args.skip_url_collection,
        full_pipeline=not args.crawl_only,
        base_dir=args.base_dir
    )
    
    logger.info("=" * 60)
    logger.info("✅ 所有任務完成")
    logger.info("=" * 60)
    
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main())
