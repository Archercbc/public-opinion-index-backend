# -*- coding: utf-8 -*-
"""
計算 FB 資料的 Q 值（用戶-用戶投影網絡版本）

## 計算邏輯
改用「用戶-用戶投影網絡」：
- 如果兩個用戶都對同一立委留言，就在這兩個用戶之間建立連線
- 使用無向網絡公式：Q = (1/2m) Σ_ij [A_ij - (k_i × k_j / 2m)] × δ_ij

權重分配：
- POSITIVE 用戶 -> 1（反對罷免）
- NEGATIVE 用戶 -> 0（支持罷免）
"""

import pandas as pd
import numpy as np
from pathlib import Path
from tqdm import tqdm
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from itertools import combinations
import multiprocessing as mp

def calculate_q_value(df, legislator_name):
    """
    計算 Q 值（用戶-用戶投影網絡版本）
    """
    print(f"\n處理立委: {legislator_name}")
    
    # 分別處理 POSITIVE 和 NEGATIVE
    df_positive = df[df['情感標籤'] == 'POSITIVE'].copy()
    df_negative = df[df['情感標籤'] == 'NEGATIVE'].copy()
    
    print(f"  [OK] POSITIVE 記錄: {len(df_positive):,} 筆")
    print(f"  [OK] NEGATIVE 記錄: {len(df_negative):,} 筆")
    
    # Step 1: 收集對立委留言的用戶
    positive_users = set()
    negative_users = set()
    
    # 收集POSITIVE用戶（留言給立委的）
    for _, row in df_positive.iterrows():
        if row['留言給誰'] == legislator_name:
            positive_users.add(row['用戶(主發言者)'])
    
    # 收集NEGATIVE用戶（留言給立委的）
    for _, row in df_negative.iterrows():
        if row['留言給誰'] == legislator_name:
            negative_users.add(row['用戶(主發言者)'])
    
    print(f"  [OK] POSITIVE 用戶數: {len(positive_users):,}")
    print(f"  [OK] NEGATIVE 用戶數: {len(negative_users):,}")
    
    # 檢查用戶數
    if len(positive_users) < 2 and len(negative_users) < 2:
        print(f"  [ERROR] 每個社群至少需要2個用戶才能計算Q值")
        return None
    
    # 所有用戶（不包含立委）
    all_users = list(positive_users | negative_users)
    user_to_index = {user: i for i, user in enumerate(all_users)}
    n_users = len(all_users)
    
    print(f"  [OK] 總用戶數: {n_users:,}")
    
    # Step 2: 建立用戶-用戶投影網絡
    # 如果兩個用戶都對同一立委留言，就在這兩個用戶之間建立連線
    
    # 統計每個用戶對立委的留言次數（用於加權）
    user_comment_count = defaultdict(int)
    
    for _, row in df_positive.iterrows():
        if row['留言給誰'] == legislator_name:
            user = row['用戶(主發言者)']
            user_comment_count[user] += row['互動次數']
    
    for _, row in df_negative.iterrows():
        if row['留言給誰'] == legislator_name:
            user = row['用戶(主發言者)']
            user_comment_count[user] += row['互動次數']
    
    def build_pairs_parallel(users_list, user_to_index_dict):
        """
        平行化建立用戶對連線
        """
        users_list = list(users_list)
        n_users = len(users_list)
        
        if n_users < 2:
            return {}
        
        # 分塊處理
        chunk_size = max(100, n_users // (mp.cpu_count() * 4))  # 動態調整分塊大小
        chunks = []
        
        # 將用戶列表分成多個分塊，每個分塊處理與其他所有用戶的連線
        # 但這樣會重複，所以改用：每個分塊處理自己內部的連線
        for i in range(0, n_users, chunk_size):
            chunk = users_list[i:min(i+chunk_size, n_users)]
            chunks.append(chunk)
        
        def process_chunk(chunk):
            """處理一個分塊內部的連線"""
            local_dict = {}
            chunk_indices = [user_to_index_dict[user] for user in chunk if user in user_to_index_dict]
            
            for idx_i, i in enumerate(chunk_indices):
                for j in chunk_indices[idx_i+1:]:
                    local_dict[(i, j)] = 1
                    local_dict[(j, i)] = 1
            
            return local_dict
        
        # 平行處理
        A_dict_local = {}
        if len(chunks) > 1:
            with ThreadPoolExecutor(max_workers=min(mp.cpu_count(), len(chunks))) as executor:
                results = list(tqdm(
                    executor.map(process_chunk, chunks),
                    total=len(chunks),
                    desc="平行建立連線"
                ))
            
            # 合併結果
            for result in results:
                A_dict_local.update(result)
        else:
            # 如果只有一個分塊，直接處理
            A_dict_local = process_chunk(chunks[0])
        
        # 處理跨分塊的連線（如果分塊數>1）
        if len(chunks) > 1:
            def process_cross_chunk(chunk_pair):
                """處理兩個分塊之間的連線"""
                chunk1, chunk2 = chunk_pair
                local_dict = {}
                chunk1_indices = [user_to_index_dict[user] for user in chunk1 if user in user_to_index_dict]
                chunk2_indices = [user_to_index_dict[user] for user in chunk2 if user in user_to_index_dict]
                
                for i in chunk1_indices:
                    for j in chunk2_indices:
                        local_dict[(i, j)] = 1
                        local_dict[(j, i)] = 1
                
                return local_dict
            
            # 生成所有分塊對
            chunk_pairs = []
            for i in range(len(chunks)):
                for j in range(i+1, len(chunks)):
                    chunk_pairs.append((chunks[i], chunks[j]))
            
            if chunk_pairs:
                with ThreadPoolExecutor(max_workers=min(mp.cpu_count(), len(chunk_pairs))) as executor:
                    cross_results = list(tqdm(
                        executor.map(process_cross_chunk, chunk_pairs),
                        total=len(chunk_pairs),
                        desc="建立跨分塊連線"
                    ))
                
                # 合併跨分塊結果
                for result in cross_results:
                    A_dict_local.update(result)
        
        return A_dict_local
    
    # 建立用戶-用戶連線（無向網絡，使用平行化）
    A_dict = {}
    
    # POSITIVE用戶之間的連線
    if len(positive_users) > 1:
        print(f"  -> 建立 POSITIVE 用戶之間的連線（{len(positive_users):,} 個用戶）...")
        positive_dict = build_pairs_parallel(positive_users, user_to_index)
        A_dict.update(positive_dict)
    
    # NEGATIVE用戶之間的連線
    if len(negative_users) > 1:
        print(f"  -> 建立 NEGATIVE 用戶之間的連線（{len(negative_users):,} 個用戶）...")
        negative_dict = build_pairs_parallel(negative_users, user_to_index)
        A_dict.update(negative_dict)
    
    # Step 3: 計算度數（無向網絡）
    k = np.zeros(n_users)
    
    # 計算度數（只從上三角計算，避免重複）
    for (i, j), weight in A_dict.items():
        if i < j:  # 只從上三角計算
            k[i] += weight
            k[j] += weight
    
    # 計算總邊數 m（無向網絡，只計算上三角）
    m = sum(weight for (i, j), weight in A_dict.items() if i < j)
    
    print(f"  [OK] 總邊數 m: {m:,.0f}")
    
    if m == 0:
        print(f"  [ERROR] {legislator_name}: 總邊數為 0，無法計算Q值")
        return None
    
    # Step 4: 分配權重
    user_weight = {}
    for user in positive_users:
        user_weight[user] = 1  # POSITIVE = 1
    
    for user in negative_users:
        user_weight[user] = 0  # NEGATIVE = 0
    
    user_weights = np.array([user_weight[user] for user in all_users])
    
    # 統計權重分布
    n_weight_1 = np.sum(user_weights == 1)
    n_weight_0 = np.sum(user_weights == 0)
    
    print(f"  [OK] 權重=1的用戶: {n_weight_1:,} 個")
    print(f"  [OK] 權重=0的用戶: {n_weight_0:,} 個")
    
    # Step 5: 計算 Q 值（無向網絡公式）
    # Q = (1/2m) Σ_ij [A_ij - (k_i × k_j / 2m)] × δ_ij
    
    if n_users > 5000:
        # 大數據集：優化計算
        print(f"  [WARN]  用戶數較多 ({n_users:,})，使用優化計算...")
        
        # 只計算權重相同的用戶對
        weight_1_indices = np.where(user_weights == 1)[0]
        weight_0_indices = np.where(user_weights == 0)[0]
        
        Q_sum = 0.0
        
        # 權重=1的社群內部
        if len(weight_1_indices) > 1:
            k_1 = k[weight_1_indices]
            # 計算實際邊（只算上三角）
            actual_1 = 0.0
            for idx_i, i in enumerate(weight_1_indices):
                for j in weight_1_indices[idx_i+1:]:  # 只算上三角
                    actual_1 += A_dict.get((i, j), 0)
            
            # 計算期望值（只算上三角）
            expected_1 = 0.0
            for idx_i, i in enumerate(weight_1_indices):
                for j in weight_1_indices[idx_i+1:]:
                    expected_1 += (k[i] * k[j]) / (2 * m)
            
            Q_sum += (actual_1 - expected_1)
        
        # 權重=0的社群內部
        if len(weight_0_indices) > 1:
            k_0 = k[weight_0_indices]
            # 計算實際邊（只算上三角）
            actual_0 = 0.0
            for idx_i, i in enumerate(weight_0_indices):
                for j in weight_0_indices[idx_i+1:]:  # 只算上三角
                    actual_0 += A_dict.get((i, j), 0)
            
            # 計算期望值（只算上三角）
            expected_0 = 0.0
            for idx_i, i in enumerate(weight_0_indices):
                for j in weight_0_indices[idx_i+1:]:
                    expected_0 += (k[i] * k[j]) / (2 * m)
            
            Q_sum += (actual_0 - expected_0)
        
        Q = Q_sum / (2 * m)
    else:
        # 中小數據集：完整計算
        Q_sum = 0.0
        
        for i in range(n_users):
            for j in range(i+1, n_users):  # 只算上三角，避免重複
                if user_weights[i] == user_weights[j]:  # δ_ij = 1
                    A_ij = A_dict.get((i, j), 0)
                    expected = (k[i] * k[j]) / (2 * m)
                    Q_sum += (A_ij - expected)
        
        Q = Q_sum / (2 * m)
    
    print(f"  [OK] Modularity Q值: {Q:.6f}")
    
    # 統計社群
    n_community_0 = n_weight_0
    n_community_1 = n_weight_1
    
    print(f"  [OK] 社群0（權重=0，NEGATIVE）: {n_community_0:,} 個用戶 ({n_community_0/n_users*100:.1f}%)")
    print(f"  [OK] 社群1（權重=1，POSITIVE）: {n_community_1:,} 個用戶 ({n_community_1/n_users*100:.1f}%)")
    
    # 檢查度數分布
    avg_degree = np.mean(k)
    max_degree = np.max(k)
    min_degree = np.min(k)
    print(f"  [OK] 平均度數: {avg_degree:.2f}")
    print(f"  [OK] 度數範圍: [{min_degree:.0f}, {max_degree:.0f}]")
    
    if Q < 0.1:
        print(f"     [ERROR] 幾乎沒有社群結構")
    elif Q < 0.3:
        print(f"     [WARN]  社群結構較弱")
    else:
        print(f"     [SUCCESS] 有明顯的社群結構")
    
    # 檢查社群比例
    if len(positive_users) / n_users > 0.95 or len(negative_users) / n_users > 0.95:
        print(f"     [WARN]  社群分佈極端不平衡")
    
    return {
        '立委': legislator_name,
        'Q值': Q,
        '總用戶數': n_users,
        '社群0用戶數（權重=0）': int(n_community_0),
        '社群1用戶數（權重=1）': int(n_community_1),
        '社群0佔比': f"{n_community_0/n_users*100:.1f}%",
        '社群1佔比': f"{n_community_1/n_users*100:.1f}%",
        '總邊數m': m,
        '平均度數': f"{avg_degree:.2f}",
        'POSITIVE用戶數': len(positive_users),
        'NEGATIVE用戶數': len(negative_users)
    }

def main():
    """主程式"""
    csv_dir = Path('fb_user_ana')
    output_dir = Path('fb_q_value')
    output_dir.mkdir(exist_ok=True)
    
    csv_files = [f for f in csv_dir.glob('*_fb資料_含情感標籤.csv')]
    
    if not csv_files:
        print("[ERROR] 找不到 CSV 檔案")
        return
    
    print(f"找到 {len(csv_files)} 個立委的資料檔案")
    print("=" * 80)
    print("計算邏輯：用戶-用戶投影網絡")
    print("  - 如果兩個用戶都對同一立委留言，就在這兩個用戶之間建立連線")
    print("  - 使用無向網絡公式：Q = (1/2m) Σ_ij [A_ij - (k_i × k_j / 2m)] × δ_ij")
    print("  - POSITIVE 用戶權重=1，NEGATIVE 用戶權重=0")
    print("=" * 80)
    
    results = []
    
    for csv_file in csv_files:
        legislator_name = csv_file.stem.replace('_fb資料_含情感標籤', '')
        
        try:
            df = pd.read_csv(csv_file, encoding='utf-8-sig')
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
        results_df = results_df.sort_values('Q值', ascending=False)
        
        output_file = output_dir / "立委FB_Q值_投影網絡版.csv"
        results_df.to_csv(output_file, index=False, encoding='utf-8-sig')
        print(f"\n[OK] 結果已儲存: {output_file}")
        
        print("\n" + "=" * 80)
        print("Q 值計算結果摘要")
        print("=" * 80)
        print(results_df.to_string(index=False))
        
        print(f"\n總計處理 {len(results)} 個立委")
        print(f"平均 Q 值: {results_df['Q值'].mean():.6f}")
        print(f"最高 Q 值: {results_df['Q值'].max():.6f} ({results_df.loc[results_df['Q值'].idxmax(), '立委']})")
        print(f"最低 Q 值: {results_df['Q值'].min():.6f} ({results_df.loc[results_df['Q值'].idxmin(), '立委']})")
    
    print("\n[SUCCESS] 處理完成！")

if __name__ == '__main__':
    main()

