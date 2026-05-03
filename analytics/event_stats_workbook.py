#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Event_Stats.xlsx — event-month PTT/YT comparison workbook.

Design:
  - Keep month-level granularity: legislator × month (no duplicated metrics by event rows)
  - Compare the same event month across PTT and YouTube
  - Output one main sheet: EventComparison

Usage (from backend/):
  python -m analytics.event_stats_workbook --legislators 丁學忠 --since 2025-01 --until 2025-08
  python -m analytics.event_stats_workbook --output analytics/outputs/Event_Stats.xlsx
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import pandas as pd

_BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(_BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(_BACKEND_ROOT))

from analytics.legislator_platform_monthly_charts import (  # noqa: E402
    DEFAULT_EVENTS_XLSX,
    LABELED_ROOT,
    assign_event_ids,
    extract_ptt_iso_date_from_content,
    iter_months_range,
    last_day_of_month,
    list_legislators_from_labeled,
    load_events_from_xlsx,
    parse_year_month,
    yt_relative_to_date,
)
from analytics.legislator_platform_monthly_charts import (  # noqa: E402
    _ptt_backup_date_index,
)

_YT_VIDEO_RE = re.compile(
    r"(?:youtube\.com/watch\?v=|youtu\.be/)([a-zA-Z0-9_-]{11})",
    re.I,
)
_AB_CHANNEL_RE = re.compile(r"ab_channel=([^&\s#]+)", re.I)


LEGISLATOR_CITY: dict[str, str] = {
    "王鴻薇": "台北市第三選區（中山/北松山）",
    "徐巧芯": "台北市第七選區（士林/天母）",
    "羅智強": "台北市第八選區（北投/關渡）",
    "賴士葆": "台北市第六選區（文山/南松山）",
    "李彥秀": "台北市第五選區（大安/文山）",
    "費鴻泰": "台北市第一選區（中正/萬華）",
    "羅明才": "新北市第一選區（板橋）",
    "林德福": "新北市第三選區（中和）",
    "葉元之": "新北市第七選區（蘆洲/五股）",
    "張智倫": "新北市第十二選區（汐止/平溪）",
    "廖先翔": "新北市第十三選區（瑞芳/貢寮）",
    "洪孟楷": "新北市第二選區（三重）",
    "牛煦庭": "桃園市第一選區（龜山/林口）",
    "萬美玲": "桃園市第二選區（桃園區）",
    "魯明哲": "桃園市第三選區（大溪/復興）",
    "涂權吉": "桃園市第四選區（中壢）",
    "邱若華": "桃園市第六選區（平鎮/龍潭）",
    "邱鎮軍": "桃園市第七選區（八德/大園）",
    "羅廷瑋": "桃園市第八選區（蘆竹/觀音）",
    "楊瓊瓔": "台中市第三選區（豐原）",
    "黃健豪": "台中市第五選區（大里/霧峰）",
    "顏寬恒": "台中市第二選區（沙鹿/龍井/大甲）",
    "鄭正鈐": "新竹縣第二選區（竹北/湖口）",
    "徐欣瑩": "苗栗縣第一選區（苗栗市/造橋）",
    "傅崐萁": "花蓮縣選區",
    "馬文君": "南投縣第二選區（埔里/國姓）",
    "莊瑞雄": "台南市第四選區（仁德/歸仁）",
    "黃建賓": "高雄市第八選區（鳳山）",
    "丁學忠": "基隆市第一選區",
    "王世堅": "台北市第二選區（大同/中山）",
}


def _normalize_ptt_news_key(title: str) -> str:
    """Strip bracket tags, collapse space — same headline reposts → one key."""
    t = str(title or "")
    t = re.sub(r"\[[^\]]*\]\s*", "", t)
    t = re.sub(r"\s+", " ", t).strip().lower()
    return t


def _post_title(post: dict[str, Any]) -> str:
    return str(post.get("標題") or post.get("post_title") or "").strip()


def _is_ptt_news_title(title: str) -> bool:
    return "[新聞]" in str(title)


@dataclass
class MonthPTTBucket:
    comments: float = 0.0
    support: float = 0.0
    oppose: float = 0.0
    users: set[str] = field(default_factory=set)
    threads: set[str] = field(default_factory=set)
    news_threads: set[str] = field(default_factory=set)
    news_keys: set[str] = field(default_factory=set)


@dataclass
class MonthYTBucket:
    comments: float = 0.0
    support: float = 0.0
    oppose: float = 0.0
    users: set[str] = field(default_factory=set)
    videos: set[str] = field(default_factory=set)
    news_comments: float = 0.0
    news_videos: set[str] = field(default_factory=set)


def _extract_yt_videos_and_channels(text: str) -> tuple[set[str], list[str]]:
    s = text or ""
    vids = set(_YT_VIDEO_RE.findall(s))
    chans: list[str] = []
    for m in _AB_CHANNEL_RE.finditer(s):
        chans.append(unquote(m.group(1).replace("+", " ")).strip())
    return vids, chans


def _yt_row_is_news_channel(vids: set[str], channels: list[str]) -> bool:
    return bool(channels) and any("新聞" in c for c in channels)


def build_ptt_month_buckets(leg: str) -> dict[tuple[int, int], MonthPTTBucket]:
    path = LABELED_ROOT / "ptt" / f"{leg}.json"
    out: dict[tuple[int, int], MonthPTTBucket] = defaultdict(MonthPTTBucket)
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        data = [data] if data else []
    backup_ix = _ptt_backup_date_index(leg)

    for post in data:
        if not isinstance(post, dict):
            continue
        post_id = str(post.get("post_id") or "").strip()
        title = _post_title(post)
        nested = post.get("留言情感")
        if not isinstance(nested, list) or not post_id:
            continue
        for c in nested:
            if not isinstance(c, dict):
                continue
            lab = (c.get("情感標籤") or "").strip().upper()
            if lab not in ("POSITIVE", "NEGATIVE"):
                continue
            ds = extract_ptt_iso_date_from_content(c.get("整合留言內容") or "")
            dt: date | None = None
            if ds:
                try:
                    dt = datetime.strptime(ds, "%Y-%m-%d").date()
                except ValueError:
                    pass
            if dt is None:
                uid = (c.get("使用者") or "").strip().lower()
                dt = backup_ix.get((post_id, uid))
            if dt is None:
                continue
            w = max(1, int(c.get("總留言數") or 1))
            mk = (dt.year, dt.month)
            b = out[mk]
            b.comments += w
            if lab == "POSITIVE":
                b.support += w
            else:
                b.oppose += w
            uid = str(c.get("使用者") or "").strip().lower()
            if uid:
                b.users.add(uid)
            b.threads.add(post_id)
            if _is_ptt_news_title(title):
                b.news_threads.add(post_id)
                b.news_keys.add(_normalize_ptt_news_key(title))
    return dict(out)


def build_yt_month_buckets(leg: str, yt_ref: date) -> dict[tuple[int, int], MonthYTBucket]:
    path = LABELED_ROOT / "yt" / f"{leg}.json"
    out: dict[tuple[int, int], MonthYTBucket] = defaultdict(MonthYTBucket)
    if not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        data = [data] if data else []

    for r in data:
        if not isinstance(r, dict):
            continue
        lab = (r.get("情感標籤") or "").strip().upper()
        if lab not in ("POSITIVE", "NEGATIVE"):
            continue
        raw_date = r.get("日期") or ""
        dt = yt_relative_to_date(str(raw_date), yt_ref)
        if dt is None:
            dt = yt_relative_to_date((r.get("整合留言內容") or "")[:120], yt_ref)
        if dt is None:
            continue
        w = max(1, int(r.get("總留言數") or 1))
        content = str(r.get("整合留言內容") or "")
        vids, chans = _extract_yt_videos_and_channels(content)
        is_news = _yt_row_is_news_channel(vids, chans)

        mk = (dt.year, dt.month)
        b = out[mk]
        b.comments += w
        if lab == "POSITIVE":
            b.support += w
        else:
            b.oppose += w
        uid = str(r.get("使用者") or "").strip().lower()
        if uid:
            b.users.add(uid)
        b.videos.update(vids)
        if is_news:
            b.news_comments += w
            b.news_videos.update(vids)

    return dict(out)


def _fmt_share_line(ptt: float, yt: float) -> str:
    tot = ptt + yt
    if tot <= 0:
        return "PTT: — / YT: — (no weighted comments)"
    pp = 100.0 * ptt / tot
    yp = 100.0 * yt / tot
    return f"PTT: {pp:.0f}% ({int(round(ptt))} comments) / YT: {yp:.0f}% ({int(round(yt))} comments)"


def _impact_summary_en(
    month_s: str,
    ptt_c: float,
    yt_c: float,
    ptt_uq_news: int,
    yt_news_c: float,
) -> str:
    dom = (
        "PTT-dominated discussion"
        if ptt_c > yt_c
        else "YouTube-dominated discussion"
        if yt_c > ptt_c
        else "Balanced PTT and YouTube volume"
    )
    news_bits: list[str] = []
    if ptt_uq_news > 0:
        news_bits.append(f"PTT carried {ptt_uq_news} distinct [新聞] topic(s) in-title threads")
    if yt_news_c > 0:
        news_bits.append("Some YouTube traffic links to channels with 「新聞」 in the channel name")
    news_s = "; ".join(news_bits) if news_bits else "No PTT news-title threads; no YouTube news-channel signal in parsed links"
    return f"In {month_s}, {dom}. {news_s}."


def _safe_ratio(num: float, den: float) -> float | None:
    if den <= 0:
        return None
    return float(num) / float(den)


def _cross_platform_sentiment_label(ptt_ratio: float | None, yt_ratio: float | None) -> str:
    if ptt_ratio is None or yt_ratio is None:
        return "No signal"
    d = ptt_ratio - yt_ratio
    if abs(d) < 0.05:
        return "Aligned"
    return "PTT more hostile" if d > 0 else "YouTube more hostile"


def _split_level(delta: float | None) -> str:
    if delta is None:
        return "無資料"
    if abs(delta) >= 0.15:
        return "立場分裂"
    if abs(delta) >= 0.05:
        return "輕微差異"
    return "立場一致"


def _city_from_legislator(leg: str) -> str:
    entry = LEGISLATOR_CITY.get(leg, "其他/待確認")
    for city in ("台北市", "新北市", "桃園市", "台中市", "新竹縣", "新竹市", "苗栗縣", "花蓮縣", "南投縣", "台南市", "高雄市", "基隆市"):
        if city in entry:
            return city
    return "其他"


def _constituency_from_legislator(leg: str) -> str:
    return LEGISLATOR_CITY.get(leg, "待確認")


def legislator_month_rows(
    leg: str,
    months: list[tuple[int, int]],
    events_xlsx: Path,
    yt_ref: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    raw_ev = load_events_from_xlsx(events_xlsx, leg, months)
    tagged = assign_event_ids(raw_ev) if raw_ev else []
    if not tagged:
        return [], []

    ptt_m = build_ptt_month_buckets(leg)
    yt_m = build_yt_month_buckets(leg, yt_ref)
    month_rows: list[dict[str, Any]] = []
    event_registry: list[dict[str, Any]] = []

    ev_by_month: dict[tuple[int, int], list[tuple[date, str, str, str]]] = defaultdict(list)
    for ev_date, ev_name, kind, eid in tagged:
        mk = (ev_date.year, ev_date.month)
        ev_by_month[mk].append((ev_date, ev_name, kind, eid))
        event_registry.append(
            {
                "legislator": leg,
                "event_id": eid,
                "event_date": ev_date.isoformat(),
                "month": f"{ev_date.year:04d}-{ev_date.month:02d}",
                "kind": kind,
                "event_name": ev_name,
            }
        )

    for mk in sorted(ev_by_month.keys()):
        month_s = f"{mk[0]:04d}-{mk[1]:02d}"
        month_events = sorted(ev_by_month[mk], key=lambda x: (x[0], x[3]))
        personal_events = [x[1] for x in month_events if x[2] == "personal"]
        common_events = [x[1] for x in month_events if x[2] == "common"]
        event_ids = [x[3] for x in month_events]
        pb = ptt_m.get(mk)
        yb = yt_m.get(mk)

        ptt_comments = pb.comments if pb else 0.0
        yt_comments = yb.comments if yb else 0.0
        ptt_users = len(pb.users) if pb else 0
        yt_users = len(yb.users) if yb else 0
        ptt_threads = len(pb.threads) if pb else 0
        ptt_news_threads = len(pb.news_threads) if pb else 0
        ptt_unique_news = len(pb.news_keys) if pb else 0
        yt_vids_count = len(yb.videos) if yb else 0
        yt_news_comments = yb.news_comments if yb else 0.0
        yt_news_videos_ct = len(yb.news_videos) if yb else 0

        platform_total = ptt_comments + yt_comments
        ptt_share_ratio = _safe_ratio(ptt_comments, platform_total)
        yt_share_ratio = _safe_ratio(yt_comments, platform_total)
        ptt_news_ratio = _safe_ratio(ptt_unique_news, ptt_threads)

        ptt_oppose_ratio = _safe_ratio((pb.oppose if pb else 0.0), ptt_comments)
        ptt_positive_ratio = _safe_ratio((pb.support if pb else 0.0), ptt_comments)
        yt_oppose_ratio = _safe_ratio((yb.oppose if yb else 0.0), yt_comments)
        yt_positive_ratio = _safe_ratio((yb.support if yb else 0.0), yt_comments)
        combined_oppose_ratio = _safe_ratio(
            (pb.oppose if pb else 0.0) + (yb.oppose if yb else 0.0),
            platform_total,
        )
        delta = (
            (ptt_oppose_ratio - yt_oppose_ratio)
            if (ptt_oppose_ratio is not None and yt_oppose_ratio is not None)
            else None
        )

        month_rows.append(
            {
                "legislator": leg,
                "month": month_s,
                "event_count": len(month_events),
                "event_ids": " | ".join(event_ids),
                "personal_event_count": len(personal_events),
                "common_event_count": len(common_events),
                "has_personal_event": 1 if personal_events else 0,
                "has_common_event": 1 if common_events else 0,
                "personal_events": " | ".join(personal_events),
                "common_events": " | ".join(common_events),
                "ptt_comments": int(round(ptt_comments)),
                "ptt_users": ptt_users,
                "ptt_support": int(round(pb.support)) if pb else 0,
                "ptt_oppose": int(round(pb.oppose)) if pb else 0,
                "ptt_neutral": "",
                "ptt_threads": ptt_threads,
                "ptt_news_threads": ptt_news_threads,
                "ptt_unique_news": ptt_unique_news,
                "ptt_news_flag": 1 if ptt_unique_news > 0 else 0,
                "yt_comments": int(round(yt_comments)),
                "yt_users": yt_users,
                "yt_support": int(round(yb.support)) if yb else 0,
                "yt_oppose": int(round(yb.oppose)) if yb else 0,
                "yt_neutral": "",
                "yt_videos": yt_vids_count,
                "yt_news_comments": int(round(yt_news_comments)),
                "yt_news_videos": yt_news_videos_ct,
                "yt_news_flag": 1 if yt_news_comments > 0 else 0,
                "ptt_ratio": round(ptt_share_ratio, 6) if ptt_share_ratio is not None else "",
                "yt_ratio": round(yt_share_ratio, 6) if yt_share_ratio is not None else "",
                "ptt_news_ratio": round(ptt_news_ratio, 6) if ptt_news_ratio is not None else "",
                "ptt_positive_ratio": round(ptt_positive_ratio, 6) if ptt_positive_ratio is not None else "",
                "ptt_oppose_ratio": round(ptt_oppose_ratio, 6) if ptt_oppose_ratio is not None else "",
                "yt_positive_ratio": round(yt_positive_ratio, 6) if yt_positive_ratio is not None else "",
                "yt_oppose_ratio": round(yt_oppose_ratio, 6) if yt_oppose_ratio is not None else "",
                "combined_oppose_ratio": round(combined_oppose_ratio, 6) if combined_oppose_ratio is not None else "",
                "ptt_yt_oppose_delta": round(delta, 6) if delta is not None else "",
                "cross_platform_sentiment": _cross_platform_sentiment_label(
                    ptt_oppose_ratio, yt_oppose_ratio
                ),
                "ptt_vs_yt_share_line": _fmt_share_line(ptt_comments, yt_comments),
                "impact_summary": _impact_summary_en(
                    month_s, ptt_comments, yt_comments, ptt_unique_news, yt_news_comments
                ),
            }
        )
    return month_rows, event_registry


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Build Event_Stats.xlsx for thesis tables.")
    p.add_argument("--legislators", nargs="+", default=None)
    p.add_argument("--targets-file", default=None)
    p.add_argument("--since", default="2025-01")
    p.add_argument("--until", default="2025-08")
    p.add_argument("--yt-anchor", default=None)
    p.add_argument("--events-xlsx", default=str(DEFAULT_EVENTS_XLSX))
    p.add_argument(
        "--output",
        default=str(_BACKEND_ROOT / "analytics" / "outputs" / "Event_Stats.xlsx"),
    )
    return p.parse_args()


def main() -> None:
    args = parse_args()
    ym0 = parse_year_month(args.since)
    ym1 = parse_year_month(args.until)
    months = iter_months_range(ym0, ym1)
    yt_ref = (
        datetime.strptime(args.yt_anchor, "%Y-%m-%d").date()
        if args.yt_anchor
        else last_day_of_month(months[-1][0], months[-1][1])
    )
    events_xlsx = Path(args.events_xlsx)

    if args.targets_file:
        legs = Path(args.targets_file).read_text(encoding="utf-8").splitlines()
        legs = [x.strip() for x in legs if x.strip() and not x.strip().startswith("#")]
    elif args.legislators:
        legs = args.legislators
    else:
        legs = list_legislators_from_labeled()

    month_level_rows: list[dict[str, Any]] = []
    for leg in legs:
        ptt_path = LABELED_ROOT / "ptt" / f"{leg}.json"
        yt_path = LABELED_ROOT / "yt" / f"{leg}.json"
        if not ptt_path.is_file() and not yt_path.is_file():
            print(f"[skip] {leg}: no labeled ptt/yt", flush=True)
            continue
        month_rows, _registry_rows = legislator_month_rows(leg, months, events_xlsx, yt_ref)
        if not month_rows:
            print(f"[skip] {leg}: no events in range from xlsx", flush=True)
            continue
        month_level_rows.extend(month_rows)
        print(f"[ok] {leg}: {len(month_rows)} month rows", flush=True)

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    month_df = pd.DataFrame(month_level_rows)

    if month_df.empty:
        comparison_df = pd.DataFrame(
            [{"info": "no rows — check legislators, date range, and events xlsx"}]
        )
    else:
        month_df["total_volume"] = month_df["ptt_comments"] + month_df["yt_comments"]
        month_df["ptt_neutral_num"] = (month_df["ptt_comments"] - month_df["ptt_support"] - month_df["ptt_oppose"]).clip(lower=0)
        month_df["yt_neutral_num"] = (month_df["yt_comments"] - month_df["yt_support"] - month_df["yt_oppose"]).clip(lower=0)
        month_df["ptt_focus_ratio"] = (
            pd.to_numeric(month_df["ptt_news_threads"], errors="coerce")
            / pd.to_numeric(month_df["ptt_threads"], errors="coerce")
        )
        month_df["ptt_oppose_ratio_num"] = pd.to_numeric(month_df["ptt_oppose_ratio"], errors="coerce")
        month_df["yt_oppose_ratio_num"] = pd.to_numeric(month_df["yt_oppose_ratio"], errors="coerce")
        month_df["combined_oppose_ratio_num"] = pd.to_numeric(month_df["combined_oppose_ratio"], errors="coerce")
        month_df["ptt_yt_oppose_delta_num"] = pd.to_numeric(month_df["ptt_yt_oppose_delta"], errors="coerce")
        month_df["split_level"] = month_df["ptt_yt_oppose_delta_num"].apply(_split_level)
        month_df["dominant_platform"] = month_df.apply(
            lambda r: "PTT 主導"
            if r["ptt_comments"] > r["yt_comments"]
            else "YT 主導"
            if r["yt_comments"] > r["ptt_comments"]
            else "雙平台均衡",
            axis=1,
        )
        month_df["event_type"] = month_df.apply(
            lambda r: "個人+共同"
            if (r["has_personal_event"] == 1 and r["has_common_event"] == 1)
            else "個人事件"
            if r["has_personal_event"] == 1
            else "共同事件"
            if r["has_common_event"] == 1
            else "—",
            axis=1,
        )
        month_df["event_name"] = month_df.apply(
            lambda r: " | ".join(
                [x for x in [str(r.get("personal_events", "")).strip(), str(r.get("common_events", "")).strip()] if x and x != "nan"]
            ),
            axis=1,
        )

        comparison_df = month_df[
            [
                "legislator",
                "month",
                "event_type",
                "event_name",
                "ptt_comments",
                "ptt_users",
                "ptt_positive_ratio",
                "ptt_oppose_ratio",
                "ptt_support",
                "ptt_oppose",
                "ptt_threads",
                "ptt_focus_ratio",
                "yt_comments",
                "yt_users",
                "yt_positive_ratio",
                "yt_oppose_ratio",
                "yt_support",
                "yt_oppose",
                "yt_videos",
                "ptt_vs_yt_share_line",
                "dominant_platform",
                "cross_platform_sentiment",
                "split_level",
                "ptt_yt_oppose_delta",
                "combined_oppose_ratio",
            ]
        ].rename(
            columns={
                "legislator": "立委",
                "month": "月份",
                "event_type": "事件類型",
                "event_name": "事件名稱",
                "ptt_comments": "ptt_comments",
                "ptt_users": "ptt_users",
                "ptt_positive_ratio": "ptt_positive_ratio",
                "ptt_oppose_ratio": "ptt_negative_ratio",
                "ptt_support": "ptt_positive_count",
                "ptt_oppose": "ptt_negative_count",
                "ptt_threads": "ptt_threads",
                "ptt_focus_ratio": "ptt_focus_ratio",
                "yt_comments": "yt_comments",
                "yt_users": "yt_users",
                "yt_positive_ratio": "yt_positive_ratio",
                "yt_oppose_ratio": "yt_negative_ratio",
                "yt_support": "yt_positive_count",
                "yt_oppose": "yt_negative_count",
                "yt_videos": "yt_videos",
                "ptt_vs_yt_share_line": "ptt_vs_yt_share_line",
                "dominant_platform": "主導平台",
                "cross_platform_sentiment": "cross_platform_sentiment",
                "split_level": "立場分裂判定",
                "ptt_yt_oppose_delta": "negative_ratio_delta",
                "combined_oppose_ratio": "combined_oppose_ratio",
            }
        )

    with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
        comparison_df.to_excel(writer, sheet_name="EventComparison", index=False)

    print(f"Wrote {out_path} (rows: {len(month_level_rows)})", flush=True)


if __name__ == "__main__":
    main()
