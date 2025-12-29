# -*- coding: utf-8 -*-
"""
從 data 資料夾計算 Modularity Q 值
計算單一社群 Modularity（正負面都在同一社群，delta 都為 1）
使用無向圖公式，並建立同貼文連結（與 fb_modularity_fast.py 一致）
"""

import pandas as pd
import numpy as np
from scipy import sparse
from pathlib import Path
import warnings
import sys
import io

# 設定輸出編碼為 UTF-8（Windows 環境）
if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

warnings.filterwarnings('ignore')

# 設定路徑
data_dir = Path(r'c:\Users\User\Desktop\crawler\mod理論分析資料\modul\fb4\data')
output_csv = r'c:\Users\User\Desktop\crawler\mod理論分析資料\modul\fb4\fb_modularity_results_data.csv'

def calculate_modularity(csv_files):
    """
    計算 Modularity Q 值（單一社群：正負面都在同一社群，delta 都為 1）

    參數:
        csv_files: CSV 檔案列表

    返回:
        結果 DataFrame
    """
    results = []

    total_files = len(csv_files)

    for idx, csv_file in enumerate(csv_files, start=1):
        legislator_name = csv_file.stem
        print(f'\n[{idx}/{total_files}] 處理立委: {legislator_name}')

        # 讀取 CSV
        try:
            df = pd.read_csv(csv_file, encoding='utf-8-sig')
        except:
            try:
                df = pd.read_csv(csv_file, encoding='big5')
            except:
                print(f'  ❌ 無法讀取檔案: {csv_file}')
                continue

        print(f'  原始總資料: {len(df):,} 筆')

        if len(df) == 0:
            print(f'  ⚠️ 沒有可用資料')
            continue

        # 建立互動網路
        # 使用 "用戶" 和 "上文用戶" 作為互動關係
        # 如果上文用戶為空，視為對立委的直接留言
        df['上文用戶'] = df['上文用戶'].fillna(legislator_name)

        # 移除自我互動
        df = df[df['用戶'] != df['上文用戶']].copy()

        if len(df) == 0:
            print(f'  ⚠️ 過濾自我互動後沒有可用資料')
            continue

        # 收集所有節點
        all_nodes = set(df['用戶'].unique()) | set(df['上文用戶'].unique())
        node_list = sorted(list(all_nodes))
        node_to_idx = {node: idx for idx, node in enumerate(node_list)}
        n = len(node_list)

        if n < 2:
            print(f'  ⚠️ 節點數不足')
            continue

        print(f'  節點數: {n:,}')

        # 建立鄰接矩陣（無向圖，對稱矩陣）
        # 使用字典來累積邊權重（避免重複計算）
        edge_dict = {}

        # 1. 建立回覆關係邊（無向）
        for _, row in df.iterrows():
            sender = row['用戶']
            receiver = row['上文用戶']

            if sender in node_to_idx and receiver in node_to_idx:
                i = node_to_idx[sender]
                j = node_to_idx[receiver]
                # 無向圖：確保 i <= j
                if i > j:
                    i, j = j, i
                edge_key = (i, j)
                edge_dict[edge_key] = edge_dict.get(edge_key, 0) + 1

        # 2. 建立同貼文連結（同一標題下的用戶之間建立邊）
        title_to_users = {}
        for _, row in df.iterrows():
            user = row['用戶']
            title = str(row.get('標題', '')).strip()
            if user in node_to_idx and title:
                if title not in title_to_users:
                    title_to_users[title] = set()
                title_to_users[title].add(user)

        # 為同一標題下的所有用戶建立邊
        for title, users in title_to_users.items():
            users_list = [node_to_idx[u] for u in users if u in node_to_idx]
            if len(users_list) >= 2:
                for i in range(len(users_list)):
                    for j in range(i + 1, len(users_list)):
                        u1, u2 = users_list[i], users_list[j]
                        if u1 > u2:
                            u1, u2 = u2, u1
                        edge_key = (u1, u2)
                        edge_dict[edge_key] = edge_dict.get(edge_key, 0) + 1

        if len(edge_dict) == 0:
            print(f'  ⚠️ 沒有有效互動')
            continue

        # 建立對稱的稀疏矩陣（無向圖）
        row_indices = []
        col_indices = []
        data_values = []

        for (i, j), weight in edge_dict.items():
            row_indices.append(i)
            col_indices.append(j)
            data_values.append(weight)
            # 無向圖：同時添加反向邊
            if i != j:
                row_indices.append(j)
                col_indices.append(i)
                data_values.append(weight)

        A = sparse.csr_matrix((data_values, (row_indices, col_indices)), shape=(n, n))

        # 計算度數（無向圖，每個節點的度數）
        k = np.array(A.sum(axis=1)).flatten()
        m = A.sum() / 2  # 無向圖的邊數（因為每條邊被計算了兩次）

        print(f'  總邊數 m: {m:,.0f} (無向圖)')

        # 根據情感標籤劃分社群
        # 建立用戶情感映射
        user_sentiment = {}
        for _, row in df.iterrows():
            user = row['用戶']
            sentiment = row['情感標籤']
            if pd.notna(sentiment) and sentiment != '':
                if user not in user_sentiment:
                    user_sentiment[user] = []
                user_sentiment[user].append(sentiment)

        # 取每個用戶最常出現的情感標籤
        user_final_sentiment = {}
        for user, sentiments in user_sentiment.items():
            if sentiments:
                most_common = max(set(sentiments), key=sentiments.count)
                user_final_sentiment[user] = most_common

        # 分配社群: 0 = NEGATIVE, 1 = POSITIVE, 2 = 其他/未知
        communities = np.full(n, 2, dtype=int)  # 預設為 2（其他/未知）

        for idx, node in enumerate(node_list):
            if node == legislator_name:
                communities[idx] = 1  # 立委為正面
            elif node in user_final_sentiment:
                sentiment = user_final_sentiment[node]
                if sentiment == 'POSITIVE':
                    communities[idx] = 1
                elif sentiment == 'NEGATIVE':
                    communities[idx] = 0

        # 統計社群分布
        positive_count = np.sum(communities == 1)
        negative_count = np.sum(communities == 0)
        other_count = np.sum(communities == 2)

        print(f'  正面社群: {positive_count:,} 用戶')
        print(f'  負面社群: {negative_count:,} 用戶')
        print(f'  其他/未知: {other_count:,} 用戶')

        # 計算 Modularity Q 值（單一社群：正負面都在同一社群，delta 都為 1）
        # 使用無向圖公式：Q = (1/2m) × Σ [A_uv - (k_u × k_v)/(2m)] × δ(c_u, c_v)
        # 將所有 POSITIVE 和 NEGATIVE 用戶都視為同一社群（delta 都為 1）
        Q = 0.0

        if m > 0:
            # 建立只包含 POSITIVE 和 NEGATIVE 的掩碼（排除其他/未知）
            valid_mask = (communities == 0) | (communities == 1)  # 0=NEGATIVE, 1=POSITIVE
            
            if valid_mask.sum() < 2:
                print(f'  ⚠️ 有效社群節點數不足，無法計算 Q 值')
                Q = 0.0
            else:
                # 只使用有效節點進行計算
                A_valid = A[valid_mask][:, valid_mask]
                k_valid = k[valid_mask]
                m_valid = A_valid.sum() / 2  # 無向圖的邊數
                
                if m_valid == 0:
                    Q = 0.0
                else:
                    # 使用稀疏矩陣的非零元素進行計算（更高效）
                    # 只遍歷上三角矩陣（避免重複計算）
                    q_sum = 0.0
                    A_valid_coo = A_valid.tocoo()
                    
                    for idx in range(len(A_valid_coo.data)):
                        i = A_valid_coo.row[idx]
                        j = A_valid_coo.col[idx]
                        weight = A_valid_coo.data[idx]
                        
                        # 只計算上三角（i <= j），避免重複
                        if i > j:
                            continue
                        
                        # 所有用戶都在同一社群，delta 都為 1
                        delta = 1.0
                        
                        # 計算期望值（無向圖公式）：(k_i × k_j) / (2 * m_valid)
                        expected = (k_valid[i] * k_valid[j]) / (2 * m_valid) if m_valid > 0 else 0.0
                        
                        # 累加貢獻：(實際權重 - 預期權重) × δ
                        # 注意：無向圖中每條邊只計算一次
                        q_sum += (weight - expected) * delta
                    
                    Q = q_sum / (2 * m_valid) if m_valid > 0 else 0.0

        print(f'  Q 值: {Q:.6f}')

        # 計算留言數統計
        total_comments = len(df)
        avg_comments_per_user = total_comments / n if n > 0 else 0

        # 計算正面/負面社群佔比
        total_classified = positive_count + negative_count
        if total_classified > 0:
            positive_ratio = f'{positive_count / total_classified * 100:.2f}%'
            negative_ratio = f'{negative_count / total_classified * 100:.2f}%'
        else:
            positive_ratio = '0.00%'
            negative_ratio = '0.00%'

        # 儲存結果（不包含其他/未知用戶數）
        result = {
            '立委': legislator_name,
            'Q值': Q,
            '總用戶數': n,
            '正面社群用戶數': positive_count,
            '負面社群用戶數': negative_count,
            '正面社群佔比': positive_ratio,
            '負面社群佔比': negative_ratio,
            '留言總數': total_comments,
            '平均留言數': round(avg_comments_per_user, 2)
        }

        results.append(result)

    return pd.DataFrame(results)

# 獲取所有 CSV 檔案
csv_files = list(data_dir.glob('*.csv'))
print(f'找到 {len(csv_files)} 個 CSV 檔案')

# 計算 Q 值
print('\n' + '=' * 80)
print('計算單一社群 Modularity Q 值（正負面都在同一社群，delta 都為 1）')
print('=' * 80)
df_results = calculate_modularity(csv_files)
df_results = df_results.sort_values('Q值', ascending=False)
df_results.to_csv(output_csv, index=False, encoding='utf-8-sig')
print(f'\n結果已儲存: {output_csv}')

# 顯示統計摘要
print('\n' + '=' * 80)
print('統計摘要')
print('=' * 80)
print(f'  平均 Q 值: {df_results["Q值"].mean():.6f}')
print(f'  最大 Q 值: {df_results["Q值"].max():.6f}')
print(f'  最小 Q 值: {df_results["Q值"].min():.6f}')
print(f'  總立委數: {len(df_results)}')

print('\n完成！')

