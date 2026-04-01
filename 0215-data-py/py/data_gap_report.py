# -*- coding: utf-8 -*-
"""
立委資料缺漏統計（yt / fb / ptt）
掃描各來源立委 JSON，找出連續 2 天以上無留言的時段，輸出 JSON 報告
"""

import json
import re
from pathlib import Path
from datetime import datetime

import pandas as pd

DATA_BASE = Path(__file__).resolve().parent.parent / 'data'
DATA_SOURCES = {'yt': DATA_BASE / 'yt', 'fb': DATA_BASE / 'fb', 'ptt': DATA_BASE / 'ptt'}
OUT_DIR = Path(__file__).resolve().parent.parent / 'outputs'
MIN_GAP_DAYS = 2


def load_legislator_daily(df_raw):
    """將原始資料轉為每日正面+負面合計"""
    if df_raw is None or df_raw.empty:
        return None
    df = df_raw[df_raw['情感標籤'].isin(['POSITIVE', 'NEGATIVE'])].copy()
    if df.empty:
        return None
    df['日期'] = pd.to_datetime(df['日期'], errors='coerce')
    df = df.dropna(subset=['日期'])
    if df.empty:
        return None
    grp = df.groupby(df['日期'].dt.normalize())
    daily = grp['情感標籤'].size()
    return daily


def _extract_date_from_content(content):
    """從 整合留言內容 擷取第一筆 [YYYY-MM-DD]"""
    if not content:
        return None
    m = re.search(r'\[(\d{4})-(\d{1,2})-(\d{1,2})\]', str(content))
    if m:
        y, m1, d = m.groups()
        return f"{y}-{int(m1):02d}-{int(d):02d}"
    return None


def _ptt_tag_to_sentiment(tag):
    """PTT comment_tag: 推→POSITIVE, 噓→NEGATIVE"""
    if not tag:
        return None
    t = str(tag).strip()
    if '推' in t:
        return 'POSITIVE'
    if '噓' in t:
        return 'NEGATIVE'
    return None


def load_legislator_raw(leg, data_dir, source):
    """
    通用載入：yt/fb 同格式；ptt 支援彙總與原始兩種格式
    """
    path = data_dir / f'{leg}.json'
    if not path.exists():
        return None
    try:
        with open(path, 'r', encoding='utf-8') as f:
            records = json.load(f)
    except Exception:
        return None
    if not isinstance(records, list):
        return None
    rows = []
    first = records[0] if records else {}
    use_aggregated = source == 'ptt' and isinstance(first, dict) and first.get('情感標籤') in ('POSITIVE', 'NEGATIVE')

    for r in records:
        if not isinstance(r, dict):
            continue
        if use_aggregated or source in ('yt', 'fb'):
            sent = r.get('情感標籤', '')
            if sent not in ('POSITIVE', 'NEGATIVE'):
                continue
            date_str = r.get('日期') or (_extract_date_from_content(r.get('整合留言內容', '')) if source == 'ptt' else '')
            if not date_str:
                continue
            n = max(1, int(r.get('總留言數', 1)))
            for _ in range(n):
                rows.append({'日期': date_str, '情感標籤': sent})
        else:
            sent = _ptt_tag_to_sentiment(r.get('comment_tag', ''))
            if sent is None:
                continue
            raw_date = r.get('comment_date', '')
            date_str = raw_date[:10] if raw_date and len(raw_date) >= 10 else ''
            if not date_str:
                continue
            rows.append({'日期': date_str, '情感標籤': sent})
    if not rows:
        return None
    return pd.DataFrame(rows)


def detect_zero_gaps(daily_series, min_streak=2):
    """
    偵測連續零數據區間，只保留 streak >= min_streak
    回傳 [{'period': 'yyyy-mm-dd～yyyy-mm-dd', 'days': int}, ...]
    """
    gaps = []
    if daily_series is None or daily_series.empty:
        return gaps
    full_range = pd.date_range(daily_series.index.min(), daily_series.index.max(), freq='D')
    daily_total = daily_series.reindex(full_range, fill_value=0)
    streak, streak_start = 0, None
    for date, val in daily_total.items():
        if val == 0:
            if streak == 0:
                streak_start = date
            streak += 1
        else:
            if streak >= min_streak:
                end_date = date - pd.Timedelta(days=1)
                period = f"{streak_start.date()}～{end_date.date()}"
                gaps.append({'period': period, 'days': streak})
            streak = 0
    if streak >= min_streak:
        period = f"{streak_start.date()}～{full_range[-1].date()}"
        gaps.append({'period': period, 'days': streak})
    return gaps


def analyze_source(source):
    """分析單一來源（yt / fb / ptt）"""
    data_dir = DATA_SOURCES.get(source)
    if not data_dir or not data_dir.exists():
        return {'error': f'data/{source} 目錄不存在'}

    legislators = sorted(p.stem for p in data_dir.glob('*.json') if p.suffix == '.json')
    if not legislators:
        return {'error': f'data/{source} 目錄下無 JSON 檔案'}

    result = {
        'source': source,
        'min_gap_days': MIN_GAP_DAYS,
        '分析時間': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        '立委總數': len(legislators),
        '有缺漏的立委': [],
        '無缺漏的立委': [],
        '無資料的立委': [],
        '缺漏詳情': {},
        '統計摘要': {}
    }
    total_gaps = 0
    max_gap_days = 0

    for leg in legislators:
        df_raw = load_legislator_raw(leg, data_dir, source)
        if df_raw is None:
            result['無資料的立委'].append(leg)
            continue

        daily = load_legislator_daily(df_raw)
        if daily is None or daily.empty:
            result['無資料的立委'].append(leg)
            continue

        gaps = detect_zero_gaps(daily, min_streak=MIN_GAP_DAYS)
        date_min = daily.index.min().strftime('%Y-%m-%d')
        date_max = daily.index.max().strftime('%Y-%m-%d')
        days_with_data = len(daily)
        full_days = (pd.Timestamp(date_max) - pd.Timestamp(date_min)).days + 1
        total_comments = int(daily.sum())

        leg_info = {
            '立委': leg,
            '資料起迄': f'{date_min} ～ {date_max}',
            '有數據天數': days_with_data,
            '總天數': full_days,
            '總留言數': total_comments,
            '缺漏區間數': len(gaps),
            '缺漏明細': gaps
        }
        result['缺漏詳情'][leg] = leg_info

        if gaps:
            result['有缺漏的立委'].append(leg)
            for g in gaps:
                total_gaps += 1
                max_gap_days = max(max_gap_days, g['days'])
        else:
            result['無缺漏的立委'].append(leg)

    result['統計摘要'] = {
        '有缺漏立委數': len(result['有缺漏的立委']),
        '無缺漏立委數': len(result['無缺漏的立委']),
        '無資料立委數': len(result['無資料的立委']),
        '總缺漏區間數': total_gaps,
        '最長單一缺漏天數': max_gap_days
    }
    return result


def run_all_sources(sources=None):
    """分析所有來源，分別輸出 yt_gap.json、fb_gap.json、ptt_gap.json"""
    sources = sources or ['yt', 'fb', 'ptt']
    results = {}
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    for source in sources:
        data_dir = DATA_SOURCES.get(source)
        if not data_dir or not data_dir.exists():
            results[source] = {'error': f'data/{source} 目錄不存在'}
            continue
        r = analyze_source(source)
        results[source] = r
        if 'error' not in r:
            out_path = OUT_DIR / f'{source}_gap.json'
            with open(out_path, 'w', encoding='utf-8') as f:
                json.dump(r, f, ensure_ascii=False, indent=2)
    return results


def main():
    results = run_all_sources()
    print('缺漏統計報告：')
    for source in ['yt', 'fb', 'ptt']:
        r = results.get(source, {})
        if 'error' in r:
            print(f'  [{source}] {r["error"]}')
        else:
            out_path = OUT_DIR / f'{source}_gap.json'
            print(f'  [{source}] {out_path}  有缺漏: {len(r.get("有缺漏的立委", []))} 位  無缺漏: {len(r.get("無缺漏的立委", []))} 位')


if __name__ == '__main__':
    main()
