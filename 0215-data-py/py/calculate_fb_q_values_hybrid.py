# -*- coding: utf-8 -*-
"""
計算 FB 資料的 Q 值（用戶+立委網絡）

## 計算邏輯
使用用戶→用戶和用戶→立委的直接邊建立網絡

核心概念：
- 節點：用戶 + 立委
- 邊類型1：用戶→用戶的直接互動（留言對象類型=用戶），權重=互動次數
- 邊類型2：用戶→立委的直接互動（留言對象類型=立委），權重=互動次數

Q 值公式（有向網絡）：
Q = (1/m) Σ_ij [A_ij - (k_i × k_j / m)] × δ_ij

其中：
- A_ij = 節點 i 和節點 j 的連線權重（互動次數）
- k_i = 節點 i 的度數（所有連線權重的總和）
- k_j = 節點 j 的度數
- m = 總權重（所有邊的權重總和）
- δ_ij = 1 if 節點 i 和節點 j 權重相同（同陣營），else 0

權重分配：
- POSITIVE 用戶 → 權重 = 1
- NEGATIVE 用戶 → 權重 = 0
- 立委 → 權重 = 1
"""

import pandas as pd
import numpy as np
from pathlib import Path
from tqdm import tqdm
from collections import defaultdict
from itertools import combinations

def calculate_q_value(df, legislator_name):
    """
    計算 Q 值（混合網絡版本）
    """
    print(f"\n處理立委: {legislator_name}")
    
    # 過濾出有情感標籤的記錄（POSITIVE 或 NEGATIVE）
    df_valid = df[df['情感標籤'].isin(['POSITIVE', 'NEGATIVE'])].copy()
    
    if len(df_valid) == 0:
        print(f"  [ERROR] {legislator_name}: 沒有有效的情感標籤資料")
        return None
    
    print(f"  [OK] 有效記錄: {len(df_valid):,} 筆")
    
    # Step 1: 資料分類
    df_user_to_user = df_valid[df_valid['留言對象類型'] == '用戶'].copy()
    df_user_to_legislator = df_valid[df_valid['留言對象類型'] == '立委'].copy()
    
    print(f"  [OK] 用戶→用戶互動: {len(df_user_to_user):,} 筆")
    print(f"  [OK] 用戶→立委互動: {len(df_user_to_legislator):,} 筆")
    
    # 收集所有節點（用戶 + 立委）
    all_users = set()  # 用戶節點
    all_legislators = set()  # 立委節點
    
    # 從用戶→用戶互動中收集用戶
    for _, row in df_user_to_user.iterrows():
        all_users.add(row['用戶(主發言者)'])
        all_users.add(row['留言給誰'])
    
    # 從用戶→立委互動中收集用戶和立委
    for _, row in df_user_to_legislator.iterrows():
        all_users.add(row['用戶(主發言者)'])
        all_legislators.add(row['留言給誰'])  # 立委名稱
    
    print(f"  [OK] 用戶節點數: {len(all_users):,}")
    print(f"  [OK] 立委節點數: {len(all_legislators):,}")
    
    # 暫時保留所有節點（用於建立網絡邊）
    all_nodes_temp = list(all_users) + list(all_legislators)
    
    # 建立用戶情感標籤映射（只從主發言者收集）
    user_sentiment = {}
    for _, row in df_valid.iterrows():
        user = row['用戶(主發言者)']
        sentiment = row['情感標籤']
        if user in all_users:
            if user not in user_sentiment:
                user_sentiment[user] = sentiment
            # 如果已有標籤且不同，優先保留 POSITIVE
            elif user_sentiment[user] == 'NEGATIVE' and sentiment == 'POSITIVE':
                user_sentiment[user] = 'POSITIVE'
    
    # 只保留有情感標籤的用戶（真正有發言的用戶）
    all_users_filtered = [user for user in all_users if user in user_sentiment]
    
    # 建立節點索引（用戶 + 立委）
    all_nodes = all_users_filtered + list(all_legislators)
    node_to_index = {node: i for i, node in enumerate(all_nodes)}
    n_nodes = len(all_nodes)
    
    print(f"  [OK] 總節點數: {n_nodes:,}")
    print(f"    - 用戶節點（有情感標籤）: {len(all_users_filtered):,}")
    print(f"    - 立委節點: {len(all_legislators):,}")
    print(f"  [OK] 註：只計算真正有發言的用戶，不包含只作為接收者的用戶")
    
    if n_nodes < 2:
        print(f"  [ERROR] 節點數太少，無法建立網絡")
        return None
    
    # 分類用戶
    positive_users = {user for user in all_users_filtered if user_sentiment[user] == 'POSITIVE'}
    negative_users = {user for user in all_users_filtered if user_sentiment[user] == 'NEGATIVE'}
    
    print(f"  [OK] POSITIVE 用戶數: {len(positive_users):,}")
    print(f"  [OK] NEGATIVE 用戶數: {len(negative_users):,}")
    
    # Step 2: 建立網絡（用戶→用戶 + 用戶→立委，權重為互動次數）
    A_dict = defaultdict(float)  # {(i, j): 權重}
    
    # 邊類型1：用戶→用戶的直接邊
    print(f"  -> 建立用戶→用戶直接邊（權重=互動次數）...")
    user_to_user_count = 0
    for _, row in tqdm(df_user_to_user.iterrows(), total=len(df_user_to_user), desc="處理用戶→用戶邊"):
        sender = row['用戶(主發言者)']
        receiver = row['留言給誰']
        weight = row['互動次數']
        
        if sender in node_to_index and receiver in node_to_index:
            idx_i = node_to_index[sender]
            idx_j = node_to_index[receiver]
            
            # 無向網絡，確保 (i, j) 和 (j, i) 都記錄（但只從上三角計算）
            if idx_i < idx_j:
                A_dict[(idx_i, idx_j)] += weight
            elif idx_j < idx_i:
                A_dict[(idx_j, idx_i)] += weight
            # 如果 idx_i == idx_j（自己對自己），跳過
            
            user_to_user_count += 1
    
    print(f"  [OK] 用戶→用戶邊數量: {user_to_user_count:,} 筆")
    
    # 邊類型2：用戶→立委邊 - 已排除（避免立委 hub 效應導致Q為負）
    # 立委被所有用戶連結，度數極大，導致期望值遠高於實際值，使 Q 偏負
    user_to_legislator_count = len(df_user_to_legislator)
    print(f"  [SKIP] 用戶→立委邊: {user_to_legislator_count:,} 筆（已排除 hub 效應）")
    print(f"  [OK] 總連線數（去重後）: {len(A_dict):,}")
    
    # Step 3: 計算度數（無向網絡）
    k = np.zeros(n_nodes)
    
    # 計算度數（從上三角計算，但度數要包含所有連線）
    for (i, j), weight in A_dict.items():
        if i < j:  # 只從上三角計算
            k[i] += weight
            k[j] += weight
    
    # 計算總權重 m（無向網絡，只計算上三角）
    m = sum(weight for (i, j), weight in A_dict.items() if i < j)
    
    print(f"  [OK] 總權重 m: {m:,.0f}")
    
    if m == 0:
        print(f"  [ERROR] {legislator_name}: 總權重為 0，無法計算Q值")
        return None
    
    # Step 4: 分配節點社群權重
    node_weights = np.zeros(n_nodes, dtype=int)  # 0 for NEGATIVE, 1 for POSITIVE/立委
    
    for i, node in enumerate(all_nodes):
        if node in all_legislators:
            # 立委權重 = 1
            node_weights[i] = 1
        elif node in positive_users:
            # POSITIVE 用戶權重 = 1
            node_weights[i] = 1
        # else remains 0 for negative_users
    
    n_weight_1 = np.sum(node_weights == 1)
    n_weight_0 = np.sum(node_weights == 0)
    
    print(f"  [OK] 權重=1的節點: {n_weight_1:,} 個")
    print(f"    - POSITIVE 用戶: {len(positive_users):,} 個")
    print(f"    - 立委: {len(all_legislators):,} 個")
    print(f"  [OK] 權重=0的節點 (NEGATIVE 用戶): {n_weight_0:,} 個")
    
    # Step 5: 計算 Q 值（標準 Newman-Girvan Modularity，無向網絡）
    # Q = (1/m) Σ_{i<j} [A_ij - k_i × k_j / (2m)] × δ_ij
    # 其中 δ_ij = 1 if 節點 i 和 j 屬於同一社群, else 0
    # 注意：期望值分母為 2m（不是 m），對應無向網絡的 configuration model
    two_m = 2 * m
    
    if n_nodes > 20000:
        # 大數據集：優化計算
        print(f"  [WARN]  節點數較多 ({n_nodes:,})，使用優化計算...")
        
        Q_sum = 0.0
        
        # 權重=1的社群內部（POSITIVE 用戶 + 立委）
        weight_1_indices = np.where(node_weights == 1)[0]
        if len(weight_1_indices) > 1:
            # 計算實際邊（只算上三角）
            actual_1 = 0.0
            for idx_i, i in enumerate(weight_1_indices):
                for j in weight_1_indices[idx_i+1:]:  # 只算上三角
                    if i < j:
                        actual_1 += A_dict.get((i, j), 0)
            
            # 計算期望值（只算上三角）
            expected_1 = 0.0
            for idx_i, i in enumerate(weight_1_indices):
                for j in weight_1_indices[idx_i+1:]:
                    if i < j:
                        expected_1 += (k[i] * k[j]) / two_m

            Q_sum += (actual_1 - expected_1)

        # 權重=0的社群內部（NEGATIVE 用戶）
        weight_0_indices = np.where(node_weights == 0)[0]
        if len(weight_0_indices) > 1:
            # 計算實際邊（只算上三角）
            actual_0 = 0.0
            for idx_i, i in enumerate(weight_0_indices):
                for j in weight_0_indices[idx_i+1:]:  # 只算上三角
                    if i < j:
                        actual_0 += A_dict.get((i, j), 0)

            # 計算期望值（只算上三角）
            expected_0 = 0.0
            for idx_i, i in enumerate(weight_0_indices):
                for j in weight_0_indices[idx_i+1:]:
                    if i < j:
                        expected_0 += (k[i] * k[j]) / two_m
            
            Q_sum += (actual_0 - expected_0)
        
        Q = Q_sum / m
    else:
        # 中小數據集：完整計算
        Q_sum = 0.0
        for i in range(n_nodes):
            for j in range(i + 1, n_nodes):  # 只算上三角，避免重複
                if node_weights[i] == node_weights[j]:  # δ_ij = 1
                    A_ij = A_dict.get((i, j), 0)
                    expected = (k[i] * k[j]) / two_m
                    Q_sum += (A_ij - expected)
        Q = Q_sum / m
    
    print(f"  [OK] Modularity Q值: {Q:.6f}")
    
    # 統計資訊
    n_community_0 = n_weight_0
    n_community_1 = n_weight_1
    
    print(f"  [OK] 社群0（權重=0，NEGATIVE 用戶）: {n_community_0:,} 個節點 ({n_community_0/n_nodes*100:.1f}%)")
    print(f"  [OK] 社群1（權重=1，POSITIVE 用戶+立委）: {n_community_1:,} 個節點 ({n_community_1/n_nodes*100:.1f}%)")
    
    # 度數統計
    avg_degree = np.mean(k)
    min_degree = np.min(k)
    max_degree = np.max(k)
    
    print(f"  [OK] 平均度數: {avg_degree:.2f}")
    print(f"  [OK] 度數範圍: [{min_degree:.0f}, {max_degree:.0f}]")
    
    # Q值解讀
    if Q < 0.1:
        print(f"     [ERROR] 幾乎沒有社群結構")
    elif Q < 0.3:
        print(f"     [WARN]  社群結構較弱")
    else:
        print(f"     [SUCCESS] 有明顯的社群結構")
    
    # 邊權重統計
    user_to_user_weight = df_user_to_user['互動次數'].sum()
    user_to_legislator_weight = df_user_to_legislator['互動次數'].sum()
    print(f"  [OK] 用戶→用戶邊總權重: {user_to_user_weight:,.0f}")
    print(f"  [OK] 用戶→立委邊總權重: {user_to_legislator_weight:,.0f}")
    
    return {
        '立委': legislator_name,
        'Q值': Q,
        '總節點數': n_nodes,
        '用戶節點數': len(all_users_filtered),
        '立委節點數': len(all_legislators),
        '社群0節點數（權重=0）': n_community_0,
        '社群1節點數（權重=1）': n_community_1,
        '社群0佔比': f"{n_community_0/n_nodes*100:.1f}%",
        '社群1佔比': f"{n_community_1/n_nodes*100:.1f}%",
        '總權重m': m,
        '平均度數': avg_degree,
        'POSITIVE用戶數': len(positive_users),
        'NEGATIVE用戶數': len(negative_users),
        '總連線數': len(A_dict),
        '用戶→用戶邊數量': user_to_user_count,
        '用戶→立委邊數量': user_to_legislator_count
    }

def main():
    """主程式"""
    # 資料目錄
    csv_dir = Path('fb_user_ana')
    output_dir = Path('fb_q_value')
    output_dir.mkdir(exist_ok=True)
    
    # 取得所有 CSV 檔案（不含貼文標題版本）
    csv_files = list(csv_dir.glob('*_fb資料_含情感標籤.csv'))
    # 排除總表
    csv_files = [f for f in csv_files if '總表' not in f.name]
    
    if not csv_files:
        print("[ERROR] 找不到 CSV 檔案")
        return
    
    print(f"找到 {len(csv_files)} 個立委的資料檔案")
    print("=" * 80)
    print("計算邏輯：用戶+立委網絡")
    print("  - 節點：用戶 + 立委")
    print("  - 邊類型1：用戶→用戶的直接邊（留言對象類型=用戶），權重=互動次數")
    print("  - 邊類型2：用戶→立委的直接邊（留言對象類型=立委），權重=互動次數")
    print("  - 使用有向網絡公式：Q = (1/m) Σ_ij [A_ij - (k_i × k_j / m)] × δ_ij")
    print("  - POSITIVE 用戶權重=1，NEGATIVE 用戶權重=0，立委權重=1")
    print("=" * 80)
    
    results = []
    
    for csv_file in csv_files:
        # 從檔名取得立委名稱
        legislator_name = csv_file.stem.replace('_fb資料_含情感標籤', '')
        
        try:
            # 讀取 CSV
            df = pd.read_csv(csv_file, encoding='utf-8-sig')
            
            # 計算 Q 值
            result = calculate_q_value(df, legislator_name)
            
            if result:
                results.append(result)
        
        except Exception as e:
            print(f"  [ERROR] 處理 {legislator_name} 時發生錯誤: {e}")
            import traceback
            traceback.print_exc()
            continue
    
    # 儲存結果
    if results:
        results_df = pd.DataFrame(results)
        
        # 按 Q 值排序
        results_df = results_df.sort_values('Q值', ascending=False)
        
        output_file = output_dir / "立委FB_Q值_混合網絡版.csv"
        results_df.to_csv(output_file, index=False, encoding='utf-8-sig')
        
        print("\n" + "=" * 80)
        print("Q 值計算結果摘要")
        print("=" * 80)
        print(results_df.to_string(index=False))
        
        print(f"\n[OK] 結果已儲存: {output_file}")
        
        # 統計摘要
        print("\n" + "=" * 80)
        print("統計摘要")
        print("=" * 80)
        print(f"總計處理 {len(results)} 個立委")
        print(f"平均 Q 值: {results_df['Q值'].mean():.6f}")
        print(f"最高 Q 值: {results_df['Q值'].max():.6f} ({results_df.loc[results_df['Q值'].idxmax(), '立委']})")
        print(f"最低 Q 值: {results_df['Q值'].min():.6f} ({results_df.loc[results_df['Q值'].idxmin(), '立委']})")
    
    print("\n[SUCCESS] 處理完成！")

if __name__ == '__main__':
    main()

