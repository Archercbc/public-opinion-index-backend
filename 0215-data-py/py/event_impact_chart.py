# -*- coding: utf-8 -*-
"""
罷免輿情分析 — 事件前後 7 日每日變化
觀察窗口：-7d ~ +7d 共 15 天，每天標註當日則數與累積影響力
"""

import sys
import io
import re
import json
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import warnings
warnings.filterwarnings('ignore', category=UserWarning, module='matplotlib')
import matplotlib.pyplot as plt
from pathlib import Path

if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

# ── 字體與配色 ──
plt.rcParams['font.family'] = ['Microsoft JhengHei', 'MingLiU', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

POS_MAIN = '#2E7D32'  # 深綠 (累積線)
POS_AREA = '#A5D6A7'  # 淺綠 (加權區)
BAR_POS  = '#81C784'  # 正面長條
NEG_MAIN = '#C62828'  # 深紅 (累積線)
NEG_AREA = '#EF9A9A'  # 淺紅 (加權區)
BAR_NEG  = '#E57373'  # 負面長條
EVENT_LINE = '#FF6F00'
COMMON_LINE = '#9E9E9E'

BASE = Path(__file__).resolve().parent
DATA_DIR = BASE.parent / 'data'
OUT = BASE.parent / 'outputs' / 'event_charts'
OUT.mkdir(parents=True, exist_ok=True)
EXCEL_PATH = DATA_DIR / '2025大罷免.xlsx'

WINDOW_BEFORE = 7
WINDOW_AFTER = 7

COLS = ['POS_COUNT', 'NEG_COUNT', 'POS_WEIGHTED', 'NEG_WEIGHTED']


def _safe_filename(s):
    return re.sub(r'[\/:*?"<>|]', '_', str(s))


def _ensure_columns(window):
    return window.reindex(columns=COLS, fill_value=0)


def _fmt_int(v):
    """強制顯示整數"""
    return f"{int(v):,}"

def _fmt_weight(v):
    """一律顯示完整數字（千分位）"""
    return f"{int(v):,}"

# ── 繪圖核心 ──

def plot_precise_15pts_chart(ax1, window_data, name, leg_name):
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

    # 1. 第一層：當日統計長條 (左軸)
    ax1.bar(x, pos_day, color=BAR_POS, alpha=0.6, label='日：正面則數')
    ax1.bar(x, neg_day, bottom=pos_day, color=BAR_NEG, alpha=0.6, label='日：負面則數')

    # 長條內數值標註 (整數)
    for i in range(n):
        total = pos_day[i] + neg_day[i]
        if pos_day[i] > 0:
            # 標註在正面長條中間
            ax1.text(i, pos_day[i]/2, _fmt_int(pos_day[i]), ha='center', va='center', fontsize=7, color='#1B5E20', fontweight='bold')
        if neg_day[i] > 0:
            # 標註在負面長條中間
            ax1.text(i, pos_day[i] + neg_day[i]/2, _fmt_int(neg_day[i]), ha='center', va='center', fontsize=7, color='#7F0000', fontweight='bold')
        if total > 0:
            # 標註在總量頂端
            ax1.text(i, total, f"計:{_fmt_int(total)}", ha='center', va='bottom', fontsize=8, color='#333', fontweight='black')

    # 2. 第二、三層：累積線與加權陰影 (右軸)
    ax2.plot(x, pos_c_cum, color=POS_MAIN, linewidth=2, marker='o', markersize=4, label='累計正面留言')
    ax2.fill_between(x, pos_c_cum, pos_w_cum, color=POS_AREA, alpha=0.4, label='正面按讚加權(隱性)')
    
    ax2.plot(x, neg_c_cum, color=NEG_MAIN, linewidth=2, marker='s', markersize=4, label='累計負面留言')
    ax2.fill_between(x, neg_c_cum, neg_w_cum, color=NEG_AREA, alpha=0.4, label='負面按讚加權(隱性)')

    y2_max = max(pos_w_cum.max(), neg_w_cum.max(), 1)
    bbox = dict(boxstyle='round,pad=0.06', facecolor='white', alpha=0.85, edgecolor='none')

    for i in range(n):
        pc, pw = pos_c_cum[i], pos_w_cum[i]
        nc, nw = neg_c_cum[i], neg_w_cum[i]
        ax2.annotate(_fmt_weight(pc), xy=(i, pc), textcoords='offset points', xytext=(0, 3),
                     fontsize=7, color=POS_MAIN, fontweight='bold', ha='center', va='bottom', bbox=bbox)
        ax2.annotate(_fmt_weight(pw), xy=(i, pw), textcoords='offset points', xytext=(5, 0),
                     fontsize=6, color=POS_MAIN, ha='left', va='center')
        ax2.annotate(_fmt_weight(nc), xy=(i, nc), textcoords='offset points', xytext=(0, -3),
                     fontsize=7, color=NEG_MAIN, fontweight='bold', ha='center', va='top', bbox=bbox)
        ax2.annotate(_fmt_weight(nw), xy=(i, nw), textcoords='offset points', xytext=(5, 0),
                     fontsize=6, color=NEG_MAIN, ha='left', va='center')

    # 4. 事件指示線
    ax1.axvline(WINDOW_BEFORE, color=EVENT_LINE, linestyle='--', linewidth=2, zorder=15)
    ax1.text(WINDOW_BEFORE, ax1.get_ylim()[1]*0.95, ' 事件日', color=EVENT_LINE, fontweight='bold', ha='left')

    # 5. 修飾
    ax1.set_title(f'【{leg_name}】{name} — 事件前後7日每日變化', fontsize=15, pad=30)
    ax1.set_ylabel('當日發言則數 (Bar)', fontsize=10)
    ax2.set_ylabel('累積影響力 (實線:留言 | 陰影:按讚)', fontsize=10)
    
    ax1.set_xticks(x)
    ax1.set_xticklabels([f'{i-WINDOW_BEFORE:+d}d' for i in x])
    
    # 合併圖例
    h1, l1 = ax1.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax1.legend(h1 + h2, l1 + l2, loc='upper left', fontsize=8, ncol=3, framealpha=0.8, bbox_to_anchor=(0, 1.15))
    
    ax1.grid(axis='y', alpha=0.15)
    # 預留上方空間給標籤
    ax2.set_ylim(0, y2_max * 1.4) 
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


def plot_impact_chart(ax1, window_data, name, leg_name):
    if window_data is None or window_data.empty:
        ax1.text(0.5, 0.5, "該期間無數據", ha='center')
        return False

    ax2 = ax1.twinx()
    n = len(window_data)
    x = list(range(n))

    # 數據準備
    pos_day = window_data['POS_COUNT'].values
    neg_day = window_data['NEG_COUNT'].values
    pos_cum = window_data['POS_COUNT'].cumsum().values
    neg_cum = window_data['NEG_COUNT'].cumsum().values
    pos_w_cum = window_data['POS_WEIGHTED'].cumsum().values
    neg_w_cum = window_data['NEG_WEIGHTED'].cumsum().values

    # 1. 第一層：當日長條 (Bar)
    ax1.bar(x, pos_day, color=BAR_POS, alpha=0.5, label='當日正面')
    ax1.bar(x, neg_day, bottom=pos_day, color=BAR_NEG, alpha=0.5, label='當日負面')

    # 長條圖標籤：只標註高度 > 最大高度 5% 的長條，避免太擠
    y_bar_max = max(pos_day + neg_day) if any(pos_day + neg_day) else 1
    for i in range(n):
        if pos_day[i] > y_bar_max * 0.05:
            ax1.text(i, pos_day[i] / 2, _fmt(pos_day[i]), ha='center', va='center', fontsize=7, color='#1B5E20', zorder=11)
        if neg_day[i] > y_bar_max * 0.05:
            ax1.text(i, pos_day[i] + neg_day[i] / 2, _fmt(neg_day[i]), ha='center', va='center', fontsize=7, color='#7F0000', zorder=11)

    # 2. 第二、三層：累積線與加權陰影 (Line + Area)
    # 正面 (向上標註)
    ax2.plot(x, pos_cum, color=POS_MAIN, linewidth=1.5, marker='o', markersize=3, alpha=0.8, label='正面留言累積')
    ax2.fill_between(x, pos_cum, pos_w_cum, color=POS_AREA, alpha=0.4, label='正面按讚加權(隱性)')
    
    # 負面 (向下標註)
    ax2.plot(x, neg_cum, color=NEG_MAIN, linewidth=1.5, marker='s', markersize=3, alpha=0.8, label='負面留言累積')
    ax2.fill_between(x, neg_cum, neg_w_cum, color=NEG_AREA, alpha=0.4, label='負面按讚加權(隱性)')

    # 3. 數據標籤優化 (關鍵點: -14, -7, 0, +7, +14)
    label_indices = [0, WINDOW_BEFORE // 2, WINDOW_BEFORE, WINDOW_BEFORE + 7, n - 1]
    label_indices = sorted(list(set([i for i in label_indices if 0 <= i < n])))
    
    # 標籤白框設定
    bbox_pos = dict(boxstyle='round,pad=0.2', facecolor='white', alpha=0.8, edgecolor=POS_MAIN, linewidth=0.5)
    bbox_neg = dict(boxstyle='round,pad=0.2', facecolor='white', alpha=0.8, edgecolor=NEG_MAIN, linewidth=0.5)

    for i in label_indices:
        # 正面標籤：永遠在線的上方 (va='bottom')
        ax2.text(i, pos_w_cum[i], f"正加權:{_fmt(pos_w_cum[i])}\n正留言:{_fmt(pos_cum[i])}", 
                 color=POS_MAIN, fontsize=7, fontweight='bold', ha='center', va='bottom', bbox=bbox_pos, zorder=15)
        
        # 負面標籤：永遠在線的下方 (va='top')
        ax2.text(i, neg_cum[i] - (ax2.get_ylim()[1] * 0.02), f"負加權:{_fmt(neg_w_cum[i])}\n負留言:{_fmt(neg_cum[i])}", 
                 color=NEG_MAIN, fontsize=7, fontweight='bold', ha='center', va='top', bbox=bbox_neg, zorder=15)

    # 4. 事件指示線
    ax1.axvline(WINDOW_BEFORE, color=EVENT_LINE, linestyle='--', linewidth=2, zorder=12)
    ax1.text(WINDOW_BEFORE, ax1.get_ylim()[1] * 0.95, ' 事件爆發', color=EVENT_LINE, fontweight='bold', ha='left', zorder=16)

    # 5. 修飾與圖例
    ax1.set_title(f'【{leg_name}】{name} — 輿情三層深度分析', fontsize=15, pad=25)
    ax1.set_ylabel('當日發言則數 (Bar)', fontsize=10)
    ax2.set_ylabel('累積影響力 (實線:留言 | 陰影:按讚)', fontsize=10)
    
    # X軸只顯示關鍵天數刻度
    ax1.set_xticks(label_indices)
    ax1.set_xticklabels([f'{i - WINDOW_BEFORE:+d}d' for i in label_indices])
    
    # 合併圖例並放在圖表上方
    h1, l1 = ax1.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax1.legend(h1 + h2, l1 + l2, loc='upper left', fontsize=8, ncol=3, framealpha=0.8, bbox_to_anchor=(0, 1.12))
    
    ax1.grid(axis='y', alpha=0.15)
    return True

# ── 整合圖繪製函數優化 ──
def plot_combined_timeline(ax1, daily_df, start_ts, end_ts, personal_events, common_events, leg_name):
    """
    整合圖優化：避免標籤在長週期圖中碰撞
    """
    idx = pd.date_range(start_ts, end_ts, freq='D')
    window = daily_df.reindex(idx).fillna(0)
    window = _ensure_columns(window)
    if window.empty:
        return False

    ax2 = ax1.twinx()
    n = len(window)
    x = range(n)
    
    pos_c_cum = window['POS_COUNT'].cumsum().values
    neg_c_cum = window['NEG_COUNT'].cumsum().values
    pos_w_cum = window['POS_WEIGHTED'].cumsum().values
    neg_w_cum = window['NEG_WEIGHTED'].cumsum().values

    # 繪製基本層
    ax1.bar(x, window['POS_COUNT'], color=BAR_POS, alpha=0.3)
    ax1.bar(x, window['NEG_COUNT'], bottom=window['POS_COUNT'], color=BAR_NEG, alpha=0.3)
    
    ax2.plot(x, pos_c_cum, color=POS_MAIN, linewidth=1.5, label='正面累積')
    ax2.fill_between(x, pos_c_cum, pos_w_cum, color=POS_AREA, alpha=0.3)
    ax2.plot(x, neg_c_cum, color=NEG_MAIN, linewidth=1.5, label='負面累積')
    ax2.fill_between(x, neg_c_cum, neg_w_cum, color=NEG_AREA, alpha=0.3)

    # 事件標註：採交錯高度標註，避免文字重疊
    date_to_x = {d.date(): i for i, d in enumerate(window.index)}
    y_max_ax2 = ax2.get_ylim()[1]
    
    for idx, (name, date_str) in enumerate(personal_events + common_events):
        d = pd.Timestamp(date_str).date()
        if d in date_to_x:
            xi = date_to_x[d]
            is_common = (name, date_str) in common_events
            color = COMMON_LINE if is_common else EVENT_LINE
            linestyle = ':' if is_common else '--'
            
            ax1.axvline(xi, color=color, linestyle=linestyle, alpha=0.7)
            # 文字垂直交錯
            y_pos = y_max_ax2 * (0.85 if idx % 2 == 0 else 0.75)
            ax2.text(xi, y_pos, f"{'共:' if is_common else ''}{name[:6]}", 
                     fontsize=8, color=color, rotation=90, fontweight='bold',
                     bbox=dict(facecolor='white', alpha=0.7, edgecolor='none'))

    ax1.set_title(f'【{leg_name}】全期輿情模擬：留言累積 vs 沈默支持', fontsize=16)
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


def load_common_events():
    events = []
    if not EXCEL_PATH.exists():
        return events
    try:
        xl = pd.ExcelFile(EXCEL_PATH, engine='openpyxl')
        if '共同事件' not in xl.sheet_names:
            return events
        df = pd.read_excel(xl, sheet_name='共同事件', header=None)
        for i, row in df.iterrows():
            if i == 0:
                continue
            ev = _parse_row_to_event(row, 0, 1)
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
        df = pd.read_excel(xl, sheet_name=sheet, header=None)
        for i, row in df.iterrows():
            if i == 0:
                continue
            ev = _parse_row_to_event(row, 0, 1)
            if ev:
                events.append(ev)
    except Exception:
        pass
    return sorted(events, key=lambda t: t[1])


def get_legislators_from_data():
    exclude = {'excel_structure'}
    return sorted(p.stem for p in DATA_DIR.glob('*.json') if p.stem not in exclude)


def load_legislator_data(leg):
    json_path = DATA_DIR / f'{leg}.json'
    if json_path.exists():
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
            for _ in range(n):
                rows.append({'日期': date_str, '情感標籤': sent, '按讚數': likes / n})
        if rows:
            df = pd.DataFrame(rows)
            df['日期'] = pd.to_datetime(df['日期'], errors='coerce')
            df = df.dropna(subset=['日期'])
            return df
    return None


def main(legislators=None):
    legs = legislators or get_legislators_from_data()
    if not legs:
        print('[FAIL] data/ 下無 .json 立委資料')
        return

    common_events = load_common_events()
    xl = pd.ExcelFile(EXCEL_PATH, engine='openpyxl') if EXCEL_PATH.exists() else None

    for leg in legs:
        print(f"處理中: {leg}")
        raw_df = load_legislator_data(leg)
        if raw_df is None:
            print(f"  [跳過] 無 data/{leg}.json")
            continue
        daily_df = prepare_daily_data(raw_df)
        if daily_df is None:
            print(f"  [跳過] 無有效資料")
            continue

        personal_events = load_legislator_events(leg, xl) if xl else []

        for name, date_str in personal_events:
            pivot = pd.Timestamp(date_str)
            start = pivot - pd.Timedelta(days=WINDOW_BEFORE)
            end = pivot + pd.Timedelta(days=WINDOW_AFTER)
            window = daily_df.reindex(pd.date_range(start, end)).fillna(0)
            window = _ensure_columns(window)
            fig, ax = plt.subplots(figsize=(13, 8))
            if plot_precise_15pts_chart(ax, window, name, leg):
                plt.tight_layout()
                fig.savefig(OUT / f"{_safe_filename(leg)}_{_safe_filename(name)}_三層分析.png", dpi=150)
            plt.close(fig)

        if not personal_events and not common_events:
            continue

        if personal_events:
            dates = [pd.Timestamp(d) for _, d in personal_events]
            start_ts = min(dates) - pd.Timedelta(days=WINDOW_BEFORE)
            end_ts = max(dates) + pd.Timedelta(days=WINDOW_AFTER)
        else:
            dates = [pd.Timestamp(d) for _, d in common_events]
            start_ts = min(dates) - pd.Timedelta(days=WINDOW_BEFORE)
            end_ts = max(dates) + pd.Timedelta(days=WINDOW_AFTER)

        fig, ax = plt.subplots(figsize=(18, 7))
        if plot_combined_timeline(ax, daily_df, start_ts, end_ts, personal_events, common_events, leg):
            plt.tight_layout()
            fig.savefig(OUT / f"{_safe_filename(leg)}_整合三層.png", dpi=100, bbox_inches='tight')
        plt.close(fig)
        print(f"  個人事件 {len(personal_events)} 則，整合圖已輸出")

    print(f"完成！圖表儲存於: {OUT}")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description='輿情三層分析圖')
    parser.add_argument('legislators', nargs='*', help='立委姓名，不指定則掃描 data/*.json')
    args = parser.parse_args()
    main(legislators=args.legislators if args.legislators else None)
