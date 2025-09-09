#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Facebook 資料自動處理腳本
將 fb_new_data 中的資料合併到 fb_data 中，處理完成後移動到 fb_history
"""

import json
import os
import shutil
from pathlib import Path
from datetime import datetime

def load_json_file(file_path):
    """載入 JSON 檔案"""
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, list) else [data] if data else []
    except Exception as e:
        print(f"❌ 載入檔案 {file_path} 失敗: {e}")
        return None

def save_json_file(file_path, data):
    """儲存 JSON 檔案"""
    try:
        os.makedirs(os.path.dirname(file_path), exist_ok=True)
        with open(file_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        print(f"❌ 儲存檔案 {file_path} 失敗: {e}")
        return False

def merge_user_data(existing_data, new_data):
    """合併使用者資料"""
    if not existing_data:
        return new_data
    if not new_data:
        return existing_data
    
    # 建立現有使用者索引
    existing_users = {}
    for i, item in enumerate(existing_data):
        user = item.get('使用者', '')
        if user not in existing_users:
            existing_users[user] = []
        existing_users[user].append(i)
    
    # 處理新資料
    for new_item in new_data:
        new_user = new_item.get('使用者', '')
        
        if new_user in existing_users:
            # 合併現有使用者資料
            for idx in existing_users[new_user]:
                existing_content = existing_data[idx].get('整合留言內容', '')
                new_content = new_item.get('整合留言內容', '')
                
                if existing_content and new_content:
                    merged_content = f"{existing_content}\n\n{new_content}"
                else:
                    merged_content = existing_content or new_content
                
                existing_data[idx]['整合留言內容'] = merged_content
                
                # 更新其他欄位（新資料優先）
                for key, value in new_item.items():
                    if key != '使用者' and key != '整合留言內容' and value:
                        existing_data[idx][key] = value
                break
        else:
            # 新增使用者
            existing_data.append(new_item)
    
    return existing_data

def main():
    """主函數"""
    print("🚀 開始 Facebook 資料自動處理...")
    
    # 目錄設定
    fb_new_data_dir = 'fb_new_data'
    fb_data_dir = 'fb_data'
    fb_history_dir = 'fb_history'
    
    # 檢查目錄
    if not os.path.exists(fb_new_data_dir):
        print(f"❌ 目錄 {fb_new_data_dir} 不存在")
        return
    
    # 建立必要目錄
    os.makedirs(fb_data_dir, exist_ok=True)
    os.makedirs(fb_history_dir, exist_ok=True)
    
    # 取得新資料檔案
    new_files = list(Path(fb_new_data_dir).glob('*_使用者分析.json'))
    print(f"📁 找到 {len(new_files)} 個檔案需要處理")
    
    if not new_files:
        print("✅ 沒有檔案需要處理")
        return
    
    # 處理統計
    processed_count = 0
    merged_users = 0
    new_users = 0
    
    # 處理每個檔案
    for new_file in new_files:
        filename = new_file.name
        fb_data_file = os.path.join(fb_data_dir, filename)
        
        print(f"📝 處理檔案: {filename}")
        
        # 載入新資料
        new_data = load_json_file(new_file)
        if new_data is None:
            continue
        
        # 檢查現有檔案
        if os.path.exists(fb_data_file):
            existing_data = load_json_file(fb_data_file)
            if existing_data is None:
                continue
            
            # 計算統計
            existing_users = set(item.get('使用者', '') for item in existing_data)
            new_users_set = set(item.get('使用者', '') for item in new_data)
            
            merged_users += len(existing_users & new_users_set)
            new_users += len(new_users_set - existing_users)
            
            # 合併資料
            merged_data = merge_user_data(existing_data, new_data)
        else:
            # 直接複製
            merged_data = new_data
            new_users += len(new_data)
        
        # 儲存合併後的資料
        if save_json_file(fb_data_file, merged_data):
            processed_count += 1
            print(f"✅ 成功處理: {filename}")
    
    # 移動檔案到歷史目錄
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    history_subdir = os.path.join(fb_history_dir, timestamp)
    os.makedirs(history_subdir, exist_ok=True)
    
    moved_count = 0
    for file_path in Path(fb_new_data_dir).glob('*'):
        if file_path.is_file():
            try:
                shutil.move(str(file_path), os.path.join(history_subdir, file_path.name))
                moved_count += 1
            except Exception as e:
                print(f"❌ 移動檔案 {file_path.name} 失敗: {e}")
    
    # 輸出結果
    print(f"\n📊 處理完成！")
    print(f"✅ 成功處理檔案: {processed_count} 個")
    print(f"🔄 合併使用者: {merged_users} 個")
    print(f"➕ 新增使用者: {new_users} 個")
    print(f"📦 移動檔案: {moved_count} 個")
    print(f"📁 檔案已移動到: {history_subdir}")

if __name__ == "__main__":
    main()