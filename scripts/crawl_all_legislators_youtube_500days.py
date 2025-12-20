#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
重抓所有立委500天YouTube資料的完整pipeline

功能：
1. 讀取所有立委和罷免團體信息
2. 為每個立委生成關鍵詞：立委名稱、立委名稱+罷免、罷免團體名稱
3. 添加"大罷免"事件
4. 使用main.py的完整pipeline，分批次處理
"""

import json
import logging
import sys
import os
from pathlib import Path
from typing import List, Dict, Optional

# 添加 backend 目錄到路徑
current_dir = os.path.dirname(os.path.abspath(__file__))  # backend/scripts
backend_dir = os.path.dirname(current_dir)  # backend
project_root = os.path.dirname(backend_dir)  # 項目根目錄
sys.path.insert(0, backend_dir)

from main import IntelligentSocialMediaAnalyzer

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


def load_enriched_data(file_path: Optional[str] = None) -> List[Dict]:
    """
    載入豐富後的罷免資料
    
    參數：
    - file_path: 資料檔案路徑（如果為None，則自動查找）
    
    返回：
    - 立委資料列表
    """
    if file_path is None:
        # 從腳本目錄向上兩層到項目根目錄，然後到 crawler 目錄
        script_dir = Path(__file__).parent  # backend/scripts
        project_root = script_dir.parent.parent  # 項目根目錄
        file_path = project_root / "backend" / "crawler" / "unseat_data_enriched.json"
    else:
        file_path = Path(file_path)
    
    if not file_path.exists():
        logger.error(f"❌ 找不到資料檔案: {file_path}")
        logger.info(f"💡 請確認文件存在於: {file_path.absolute()}")
        return []
    
    with open(file_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    logger.info(f"📊 載入 {len(data)} 筆立委資料，來源: {file_path}")
    return data


def generate_keywords_for_legislator(legislator_name: str, recall_groups: List[str] = None) -> List[str]:
    """
    為立委生成關鍵詞列表
    
    參數：
    - legislator_name: 立委名稱
    - recall_groups: 罷免團體列表
    
    返回：
    - 關鍵詞列表：[立委名稱, 立委名稱+罷免, 罷免團體1, 罷免團體2, ...]
    """
    keywords = [
        legislator_name,  # 立委名稱
        f"{legislator_name}罷免"  # 立委名稱+罷免
    ]
    
    # 添加罷免團體
    if recall_groups:
        keywords.extend(recall_groups)
    
    return keywords


def crawl_all_legislators_youtube(
    days: int = 500,
    batch_size: int = 5,
    base_dir: Optional[str] = None,
    skip_legislators: List[str] = None
):
    """
    重抓所有立委500天YouTube資料的完整pipeline
    
    參數：
    - days: 爬取天數（預設：500）
    - batch_size: 每批處理的立委數量（預設：5）
    - base_dir: 基礎目錄路徑（如果為None，則自動設為項目根目錄）
    - skip_legislators: 要跳過的立委列表
    """
    logger.info("🚀 開始重抓所有立委YouTube資料（500天）")
    
    # 如果未指定base_dir，自動設為項目根目錄
    # 注意：DataIntegrator 期望 base_dir/crawler，但實際路徑是 base_dir/backend/crawler
    # 所以需要檢查並調整 base_dir
    if base_dir is None:
        script_dir = Path(__file__).parent  # backend/scripts
        project_root = script_dir.parent.parent  # 項目根目錄
        backend_dir = script_dir.parent  # backend 目錄
        
        # 檢查 crawler 目錄的位置
        crawler_path_backend = project_root / "backend" / "crawler"
        crawler_path_direct = project_root / "crawler"
        
        if crawler_path_backend.exists():
            # crawler 在 backend/crawler，但 DataIntegrator 期望 base_dir/crawler
            # 所以 base_dir 應該是 backend 目錄
            base_dir = str(backend_dir)
            logger.info(f"📁 自動設置 base_dir 為 backend 目錄: {base_dir}")
            logger.info(f"💡 這樣 DataIntegrator 可以正確找到 crawler 目錄")
        elif crawler_path_direct.exists():
            # crawler 直接在項目根目錄下
            base_dir = str(project_root)
            logger.info(f"📁 自動設置 base_dir 為項目根目錄: {base_dir}")
        else:
            # 預設使用項目根目錄
            base_dir = str(project_root)
            logger.warning(f"⚠️ 找不到 crawler 目錄，使用項目根目錄作為 base_dir: {base_dir}")
    else:
        # 將相對路徑轉換為絕對路徑
        if not os.path.isabs(base_dir):
            base_dir = os.path.abspath(base_dir)
        logger.info(f"📁 使用指定的 base_dir: {base_dir}")
    
    # 驗證路徑：確保 crawler 目錄存在
    crawler_path = os.path.join(base_dir, "crawler")
    if os.path.exists(crawler_path):
        logger.info(f"✅ 確認 crawler 目錄存在: {crawler_path}")
    else:
        logger.warning(f"⚠️ 找不到 crawler 目錄: {crawler_path}")
        logger.warning(f"💡 請確認 base_dir 設置正確（應該是 backend 目錄或項目根目錄）")
    
    # 載入罷團資料
    enriched_data = load_enriched_data()
    if not enriched_data:
        logger.error("❌ 無法載入罷團資料，請確認 unseat_data_enriched.json 存在")
        return False
    
    # 建立立委名稱到關鍵詞的映射
    event_keywords = {}
    legislators = []
    
    for item in enriched_data:
        legislator_name = item.get("立委名稱", "")
        if not legislator_name:
            continue
        
        # 跳過指定的立委
        if skip_legislators and legislator_name in skip_legislators:
            logger.info(f"⏭️ 跳過立委: {legislator_name}")
            continue
        
        recall_groups = item.get("罷免團體", [])
        keywords = generate_keywords_for_legislator(legislator_name, recall_groups)
        
        event_keywords[legislator_name] = keywords
        legislators.append(legislator_name)
        
        logger.info(f"📝 {legislator_name}: {keywords}")
    
    if not legislators:
        logger.error("❌ 沒有找到可處理的立委")
        return False
    
    logger.info(f"📊 共 {len(legislators)} 位立委需要處理")
    
    # 初始化分析器
    analyzer = IntelligentSocialMediaAnalyzer(base_dir)
    
    # 只使用YouTube平台
    platforms = ['youtube']
    
    # 添加立委批次（使用event_keywords）
    batch_ids = []
    for i in range(0, len(legislators), batch_size):
        batch_targets = legislators[i:i + batch_size]
        
        # 為這批立委建立event_keywords映射
        batch_event_keywords = {
            target: event_keywords[target] 
            for target in batch_targets
        }
        
        batch_id = analyzer.add_batch(
            target_type="legislator",
            targets=batch_targets,
            days=days,
            platforms=platforms,
            event_keywords=batch_event_keywords  # 傳遞關鍵詞
        )
        batch_ids.append(batch_id)
        logger.info(f"✅ 添加立委批次 {batch_id}: {batch_targets}")
        logger.info(f"   關鍵詞: {batch_event_keywords}")
    
    # 添加"大罷免"事件批次
    batch_id = analyzer.add_batch(
        target_type="event",
        targets=["大罷免"],
        event_keywords={"大罷免": ["大罷免"]},
        days=days,
        platforms=platforms
    )
    batch_ids.append(batch_id)
    logger.info(f"✅ 添加事件批次 {batch_id}: 大罷免")
    
    if not batch_ids:
        logger.error("❌ 沒有添加任何批次")
        return False
    
    logger.info(f"📋 共添加 {len(batch_ids)} 個批次")
    
    # 設置 Ollama 選項（預設使用 Ollama）
    analyzer.use_ollama = True
    analyzer.ollama_model = "qwen2:7b-instruct-q4_K_M"
    analyzer.ollama_workers = None  # 使用預設值（自動調整）
    logger.info("🤖 使用 Ollama 本地模型進行情感分析")
    logger.info(f"   - 模型: {analyzer.ollama_model}")
    logger.info(f"   - 執行緒數: 自動調整（預設 16）")
    
    # 驗證設置
    if not analyzer.use_ollama:
        logger.error("❌ Ollama 設置失敗，use_ollama 仍為 False")
        return False
    
    # 執行完整pipeline
    logger.info("🚀 開始執行完整pipeline...")
    try:
        # 啟動異步處理
        analyzer.start_async_processing()
        
        # 等待完成
        analyzer.wait_for_completion(timeout=None)
        
        # 打印最終狀態
        analyzer.print_batch_status()
        
        logger.info("✅ 所有批次處理完成")
        
        # 清理處理後的臨時文件（final_data, user_data, alldata）
        # 這些文件已經備份到 MongoDB，可以清理以節省空間
        logger.info("🧹 開始清理處理後的臨時文件...")
        try:
            from backup_manager import BackupManager
            backup_manager = BackupManager(base_dir)
            
            # 清理所有已處理的立委和事件的 processed 目錄
            all_targets = legislators + ["大罷免"]
            cleaned_count = 0
            for target in all_targets:
                try:
                    backup_manager._clear_processed_data(target)
                    cleaned_count += 1
                except Exception as e:
                    logger.warning(f"⚠️ 清理 {target} 的 processed 資料失敗: {e}")
            
            logger.info(f"✅ 已清理 {cleaned_count} 個目標的 processed 資料")
        except Exception as e:
            logger.warning(f"⚠️ 清理 processed 資料時發生錯誤: {e}")
            logger.info("💡 這些文件可以手動清理，或等待下次備份時自動清理")
        
        return True
    except KeyboardInterrupt:
        logger.info("⏹️ 用戶中斷處理")
        analyzer.stop_async_processing()
        return False
    except Exception as e:
        logger.error(f"❌ Pipeline執行失敗: {e}")
        import traceback
        logger.error(traceback.format_exc())
        analyzer.stop_async_processing()
        return False


def main():
    """主函數"""
    import argparse
    
    parser = argparse.ArgumentParser(
        description="重抓所有立委500天YouTube資料的完整pipeline"
    )
    parser.add_argument(
        "--days",
        type=int,
        default=500,
        help="爬取天數（預設: 500）"
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=5,
        help="每批處理的立委數量（預設: 5）"
    )
    parser.add_argument(
        "--base-dir",
        type=str,
        default=".",
        help="基礎目錄路徑（預設: 當前目錄）"
    )
    parser.add_argument(
        "--skip-legislators",
        type=str,
        nargs="+",
        help="要跳過的立委列表"
    )
    
    args = parser.parse_args()
    
    success = crawl_all_legislators_youtube(
        days=args.days,
        batch_size=args.batch_size,
        base_dir=args.base_dir,
        skip_legislators=args.skip_legislators
    )
    
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())

