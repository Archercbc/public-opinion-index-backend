#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
產生 legislators_info/admin_zh_en.json：縣市/鄉鎮 中→英 對照表
資料來源：交通部高速公路局 PDF「臺灣地區鄉鎮市區級以上行政區域名稱中英對照表」
        （98.6.1 國際慣用名版本，使用漢語拼音）

PDF 是 2010 年改制前版本（如「臺北縣板橋市」），但羅馬拼音是官方標準。
腳本：
  1) 從 PDF 抽出「中文行政區 + 英文」配對
  2) 抽主體（去掉「市/鄉/鎮/區/縣」與「City/Township/Town/District/County」後綴）
     建主體中→英對照
  3) 對當前 GeoJSON 內的所有鄉鎮：用「主體」lookup → 套當前後綴
     （如「板橋」→ "Banqiao"，加「區」→ "Banqiao District"）

使用：
  python -m analytics.modularit_eigenvactor.gen_admin_zh_en
"""
from __future__ import annotations

import io
import json
import re
import sys
from pathlib import Path
from typing import Any

if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

import pdfplumber

_BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
INFO_DIR = _BACKEND_ROOT / "legislators_info"
TOWN_GEOJSON = INFO_DIR / "twTown1982.geo.json"
ADMIN_LIST = INFO_DIR / "台灣行政區列表.json"
PDF_PATH = INFO_DIR / "admin_zh_en.pdf"
OUT_JSON = INFO_DIR / "admin_zh_en.json"

_COUNTY_EN: dict[str, str] = {
    # 6 直轄市
    "臺北市": "Taipei City",
    "新北市": "New Taipei City",
    "桃園市": "Taoyuan City",
    "臺中市": "Taichung City",
    "臺南市": "Tainan City",
    "高雄市": "Kaohsiung City",
    # 縣轄市與縣
    "基隆市": "Keelung City",
    "新竹市": "Hsinchu City",
    "嘉義市": "Chiayi City",
    "新竹縣": "Hsinchu County",
    "苗栗縣": "Miaoli County",
    "彰化縣": "Changhua County",
    "南投縣": "Nantou County",
    "雲林縣": "Yunlin County",
    "嘉義縣": "Chiayi County",
    "屏東縣": "Pingtung County",
    "宜蘭縣": "Yilan County",
    "花蓮縣": "Hualien County",
    "臺東縣": "Taitung County",
    "澎湖縣": "Penghu County",
    "金門縣": "Kinmen County",
    "連江縣": "Lienchiang County",
}

_SUFFIX_ZH_EN: dict[str, str] = {
    "區": "District",
    "鄉": "Township",
    "鎮": "Town",
    "市": "City",
    "縣": "County",
}

# PDF 行格式：「{主體中}{後綴中} {English Body} {English Suffix}」
# 後綴中：市/縣/區/鄉/鎮
# English Suffix：City/County/District/Township/Town
_RE_LINE = re.compile(
    r"([一-鿿]+)(市|縣|區|鄉|鎮)\s+"
    r"([A-Z][A-Za-z\s\-’'`a-z]+?)\s+"
    r"(City|County|District|Township|Town)\b"
)


def _norm_tw(s: str) -> str:
    return (s or "").strip().replace("台", "臺")


def parse_pdf(path: Path) -> dict[str, str]:
    """從 PDF 抽「主體中文 → 主體英文」對照（去掉後綴）。"""
    body_map: dict[str, str] = {}
    if not path.is_file():
        print(f"[warn] 找不到 PDF：{path}", file=sys.stderr)
        return body_map
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            for m in _RE_LINE.finditer(text):
                zh_body = _norm_tw(m.group(1).strip())
                en_body = m.group(3).strip()
                # 清掉中間多餘空白
                en_body = re.sub(r"\s+", "", en_body)
                if zh_body and en_body:
                    # 同主體出現多次（如「臺北」）以第一次為準
                    body_map.setdefault(zh_body, en_body)
    return body_map


def town_to_en(name: str, body_map: dict[str, str]) -> str:
    """中文行政區 → 英文（套官方主體拼音 + 當前後綴）。"""
    if not name:
        return ""
    n = _norm_tw(name)
    if n in _COUNTY_EN:
        return _COUNTY_EN[n]
    suffix = n[-1]
    body = n[:-1]
    en_suffix = _SUFFIX_ZH_EN.get(suffix, "")
    if not en_suffix:
        # 找不到後綴：直接 fallback
        return n
    en_body = body_map.get(body)
    if not en_body:
        # 主體查不到：用首字 + 拼音（fallback）
        try:
            from pypinyin import lazy_pinyin
            sylls = lazy_pinyin(body)
            en_body = (sylls[0].capitalize() + "".join(sylls[1:])) if sylls else body
        except ImportError:
            en_body = body
    return f"{en_body} {en_suffix}".strip()


def main() -> None:
    INFO_DIR.mkdir(parents=True, exist_ok=True)

    # 1) 解析 PDF
    body_map = parse_pdf(PDF_PATH)
    print(f"PDF 解析：{len(body_map)} 個主體對照")
    if body_map:
        for k in list(body_map.keys())[:8]:
            print(f"  {k} → {body_map[k]}")

    # 2) 收集當前所有鄉鎮中文名（從 GeoJSON + 台灣行政區列表）
    all_towns: set[str] = set()
    if TOWN_GEOJSON.is_file():
        geo = json.loads(TOWN_GEOJSON.read_text(encoding="utf-8"))
        for ft in geo.get("features", []):
            prop = ft.get("properties", {}) or {}
            t = _norm_tw(prop.get("TOWNNAME") or "")
            if t:
                all_towns.add(t)
    if ADMIN_LIST.is_file():
        raw = json.loads(ADMIN_LIST.read_text(encoding="utf-8"))
        root = raw.get("台灣") if isinstance(raw, dict) else None
        if isinstance(root, dict):
            for sub in root.values():
                if isinstance(sub, dict):
                    for t in sub.keys():
                        all_towns.add(_norm_tw(t))

    # 3) 映射
    town_en: dict[str, str] = {}
    miss: list[str] = []
    for t in sorted(all_towns):
        en = town_to_en(t, body_map)
        town_en[t] = en
        if t[:-1] not in body_map:
            miss.append(t)

    out: dict[str, Any] = {
        "縣市": _COUNTY_EN,
        "鄉鎮": town_en,
    }
    OUT_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n輸出：{OUT_JSON}")
    print(f"縣市 {len(_COUNTY_EN)} 筆，鄉鎮 {len(town_en)} 筆")
    print(f"PDF 對應到主體 {len(town_en) - len(miss)} 筆，pypinyin fallback {len(miss)} 筆")
    if miss:
        print(f"fallback 樣本：{', '.join(miss[:8])}")
    print("\n樣本：")
    for k in ("板橋區", "麥寮鄉", "北港鎮", "斗六市", "信義區", "淡水區", "桃園區", "新店區"):
        if k in town_en:
            print(f"  {k} → {town_en[k]}")


if __name__ == "__main__":
    main()
