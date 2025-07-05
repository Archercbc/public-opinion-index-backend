#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
監控href檔案生成的腳本
"""

import os
import time
import json
from datetime import datetime

def monitor_href_files():
    """監控href檔案的生成"""
    href_dir = os.path.join(os.path.dirname(__file__), 'href')
    
    print("📁 開始監控 href 目錄...")
    print(f"監控路徑: {href_dir}")
    
    # 記錄初始狀態
    initial_state = {}
    for platform in ['youtube', 'ptt', 'threads']:
        platform_dir = os.path.join(href_dir, platform)
        if os.path.exists(platform_dir):
            files = [f for f in os.listdir(platform_dir) if f.endswith('.json')]
            initial_state[platform] = len(files)
        else:
            initial_state[platform] = 0
    
    print("📋 初始檔案狀態:")
    for platform, count in initial_state.items():
        print(f"   {platform}: {count} 個檔案")
    
    print("\n🔍 開始監控檔案變化...")
    start_time = time.time()
    
    while True:
        time.sleep(2)  # 每2秒檢查一次
        current_time = time.time()
        elapsed = current_time - start_time
        
        changes_found = False
        for platform in ['youtube', 'ptt', 'threads']:
            platform_dir = os.path.join(href_dir, platform)
            if os.path.exists(platform_dir):
                files = [f for f in os.listdir(platform_dir) if f.endswith('.json')]
                current_count = len(files)
                initial_count = initial_state[platform]
                
                if current_count > initial_count:
                    print(f"🆕 [{elapsed:.1f}s] {platform}: {current_count - initial_count} 個新檔案")
                    
                    # 顯示新檔案的詳細信息
                    for file in files:
                        file_path = os.path.join(platform_dir, file)
                        file_time = os.path.getmtime(file_path)
                        if file_time > start_time:
                            file_age = current_time - file_time
                            print(f"   📄 {file} (建立於 {file_age:.1f}秒前)")
                    
                    initial_state[platform] = current_count
                    changes_found = True
        
        # 超時檢查
        if elapsed > 300:  # 5分鐘超時
            print(f"\n⏰ 監控超時 ({elapsed:.1f}秒)，結束監控")
            break
        
        if not changes_found and elapsed > 60:  # 1分鐘後沒有變化
            print(f"\n⏱️  已監控 {elapsed:.1f}秒，沒有檔案變化")

if __name__ == "__main__":
    print("🕵️‍♂️ href檔案監控器")
    print("這個腳本會監控 href/ 目錄下的檔案變化")
    print("請在另一個命令列視窗執行爬蟲程式")
    print()
    
    input("按 Enter 開始監控...")
    monitor_href_files()
    print("\n✅ 監控結束")
