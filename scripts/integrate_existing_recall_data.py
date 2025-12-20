#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批量整合現有已爬取的罷團數據

功能：
1. 掃描已爬取的數據文件（YouTube、Threads）
2. 根據 unseat_data_enriched.json 中的罷團資訊，為每個立委整合數據
3. 確保 recall_group 欄位正確設置
"""

import json
import logging
import os
import sys
from pathlib import Path
from typing import List, Dict, Optional

# 添加 backend 目錄到路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
backend_dir = os.path.dirname(current_dir)
sys.path.insert(0, backend_dir)

from main import IntelligentSocialMediaAnalyzer

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


def load_enriched_data(file_path: Optional[str] = None) -> List[Dict]:
    """載入豐富後的罷免資料"""
    if file_path is None:
        # 從腳本目錄向上兩層到項目根目錄，然後到 crawler 目錄
        script_dir = Path(__file__).parent
        project_root = script_dir.parent.parent
        file_path = project_root / "backend" / "crawler" / "unseat_data_enriched.json"
    else:
        file_path = Path(file_path)
    
    if not file_path.exists():
        logger.error(f"❌ 找不到資料檔案: {file_path}")
        logger.info(f"💡 請確認文件存在於: {file_path.absolute()}")
        return []
    
    with open(file_path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    logger.info(f"📊 載入 {len(data)} 筆立委資料")
    return data


def get_legislators_with_data() -> List[str]:
    """掃描已爬取的數據文件，返回有數據的立委列表"""
    legislators = set()
    
    # 從腳本目錄向上兩層到項目根目錄
    script_dir = Path(__file__).parent
    project_root = script_dir.parent.parent
    
    # 掃描 YouTube 數據
    youtube_dir = project_root / "backend" / "crawler" / "data" / "youtube" / "legislator"
    if youtube_dir.exists():
        for file in youtube_dir.glob("*.json"):
            legislator_name = file.stem
            legislators.add(legislator_name)
            logger.debug(f"📺 找到 YouTube 數據: {legislator_name}")
    
    # 掃描 Threads 數據
    threads_dir = project_root / "backend" / "crawler" / "data" / "threads" / "legislator"
    if threads_dir.exists():
        for file in threads_dir.glob("*.json"):
            legislator_name = file.stem
            legislators.add(legislator_name)
            logger.debug(f"🧵 找到 Threads 數據: {legislator_name}")
    
    legislators_list = sorted(list(legislators))
    logger.info(f"📊 找到 {len(legislators_list)} 個有數據的立委")
    return legislators_list


def add_recall_group_to_data_files(
    legislator_name: str,
    recall_group: str,
    platforms: List[str] = ["youtube", "threads"]
):
    """
    為已爬取的數據文件添加 recall_group 欄位
    
    參數：
    - legislator_name: 立委名稱
    - recall_group: 罷團名稱
    - platforms: 要處理的平台列表
    """
    # 從腳本目錄向上兩層到項目根目錄
    script_dir = Path(__file__).parent
    project_root = script_dir.parent.parent
    data_dir = project_root / "backend" / "crawler" / "data"
    
    for platform in platforms:
        data_file = data_dir / platform / "legislator" / f"{legislator_name}.json"
        
        if not data_file.exists():
            logger.debug(f"⚠️ {platform} 數據文件不存在: {data_file}")
            continue
        
        try:
            # 讀取現有數據
            with open(data_file, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            # 檢查是否已經有 recall_group
            has_recall_group = False
            if isinstance(data, list):
                for item in data:
                    if isinstance(item, dict) and item.get('recall_group'):
                        has_recall_group = True
                        break
            
            # 如果沒有 recall_group，添加它
            if not has_recall_group:
                modified = False
                if isinstance(data, list):
                    for item in data:
                        if isinstance(item, dict):
                            # 為頂層項目添加 recall_group
                            if 'recall_group' not in item:
                                item['recall_group'] = recall_group
                                modified = True
                            
                            # 為留言資料添加 recall_group（YouTube）
                            if '留言資料' in item:
                                for comment in item.get('留言資料', []):
                                    if isinstance(comment, dict):
                                        if 'recall_group' not in comment:
                                            comment['recall_group'] = recall_group
                                            modified = True
                                        
                                        # 為回覆添加 recall_group
                                        for reply in comment.get('回覆', []):
                                            if isinstance(reply, dict) and 'recall_group' not in reply:
                                                reply['recall_group'] = recall_group
                                                modified = True
                            
                            # 為主貼文和回覆添加 recall_group（Threads）
                            if '主貼文' in item:
                                main_post = item.get('主貼文', {})
                                if isinstance(main_post, dict) and 'recall_group' not in main_post:
                                    main_post['recall_group'] = recall_group
                                    modified = True
                                
                                for reply in item.get('回覆', []):
                                    if isinstance(reply, dict) and 'recall_group' not in reply:
                                        reply['recall_group'] = recall_group
                                        modified = True
                
                # 如果有修改，保存文件
                if modified:
                    with open(data_file, 'w', encoding='utf-8') as f:
                        json.dump(data, f, ensure_ascii=False, indent=2)
                    logger.info(f"✅ 已為 {platform} 數據添加 recall_group: {recall_group}")
                else:
                    logger.debug(f"ℹ️ {platform} 數據已包含 recall_group 或無需修改")
            else:
                logger.debug(f"ℹ️ {platform} 數據已包含 recall_group")
                
        except Exception as e:
            logger.warning(f"⚠️ 處理 {platform} 數據文件失敗: {e}")


def integrate_existing_recall_data(
    legislators: Optional[List[str]] = None,
    base_dir: str = ".",
    target_type: str = "legislator",
    add_recall_group: bool = True
):
    """
    整合現有已爬取的罷團數據
    
    參數：
    - legislators: 要處理的立委列表（None 表示處理所有有數據的立委）
    - base_dir: 基礎目錄路徑
    - target_type: 目標類型（預設："legislator"）
    - add_recall_group: 是否為數據文件添加 recall_group 欄位（預設：True）
    """
    # 載入罷團資料
    enriched_data = load_enriched_data()
    if not enriched_data:
        logger.error("❌ 無法載入罷團資料，請確認 unseat_data_enriched.json 存在")
        return False
    
    # 建立立委名稱到罷團資訊的映射
    legislator_to_recall_groups = {}
    for item in enriched_data:
        legislator_name = item.get("立委名稱", "")
        recall_groups = item.get("罷免團體", [])
        if legislator_name and recall_groups:
            # 如果有多個罷團，使用第一個（通常只有一個）
            legislator_to_recall_groups[legislator_name] = recall_groups[0] if recall_groups else None
    
    logger.info(f"📊 載入 {len(legislator_to_recall_groups)} 個有罷團資訊的立委")
    
    # 如果沒有指定立委，掃描所有有數據的立委
    if legislators is None:
        legislators = get_legislators_with_data()
    
    # 過濾出有罷團資訊的立委
    legislators_with_recall_groups = [
        leg for leg in legislators 
        if leg in legislator_to_recall_groups
    ]
    
    if not legislators_with_recall_groups:
        logger.warning("⚠️ 沒有找到有罷團資訊的立委")
        return False
    
    logger.info(f"🔄 開始整合 {len(legislators_with_recall_groups)} 個立委的數據...")
    logger.info(f"📋 立委列表: {', '.join(legislators_with_recall_groups)}")
    
    # 初始化分析器
    analyzer = IntelligentSocialMediaAnalyzer(base_dir)
    
    # 批量整合數據
    success_count = 0
    failed_count = 0
    
    for legislator_name in legislators_with_recall_groups:
        try:
            recall_group = legislator_to_recall_groups[legislator_name]
            logger.info(f"🔄 整合 {legislator_name} 的數據（罷團: {recall_group}）...")
            
            # 步驟1：為數據文件添加 recall_group 欄位（如果需要）
            if add_recall_group and recall_group:
                logger.info(f"📝 為 {legislator_name} 的數據文件添加 recall_group: {recall_group}")
                add_recall_group_to_data_files(legislator_name, recall_group)
            
            # 步驟2：執行數據整合階段
            success = analyzer.run_data_integration_stage(
                targets=[legislator_name],
                target_type=target_type
            )
            
            if success:
                success_count += 1
                logger.info(f"✅ {legislator_name} 數據整合完成")
            else:
                failed_count += 1
                logger.warning(f"⚠️ {legislator_name} 數據整合失敗或無數據")
                
        except Exception as e:
            failed_count += 1
            logger.error(f"❌ {legislator_name} 數據整合異常: {e}")
            import traceback
            logger.error(traceback.format_exc())
    
    logger.info("=" * 60)
    logger.info(f"🎉 整合完成！成功: {success_count}, 失敗: {failed_count}")
    logger.info("=" * 60)
    
    return success_count > 0


def main():
    """主函數"""
    import argparse
    
    parser = argparse.ArgumentParser(
        description="批量整合現有已爬取的罷團數據"
    )
    parser.add_argument(
        "--legislators",
        type=str,
        nargs="+",
        help="要處理的立委列表（不指定則處理所有有數據的立委）"
    )
    parser.add_argument(
        "--base-dir",
        type=str,
        default=".",
        help="基礎目錄路徑（預設: 當前目錄）"
    )
    parser.add_argument(
        "--target-type",
        type=str,
        default="legislator",
        choices=["legislator", "politician", "event"],
        help="目標類型（預設: legislator）"
    )
    parser.add_argument(
        "--skip-add-recall-group",
        action="store_true",
        help="跳過為數據文件添加 recall_group 欄位（預設：會添加）"
    )
    
    args = parser.parse_args()
    
    # 執行整合
    success = integrate_existing_recall_data(
        legislators=args.legislators,
        base_dir=args.base_dir,
        target_type=args.target_type,
        add_recall_group=not args.skip_add_recall_group
    )
    
    return 0 if success else 1


if __name__ == "__main__":
    exit(main())

