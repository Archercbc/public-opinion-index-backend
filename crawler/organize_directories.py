#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
資料夾結構組織工具

標準化資料夾結構：
├── href/                 # URL 收集資料
│   ├── youtube/         # YouTube 影片 URL
│   ├── ptt/            # PTT 文章 URL  
│   ├── threads/        # Threads 貼文 URL
│   └── facebook/       # Facebook 貼文 URL
├── data/                # 爬取的原始資料
│   ├── youtube/        # YouTube 留言資料
│   ├── ptt/           # PTT 推文資料
│   ├── threads/       # Threads 回覆資料
│   └── facebook/      # Facebook 留言資料
├── processed/          # 處理後的資料
│   ├── alldata/       # 整合資料
│   ├── user_data/     # 用戶統計資料
│   └── final_data/    # 情感分析結果
└── logs/              # 執行日誌
"""

import os
import shutil
from datetime import datetime

def create_directory_structure(base_path):
    """創建標準化的資料夾結構"""
    
    # 定義標準資料夾結構
    directories = [
        # URL 收集資料夾
        'href/youtube',
        'href/ptt', 
        'href/threads',
        'href/facebook',
        
        # 原始資料資料夾
        'data/youtube',
        'data/ptt',
        'data/threads', 
        'data/facebook',
        
        # 處理後資料資料夾
        'processed/alldata',
        'processed/user_data',
        'processed/final_data',
        
        # 日誌資料夾
        'logs',
        
        # 備份資料夾
        'backups'
    ]
    
    print(f"在 {base_path} 創建標準資料夾結構...")
    
    for directory in directories:
        full_path = os.path.join(base_path, directory)
        os.makedirs(full_path, exist_ok=True)
        print(f"✅ 創建: {full_path}")
    
    print("✅ 資料夾結構創建完成")

def migrate_existing_data(base_path):
    """遷移現有資料到新的資料夾結構"""
    print("\n🔄 開始遷移現有資料...")
    
    # 遷移映射
    migrations = [
        # 舊路徑 -> 新路徑
        ('youtube_data', 'data/youtube'),
        ('pttdata', 'data/ptt'),
        ('threads', 'data/threads'),
        ('fbdata', 'data/facebook'),
        ('facebook_data', 'data/facebook'),
        ('alldata', 'processed/alldata'),
        ('user_cls', 'processed/user_data'),
        ('final_data', 'processed/final_data'),
        ('href/youtube_urls', 'href/youtube'),
        ('href/ptt', 'href/ptt'),
    ]
    
    for old_path, new_path in migrations:
        old_full_path = os.path.join(base_path, old_path)
        new_full_path = os.path.join(base_path, new_path)
        
        if os.path.exists(old_full_path):
            print(f"🔄 遷移 {old_path} -> {new_path}")
            
            # 如果新路徑不存在，創建它
            os.makedirs(new_full_path, exist_ok=True)
            
            # 移動檔案
            if os.path.isdir(old_full_path):
                for item in os.listdir(old_full_path):
                    old_item = os.path.join(old_full_path, item)
                    new_item = os.path.join(new_full_path, item)
                    
                    if os.path.exists(new_item):
                        print(f"⚠️  檔案已存在，跳過: {item}")
                        continue
                        
                    try:
                        shutil.move(old_item, new_item)
                        print(f"  ✅ 移動: {item}")
                    except Exception as e:
                        print(f"  ❌ 移動失敗: {item} - {e}")
                
                # 如果舊資料夾空了，刪除它
                try:
                    if not os.listdir(old_full_path):
                        os.rmdir(old_full_path)
                        print(f"  🗑️  刪除空資料夾: {old_path}")
                except:
                    pass
            else:
                # 單個檔案
                try:
                    shutil.move(old_full_path, new_full_path)
                    print(f"  ✅ 移動檔案: {old_path}")
                except Exception as e:
                    print(f"  ❌ 移動失敗: {old_path} - {e}")
    
    print("✅ 資料遷移完成")

def create_readme_files(base_path):
    """在各資料夾創建說明檔案"""
    
    readme_content = {
        'href': '# URL 收集資料\n\n此資料夾存放各平台收集到的 URL 資料。\n\n- youtube/: YouTube 影片 URL\n- ptt/: PTT 文章 URL\n- threads/: Threads 貼文 URL\n- facebook/: Facebook 貼文 URL\n',
        
        'data': '# 爬取原始資料\n\n此資料夾存放從各平台爬取的原始留言/推文資料。\n\n- youtube/: YouTube 留言資料\n- ptt/: PTT 推文資料\n- threads/: Threads 回覆資料\n- facebook/: Facebook 留言資料\n',
        
        'processed': '# 處理後資料\n\n此資料夾存放經過處理和分析的資料。\n\n- alldata/: 整合所有平台的資料\n- user_data/: 用戶統計分析資料\n- final_data/: 情感分析結果\n',
        
        'logs': '# 執行日誌\n\n此資料夾存放程式執行的日誌檔案。\n',
        
        'backups': '# 資料備份\n\n此資料夾存放重要資料的備份檔案。\n'
    }
    
    for folder, content in readme_content.items():
        readme_path = os.path.join(base_path, folder, 'README.md')
        with open(readme_path, 'w', encoding='utf-8') as f:
            f.write(content)
        print(f"📝 創建說明檔案: {folder}/README.md")

def main():
    """主程式"""
    base_path = os.path.join(os.path.dirname(os.path.abspath(__file__)))
    
    print("🏗️  社交媒體分析資料夾結構組織工具")
    print("=" * 60)
    print(f"工作目錄: {base_path}")
    print("=" * 60)
    
    # 創建資料夾結構
    create_directory_structure(base_path)
    
    # 遷移現有資料
    migrate_existing_data(base_path)
    
    # 創建說明檔案
    create_readme_files(base_path)
    
    print("\n🎉 資料夾結構組織完成！")
    print("\n📁 新的資料夾結構：")
    print("├── href/           # URL 收集資料")
    print("├── data/           # 爬取原始資料") 
    print("├── processed/      # 處理後資料")
    print("├── logs/           # 執行日誌")
    print("└── backups/        # 資料備份")

if __name__ == "__main__":
    main()
