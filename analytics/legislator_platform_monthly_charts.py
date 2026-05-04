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
import sys
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import pandas as pd

try:
    from dateutil.relativedelta import relativedelta
except ImportError as e:
    raise RuntimeError("python-dateutil required: pip install python-dateutil") from e

try:
    import matplotlib.lines as mlines
    import matplotlib.pyplot as plt
    import matplotlib.dates as mdates
    import matplotlib.transforms as mtransforms
except ImportError as e:
    raise RuntimeError("matplotlib required: pip install matplotlib") from e

# ── 路徑設定 ──────────────────────────────────────────────────────────────────

_BACKEND_ROOT = Path(__file__).resolve().parent.parent
LABELED_ROOT = _BACKEND_ROOT / "labeled"
PTT_BACKUP_DIR = _BACKEND_ROOT / "backups" / "data" / "ptt" / "legislator"

# 預設事件 xlsx：2025大罷免.xlsx
DEFAULT_EVENTS_XLSX = _BACKEND_ROOT / "legislators_info" / "2025大罷免.xlsx"

trans = {
  "《紀念日法》多放五天假": "紀念日法",
  "《軍人待遇條例》加薪案": "軍人待遇條例 pay raise",
  "《財劃法》修正案三讀": "財劃法 passed",
  "罷免團體「剷除黑芯」正式成立。": "Recall group formed (剷除黑芯)",
  "連署書 4.1 萬份，全台份數最高。": "41K signatures record",
  "罷團發動短影音攻勢。": "Short-video campaign",
  "徐巧芯改打溫情與理性牌。": "Shift to soft strategy",
  "發放「反罷免投票指南」，被批模仿公報。": "Anti-recall voting guide",
  "反惡罷後援會成立，藍白大合體。": "Anti-recall alliance formed",
  "罷團「山除薇害」胖卡車上街，播放歌曲嘲諷其赴中經歷。": "Truck campaign (山除薇害)",
  "藍營反擊罷團違法募款並公開發言人個資。": "Illegal fundraising accusation",
  "連署達門檻送件，北市藍營立委聯合造勢。": "Threshold reached submission",
  "罷免方推出「翻車懶人包」。": "Scandal highlights pack",
  "反罷陣營推出民生護航口號。": "Livelihood slogan",
  "蔣萬安合體掃街，使用哀兵策略宣傳車。": "Street sweep campaign",
  "王鴻薇秀公文指總統府要求檢討失敗。": "Official document dispute",
  "《選罷法》修惡爭議": "選罷法 controversy",
  "連署攤位遭驅趕鬧場": "Petition booth disruption",
  "「妙天影子」標籤再起：罷團利用其過去宗教關聯製作看板，諷刺「宗教介政」。": "Religious background meme",
  "雨中壓線送件": "Last-minute submission (rain)",
  "新竹縣統籌分配款「加碼」：透過財劃法修正，強調為竹縣多搶 150 億。": "Hsinchu funding boost",
  "「桃六刪邱」團體成立。": "Recall group formed (桃六刪邱)",
  "「國道交通改善」法案：提出大溪銜接系統加給預算。": "Highway improvement bill",
  "缺席公辦說明會": "Skipped official briefing",
  "罷免團體「支援收銘」正式成立": "Recall group formed (支援收銘)",
  "二階連署送件：竹北、竹東同步爆發": "Phase-2 submission (Zhubei/Zhudong)",
  "「竹東大戲院」拆遷補貼爭議": "Zhudong theater compensation dispute",
  "公辦說明會：直球對決": "Official briefing showdown",
  "罷團「大安強強滾」成立。": "Recall group formed (大安強強滾)",
  "「憲政黑洞」說：稱大法官是「看門狗」，引發法律界與青鳥大規模出征。": "Constitutional crisis controversy",
  "二階連署達標 156% 壓線送件。": "Phase-2 reached 156%",
  "國會大亂鬥「自拍」爭議：在衝突現場直播並與支持者互動，被批「當作秀場」。": "Parliament selfie controversy",
  "「百場宣講」第 100 場完成：馬英九、韓國瑜合體。": "100th rally milestone",
  "「牽手護大安」音樂晚會。": "Music rally event",
  "「教育女神」翻車案：罷團質疑其學歷與過去助理費案件，引發誠信論戰。": "Education scandal controversy",
  "罷團「萬罷了沒啦」送件 4 萬份。": "40K submission (萬罷了沒啦)",
  "肖像權提告事件": "Portrait rights lawsuit",
  "「萬草齊發」藍白大掃街。": "Blue-White mass street campaign",
  "桃園六席立委「大會師」：與張善政合體，主打「桃園建設不能斷」。": "Taoyuan joint rally",
  "黑衣人恐嚇爭議": "Black-clad intimidation controversy",
  "雲林拔釘連署書補件通過。": "Supplemental signatures approved",
  "看板遭拆除報警事件": "Billboard removal police report",
  "「丁丁普發一萬」宣傳車：全境播放領錢訊息。": "Cash handout campaign truck",
  "罷免案進入二階連署": "Recall enters phase-2",
  "健保點值政策爭議": "NHI point value controversy",
  "高端錄音檔誠信爭議": "Audio leak credibility dispute",
  "罷團宣布連署突破門檻": "Signatures exceeded threshold",
  "行動餐車巡迴宣講": "Mobile campaign truck tour",
  "中選會宣布罷免案進入二階連署": "CEC confirms phase-2",
  "罷團大規模街頭連署活動": "Mass street petition drive",
  "二階連署補件達179%": "Phase-2 supplement 179%",
  "中選會宣布罷免成立、823投票": "CEC confirms recall vote (8/23)",
  "公辦罷免說明會": "Official recall briefing",
  "中火二期開發爭議": "Taichung Power Plant dispute",
  "台中捷運藍線預算攻防": "Metro Blue Line budget battle",
  "罷團宣布連署達標": "Signatures reached target",
  "棄權投票爭議": "Abstention controversy",
  "家人遭威脅事件": "Family threat incident",
  "洪仲丘案舊爭議被翻出": "Hung Chung-chiu case resurfaced",
  "潭子、大雅排水工程攻防": "Drainage project dispute",
  "學歷與助理費歷史爭議": "Education & assistant fee controversy",
  "變造醜照肖像權提告": "Defamation photo lawsuit",
  "嗆罷免團體言論引爆爭議": "Anti-recall remarks controversy",
  "聯合罷免總部成立大會": "Joint recall HQ formed",
  "嗆罷免團體回擊爭議": "Recall camp backlash controversy",
  "SRF固體再生燃料電廠爭議": "SRF power plant dispute",
  "立院肢體衝突受傷事件": "Parliament clash injury",
  "公辦罷免說明會缺席 / 空椅子事件": "Empty chair incident",
  "中壢鐵路地下化進度遲緩爭議": "Zhongli rail underground delay",
  "「交通專才」被指無效論述": "Transport expert controversy",
  "「通告立委」不務正業爭議": "TV legislator controversy",
  "國會改革肢體衝突「躲貓貓」": "Parliament reform hide-and-seek",
  "基隆市府東岸廣場爭議連動": "Keelung East Coast Plaza dispute",
  "國道一號基隆段交通改善爭議": "Keelung Highway No.1 dispute",
  "汐止莊園違建拆除進度爭議": "Xizhi illegal villa demolition delay",
  "國會改革法案提案權爭議": "Legislative proposal power dispute",
  "中和透天高爾夫練習場爭議": "Zhonghe golf practice dispute",
  "選罷法門檻修法「護航」爭議": "選罷法 threshold dispute",
  "資深立委「世代交替」論戰": "Generational shift debate",
  "國會改革法案總指揮爭議": "Parliament reform leadership dispute",
  "花東三法預算「錢坑」爭議": "Huatung three bills budget dispute",
  "選罷法「一分鐘」送出委員會": "選罷法 one-minute committee pass",
  "宗教背景迷因攻擊": "Religious meme attack",
  "性平爭議歷史事件再起": "Gender controversy resurfaced",
  "與高虹安市政爭議連動": "Linked to Ko-Hsin city dispute",
  "潛艦國造洩密後續官司": "Indigenous submarine leak lawsuit",
  "南投農損補貼「收割」爭議": "Nantou farm subsidy dispute",
  "地方派系「接班人」特權質疑": "Local faction successor privilege dispute",
  "謝家「台糖土地」莊園爭議": "Taisugar land villa dispute",
  "謝典林退黨後的「孤軍」形象": "Post-party exit lone fighter image",
  "國會改革「鎖喉」衝突事件": "Parliament chokehold incident",
  "淡江大橋進度「跳票」論戰": "Tamkang Bridge delay debate",
  "「高齡立委」交棒論戰": "Aging legislator handover debate",
  "KTV違法經營歷史疑雲": "Illegal KTV history controversy",
  "「平鎮呂后」家族壟斷爭議": "Pingzhen family monopoly dispute"
}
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
        print(f"  [warn] events xlsx not found: {xlsx_path}", flush=True)
        return []

    allowed = set(months)
    results: list[tuple[date, str, str]] = []
    seen: set[tuple[date, str, str]] = set()

    # 嘗試讀取所有 sheet
    try:
        xf = pd.ExcelFile(xlsx_path, engine="openpyxl")
        sheet_names = xf.sheet_names
    except Exception as e:
        print(f"  [warn] cannot open xlsx: {e}", flush=True)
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
            [
                "重大事件(英文)",
                "事件(英文)",
                "事件英文",
                "事件",
                "事件名稱",
                "標題",
                "說明",
                "title",
                "Title",
                "重大爆發事件",
                "重大爆發事件 / 反罷免法案",
            ],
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
            title_raw = str(row[title_col]).strip() if pd.notna(row[title_col]) else ""
            title = trans.get(title_raw, title_raw)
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


def assign_event_ids(
    events: list[tuple[date, str, str]],
) -> list[tuple[date, str, str, str]]:
    """
    依事件日期排序（同日以 kind、標題次之），給予 E01、E02…
    每張立委圖各自從 E01 起算，代號不重複，最多 E99。
    """
    if not events:
        return []
    sorted_ev = sorted(events, key=lambda x: (x[0], x[2], x[1]))
    out: list[tuple[date, str, str, str]] = []
    for i, (d, title, kind) in enumerate(sorted_ev, start=1):
        if i > 99:
            print(
                f"  [warn] over 99 events; only E01–E99 shown ({len(sorted_ev) - 99} omitted)",
                flush=True,
            )
            break
        out.append((d, title, kind, f"E{i:02d}"))
    return out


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
        raise ValueError(f"year-month must be YYYY-MM: {s}")
    y, mo = int(m.group(1)), int(m.group(2))
    if not 1 <= mo <= 12:
        raise ValueError(f"month must be 1–12: {s}")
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

# English month abbreviations (avoid locale-dependent strftime)
_MONTH_ABBR = (
    "", "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
)


def _month_xticklabels_en(months: list[tuple[int, int]], same_year: bool) -> list[str]:
    labels: list[str] = []
    for y, m in months:
        abbr = _MONTH_ABBR[m]
        labels.append(abbr if same_year else f"{abbr}\n{y}")
    return labels


def _annotate_ratio_with_total(ax, xs, ratios, totals, dy: float = 10.0, dx: float = 0.0, fontsize: float = 9.5):
    """Point labels: ratio and weighted count; dx/dy in points to reduce overlap across series."""
    for x, r, t in zip(xs, ratios, totals):
        if r is None or (isinstance(r, float) and math.isnan(r)):
            continue
        ax.annotate(
            f"{r:.2f}\n({int(round(t))})",
            (x, r),
            textcoords="offset points",
            xytext=(dx, dy),
            ha="center",
            fontsize=fontsize,
            color="dimgray",
            zorder=6,
        )


def _draw_event_annotations(
    ax,
    events: list[tuple[date, str, str, str]],
    months: list[tuple[int, int]],
) -> None:
    """Vertical reference lines + event codes (E01…) at the top inside the plot area."""
    if not events:
        return

    month_to_x = {
        (y, m): mdates.date2num(date(y, m, 15))
        for y, m in months
    }

    personal_color = "#1B5E20"
    common_color = "#E65100"

    month_slot: dict[tuple[int, int], int] = defaultdict(int)
    trans_top = mtransforms.blended_transform_factory(ax.transData, ax.transAxes)

    for ev_date, _ev_title, kind, eid in events:
        mk = (ev_date.year, ev_date.month)
        xv = month_to_x.get(mk)
        if xv is None:
            xv = mdates.date2num(ev_date)

        color = personal_color if kind == "personal" else common_color
        linestyle = "--" if kind == "personal" else ":"
        lw = 1.5 if kind == "personal" else 1.8

        ax.axvline(xv, color=color, linestyle=linestyle, linewidth=lw, alpha=0.8, zorder=1)

        slot = month_slot[mk]
        month_slot[mk] += 1
        y_ax = 0.995 - slot * 0.048
        ax.text(
            xv,
            y_ax,
            eid,
            transform=trans_top,
            ha="center",
            va="top",
            fontsize=11,
            fontweight="600",
            color=color,
            zorder=8,
            clip_on=False,
        )


def _event_footer_text_en(
    events: list[tuple[date, str, str, str]],
    month_total_discuss: dict[tuple[int, int], int],
) -> str:
    """Neat bullet-style list under the chart (English labels; titles stay as in data)."""
    lines = ["Events"]
    for d, title, _kind, eid in sorted(events, key=lambda x: x[3]):
        mk = (d.year, d.month)
        tot = month_total_discuss.get(mk, 0)
        lines.append(f"  • {eid}  —  {title}  (Total discussants: {tot})")
    return "\n".join(lines)


def plot_legislator_v2(
    leg: str,
    months: List[Tuple[int, int]],
    ptt: Dict,
    yt: Dict,
    fb: Dict,
    out_path: Path,
    events: Optional[List[Tuple[date, str, str, str]]] = None,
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

    n_events = len(events) if events else 0
    fig_height = 6.0 + min(n_events * 0.11, 4.0)

    fig, ax1 = plt.subplots(1, 1, figsize=(12, fig_height))

    lw = 2.2
    ax1.plot(x_num, r_ptt, "o-", label="PTT support ratio", linewidth=lw, markersize=7,
             color="#1565C0", zorder=3)
    ax1.plot(x_num, r_yt, "s-", label="YT support ratio", linewidth=lw, markersize=7,
             color="#2E7D32", zorder=3)
    ax1.plot(x_num, r_fb, "^-", label="FB support ratio", linewidth=lw, markersize=7,
             color="#E65100", zorder=3)

    ann_fs = 9.8
    _annotate_ratio_with_total(ax1, x_num, r_ptt, t_ptt, dy=28, dx=-20, fontsize=ann_fs)
    _annotate_ratio_with_total(ax1, x_num, r_yt, t_yt, dy=10, dx=0, fontsize=ann_fs)
    _annotate_ratio_with_total(ax1, x_num, r_fb, t_fb, dy=-32, dx=20, fontsize=ann_fs)

    top_margin = 0.06 + min(n_events * 0.012, 0.14)
    ax1.set_ylim(-0.05, 1.0 + top_margin)
    ax1.set_ylabel("Support ratio P/(P+N)", fontsize=12)
    ax1.grid(True, alpha=0.25, zorder=0)
    ax1.axhline(0.5, color="gray", linestyle="-", linewidth=0.8, alpha=0.4, zorder=1)
    ax1.tick_params(axis="both", labelsize=11)

    month_total_discuss: dict[tuple[int, int], int] = {}
    for y, m in months:
        mk = (y, m)
        month_total_discuss[mk] = int(
            round(
                ptt.get(mk, {}).get("total", 0.0)
                + yt.get(mk, {}).get("total", 0.0)
                + fb.get(mk, {}).get("total", 0.0)
            )
        )

    if events:
        _draw_event_annotations(ax1, events, months)

    handles, labels_ = ax1.get_legend_handles_labels()
    if events:
        personal_line = mlines.Line2D([], [], color="#1B5E20", linestyle="--", linewidth=1.5,
                                      label="Personal event (guide)")
        common_line = mlines.Line2D([], [], color="#E65100", linestyle=":", linewidth=1.8,
                                    label="Common event (guide)")
        handles += [personal_line, common_line]
    ax1.legend(handles=handles, loc="upper left", fontsize=10,
               framealpha=0.9, edgecolor="#CCCCCC")

    same_year = len(set(y for y, _ in months)) == 1
    xticklabels = _month_xticklabels_en(months, same_year)
    ax1.set_xticks(x_num)
    ax1.set_xticklabels(xticklabels, fontsize=11)
    ax1.set_xlabel("Month", fontsize=12)

    ev_suffix = " + events" if events else ""
    ax1.set_title(
        f"{leg} — Monthly support ratio (three platforms){ev_suffix}\n"
        f"(Labels: ratio / weighted P+N; gray line = 0.5 baseline)",
        fontsize=14,
        pad=12,
    )

    if events:
        footer_frac = min(0.055 + n_events * 0.031, 0.44)
        fig.subplots_adjust(left=0.09, right=0.97, top=0.90, bottom=footer_frac)
        fig.text(
            0.045,
            0.02,
            _event_footer_text_en(events, month_total_discuss),
            fontsize=9.5,
            va="bottom",
            ha="left",
            linespacing=1.45,
        )
    else:
        fig.tight_layout()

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
    p = argparse.ArgumentParser(
        description="Monthly support ratio by platform with optional event markers (xlsx)."
    )
    p.add_argument("--legislators", nargs="+", default=None)
    p.add_argument("--targets-file", default=None)
    p.add_argument("--since", default="2025-01")
    p.add_argument("--until", default="2025-08")
    p.add_argument("--yt-anchor", default=None)
    p.add_argument(
        "--events-xlsx",
        default=str(DEFAULT_EVENTS_XLSX),
        help="Path to events workbook (default: legislators_info recall xlsx)",
    )
    p.add_argument("--no-events", action="store_true", help="Do not load event markers")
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
            _safe_print(f"[skip] {leg}: no data in range")
            continue

        ev_list = None
        if events_xlsx:
            raw_ev = load_events_from_xlsx(events_xlsx, leg, months)
            ev_list = assign_event_ids(raw_ev) if raw_ev else None
            if not ev_list:
                ev_list = None

        out_png = out_dir / f"{leg}_platform_monthly_v2.png"
        plot_legislator_v2(leg, months, ptt_m, yt_m, fb_m, out_png, events=ev_list)
        n_ev = len(ev_list) if ev_list else 0
        n_personal = sum(1 for _, _, kind, _ in (ev_list or []) if kind == "personal")
        n_common = sum(1 for _, _, kind, _ in (ev_list or []) if kind == "common")
        _safe_print(
            f"[ok] {leg} → {out_png.name} (events: {n_ev}, personal: {n_personal}, common: {n_common})"
        )


if __name__ == "__main__":
    main()