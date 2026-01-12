#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
從預測結果中提取判斷錯誤的樣本
"""

import pandas as pd
import os
from datetime import datetime

def extract_errors(input_csv_path, output_dir="analytics/outputs/gemini_accuracy_test"):
    """提取判斷錯誤的樣本"""

    if not os.path.exists(input_csv_path):
        print(f'輸入文件不存在: {input_csv_path}')
        return

    # 創建輸出目錄
    os.makedirs(output_dir, exist_ok=True)

    # 讀取 CSV 文件
    print(f'讀取文件: {input_csv_path}')
    df = pd.read_csv(input_csv_path, encoding='utf-8-sig')

    # 過濾錯誤樣本
    error_df = df[df['是否正確'] == '錯誤']

    if len(error_df) == 0:
        print('沒有找到錯誤樣本')
        return

    # 生成輸出文件名
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_filename = f"errors_only_{timestamp}.csv"
    output_path = os.path.join(output_dir, output_filename)

    # 保存錯誤樣本
    error_df.to_csv(output_path, index=False, encoding='utf-8-sig')

    print('=' * 60)
    print('✅ 錯誤樣本提取完成')
    print('=' * 60)
    print(f'總樣本數: {len(df)}')
    print(f'錯誤樣本數: {len(error_df)}')
    print('.1f')
    print(f'輸出文件: {output_path}')
    print('=' * 60)

    # 顯示錯誤統計
    print('錯誤類型統計:')
    error_reasons = error_df['錯誤信息'].value_counts()
    for reason, count in error_reasons.items():
        if pd.notna(reason) and reason.strip():
            print(f'  {reason}: {count} 條')

    # 顯示人工標籤分布
    print('\n人工標籤分布:')
    label_dist = error_df['人工標籤'].value_counts()
    for label, count in label_dist.items():
        print(f'  {label}: {count} 條')

    return output_path

if __name__ == "__main__":
    input_path = "analytics/outputs/gemini_accuracy_test/predictions_20260112_141221.csv"
    extract_errors(input_path)
