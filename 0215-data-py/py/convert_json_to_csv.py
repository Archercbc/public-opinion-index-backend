# -*- coding: utf-8 -*-
"""
合併 fbb gemunu aba/data/ 下所有資料並轉換為各分析腳本所需的 CSV 格式

資料來源：
- fbb gemunu aba/data/legislators_json/*.json（逐筆留言格式，33 位立委）
- fbb gemunu aba/data/徐巧芯.json、鄭正鈐.json（彙整格式，補充不在 legislators_json 裡的使用者）

產出：
1. fb_user_ana/{立委}_fb資料_含情感標籤.csv  (Q 值計算用)
2. data/{立委}.csv                           (抱團分析用)
3. ../outputs/edge_lists/facebook_edge_list.csv (網路指標用，合併所有立委)
"""

import json
import pandas as pd
from pathlib import Path
from collections import defaultdict
import gc
import sys
import time
import io

# 修正 Windows 控制台編碼
if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

BASE_DIR = Path(__file__).resolve().parent.parent.parent
LEGISLATORS_JSON_DIR = BASE_DIR / "fbb gemunu aba" / "data" / "legislators_json"
AGGREGATED_DIR = BASE_DIR / "fbb gemunu aba" / "data"

# 需要合併彙整格式的立委
AGGREGATED_FILES = ["徐巧芯", "鄭正鈐", "王鴻薇"]

# 只處理這兩位立委（None 表示處理全部）
TARGET_LEGISLATORS = ["徐巧芯", "王鴻薇"]


def process_per_comment_data(records, legislator_name):
    """
    處理逐筆留言格式的資料，產出 CSV A 和 CSV B 的列。
    包含「同篇貼文留言」的 user→user 共現邊。
    回傳 (rows_a, rows_b, edge_rows, user_set)
    """
    rows_a = []
    rows_b = []
    edge_rows = []
    user_set = set()

    # 收集每位使用者的主要情感標籤（多數決）
    user_sentiment_counts = defaultdict(lambda: {"POSITIVE": 0, "NEGATIVE": 0})
    # 收集每篇貼文的留言使用者（用於建立共現邊）
    post_users = defaultdict(set)

    for r in records:
        user = r.get("用戶", "")
        sentiment = r.get("情感標籤", "")
        parent = r.get("上文用戶")
        parent_str = str(parent).strip() if parent and str(parent).strip() and str(parent).strip() != "None" else ""
        title = r.get("標題", "")

        user_set.add(user)

        # 統計使用者情感
        if sentiment in ("POSITIVE", "NEGATIVE"):
            user_sentiment_counts[user][sentiment] += 1

        # 記錄每篇貼文的使用者
        if title and sentiment in ("POSITIVE", "NEGATIVE"):
            post_users[title].add(user)

        # CSV B: 抱團分析用（全部記錄）
        rows_b.append({
            "用戶": user,
            "上文用戶": parent_str,
            "情感標籤": sentiment,
            "標題": title,
            "日期": r.get("日期", ""),
            "按讚數": r.get("按讚數", 0),
        })

        # CSV A: 直接互動邊（回覆關係 + 用戶→立委）
        if sentiment not in ("POSITIVE", "NEGATIVE"):
            continue

        target_type = "用戶" if parent_str else "立委"
        target_user = parent_str if parent_str else legislator_name

        rows_a.append({
            "情感標籤": sentiment,
            "留言對象類型": target_type,
            "用戶(主發言者)": user,
            "留言給誰": target_user,
            "互動次數": 1,
        })

        edge_rows.append({
            "source_user": user,
            "target_user": target_user,
            "weight": 1,
            "sentiment": sentiment,
            "legislator": legislator_name,
        })

    # 決定每位使用者的主要情感
    user_sentiment = {}
    for user, counts in user_sentiment_counts.items():
        if counts["POSITIVE"] >= counts["NEGATIVE"]:
            user_sentiment[user] = "POSITIVE"
        else:
            user_sentiment[user] = "NEGATIVE"

    # 建立「同篇貼文留言」的 user→user 共現邊
    # 用 dict 累積每對使用者的共現次數
    co_comment_edges = defaultdict(int)
    n_posts = len(post_users)
    print(f"  建立共現邊: {n_posts} 篇貼文...")

    for title, users in post_users.items():
        users_list = sorted(users)  # 排序以確保 (A,B) 和 (B,A) 不重複
        n = len(users_list)
        if n < 2 or n > 500:
            # 跳過只有 1 人的貼文，以及超大貼文（避免組合爆炸）
            if n > 500:
                print(f"    跳過超大貼文 ({n} 使用者)")
            continue
        for i in range(n):
            for j in range(i + 1, n):
                user_a, user_b = users_list[i], users_list[j]
                sent_a = user_sentiment.get(user_a, "")
                sent_b = user_sentiment.get(user_b, "")
                if sent_a == sent_b and sent_a:  # 只連結同情感的使用者
                    pair = (user_a, user_b)
                    co_comment_edges[pair] += 1

    print(f"  共現邊（使用者對）: {len(co_comment_edges):,} 對")

    # 將共現邊加入 CSV A
    co_comment_count = 0
    for (user_a, user_b), weight in co_comment_edges.items():
        sent_a = user_sentiment.get(user_a, "POSITIVE")
        # 使用 user_a 的情感作為這條邊的情感標籤
        rows_a.append({
            "情感標籤": sent_a,
            "留言對象類型": "用戶",
            "用戶(主發言者)": user_a,
            "留言給誰": user_b,
            "互動次數": weight,
        })
        co_comment_count += 1

    print(f"  新增共現邊到 CSV A: {co_comment_count:,} 條")

    return rows_a, rows_b, edge_rows, user_set


def merge_aggregated_data(agg_records, legislator_name, existing_users):
    """
    處理彙整格式資料，只加入 existing_users 中不存在的使用者。
    回傳 (extra_rows_a, extra_rows_b, extra_edge_rows, new_user_count)
    """
    extra_rows_a = []
    extra_rows_b = []
    extra_edge_rows = []
    new_count = 0

    for r in agg_records:
        user = r.get("使用者", "")
        if user in existing_users:
            continue

        new_count += 1
        sentiment = r.get("情感標籤", "")
        n_comments = max(1, r.get("總留言數", 1))

        # CSV B: 展開為 n_comments 列
        for _ in range(n_comments):
            extra_rows_b.append({
                "用戶": user,
                "上文用戶": "",
                "情感標籤": sentiment,
                "標題": "",
                "日期": r.get("日期", ""),
                "按讚數": r.get("總按讚數", 0),
            })

        if sentiment not in ("POSITIVE", "NEGATIVE"):
            continue

        # CSV A
        extra_rows_a.append({
            "情感標籤": sentiment,
            "留言對象類型": "立委",
            "用戶(主發言者)": user,
            "留言給誰": legislator_name,
            "互動次數": n_comments,
        })

        # Edge list
        extra_edge_rows.append({
            "source_user": user,
            "target_user": legislator_name,
            "weight": n_comments,
            "sentiment": sentiment,
            "legislator": legislator_name,
        })

    return extra_rows_a, extra_rows_b, extra_edge_rows, new_count


def main():
    start = time.time()
    print("=== JSON → CSV 合併轉換工具 ===")
    print(f"逐筆留言來源: {LEGISLATORS_JSON_DIR}")
    print(f"彙整資料來源: {AGGREGATED_DIR}")

    # 建立所需目錄
    for d in [
        Path("fb_user_ana"), Path("fb_q_value"), Path("data"),
        Path("..") / "fb4" / "pic" / "霸團",
        Path("..") / "outputs" / "edge_lists",
        Path("..") / "outputs" / "network_metrics",
    ]:
        d.mkdir(parents=True, exist_ok=True)

    # 找出所有立委 JSON 檔（套用目標過濾）
    json_files = sorted(LEGISLATORS_JSON_DIR.glob("*.json"))
    if TARGET_LEGISLATORS:
        json_files = [f for f in json_files if f.stem in TARGET_LEGISLATORS]
        print(f"\n目標立委: {TARGET_LEGISLATORS}")
    print(f"找到 {len(json_files)} 位立委的逐筆留言資料")

    all_edge_rows = []
    summary = []

    for json_file in json_files:
        legislator_name = json_file.stem
        print(f"\n{'='*60}")
        print(f"處理: {legislator_name}")

        # 載入逐筆留言資料
        with open(json_file, "r", encoding="utf-8") as f:
            records = json.load(f)
        print(f"  逐筆留言: {len(records):,} 筆")

        rows_a, rows_b, edge_rows, user_set = process_per_comment_data(records, legislator_name)
        del records
        gc.collect()

        # 檢查是否需要合併彙整資料
        merged_users = 0
        if legislator_name in AGGREGATED_FILES:
            agg_path = AGGREGATED_DIR / f"{legislator_name}.json"
            if agg_path.exists():
                with open(agg_path, "r", encoding="utf-8") as f:
                    agg_records = json.load(f)
                extra_a, extra_b, extra_edge, merged_users = merge_aggregated_data(
                    agg_records, legislator_name, user_set
                )
                rows_a.extend(extra_a)
                rows_b.extend(extra_b)
                edge_rows.extend(extra_edge)
                del agg_records
                gc.collect()
                if merged_users > 0:
                    print(f"  合併彙整資料: +{merged_users} 位新使用者")

        # 寫入 CSV A
        df_a = pd.DataFrame(rows_a)
        csv_a = Path("fb_user_ana") / f"{legislator_name}_fb資料_含情感標籤.csv"
        df_a.to_csv(csv_a, index=False, encoding="utf-8-sig")
        pos_count = (df_a["情感標籤"] == "POSITIVE").sum() if len(df_a) > 0 else 0
        neg_count = (df_a["情感標籤"] == "NEGATIVE").sum() if len(df_a) > 0 else 0
        print(f"  CSV A: {len(df_a):,} 筆 (POS={pos_count:,}, NEG={neg_count:,})")
        del df_a, rows_a

        # 寫入 CSV B
        df_b = pd.DataFrame(rows_b)
        csv_b = Path("data") / f"{legislator_name}.csv"
        df_b.to_csv(csv_b, index=False, encoding="utf-8-sig")
        print(f"  CSV B: {len(df_b):,} 列")
        del df_b, rows_b

        # 收集 edge list
        all_edge_rows.extend(edge_rows)

        summary.append({
            "立委": legislator_name,
            "Q值CSV筆數": pos_count + neg_count,
            "抱團CSV列數": len(edge_rows) + (merged_users if merged_users else 0),
            "POSITIVE": pos_count,
            "NEGATIVE": neg_count,
            "合併使用者": merged_users,
        })

        del edge_rows
        gc.collect()

    # 寫入合併 edge list (CSV C)
    print(f"\n{'='*60}")
    print(f"產出合併 edge list...")
    df_c = pd.DataFrame(all_edge_rows)
    csv_c = Path("..") / "outputs" / "edge_lists" / "facebook_edge_list.csv"
    df_c.to_csv(csv_c, index=False, encoding="utf-8-sig")
    print(f"  [OK] {csv_c} ({len(df_c):,} 筆)")
    del df_c, all_edge_rows
    gc.collect()

    # 摘要
    print(f"\n{'='*60}")
    print("轉換摘要")
    print(f"{'='*60}")
    df_summary = pd.DataFrame(summary)
    print(df_summary.to_string(index=False))

    elapsed = time.time() - start
    print(f"\n=== 轉換完成！處理 {len(json_files)} 位立委，耗時 {elapsed:.1f} 秒 ===")


if __name__ == "__main__":
    main()
