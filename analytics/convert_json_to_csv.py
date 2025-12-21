# -*- coding: utf-8 -*-
"""
將 fb6 的 JSON 資料轉換為 fb4/data 格式的 CSV
"""

import json
import pandas as pd
from pathlib import Path
import sys
import io
from collections import Counter

# 設定輸出編碼為 UTF-8（Windows 環境）
if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

# 設定路徑
base_dir = Path(r'c:\Users\User\Desktop\crawler\mod理論分析資料\modul\fb6')
alldata_dir = base_dir / 'alldata'
final_data_dir = base_dir / 'final_data'
output_dir = base_dir / 'data'

# 建立輸出資料夾
output_dir.mkdir(exist_ok=True)

print('=' * 80)
print('將 fb6 JSON 資料轉換為 CSV 格式')
print('=' * 80)

# 取得所有 JSON 檔案
json_files = list(alldata_dir.glob('*.json'))
print(f'\n找到 {len(json_files)} 個 JSON 檔案')

# 讀取使用者分析資料（用於情感標籤）
user_sentiment_map = {}

for json_file in json_files:
    legislator_name = json_file.stem
    print(f'\n處理立委: {legislator_name}')
    
    # 讀取使用者分析 JSON（用於情感標籤）
    user_analysis_file = final_data_dir / f'{legislator_name}_使用者分析.json'
    if user_analysis_file.exists():
        try:
            with open(user_analysis_file, 'r', encoding='utf-8') as f:
                user_analysis = json.load(f)
            
            # 建立使用者情感映射
            for user_data in user_analysis:
                user = user_data.get('使用者', '')
                sentiment = user_data.get('情感標籤', '')
                if user and sentiment:
                    user_sentiment_map[legislator_name, user] = sentiment
            
            print(f'  讀取使用者分析: {len(user_analysis)} 位使用者')
        except Exception as e:
            print(f'  ⚠️ 無法讀取使用者分析: {e}')
    
    # 讀取 alldata JSON
    try:
        with open(json_file, 'r', encoding='utf-8') as f:
            comments_data = json.load(f)
        
        print(f'  讀取留言資料: {len(comments_data)} 筆')
        
        # 轉換為 DataFrame
        rows = []
        user_comment_count = Counter()  # 用於計算累積發言次數
        
        for comment in comments_data:
            user = comment.get('用戶', '')
            comment_text = comment.get('留言內容', '')
            title = comment.get('標題', '')
            reply_to_user = comment.get('上文用戶', '')
            
            # 取得情感標籤（從使用者分析）
            sentiment = user_sentiment_map.get((legislator_name, user), '')
            
            # 計算累積發言次數
            user_comment_count[user] += 1
            cumulative_count = user_comment_count[user]
            
            # 建立資料列
            row = {
                '用戶': user,
                '情感標籤': sentiment,
                '上文用戶': reply_to_user if reply_to_user else '',
                '留言內容': comment_text,
                '標題': title,
                '累積發言次數': cumulative_count,
                '立委': legislator_name
            }
            rows.append(row)
        
        # 建立 DataFrame
        df = pd.DataFrame(rows)
        
        # 儲存為 CSV
        output_file = output_dir / f'{legislator_name}.csv'
        df.to_csv(output_file, index=False, encoding='utf-8-sig')
        
        print(f'  ✅ 已儲存: {output_file}')
        print(f'     總筆數: {len(df):,}')
        print(f'     有情感標籤: {(df["情感標籤"] != "").sum():,} 筆')
        print(f'     唯一用戶數: {df["用戶"].nunique():,}')
        
    except Exception as e:
        print(f'  ❌ 處理失敗: {e}')
        import traceback
        traceback.print_exc()

print('\n' + '=' * 80)
print('轉換完成！')
print(f'輸出資料夾: {output_dir}')
print('=' * 80)

