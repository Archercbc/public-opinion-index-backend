#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
立委三平台每月支持占比折線圖（含事件標註改良版）

主要改動：
  1. 事件來源改為 backend/legislators_info/2025大罷免.xlsx
  2. 自動識別欄位（日期、事件名稱、立委欄）
  3. 垂直參考線 + 圖內旋轉文字標註（不與折線重疊）
  4. 多事件同月自動避讓

用法（與原版相同）：
  python -m analytics.modularit_eigenvactor.legislator_monthly_chart_v2 \\
      --legislators 丁學忠 \\
      --since 2025-01 --until 2025-08

  # 指定事件 xlsx（預設路徑已設為 2025大罷免.xlsx）：
  --events-xlsx D:/GitHub/social-media-analize/backend/legislators_info/2025大罷免.xlsx
"""

from __future__ import annotations

import argparse
import json
import math
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd

try:
    from dateutil.relativedelta import relativedelta
except ImportError as e:
    raise RuntimeError("需要 python-dateutil：pip install python-dateutil") from e

try:
    import matplotlib.lines as mlines
    import matplotlib.patches as mpatches
    import matplotlib.pyplot as plt
    import matplotlib.dates as mdates
    import matplotlib.transforms as mtransforms
except ImportError as e:
    raise RuntimeError("需要 matplotlib：pip install matplotlib") from e

# ── 路徑設定 ──────────────────────────────────────────────────────────────────

_BACKEND_ROOT = Path(__file__).resolve().parent.parent
LABELED_ROOT = _BACKEND_ROOT / "labeled"
PTT_BACKUP_DIR = _BACKEND_ROOT / "backups" / "data" / "ptt" / "legislator"

# 預設事件 xlsx：2025大罷免.xlsx
DEFAULT_EVENTS_XLSX = _BACKEND_ROOT / "legislators_info" / "2025大罷免.xlsx"


# ── 字型設定 ──────────────────────────────────────────────────────────────────

def _zh_font() -> None:
    plt.rcParams["font.sans-serif"] = [
        "Microsoft JhengHei", "Microsoft YaHei",
        "Noto Sans CJK TC", "SimHei", "DejaVu Sans"
    ]
    plt.rcParams["axes.unicode_minus"] = False


# ── Excel 事件載入 ────────────────────────────────────────────────────────────

def _detect_col(df: pd.DataFrame, candidates: list[str]) -> str | None:
    """從候選欄名清單找第一個存在的欄。"""
    for c in candidates:
        if c in df.columns:
            return c
    return None


def _norm_name(s: str) -> str:
    """立委/分頁名稱正規化：去所有空白（含全形）再比較。"""
    return re.sub(r"[\s\u3000]+", "", str(s or "")).strip()


def load_events_from_xlsx(
    xlsx_path: Path,
    立委: str,
    months: list[tuple[int, int]],
) -> list[tuple[date, str, str]]:
    """
    從 2025大罷免.xlsx 讀取事件，回傳
      [(事件日, 事件標題, 'personal'|'common'), ...]
    
    Excel 結構假設（自動偵測欄名）：
      - 日期欄：日期 / 時間 / date
      - 事件欄：事件 / 事件名稱 / 標題 / 說明 / title
      - 立委欄：立委 / 姓名 / 對象 / 委員
        → 若該欄有值且包含 立委名 → personal；該欄空白或無此欄 → common
    
    同一 xlsx 可同時存放個人事件與共同事件：
      - 「立委」欄有值 → 個人事件（過濾出本次立委）
      - 「立委」欄空白/「全體」/「共同」→ 共同事件（全部顯示）
    """
    if not xlsx_path.is_file():
        print(f"  [warn] 找不到事件 xlsx：{xlsx_path}", flush=True)
        return []

    allowed = set(months)
    results: list[tuple[date, str, str]] = []
    seen: set[tuple[date, str, str]] = set()

    # 嘗試讀取所有 sheet
    try:
        xf = pd.ExcelFile(xlsx_path, engine="openpyxl")
        sheet_names = xf.sheet_names
    except Exception as e:
        print(f"  [warn] 無法開啟 xlsx：{e}", flush=True)
        return []

    leg_norm = _norm_name(立委)

    for sheet in sheet_names:
        sheet_norm = _norm_name(sheet)
        try:
            df = pd.read_excel(xlsx_path, sheet_name=sheet, engine="openpyxl")
        except Exception:
            continue
        if df.empty:
            continue
        df.columns = [str(c).strip() for c in df.columns]

        # 先盡量用欄名抓；抓不到時再回退用欄位位置
        date_col = _detect_col(
            df,
            ["日期", "時間", "date", "Date", "階段與關鍵日期", "關鍵日期"],
        )
        title_col = _detect_col(
            df,
            ["事件", "事件名稱", "標題", "說明", "title", "Title", "重大爆發事件", "重大爆發事件 / 反罷免法案"],
        )
        leg_col = _detect_col(df, ["立委", "姓名", "對象", "委員", "name"])

        cols = list(df.columns)
        if date_col is None and cols:
            date_col = cols[0]
        if title_col is None and len(cols) >= 2:
            title_col = cols[1]

        if not date_col or not title_col:
            continue  # 這個 sheet 無法識別結構，略過

        # 若是「共同事件」分頁，整頁視為 common（嚴格比對，避免誤吃其它分頁）
        sheet_is_common = sheet_norm in ("共同事件", "共同", "全體事件", "全體")
        # 若分頁名就是立委名，整頁視為 personal
        sheet_is_personal = (sheet_norm == leg_norm)

        # 避免把其他立委分頁誤當共同事件
        if not sheet_is_common and not sheet_is_personal and leg_col is None:
            continue

        for _, row in df.iterrows():
            # 解析日期
            raw_date = row[date_col]
            if pd.isna(raw_date):
                continue
            dtp = pd.to_datetime(raw_date, errors="coerce")
            if pd.isna(dtp):
                continue
            d_only = normalize_to_month(dtp.date())
            if (d_only.year, d_only.month) not in allowed:
                continue

            # 解析標題
            title = str(row[title_col]).strip() if pd.notna(row[title_col]) else ""
            if not title or title in ("nan", "None"):
                title = d_only.isoformat()
            title = re.sub(r"\s+", " ", title).strip()

            # 判斷個人 or 共同
            if sheet_is_common:
                kind = "common"
            elif sheet_is_personal:
                kind = "personal"
            elif leg_col and leg_col in df.columns:
                leg_cell = str(row[leg_col]).strip() if pd.notna(row[leg_col]) else ""
                if leg_cell in ("", "nan", "None", "全體", "共同", "全部"):
                    kind = "common"
                elif 立委 in leg_cell or leg_cell in 立委:
                    kind = "personal"
                else:
                    continue  # 其他立委的個人事件，跳過
            else:
                # 無立委欄，視為共同事件
                kind = "common"

            event_key = (d_only, title, kind)
            if event_key in seen:
                continue
            seen.add(event_key)
            results.append(event_key)

    results.sort(key=lambda x: (x[0], x[2]))
    return results


# ── PTT / YT / FB 資料載入（原版邏輯保留）──────────────────────────────────

def _strip_yt_date_noise(s: str) -> str:
    s = (s or "").strip()
    s = re.sub(r"\s*\([^)]*已編輯[^)]*\)", "", s)
    return s.strip()


def yt_relative_to_date(text: str, ref: date) -> Optional[date]:
    t = _strip_yt_date_noise(text)
    if not t:
        return None
    ref_dt = datetime.combine(ref, datetime.min.time())
    m = re.search(r"(\d+)\s*個月前", t)
    if m:
        return (ref_dt - relativedelta(months=int(m.group(1)))).date()
    m = re.search(r"(\d+)\s*[週周]前", t)
    if m:
        return (ref_dt - timedelta(weeks=int(m.group(1)))).date()
    m = re.search(r"(\d+)\s*天前", t)
    if m:
        return (ref_dt - timedelta(days=int(m.group(1)))).date()
    m = re.search(r"(\d+)\s*小時前", t)
    if m:
        return (ref_dt - timedelta(hours=int(m.group(1)))).date()
    t10 = t[:10].replace("/", "-")
    if re.match(r"\d{4}-\d{2}-\d{2}", t10):
        try:
            return datetime.strptime(t10, "%Y-%m-%d").date()
        except ValueError:
            pass
    return None


def extract_ptt_iso_date_from_content(content: str) -> Optional[str]:
    if not content:
        return None
    m = re.search(r"\[(\d{4})-(\d{1,2})-(\d{1,2})\]", str(content))
    if m:
        y, mo, d = m.groups()
        return f"{y}-{int(mo):02d}-{int(d):02d}"
    return None


def month_key(d: date) -> Tuple[int, int]:
    return (d.year, d.month)


def normalize_to_month(d: date) -> date:
    """統一日期格式到每月第一天（用於事件時間正規化）。"""
    return date(d.year, d.month, 1)


def parse_year_month(s: str) -> Tuple[int, int]:
    s = s.strip().replace("/", "-")
    m = re.match(r"^(\d{4})-(\d{1,2})$", s)
    if not m:
        raise ValueError(f"年月格式須為 YYYY-MM：{s}")
    y, mo = int(m.group(1)), int(m.group(2))
    if not 1 <= mo <= 12:
        raise ValueError(f"月份須為 1-12：{s}")
    return y, mo


def last_day_of_month(y: int, m: int) -> date:
    if m == 12:
        return date(y, 12, 31)
    return date(y, m + 1, 1) - timedelta(days=1)


def iter_months_range(ym_start: Tuple[int, int], ym_end: Tuple[int, int]) -> List[Tuple[int, int]]:
    y, m = ym_start
    ye, me = ym_end
    out: List[Tuple[int, int]] = []
    cy, cm = y, m
    while (cy, cm) <= (ye, me):
        out.append((cy, cm))
        if cm == 12:
            cy, cm = cy + 1, 1
        else:
            cm += 1
    return out


def in_month_range(d: date, months: List[Tuple[int, int]]) -> bool:
    return (d.year, d.month) in set(months)


def _ptt_backup_date_index(leg: str) -> Dict[Tuple[str, str], date]:
    path = PTT_BACKUP_DIR / f"{leg}.json"
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(data, list):
        return {}
    out: Dict[Tuple[str, str], date] = {}
    for r in data:
        if not isinstance(r, dict):
            continue
        pid = str(r.get("post_id") or "")
        author = str(r.get("comment_author") or "").strip().lower()
        raw = r.get("comment_date") or ""
        if not pid or not author or not raw:
            continue
        ds = str(raw).strip()[:10].replace("/", "-")
        try:
            dt = datetime.strptime(ds, "%Y-%m-%d").date()
        except ValueError:
            continue
        out[(pid, author)] = dt
    return out


def load_ptt_labeled(leg: str) -> List[Tuple[date, str, int]]:
    path = LABELED_ROOT / "ptt" / f"{leg}.json"
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        data = [data] if data else []
    rows: List[Tuple[date, str, int]] = []
    backup_ix = _ptt_backup_date_index(leg)
    for post in data:
        if not isinstance(post, dict):
            continue
        post_id = str(post.get("post_id") or "")
        nested = post.get("留言情感")
        if not isinstance(nested, list):
            continue
        for c in nested:
            if not isinstance(c, dict):
                continue
            lab = (c.get("情感標籤") or "").strip().upper()
            if lab not in ("POSITIVE", "NEGATIVE"):
                continue
            ds = extract_ptt_iso_date_from_content(c.get("整合留言內容") or "")
            dt: Optional[date] = None
            if ds:
                try:
                    dt = datetime.strptime(ds, "%Y-%m-%d").date()
                except ValueError:
                    pass
            if dt is None and post_id:
                uid = (c.get("使用者") or "").strip().lower()
                dt = backup_ix.get((post_id, uid))
            if dt is None:
                continue
            w = max(1, int(c.get("總留言數") or 1))
            rows.append((dt, lab, w))
    return rows


def load_yt_labeled(leg: str, ref: date) -> List[Tuple[date, str, int]]:
    path = LABELED_ROOT / "yt" / f"{leg}.json"
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        data = [data] if data else []
    rows: List[Tuple[date, str, int]] = []
    for r in data:
        if not isinstance(r, dict):
            continue
        lab = (r.get("情感標籤") or "").strip().upper()
        if lab not in ("POSITIVE", "NEGATIVE"):
            continue
        raw_date = r.get("日期") or ""
        dt = yt_relative_to_date(str(raw_date), ref)
        if dt is None:
            dt = yt_relative_to_date((r.get("整合留言內容") or "")[:80], ref)
        if dt is None:
            continue
        w = max(1, int(r.get("總留言數") or 1))
        rows.append((dt, lab, w))
    return rows


def load_fb_labeled(leg: str) -> List[Tuple[date, str, int]]:
    path = LABELED_ROOT / "fb" / f"{leg}.json"
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        data = [data] if data else []
    rows: List[Tuple[date, str, int]] = []
    for r in data:
        if not isinstance(r, dict):
            continue
        lab = (r.get("情感標籤") or "").strip().upper()
        if lab not in ("POSITIVE", "NEGATIVE"):
            continue
        raw = r.get("日期") or ""
        if not raw:
            continue
        s = str(raw).strip()[:10].replace("/", "-")
        try:
            dt = datetime.strptime(s, "%Y-%m-%d").date()
        except ValueError:
            continue
        rows.append((dt, lab, 1))
    return rows


def aggregate_platform_months(
    rows: List[Tuple[date, str, int]],
    months: List[Tuple[int, int]],
) -> Dict[Tuple[int, int], Dict[str, float]]:
    acc: Dict[Tuple[int, int], Dict[str, float]] = defaultdict(
        lambda: {"pos": 0.0, "neg": 0.0, "total": 0.0}
    )
    allowed = set(months)
    for d, lab, w in rows:
        mk = (d.year, d.month)
        if mk not in allowed:
            continue
        if lab == "POSITIVE":
            acc[mk]["pos"] += w
        else:
            acc[mk]["neg"] += w
        acc[mk]["total"] += w
    return acc


def ratio_support(p: float, n: float) -> float:
    t = p + n
    if t <= 0:
        return float("nan")
    return p / t


# ── 繪圖函式（改良版）────────────────────────────────────────────────────────

def _annotate_ratio_with_total(ax, xs, ratios, totals, dy=10):
    for x, r, t in zip(xs, ratios, totals):
        if r is None or (isinstance(r, float) and math.isnan(r)):
            continue
        ax.annotate(
            f"{r:.2f}\n({int(round(t))})",
            (x, r),
            textcoords="offset points",
            xytext=(0, dy),
            ha="center",
            fontsize=7.5,
            color="dimgray",
        )


def _draw_event_annotations(
    ax,
    events: list[tuple[date, str, str]],
    x_num: list,
    months: list[tuple[int, int]],
) -> None:
    """
    繪製事件垂直參考線與旋轉文字標註。
    
    策略：
    - personal 事件：深綠虛線 + 圖頂旋轉文字（綠色）
    - common 事件：橙色點線 + 圖頂旋轉文字（橙色）
    - 同月多事件自動在 y 軸位置錯開，避免重疊
    """
    if not events:
        return

    # 月份對應 x 值（取每月 15 日）
    month_to_x = {
        (y, m): mdates.date2num(date(y, m, 15))
        for y, m in months
    }

    # 依月份分組事件（標註位置）
    month_event_count: dict[tuple[int, int], int] = defaultdict(int)

    personal_color = "#1B5E20"   # 深綠
    common_color = "#E65100"     # 深橙

    ylim = ax.get_ylim()
    y_top = ylim[1]
    y_range = ylim[1] - ylim[0]

    # 標註 y 起始位置（從頂部往下）
    y_anchor_start = y_top - y_range * 0.03  # 略低於上邊界
    y_step = y_range * 0.07  # 同月事件的 y 間距

    for ev_date, ev_title, kind in events:
        mk = (ev_date.year, ev_date.month)
        xv = month_to_x.get(mk)
        if xv is None:
            # 精確日期轉 x
            xv = mdates.date2num(ev_date)

        color = personal_color if kind == "personal" else common_color
        linestyle = "--" if kind == "personal" else ":"
        lw = 1.5 if kind == "personal" else 1.8

        ax.axvline(xv, color=color, linestyle=linestyle, linewidth=lw, alpha=0.8, zorder=1)

        # 計算此事件的 y 位置（避免同月堆疊）
        slot = month_event_count[mk]
        y_pos = y_anchor_start - slot * y_step
        month_event_count[mk] += 1

        # 旋轉文字（45度）
        ax.text(
            xv, y_pos,
            f" {ev_title}",
            rotation=40,
            rotation_mode="anchor",
            ha="left",
            va="top",
            fontsize=7.5,
            color=color,
            alpha=0.92,
            zorder=5,
            bbox=dict(
                boxstyle="round,pad=0.15",
                facecolor="white",
                edgecolor=color,
                alpha=0.75,
                linewidth=0.8,
            ),
        )


def plot_legislator_v2(
    leg: str,
    months: List[Tuple[int, int]],
    ptt: Dict,
    yt: Dict,
    fb: Dict,
    out_path: Path,
    events: Optional[List[Tuple[date, str, str]]] = None,
) -> None:
    _zh_font()

    x_dates = [date(y, m, 15) for y, m in months]
    x_num = mdates.date2num(x_dates)

    def series_ratio(d):
        return [ratio_support(d.get((y, m), {}).get("pos", 0), d.get((y, m), {}).get("neg", 0)) for y, m in months]

    def series_total(d):
        return [d.get((y, m), {}).get("total", 0) for y, m in months]

    r_ptt = series_ratio(ptt)
    r_yt = series_ratio(yt)
    r_fb = series_ratio(fb)
    t_ptt = series_total(ptt)
    t_yt = series_total(yt)
    t_fb = series_total(fb)

    # 計算有多少事件需要顯示，動態調整圖高
    n_events = len(events) if events else 0
    fig_height = 5.5 + min(n_events * 0.08, 2.0)  # 最多加 2 英寸

    fig, ax1 = plt.subplots(1, 1, figsize=(12, fig_height))

    # 折線
    lw = 2.2
    ax1.plot(x_num, r_ptt, "o-", label="PTT 支持占比", linewidth=lw, markersize=7,
             color="#1565C0", zorder=3)
    ax1.plot(x_num, r_yt, "s-", label="YT 支持占比", linewidth=lw, markersize=7,
             color="#2E7D32", zorder=3)
    ax1.plot(x_num, r_fb, "^-", label="FB 支持占比", linewidth=lw, markersize=7,
             color="#E65100", zorder=3)

    # 數值標註（三平台 y 錯開）
    _annotate_ratio_with_total(ax1, x_num, r_ptt, t_ptt, dy=12)
    _annotate_ratio_with_total(ax1, x_num, r_yt, t_yt, dy=2)
    _annotate_ratio_with_total(ax1, x_num, r_fb, t_fb, dy=-16)

    # y 軸設定（留出頂部空間給事件文字）
    top_margin = 0.15 + min(n_events * 0.015, 0.35)
    ax1.set_ylim(-0.05, 1.0 + top_margin)
    ax1.set_ylabel("支持占比 P/(P+N)", fontsize=11)
    ax1.grid(True, alpha=0.25, zorder=0)
    ax1.axhline(0.5, color="gray", linestyle="-", linewidth=0.8, alpha=0.4, zorder=1)

    # 事件標註
    if events:
        _draw_event_annotations(ax1, events, x_num, months)

    # 圖例
    handles, labels_ = ax1.get_legend_handles_labels()
    if events:
        personal_line = mlines.Line2D([], [], color="#1B5E20", linestyle="--", linewidth=1.5,
                                      label="個人事件（參考線）")
        common_line = mlines.Line2D([], [], color="#E65100", linestyle=":", linewidth=1.8,
                                    label="共同事件（參考線）")
        handles += [personal_line, common_line]
    ax1.legend(handles=handles, loc="upper left", fontsize=9,
               framealpha=0.9, edgecolor="#CCCCCC")

    # X 軸
    same_year = len(set(y for y, _ in months)) == 1
    xticklabels = [f"{m}月" if same_year else f"{y}年{m}月" for y, m in months]
    ax1.set_xticks(x_num)
    ax1.set_xticklabels(xticklabels, fontsize=10)
    ax1.set_xlabel("月份", fontsize=11)

    # 標題
    ev_note = "＋事件標註" if events else ""
    ax1.set_title(
        f"{leg} — 三平台每月支持占比{ev_note}\n"
        f"（格式：占比值 / (P+N 加權人次)，橫線=0.5 基準線）",
        fontsize=13, pad=12,
    )

    fig.tight_layout(rect=[0, 0, 1, 1])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(fig)


# ── CLI ───────────────────────────────────────────────────────────────────────

def list_legislators_from_labeled() -> List[str]:
    names = set()
    for sub in ("ptt", "yt", "fb"):
        d = LABELED_ROOT / sub
        if not d.is_dir():
            continue
        for f in d.glob("*.json"):
            names.add(f.stem)
    return sorted(names)


def _safe_print(msg: str) -> None:
    try:
        print(msg)
    except UnicodeEncodeError:
        sys_msg = msg.encode("cp950", errors="replace").decode("cp950", errors="replace")
        print(sys_msg)


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="立委三平台每月支持占比折線圖（含 2025大罷免 事件標註）")
    p.add_argument("--legislators", nargs="+", default=None)
    p.add_argument("--targets-file", default=None)
    p.add_argument("--since", default="2025-01")
    p.add_argument("--until", default="2025-08")
    p.add_argument("--yt-anchor", default=None)
    p.add_argument(
        "--events-xlsx",
        default=str(DEFAULT_EVENTS_XLSX),
        help="事件 xlsx 路徑（預設：backend/legislators_info/2025大罷免.xlsx）",
    )
    p.add_argument("--no-events", action="store_true", help="不載入事件標註")
    p.add_argument(
        "--output-dir",
        default=str(_BACKEND_ROOT / "analytics" / "outputs" / "legislator_monthly_charts"),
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

    if args.targets_file:
        legs = Path(args.targets_file).read_text(encoding="utf-8").splitlines()
        legs = [l.strip() for l in legs if l.strip() and not l.strip().startswith("#")]
    elif args.legislators:
        legs = args.legislators
    else:
        legs = list_legislators_from_labeled()

    out_dir = Path(args.output_dir)
    events_xlsx = Path(args.events_xlsx) if not args.no_events else None

    for leg in legs:
        ptt_rows = load_ptt_labeled(leg)
        yt_rows = load_yt_labeled(leg, yt_ref)
        fb_rows = load_fb_labeled(leg)

        ptt_m = aggregate_platform_months([(d, s, w) for d, s, w in ptt_rows if in_month_range(d, months)], months)
        yt_m = aggregate_platform_months([(d, s, w) for d, s, w in yt_rows if in_month_range(d, months)], months)
        fb_m = aggregate_platform_months([(d, s, w) for d, s, w in fb_rows if in_month_range(d, months)], months)

        if not any(ptt_m.values()) and not any(yt_m.values()) and not any(fb_m.values()):
            _safe_print(f"[skip] {leg}：區間內無資料")
            continue

        ev_list = None
        if events_xlsx:
            ev_list = load_events_from_xlsx(events_xlsx, leg, months) or None

        out_png = out_dir / f"{leg}_platform_monthly_v2.png"
        plot_legislator_v2(leg, months, ptt_m, yt_m, fb_m, out_png, events=ev_list)
        n_ev = len(ev_list) if ev_list else 0
        n_personal = sum(1 for _, _, k in (ev_list or []) if k == "personal")
        n_common = sum(1 for _, _, k in (ev_list or []) if k == "common")
        _safe_print(
            f"[ok] {leg} → {out_png.name}（事件：{n_ev} 筆，個人:{n_personal}、共同:{n_common}）"
        )


if __name__ == "__main__":
    main()