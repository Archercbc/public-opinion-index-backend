#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
從 LEG.LEG MongoDB 直接計算 YT Q 值（真實回覆網路版）+ 網路指標

資料來源: LEG.LEG (platform='youtube', target=立委)
  - 情感標籤: doc['情感標籤'] (POSITIVE/NEGATIVE/NEUTRAL)
  - 回覆邊:   comments_history[].reply_path[0].user_name

計算內容:
  1. 真實回覆網路 Modularity Q (雙社群: POSITIVE vs NEGATIVE)
  2. Eigenvector Centrality (in/out)
  3. PageRank, Betweenness, in/out degree

輸出: cal/core/yt_cal/outputs/

使用方式:
  python cal/core/yt_cal/run_yt_leg.py --legislators 黃健豪 謝衣鳳 羅廷瑋
  python cal/core/yt_cal/run_yt_leg.py   # 跑所有有 YT 資料的立委
"""

import sys, io, json, argparse
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

import pandas as pd
import networkx as nx
from pathlib import Path
from collections import defaultdict
from pymongo import MongoClient

SCRIPT_DIR = Path(__file__).resolve().parent
BASE_DIR   = SCRIPT_DIR.parent.parent.parent / 'fbb gemunu aba'
YT_DIR     = BASE_DIR / 'data' / 'yt'        # Gemini 分析結果
OUTPUT_DIR = SCRIPT_DIR / 'outputs'
OUTPUT_DIR.mkdir(exist_ok=True)

MONGO_URI = 'mongodb://localhost:27017/'
DB_NAME   = 'LEG'
COLL_NAME = 'LEG'


# ─────────────────────────────────────────────────────────
# 情感標籤：Gemini 結果優先，LEG.LEG YouTube 標籤補充
# ─────────────────────────────────────────────────────────
def load_sentiment_merged(coll, legislator_name):
    """
    合併策略：
    1. 先從 LEG.LEG (platform=youtube) 讀取全體 YouTube 用戶情感標籤
    2. 再用 Gemini 分析結果（data/yt/{立委}.json）覆蓋（Gemini 優先）
    返回 {user_name: 'POSITIVE'|'NEGATIVE'} dict
    """
    sentiment = {}

    # Step 1: LEG.LEG YouTube 標籤（基底）
    for doc in coll.find(
        {'target': legislator_name, 'target_type': 'legislator', 'platform': 'youtube'},
        {'user_name': 1, '情感標籤': 1}
    ):
        user  = (doc.get('user_name') or '').strip()
        label = (doc.get('情感標籤') or '').strip().upper()
        if user and label in ('POSITIVE', 'NEGATIVE'):
            sentiment[user] = label

    leg_count = len(sentiment)
    print(f"  LEG.LEG YouTube 標籤: {leg_count:,}")

    # Step 2: Gemini 覆蓋（優先）
    jf = YT_DIR / f"{legislator_name}.json"
    gemini_count = 0
    if jf.exists():
        for r in json.loads(jf.read_text('utf-8')):
            user  = (r.get('使用者') or '').strip()
            label = (r.get('情感標籤') or '').strip().upper()
            if user and label in ('POSITIVE', 'NEGATIVE'):
                sentiment[user] = label
                gemini_count += 1
    print(f"  Gemini 覆蓋補充: {gemini_count:,}  合計唯一用戶: {len(sentiment):,}")

    return sentiment


# ─────────────────────────────────────────────────────────
# 回覆邊：從 LEG.LEG YouTube comments_history.reply_path 讀取
# ─────────────────────────────────────────────────────────
def load_reply_edges(coll, legislator_name):
    """返回 list of (replier, replied_to)"""
    edges = []
    for doc in coll.find(
        {'target': legislator_name, 'target_type': 'legislator', 'platform': 'youtube'},
        {'user_name': 1, 'comments_history': 1}
    ):
        author = (doc.get('user_name') or '').strip()
        if not author:
            continue
        for cm in doc.get('comments_history', []):
            if not isinstance(cm, dict):
                continue
            rp = cm.get('reply_path') or []
            if rp and isinstance(rp[0], dict):
                replied_to = (rp[0].get('user_name') or '').strip()
                if replied_to and replied_to != author:
                    edges.append((author, replied_to))
    return edges


# ─────────────────────────────────────────────────────────
# Q 值計算（真實回覆網路，雙社群 POSITIVE vs NEGATIVE）
# ─────────────────────────────────────────────────────────
def calculate_q(edges, sentiment):
    """
    使用真實回覆邊建立無向加權圖，計算雙社群 Modularity Q

    Q = (1/2m) Σ_{u,v} [A_uv - k_u*k_v/(2m)] * δ(c_u, c_v)
    - 只計算兩端都有 POSITIVE/NEGATIVE 標籤的邊
    """
    if not edges:
        return None, None

    # 無向加權圖（累積回覆次數）
    ew = defaultdict(int)
    for u, v in edges:
        key = (min(u, v), max(u, v))
        ew[key] += 1

    G = nx.Graph()
    for (u, v), w in ew.items():
        G.add_edge(u, v, weight=w)

    total_nodes = G.number_of_nodes()
    total_edges = G.number_of_edges()
    print(f"  互動圖：{total_nodes:,} 節點，{total_edges:,} 邊")

    # 只取有情感標籤的節點
    labeled = {n: sentiment[n] for n in G.nodes() if n in sentiment}
    pos_n = sum(1 for v in labeled.values() if v == 'POSITIVE')
    neg_n = sum(1 for v in labeled.values() if v == 'NEGATIVE')
    print(f"  有標籤節點：{len(labeled):,}  POSITIVE={pos_n}  NEGATIVE={neg_n}")

    if len(labeled) < 2 or pos_n == 0 or neg_n == 0:
        print("  [SKIP] 標籤節點不足")
        return None, G

    # 子圖（只含有標籤節點）
    SG = G.subgraph(list(labeled.keys()))
    m = sum(d.get('weight', 1) for _, _, d in SG.edges(data=True))
    if m == 0:
        print("  [SKIP] 子圖無邊")
        return None, G

    # 加權度
    k = {n: sum(d.get('weight', 1) for _, _, d in SG.edges(n, data=True))
         for n in SG.nodes()}

    # 正確 Q 公式：Q = Σ_c [ L_c/m - (d_c/2m)² ]
    # L_c = 社群 c 內部邊總權重，d_c = 社群 c 所有節點的度數之和
    # 好處：自動包含 null model 懲罰（同社群非邊也扣分）
    L_pos = sum(d.get('weight', 1) for u, v, d in SG.edges(data=True)
                if labeled.get(u) == 'POSITIVE' and labeled.get(v) == 'POSITIVE')
    L_neg = sum(d.get('weight', 1) for u, v, d in SG.edges(data=True)
                if labeled.get(u) == 'NEGATIVE' and labeled.get(v) == 'NEGATIVE')
    d_pos = sum(k[n] for n in SG.nodes() if labeled.get(n) == 'POSITIVE')
    d_neg = sum(k[n] for n in SG.nodes() if labeled.get(n) == 'NEGATIVE')

    Q = (L_pos / m - (d_pos / (2 * m)) ** 2) + \
        (L_neg / m - (d_neg / (2 * m)) ** 2)
    print(f"  Q值（真實回覆）: {Q:.6f}  (m={m:.0f}, labeled_nodes={len(labeled)})")
    if   Q >= 0.3: print("  → 明顯社群結構（同溫層效應）")
    elif Q >= 0.1: print("  → 較弱社群結構")
    elif Q >= 0.0: print("  → 幾乎無社群結構")
    else:          print("  → 對立陣營互動較多（跨立場互嗆）")

    return Q, G


# ─────────────────────────────────────────────────────────
# 網路指標（有向圖）
# ─────────────────────────────────────────────────────────
def calculate_network_metrics(edges, sentiment, legislator_name):
    if not edges:
        return None

    ew = defaultdict(int)
    for u, v in edges:
        ew[(u, v)] += 1

    DG = nx.DiGraph()
    for (u, v), w in ew.items():
        DG.add_edge(u, v, weight=w)

    print(f"  有向圖：{DG.number_of_nodes():,} 節點，{DG.number_of_edges():,} 邊")

    try: pr = nx.pagerank(DG, weight='weight')
    except: pr = {}

    try: bc = nx.betweenness_centrality(DG, weight='weight', normalized=True)
    except: bc = {}

    try: ec_out = nx.eigenvector_centrality(DG, max_iter=1000, weight='weight')
    except: ec_out = {}

    try: ec_in = nx.eigenvector_centrality(DG.reverse(), max_iter=1000, weight='weight')
    except: ec_in = {}

    rows = []
    for node in DG.nodes():
        in_w  = sum(d.get('weight', 1) for _, _, d in DG.in_edges(node, data=True))
        out_w = sum(d.get('weight', 1) for _, _, d in DG.out_edges(node, data=True))
        rows.append({
            '節點':               node,
            '情感標籤':           sentiment.get(node, ''),
            'in_degree':          DG.in_degree(node),
            'out_degree':         DG.out_degree(node),
            'in_degree_weighted': in_w,
            'out_degree_weighted':out_w,
            'pagerank':           round(pr.get(node, 0.0), 8),
            'betweenness':        round(bc.get(node, 0.0), 8),
            'eigenvector_out':    round(ec_out.get(node, 0.0), 8),
            'eigenvector_in':     round(ec_in.get(node, 0.0), 8),
            '立委':               legislator_name,
        })

    df = pd.DataFrame(rows).sort_values('out_degree_weighted', ascending=False)
    return df


# ─────────────────────────────────────────────────────────
# 主程式
# ─────────────────────────────────────────────────────────
def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--legislators', nargs='+', default=None)
    args = parser.parse_args()

    try:
        client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
        client.server_info()
        coll = client[DB_NAME][COLL_NAME]
        print(f"[MongoDB] 已連接 {DB_NAME}.{COLL_NAME}")
    except Exception as e:
        print(f"[ERROR] MongoDB 連接失敗: {e}")
        return

    if args.legislators:
        names = args.legislators
    else:
        # 自動抓所有有 YT 資料的立委
        names = coll.distinct('target', {'target_type': 'legislator', 'platform': 'youtube'})
        print(f"自動發現 {len(names)} 位立委")

    print(f"將處理 {len(names)} 位立委")
    print("=" * 70)

    q_results      = []
    all_net_frames = []
    summary_rows   = []

    for name in names:
        print(f"\n{'='*60}")
        print(f"立委: {name}")
        print(f"{'='*60}")

        # 情感標籤：Gemini 優先 + LEG.LEG YouTube 補充
        sentiment = load_sentiment_merged(coll, name)
        # 回覆邊：LEG.LEG YouTube
        edges = load_reply_edges(coll, name)
        pos_n = sum(1 for v in sentiment.values() if v == 'POSITIVE')
        neg_n = sum(1 for v in sentiment.values() if v == 'NEGATIVE')
        print(f"  Gemini 標籤: {len(sentiment):,}  POSITIVE={pos_n}  NEGATIVE={neg_n}")
        print(f"  LEG 回覆邊: {len(edges):,}")

        # Q 值
        Q, G_und = calculate_q(edges, sentiment)

        if Q is not None:
            n = pos_n + neg_n
            q_results.append({
                '立委':           name,
                'Q值（回覆網路）': round(Q, 6),
                '回覆邊數':       len(edges),
                '有標籤用戶數':   n,
                'POSITIVE用戶數': pos_n,
                'NEGATIVE用戶數': neg_n,
                'POSITIVE佔比':   f'{pos_n/n*100:.1f}%' if n else '0%',
                'NEGATIVE佔比':   f'{neg_n/n*100:.1f}%' if n else '0%',
            })

        # 網路指標
        if edges:
            net_df = calculate_network_metrics(edges, sentiment, name)
            if net_df is not None:
                all_net_frames.append(net_df)
                out_xlsx = OUTPUT_DIR / f"{name}_network_metrics.xlsx"
                net_df.to_excel(out_xlsx, index=False)
                print(f"  [SAVE] {out_xlsx.name}")

                # 匯總
                summary_rows.append({
                    '立委':   name,
                    '用戶數': len(sentiment),
                    '回覆邊數': len(edges),
                    'POSITIVE': pos_n,
                    'NEGATIVE': neg_n,
                    'Q值':    round(Q, 6) if Q is not None else None,
                })

    # 儲存 Q 值 CSV
    if q_results:
        q_df = pd.DataFrame(q_results).sort_values('Q值（回覆網路）', ascending=False)
        out_csv = OUTPUT_DIR / 'yt_q_real.csv'
        q_df.to_csv(out_csv, index=False, encoding='utf-8-sig')
        print(f"\n[SAVE] Q值: {out_csv}")
        print("\n" + "=" * 70)
        print("Q 值結果（真實回覆網路）")
        print("=" * 70)
        print(q_df.to_string(index=False))
        print(f"\n平均 Q 值: {q_df['Q值（回覆網路）'].mean():.6f}")

    # 儲存網路匯總 Excel
    if all_net_frames:
        out_summary = OUTPUT_DIR / 'yt_network_summary_real.xlsx'
        with pd.ExcelWriter(str(out_summary), engine='openpyxl') as writer:
            pd.DataFrame(summary_rows).to_excel(writer, sheet_name='總覽', index=False)
            for df_leg in all_net_frames:
                leg = df_leg['立委'].iloc[0]
                df_leg.to_excel(writer, sheet_name=leg[:31], index=False)
        print(f"[SAVE] 網路匯總: {out_summary}")

    client.close()
    print("\n[ALL DONE]")


if __name__ == '__main__':
    main()
