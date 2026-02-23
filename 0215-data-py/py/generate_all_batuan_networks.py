#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批次生成所有抱團的回覆網路圖
"""

import json
import subprocess
import os
import sys
import io

# Windows 環境下強制使用 UTF-8
if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

# 載入抱團資料
with open('batuan_groups.json', 'r', encoding='utf-8') as f:
    batuan_data = json.load(f)

total_count = sum(len(groups) for groups in batuan_data.values())
print(f'找到 {len(batuan_data)} 位立委，共 {total_count} 個抱團')
print('=' * 60)

success_count = 0
fail_count = 0

for i, (legislator, batuan_list) in enumerate(sorted(batuan_data.items()), 1):
    for j, batuan_name in enumerate(batuan_list, 1):
        idx = sum(len(batuan_data[leg]) for leg in sorted(batuan_data.keys()) if leg < legislator) + j
        print(f'\n[{idx}/{total_count}] {legislator} - {batuan_name}')
        print('-' * 60)

        try:
            result = subprocess.run(
                ['python', 'create_batuan_network.py', legislator, batuan_name],
                capture_output=True,
                timeout=300
            )

            if result.returncode == 0:
                print(f'[OK] 成功')
                success_count += 1
            else:
                print(f'[FAIL] 失敗')
                fail_count += 1

        except subprocess.TimeoutExpired:
            print(f'[TIMEOUT] 超時')
            fail_count += 1
        except Exception as e:
            print(f'[ERROR] 錯誤: {e}')
            fail_count += 1

print('\n' + '=' * 60)
print('批次處理完成！')
print(f'成功: {success_count} 個抱團')
print(f'失敗: {fail_count} 個抱團')
print(f'\n所有圖片已保存到 pic/霸團/ 資料夾')
