#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
從備份 processed_history 比對現有 user_data、alldata、data/youtube，
將缺的 *_users.json、*_gemini_format.json、alldata_XXX.json、youtube_XXX.json 複製回來，
並輸出留言統計 restore_stat.txt（針對 user_data）。
"""
import os
import shutil
import json

# 設定路徑
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKUP_DIR = os.path.join(CURRENT_DIR, '../backups/CRAWLER_HISTORY/processed_history')
USER_DATA_DIR = os.path.join(CURRENT_DIR, 'processed/user_data')
ALLDATA_DIR = os.path.join(CURRENT_DIR, 'processed/alldata')
YOUTUBE_DIR = os.path.join(CURRENT_DIR, 'processed/data/youtube')
STAT_FILE = os.path.join(CURRENT_DIR, 'restore_stat.txt')

os.makedirs(USER_DATA_DIR, exist_ok=True)
os.makedirs(ALLDATA_DIR, exist_ok=True)
os.makedirs(YOUTUBE_DIR, exist_ok=True)

# 取得備份有哪些立委
backup_files = os.listdir(BACKUP_DIR)
backup_legislators = set(f.replace('_users.json', '') for f in backup_files if f.endswith('_users.json'))

# 取得現有有哪些立委
current_user_files = [f for f in os.listdir(USER_DATA_DIR) if f.endswith('_users.json')]
current_legislators = set(f.replace('_users.json', '') for f in current_user_files)

# 找出缺的 user_data
missing_legislators = backup_legislators - current_legislators

print(f"備份立委數: {len(backup_legislators)}，現有 user_data 立委數: {len(current_legislators)}，user_data 缺少: {len(missing_legislators)}")

stat_lines = []
restored_user = 0
for legislator in sorted(missing_legislators):
    users_file = f"{legislator}_users.json"
    gemini_file = f"{legislator}_gemini_format.json"
    src_users = os.path.join(BACKUP_DIR, users_file)
    src_gemini = os.path.join(BACKUP_DIR, gemini_file)
    dst_users = os.path.join(USER_DATA_DIR, users_file)
    dst_gemini = os.path.join(USER_DATA_DIR, gemini_file)
    # 複製
    if os.path.exists(src_users):
        shutil.copy2(src_users, dst_users)
        print(f"✅ 還原 {users_file}")
        restored_user += 1
    if os.path.exists(src_gemini):
        shutil.copy2(src_gemini, dst_gemini)
        print(f"✅ 還原 {gemini_file}")
    # 統計留言
    try:
        with open(src_users, 'r', encoding='utf-8') as f:
            data = json.load(f)
        user_count = len(data)
        total_comments = sum(len(u.get('comments', [])) for u in data.values())
        stat_lines.append(f"{legislator}: 用戶數={user_count}，總留言數={total_comments}")
        for uid, u in data.items():
            stat_lines.append(f"  - {uid}: {len(u.get('comments', []))} 則留言")
    except Exception as e:
        stat_lines.append(f"{legislator}: 統計失敗 {e}")

# 還原 alldata
alldata_files = [f for f in backup_files if f.startswith('alldata_') and f.endswith('.json')]
restored_alldata = 0
for f in alldata_files:
    dst = os.path.join(ALLDATA_DIR, f.replace('alldata_20250720_', ''))
    if not os.path.exists(dst):
        shutil.copy2(os.path.join(BACKUP_DIR, f), dst)
        print(f"✅ 還原 alldata: {dst}")
        restored_alldata += 1

# 還原 data/youtube
youtube_files = [f for f in backup_files if f.startswith('youtube_') and f.endswith('.json')]
restored_yt = 0
for f in youtube_files:
    dst = os.path.join(YOUTUBE_DIR, f.replace('youtube_20250720_', ''))
    if not os.path.exists(dst):
        shutil.copy2(os.path.join(BACKUP_DIR, f), dst)
        print(f"✅ 還原 youtube: {dst}")
        restored_yt += 1

# 輸出統計
with open(STAT_FILE, 'w', encoding='utf-8') as f:
    f.write('\n'.join(stat_lines))

print(f"\n共還原 user_data: {restored_user}，alldata: {restored_alldata}，youtube: {restored_yt}。留言統計已輸出到 {STAT_FILE}") 