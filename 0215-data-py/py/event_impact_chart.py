# -*- coding: utf-8 -*-
"""
罷免輿情分析 — 事件後 14 日每日變化
觀察窗口：t ~ t+14 共 15 天，聚焦事件發生後反應
"""

import sys
import io
import re
import json
import calendar
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import warnings
warnings.filterwarnings('ignore', category=UserWarning, module='matplotlib')
import matplotlib.pyplot as plt
from pathlib import Path
from dataclasses import dataclass, field
from multiprocessing import Pool, cpu_count

if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')


@dataclass(frozen=True)
class Config:
    BASE: Path = field(default_factory=lambda: Path(__file__).resolve().parent)
    DATA_BASE: Path = field(default_factory=lambda: Path(__file__).resolve().parent.parent.parent / 'labeled')
    OUT_BASE: Path = field(default_factory=lambda: Path(__file__).resolve().parent.parent.parent / 'outputs' / 'event_charts')
    EXCEL_PATH: Path = field(default_factory=lambda: Path(__file__).resolve().parent.parent.parent / 'config' / '2025大罷免.xlsx')
    WINDOW_BEFORE: int = 0
    WINDOW_AFTER: int = 14
    DATA_DAYS: int = 240
    MIN_VOLUME_THRESHOLD: int = 10
    MIN_PEOPLE_THRESHOLD: int = 10
    ZERO_STREAK_THRESHOLD: int = 7
    ZERO_DATA_START: str = '2025-01-01'
    ZERO_DATA_END: str = '2025-08-31'


CFG = Config()

BASE = CFG.BASE
DATA_BASE = CFG.DATA_BASE
DATA_SOURCES = {'yt': DATA_BASE / 'yt', 'fb': DATA_BASE / 'fb', 'ptt': DATA_BASE / 'ptt'}
OUT_BASE = CFG.OUT_BASE
EXCEL_PATH = CFG.EXCEL_PATH
WINDOW_BEFORE = CFG.WINDOW_BEFORE
WINDOW_AFTER = CFG.WINDOW_AFTER
DATA_DAYS = CFG.DATA_DAYS
MIN_VOLUME_THRESHOLD = CFG.MIN_VOLUME_THRESHOLD
MIN_PEOPLE_THRESHOLD = CFG.MIN_PEOPLE_THRESHOLD

# ── 字體與配色 ──
plt.rcParams['font.family'] = ['Microsoft JhengHei', 'MingLiU', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False
plt.rcParams['font.size'] = 12
plt.rcParams['axes.titlesize'] = 18
plt.rcParams['axes.labelsize'] = 14

POS_MAIN = '#2E7D32'
POS_AREA = '#A5D6A7'
BAR_POS  = '#81C784'
NEG_MAIN = '#C62828'
NEG_AREA = '#EF9A9A'
BAR_NEG  = '#E57373'
EVENT_LINE = '#FF6F00'
COMMON_LINE = '#9E9E9E'

COLS = ['POS_COUNT', 'NEG_COUNT', 'POS_WEIGHTED', 'NEG_WEIGHTED']

EVENT_TYPE_LIABO = {'加薪', '發錢', '普發', '紀念日', '放假', '現金', '軍人待遇', '財劃法'}


class _NumpyEncoder(json.JSONEncoder):
    """支援 numpy 型別序列化"""

    def default(self, o):
        if isinstance(o, (np.integer, np.int64, np.int32)):
            return int(o)
        if isinstance(o, (np.floating, np.float64, np.float32)):
            return float(o)
        if isinstance(o, np.bool_):
            return bool(o)
        return super().default(o)
EVENT_TYPE_CONTROVERSY = {'罷免', '修惡', '缺席', '恐嚇', '變造', '提告', '黑衣人', '連署', '投票'}


def _safe_filename(s):
    return re.sub(r'[\/:*?"<>|]', '_', str(s))


def _fmt_event_date(date_str):
    """將日期字串轉為 xxxx/xx/xx 格式"""
    if not date_str:
        return ''
    try:
        ts = pd.Timestamp(date_str)
        return ts.strftime('%Y/%m/%d')
    except Exception:
        return ''


def _ensure_columns(window):
    return window.reindex(columns=COLS, fill_value=0)


def _skip_reason(total_count, window_reach) -> str | None:
    """回傳跳過原因字串，None 代表不跳過"""
    if total_count < MIN_VOLUME_THRESHOLD:
        return f"留言則數不足（{total_count} < {MIN_VOLUME_THRESHOLD}）"
    if window_reach is not None and not window_reach.empty and 'REACH' in window_reach.columns:
        reach_sum = float(window_reach['REACH'].sum())
        if reach_sum < MIN_PEOPLE_THRESHOLD:
            return f"參與人數不足（{reach_sum:.0f} < {MIN_PEOPLE_THRESHOLD}）"
    return None


def _should_skip_event_chart(total_count, window_reach):
    """相容包裝：回傳 (是否跳過, 原因或None)"""
    reason = _skip_reason(total_count, window_reach)
    return (reason is not None, reason)


def _fmt_int(v):
    """強制顯示整數"""
    return f"{int(v):,}"

def _fmt_weight(v):
    """一律顯示完整數字（千分位）"""
    return f"{int(v):,}"


def calculate_event_strength(window_data, all_time_daily_avg):
    """
    聲量強度 I = 事件期間日均留言數 / 全期日均留言數（全期約 DATA_DAYS 日）
    I>1 高於平均；I>2 具顯著影響力
    """
    if all_time_daily_avg <= 0:
        return 0.0
    event_total = window_data['POS_COUNT'].sum() + window_data['NEG_COUNT'].sum()
    window_days = max(1, len(window_data))
    event_daily_avg = event_total / window_days
    return event_daily_avg / all_time_daily_avg


def calculate_reach_index(window_reach, all_time_daily_reach):
    """
    參與廣度 R = 事件期間日均人數 / 全期日均人數
    R>1 高於平均；R>2 跨出同溫層
    """
    if all_time_daily_reach <= 0:
        return 0.0
    event_total = window_reach['REACH'].sum()
    window_days = max(1, len(window_reach))
    event_daily_avg = event_total / window_days
    return event_daily_avg / all_time_daily_reach


def calculate_event_sentiment_impact(window_data):
    """
    情緒偏向 P = (POS - NEG) / (POS + NEG)，範圍 -1 ~ 1
    P>0 正面佔優，P<0 負面佔優
    """
    pos = window_data['POS_COUNT'].sum()
    neg = window_data['NEG_COUNT'].sum()
    total = pos + neg
    if total <= 0:
        return 0.0
    return (pos - neg) / total


def _classify_event_color(event_name):
    """民生利多→綠，爭議→紅，預設灰"""
    for kw in EVENT_TYPE_LIABO:
        if kw in event_name:
            return '#2E7D32'
    for kw in EVENT_TYPE_CONTROVERSY:
        if kw in event_name:
            return '#C62828'
    return COMMON_LINE


# ── 繪圖核心 ──

def plot_precise_15pts_chart(ax1, window_data, name, leg_name, event_date=None, all_time_daily_avg=None, all_time_daily_reach=None, window_reach=None):
    if window_data is None or window_data.empty:
        ax1.text(0.5, 0.5, "該期間無數據", ha='center')
        return False

    ax2 = ax1.twinx()
    n = len(window_data)
    x = list(range(n))

    # 數據提取
    pos_day = window_data['POS_COUNT'].values
    neg_day = window_data['NEG_COUNT'].values
    pos_c_cum = window_data['POS_COUNT'].cumsum().values
    neg_c_cum = window_data['NEG_COUNT'].cumsum().values
    pos_w_cum = window_data['POS_WEIGHTED'].cumsum().values
    neg_w_cum = window_data['NEG_WEIGHTED'].cumsum().values

    # 1. 第一層：當日統計長條 (左軸)，alpha 0.3 避免遮擋累積線
    ax1.bar(x, pos_day, color=BAR_POS, alpha=0.3, label='日：正面則數', zorder=1)
    ax1.bar(x, neg_day, bottom=pos_day, color=BAR_NEG, alpha=0.3, label='日：負面則數', zorder=1)

    for i in range(n):
        total = pos_day[i] + neg_day[i]
        if pos_day[i] > 0:
            ax1.text(i, pos_day[i]/2, _fmt_int(pos_day[i]), ha='center', va='center', fontsize=12, color='#1B5E20', fontweight='bold')
        if neg_day[i] > 0:
            ax1.text(i, pos_day[i] + neg_day[i]/2, _fmt_int(neg_day[i]), ha='center', va='center', fontsize=12, color='#7F0000', fontweight='bold')
        if total > 0:
            ax1.text(i, total, f"計:{_fmt_int(total)}", ha='center', va='bottom', fontsize=13, color='#333', fontweight='black')

    # 2. 第二、三層：累積線與加權陰影 (右軸)，zorder 較高確保在 Bar 之上
    ax2.plot(x, pos_c_cum, color=POS_MAIN, linewidth=2, marker='o', markersize=4, label='累計正面留言', zorder=20)
    ax2.fill_between(x, pos_c_cum, pos_w_cum, color=POS_AREA, alpha=0.4, label='正面按讚加權(隱性)', zorder=5)
    ax2.plot(x, neg_c_cum, color=NEG_MAIN, linewidth=2, marker='s', markersize=4, label='累計負面留言', zorder=20)
    ax2.fill_between(x, neg_c_cum, neg_w_cum, color=NEG_AREA, alpha=0.4, label='負面按讚加權(隱性)', zorder=5)

    y2_max = max(pos_w_cum.max(), neg_w_cum.max(), 1)
    bbox = dict(boxstyle='round,pad=0.06', facecolor='white', alpha=0.85, edgecolor='none')

    for i in range(n):
        pc, pw = pos_c_cum[i], pos_w_cum[i]
        nc, nw = neg_c_cum[i], neg_w_cum[i]
        ax2.annotate(_fmt_weight(pc), xy=(i, pc), textcoords='offset points', xytext=(0, 3),
                     fontsize=10, color=POS_MAIN, fontweight='bold', ha='center', va='bottom', bbox=bbox)
        ax2.annotate(_fmt_weight(pw), xy=(i, pw), textcoords='offset points', xytext=(5, 0),
                     fontsize=9, color=POS_MAIN, ha='left', va='center')
        ax2.annotate(_fmt_weight(nc), xy=(i, nc), textcoords='offset points', xytext=(0, -3),
                     fontsize=10, color=NEG_MAIN, fontweight='bold', ha='center', va='top', bbox=bbox)
        ax2.annotate(_fmt_weight(nw), xy=(i, nw), textcoords='offset points', xytext=(5, 0),
                     fontsize=9, color=NEG_MAIN, ha='left', va='center')

    # 3b. 輿情品質看板
    scoreboard_lines = []
    if all_time_daily_avg is not None and all_time_daily_avg > 0:
        I = calculate_event_strength(window_data, all_time_daily_avg)
        scoreboard_lines.append(f'I = {I:.2f}')
    if all_time_daily_reach is not None and window_reach is not None and all_time_daily_reach > 0 and 'REACH' in window_reach.columns:
        R = calculate_reach_index(window_reach, all_time_daily_reach)
        scoreboard_lines.append(f'R = {R:.2f}')
    P = calculate_event_sentiment_impact(window_data)
    scoreboard_lines.append(f'P = {P:.2f}')

    # 4. 事件指示線
    ax1.axvline(0, color=EVENT_LINE, linestyle='--', linewidth=2, zorder=15)
    ax1.text(0, ax1.get_ylim()[1]*0.95, ' 事件日', color=EVENT_LINE, fontweight='bold', ha='left')

    # 4b. 波峰註解：標註最高點當日與 Sentiment Ratio
    daily_total = pos_day + neg_day
    peak_idx = int(daily_total.argmax())
    if daily_total[peak_idx] > 0:
        pos_p, neg_p = pos_day[peak_idx], neg_day[peak_idx]
        sr = (pos_p - neg_p) / (pos_p + neg_p) if (pos_p + neg_p) > 0 else 0
        ax2.annotate(f'+{peak_idx}d 峰\nP={sr:.2f}', xy=(peak_idx, pos_c_cum[peak_idx] + neg_c_cum[peak_idx]),
                     fontsize=9, ha='center', va='bottom', bbox=dict(facecolor='#FFFDE7', edgecolor='#F57F17'),
                     zorder=25)

    # 5. 修飾
    date_fmt = _fmt_event_date(event_date)
    title_suffix = f' ({date_fmt})' if date_fmt else ''
    ax1.set_title(f'【{leg_name}】{name}{title_suffix} — 事件後14日每日變化', fontsize=20, pad=35)
    ax1.set_ylabel('當日發言則數 (Bar)', fontsize=20)
    ax2.set_ylabel('累積影響力 (實線:留言 | 陰影:按讚)', fontsize=20)
    ax1.tick_params(axis='both', labelsize=14)
    ax2.tick_params(axis='y', labelsize=16)
    ax1.set_xticks(x)
    ax1.set_xticklabels([f'+{i}d' for i in x])

    h1, l1 = ax1.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax1.legend(h1 + h2, l1 + l2, loc='upper center', fontsize=15, ncol=3, framealpha=0.9, bbox_to_anchor=(0.5, -0.12))

    ax1.grid(axis='y', alpha=0.15)
    ax2.set_ylim(0, y2_max * 1.5)

    if scoreboard_lines:
        fig = ax1.get_figure()
        fig.subplots_adjust(bottom=0.28)
        sb = '  |  '.join(scoreboard_lines)
        line1 = f'【輿情品質看板】  {sb}'
        line2 = f'I（聲量強度）= 事件期間日均留言數 ÷ {DATA_DAYS}日日均   |   R（參與廣度）= 事件期間日均不重複人數 ÷ {DATA_DAYS}日日均   |   I,R>1 高於平均　I,R>2 顯著'
        fig.text(0.5, 0.14, line1, transform=fig.transFigure, fontsize=20, fontweight='bold', ha='center', va='center',
                 bbox=dict(facecolor='#FFF9C4', alpha=0.96, edgecolor='#E65100', linewidth=2))
        fig.text(0.5, 0.06, line2, transform=fig.transFigure, fontsize=20, ha='center', va='center', style='italic')
    return True

# ── 資料載入與主程式 (簡略顯示關鍵部分) ─────────────────────────

def prepare_daily_data(df):
    like_col = '按讚數' if '按讚數' in df.columns else '總按讚數'
    df = df.copy()
    df['weighted_score'] = 1 + df.get(like_col, 0).fillna(0).astype(float)
    df = df[df['情感標籤'].isin(['POSITIVE', 'NEGATIVE'])]
    if df.empty: return None
    grp = df.groupby([df['日期'].dt.normalize(), '情感標籤'])
    daily_count = grp.size().unstack(fill_value=0)
    daily_weighted = grp['weighted_score'].sum().unstack(fill_value=0)
    for col in ['POSITIVE', 'NEGATIVE']:
        if col not in daily_count.columns: daily_count[col] = 0
        if col not in daily_weighted.columns: daily_weighted[col] = 0.0
    return pd.DataFrame({
        'POS_COUNT': daily_count['POSITIVE'],
        'NEG_COUNT': daily_count['NEGATIVE'],
        'POS_WEIGHTED': daily_weighted['POSITIVE'],
        'NEG_WEIGHTED': daily_weighted['NEGATIVE'],
    }).fillna(0)



def _fmt(v):
    if v >= 10000: return f'{v/10000:.1f}萬'
    if v >= 1000: return f'{v/1000:.1f}k'
    return str(int(v)) if v == int(v) else f'{v:.1f}'


# ── 整合圖繪製函數 ──
def plot_combined_timeline(ax1, daily_df, start_ts, end_ts, personal_events, common_events, leg_name):
    idx = pd.date_range(start_ts, end_ts, freq='D')
    window = daily_df.reindex(idx).fillna(0)
    window = _ensure_columns(window)
    if window.empty:
        return False

    ax2 = ax1.twinx()
    n = len(window)
    x = list(range(n))
    pos_day = window['POS_COUNT'].values
    neg_day = window['NEG_COUNT'].values
    pos_c_cum = window['POS_COUNT'].cumsum().values
    neg_c_cum = window['NEG_COUNT'].cumsum().values
    pos_w_cum = window['POS_WEIGHTED'].cumsum().values
    neg_w_cum = window['NEG_WEIGHTED'].cumsum().values

    ax1.bar(x, pos_day, color=BAR_POS, alpha=0.6, label='日：正面則數')
    ax1.bar(x, neg_day, bottom=pos_day, color=BAR_NEG, alpha=0.6, label='日：負面則數')

    y_bar_max = max(pos_day + neg_day) if any(pos_day + neg_day) else 1
    for i in range(n):
        total = pos_day[i] + neg_day[i]
        if total > y_bar_max * 0.03:
            ax1.text(i, total, f"計:{_fmt_int(total)}", ha='center', va='bottom', fontsize=9, color='#333', fontweight='bold')

    ax2.plot(x, pos_c_cum, color=POS_MAIN, linewidth=2, marker='o', markersize=3, label='累計正面留言')
    ax2.fill_between(x, pos_c_cum, pos_w_cum, color=POS_AREA, alpha=0.4, label='正面按讚加權(隱性)')
    ax2.plot(x, neg_c_cum, color=NEG_MAIN, linewidth=2, marker='s', markersize=3, label='累計負面留言')
    ax2.fill_between(x, neg_c_cum, neg_w_cum, color=NEG_AREA, alpha=0.4, label='負面按讚加權(隱性)')

    date_to_x = {d.date(): i for i, d in enumerate(window.index)}
    y2_max = max(pos_w_cum.max(), neg_w_cum.max(), 1)
    ax2.set_ylim(0, y2_max * 1.15)
    bbox = dict(boxstyle='round,pad=0.04', facecolor='white', alpha=0.85, edgecolor='none')

    step = max(1, n // 15)
    for i in range(0, n, step):
        ax2.annotate(_fmt_weight(pos_c_cum[i]), xy=(i, pos_c_cum[i]), textcoords='offset points', xytext=(0, 3),
                     fontsize=8, color=POS_MAIN, fontweight='bold', ha='center', va='bottom', bbox=bbox)
        ax2.annotate(_fmt_weight(neg_c_cum[i]), xy=(i, neg_c_cum[i]), textcoords='offset points', xytext=(0, -3),
                     fontsize=8, color=NEG_MAIN, fontweight='bold', ha='center', va='top', bbox=bbox)

    common_set = set((ev_name, ev_date) for ev_name, ev_date in common_events)
    for ev_idx, (name, date_str) in enumerate(personal_events + common_events):
        d = pd.Timestamp(date_str).date()
        if d in date_to_x:
            xi = date_to_x[d]
            is_common = (name, date_str) in common_set
            color = _classify_event_color(name) if is_common else EVENT_LINE
            linestyle = ':' if is_common else '--'
            ax1.axvline(xi, color=color, linestyle=linestyle, linewidth=2, zorder=10)
            y_pos = y2_max * (0.88 if ev_idx % 2 == 0 else 0.78)
            tag = f"{'共:' if is_common else ''}{name[:8]}"
            ax2.text(xi, y_pos, tag, fontsize=10, color=color, rotation=90, fontweight='bold',
                     bbox=dict(facecolor='white', alpha=0.85, edgecolor=color))
            ax2.annotate(f'留:{_fmt_weight(pos_c_cum[xi])} 權:{_fmt_weight(pos_w_cum[xi])}', xy=(xi, pos_w_cum[xi]),
                         textcoords='offset points', xytext=(5, 2), fontsize=8, color=POS_MAIN, ha='left', va='bottom')
            ax2.annotate(f'留:{_fmt_weight(neg_c_cum[xi])} 權:{_fmt_weight(neg_w_cum[xi])}', xy=(xi, neg_c_cum[xi]),
                         textcoords='offset points', xytext=(5, -2), fontsize=8, color=NEG_MAIN, ha='left', va='top')

    ax1.set_title(f'【{leg_name}】全期輿情：留言累積 vs 按讚加權', fontsize=18, pad=25)
    ax1.set_ylabel('當日發言則數 (Bar)', fontsize=14)
    ax2.set_ylabel('累積影響力 (實線:留言 | 陰影:按讚)', fontsize=14)
    ax1.tick_params(axis='both', labelsize=11)
    ax2.tick_params(axis='y', labelsize=11)
    xticks = list(range(0, n, max(1, n // 12)))
    if n - 1 not in xticks:
        xticks.append(n - 1)
    ax1.set_xticks(xticks)
    ax1.set_xticklabels([window.index[i].strftime('%m/%d') for i in xticks])
    h1, l1 = ax1.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax1.legend(h1 + h2, l1 + l2, loc='upper center', fontsize=10, ncol=3, framealpha=0.9, bbox_to_anchor=(0.5, -0.08))
    ax1.grid(axis='y', alpha=0.15)
    return True


# --- 剩餘資料處理 logic 與之前相同 ---


def _extract_date(text):
    if pd.isna(text):
        return None
    s = str(text).strip()
    m = re.search(r'(\d{4})[/\-](\d{1,2})[/\-](\d{1,2})', s)
    if m:
        y, m1, d = m.groups()
        if y == '2026':
            y = '2025'
        return f"{y}-{int(m1):02d}-{int(d):02d}"
    m2 = re.search(r'(\d{1,2})月(\d{1,2})日', s)
    if m2:
        m1, d = m2.groups()
        return f"2025-{int(m1):02d}-{int(d):02d}"
    if hasattr(text, 'strftime'):
        try:
            return text.strftime('%Y-%m-%d')
        except Exception:
            pass
    return None


def _is_valid_event_name(name):
    if not name or str(name).strip() in ('', 'nan'):
        return False
    s = str(name).strip()
    if re.match(r'^\d{4}[-/]\d{1,2}[-/]\d{1,2}(\s+\d{1,2}:\d{1,2}(:\d{1,2})?)?$', s):
        return False
    return len(s) >= 2


def _parse_row_to_event(row, col_date=0, col_name=1):
    if '日期' in row.index and '事件名稱' in row.index:
        cell = row.get('日期')
        name_cell = row.get('事件名稱')
    else:
        cell = row.iloc[col_date] if len(row) > col_date else None
        name_cell = row.iloc[col_name] if len(row) > col_name else None
    date_val = _extract_date(cell)
    if not date_val:
        return None
    name = str(name_cell).strip() if pd.notna(name_cell) else ''
    name = (name or str(cell).strip())
    name = re.sub(r'\s*\([^)]*\)\s*$', '', name).strip()
    if not name or name == 'nan':
        name = '事件'
    if len(name) > 50:
        name = name[:50]
    if not _is_valid_event_name(name):
        return None
    return (name, date_val)


def _parse_row_to_event_skip_header(row):
    if '日期' in row.index:
        if str(row.get('日期', '')).strip() == '日期':
            return None
    return _parse_row_to_event(row, 0, 1)


def load_common_events():
    events = []
    if not EXCEL_PATH.exists():
        return events
    try:
        xl = pd.ExcelFile(EXCEL_PATH, engine='openpyxl')
        if '共同事件' not in xl.sheet_names:
            return events
        df = pd.read_excel(xl, sheet_name='共同事件', header=0)
        if '日期' not in df.columns or '事件名稱' not in df.columns:
            df = pd.read_excel(xl, sheet_name='共同事件', header=None)
        for _, row in df.iterrows():
            ev = _parse_row_to_event_skip_header(row) if '日期' in row.index else _parse_row_to_event(row, 0, 1)
            if ev:
                events.append(ev)
    except Exception:
        pass
    return sorted(events, key=lambda t: t[1])


def load_legislator_events(leg, xl=None):
    events = []
    try:
        if xl is None:
            xl = pd.ExcelFile(EXCEL_PATH, engine='openpyxl')
        sheet = None
        for s in xl.sheet_names:
            if s.strip() == leg:
                sheet = s
                break
        if not sheet:
            return events
        df = pd.read_excel(xl, sheet_name=sheet, header=0)
        if '日期' not in df.columns or '事件名稱' not in df.columns:
            df = pd.read_excel(xl, sheet_name=sheet, header=None)
        for _, row in df.iterrows():
            ev = _parse_row_to_event_skip_header(row) if '日期' in row.index else _parse_row_to_event(row, 0, 1)
            if ev:
                events.append(ev)
    except Exception:
        pass
    return sorted(events, key=lambda t: t[1])


def get_legislators_from_data(source):
    """從指定來源 (yt/fb) 取得立委名單"""
    data_dir = DATA_SOURCES.get(source)
    if not data_dir or not data_dir.exists():
        return []
    exclude = {'excel_structure'}
    return sorted(p.stem for p in data_dir.glob('*.json') if p.stem not in exclude)


def _ptt_tag_to_sentiment(tag):
    """PTT comment_tag: 推→POSITIVE, 噓→NEGATIVE, →→None(略過)"""
    if not tag:
        return None
    t = str(tag).strip()
    if '推' in t:
        return 'POSITIVE'
    if '噓' in t:
        return 'NEGATIVE'
    return None


def _extract_date_from_content(content):
    """從 整合留言內容 擷取第一筆 [YYYY-MM-DD]"""
    if not content:
        return None
    m = re.search(r'\[(\d{4})-(\d{1,2})-(\d{1,2})\]', str(content))
    if m:
        y, m1, d = m.groups()
        return f"{y}-{int(m1):02d}-{int(d):02d}"
    return None


def load_legislator_data_ptt(leg, data_dir, expand_for_volume=True):
    """
    支援兩種 PTT 格式：
    1. 彙總格式（與 yt/fb 同）：使用者、情感標籤、整合留言內容、總留言數；日期取自 整合留言內容 的 [YYYY-MM-DD]
    2. 原始留言格式：comment_author, comment_date, comment_tag；推/噓→情感
    """
    json_path = data_dir / f'{leg}.json'
    if not json_path.exists():
        return None
    with open(json_path, 'r', encoding='utf-8') as f:
        records = json.load(f)
    if not isinstance(records, list):
        return None

    first = records[0] if records else {}
    use_aggregated = isinstance(first, dict) and first.get('情感標籤') in ('POSITIVE', 'NEGATIVE')

    rows = []
    seen_user_date = set()
    for r in records:
        if not isinstance(r, dict):
            continue
        if use_aggregated:
            sent = r.get('情感標籤', '')
            if sent not in ('POSITIVE', 'NEGATIVE'):
                continue
            date_str = r.get('日期') or _extract_date_from_content(r.get('整合留言內容', ''))
            if not date_str:
                continue
            n = max(1, int(r.get('總留言數', 1)))
            likes = float(r.get('總按讚數', 0) or 0)
            user = r.get('使用者', '')
            if expand_for_volume:
                for _ in range(n):
                    rows.append({'日期': date_str, '情感標籤': sent, '按讚數': likes / n})
            else:
                uid = (date_str, user)
                if uid in seen_user_date:
                    continue
                seen_user_date.add(uid)
                rows.append({'日期': date_str, '情感標籤': sent, '按讚數': likes})
        else:
            sent = _ptt_tag_to_sentiment(r.get('comment_tag', ''))
            if sent is None:
                continue
            raw_date = r.get('comment_date', '')
            date_str = raw_date[:10] if raw_date and len(raw_date) >= 10 else ''
            if not date_str:
                continue
            weight = 1.5 if sent == 'POSITIVE' else 0.5
            if expand_for_volume:
                rows.append({'日期': date_str, '情感標籤': sent, '按讚數': weight - 1})
            else:
                uid = (date_str, r.get('comment_author', ''))
                if uid in seen_user_date:
                    continue
                seen_user_date.add(uid)
                rows.append({'日期': date_str, '情感標籤': sent, '按讚數': weight - 1})
    if not rows:
        return None
    df = pd.DataFrame(rows)
    df['日期'] = pd.to_datetime(df['日期'], errors='coerce')
    df = df.dropna(subset=['日期'])
    return df


def load_legislator_data(leg, data_dir, expand_for_volume=True, source='yt'):
    """
    yt/fb: 使用 情感標籤、總留言數、總按讚數
    ptt: 使用 load_legislator_data_ptt（comment_tag 推/噓 → 情感）
    """
    if source == 'ptt':
        return load_legislator_data_ptt(leg, data_dir, expand_for_volume)
    json_path = data_dir / f'{leg}.json'
    if not json_path.exists():
        return None
    with open(json_path, 'r', encoding='utf-8') as f:
        records = json.load(f)
    if not isinstance(records, list):
        return None
    rows = []
    for r in records:
        if not isinstance(r, dict):
            continue
        sent = r.get('情感標籤', '')
        if sent not in ('POSITIVE', 'NEGATIVE'):
            continue
        n = max(1, int(r.get('總留言數', 1)))
        likes = float(r.get('總按讚數', 0) or 0)
        date_str = r.get('日期', '')
        if expand_for_volume:
            for _ in range(n):
                rows.append({'日期': date_str, '情感標籤': sent, '按讚數': likes / n})
        else:
            rows.append({'日期': date_str, '情感標籤': sent, '按讚數': likes})
    if not rows:
        return None
    df = pd.DataFrame(rows)
    df['日期'] = pd.to_datetime(df['日期'], errors='coerce')
    df = df.dropna(subset=['日期'])
    return df


def prepare_daily_reach(df):
    """依日期彙總不重複人數（1 人 = 1，不論留言幾則）"""
    if df is None or df.empty:
        return None
    df = df[df['情感標籤'].isin(['POSITIVE', 'NEGATIVE'])].copy()
    if df.empty:
        return None
    daily = df.groupby(df['日期'].dt.normalize()).size()
    return pd.DataFrame({'REACH': daily}).fillna(0)


def _process_single_leg(leg, common_events, source, global_start=None, global_end=None):
    try:
        return _process_single_leg_impl(leg, common_events, source, global_start, global_end)
    except Exception as e:
        print(f"  [ERR] {source}/{leg}: {e}")
        return [], {}, [], None


def _wrap_leg_task(args):
    leg, ce, source, g_start, g_end = args
    return leg, _process_single_leg(leg, ce, source, g_start, g_end)


def _detect_zero_data_periods(daily_df, global_start, global_end, streak_threshold=7):
    """偵測立委在分析期內的零數據：整月為零 + 連續 streak_threshold 天以上為零"""
    if daily_df is None or daily_df.empty or global_start is None or global_end is None:
        return None
    try:
        full_range = pd.date_range(global_start.normalize(), global_end.normalize(), freq='D')
        window = daily_df.reindex(full_range).fillna(0)
        window = _ensure_columns(window)
        daily_total = (window['POS_COUNT'] + window['NEG_COUNT']).reindex(full_range, fill_value=0)
        zero_months = []
        monthly = daily_total.resample('ME').sum()
        for ts, val in monthly.items():
            if val == 0 and global_start <= ts <= global_end:
                zero_months.append(ts.strftime('%Y-%m'))
        zero_dates = list(full_range[daily_total.values == 0])
        ranges = []
        i = 0
        while i < len(zero_dates):
            start = zero_dates[i]
            while i + 1 < len(zero_dates) and (zero_dates[i + 1] - zero_dates[i]).days == 1:
                i += 1
            end = zero_dates[i]
            n_days = (end - start).days + 1
            if n_days >= streak_threshold:
                ranges.append(f"{start.strftime('%Y-%m-%d')}~{end.strftime('%Y-%m-%d')}" if start != end else start.strftime('%Y-%m-%d'))
            i += 1
        return {'zero_months': zero_months, 'zero_day_ranges': ranges}
    except Exception:
        return None


def detect_zero_gaps(daily_df: pd.DataFrame, leg: str, streak_threshold: int | None = None) -> list[dict]:
    """偵測零數據區間：整月為零 + 連續 N 天為零。回傳 [{'leg','type','period','days'}, ...]"""
    gaps = []
    if daily_df is None or daily_df.empty:
        return gaps
    try:
        full_range = pd.date_range(daily_df.index.min(), daily_df.index.max(), freq='D')
        daily_total = (daily_df['POS_COUNT'] + daily_df['NEG_COUNT']).reindex(full_range, fill_value=0)
        streak_thresh = streak_threshold if streak_threshold is not None else getattr(CFG, 'ZERO_STREAK_THRESHOLD', 7)
        monthly = daily_total.resample('ME').sum()
        for ts, val in monthly.items():
            if val == 0:
                n_days = calendar.monthrange(ts.year, ts.month)[1]
                gaps.append({'leg': leg, 'type': '整月零數據', 'period': ts.strftime('%Y-%m'), 'days': n_days})
        streak, streak_start = 0, None
        for date, val in daily_total.items():
            if val == 0:
                if streak == 0:
                    streak_start = date
                streak += 1
            else:
                if streak >= streak_thresh:
                    end_date = date - pd.Timedelta(days=1)
                    gaps.append({'leg': leg, 'type': '連續零數據', 'period': f"{streak_start.date()}～{end_date.date()}", 'days': streak})
                streak = 0
        if streak >= streak_thresh:
            gaps.append({'leg': leg, 'type': '連續零數據', 'period': f"{streak_start.date()}～{full_range[-1].date()}", 'days': streak})
    except Exception:
        pass
    return gaps


class LegislatorProcessor:
    """單一立委處理器，統一 sequential / parallel 共用的處理邏輯"""

    def __init__(self, leg, source, common_events, global_start=None, global_end=None, xl=None):
        self.leg = leg
        self.source = source
        self.common_events = common_events
        self.global_start = global_start
        self.global_end = global_end
        self.xl = xl
        self.data_dir = DATA_SOURCES[source]
        self.out_dir = OUT_BASE / source
        self.event_stats = []
        self.cache_entries = {}
        self.skipped_events = []
        self.daily_df = None
        self.daily_reach = None
        self.all_time_daily_avg = 0.0
        self.all_time_daily_reach = 0.0
        self.personal_events = []

    def _load_data(self):
        raw_df = load_legislator_data(self.leg, self.data_dir, source=self.source)
        if raw_df is None:
            return False
        self.daily_df = prepare_daily_data(raw_df)
        if self.daily_df is None:
            return False
        raw_reach = load_legislator_data(self.leg, self.data_dir, expand_for_volume=False, source=self.source)
        self.daily_reach = prepare_daily_reach(raw_reach) if raw_reach is not None else None
        all_time_total = self.daily_df['POS_COUNT'].sum() + self.daily_df['NEG_COUNT'].sum()
        actual_days = max(1, len(self.daily_df))
        self.all_time_daily_avg = all_time_total / actual_days if all_time_total > 0 else 0.0
        reach_total = self.daily_reach['REACH'].sum() if self.daily_reach is not None and not self.daily_reach.empty else 0
        self.all_time_daily_reach = reach_total / actual_days if reach_total > 0 else 0.0
        self.personal_events = load_legislator_events(self.leg, self.xl)
        return True

    def _emit_event_chart(self, name, date_str, is_common):
        pivot = pd.Timestamp(date_str)
        date_range = pd.date_range(pivot - pd.Timedelta(days=WINDOW_BEFORE), pivot + pd.Timedelta(days=WINDOW_AFTER))
        window = _ensure_columns(self.daily_df.reindex(date_range).fillna(0))
        window_reach = None
        if self.daily_reach is not None and not self.daily_reach.empty:
            wr = self.daily_reach.reindex(date_range).fillna(0).reindex(columns=['REACH'], fill_value=0)
            window_reach = wr
        total_count = int(window['POS_COUNT'].sum() + window['NEG_COUNT'].sum())
        reach_sum = float(window_reach['REACH'].sum()) if window_reach is not None and not window_reach.empty and 'REACH' in window_reach.columns else 0
        reason = _skip_reason(total_count, window_reach)
        if reason:
            I = calculate_event_strength(window, self.all_time_daily_avg)
            R = calculate_reach_index(window_reach, self.all_time_daily_reach) if window_reach is not None and self.all_time_daily_reach > 0 else 0.0
            self.skipped_events.append({
                'source': self.source, 'leg': self.leg, 'event_name': name, 'event_date': date_str,
                'is_common': is_common, 'skip_reason': reason, 'total_count': total_count, 'reach_sum': reach_sum,
                'I': round(I, 2), 'R': round(R, 2)
            })
            return
        leg_out = self.out_dir / _safe_filename(self.leg)
        leg_out.mkdir(parents=True, exist_ok=True)
        suffix = '_共同' if is_common else ''
        fname = f"{_safe_filename(name)}{suffix}_三層分析.png"
        fig, ax = plt.subplots(figsize=(26, 14))
        ok = plot_precise_15pts_chart(
            ax, window, name, self.leg, event_date=date_str,
            all_time_daily_avg=self.all_time_daily_avg, all_time_daily_reach=self.all_time_daily_reach,
            window_reach=window_reach
        )
        if ok:
            fig.subplots_adjust(bottom=0.28)
            fig.savefig(leg_out / fname, dpi=150, bbox_inches='tight')
            I = calculate_event_strength(window, self.all_time_daily_avg)
            R = calculate_reach_index(window_reach, self.all_time_daily_reach) if window_reach is not None and self.all_time_daily_reach > 0 else 0.0
            P = round(calculate_event_sentiment_impact(window), 2)
            self.event_stats.append({
                'leg': self.leg, 'event_name': name, 'date_str': date_str, 'is_common': is_common,
                'total_count': total_count, 'I': round(I, 2), 'R': round(R, 2), 'P': P
            })
            if is_common:
                key = (name, date_str)
                self.cache_entries[key] = {self.leg: self.daily_df}
        plt.close(fig)

    def run(self):
        if not self._load_data():
            return self.event_stats, self.cache_entries, self.skipped_events, None
        leg_out = self.out_dir / _safe_filename(self.leg)
        leg_out.mkdir(parents=True, exist_ok=True)
        for name, date_str in self.personal_events:
            self._emit_event_chart(name, date_str, is_common=False)
        for name, date_str in self.common_events:
            self._emit_event_chart(name, date_str, is_common=True)
        zero_data_info = None
        zd_start = pd.Timestamp(getattr(CFG, 'ZERO_DATA_START', '2025-01-01'))
        zd_end = pd.Timestamp(getattr(CFG, 'ZERO_DATA_END', '2025-08-31'))
        zd = _detect_zero_data_periods(self.daily_df, zd_start, zd_end)
        if zd:
            zero_data_info = {'leg': self.leg, 'zero_months': zd['zero_months'], 'zero_day_ranges': zd['zero_day_ranges']}
        if not self.personal_events and not self.common_events:
            return self.event_stats, self.cache_entries, self.skipped_events, zero_data_info
        dates = [pd.Timestamp(d) for _, d in (self.personal_events or self.common_events)]
        start_ts = min(dates) - pd.Timedelta(days=WINDOW_BEFORE)
        end_ts = max(dates) + pd.Timedelta(days=WINDOW_AFTER)
        fig, ax = plt.subplots(figsize=(24, 10))
        if plot_combined_timeline(ax, self.daily_df, start_ts, end_ts, self.personal_events, self.common_events, self.leg):
            fig.subplots_adjust(bottom=0.15)
            fig.savefig(leg_out / "整合三層.png", dpi=120, bbox_inches='tight')
        plt.close(fig)
        return self.event_stats, self.cache_entries, self.skipped_events, zero_data_info


def _process_single_leg_impl(leg, common_events, source, global_start=None, global_end=None):
    proc = LegislatorProcessor(leg, source, common_events, global_start, global_end)
    return proc.run()



def _df_rename_cols(df, col_map):
    return df.rename(columns={k: v for k, v in col_map.items() if k in df.columns})


EXCEL_COL_RENAME = {
    'leg': '立委',
    'event_name': '事件名稱',
    'date_str': '事件日期',
    'total_count': '留言總則數',
    'event_date': '事件日期',
    'source': '資料來源',
    'is_common': '是否共同事件',
    'skip_reason': '跳過原因',
    'reach_sum': '事件窗內留言人數',
    'I': '聲量強度(I)',
    'R': '參與廣度(R)',
    'P': '情緒偏向(P)',
    '跨出同溫層': '是否跨出同溫層',
}

GLOSSARY_ROWS = [
    ['名詞', '白話說明'],
    ['聲量強度 I', '事件期間日均留言數 ÷ 全期日均。>1 高於平均，>2 具顯著影響'],
    ['參與廣度 R', '事件期間日均「不重複留言人數」÷ 全期日均人數。>1 高於平均，>2 可能跨出同溫層'],
    ['情緒偏向 P', '(正面-負面)÷總和，範圍 -1~1。負值表負面輿情較多'],
    ['跨出同溫層', 'R > I×1.2，表示參與人數比例高於聲量比例'],
    ['零數據區間', '分析窗內，該立委當日正面+負面留言合計=0。整月為零或連續≥7天為零才列入'],
    ['', ''],
    ['【各工作表欄位說明】', ''],
    ['01_高聲量事件TOP20', '留言總則數前20名。立委、事件名稱、日期、該事件窗內(事件日+14天)留言則數合計'],
    ['02_事件影響力排行', '各事件下各立委的 I/R/P。事件標識=事件名_日期，立委在該事件的聲量強度、參與廣度、情緒偏向、是否跨出同溫層'],
    ['03_高風險預警', 'I>2 且 P<0：聲量顯著且輿情負面，需留意。立委、事件名稱、聲量強度、情緒偏向'],
    ['04_低關注事件', 'I<0.5：該事件對該立委留言很少。立委、事件名稱、聲量強度'],
    ['06_未達標或低關注', '類型：因門檻未製圖(留言/人數不足)或已製圖但低關注。含立委、事件、日期、跳過原因、留言總則數、參與人數、聲量強度'],
    ['07_零數據立委明細', '分析窗內整月為0或連續≥7天為0的立委。立委、分析窗日期範圍、整月無留言之月份、連續7天以上無留言之區間'],
]


def save_summary_to_excel(summary, out_dir):
    """將 summary 輸出為 Excel，欄位皆使用清楚中文"""
    excel_path = out_dir / 'summary.xlsx'
    try:
        with pd.ExcelWriter(excel_path, engine='openpyxl') as writer:
            pd.DataFrame(GLOSSARY_ROWS).to_excel(writer, sheet_name='00_名詞說明', index=False, header=False)
            df_vol = pd.DataFrame(summary.get('最高聲量圖', []))
            if not df_vol.empty:
                df_vol = _df_rename_cols(df_vol, {'leg': '立委', 'event_name': '事件名稱', 'date_str': '事件日期', 'total_count': '留言總則數'})
                df_vol.to_excel(writer, sheet_name='01_高聲量事件TOP20', index=False)
            rows = []
            for ev_key, lst in summary.get('各事件影響力排行', {}).items():
                for e in lst:
                    rows.append({'事件標識': ev_key, **e})
            if rows:
                df_imp = pd.DataFrame(rows)
                df_imp = _df_rename_cols(df_imp, EXCEL_COL_RENAME)
                df_imp.to_excel(writer, sheet_name='02_事件影響力排行', index=False)
            risk = summary.get('風險預警區', {})
            df_hr = pd.DataFrame(risk.get('高危事件') or [{'leg': '-', 'event_name': '本周期無符合條件之事件（I>2且P<0）', 'I': '-', 'P': '-'}])
            df_hr = _df_rename_cols(df_hr, {'leg': '立委', 'event_name': '事件名稱', 'I': '聲量強度(I)', 'P': '情緒偏向(P)'})
            df_hr.to_excel(writer, sheet_name='03_高風險預警（I>2且負面）', index=False)
            if risk.get('無感事件'):
                df_li = pd.DataFrame(risk['無感事件'])
                df_li = _df_rename_cols(df_li, {'leg': '立委', 'event_name': '事件名稱', 'I': '聲量強度(I)'})
                df_li.to_excel(writer, sheet_name='04_低關注事件（I<0.5）', index=False)
            skip_rows = [{'類型': '因門檻未製圖', **{k: v for k, v in s.items() if k not in ('date_str',)}, 'event_date': s.get('event_date', s.get('date_str', '')), 'I': s.get('I'), 'R': s.get('R')} for s in summary.get('跳過事件', [])]
            low_rows = [{'類型': '已製圖但低關注(I<0.5)', 'leg': s['leg'], 'event_name': s['event_name'], 'event_date': s.get('date_str', ''), 'skip_reason': '-', 'total_count': s.get('total_count', 0), 'reach_sum': 0, 'I': s['I'], 'R': s.get('R', '-')} for s in risk.get('無感事件', [])]
            df_06 = pd.DataFrame(skip_rows + low_rows) if (skip_rows or low_rows) else pd.DataFrame([{'類型': '-', 'leg': '-', 'event_name': '本周期無符合條件之事件', 'event_date': '-', 'skip_reason': '-', 'total_count': '-', 'reach_sum': '-', 'I': '-', 'R': '-'}])
            df_06 = _df_rename_cols(df_06, {'類型': '類型', 'leg': '立委', 'event_name': '事件名稱', 'event_date': '事件日期', 'skip_reason': '跳過原因', 'total_count': '留言總則數', 'reach_sum': '參與人數', 'I': '聲量強度(I)', 'R': '參與廣度(R)'})
            df_06.to_excel(writer, sheet_name='06_未達標或低關注事件', index=False)
            analysis_window = summary.get('零數據分析窗', summary.get('分析窗', ''))
            calc_note = '以每日正面+負面留言合計為準，缺日視為0。整月為零或連續≥7天為零才列入。'
            if summary.get('零數據立委'):
                zd_rows = []
                for z in summary['零數據立委']:
                    zd_rows.append({
                        '立委': z.get('leg', ''),
                        '分析窗': analysis_window,
                        '整月無留言（該月合計=0）': ', '.join(z.get('zero_months', [])) if z.get('zero_months') else '',
                        '連續7天以上無留言': ' | '.join(z.get('zero_day_ranges', []))[:800] or '',
                        '計算說明': calc_note
                    })
                pd.DataFrame(zd_rows).to_excel(writer, sheet_name='07_零數據立委明細', index=False)
            else:
                pd.DataFrame([{'立委': '-', '分析窗': analysis_window, '整月無留言（該月合計=0）': '-', '連續7天以上無留言': '-', '計算說明': calc_note + ' 本周期無符合條件之立委。'}]).to_excel(writer, sheet_name='07_零數據立委明細', index=False)
        print(f"  summary.xlsx → {excel_path}")
    except Exception as e:
        print(f"  [WARN] Excel 輸出失敗: {e}")


def plot_common_event_comparison(event_name, date_str, leg_data_dict, event_date_fmt=''):
    """繪製單一共同事件的全立委比較圖：每人一條累積線"""
    pivot = pd.Timestamp(date_str)
    start = pivot - pd.Timedelta(days=WINDOW_BEFORE)
    end = pivot + pd.Timedelta(days=WINDOW_AFTER)
    date_range = pd.date_range(start, end)
    n = len(date_range)
    x = list(range(n))

    fig, ax = plt.subplots(figsize=(24, 12))
    colors = plt.cm.tab20.colors
    plotted = 0

    for idx, (leg, daily_df) in enumerate(leg_data_dict.items()):
        window = daily_df.reindex(date_range).fillna(0)
        window = _ensure_columns(window)
        total_cum = (window['POS_COUNT'] + window['NEG_COUNT']).cumsum().values
        if total_cum.sum() == 0:
            continue
        color = colors[idx % len(colors)]
        ax.plot(x, total_cum, color=color, linewidth=2, marker='o', markersize=4, label=leg)
        ax.annotate(f'{int(total_cum[-1]):,}', xy=(n - 1, total_cum[-1]),
                    textcoords='offset points', xytext=(5, 0), fontsize=9, color=color, va='center')

    ax.axvline(0, color=EVENT_LINE, linestyle='--', linewidth=2, zorder=15)
    ax.text(0, ax.get_ylim()[1] * 0.95, ' 事件日', color=EVENT_LINE, fontweight='bold', ha='left')
    title = f'【共同事件】{event_name}'
    if event_date_fmt:
        title += f' ({event_date_fmt})'
    ax.set_title(f'{title} — 全立委累積留言比較', fontsize=18, pad=20)
    ax.set_ylabel('累積留言則數', fontsize=14)
    ax.set_xlabel('事件後天數', fontsize=14)
    ax.set_xticks(x)
    ax.set_xticklabels([f'+{i}d' for i in x])
    ax.legend(loc='upper left', fontsize=10, ncol=2)
    ax.grid(axis='y', alpha=0.2)
    plt.tight_layout()
    return fig


def main(legislators=None, parallel=True, sources=None):
    common_events = load_common_events()
    sources = sources or ['yt', 'fb', 'ptt']

    for source in sources:
        available = get_legislators_from_data(source)
        legs = [l for l in legislators if l in set(available)] if legislators else available
        if not legs:
            print(f"[{source}] 無立委資料，跳過")
            continue

        out_dir = OUT_BASE / source
        out_dir.mkdir(parents=True, exist_ok=True)
        data_dir = DATA_SOURCES[source]
        event_stats = []
        common_event_cache = {}
        skipped_events = []
        zero_data_list = []

        all_event_dates = [pd.Timestamp(d) for _, d in common_events]
        if EXCEL_PATH.exists():
            try:
                xl0 = pd.ExcelFile(EXCEL_PATH, engine='openpyxl')
                for leg in legs:
                    for _, d in load_legislator_events(leg, xl0):
                        all_event_dates.append(pd.Timestamp(d))
                xl0.close()
            except Exception:
                pass
        global_start = min(all_event_dates) - pd.Timedelta(days=60) if all_event_dates else pd.Timestamp('2025-01-01')
        global_end = max(all_event_dates) + pd.Timedelta(days=60) if all_event_dates else pd.Timestamp('2025-12-31')

        print(f"\n=== 處理來源: {source}，共 {len(legs)} 位立委 ===")

        if parallel:
            n_workers = min(cpu_count() - 1, len(legs), 8)
            n_workers = max(1, n_workers)
            print(f"使用 {n_workers} 進程並行處理...")
            tasks = [(leg, common_events, source, global_start, global_end) for leg in legs]
            with Pool(n_workers) as pool:
                for i, (leg, (stats, cache, skipped, zd)) in enumerate(pool.imap_unordered(_wrap_leg_task, tasks, chunksize=1)):
                    event_stats.extend(stats)
                    for key, leg_dict in cache.items():
                        common_event_cache.setdefault(key, {}).update(leg_dict)
                    skipped_events.extend(skipped)
                    if zd and (zd.get('zero_months') or zd.get('zero_day_ranges')):
                        zero_data_list.append(zd)
                    print(f"  完成 {i + 1}/{len(legs)}: {leg}")
        else:
            xl = pd.ExcelFile(EXCEL_PATH, engine='openpyxl') if EXCEL_PATH.exists() else None
            for i, leg in enumerate(legs):
                print(f"  處理中: {leg}")
                proc = LegislatorProcessor(leg, source, common_events, global_start, global_end, xl=xl)
                stats, cache, skipped, zd = proc.run()
                event_stats.extend(stats)
                for key, leg_dict in cache.items():
                    common_event_cache.setdefault(key, {}).update(leg_dict)
                skipped_events.extend(skipped)
                if zd and (zd.get('zero_months') or zd.get('zero_day_ranges')):
                    zero_data_list.append(zd)
                print(f"  完成 {i + 1}/{len(legs)}: {leg}")

        comp_dir = out_dir / '共同事件比較'
        comp_dir.mkdir(parents=True, exist_ok=True)
        for (name, date_str), leg_dict in common_event_cache.items():
            if not leg_dict:
                continue
            date_fmt = _fmt_event_date(date_str)
            fig = plot_common_event_comparison(name, date_str, leg_dict, event_date_fmt=date_fmt)
            fname = f"{_safe_filename(name)}_全立委比較.png"
            fig.savefig(comp_dir / fname, dpi=150, bbox_inches='tight')
            plt.close(fig)
        if common_event_cache:
            print(f"  共同事件比較圖 {len(common_event_cache)} 張 → {comp_dir}")

        top_volume = [s for s in event_stats]
        top_volume.sort(key=lambda x: x['total_count'], reverse=True)
        event_impact = {}
        for s in event_stats:
            key = (s['event_name'], s['date_str'])
            if key not in event_impact:
                event_impact[key] = []
            event_impact[key].append({'leg': s['leg'], 'I': s['I'], 'R': s['R'], 'P': s.get('P', 0), 'total_count': s['total_count']})
        for key in event_impact:
            event_impact[key].sort(key=lambda x: (x['I'] + x['R']), reverse=True)

        max_I_per_event = {}
        for key, lst in event_impact.items():
            if lst:
                max_I_per_event[key] = lst[0]['I']

        impact_with_share = {}
        for key, lst in event_impact.items():
            max_i = max_I_per_event.get(key, 1) or 1
            impact_with_share[key] = [
                {**e, '跨出同溫層': e['R'] > e['I'] * 1.2 if e['I'] > 0 else False}
                for e in lst
            ]

        high_risk = [s for s in event_stats if s['I'] > 2 and s.get('P', 0) < 0]
        low_impact = [s for s in event_stats if s['I'] < 0.5]

        zero_data_window = f"{pd.Timestamp(CFG.ZERO_DATA_START).strftime('%Y-%m-%d')} ~ {pd.Timestamp(CFG.ZERO_DATA_END).strftime('%Y-%m-%d')}"
        summary = {
            '來源': source,
            '分析窗': f"{global_start.strftime('%Y-%m-%d')} ~ {global_end.strftime('%Y-%m-%d')}",
            '零數據分析窗': zero_data_window,
            '最高聲量圖': [{'leg': s['leg'], 'event_name': s['event_name'], 'date_str': s['date_str'], 'total_count': s['total_count']} for s in top_volume[:20]],
            '各事件影響力排行': {f"{k[0]}_{k[1]}": [{'leg': e['leg'], 'I': e['I'], 'R': e['R'], 'P': e.get('P', 0), '跨出同溫層': e.get('跨出同溫層', False)} for e in v] for k, v in impact_with_share.items()},
            '風險預警區': {
                '高危事件': [{'leg': s['leg'], 'event_name': s['event_name'], 'I': s['I'], 'P': s.get('P', 0)} for s in high_risk],
                '無感事件': [{'leg': s['leg'], 'event_name': s['event_name'], 'date_str': s.get('date_str',''), 'I': s['I'], 'R': s.get('R', '-')} for s in low_impact],
            },
            '跳過事件': skipped_events,
            '零數據立委': zero_data_list
        }
        summary_path = out_dir / 'summary.json'
        with open(summary_path, 'w', encoding='utf-8') as f:
            json.dump(summary, f, ensure_ascii=False, indent=2, cls=_NumpyEncoder)
        print(f"  summary.json → {summary_path}")
        save_summary_to_excel(summary, out_dir)
        print(f"[{source}] 完成，圖表儲存於: {out_dir}")

    print("\n📊 執行缺漏統計 (yt/fb/ptt)...")
    try:
        from fb_data_gap_report import run_all_sources
        run_all_sources(sources=['yt', 'fb', 'ptt'])
        print("  缺漏報告 → outputs/yt_gap.json, fb_gap.json, ptt_gap.json")
    except Exception as e:
        print(f"  [WARN] 缺漏統計執行失敗: {e}")


if __name__ == "__main__":
    from multiprocessing import freeze_support
    freeze_support()
    import argparse
    parser = argparse.ArgumentParser(description='輿情三層分析圖 (yt / fb 分開輸出)')
    parser.add_argument('legislators', nargs='*', help='立委姓名，不指定則掃描 data/yt、data/fb')
    parser.add_argument('--no-parallel', action='store_true', help='關閉多進程，改為單一進程循序執行')
    parser.add_argument('--source', '-s', choices=['yt', 'fb', 'ptt'], help='僅處理指定來源 (yt/fb/ptt)，預設處理三者')
    args = parser.parse_args()
    sources = [args.source] if args.source else ['yt', 'fb', 'ptt']
    parallel = not args.no_parallel
    main(legislators=args.legislators if args.legislators else None, parallel=parallel, sources=sources)
