#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PTT [新聞] / [爆掛] 貼文統計

依立委分別統計：
- 每位立委有多少篇不重複貼文（以 post_id 去重）
- 其中 [新聞] 貼文有幾篇（去重）
- [爆掛] 貼文有幾篇（去重）
- 新聞比例、爆掛比例

使用方式（於 venv 中執行）：
  cd backend && python -m analytics.scripts.ptt_news_gossip_stats
  python -m analytics.scripts.ptt_news_gossip_stats --output outputs/ptt_news_gossip_stats.xlsx
"""

import argparse
import json
from pathlib import Path

try:
    import pandas as pd
    PANDAS_AVAILABLE = True
except ImportError:
    PANDAS_AVAILABLE = False

_current = Path(__file__).resolve()
_backend = _current.parent.parent.parent
PTT_DIR = _backend / "backups" / "data" / "ptt" / "legislator"


def analyze_legislator_file(file_path: Path, legislator: str) -> dict:
    """
    分析單一立委的 PTT 資料，回傳統計。
    以 post_id 去重，每篇貼文只算一次。
    """
    data = json.loads(file_path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        data = [data] if data else []

    unique_posts = {}
    for r in data:
        if not isinstance(r, dict):
            continue
        pid = r.get("post_id", "").strip()
        title = (r.get("post_title") or "").strip()
        if not pid:
            continue
        unique_posts[pid] = title

    total = len(unique_posts)
    news_count = sum(1 for t in unique_posts.values() if "[新聞]" in t)
    gossip_count = sum(1 for t in unique_posts.values() if "[爆卦]" in t)

    news_ratio = news_count / total if total > 0 else 0.0
    gossip_ratio = gossip_count / total if total > 0 else 0.0

    return {
        "立委": legislator,
        "不重複貼文數": total,
        "新聞貼文數": news_count,
        "爆掛貼文數": gossip_count,
        "新聞比例": round(news_ratio, 4),
        "爆掛比例": round(gossip_ratio, 4),
    }


def main() -> None:
    import sys
    import io
    if sys.platform == "win32":
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="PTT [新聞]/[爆卦] 貼文統計")
    parser.add_argument("--output", default="outputs/ptt_news_gossip_stats.xlsx")
    parser.add_argument("--targets", nargs="+", default=None, help="指定立委（依檔名）")
    args = parser.parse_args()

    if not PTT_DIR.exists():
        print(f"PTT 目錄不存在: {PTT_DIR}")
        return

    files = sorted(PTT_DIR.glob("*.json"))
    if args.targets:
        files = [f for f in files if f.stem in args.targets]

    rows = []
    for f in files:
        leg = f.stem
        try:
            row = analyze_legislator_file(f, leg)
            rows.append(row)
            print(f"  {leg}: 總貼文 {row['不重複貼文數']} 篇, [新聞] {row['新聞貼文數']} ({row['新聞比例']*100:.1f}%), [爆掛] {row['爆掛貼文數']} ({row['爆掛比例']*100:.1f}%)")
        except Exception as e:
            print(f"  {leg}: 讀取失敗 - {e}")

    if not rows:
        print("無資料")
        return

    df = pd.DataFrame(rows)
    df = df.sort_values("不重複貼文數", ascending=False).reset_index(drop=True)

    out_path = Path(args.output)
    if not out_path.is_absolute():
        out_path = _backend / "analytics" / out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)

    df.to_excel(out_path, index=False, engine="openpyxl")
    print(f"\n結果已輸出: {out_path}")
    print(f"共統計 {len(rows)} 位立委")


if __name__ == "__main__":
    import sys
    if str(_backend) not in sys.path:
        sys.path.insert(0, str(_backend))
    main()
