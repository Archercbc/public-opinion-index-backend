"""
PTT Q 值 / EC 值輸入資料建立（v2：真實回覆邊）

原始爬蟲：backend/backups/data/ptt/legislator/{立委}.json
  從 comment_tag 推算回覆關係：
  → ：回覆上一則留言（comment_author → prev_comment_author）
  推/噓：留言給立委（comment_author → 立委，Q 值計算時排除）

情感標籤：backend/labeled/ptt/{立委}.json（貼文層 + 留言情感巢狀，與模組化流程一致）

產出：
  ptt_user_ana_v2/{立委}_ptt資料_含情感標籤.csv  → Q 值計算用
  ../outputs/edge_lists/ptt_edge_list_v2.csv      → EC 計算用
"""

import sys, io, json, re, time, gc
from pathlib import Path
from collections import Counter, defaultdict
from itertools import combinations

import pandas as pd

if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

PTT_DIR      = Path(__file__).resolve().parent
BASE_DIR     = PTT_DIR.parent
BACKEND_DIR  = PTT_DIR.parent.parent
RAW_DIR      = BACKEND_DIR / "backups" / "data" / "ptt" / "legislator"
MERGE_DIR    = BACKEND_DIR / "labeled" / "ptt"
OUT_ANA_DIR  = PTT_DIR / "ptt_user_ana_v2"
OUT_EDGE_DIR = BASE_DIR / "outputs" / "edge_lists"


def _normalize_ptt_id(author: str) -> str:
    if not author or not isinstance(author, str):
        return ""
    s = author.strip()
    m = re.match(r"^([^\s\(]+)", s)
    return m.group(1).lower() if m else s.lower()


def load_sentiment(legislator_name):
    """讀取標註情感，回傳 {用戶(小寫 id): 'POSITIVE'|'NEGATIVE'}；支援扁平列舉或貼文巢狀 留言情感。"""
    path = MERGE_DIR / f"{legislator_name}.json"
    if not path.exists():
        return {}
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    if not isinstance(data, list):
        data = [data] if data else []

    raw_labels = defaultdict(list)

    def add_label(uid: str, lab):
        lab = (lab or "").strip().upper()
        if uid and lab in ("POSITIVE", "NEGATIVE"):
            raw_labels[uid].append(lab)

    for r in data:
        if not isinstance(r, dict):
            continue
        nested = r.get("留言情感")
        if isinstance(nested, list):
            pa = _normalize_ptt_id(str(r.get("post_author") or r.get("用戶") or ""))
            add_label(pa, r.get("情感標籤"))
            for c in nested:
                if not isinstance(c, dict):
                    continue
                u = (c.get("使用者") or "").strip().lower()
                add_label(u, c.get("情感標籤"))
        else:
            u = (r.get("使用者") or "").strip().lower()
            add_label(u, r.get("情感標籤"))

    def aggregate(labels):
        c = Counter(x for x in labels if x in ("POSITIVE", "NEGATIVE"))
        if not c:
            return None
        tops = c.most_common()
        if len(tops) >= 2 and tops[0][1] == tops[1][1]:
            return "NEGATIVE"
        return tops[0][0]

    out = {}
    for uid, labs in raw_labels.items():
        agg = aggregate(labs)
        if agg:
            out[uid] = agg
    return out


def build_edges(legislator_name, user_sentiment):
    """
    從原始 PTT 資料建立邊：
    1. → 回覆邊：當前用戶 → 前一則有標籤的用戶（直接互動）
    2. 同貼文共現邊：同一 post_id 下所有有標籤的用戶兩兩相連（正負都連）
    3. 推/噓 → 立委邊（EC 計算用，Q 值排除）
    """
    raw_path = RAW_DIR / f"{legislator_name}.json"
    if not raw_path.exists():
        print(f"  [WARN] 找不到原始資料 {raw_path.name}")
        return [], []

    with open(raw_path, 'r', encoding='utf-8') as f:
        records = json.load(f)

    # 按 post_id 分組，依時間戳排序
    posts = defaultdict(list)
    for idx, r in enumerate(records):
        posts[r['post_id']].append((idx, r))

    rows_ana  = []
    edge_rows = []
    reply_edge_count = 0
    co_edge_count    = 0
    leg_edge_count   = 0

    for post_id, indexed_comments in posts.items():
        sorted_comments = [r for _, r in sorted(
            indexed_comments,
            key=lambda x: (x[1].get('comment_timestamp') or 0, x[0])
        )]

        # 收集本貼文所有有標籤的用戶（去重，保留順序）
        post_users = []
        seen = set()
        for comment in sorted_comments:
            author = comment.get('comment_author', '').strip().lower()
            if author and author in user_sentiment and author not in seen:
                post_users.append(author)
                seen.add(author)

        # ── 1. → 回覆邊 ───────────────────────────────────
        for i, comment in enumerate(sorted_comments):
            author = comment.get('comment_author', '').strip().lower()
            tag    = comment.get('comment_tag', '').strip()
            sent   = user_sentiment.get(author)
            if not author or not sent:
                continue

            if tag == '→':
                prev_author = None
                for j in range(i - 1, -1, -1):
                    pa = sorted_comments[j].get('comment_author', '').strip().lower()
                    if pa and pa != author and user_sentiment.get(pa):
                        prev_author = pa
                        break

                if prev_author:
                    rows_ana.append({'情感標籤': sent, '留言對象類型': '用戶',
                                     '用戶(主發言者)': author, '留言給誰': prev_author, '互動次數': 1})
                    edge_rows.append({'source_user': author, 'target_user': prev_author,
                                      'weight': 1, 'sentiment': sent, 'legislator': legislator_name})
                    reply_edge_count += 1
                else:
                    # 找不到前則，退化為立委邊
                    rows_ana.append({'情感標籤': sent, '留言對象類型': '立委',
                                     '用戶(主發言者)': author, '留言給誰': legislator_name, '互動次數': 1})
                    edge_rows.append({'source_user': author, 'target_user': legislator_name,
                                      'weight': 1, 'sentiment': sent, 'legislator': legislator_name})
                    leg_edge_count += 1
            else:
                # 推 / 噓 → 立委邊
                rows_ana.append({'情感標籤': sent, '留言對象類型': '立委',
                                 '用戶(主發言者)': author, '留言給誰': legislator_name, '互動次數': 1})
                edge_rows.append({'source_user': author, 'target_user': legislator_name,
                                  'weight': 1, 'sentiment': sent, 'legislator': legislator_name})
                leg_edge_count += 1

        # ── 2. 同貼文共現邊（正負都連，跳過超大貼文）────────
        if 2 <= len(post_users) <= 500:
            for ua, ub in combinations(post_users, 2):
                sa = user_sentiment[ua]
                rows_ana.append({'情感標籤': sa, '留言對象類型': '用戶',
                                 '用戶(主發言者)': ua, '留言給誰': ub, '互動次數': 1})
                edge_rows.append({'source_user': ua, 'target_user': ub,
                                  'weight': 1, 'sentiment': sa, 'legislator': legislator_name})
                co_edge_count += 1

    print(f"  → 回覆邊: {reply_edge_count:,}  共現邊(正負): {co_edge_count:,}  →立委邊: {leg_edge_count:,}")
    return rows_ana, edge_rows


def main():
    start = time.time()
    print("=== 建立 PTT Q 值 / EC 值輸入資料（v2 真實回覆邊）===")
    OUT_ANA_DIR.mkdir(parents=True, exist_ok=True)
    OUT_EDGE_DIR.mkdir(parents=True, exist_ok=True)

    legislators = sorted(f.stem for f in MERGE_DIR.glob("*.json"))
    if not legislators:
        print("[ERROR] labeled/ptt/ 為空，請確認 backend/labeled/ptt/*.json")
        return

    print(f"找到 {len(legislators)} 位立委")

    all_edge_rows = []
    summary = []

    for name in legislators:
        print(f"\n{'='*50}")
        print(f"處理: {name}")

        user_sentiment = load_sentiment(name)
        pos = sum(1 for v in user_sentiment.values() if v == 'POSITIVE')
        neg = sum(1 for v in user_sentiment.values() if v == 'NEGATIVE')
        print(f"  情感標籤: POSITIVE={pos:,}, NEGATIVE={neg:,}")

        if not user_sentiment:
            print("  [SKIP] 無情感標籤")
            continue

        rows_ana, edge_rows = build_edges(name, user_sentiment)
        if not rows_ana:
            print("  [SKIP] 無有效邊")
            continue

        df_ana  = pd.DataFrame(rows_ana)
        csv_out = OUT_ANA_DIR / f"{name}_ptt資料_含情感標籤.csv"
        df_ana.to_csv(csv_out, index=False, encoding='utf-8-sig')

        pos_e = (df_ana['情感標籤'] == 'POSITIVE').sum()
        neg_e = (df_ana['情感標籤'] == 'NEGATIVE').sum()
        print(f"  CSV: {len(df_ana):,} 筆 → {csv_out.name}")

        all_edge_rows.extend(edge_rows)
        summary.append({'立委': name, 'POSITIVE邊': pos_e, 'NEGATIVE邊': neg_e, '總邊數': pos_e + neg_e})
        del df_ana, rows_ana
        gc.collect()

    print(f"\n{'='*50}")
    df_edge   = pd.DataFrame(all_edge_rows)
    edge_path = OUT_EDGE_DIR / "ptt_edge_list_v2.csv"
    df_edge.to_csv(edge_path, index=False, encoding='utf-8-sig')
    print(f"Edge list: {len(df_edge):,} 筆 → {edge_path}")

    print(f"\n{'='*50}")
    print(pd.DataFrame(summary).to_string(index=False))
    print(f"\n完成！耗時 {time.time()-start:.1f} 秒")


if __name__ == '__main__':
    main()