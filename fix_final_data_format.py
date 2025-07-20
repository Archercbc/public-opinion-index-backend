#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
修復final_data中的格式問題
將平台信息從整合留言內容中提取出來作為獨立欄位
"""

import os
import json
import logging
import re
from pathlib import Path

# 設置日誌
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(message)s'
)
logger = logging.getLogger(__name__)

# 設定路徑
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
FINAL_DATA_DIR = os.path.join(CURRENT_DIR, 'crawler', 'processed', 'final_data')

def extract_platform_from_content(content):
    """從整合留言內容中提取平台信息"""
    # 查找平台信息
    platform_match = re.search(r'平台：([^\n]+)', content)
    if platform_match:
        platform = platform_match.group(1).strip().lower()
        # 標準化平台名稱
        if platform in ['youtube', 'yt']:
            return 'yt'
        elif platform in ['ptt', '批踢踢']:
            return 'ptt'
        elif platform in ['threads', 'thread']:
            return 'threads'
        elif platform in ['facebook', 'fb', '臉書']:
            return 'fb'
        else:
            return platform
    return 'ptt'  # 默認平台

def clean_content(content):
    """清理整合留言內容，移除平台和來源信息"""
    # 移除平台信息行
    content = re.sub(r'平台：[^\n]*\n', '', content)
    # 移除來源信息行
    content = re.sub(r'來源：[^\n]*\n', '', content)
    # 清理多餘的換行
    content = re.sub(r'\n{3,}', '\n\n', content)
    return content.strip()

def fix_final_data_format():
    """修復final_data中的格式問題"""
    logger.info("🔄 開始修復final_data中的格式問題...")
    
    if not os.path.exists(FINAL_DATA_DIR):
        logger.error(f"❌ final_data目錄不存在: {FINAL_DATA_DIR}")
        return
    
    # 獲取所有分析結果檔案
    result_files = [f for f in os.listdir(FINAL_DATA_DIR) if f.endswith('_使用者分析.json')]
    
    if not result_files:
        logger.warning("⚠️ final_data目錄中沒有找到分析結果檔案")
        return
    
    logger.info(f"📊 找到 {len(result_files)} 個分析結果檔案")
    
    total_fixed = 0
    
    for result_file in result_files:
        try:
            file_path = os.path.join(FINAL_DATA_DIR, result_file)
            legislator_name = result_file.replace('_使用者分析.json', '')
            
            logger.info(f"📋 處理立委: {legislator_name}")
            
            # 讀取原始資料
            with open(file_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            fixed_count = 0
            
            # 修復每個用戶的資料
            for user_data in data:
                if '整合留言內容' in user_data:
                    original_content = user_data['整合留言內容']
                    
                    # 提取平台信息
                    platform = extract_platform_from_content(original_content)
                    
                    # 清理留言內容
                    cleaned_content = clean_content(original_content)
                    
                    # 更新資料
                    user_data['平台'] = platform
                    user_data['整合留言內容'] = cleaned_content
                    
                    fixed_count += 1
            
            # 保存修復後的資料
            with open(file_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            
            total_fixed += fixed_count
            logger.info(f"  ✅ 修復完成: {legislator_name} ({fixed_count} 位使用者)")
            
        except Exception as e:
            logger.error(f"❌ 處理 {result_file} 時發生錯誤: {e}")
    
    logger.info(f"🎉 格式修復完成！")
    logger.info(f"   📊 處理檔案數: {len(result_files)}")
    logger.info(f"   👥 總修復使用者數: {total_fixed}")

def check_fixed_format():
    """檢查修復後的格式"""
    logger.info("🔍 檢查修復後的格式...")
    
    if not os.path.exists(FINAL_DATA_DIR):
        logger.error(f"❌ final_data目錄不存在: {FINAL_DATA_DIR}")
        return
    
    # 檢查一個檔案作為範例
    result_files = [f for f in os.listdir(FINAL_DATA_DIR) if f.endswith('_使用者分析.json')]
    
    if not result_files:
        logger.warning("⚠️ 沒有找到分析結果檔案")
        return
    
    # 檢查第一個檔案
    sample_file = result_files[0]
    file_path = os.path.join(FINAL_DATA_DIR, sample_file)
    
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        
        if data:
            sample_user = data[0]
            logger.info(f"📄 範例檔案: {sample_file}")
            logger.info(f"   👤 使用者: {sample_user.get('使用者', 'N/A')}")
            logger.info(f"   🏷️ 情感標籤: {sample_user.get('情感標籤', 'N/A')}")
            logger.info(f"   😊 情緒: {sample_user.get('情緒', 'N/A')}")
            logger.info(f"   📱 平台: {sample_user.get('平台', 'N/A')}")
            
            content = sample_user.get('整合留言內容', '')
            if content:
                # 檢查是否還有平台信息
                if '平台：' in content:
                    logger.warning("   ⚠️ 整合留言內容中仍有平台信息")
                else:
                    logger.info("   ✅ 整合留言內容已清理")
                
                # 顯示前100個字符
                preview = content[:100] + '...' if len(content) > 100 else content
                logger.info(f"   📝 留言內容預覽: {preview}")
            
    except Exception as e:
        logger.error(f"❌ 檢查格式時發生錯誤: {e}")

if __name__ == "__main__":
    print("===== 修復final_data格式問題 =====")
    
    # 修復格式
    fix_final_data_format()
    
    print("\n" + "="*50 + "\n")
    
    # 檢查修復結果
    check_fixed_format() 