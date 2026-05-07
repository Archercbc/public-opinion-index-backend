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
from openpyxl import Workbook
from openpyxl.styles import Alignment
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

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
from analytics.yt_channel_type_classifier import classify_channel_name  # noqa: E402

# 備份 raw：依使用者＋留言內容還原所屬影片與頻道名稱（優先於留言內裸連結）
YT_BACKUP_LEGISLATOR_DIR = _BACKEND_ROOT / "backups" / "data" / "youtube" / "legislator"

_YT_VIDEO_ID_RE = re.compile(
    r"(?:youtube\.com/watch\?v=|youtu\.be/|youtube\.com/(?:shorts|live)/)([a-zA-Z0-9_-]{11})",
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
    vids = set(_YT_VIDEO_ID_RE.findall(s))
    chans: list[str] = []
    for m in _AB_CHANNEL_RE.finditer(s):
        chans.append(unquote(m.group(1).replace("+", " ")).strip())
    return vids, chans


def _yt_channel_type_is_news_or_talk(channel_name: str) -> bool:
    """新聞媒體或政論／談話節目頻道，對齊你說的『新聞、評論』來源。"""
    t = classify_channel_name(channel_name or "")
    return t in ("news_media", "political_talk")


def _yt_row_is_news_focus(vids: set[str], channels: list[str]) -> bool:
    """
    無備份比對時：從留言內 ab_channel 還原頻道名，再交由關鍵字分類。
    （舊版僅 news_media；政論節目亦具新聞議題性，一併納入。）
    """
    if not channels:
        return False
    return any(_yt_channel_type_is_news_or_talk(c) for c in channels)


def _norm_yt_lookup_text(s: str) -> str:
    t = str(s or "").strip()
    t = re.sub(r"\s+", " ", t)
    return t.lower()


def _yt_video_id_from_backup_url(url: str) -> str:
    m = _YT_VIDEO_ID_RE.search(str(url or ""))
    return str(m.group(1)) if m else ""


def _build_yt_backup_user_content_index(
    videos: list[Any],
) -> dict[tuple[str, str], list[tuple[str, str]]]:
    """
    主留言／回覆各建一鍵：(用戶名小寫, 正規化留言) → [(video_id, 頻道名稱), ...]。
    """
    ix: dict[tuple[str, str], list[tuple[str, str]]] = defaultdict(list)
    for video in videos:
        if not isinstance(video, dict):
            continue
        vid = _yt_video_id_from_backup_url(str(video.get("影片網址") or ""))
        if not vid:
            continue
        ch_name = str(video.get("頻道名稱") or "").strip()
        for item in video.get("留言資料") or []:
            if not isinstance(item, dict):
                continue
            main = item.get("主留言")
            if isinstance(main, dict):
                u = str(main.get("用戶名") or "").strip().lower()
                c = _norm_yt_lookup_text(main.get("留言內容") or "")
                if u and c:
                    ix[(u, c)].append((vid, ch_name))
            for rep in item.get("回覆") or []:
                if not isinstance(rep, dict):
                    continue
                u = str(rep.get("回覆留言用戶") or "").strip().lower()
                c = _norm_yt_lookup_text(rep.get("回覆留言內容") or "")
                if u and c:
                    ix[(u, c)].append((vid, ch_name))
    return {k: list(v) for k, v in ix.items()}


def _yt_integrated_content_snippets(integrated: str) -> list[str]:
    """從整合留言拆成可與備份單則留言比對的片段（多行、同一行以 | 分隔的子串）。"""
    out: list[str] = []
    for raw_line in str(integrated or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        line = re.sub(r"^\[[^\]]+\]\s*", "", line)
        for part in re.split(r"\s*\|\s*", line):
            p = part.strip()
            if p.startswith("↳"):
                p = p[1:].strip()
            if len(p) >= 2:
                out.append(p)
    return out


def _lookup_yt_backup_videos_channels(
    user: str,
    integrated: str,
    index: dict[tuple[str, str], list[tuple[str, str]]],
) -> list[tuple[str, str]]:
    u = str(user or "").strip().lower()
    found: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for snip in _yt_integrated_content_snippets(integrated):
        key = (u, _norm_yt_lookup_text(snip))
        for pair in index.get(key, ()):
            if pair not in seen:
                seen.add(pair)
                found.append(pair)
    return found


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

    backup_ix: dict[tuple[str, str], list[tuple[str, str]]] = {}
    backup_path = YT_BACKUP_LEGISLATOR_DIR / f"{leg}.json"
    if backup_path.is_file():
        try:
            raw_b = json.loads(backup_path.read_text(encoding="utf-8"))
            vlist = raw_b if isinstance(raw_b, list) else ([raw_b] if raw_b else [])
            backup_ix = _build_yt_backup_user_content_index(vlist)
        except (json.JSONDecodeError, OSError):
            backup_ix = {}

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
        uid = str(r.get("使用者") or "").strip().lower()

        vids: set[str] = set()
        news_vids: set[str] = set()
        news_row_weight = False
        if backup_ix and uid:
            matched = _lookup_yt_backup_videos_channels(uid, content, backup_ix)
            if matched:
                for vid, ch in matched:
                    if vid:
                        vids.add(vid)
                        if _yt_channel_type_is_news_or_talk(ch):
                            news_vids.add(vid)
                if news_vids:
                    news_row_weight = True
        if not vids:
            vids, chans = _extract_yt_videos_and_channels(content)
            if _yt_row_is_news_focus(vids, chans):
                news_row_weight = True
                news_vids = set(vids)

        mk = (dt.year, dt.month)
        b = out[mk]
        b.comments += w
        if lab == "POSITIVE":
            b.support += w
        else:
            b.oppose += w
        if uid:
            b.users.add(uid)
        b.videos.update(vids)
        if news_row_weight:
            b.news_comments += w
            b.news_videos.update(news_vids)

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
        news_bits.append("Some YouTube traffic linked to videos whose ab_channel classifies as news_media")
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


def transform_to_long_format(comparison_df: pd.DataFrame) -> pd.DataFrame:
    """將寬格式資料轉換成長格式（每列 = 立委 × 月份 × 平台）"""
    # PTT 資料
    ptt_df = comparison_df[['立委', '月份', '事件類型', '事件名稱', 
                             'ptt_comments', 'ptt_users', 'ptt_positive_ratio', 
                             'ptt_negative_ratio', 'ptt_positive_count', 
                             'ptt_negative_count', 'ptt_threads', 'ptt_focus_ratio']].copy()
    ptt_df['platform'] = 'PTT'
    ptt_df.rename(columns={
        'ptt_comments': 'total_comments',
        'ptt_users': 'total_users',
        'ptt_positive_ratio': 'positive_ratio',
        'ptt_negative_ratio': 'negative_ratio',
        'ptt_positive_count': 'support',
        'ptt_negative_count': 'oppose',
        'ptt_focus_ratio': 'focus_ratio',
        'ptt_threads': 'threads'
    }, inplace=True)

    # YT 資料（新聞占比：與 PTT 相同概念，以 news_media 頻道之相異影片數／總相異影片數）
    yt_df = comparison_df[['立委', '月份', '事件類型', '事件名稱',
                            'yt_comments', 'yt_users', 'yt_positive_ratio',
                            'yt_negative_ratio', 'yt_positive_count',
                            'yt_negative_count', 'yt_videos', 'yt_focus_ratio']].copy()
    yt_df['platform'] = 'YT'
    yt_df.rename(columns={
        'yt_comments': 'total_comments',
        'yt_users': 'total_users',
        'yt_positive_ratio': 'positive_ratio',
        'yt_negative_ratio': 'negative_ratio',
        'yt_positive_count': 'support',
        'yt_negative_count': 'oppose',
        'yt_videos': 'videos',
        'yt_focus_ratio': 'focus_ratio',
    }, inplace=True)
    yt_df['threads'] = None

    # 合併
    long_df = pd.concat([ptt_df, yt_df], ignore_index=True)
    long_df.sort_values(['立委', '月份', 'platform'], inplace=True)
    long_df.reset_index(drop=True, inplace=True)

    return long_df


def add_event_ids(long_df: pd.DataFrame) -> pd.DataFrame:
    """新增 event_id 欄位（按立委+月份順序）"""
    unique_events = long_df[['立委', '月份']].drop_duplicates().sort_values(['立委', '月份']).reset_index(drop=True)
    unique_events['event_id'] = unique_events.index.map(lambda x: f'E{x+1:03d}')
    
    long_df = long_df.merge(unique_events, on=['立委', '月份'], how='left')
    
    # 調整欄位順序，將 event_id 放到最前面
    cols = ['event_id'] + [col for col in long_df.columns if col != 'event_id']
    long_df = long_df[cols]
    
    # 重新命名欄位為英文（for regression）
    long_df.rename(columns={
        '立委': 'legislator',
        '月份': 'month',
        '事件類型': 'event_type',
        '事件名稱': 'event_name'
    }, inplace=True)
    
    return long_df


def generate_quality_report(long_df: pd.DataFrame) -> pd.DataFrame:
    """生成資料品質檢查報告"""
    quality_checks = []
    
    # 1. 平台完整性檢查
    leg_month_platform = long_df.groupby(['legislator', 'month'])['platform'].apply(set).reset_index()
    missing_platform = leg_month_platform[leg_month_platform['platform'].apply(lambda x: len(x) < 2)]
    platform_completeness = 100.0 * (1 - len(missing_platform) / len(leg_month_platform))
    
    quality_checks.append({
        '檢查項目': '平台完整性',
        '通過率': f'{platform_completeness:.1f}%',
        '問題數': len(missing_platform),
        '詳細': f'有 {len(missing_platform)} 個立委×月份組合缺少平台資料' if len(missing_platform) > 0 else '所有立委×月份都有完整的 PTT 和 YT 資料'
    })
    
    # 2. negative_ratio 範圍檢查
    def check_neg_ratio(x):
        if pd.isna(x) or x == '' or x is None:
            return True  # 空值視為有效
        try:
            val = float(x)
            return 0 <= val <= 1
        except (ValueError, TypeError):
            return False
    
    neg_ratio_valid = long_df['negative_ratio'].apply(check_neg_ratio)
    neg_ratio_pass_rate = 100.0 * neg_ratio_valid.sum() / len(long_df)
    neg_ratio_issues = (~neg_ratio_valid).sum()
    
    quality_checks.append({
        '檢查項目': 'negative_ratio 範圍檢查 [0,1]',
        '通過率': f'{neg_ratio_pass_rate:.1f}%',
        '問題數': int(neg_ratio_issues),
        '詳細': f'有 {neg_ratio_issues} 筆資料的 negative_ratio 超出範圍' if neg_ratio_issues > 0 else '所有 negative_ratio 都在正常範圍內'
    })
    
    # 3. total_comments > 0 檢查
    comments_valid = long_df['total_comments'] > 0
    comments_pass_rate = 100.0 * comments_valid.sum() / len(long_df)
    comments_issues = (~comments_valid).sum()
    
    quality_checks.append({
        '檢查項目': 'total_comments > 0',
        '通過率': f'{comments_pass_rate:.1f}%',
        '問題數': int(comments_issues),
        '詳細': f'有 {comments_issues} 筆資料的 total_comments <= 0' if comments_issues > 0 else '所有資料都有留言數'
    })
    
    # 4. total_users > 0 檢查
    users_valid = long_df['total_users'] > 0
    users_pass_rate = 100.0 * users_valid.sum() / len(long_df)
    users_issues = (~users_valid).sum()
    
    quality_checks.append({
        '檢查項目': 'total_users > 0',
        '通過率': f'{users_pass_rate:.1f}%',
        '問題數': int(users_issues),
        '詳細': f'有 {users_issues} 筆資料的 total_users <= 0' if users_issues > 0 else '所有資料都有參與用戶'
    })
    
    # 5. 平台差異分析
    ptt_data = long_df[long_df['platform'] == 'PTT'][['legislator', 'month', 'negative_ratio']].rename(
        columns={'negative_ratio': 'ptt_neg_ratio'}
    )
    yt_data = long_df[long_df['platform'] == 'YT'][['legislator', 'month', 'negative_ratio']].rename(
        columns={'negative_ratio': 'yt_neg_ratio'}
    )
    
    platform_diff = ptt_data.merge(yt_data, on=['legislator', 'month'], how='inner')
    platform_diff['neg_ratio_delta'] = (
        pd.to_numeric(platform_diff['ptt_neg_ratio'], errors='coerce') - 
        pd.to_numeric(platform_diff['yt_neg_ratio'], errors='coerce')
    ).abs()
    
    avg_delta = platform_diff['neg_ratio_delta'].mean()
    high_diff_count = (platform_diff['neg_ratio_delta'] > 0.15).sum()
    
    quality_checks.append({
        '檢查項目': '平台負面率差異',
        '通過率': '—',
        '問題數': int(high_diff_count),
        '詳細': f'平均差異: {avg_delta:.3f}；有 {high_diff_count} 個月份差異 > 0.15（立場分裂）'
    })
    
    # 6. 月份連續性檢查
    expected_months = ['2025-01', '2025-02', '2025-03', '2025-04', '2025-05', '2025-06', '2025-07', '2025-08']
    legislators = long_df['legislator'].unique()
    incomplete_legs = []
    
    for leg in legislators:
        leg_months = long_df[long_df['legislator'] == leg]['month'].unique()
        if len(leg_months) < len(expected_months):
            missing = set(expected_months) - set(leg_months)
            incomplete_legs.append(f'{leg}(缺{len(missing)}月)')
    
    month_completeness = 100.0 * (1 - len(incomplete_legs) / len(legislators))
    
    quality_checks.append({
        '檢查項目': '月份連續性',
        '通過率': f'{month_completeness:.1f}%',
        '問題數': len(incomplete_legs),
        '詳細': f'有 {len(incomplete_legs)} 位立委月份不完整: {", ".join(incomplete_legs[:5])}...' if len(incomplete_legs) > 0 else '所有立委都有完整月份資料'
    })
    
    return pd.DataFrame(quality_checks)


# 第1列：英文欄名＋中文簡稱；第2列：中文說明（儲存格 wrap_text，便於閱讀）
EVENT_COMPARISON_COL_SPECS: list[tuple[str, str, str]] = [
    ("event_id", "event_id（事件編號）", "依立委與事件月排序之流水號；同一編號對應 PTT、YT 兩筆觀測。"),
    ("legislator", "legislator（立委）", "被觀測立法委員姓名。"),
    ("month", "month（事件月）", "YYYY-MM，與事件清單歸月份一致。"),
    ("event_type", "event_type（事件類型）", "個人事件、共同事件或兩者並存之彙總類型。"),
    ("event_name", "event_name（事件名稱）", "該月事件敘述；多個事件以 | 分隔。"),
    ("platform", "platform（平台）", "PTT 或 YouTube（YT）。"),
    ("total_comments", "total_comments（加權留言量）", "該月該平台納入統計之 POSITIVE／NEGATIVE 加權留言總量。"),
    ("support", "support（正面加權量）", "情感標籤 POSITIVE 之加權量。"),
    ("oppose", "oppose（負面加權量）", "情感標籤 NEGATIVE 之加權量。"),
    ("negative_ratio", "negative_ratio（負面率）", "oppose ÷ total_comments；無有效分母時為空。"),
    ("positive_ratio", "positive_ratio（正面率）", "support ÷ total_comments；無有效分母時為空。"),
    ("total_users", "total_users（不重複使用者數）", "該月該平台至少出現過一次留言之帳號數。"),
    (
        "focus_ratio",
        "focus_ratio（新聞焦點占比）",
        "PTT：標題含[新聞]之討論串數÷總串數。YT：優先以 backups/…/youtube/legislator 備份檔，用使用者＋留言內容還原影片後取頻道名稱分類；無則退回留言內連結。分子為該月相異影片中屬『新聞媒體』或『政論／談話』頻道者；分母為該月相異影片 id 數。",
    ),
    ("threads", "threads（PTT串數）", "該月相異貼文（串）數；YT 列留空。"),
    ("videos", "videos（YT影片數）", "該月若可比對備份則為相異影片 id（來自 影片網址）；否則為留言文字內解析之 id（含 watch／youtu.be／shorts／live）；PTT 列留空。"),
]

QUALITY_SHEET_SPECS: list[tuple[str, str, str]] = [
    ("檢查項目", "check_item（檢查項目）", "資料品質檢查項目名稱。"),
    ("通過率", "pass_rate（通過率）", "通過比例；無法量化之項顯示為 —。"),
    ("問題數", "issue_count（問題數）", "異常或待注意件數。"),
    ("詳細", "detail（詳細說明）", "結果摘要與補充。"),
]


def _excel_cell_value(v: Any) -> Any:
    if v is None:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    if hasattr(v, "item"):  # numpy scalar
        try:
            return v.item()
        except Exception:
            pass
    return v


def _apply_wrap_top_sheet(ws: Worksheet, nrows: int, ncols: int) -> None:
    """標題＋資料：自動換行、靠上（Excel 依內容折行；列高可於軟體內再調整）。"""
    align = Alignment(wrap_text=True, vertical="top")
    for r in range(1, nrows + 1):
        for c in range(1, ncols + 1):
            ws.cell(row=r, column=c).alignment = align


def write_event_stats_workbook(out_path: Path, long_df: pd.DataFrame, quality_df: pd.DataFrame) -> None:
    wb = Workbook()
    # --- EventComparison ---
    ws1 = wb.active
    ws1.title = "EventComparison"
    keys1 = [k for k, _, _ in EVENT_COMPARISON_COL_SPECS]
    for j, (_, h1, h2) in enumerate(EVENT_COMPARISON_COL_SPECS, start=1):
        ws1.cell(1, j, h1)
        ws1.cell(2, j, h2)
    data1 = long_df.reindex(columns=keys1)
    for r_i, row in enumerate(data1.itertuples(index=False), start=3):
        for c_j, val in enumerate(row, start=1):
            ws1.cell(r_i, c_j, _excel_cell_value(val))
    nrows1 = max(2, len(long_df) + 2)
    _apply_wrap_top_sheet(ws1, nrows1, len(keys1))
    ws1.freeze_panes = "A3"
    for c in range(1, len(keys1) + 1):
        ws1.column_dimensions[get_column_letter(c)].width = 22

    # --- Data Quality Report ---
    ws2 = wb.create_sheet("Data Quality Report")
    keys2 = [k for k, _, _ in QUALITY_SHEET_SPECS]
    for j, (_, h1, h2) in enumerate(QUALITY_SHEET_SPECS, start=1):
        ws2.cell(1, j, h1)
        ws2.cell(2, j, h2)
    data2 = quality_df.reindex(columns=keys2)
    for r_i, row in enumerate(data2.itertuples(index=False), start=3):
        for c_j, val in enumerate(row, start=1):
            ws2.cell(r_i, c_j, _excel_cell_value(val))
    nrows2 = max(2, len(quality_df) + 2)
    _apply_wrap_top_sheet(ws2, nrows2, len(keys2))
    ws2.freeze_panes = "A3"
    for c in range(1, len(keys2) + 1):
        ws2.column_dimensions[get_column_letter(c)].width = 30

    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_path)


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
            print(f"[skip] no labeled ptt/yt for legislator", flush=True)
            continue
        month_rows, _registry_rows = legislator_month_rows(leg, months, events_xlsx, yt_ref)
        if not month_rows:
            print(f"[skip] no events in range from xlsx", flush=True)
            continue
        month_level_rows.extend(month_rows)
        print(f"[ok] processed {len(month_rows)} month rows", flush=True)

    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    month_df = pd.DataFrame(month_level_rows)

    # 處理空資料情況
    if month_df.empty:
        empty_df = pd.DataFrame(
            [{"info": "no rows — check legislators, date range, and events xlsx"}]
        )
        with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
            empty_df.to_excel(writer, sheet_name="EventComparison", index=False)
        print(f"Wrote {out_path} (no data)", flush=True)
        return
    
    # ... (原有的資料處理邏輯在 else 中)
    month_df["total_volume"] = month_df["ptt_comments"] + month_df["yt_comments"]
    month_df["ptt_neutral_num"] = (month_df["ptt_comments"] - month_df["ptt_support"] - month_df["ptt_oppose"]).clip(lower=0)
    month_df["yt_neutral_num"] = (month_df["yt_comments"] - month_df["yt_support"] - month_df["yt_oppose"]).clip(lower=0)
    month_df["ptt_focus_ratio"] = (
        pd.to_numeric(month_df["ptt_news_threads"], errors="coerce")
        / pd.to_numeric(month_df["ptt_threads"], errors="coerce")
    )
    month_df["yt_focus_ratio"] = month_df.apply(
        lambda r: (float(r["yt_news_videos"]) / float(r["yt_videos"]))
        if int(r["yt_videos"] or 0) > 0
        else float("nan"),
        axis=1,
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
            "yt_focus_ratio",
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
            "yt_focus_ratio": "yt_focus_ratio",
            "ptt_vs_yt_share_line": "ptt_vs_yt_share_line",
            "dominant_platform": "主導平台",
            "cross_platform_sentiment": "cross_platform_sentiment",
            "split_level": "立場分裂判定",
            "ptt_yt_oppose_delta": "negative_ratio_delta",
            "combined_oppose_ratio": "combined_oppose_ratio",
        }
    )
    
    # 轉換成長格式
    print("[Transform] Converting to long format...", flush=True)
    long_df = transform_to_long_format(comparison_df)
    print(f"[Transform] Wide format: {len(comparison_df)} rows → Long format: {len(long_df)} rows", flush=True)
    
    # 新增 event_id
    print("[Transform] Adding event IDs...", flush=True)
    long_df = add_event_ids(long_df)
    
    # 生成資料品質檢查報告
    print("[Quality Check] Generating quality report...", flush=True)
    quality_df = generate_quality_report(long_df)
    
    # 調整欄位順序，符合論文需求
    final_columns = [
        'event_id', 'legislator', 'month', 'event_type', 'event_name', 'platform',
        'total_comments', 'support', 'oppose', 'negative_ratio', 'positive_ratio',
        'total_users', 'focus_ratio', 'threads', 'videos'
    ]
    # 只保留存在的欄位
    final_columns = [col for col in final_columns if col in long_df.columns]
    long_df = long_df[final_columns]

    # 輸出 Excel：雙列標題（中英＋說明）＋換行
    write_event_stats_workbook(out_path, long_df, quality_df)

    print(f"Wrote {out_path}", flush=True)
    print(f"  - EventComparison sheet: {len(long_df)} rows", flush=True)
    print(f"  - Data Quality Report sheet: {len(quality_df)} quality checks", flush=True)


if __name__ == "__main__":
    main()
