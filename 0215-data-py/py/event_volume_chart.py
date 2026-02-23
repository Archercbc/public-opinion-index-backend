# -*- coding: utf-8 -*-
"""
罷免事件聲量視覺化（徐巧芯 / 王鴻薇）

針對各關鍵事件，繪製事件前兩週到事件後七天的累計聲量折線圖。
輸出：
  cal/outputs/event_charts/{立委}_{事件名稱}.png  （個別圖）
  cal/outputs/event_charts/{立委}_combined.png    （多宮格總覽）
"""

import sys
import io
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from pathlib import Path

if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

plt.rcParams['font.family'] = ['Microsoft JhengHei', 'PingFang TC', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

BASE = Path(__file__).resolve().parent
OUT  = BASE.parent / 'outputs' / 'event_charts'
OUT.mkdir(parents=True, exist_ok=True)

WINDOW_BEFORE = 14
WINDOW_AFTER  = 7

# ── 事件清單（依截圖更新）────────────────────────────────────
EVENTS = [
    ("宣傳車開跑",    "2025-03-10"),
    ("肉搜反擊事件",  "2025-03-17"),
    ("二階送件期",    "2025-05-08"),
    ("造謠爭議期",    "2025-05-15"),
    ("政策波_0605",   "2025-06-05"),
    ("政策波_0620",   "2025-06-20"),
    ("政策波_0625",   "2025-06-25"),
    ("正面轉化期",    "2025-06-30"),
    ("投票衝刺期",    "2025-07-24"),
    ("選後追加爆料",  "2025-08-16"),
]

# ── 要處理的立委 ──────────────────────────────────────────────
LEGISLATORS = ["徐巧芯", "王鴻薇"]


# ── 畫圖輔助函數 ─────────────────────────────────────────────
ROLL = 7   # 滾動平均天數

def plot_event(ax, daily, name, date_str, leg_name):
    """7 天滾動平均折線圖：平滑顯示聲量趨勢。"""
    pivot = pd.Timestamp(date_str)
    start = pivot - pd.Timedelta(days=WINDOW_BEFORE)
    end   = pivot + pd.Timedelta(days=WINDOW_AFTER)
    idx   = pd.date_range(start, end, freq='D')
    window = daily.reindex(idx).fillna(0)

    x = list(range(-WINDOW_BEFORE, WINDOW_AFTER + 1))

    # 先 7 天滾動平均（消除零值天），再累計（不再掉回 0）
    pos_cum = window['POSITIVE'].rolling(ROLL, center=True, min_periods=1).mean().cumsum().values
    neg_cum = window['NEGATIVE'].rolling(ROLL, center=True, min_periods=1).mean().cumsum().values

    ax.plot(x, pos_cum, color='#1565C0', linewidth=2.2, label='支持',
            marker='o', markersize=3.5, markevery=2)
    ax.plot(x, neg_cum, color='#C62828', linewidth=2.2, label='反對',
            marker='o', markersize=3.5, markevery=2)
    ax.fill_between(x, pos_cum, alpha=0.10, color='#1565C0')
    ax.fill_between(x, neg_cum, alpha=0.10, color='#C62828')
    ax.axvline(0, color='black', linestyle=':', linewidth=1.5, alpha=0.8)

    # 標出斜率最大（每日原始峰值）那天
    tot_daily = window['total'].values
    if tot_daily.sum() > 0:
        peak_idx = int(tot_daily.argmax())
        ax.axvline(x[peak_idx], color='#FF6F00', linewidth=1.0,
                   linestyle='--', alpha=0.7, label=f'峰值 day{x[peak_idx]:+d}')

    ax.set_title(f'[{leg_name}] {name}（{date_str}）', fontsize=11)
    ax.set_xlabel('相對天數（0 = 事件當日）', fontsize=9)
    ax.set_ylabel('累計聲量（7日滾動均後）', fontsize=9)
    ax.legend(fontsize=8, loc='upper left', framealpha=0.7)
    ax.grid(alpha=0.2)
    ax.set_xlim(-WINDOW_BEFORE - 0.5, WINDOW_AFTER + 0.5)
    ax.set_xticks(range(-WINDOW_BEFORE, WINDOW_AFTER + 1, 3))
    ax.tick_params(labelsize=8)

    # 收窄 y 軸讓變化更明顯
    all_vals = list(pos_cum) + list(neg_cum)
    vmin, vmax = min(all_vals), max(all_vals)
    if vmax > vmin:
        pad = (vmax - vmin) * 0.05
        ax.set_ylim(max(0, vmin - pad), vmax + pad)

    return vmax > 0


# ── 主迴圈：逐立委處理 ───────────────────────────────────────
for leg in LEGISLATORS:
    csv_path = BASE / 'data' / f'{leg}.csv'
    if not csv_path.exists():
        print(f'\n[跳過] 找不到資料: {csv_path}')
        continue

    print(f'\n{"="*50}')
    print(f'處理: {leg}')
    df = pd.read_csv(csv_path, encoding='utf-8-sig',
                     parse_dates=['日期'], dtype={'情感標籤': str})
    df = df[df['情感標籤'].isin(['POSITIVE', 'NEGATIVE'])]
    print(f'  有效筆數: {len(df):,}，日期範圍: {df["日期"].min().date()} ~ {df["日期"].max().date()}')

    daily = (
        df.groupby([df['日期'].dt.normalize(), '情感標籤'])
          .size()
          .unstack(fill_value=0)
    )
    for col in ['POSITIVE', 'NEGATIVE']:
        if col not in daily.columns:
            daily[col] = 0
    daily['total'] = daily['POSITIVE'] + daily['NEGATIVE']

    # 個別 PNG
    print('  產出個別事件圖...')
    for name, date_str in EVENTS:
        fig, ax = plt.subplots(figsize=(10, 4))
        has_data = plot_event(ax, daily, name, date_str, leg)
        fig.suptitle(f'{leg} 罷免事件聲量 — {name}', fontsize=13, y=1.01)
        fig.tight_layout()
        out_path = OUT / f'{leg}_{name}.png'
        fig.savefig(out_path, dpi=150, bbox_inches='tight')
        plt.close(fig)
        status = '✓' if has_data else '（無資料）'
        print(f'    {status} {out_path.name}')

    # 合併多宮格圖
    print('  產出合併圖...')
    n_events = len(EVENTS)
    ncols = 5
    nrows = (n_events + ncols - 1) // ncols
    fig, axes = plt.subplots(nrows, ncols, figsize=(ncols * 7, nrows * 4.5))
    axes_flat = axes.flatten()
    for i, (name, date_str) in enumerate(EVENTS):
        plot_event(axes_flat[i], daily, name, date_str, leg)
    for j in range(n_events, len(axes_flat)):
        axes_flat[j].set_visible(False)
    fig.suptitle(f'{leg} 罷免事件聲量變化（事件前{WINDOW_BEFORE}天∼後{WINDOW_AFTER}天）',
                 fontsize=16, y=1.01)
    fig.tight_layout()
    combined_path = OUT / f'{leg}_combined.png'
    fig.savefig(combined_path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    print(f'    ✓ {combined_path.name}')

print(f'\n[完成] 所有圖表已儲存至: {OUT}')
