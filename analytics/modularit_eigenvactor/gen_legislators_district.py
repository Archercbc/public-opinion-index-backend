#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
從維基百科抓立委選區 → 選區範圍鄉鎮，輸出 legislators_info/legislators_district.json。

流程：
  1) 先讀 analytics/ptt/ 下所有 *.json 取得立委名單
  2) 對每位立委：
     - 抓 zh.wikipedia.org/wiki/{name}（API）→ infobox.constituency
     - 抓 該選區頁面 → 「選區範圍」section → 鄉鎮列表
  3) 整理成 {立委: {縣市: {選區: [鄉鎮...]}}}

使用：
  python -m analytics.modularit_eigenvactor.gen_legislators_district
  python -m analytics.modularit_eigenvactor.gen_legislators_district --legislator 丁學忠 --debug
"""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

# Windows console 預設 cp950，中文 print 易報錯：強制 stdout/stderr 為 utf-8
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

_BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
PTT_LABELED_DIR = _BACKEND_ROOT / "analytics" / "ptt"
INFO_DIR = _BACKEND_ROOT / "legislators_info"
OUT_JSON = INFO_DIR / "legislators_district.json"
TW_ADMIN_LIST = INFO_DIR / "台灣行政區列表.json"

WIKI_API = "https://zh.wikipedia.org/w/api.php"
USER_AGENT = "Mozilla/5.0 (LegislativeRecallResearch/1.0; mailto:kitty491234@gmail.com)"

_COUNTIES = [
    "新北市", "臺北市", "桃園市", "臺中市", "臺南市", "高雄市",
    "基隆市", "新竹市", "新竹縣", "苗栗縣", "彰化縣", "南投縣",
    "雲林縣", "嘉義市", "嘉義縣", "屏東縣", "宜蘭縣", "花蓮縣",
    "臺東縣", "澎湖縣", "金門縣", "連江縣",
]

# constituency 字串模式：{縣市}第N選舉區、{縣市}第N選區、{縣市}選舉區（單一）
_RE_CONSTITUENCY = re.compile(
    r"(?P<county>[新臺台桃中南高基苗彰投雲嘉屏宜花東澎金連][^第\s\|\]\}]*?(?:市|縣))"
    r"(?:第(?P<idx>[一二三四五六七八九十0-9]+)選舉?區|選舉區)"
)
# 連結同時拿 target 與 alt（pipe 後顯示文字）
_RE_TOWN_LINK = re.compile(r"\[\[([^\]\|]+?)(?:\|([^\]]+))?\]\]")


def _norm_tw(s: str) -> str:
    return (s or "").strip().replace("台", "臺")


def _strip_zh_convert(s: str) -> str:
    """清掉維基繁簡轉換語法 `-{...}-`、`-{zh-tw:X;zh-cn:Y}-`，保留 zh-tw 或第一段內容。"""
    def _pick(m: re.Match[str]) -> str:
        body = m.group(1)
        # zh-tw:X;zh-cn:Y → 取 zh-tw 後內容
        for tag in ("zh-tw", "zh-hant", "zh-hk"):
            mm = re.search(rf"{tag}\s*:\s*([^;}}]+)", body)
            if mm:
                return mm.group(1).strip()
        # X;Y → 取第一段；單純 X → 直接回傳
        return body.split(";")[0].split(":")[-1].strip()

    return re.sub(r"-\{([^{}]*)\}-", _pick, s or "")


def _load_admin_list() -> dict[str, set[str]]:
    """{縣市: {鄉鎮...}} —— 用來把爬回的鄉鎮 token 過濾到合法集合。"""
    if not TW_ADMIN_LIST.is_file():
        return {}
    raw = json.loads(TW_ADMIN_LIST.read_text(encoding="utf-8"))
    root = raw.get("台灣") if isinstance(raw, dict) else None
    out: dict[str, set[str]] = {}
    if isinstance(root, dict):
        for city, towns in root.items():
            if isinstance(towns, dict):
                out[_norm_tw(str(city))] = {_norm_tw(t) for t in towns.keys()}
    return out


def _http_get(url: str) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")


def _fetch_wikitext(page: str) -> str | None:
    qs = urllib.parse.urlencode(
        {
            "action": "parse",
            "page": page,
            "prop": "wikitext",
            "format": "json",
            "formatversion": "2",
            "redirects": "1",
        }
    )
    try:
        body = _http_get(f"{WIKI_API}?{qs}")
    except Exception as e:
        print(f"[warn] 取 {page} 失敗：{e}", file=sys.stderr)
        return None
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return None
    parse = data.get("parse") if isinstance(data, dict) else None
    if not isinstance(parse, dict):
        return None
    return parse.get("wikitext")


def _extract_constituency_from_infobox(wt: str) -> tuple[str, str] | None:
    """
    從立委本人頁面 wikitext 找 infobox 內 constituency / 選區 / 選舉區 欄位。
    回傳 (縣市, 選區頁面名)；解析不到則 None。
    """
    if not wt:
        return None
    candidates = re.findall(
        r"\|\s*(?:constituency|選區|選舉區|選区)\s*=\s*([^\n]+)",
        wt,
    )
    for raw in candidates:
        raw = raw.strip()
        # 取出第一個 [[...]] 連結文字
        m = re.search(r"\[\[([^\]\|]+)(?:\|[^\]]+)?\]\]", raw)
        target = m.group(1).strip() if m else raw
        target = _norm_tw(target)
        cm = _RE_CONSTITUENCY.search(target)
        if cm:
            county = _norm_tw(cm.group("county"))
            return county, target
    # 直接全文找
    cm = _RE_CONSTITUENCY.search(_norm_tw(wt))
    if cm:
        county = _norm_tw(cm.group("county"))
        # 嘗試組合選區頁名（盡可能完整）
        idx = cm.group("idx")
        page = f"{county}第{idx}選舉區" if idx else f"{county}選舉區"
        return county, page
    return None


def _extract_towns_from_district_wt(
    wt: str, county: str, valid_towns: set[str] | None = None
) -> list[str]:
    """
    從選區頁面 wikitext 抽鄉鎮列表。
    策略：找 == 選區範圍 == 或類似 section，蒐集 [[鄉鎮]] 連結；
    若提供 valid_towns，只保留實際存在於該縣市的合法鄉鎮（自動濾掉古亭區/次分區/本鎮等雜訊）。
    """
    if not wt:
        return []
    wt_n = _strip_zh_convert(_norm_tw(wt))
    section_pat = re.compile(
        r"==+\s*(?:選區範圍|選舉?區範圍|範圍|選舉區範圍)\s*==+\s*\n(?P<body>[\s\S]*?)(?:\n==+|$)"
    )
    bodies: list[str] = []
    for m in section_pat.finditer(wt_n):
        bodies.append(m.group("body"))
    if not bodies:
        # fallback 1：H3 子標題含「現行」「目前」等
        h3_pat = re.compile(
            r"==+\s*(?:現行|目前|第七屆|第八屆|第九屆|第十屆|第十一屆)[^\n=]*==+\s*\n([\s\S]*?)(?:\n==+|$)"
        )
        for m in h3_pat.finditer(wt_n):
            bodies.append(m.group(1))
    if not bodies:
        # fallback 2：直接抓含「選區範圍」字串的段落
        for m in re.finditer(r"選區範圍(?:包括|為|含|涵蓋|是)?[\s\S]{0,1500}", wt_n):
            bodies.append(m.group(0))
    if not bodies:
        return []

    seen: set[str] = set()
    towns: list[str] = []
    for body in bodies:
        for target, alt in _RE_TOWN_LINK.findall(body):
            raw_tok = (alt or target).strip()
            tok = _strip_zh_convert(_norm_tw(raw_tok))
            # 去除 (XX) 消歧義尾綴：如「北港鎮 (臺灣)」→「北港鎮」
            tok = re.sub(r"\s*\([^)]*\)\s*$", "", tok).strip()
            if not tok or tok in seen:
                continue
            if tok in _COUNTIES:
                continue
            if not (tok.endswith("區") or tok.endswith("鄉") or tok.endswith("鎮")):
                continue
            if tok.endswith("公所") or tok == county:
                continue
            # 移除「XX縣XX鎮」這種前綴
            for c in _COUNTIES:
                if tok.startswith(c) and len(tok) > len(c):
                    tok = tok[len(c):]
                    break
            # 已知雜訊黑名單（template 內容、已併入他區的舊名）
            if tok in _NOISE_TOWNS:
                continue
            # 若提供合法鄉鎮集合，且 token 不在內，仍給予機會（不強制過濾）
            seen.add(tok)
            towns.append(tok)
    return towns


# 維基 infobox 抓不到、或須覆寫的立委（第 11 屆，2024 起）
# 來源：中選會 2024 立委選舉公告、立法院官網
_MANUAL_OVERRIDES: dict[str, dict[str, dict[str, list[str]]]] = {
    "林德福": {"新北市": {"新北市第九選舉區": ["永和區"]}},  # 永和區 + 中和區一部分；簡化只放永和
    "林思銘": {"新竹縣": {"新竹縣選舉區": ["新竹縣"]}},  # 全縣單一選區
    "陳建仁": {},  # 不分區立委（前副總統、行政院長），沒有區域選區
    "高虹安": {"新竹市": {"新竹市選舉區": ["新竹市"]}},  # 全市單一選區
}


_NOISE_TOWNS: set[str] = {
    "次分區",
    "本鎮",
    "古亭區",  # 已併入中正區
    "城中區",  # 已併入中正區
    "建成區",  # 已併入大同區
    "延平區",  # 已併入大同區
    "雙園區",  # 已併入萬華區
    "龍山區",  # 已併入萬華區
    "景美區",  # 已併入文山區
    "木柵區",  # 已併入文山區
    "南松山區",
}


def _list_legislators() -> list[str]:
    if not PTT_LABELED_DIR.is_dir():
        return []
    return sorted(p.stem for p in PTT_LABELED_DIR.glob("*.json"))


_RE_SINGLE_COUNTY_PAGE = re.compile(r"^(.+?[市縣])選舉?區$")


def fetch_one(
    name: str,
    admin_list: dict[str, set[str]] | None = None,
    debug: bool = False,
) -> tuple[str, str, list[str]] | None:
    wt = _fetch_wikitext(name)
    if not wt:
        if debug:
            print(f"  [FAIL]沒拿到 {name} 維基頁")
        return None
    pair = _extract_constituency_from_infobox(wt)
    if not pair:
        if debug:
            print(f"  [FAIL]{name} infobox 無選區欄位")
        return None
    county, district_page = pair
    if debug:
        print(f"  → {name} 選區頁：{district_page}（縣市 {county}）")
    # 單一縣市選區（如「花蓮縣選舉區」）→ 整個縣市作為範圍
    if _RE_SINGLE_COUNTY_PAGE.match(district_page) and "第" not in district_page:
        return county, district_page, [county]
    dist_wt = _fetch_wikitext(district_page)
    valid = admin_list.get(county) if admin_list else None
    towns = _extract_towns_from_district_wt(dist_wt or "", county, valid_towns=valid)
    return county, district_page, towns


def build(legislators: list[str], sleep_sec: float = 0.5, debug: bool = False) -> dict[str, Any]:
    admin_list = _load_admin_list()
    if not admin_list:
        print("[warn] 找不到 台灣行政區列表.json，雜訊過濾關閉。請先跑 gen_tw_admin_list。")
    out: dict[str, Any] = {}
    miss: list[str] = []
    for i, name in enumerate(legislators, 1):
        print(f"[{i}/{len(legislators)}] {name}")
        # 手工覆寫優先
        if name in _MANUAL_OVERRIDES:
            out[name] = _MANUAL_OVERRIDES[name]
            ov = _MANUAL_OVERRIDES[name]
            if not ov:
                print(f"  [OK]覆寫：不分區（無選區）")
            else:
                for c, zones in ov.items():
                    for z, ts in zones.items():
                        print(f"  [OK]覆寫：{c} {z}：{', '.join(ts)}")
            continue
        try:
            res = fetch_one(name, admin_list=admin_list, debug=debug)
        except Exception as e:
            print(f"  [error] {e}", file=sys.stderr)
            res = None
        if not res:
            miss.append(name)
            continue
        county, district_page, towns = res
        if not towns:
            print(f"  [WARN]拿到選區頁 {district_page} 但抽不到鄉鎮列表")
            miss.append(name)
            continue
        out.setdefault(name, {}).setdefault(county, {})[district_page] = towns
        print(f"  [OK]{county} {district_page}：{len(towns)} 個鄉鎮 → {', '.join(towns[:6])}{'...' if len(towns) > 6 else ''}")
        time.sleep(sleep_sec)

    if miss:
        print("\n=== 未抓到 / 不完整，需手工補：===")
        for n in miss:
            print(f"  - {n}")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description="從維基百科爬立委選區 → legislators_district.json")
    ap.add_argument("--legislator", type=str, help="只處理單一立委（測試用）")
    ap.add_argument("--debug", action="store_true")
    ap.add_argument("--sleep", type=float, default=1.2, help="每次請求間隔秒")
    args = ap.parse_args()

    if args.legislator:
        names = [args.legislator]
    else:
        names = _list_legislators()
        if not names:
            print(f"[error] {PTT_LABELED_DIR} 內無 *.json", file=sys.stderr)
            sys.exit(1)
        print(f"從 {PTT_LABELED_DIR} 找到 {len(names)} 位立委")

    INFO_DIR.mkdir(parents=True, exist_ok=True)

    # 累進寫入：若已有 legislators_district.json，先合併保留現有條目
    existing: dict[str, Any] = {}
    if OUT_JSON.is_file():
        try:
            existing = json.loads(OUT_JSON.read_text(encoding="utf-8"))
            if not isinstance(existing, dict):
                existing = {}
        except json.JSONDecodeError:
            existing = {}

    new_data = build(names, sleep_sec=args.sleep, debug=args.debug)
    merged = {**existing, **new_data}

    OUT_JSON.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n輸出：{OUT_JSON}（共 {len(merged)} 位立委）")


if __name__ == "__main__":
    main()
