#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
修復缺失的YouTube數據並繼續處理流程
"""
import os
import sys
import json
import logging

# 添加路徑
current_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.append(current_dir)

from simple_crawler_manager import SimpleCrawlerManager
from yt_crawler import crawl_youtube_comments

# 設置日誌
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def find_missing_youtube_data():
    """查找缺失YouTube數據的立委"""
    # 從main.py獲取當前處理的立委列表
    main_legislators = [
        '劉建國', '歐陽立委', '蔡培慧', '蔡適應', '賴士葆',
        '賴惠員', '鄭正鈐', '魯明哲', '顏寬恒', '羅廷瑋', 
        '羅明才', '羅智強', '謝衣鳳', '高虹安'
    ]
    
    missing_youtube = []
    has_youtube = []
    
    youtube_dir = "data/youtube"
    
    for legislator in main_legislators:
        youtube_file = os.path.join(youtube_dir, f"{legislator}.json")
        if os.path.exists(youtube_file):
            size = os.path.getsize(youtube_file)
            has_youtube.append(f"{legislator} ({size/1024:.1f}KB)")
        else:
            missing_youtube.append(legislator)
    
    logger.info(f"📊 YouTube數據狀況:")
    logger.info(f"  ✅ 已有數據: {len(has_youtube)} 位")
    for item in has_youtube:
        logger.info(f"    - {item}")
    
    logger.info(f"  ❌ 缺失數據: {len(missing_youtube)} 位")
    for item in missing_youtube:
        logger.info(f"    - {item}")
    
    return missing_youtube

def crawl_missing_youtube_data(missing_legislators):
    """爬取缺失的YouTube數據"""
    if not missing_legislators:
        logger.info("✅ 所有立委的YouTube數據都已存在")
        return True
    
    logger.info(f"🚀 開始爬取 {len(missing_legislators)} 位立委的YouTube數據...")
    
    success_count = 0
    for i, legislator in enumerate(missing_legislators, 1):
        logger.info(f"📹 處理 {i}/{len(missing_legislators)}: {legislator}")
        
        try:
            result = crawl_youtube_comments(
                name=legislator,
                headless=True,
                num_threads=2  # 使用較少線程，避免資源問題
            )
            
            # 檢查是否生成了數據檔案
            output_file = f"data/youtube/{legislator}.json"
            if os.path.exists(output_file):
                size = os.path.getsize(output_file)
                logger.info(f"✅ {legislator} 完成: {size/1024:.1f}KB")
                success_count += 1
            else:
                logger.warning(f"⚠️ {legislator} 完成但未生成檔案")
                
        except Exception as e:
            logger.error(f"❌ {legislator} 失敗: {e}")
    
    logger.info(f"📊 YouTube補充完成: {success_count}/{len(missing_legislators)} 成功")
    return success_count > 0

def continue_data_processing():
    """繼續數據處理流程"""
    logger.info("🔄 繼續數據處理流程...")
    
    # 使用當前的立委列表
    legislators = [
        '劉建國', '歐陽立委', '蔡培慧', '蔡適應', '賴士葆',
        '賴惠員', '鄭正鈐', '魯明哲', '顏寬恒', '羅廷瑋', 
        '羅明才', '羅智強', '謝衣鳳', '高虹安'
    ]
    
    try:
        # 使用優化後的爬蟲管理器
        crawler_manager = SimpleCrawlerManager()
        
        # 執行數據處理流程（跳過爬蟲，只做處理）
        result = crawler_manager.crawl_all_legislators(
            legislators=legislators,
            days=400,  # 使用400天
            platforms=['ptt', 'youtube'],
            process_only=True  # 只做數據處理
        )
        
        if result and result.get('success', False):
            logger.info(f"✅ 數據處理完成!")
            logger.info(f"📊 處理統計: {result}")
            return True
        else:
            logger.error(f"❌ 數據處理失敗: {result}")
            return False
            
    except Exception as e:
        logger.error(f"❌ 數據處理異常: {e}")
        return False

def main():
    """主程式"""
    print("🔧 修復缺失的YouTube數據並繼續處理流程")
    print("=" * 50)
    
    # 步驟1: 檢查缺失的YouTube數據
    print("\n📋 步驟1: 檢查YouTube數據完整性...")
    missing_legislators = find_missing_youtube_data()
    
    # 步驟2: 補充缺失的數據（可選）
    if missing_legislators:
        choice = input(f"\n❓ 發現 {len(missing_legislators)} 位立委缺失YouTube數據，是否現在補充？ (y/n): ")
        if choice.lower() == 'y':
            print("\n🚀 步驟2: 補充YouTube數據...")
            crawl_missing_youtube_data(missing_legislators)
        else:
            print("\n⏭️ 跳過YouTube數據補充")
    
    # 步驟3: 繼續數據處理流程
    choice = input(f"\n❓ 是否繼續執行數據處理流程？ (y/n): ")
    if choice.lower() == 'y':
        print("\n📊 步驟3: 執行數據處理...")
        success = continue_data_processing()
        if success:
            print("\n🎉 所有流程完成！")
        else:
            print("\n❌ 處理過程中出現問題")
    else:
        print("\n👋 退出程式")

if __name__ == "__main__":
    main() 