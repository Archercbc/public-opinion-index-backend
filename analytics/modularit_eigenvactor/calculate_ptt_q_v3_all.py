# -*- coding: utf-8 -*-
"""
PTT S6 Conductance 計算
Strategy 6: Conductance 分離度指標
輸出: ptt_q_value/立委PTT_Q值_v3.csv + .xlsx
"""

import sys, io, json
import numpy as np
import pandas as pd
from pathlib import Path
from collections import defaultdict
from tqdm import tqdm

if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

PTT_DIR    = Path(__file__).resolve().parent
ANA_DIR    = PTT_DIR / "ptt_user_ana_v2"
OUT_DIR    = PTT_DIR / "ptt_q_value"

MIN_NODES  = 3


# ════════════════════════════════════════════════
# S6 計算核心
# ════════════════════════════════════════════════

def calc_conductance(A, all_nodes, user_sentiment):
    """
    Strategy 6: Conductance = cut_weight / min(vol_POS, vol_NEG)
    越低 = 兩社群邊界越清楚（分化越明顯）
    同時回傳 separation_ratio = 1 − conductance（越高 = 越分化）
    """
    n = len(all_nodes)
    k = np.zeros(n)
    for (i, j), w in A.items():
        k[i] += w; k[j] += w

    nw = np.array([1 if user_sentiment.get(u, 'NEGATIVE') == 'POSITIVE' else 0
                   for u in all_nodes])
    pos_set = set(np.where(nw == 1)[0])

    cut = sum(w for (i, j), w in A.items() if (i in pos_set) != (j in pos_set))
    vol_pos = float(sum(k[i] for i in pos_set))
    vol_neg = float(sum(k[i] for i in range(n) if i not in pos_set))

    if min(vol_pos, vol_neg) == 0:
        return None, None

    cond = cut / min(vol_pos, vol_neg)
    sep  = max(0.0, 1.0 - cond)  # 0=完全混合, >0=有分化（若cond<1）
    return round(cond, 6), round(sep, 6)


# ════════════════════════════════════════════════
# 每位立委處理流程
# ════════════════════════════════════════════════

def process_legislator(leg_name):
    print(f"\n{'─'*55}\n處理: {leg_name}")

    # ── 讀取 CSV ──
    csv_f = ANA_DIR / f"{leg_name}_ptt資料_含情感標籤.csv"
    if not csv_f.exists():
        print(f"  [SKIP] 找不到 {csv_f.name}"); return None

    df       = pd.read_csv(csv_f, encoding='utf-8-sig')
    df_valid = df[df['情感標籤'].isin(['POSITIVE', 'NEGATIVE'])].copy()
    df_uu    = df_valid[df_valid['留言對象類型'] == '用戶'].copy()

    if len(df_uu) == 0:
        print("  [SKIP] 無用戶→用戶邊"); return None

    # ── 用戶情感字典 ──
    user_sentiment = {}
    for _, row in df_valid.iterrows():
        u, s = row['用戶(主發言者)'], row['情感標籤']
        if u not in user_sentiment:
            user_sentiment[u] = s
        elif user_sentiment[u] == 'NEGATIVE' and s == 'POSITIVE':
            user_sentiment[u] = 'POSITIVE'

    # ── 收集節點 ──
    nodes_in_edges = set()
    for _, row in df_uu.iterrows():
        src, tgt = row['用戶(主發言者)'], row['留言給誰']
        if src in user_sentiment: nodes_in_edges.add(src)
        if tgt in user_sentiment: nodes_in_edges.add(tgt)

    all_nodes = list(nodes_in_edges)
    if len(all_nodes) < MIN_NODES:
        print(f"  [SKIP] 節點數 {len(all_nodes)} < {MIN_NODES}"); return None

    node_to_idx = {nd: i for i, nd in enumerate(all_nodes)}
    n     = len(all_nodes)
    n_pos = sum(1 for u in all_nodes if user_sentiment.get(u) == 'POSITIVE')
    n_neg = n - n_pos
    print(f"  節點: {n:,}  (POS:{n_pos:,} NEG:{n_neg:,})")

    # ── 建立鄰接矩陣 A（上三角稀疏字典）──
    A = defaultdict(float)
    for _, row in df_uu.iterrows():
        src, tgt, w = row['用戶(主發言者)'], row['留言給誰'], row['互動次數']
        if src in node_to_idx and tgt in node_to_idx:
            i, j = node_to_idx[src], node_to_idx[tgt]
            if i != j:
                i, j = min(i, j), max(i, j)
                A[(i, j)] += w

    # ── S6: Conductance ──
    cond, sep = calc_conductance(A, all_nodes, user_sentiment)

    def fmt(v): return f"{v:.6f}" if v is not None else "N/A"
    print(f"  S6_cond={fmt(cond)} sep={fmt(sep)}")

    return {
        '立委':            leg_name,
        'S6_Conductance': round(cond, 4) if cond is not None else None,
        'S6_Separation':  round(sep, 4) if sep is not None else None,
        '總節點數':        n,
        'POSITIVE節點':   n_pos,
        'NEGATIVE節點':   n_neg,
    }


# ════════════════════════════════════════════════
# main
# ════════════════════════════════════════════════

def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    csv_files = sorted(ANA_DIR.glob('*_ptt資料_含情感標籤.csv'))
    if not csv_files:
        print("[ERROR] 找不到 ptt_user_ana_v2/"); return

    print(f"找到 {len(csv_files)} 個立委，開始計算 S6 Conductance...\n")
    results = []
    for csv_f in tqdm(csv_files, desc='立委進度', ncols=70):
        name = csv_f.stem.replace('_ptt資料_含情感標籤', '')
        res  = process_legislator(name)
        if res:
            results.append(res)

    if not results:
        print("[ERROR] 沒有結果"); return

    df_out = pd.DataFrame(results).sort_values('S6_Conductance', ascending=True).reset_index(drop=True)

    # CSV
    out_csv = OUT_DIR / "立委PTT_S6值.csv"
    df_out.to_csv(out_csv, index=False, encoding='utf-8-sig')

    # 摘要
    print("\n" + "=" * 60)
    print(f"{'立委':<8} {'S6_Cond':>10} {'S6_Sep':>10} {'節點數':>8}")
    print("-" * 60)
    for _, row in df_out.iterrows():
        def v(x): return f"{x:.4f}" if pd.notna(x) else "  N/A"
        print(f"{row['立委']:<8} {v(row['S6_Conductance']):>10} {v(row['S6_Separation']):>10} {row['總節點數']:>8}")

    print(f"\n[OK] CSV → {out_csv}")


if __name__ == '__main__':
    main()
