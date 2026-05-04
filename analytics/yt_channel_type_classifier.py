#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
YouTube 頻道分類（關鍵字規則，與 yt_channel_name_stats 全庫排行對齊）。

讀取 analytics/outputs/yt_channel_name_stats.json，輸出每個頻道的 channel_type：
  news_media | political_talk | recall_related | legislator_party | other

優先序：新聞媒體 > 政論/評論 > 罷免相關 > 立委/政黨自有 > 其他（與你提供的 bash/python 區塊一致）

用法（自 backend 目錄）：
  python -m analytics.yt_channel_type_classifier
  python -m analytics.yt_channel_type_classifier --print
  python -m analytics.yt_channel_type_classifier -i outputs/xxx.json -o outputs/yt_channel_type_map.json
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any

_BACKEND_ROOT = Path(__file__).resolve().parent.parent
_DEFAULT_STATS = _BACKEND_ROOT / "analytics" / "outputs" / "yt_channel_name_stats.json"
_DEFAULT_OUT = _BACKEND_ROOT / "analytics" / "outputs" / "yt_channel_type_map.json"

# 新聞媒體機構關鍵字（任一子字串命中即視為新聞類）
NEWS_KW = [
    "新聞", "NEWS", "News", "SETN", "TVBS", "ETtoday", "公視", "華視", "民視", "三立",
    "中天", "東森", "鏡新", "壹電視", "年代", "中視", "台視", "NOWnews", "中嘉", "寰宇",
    "中廣", "自由時報", "聯合報", "中時", "Rti", "中央社", "緯來", "非凡", "大愛", "客家新聞",
    "公共", "CNEWS", "NOWNEWS", "TTV", "CH51", "CH52", "CH50", "udn", "CTWANT", "風傳媒",
    "TaiwanPlus", "Newtalk", "上報", "報導者", "原視",
]

POLITICAL_TALK = [
    "94要客訴", "大新聞大爆卦", "新聞大白話", "少康戰情室", "T觀點", "品觀點",
    "新聞面對面", "頭條開講", "頭家來開講", "新聞硬邦邦", "關鍵時刻", "政論",
    "國民大會", "94看新聞", "57爆新聞", "庶民大頭家", "新庶民大頭家", "立法院演哪齣",
    "不演了", "新聞幕後", "突發琪想", "台派", "新台派", "政治奇幻", "議政", "國會",
]

LEGISLATOR_OWN = [
    "徐欣瑩", "葉元之", "廖偉翔", "徐巧芯", "呂玉玲", "牛煦庭", "洪孟楷",
    "李彥秀", "魯明哲", "貼紙哥黃建豪", "黃建賓", "羅廷瑋", "賴士葆", "鄭正鈐",
    "陳超明heng", "林思銘", "江啟臣", "國民黨立法院黨團", "國民黨青年部", "中國國民黨KMT",
]

RECALL_RELATED = [
    "罷免", "拔釘", "除魯", "罷洪", "港湖罷秀", "破蛋", "壢拔", "齊心斷", "雲林拔釘",
    "recall",
]


def classify_channel_name(name: str) -> str:
    """
    傳回五類之一的英文代碼，供回歸與對照表使用。
    """
    n = name or ""

    def _hit(keys: list[str]) -> bool:
        return any(k in n for k in keys)

    if _hit(NEWS_KW):
        return "news_media"
    if _hit(POLITICAL_TALK):
        return "political_talk"
    if _hit(RECALL_RELATED):
        return "recall_related"
    if _hit(LEGISLATOR_OWN):
        return "legislator_party"
    return "other"


def load_ranking(stats_path: Path) -> list[dict[str, Any]]:
    raw = json.loads(stats_path.read_text(encoding="utf-8"))
    ranking = raw.get("全庫頻道排行")
    if not isinstance(ranking, list):
        raise ValueError("輸入 JSON 缺少鍵「全庫頻道排行」或格式不是陣列")
    return ranking


def build_classification(
    ranking: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """每筚頻道一列 + 類別別影片數彙總。"""
    rows: list[dict[str, Any]] = []
    by_type: defaultdict[str, int] = defaultdict(int)
    videos_by_type: defaultdict[str, int] = defaultdict(int)

    for item in ranking:
        if not isinstance(item, dict):
            continue
        ch_name = str(item.get("頻道名稱") or "")
        cnt = int(item.get("影片數") or 0)
        ctype = classify_channel_name(ch_name)
        rows.append(
            {
                "channel_name": ch_name,
                "video_count": cnt,
                "channel_type": ctype,
            }
        )
        by_type[ctype] += 1
        videos_by_type[ctype] += cnt

    summary = {
        "channel_counts_by_type": dict(by_type),
        "video_counts_by_type": dict(videos_by_type),
        "total_channels": len(rows),
        "total_videos": sum(videos_by_type.values()),
    }
    return rows, summary


def print_human_report(rows: list[dict[str, Any]], summary: dict[str, Any]) -> None:
    """仿 bash 區塊：依類別印出排序清單與影片數占比。"""
    labels = [
        ("news_media", "新聞媒體頻道"),
        ("political_talk", "政論/評論節目頻道"),
        ("legislator_party", "立委/政黨自有頻道"),
        ("recall_related", "罷免相關頻道"),
        ("other", "其他頻道"),
    ]
    total_v = summary.get("total_videos") or 0

    for key, zh in labels:
        subset = [(r["channel_name"], r["video_count"]) for r in rows if r["channel_type"] == key]
        subset.sort(key=lambda x: -x[1])
        print(f"=== {zh}（{len(subset)} 個）===")
        for name, cnt in subset:
            print(f"  {cnt:>6} 影片  {name}")
        print()

    print(f"=== 影片數統計（共 {total_v:,} 部）===")
    for key, zh in labels:
        vc = summary["video_counts_by_type"].get(key, 0)
        pct = 100.0 * vc / total_v if total_v else 0.0
        label_pad = zh.ljust(10, " ")
        print(f"  {label_pad}: {vc:>7,} 部  ({pct:.1f}%)")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="以關鍵字標記 YT 頻道類型並輸出 JSON")
    p.add_argument("--input", "-i", type=Path, default=_DEFAULT_STATS, help="yt_channel_name_stats.json 路徑")
    p.add_argument("--output", "-o", type=Path, default=_DEFAULT_OUT, help="輸出 yt_channel_type_map.json")
    p.add_argument("--print", "-p", dest="do_print", action="store_true", help="印在終端（仿 bash）")
    return p.parse_args()


def main() -> None:
    args = parse_args()
    ranking = load_ranking(args.input)
    rows, summary = build_classification(ranking)

    out_obj = {
        "source_stats": str(args.input.resolve()),
        "channel_type_labels": {
            "news_media": "新聞媒體",
            "political_talk": "政論/評論",
            "recall_related": "罷免相關",
            "legislator_party": "立委/政黨自有",
            "other": "其他",
        },
        "priority_rule": "news_media > political_talk > recall_related > legislator_party > other",
        "channels": rows,
        "summary": summary,
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(out_obj, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {args.output} ({len(rows)} channels)", flush=True)

    if args.do_print:
        print_human_report(rows, summary)


if __name__ == "__main__":
    main()
