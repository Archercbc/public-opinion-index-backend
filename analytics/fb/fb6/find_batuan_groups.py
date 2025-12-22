#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
找出每個立委的抱團角色
"""

import pandas as pd
import os
import glob
from collections import Counter

# 取得所有立委的 CSV 檔案
csv_files = glob.glob('data/*.csv')

all_batuan = {}

for csv_file in csv_files:
    legislator = os.path.basename(csv_file).replace('.csv', '')

    try:
        df = pd.read_csv(csv_file, encoding='utf-8-sig')

        # 計算每個用戶的留言數
        user_counts = df['用戶'].value_counts()

        # 找出留言數 >= 10 的用戶
        batuan_users = user_counts[user_counts >= 10].index.tolist()

        # 過濾掉明顯不是抱團的用戶（一般個人名稱）
        batuan_filtered = []
        for user in batuan_users:
            user_str = str(user).strip()
            # 包含特定關鍵字的被視為抱團
            keywords = ['罷免', '拔', '下架', '驅', '除', '護', '守', '團', '行動', '聯盟', 'out', 'Out', 'OUT']
            if any(kw in user_str for kw in keywords):
                batuan_filtered.append(user_str)

        if batuan_filtered:
            all_batuan[legislator] = batuan_filtered
            print(f'{legislator}: {len(batuan_filtered)} 個抱團')
            for bt in batuan_filtered[:5]:  # 只顯示前5個
                count = user_counts[bt]
                print(f'  - {bt} ({count} 則)')

    except Exception as e:
        print(f'錯誤 {legislator}: {e}')

print(f'\n總共 {len(all_batuan)} 位立委有抱團資料')

# 保存結果
import json
with open('batuan_groups.json', 'w', encoding='utf-8') as f:
    json.dump(all_batuan, f, ensure_ascii=False, indent=2)

print('\n已保存到 batuan_groups.json')
