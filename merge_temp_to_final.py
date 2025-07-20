#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
合併temp目錄中的分析結果到final_data
"""

import os
import json
import logging
from pathlib import Path

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s'
)
logger = logging.getLogger(__name__)

# 設定路徑
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
TEMP_DIR = os.path.join(CURRENT_DIR, 'temp')
FINAL_DATA_DIR = os.path.join(CURRENT_DIR, 'crawler', 'processed', 'final_data')

def merge_all_temp_results():
    """合併所有temp目錄中的分析結果"""
    logger.info("🔄 開始合併所有temp目錄中的分析結果...")
    
    # 確保final_data目錄存在
    os.makedirs(FINAL_DATA_DIR, exist_ok=True)
    
    # 檢查temp目錄是否存在
    if not os.path.exists(TEMP_DIR):
        logger.error(f"❌ temp目錄不存在: {TEMP_DIR}")
        return
    
    # 獲取所有立委目錄
    legislator_dirs = [d for d in os.listdir(TEMP_DIR) if os.path.isdir(os.path.join(TEMP_DIR, d))]
    
    if not legislator_dirs:
        logger.warning("⚠️ temp目錄中沒有找到任何立委資料")
        return
    
    logger.info(f"📊 找到 {len(legislator_dirs)} 位立委的temp資料")
    
    success_count = 0
    total_users = 0
    
    for legislator_dir in legislator_dirs:
        try:
            legislator_name = legislator_dir
            temp_legislator_dir = os.path.join(TEMP_DIR, legislator_dir)
            
            logger.info(f"📋 處理立委: {legislator_name}")
            
            # 合併該立委的所有批次結果
            all_results = []
            
            # 讀取所有JSON檔案
            json_files = [f for f in os.listdir(temp_legislator_dir) if f.endswith('.json')]
            
            if not json_files:
                logger.warning(f"⚠️ {legislator_name} 沒有找到JSON檔案")
                continue
            
            for json_file in sorted(json_files):
                json_path = os.path.join(temp_legislator_dir, json_file)
                try:
                    with open(json_path, 'r', encoding='utf-8') as f:
                        batch_data = json.load(f)
                        all_results.extend(batch_data)
                        logger.info(f"  📄 讀取 {json_file}: {len(batch_data)} 筆資料")
                except Exception as e:
                    logger.error(f"  ❌ 讀取 {json_file} 失敗: {e}")
            
            # 保存合併結果
            if all_results:
                output_file = os.path.join(FINAL_DATA_DIR, f'{legislator_name}_使用者分析.json')
                
                with open(output_file, 'w', encoding='utf-8') as f:
                    json.dump(all_results, f, ensure_ascii=False, indent=2)
                
                success_count += 1
                total_users += len(all_results)
                logger.info(f"  ✅ 合併完成: {output_file} ({len(all_results)} 位使用者)")
            else:
                logger.warning(f"  ⚠️ {legislator_name} 沒有有效的分析結果")
                
        except Exception as e:
            logger.error(f"❌ 處理 {legislator_dir} 時發生錯誤: {e}")
    
    logger.info(f"🎉 合併完成！")
    logger.info(f"   ✅ 成功處理: {success_count} 位立委")
    logger.info(f"   👥 總使用者數: {total_users}")
    logger.info(f"   📁 輸出目錄: {FINAL_DATA_DIR}")

def check_final_data():
    """檢查final_data目錄中的結果"""
    logger.info("🔍 檢查final_data目錄中的結果...")
    
    if not os.path.exists(FINAL_DATA_DIR):
        logger.error(f"❌ final_data目錄不存在: {FINAL_DATA_DIR}")
        return
    
    result_files = [f for f in os.listdir(FINAL_DATA_DIR) if f.endswith('_使用者分析.json')]
    
    if not result_files:
        logger.warning("⚠️ final_data目錄中沒有找到分析結果檔案")
        return
    
    logger.info(f"📊 找到 {len(result_files)} 個分析結果檔案:")
    
    total_users = 0
    for result_file in sorted(result_files):
        try:
            file_path = os.path.join(FINAL_DATA_DIR, result_file)
            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
                user_count = len(data)
                total_users += user_count
                logger.info(f"  📄 {result_file}: {user_count} 位使用者")
        except Exception as e:
            logger.error(f"  ❌ 讀取 {result_file} 失敗: {e}")
    
    logger.info(f"👥 總使用者數: {total_users}")

if __name__ == "__main__":
    print("===== 合併temp分析結果到final_data =====")
    
    # 合併所有temp結果
    merge_all_temp_results()
    
    print("\n" + "="*50 + "\n")
    
    # 檢查結果
    check_final_data() 