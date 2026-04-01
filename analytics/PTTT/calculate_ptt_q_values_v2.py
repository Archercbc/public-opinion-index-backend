# -*- coding: utf-8 -*-
"""
計算 PTT 立委 Q 值（v2：使用真實回覆邊）
輸入：ptt_user_ana_v2/{立委}_ptt資料_含情感標籤.csv
輸出：ptt_q_value/立委PTT_Q值_v2.csv
"""

import sys, io
import numpy as np
import pandas as pd
from pathlib import Path
from collections import defaultdict
from tqdm import tqdm

if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

PTT_DIR  = Path(__file__).resolve().parent
ANA_DIR  = PTT_DIR / "ptt_user_ana_v2"
OUT_DIR  = PTT_DIR / "ptt_q_value"
MIN_NODES = 3


def calculate_q(df, legislator_name):
    print(f"\n處理: {legislator_name}")

    df_valid = df[df['情感標籤'].isin(['POSITIVE', 'NEGATIVE'])].copy()
    if len(df_valid) == 0:
        print("  [SKIP] 無有效情感標籤"); return None

    # 只取用戶→用戶回覆邊（排除用戶→立委 hub 效應）
    df_uu = df_valid[df_valid['留言對象類型'] == '用戶'].copy()
    df_ul = df_valid[df_valid['留言對象類型'] == '立委'].copy()
    print(f"  回覆邊: {len(df_uu):,}  →立委邊: {len(df_ul):,}（排除）")

    if len(df_uu) == 0:
        print("  [SKIP] 無用戶→用戶回覆邊"); return None

    # 收集有情感標籤的發言用戶
    user_sentiment = {}
    for _, row in df_valid.iterrows():
        u = row['用戶(主發言者)']
        s = row['情感標籤']
        if u not in user_sentiment:
            user_sentiment[u] = s
        elif user_sentiment[u] == 'NEGATIVE' and s == 'POSITIVE':
            user_sentiment[u] = 'POSITIVE'

    # 只保留出現在回覆邊中的節點
    nodes_in_edges = set()
    for _, row in df_uu.iterrows():
        src = row['用戶(主發言者)']
        tgt = row['留言給誰']
        if src in user_sentiment:
            nodes_in_edges.add(src)
        if tgt in user_sentiment:
            nodes_in_edges.add(tgt)

    all_nodes = list(nodes_in_edges)
    if len(all_nodes) < MIN_NODES:
        print(f"  [SKIP] 節點數 {len(all_nodes)} < {MIN_NODES}"); return None

    node_to_idx = {n: i for i, n in enumerate(all_nodes)}
    n = len(all_nodes)
    print(f"  節點數: {n:,}")

    # 建立鄰接矩陣（無向，上三角）
    A = defaultdict(float)
    for _, row in tqdm(df_uu.iterrows(), total=len(df_uu), desc="  建立邊", leave=False):
        src = row['用戶(主發言者)']
        tgt = row['留言給誰']
        w   = row['互動次數']
        if src in node_to_idx and tgt in node_to_idx:
            i, j = node_to_idx[src], node_to_idx[tgt]
            if i != j:
                i, j = min(i, j), max(i, j)
                A[(i, j)] += w

    # 計算度數
    k = np.zeros(n)
    for (i, j), w in A.items():
        k[i] += w; k[j] += w
    m = sum(A.values())

    if m == 0:
        print("  [SKIP] 總權重為 0"); return None

    # 社群：POSITIVE=1, NEGATIVE=0
    node_weights = np.array([1 if user_sentiment.get(u, 'NEGATIVE') == 'POSITIVE' else 0 for u in all_nodes])
    two_m = 2 * m

    pos_idx = np.where(node_weights == 1)[0]
    neg_idx = np.where(node_weights == 0)[0]

    def community_sum(idx_arr):
        actual = expected = 0.0
        for ii, i in enumerate(idx_arr):
            for j in idx_arr[ii+1:]:
                i2, j2 = min(i, j), max(i, j)
                actual   += A.get((i2, j2), 0)
                expected += k[i] * k[j] / two_m
        return actual - expected

    Q_sum = 0.0
    if len(pos_idx) > 1: Q_sum += community_sum(pos_idx)
    if len(neg_idx) > 1: Q_sum += community_sum(neg_idx)
    Q = Q_sum / m

    n_pos = int(np.sum(node_weights == 1))
    n_neg = int(np.sum(node_weights == 0))
    print(f"  POSITIVE: {n_pos:,}  NEGATIVE: {n_neg:,}  Q = {Q:.6f}")

    return {
        '立委':          legislator_name,
        'Q值':           Q,
        '總節點數':       n,
        'POSITIVE節點數': n_pos,
        'NEGATIVE節點數': n_neg,
        'POSITIVE佔比':  f"{n_pos/n*100:.1f}%",
        'NEGATIVE佔比':  f"{n_neg/n*100:.1f}%",
        '回覆邊數':       len(A),
        '總權重m':        m,
        '平均度數':       float(np.mean(k)),
    }


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    csv_files = sorted(ANA_DIR.glob('*_ptt資料_含情感標籤.csv'))
    if not csv_files:
        print("[ERROR] 找不到 ptt_user_ana_v2/，請先跑 build_ptt_q_ec_inputs_v2.py"); return

    print(f"找到 {len(csv_files)} 個立委")
    results = []
    for csv_f in csv_files:
        name = csv_f.stem.replace('_ptt資料_含情感標籤', '')
        df   = pd.read_csv(csv_f, encoding='utf-8-sig')
        res  = calculate_q(df, name)
        if res: results.append(res)

    if not results:
        print("[ERROR] 沒有任何結果"); return

    df_out = pd.DataFrame(results).sort_values('Q值', ascending=False).reset_index(drop=True)
    out    = OUT_DIR / "立委PTT_Q值_v2.csv"
    df_out.to_csv(out, index=False, encoding='utf-8-sig')

    print("\n" + "=" * 60)
    print(df_out[['立委', 'Q值', '總節點數', 'POSITIVE節點數', 'NEGATIVE節點數']].to_string(index=False))
    print(f"\n[OK] 儲存至 {out}")


if __name__ == '__main__':
    main()
