#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
計算 Gemini 準確率統計
"""

import pandas as pd
import os

def calculate_accuracy(csv_path):
    """計算準確率統計"""
    if not os.path.exists(csv_path):
        print(f'CSV 文件不存在: {csv_path}')
        return

    # 讀取 CSV 文件
    df = pd.read_csv(csv_path, encoding='utf-8-sig')

    # 計算總數和正確數
    total = len(df)
    correct = len(df[df['是否正確'] == '正確'])
    accuracy = correct / total if total > 0 else 0

    print(f'總樣本數: {total}')
    print(f'正確預測: {correct}')
    print('.1%')

    # 分類統計
    positive_total = len(df[df['人工標籤'] == 'POSITIVE'])
    positive_correct = len(df[(df['人工標籤'] == 'POSITIVE') & (df['是否正確'] == '正確')])
    positive_acc = positive_correct / positive_total if positive_total > 0 else 0

    negative_total = len(df[df['人工標籤'] == 'NEGATIVE'])
    negative_correct = len(df[(df['人工標籤'] == 'NEGATIVE') & (df['是否正確'] == '正確')])
    negative_acc = negative_correct / negative_total if negative_total > 0 else 0

    print('.1%')
    print('.1%')

    # 錯誤統計
    errors = len(df[df['處理狀態'] == '失敗'])
    print(f'處理錯誤: {errors} 條')

if __name__ == "__main__":
    csv_path = "analytics/outputs/gemini_accuracy_test/predictions_20260112_141221.csv"
    calculate_accuracy(csv_path)
