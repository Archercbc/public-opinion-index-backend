#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
PTT 留言：行政區分布、本命選區內外、情感×選區 — 圖表與指標（可寫入報告）

資料來源：
  - 留言與 ip 行政區：backend/backups/data/ptt/legislator/{立委}.json
  - 情感標籤：backend/labeled/ptt/{立委}.json（留言情感）
  - 選區鄉鎮：backend/legislators_info/legislators_district.json

每位使用者（comment_author／使用者）在同一立委下只計一次：
  - 若任一次 IP 落於本命選區 → 推估行政區取「落在選區內」列之 ip行政區 的眾數；
  - 否則推估行政區取全部列 ip行政區 之眾數。

產出（預設 analytics/outputs/ptt_district_report/）：
  1) {立委}_選區情感報告.png（行政區 Top10、選區內外圓餅、依月份 POS/NEG 則數折線）
  2) {立委}_ptt_users_map.png（靜態地圖：左全台、右本命縣市行政區）
  3) {立委}_指標.json（欄位名稱皆為中文）

使用：
  cd backend
  python -m analytics.modularit_eigenvactor.ptt_district_sentiment_report --legislator 丁學忠
  python -m analytics.modularit_eigenvactor.ptt_district_sentiment_report --all
"""

from __future__ import annotations
import argparse
import hashlib
import io
import json
import re
import sys

# Windows console 預設 cp950，遇到非中文常用字（如「崐」）會炸：強制 stdout/stderr 為 utf-8
if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

_BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent

PTT_LEGISLATOR_DIR = _BACKEND_ROOT / "backups" / "data" / "ptt" / "legislator"
# labeled（已標情感）資料來源：預設改為 analytics/ptt（labeled-only 模式）
PTT_LABELED_DIR = _BACKEND_ROOT / "analytics" / "ptt"
LEGISLATORS_DISTRICT_JSON = _BACKEND_ROOT / "legislators_info" / "legislators_district.json"
TW_ADMIN_LIST_JSON = _BACKEND_ROOT / "legislators_info" / "台灣行政區列表.json"
TW_TOWN_CENTROIDS_JSON = _BACKEND_ROOT / "legislators_info" / "tw_town_centroids.json"
TW_COUNTY_GEOJSON = _BACKEND_ROOT / "legislators_info" / "twCounty2010.geo.json"
TW_TOWN_GEOJSON = _BACKEND_ROOT / "legislators_info" / "twTown1982.geo.json"
DEFAULT_OUT_DIR = _BACKEND_ROOT / "analytics" / "outputs" / "ptt_district_report"


def _zh_font() -> None:
    import matplotlib.pyplot as plt

    plt.rcParams["font.sans-serif"] = [
        "Microsoft JhengHei",
        "Microsoft YaHei",
        "SimHei",
        "DejaVu Sans",
    ]
    plt.rcParams["axes.unicode_minus"] = False


def load_json(path: Path) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _norm_tw(s: str) -> str:
    """臺/台 統一為 臺，利於與圖資鍵比對。"""
    return (s or "").strip().replace("台", "臺")


def _norm_county_name(s: str) -> str:
    """行政區圖資縣市別名歸一（解決 twTown1982 舊縣市名稱）。"""
    c = _norm_tw(s)
    alias = {
        "桃園縣": "桃園市",
        "臺北縣": "新北市",
        "臺中縣": "臺中市",
        "臺南縣": "臺南市",
        "高雄縣": "高雄市",
    }
    return alias.get(c, c)


def _load_tw_centroids() -> tuple[dict[str, list[float]], dict[str, list[float]]]:
    """優先讀 台灣行政區列表.json，回傳 (縣市|行政區 -> [lat,lon], 縣市中心)。"""
    towns: dict[str, list[float]] = {}
    county: dict[str, list[float]] = {}
    if TW_ADMIN_LIST_JSON.is_file():
        raw = load_json(TW_ADMIN_LIST_JSON)
        root = raw.get("台灣") if isinstance(raw, dict) else None
        if isinstance(root, dict):
            for city, districts in root.items():
                c = _norm_tw(str(city))
                if not isinstance(districts, dict):
                    continue
                lat_sum = 0.0
                lon_sum = 0.0
                n = 0
                for dist, meta in districts.items():
                    if not isinstance(meta, dict):
                        continue
                    try:
                        lon = float(str(meta.get("longitude", "")).strip())
                        lat = float(str(meta.get("latitude", "")).strip())
                    except ValueError:
                        continue
                    d = _norm_tw(str(dist))
                    towns[f"{c}|{d}"] = [lat, lon]
                    lat_sum += lat
                    lon_sum += lon
                    n += 1
                if n > 0:
                    county[c] = [lat_sum / n, lon_sum / n]
            if towns:
                return towns, county

    # fallback：舊座標檔
    if not TW_TOWN_CENTROIDS_JSON.is_file():
        return {}, {}
    old_raw = load_json(TW_TOWN_CENTROIDS_JSON)
    if not isinstance(old_raw, dict):
        return {}, {}
    cc = old_raw.pop("COUNTY_CENTERS", None)
    if isinstance(cc, dict):
        for k, v in cc.items():
            if isinstance(v, (list, tuple)) and len(v) >= 2:
                county[_norm_tw(str(k))] = [float(v[0]), float(v[1])]
    for k, v in old_raw.items():
        if k == "README" or not isinstance(k, str):
            continue
        if isinstance(v, (list, tuple)) and len(v) >= 2 and "|" in k:
            towns[_norm_tw(k)] = [float(v[0]), float(v[1])]
    return towns, county


def _lookup_town_latlon(
    縣市: str,
    行政區: str,
    town_map: dict[str, list[float]],
    county_map: dict[str, list[float]],
) -> tuple[float, float] | None:
    c = _norm_tw(縣市)
    d = _norm_tw(行政區)
    if not c or not d:
        return None
    key = f"{c}|{d}"
    if key in town_map:
        p = town_map[key]
        return p[0], p[1]
    # 離島整縣等
    for suf in ("全區", "全縣", "全國"):
        if d.endswith(suf) and f"{c}|{c}" in town_map:
            p = town_map[f"{c}|{c}"]
            return p[0], p[1]
    if c in county_map:
        p = county_map[c]
        return p[0], p[1]
    return None


def _jitter_user(uid: str, lat: float, lon: float) -> tuple[float, float]:
    """同一行政區多點不重疊：依使用者 id 穩定小偏移（約 ±0.04°）。"""
    h = hashlib.sha256(uid.encode("utf-8")).digest()
    jx = (int.from_bytes(h[:2], "big") / 65535.0 - 0.5) * 0.08
    jy = (int.from_bytes(h[2:4], "big") / 65535.0 - 0.5) * 0.08
    return lat + jx, lon + jy


def _users_ip_city(rows: list[dict[str, Any]], 推估區: str | None) -> str:
    """與推估行政區最一致之 ip 縣市；否則眾數。"""
    cities: list[str] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        d = (row.get("ip行政區") or "").strip()
        cy = (row.get("ip城市") or "").strip()
        if not cy:
            continue
        if 推估區 and d == 推估區:
            return cy
        cities.append(cy)
    if not cities:
        return ""
    return Counter(cities).most_common(1)[0][0]


def _get_leg_home_counties(立委: str, district_map: dict[str, Any]) -> set[str]:
    entry = district_map.get(立委)
    if not isinstance(entry, dict):
        return set()
    return {_norm_county_name(c) for c in entry.keys()}


def _get_leg_home_districts(
    立委: str, district_map: dict[str, Any]
) -> tuple[dict[str, set[str]], set[str]]:
    """
    回傳：
      - county_to_dists: 縣市 -> 該立委正式選區行政區集合
      - whole_county: 該立委為全縣市選區之縣市集合
    """
    county_to_dists: dict[str, set[str]] = defaultdict(set)
    whole_county: set[str] = set()
    entry = district_map.get(立委)
    if not isinstance(entry, dict):
        return county_to_dists, whole_county
    for city, zones in entry.items():
        c = _norm_county_name(city)
        if not isinstance(zones, dict):
            continue
        for _, dist_list in zones.items():
            if not isinstance(dist_list, list):
                continue
            for d in dist_list:
                d_norm = _norm_tw(str(d))
                if d_norm in ("基隆市全區", c):
                    whole_county.add(c)
                else:
                    county_to_dists[c].add(d_norm)
    return county_to_dists, whole_county


def _format_leg_district_desc(立委: str, district_map: dict[str, Any]) -> str:
    entry = district_map.get(立委)
    if not isinstance(entry, dict):
        return "未設定"
    parts: list[str] = []
    for city, zones in entry.items():
        if not isinstance(zones, dict):
            continue
        for zone_name, dist_list in zones.items():
            if isinstance(dist_list, list):
                parts.append(f"{city} {zone_name}({','.join(dist_list)})")
    return "；".join(parts) if parts else "未設定"


def _sentiment_color(pos: int, neg: int) -> str:
    if pos + neg <= 0:
        return "#9E9E9E"
    r = pos / (pos + neg)
    if r >= 0.6:
        return "#1565C0"
    if r >= 0.4:
        return "#7B1FA2"
    return "#C62828"


def _ensure_geojson(path: Path, url: str) -> dict[str, Any] | None:
    """本機無圖資時自動下載一次並快取。"""
    if not path.is_file():
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with urllib.request.urlopen(url, timeout=30) as r:
                data = r.read()
            path.write_bytes(data)
        except Exception as e:
            print(f"[warn] 下載圖資失敗 {url}: {e}", file=sys.stderr)
            return None
    try:
        return load_json(path)
    except Exception as e:
        print(f"[warn] 讀取圖資失敗 {path}: {e}", file=sys.stderr)
        return None


def _get_feature_prop(feature: dict[str, Any], key: str) -> str:
    v = feature.get("properties", {}).get(key, "")
    return str(v or "").strip()


def _extract_city_dist_from_feature(feature: dict[str, Any]) -> tuple[str, str]:
    city = _norm_county_name(_get_feature_prop(feature, "COUNTYNAME"))
    dist = _norm_tw(_get_feature_prop(feature, "TOWNNAME"))
    if city and dist:
        return city, dist
    name = _norm_tw(_get_feature_prop(feature, "name"))
    if "/" in name:
        c, d = name.split("/", 1)
        return _norm_county_name(c), _norm_tw(d)
    return city, dist


def _fill_feature(ax, feature: dict[str, Any], color: str, alpha: float = 0.85) -> None:
    """Heatmap 圖層：把整個 polygon 填上指定顏色（含透明度）。"""
    geom = feature.get("geometry", {})
    gtype = geom.get("type")
    coords = geom.get("coordinates", [])
    if gtype == "Polygon":
        polys = [coords]
    elif gtype == "MultiPolygon":
        polys = coords
    else:
        return
    for poly in polys:
        if not poly:
            continue
        ring = poly[0]
        xs = [pt[0] for pt in ring if isinstance(pt, list) and len(pt) >= 2]
        ys = [pt[1] for pt in ring if isinstance(pt, list) and len(pt) >= 2]
        if xs and ys:
            ax.fill(xs, ys, color=color, alpha=alpha, zorder=1, linewidth=0)


def _plot_feature_boundary(ax, feature: dict[str, Any], color: str = "black", lw: float = 0.6) -> None:
    geom = feature.get("geometry", {})
    gtype = geom.get("type")
    coords = geom.get("coordinates", [])

    def draw_ring(ring: list[list[float]]) -> None:
        xs = [pt[0] for pt in ring if isinstance(pt, list) and len(pt) >= 2]
        ys = [pt[1] for pt in ring if isinstance(pt, list) and len(pt) >= 2]
        if xs and ys:
            ax.plot(xs, ys, color=color, linewidth=lw, zorder=1)

    if gtype == "Polygon":
        for ring in coords:
            draw_ring(ring)
    elif gtype == "MultiPolygon":
        for poly in coords:
            for ring in poly:
                draw_ring(ring)


_ADMIN_ZH_EN_PATH = _BACKEND_ROOT / "legislators_info" / "admin_zh_en.json"
_ADMIN_ZH_EN_CACHE: dict[str, dict[str, str]] | None = None


def _load_admin_zh_en() -> dict[str, dict[str, str]]:
    global _ADMIN_ZH_EN_CACHE
    if _ADMIN_ZH_EN_CACHE is not None:
        return _ADMIN_ZH_EN_CACHE
    if _ADMIN_ZH_EN_PATH.is_file():
        try:
            raw = json.loads(_ADMIN_ZH_EN_PATH.read_text(encoding="utf-8"))
            _ADMIN_ZH_EN_CACHE = {
                "縣市": dict(raw.get("縣市", {})),
                "鄉鎮": dict(raw.get("鄉鎮", {})),
            }
            return _ADMIN_ZH_EN_CACHE
        except Exception:
            pass
    _ADMIN_ZH_EN_CACHE = {"縣市": {}, "鄉鎮": {}}
    return _ADMIN_ZH_EN_CACHE


def _en_county(name: str) -> str:
    m = _load_admin_zh_en()["縣市"]
    return m.get(_norm_tw(name), name)


def _en_town(name: str) -> str:
    m = _load_admin_zh_en()["鄉鎮"]
    return m.get(_norm_tw(name), name)


# 北部縣市標籤偏移（避開臺北/新北/基隆/桃園/宜蘭擠在一起）
# (dx, dy) 以經緯度為單位（約 0.1 度 = 10km）
_COUNTY_LABEL_OFFSET: dict[str, tuple[float, float]] = {
    "臺北市": (0.55, 0.20),    # 推右上
    "新北市": (-0.55, 0.40),   # 推左上
    "基隆市": (0.55, 0.55),    # 推右上更高
    "桃園市": (-0.65, 0.05),   # 推左
    "宜蘭縣": (0.55, -0.20),   # 推右下
    "嘉義市": (-0.45, 0.0),    # 嘉義市嘉義縣相疊
    "新竹市": (-0.55, 0.10),   # 新竹市/縣相疊
    "新竹縣": (-0.40, -0.30),  # 推左下
    "連江縣": (0.0, -0.5),     # 馬祖位置太北，往下移避開標題
    "金門縣": (0.5, 0.0),      # 金門位置最西，往右移
}


_I18N_EN = {
    "suptitle_l": "Taiwan-wide Commenter Distribution",
    "subtitle_l": "Taiwan: Discussion Volume by County",
    "suptitle_r": "Home Constituency Detail",
    "subtitle_r": "Home County Detail (red border = Home District)",
    "cbar": "Discussion Volume (commenters)",
    "meta_l": "Total Commenters: {total:,}   |   Home County: {home:,} ({pct:.1f}%)   |   Color = Discussion Volume   |   Red box = Home County",
    "meta_r": "Home District Commenters: {home:,} ({pct:.2f}% of all)   |   District: {desc}",
}
_I18N_CN = {
    "suptitle_l": "全台留言者分布",
    "subtitle_l": "台灣各縣市討論量",
    "suptitle_r": "本命選區詳圖",
    "subtitle_r": "本命縣市詳圖（紅線＝本命選區）",
    "cbar": "討論量（留言者數）",
    "meta_l": "留言者總數：{total:,}　|　本命縣市：{home:,} ({pct:.1f}%)　|　顏色＝討論量　|　紅框＝本命縣市",
    "meta_r": "本命選區留言者：{home:,}（佔全部 {pct:.2f}%）　|　選區範圍：{desc}",
}


def 寫入ptt使用者地圖html(
    立委: str,
    out_path_taiwan: Path,
    out_path_home: Path,
    leg_by_u: dict[str, list[dict[str, Any]]],
    user_geo: dict[str, tuple[str | None, bool]],
    lab_by_u: dict[str, list[dict[str, Any]]],
    district_map: dict[str, Any],
    lang: str = "EN",
    font_scale: float = 1.0,
) -> bool:
    """輸出單一 PNG：左全台縣市圖；右本命縣市行政區放大圖。"""
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        print("[warn] 未安裝 matplotlib，略過地圖 PNG。pip install matplotlib", file=sys.stderr)
        return False

    town_map, county_map = _load_tw_centroids()
    home_counties = _get_leg_home_counties(立委, district_map)
    home_dists_map, whole_county = _get_leg_home_districts(立委, district_map)
    district_desc = _format_leg_district_desc(立委, district_map)
    if lang == "EN":
        # 把 desc 內中文行政區/縣市名翻譯
        entry = district_map.get(立委) or {}
        if isinstance(entry, dict) and entry:
            parts: list[str] = []
            for city, zones in entry.items():
                if isinstance(zones, dict):
                    for zone_name, dist_list in zones.items():
                        if isinstance(dist_list, list):
                            en_dists = [_en_town(_norm_tw(d)) for d in dist_list]
                            parts.append(f"{_en_county(city)} ({', '.join(en_dists)})")
            district_desc = "; ".join(parts) if parts else "n/a"
        else:
            district_desc = "n/a"
    if not home_counties:
        print(f"[warn] 找不到 {立委} 的本命選區縣市，略過地圖。", file=sys.stderr)
        return False

    county_stats: dict[str, dict[str, int]] = defaultdict(
        lambda: {"pos": 0, "neg": 0, "neu": 0, "total": 0}
    )
    district_stats: dict[str, dict[str, Any]] = {}

    for uid, rows in leg_by_u.items():
        推估區, _選內 = user_geo.get(uid, (None, False))
        if not 推估區:
            continue
        縣市 = _users_ip_city(rows, 推估區)
        if not 縣市:
            continue
        c = _norm_county_name(縣市)
        d = _norm_tw(推估區)
        lab = _使用者情感眾數(lab_by_u.get(uid) or [])
        sk = "pos" if lab == "POSITIVE" else ("neg" if lab == "NEGATIVE" else "neu")

        county_stats[c][sk] += 1
        county_stats[c]["total"] += 1

        k = f"{c}|{d}"
        if k not in district_stats:
            district_stats[k] = {
                "縣市": c,
                "行政區": d,
                "pos": 0,
                "neg": 0,
                "neu": 0,
                "total": 0,
            }
        district_stats[k][sk] += 1
        district_stats[k]["total"] += 1

    # 左圖：全台縣市
    c_lats: list[float] = []
    c_lons: list[float] = []
    c_sizes: list[int] = []
    c_colors: list[str] = []
    c_texts: list[str] = []
    c_names: list[str] = []
    c_total_max = max((v["total"] for v in county_stats.values()), default=1)
    for cname, st in county_stats.items():
        ll = county_map.get(cname)
        if not ll:
            continue
        total = st["total"]
        size = max(10, int(50 * (total / c_total_max) ** 0.6 + 8))
        c_lats.append(float(ll[0]))
        c_lons.append(float(ll[1]))
        c_sizes.append(size)
        c_colors.append(_sentiment_color(st["pos"], st["neg"]))
        c_names.append(cname)
        c_texts.append(
            f"<b>{cname}</b>{' ★本命選區' if cname in home_counties else ''}<br>"
            f"留言者:{total}人<br>POS:{st['pos']} NEG:{st['neg']} 未標:{st['neu']}"
        )

    # 右圖：本命縣市鄉鎮（名稱全顯示；人數僅有資料者）
    d_lats: list[float] = []
    d_lons: list[float] = []
    d_sizes: list[int] = []
    d_colors: list[str] = []
    d_texts: list[str] = []
    d_names: list[str] = []
    # 顯示本命縣市中的所有有資料行政區
    d_pool: list[dict[str, Any]] = [v for v in district_stats.values() if v["縣市"] in home_counties]
    d_total_max = max((v["total"] for v in d_pool), default=1)
    for st in d_pool:
        ll = _lookup_town_latlon(st["縣市"], st["行政區"], town_map, county_map)
        if not ll:
            continue
        total = st["total"]
        size = max(10, int(52 * (total / d_total_max) ** 0.6 + 9))
        d_lats.append(float(ll[0]))
        d_lons.append(float(ll[1]))
        d_sizes.append(size)
        d_colors.append(_sentiment_color(st["pos"], st["neg"]))
        d_names.append(st["行政區"])
        d_texts.append(
            f"<b>{st['縣市']} {st['行政區']}</b><br>"
            f"留言者:{total}人<br>POS:{st['pos']} NEG:{st['neg']} 未標:{st['neu']}"
        )

    if not c_lats:
        print("[warn] 無可座標化資料，未產出地圖 PNG。", file=sys.stderr)
        return False

    county_geo = _ensure_geojson(
        TW_COUNTY_GEOJSON,
        "https://raw.githubusercontent.com/g0v/twgeojson/master/json/twCounty2010.geo.json",
    )
    town_geo = _ensure_geojson(
        TW_TOWN_GEOJSON,
        "https://raw.githubusercontent.com/g0v/twgeojson/master/json/twTown1982.geo.json",
    )
    if not county_geo or not town_geo:
        return False

    _zh_font()
    cmap_heat = plt.get_cmap("OrRd")
    t = _I18N_CN if lang == "CN" else _I18N_EN
    fs = font_scale  # 字級縮放
    # 行政區名顯示函式（EN 模式翻譯成英文）
    show_county = (lambda x: _en_county(x)) if lang == "EN" else (lambda x: x)
    show_town = (lambda x: _en_town(x)) if lang == "EN" else (lambda x: x)
    home_county_total = sum(county_stats.get(c, {}).get("total", 0) for c in home_counties)
    grand_total = sum(s.get("total", 0) for s in county_stats.values())
    home_pct = (home_county_total / grand_total * 100.0) if grand_total else 0.0

    # ═══════════════════════════════════════════════════════════
    # 第 1 張：全台縣市熱力圖（獨立 PNG）
    # ═══════════════════════════════════════════════════════════
    fig_l, ax_l = plt.subplots(1, 1, figsize=(11, 12))
    fig_l.patch.set_facecolor("#FAFAFA")

    c_total_max_geo = max((s.get("total", 0) for s in county_stats.values()), default=1) or 1
    # Layer 1：縣市 polygon 熱力填色
    for ft in county_geo.get("features", []):
        cname = _norm_county_name(
            _get_feature_prop(ft, "COUNTYNAME") or _get_feature_prop(ft, "name")
        )
        st = county_stats.get(cname, {"total": 0})
        total = st.get("total", 0)
        if total > 0:
            intensity = (total / c_total_max_geo) ** 0.55
            _fill_feature(ax_l, ft, color=cmap_heat(0.18 + 0.72 * intensity), alpha=0.88)
        else:
            _fill_feature(ax_l, ft, color="#EEEEEE", alpha=0.55)
    # Layer 2：縣市邊界（本命縣市加粗紅）
    for ft in county_geo.get("features", []):
        cname = _norm_county_name(
            _get_feature_prop(ft, "COUNTYNAME") or _get_feature_prop(ft, "name")
        )
        is_home = cname in home_counties
        _plot_feature_boundary(
            ax_l,
            ft,
            color=("#B71C1C" if is_home else "#444444"),
            lw=(2.0 if is_home else 0.6),
        )
    ax_l.set_xlim(118.3, 123.0)  # 加大留給北部 leader line 偏移空間
    ax_l.set_ylim(21.6, 26.0)
    ax_l.set_aspect("equal")
    ax_l.set_xticks([])
    ax_l.set_yticks([])
    for spine in ax_l.spines.values():
        spine.set_visible(False)
    ax_l.set_title(t["subtitle_l"], fontsize=17 * fs, fontweight="bold", pad=12)
    # Layer 3：縣市標籤（Home 縣市 + 大、粗、紅框）
    for cname, ll in county_map.items():
        lon, lat = ll[1], ll[0]
        st = county_stats.get(cname, {"total": 0, "pos": 0, "neg": 0})
        total = st.get("total", 0)
        is_home = cname in home_counties
        cname_disp = show_county(cname)
        # 對擠在一起的北部縣市加 leader line 偏移；本命縣市留在原位（醒目）
        offset = None if is_home else _COUNTY_LABEL_OFFSET.get(cname)
        if offset:
            tx, ty = lon + offset[0], lat + offset[1]
            # leader line 連質心
            ax_l.plot(
                [lon, tx], [lat, ty],
                color="#888", linewidth=0.7, zorder=5, alpha=0.7,
            )
            # 質心小點
            ax_l.scatter([lon], [lat], s=10, c=["#333"], zorder=5, edgecolors="white", linewidths=0.5)
        else:
            tx, ty = lon, lat

        if is_home:
            ax_l.text(
                tx, ty, f"{cname_disp}\n{total}",
                fontsize=15 * fs, fontweight="bold", color="#B71C1C",
                ha="center", va="center", zorder=8,
                bbox=dict(facecolor="white", edgecolor="#B71C1C", boxstyle="round,pad=0.35", linewidth=1.8),
            )
        elif total > 0:
            ax_l.text(
                tx, ty, f"{cname_disp}\n{total}",
                fontsize=11 * fs, fontweight="bold", color="#212121",
                ha="center", va="center", zorder=6,
                bbox=dict(facecolor="white", edgecolor="#999", boxstyle="round,pad=0.22", linewidth=0.5, alpha=0.85),
            )
        else:
            ax_l.text(
                tx, ty, cname_disp,
                fontsize=9.5 * fs, color="#666",
                ha="center", va="center", zorder=4, alpha=0.85,
            )

    # 左圖收尾：colorbar + metadata + 存檔
    if c_total_max_geo > 0 and grand_total > 0:
        from matplotlib.cm import ScalarMappable
        from matplotlib.colors import Normalize
        sm = ScalarMappable(norm=Normalize(vmin=0, vmax=c_total_max_geo), cmap=cmap_heat)
        sm.set_array([])
        cbar = fig_l.colorbar(sm, ax=ax_l, fraction=0.028, pad=0.02, shrink=0.6)
        cbar.set_label(t["cbar"], fontsize=11 * fs, fontweight="bold")
        cbar.ax.tick_params(labelsize=10 * fs)
    fig_l.suptitle(
        f"{立委} — {t['suptitle_l']}",
        fontsize=18 * fs, fontweight="bold", y=0.99,
    )
    fig_l.text(
        0.5, 0.05,
        t["meta_l"].format(total=grand_total, home=home_county_total, pct=home_pct),
        ha="center", fontsize=11 * fs, color="#444", style="italic",
    )
    fig_l.tight_layout(rect=[0, 0.06, 1, 0.96])
    out_path_taiwan.parent.mkdir(parents=True, exist_ok=True)
    fig_l.savefig(out_path_taiwan, dpi=180, bbox_inches="tight", facecolor=fig_l.get_facecolor())
    plt.close(fig_l)

    # ═══════════════════════════════════════════════════════════
    # 第 2 張：本命選區詳細地圖（獨立 PNG）
    # ═══════════════════════════════════════════════════════════
    fig_r, ax_r = plt.subplots(1, 1, figsize=(20, 18))
    fig_r.patch.set_facecolor("#FAFAFA")

    # ─── 右圖：本命縣市鄉鎮 Heatmap（Layer-based）─────────────
    selected_keys: set[tuple[str, str]] = set()
    for c, ds in home_dists_map.items():
        for d in ds:
            selected_keys.add((c, d))
    for c in whole_county:
        selected_keys.add((c, "__ALL__"))

    town_stats_map: dict[tuple[str, str], dict[str, Any]] = {}
    for v in district_stats.values():
        if v["縣市"] in home_counties:
            town_stats_map[(v["縣市"], v["行政區"])] = v
    t_total_max = max((v["total"] for v in town_stats_map.values()), default=1) or 1

    right_features: list[dict[str, Any]] = []
    right_names: list[tuple[str, str, float, float, bool]] = []
    for ft in town_geo.get("features", []):
        c, d = _extract_city_dist_from_feature(ft)
        if c not in home_counties:
            continue
        right_features.append(ft)
        st = town_stats_map.get((c, d), {"total": 0})
        total = st.get("total", 0)
        # Layer 1：鄉鎮 heatmap fill
        if total > 0:
            intensity = (total / t_total_max) ** 0.55
            _fill_feature(ax_r, ft, color=cmap_heat(0.18 + 0.72 * intensity), alpha=0.88)
        else:
            _fill_feature(ax_r, ft, color="#F5F5F5", alpha=0.45)
        # Layer 2：鄉鎮邊界（本命選區紅粗邊）
        is_sel = (c, "__ALL__") in selected_keys or (c, d) in selected_keys
        _plot_feature_boundary(
            ax_r, ft,
            color=("#D32F2F" if is_sel else "#777"),
            lw=(2.6 if is_sel else 0.5),
        )
        ll = _lookup_town_latlon(c, d, town_map, county_map)
        if ll is not None:
            right_names.append((c, d, ll[1], ll[0], is_sel))

    # Layer 3：鄉鎮標籤（本命選區內：大字、粗體、紅框）
    # 字級對應 figsize 17×15，用較小框 + 半透明避免擠壓
    for c, d, lon, lat, is_sel in right_names:
        st = town_stats_map.get((c, d), {"total": 0})
        total = st.get("total", 0)
        d_disp = show_town(d)
        if total == 0:
            ax_r.text(
                lon, lat, d_disp,
                fontsize=(9.5 if is_sel else 7.5) * fs,
                fontweight="bold" if is_sel else "normal",
                color="#B71C1C" if is_sel else "#666",
                ha="center", va="center", zorder=3, alpha=0.9,
            )
        else:
            if is_sel:
                ax_r.text(
                    lon, lat, f"{d_disp} {total}",
                    fontsize=12 * fs, fontweight="bold", color="#B71C1C",
                    ha="center", va="center", zorder=8,
                    bbox=dict(
                        facecolor="white", edgecolor="#B71C1C",
                        boxstyle="round,pad=0.18", linewidth=1.6, alpha=0.95,
                    ),
                )
            else:
                ax_r.text(
                    lon, lat, f"{d_disp} {total}",
                    fontsize=10 * fs, fontweight="bold", color="#212121",
                    ha="center", va="center", zorder=6,
                    bbox=dict(
                        facecolor="white", edgecolor="#888",
                        boxstyle="round,pad=0.14", linewidth=0.5, alpha=0.85,
                    ),
                )

    # 右圖視窗範圍
    if right_features:
        xs: list[float] = []
        ys: list[float] = []
        for ft in right_features:
            geom = ft.get("geometry", {})
            gtype = geom.get("type")
            coords = geom.get("coordinates", [])
            if gtype == "Polygon":
                polys = [coords]
            elif gtype == "MultiPolygon":
                polys = coords
            else:
                polys = []
            for poly in polys:
                for ring in poly:
                    for pt in ring:
                        if isinstance(pt, list) and len(pt) >= 2:
                            xs.append(pt[0]); ys.append(pt[1])
        if xs and ys:
            xpad = max(0.08, (max(xs) - min(xs)) * 0.06)
            ypad = max(0.08, (max(ys) - min(ys)) * 0.06)
            ax_r.set_xlim(min(xs) - xpad, max(xs) + xpad)
            ax_r.set_ylim(min(ys) - ypad, max(ys) + ypad)
    ax_r.set_aspect("equal")
    ax_r.set_xticks([])
    ax_r.set_yticks([])
    for spine in ax_r.spines.values():
        spine.set_visible(False)
    ax_r.set_title(
        t["subtitle_r"],
        fontsize=17 * fs, fontweight="bold", pad=12,
    )

    # 右圖收尾：colorbar + metadata + 存檔
    home_district_total = sum(
        v["total"] for k, v in town_stats_map.items()
        if (k[0], "__ALL__") in selected_keys or k in selected_keys
    )
    home_district_pct = (home_district_total / grand_total * 100.0) if grand_total else 0.0
    if t_total_max > 0 and town_stats_map:
        from matplotlib.cm import ScalarMappable
        from matplotlib.colors import Normalize
        sm_r = ScalarMappable(norm=Normalize(vmin=0, vmax=t_total_max), cmap=cmap_heat)
        sm_r.set_array([])
        cbar_r = fig_r.colorbar(sm_r, ax=ax_r, fraction=0.028, pad=0.02, shrink=0.6)
        cbar_r.set_label(t["cbar"], fontsize=11 * fs, fontweight="bold")
        cbar_r.ax.tick_params(labelsize=10 * fs)
    fig_r.suptitle(
        f"{立委} — {t['suptitle_r']}",
        fontsize=18 * fs, fontweight="bold", y=0.99,
    )
    desc_short = district_desc[:60] + ("..." if len(district_desc) > 60 else "")
    fig_r.text(
        0.5, 0.05,
        t["meta_r"].format(home=home_district_total, pct=home_district_pct, desc=desc_short),
        ha="center", fontsize=11 * fs, color="#444", style="italic",
    )
    fig_r.tight_layout(rect=[0, 0.06, 1, 0.96])
    out_path_home.parent.mkdir(parents=True, exist_ok=True)
    fig_r.savefig(out_path_home, dpi=180, bbox_inches="tight", facecolor=fig_r.get_facecolor())
    plt.close(fig_r)
    return True


def 是否本命選區內(
    ip城市: str | None,
    ip行政區: str | None,
    立委: str,
    district_map: dict[str, Any],
) -> bool:
    """
    依 legislators_district：縣市一致且 ip行政區 落在該縣市下列表；
    基隆「基隆市全區」視為整個基隆市。
    """
    city = (ip城市 or "").strip()
    dist = (ip行政區 or "").strip()
    if not dist:
        return False
    entry = district_map.get(立委)
    if not entry or not isinstance(entry, dict):
        return False
    for 縣市名, 選區們 in entry.items():
        if not isinstance(選區們, dict):
            continue
        for _, 鄉鎮列表 in 選區們.items():
            if not isinstance(鄉鎮列表, list):
                continue
            if "基隆市全區" in 鄉鎮列表:
                if 縣市名 == "基隆市" and city == "基隆市":
                    return True
            # 全縣市選區寫法：鄉鎮列表內含「縣市名」自身（如 ["花蓮縣"]、["新竹市"]、["臺東縣"]）
            if 縣市名 in 鄉鎮列表 and city == 縣市名:
                return True
            if dist in 鄉鎮列表 and city == 縣市名:
                return True
    return False


def _counter_mode_max(counter: Counter[str]) -> str | None:
    """眾數；同票時取鍵字字典序較大者（結果穩定）。"""
    if not counter:
        return None
    best_c = max(counter.values())
    return max(k for k, v in counter.items() if v == best_c)


def 推估單一使用者行政區(
    rows: list[dict[str, Any]],
    立委: str,
    district_map: dict[str, Any],
) -> tuple[str | None, bool]:
    """
    回傳 (推估 ip行政區, 是否曾出現在本命選區內)。
    有選區內列時推估區為選區內列之行政區眾數；否則為全部有行政區列之眾數。
    """
    inside_dists: list[str] = []
    all_dists: list[str] = []
    ever_inside = False
    for row in rows:
        if not isinstance(row, dict):
            continue
        city = row.get("ip城市")
        dist = (row.get("ip行政區") or "").strip()
        inside = 是否本命選區內(city, dist, 立委, district_map)
        if inside:
            ever_inside = True
        if dist:
            all_dists.append(dist)
            if inside:
                inside_dists.append(dist)
    if ever_inside and inside_dists:
        return _counter_mode_max(Counter(inside_dists)), True
    if all_dists:
        return _counter_mode_max(Counter(all_dists)), ever_inside
    return None, ever_inside


def _legislator_rows_by_user(leg_records: list[Any]) -> dict[str, list[dict[str, Any]]]:
    by: dict[str, list[dict[str, Any]]] = {}
    for row in leg_records:
        if not isinstance(row, dict):
            continue
        uid = (row.get("comment_author") or "").strip()
        if not uid:
            continue
        by.setdefault(uid, []).append(row)
    return by


_RE_整合內容開頭日期 = re.compile(r"^\[(\d{4})-(\d{2})-(\d{2})\]")


def 載入留言情感列(labeled_path: Path) -> list[dict[str, Any]]:
    """從 labeled PTT 巢狀結構擷取所有 留言情感 列；附帶 __post_id 供對齊 crawler 留言時間。"""
    rows: list[dict[str, Any]] = []
    data = load_json(labeled_path)
    if not isinstance(data, list):
        data = [data] if data else []
    for post in data:
        if not isinstance(post, dict):
            continue
        nested = post.get("留言情感")
        if not isinstance(nested, list):
            continue
        pid = post.get("post_id")
        pid_s = str(pid).strip() if pid is not None else ""
        for c in nested:
            if isinstance(c, dict):
                one = dict(c)
                one["__post_id"] = pid_s
                rows.append(one)
    return rows


def _legislator_留言索引(
    leg_records: list[Any],
) -> dict[tuple[str, str], list[dict[str, Any]]]:
    """(comment_author, post_id) -> 該文下該使用者所有留言列（對齊時間用）。"""
    idx: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in leg_records:
        if not isinstance(row, dict):
            continue
        uid = (row.get("comment_author") or "").strip()
        pid = (row.get("post_id") or "").strip()
        if uid and pid:
            idx[(uid, pid)].append(row)
    return idx


def _timestamp_to年月(ts: float) -> tuple[int, int]:
    dt = datetime.fromtimestamp(ts)
    return dt.year, dt.month


def _comment_date_to年月(s: str) -> tuple[int, int] | None:
    s = (s or "").strip()
    if not s:
        return None
    try:
        if "T" in s:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        else:
            dt = datetime.strptime(s[:10], "%Y-%m-%d")
        return dt.year, dt.month
    except ValueError:
        return None


def 留言情感列歸屬年月(
    c: dict[str, Any],
    leg_idx: dict[tuple[str, str], list[dict[str, Any]]],
) -> tuple[int, int] | None:
    """
    優先：整合留言內容 開頭 [YYYY-MM-DD]。
    否則：同一使用者、__post_id 下以 comment_content 出現在整合留言內容 者，取 legislator 之留言時間。
    """
    整合 = (c.get("整合留言內容") or "").strip()
    m = _RE_整合內容開頭日期.match(整合)
    if m:
        return int(m.group(1)), int(m.group(2))
    uid = (c.get("使用者") or "").strip()
    pid = (c.get("__post_id") or "").strip()
    if not uid or not pid:
        return None
    for row in leg_idx.get((uid, pid), []):
        body = (row.get("comment_content") or "").strip()
        if not body or body not in 整合:
            continue
        ts = row.get("comment_timestamp")
        if isinstance(ts, (int, float)):
            return _timestamp_to年月(float(ts))
        ym = _comment_date_to年月(str(row.get("comment_date") or ""))
        if ym:
            return ym
    return None


def _labeled_rows_by_user(lab_rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    by: dict[str, list[dict[str, Any]]] = {}
    for c in lab_rows:
        uid = (c.get("使用者") or "").strip()
        if not uid:
            continue
        by.setdefault(uid, []).append(c)
    return by


def _使用者情感眾數(rows: list[dict[str, Any]]) -> str | None:
    """POSITIVE／NEGATIVE 眾數；同票時 POSITIVE 優先（較符合「支持」語意）。"""
    cnt: Counter[str] = Counter()
    for c in rows:
        lab = (c.get("情感標籤") or "").strip().upper()
        if lab in ("POSITIVE", "NEGATIVE"):
            cnt[lab] += 1
    if not cnt:
        return None
    best_n = max(cnt.values())
    candidates = [k for k, v in cnt.items() if v == best_n]
    if "POSITIVE" in candidates:
        return "POSITIVE"
    return candidates[0]


def _pie_autopct(總計: int) -> Callable[[float], str]:
    def _fmt(pct: float) -> str:
        n = int(round(pct * 總計 / 100.0))
        return f"{pct:.1f}%\n({n})"

    return _fmt


def _synth_leg_records_from_labeled(lab_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """labeled-only 模式：把 留言情感 列轉成 raw 風格 records（comment_author / post_id / ip）。"""
    out: list[dict[str, Any]] = []
    for c in lab_rows:
        uid = (c.get("使用者") or "").strip()
        if not uid:
            continue
        out.append(
            {
                "comment_author": uid,
                "post_id": (c.get("__post_id") or "").strip(),
                "comment_content": "",
                "comment_date": "",
                "ip城市": (c.get("ip城市") or "").strip(),
                "ip行政區": (c.get("ip行政區") or "").strip(),
            }
        )
    return out


def run(立委: str, out_dir: Path, no_html_map: bool = False) -> dict[str, Any]:
    leg_path = PTT_LEGISLATOR_DIR / f"{立委}.json"
    lab_path = PTT_LABELED_DIR / f"{立委}.json"
    if not lab_path.is_file():
        raise FileNotFoundError(f"找不到 labeled 資料：{lab_path}")
    if not LEGISLATORS_DISTRICT_JSON.is_file():
        raise FileNotFoundError(f"找不到選區對照：{LEGISLATORS_DISTRICT_JSON}")

    district_map = load_json(LEGISLATORS_DISTRICT_JSON)
    lab_rows = 載入留言情感列(lab_path)
    if leg_path.is_file():
        leg_records = load_json(leg_path)
        if not isinstance(leg_records, list):
            leg_records = []
    else:
        # labeled-only：從留言情感列合成 leg_records
        leg_records = _synth_leg_records_from_labeled(lab_rows)

    leg_by_u = _legislator_rows_by_user(leg_records)
    leg_geo: dict[str, tuple[str | None, bool]] = {}
    for uid, rows in leg_by_u.items():
        leg_geo[uid] = 推估單一使用者行政區(rows, 立委, district_map)

    lab_by_u = _labeled_rows_by_user(lab_rows)
    user_geo = leg_geo
    leg_idx = _legislator_留言索引(leg_records)

    # --- 依月份：有標籤留言則數（僅 legislator 已出現之使用者）---
    month_pos: Counter[tuple[int, int]] = Counter()
    month_neg: Counter[tuple[int, int]] = Counter()
    無法歸月則數 = 0
    for c in lab_rows:
        uid = (c.get("使用者") or "").strip()
        if uid not in leg_by_u:
            continue
        lab = (c.get("情感標籤") or "").strip().upper()
        if lab not in ("POSITIVE", "NEGATIVE"):
            continue
        ym = 留言情感列歸屬年月(c, leg_idx)
        if ym is None:
            無法歸月則數 += 1
            continue
        if lab == "POSITIVE":
            month_pos[ym] += 1
        else:
            month_neg[ym] += 1
    all_months_sorted = sorted(set(month_pos.keys()) | set(month_neg.keys()))

    # --- 行政區 Top10（每位留言者最多一筆）---
    dist_counter: Counter[str] = Counter()
    無行政區人數 = 0
    for uid in leg_by_u.keys():
        dist, _ = user_geo.get(uid, (None, False))
        if dist:
            dist_counter[dist] += 1
        else:
            無行政區人數 += 1

    top10 = dist_counter.most_common(10)
    labels = [x[0] for x in top10]
    vals = [x[1] for x in top10]

    # --- 選區內外（以 legislator 曾出現之使用者為準）---
    選區內 = 選區外 = 0
    for uid in leg_by_u.keys():
        _, inside = user_geo.get(uid, (None, False))
        if inside:
            選區內 += 1
        else:
            選區外 += 1

    總人數 = 選區內 + 選區外
    選區集中度 = (選區內 / 總人數) if 總人數 else 0.0

    # --- 情感 × 選區（每位使用者一個眾數情感）---
    選區內_POS = 選區內_NEG = 0
    選區外_POS = 選區外_NEG = 0
    情感略過 = 0

    # 僅統計 legislator 曾出現之使用者，與圓餅／Top10 人數宇宙一致
    for uid in leg_by_u:
        rows = lab_by_u.get(uid)
        if not rows:
            continue
        lab = _使用者情感眾數(rows)
        if lab is None:
            情感略過 += 1
            continue
        _, inside = user_geo.get(uid, (None, False))
        if inside:
            if lab == "POSITIVE":
                選區內_POS += 1
            else:
                選區內_NEG += 1
        else:
            if lab == "POSITIVE":
                選區外_POS += 1
            else:
                選區外_NEG += 1

    選區內分母 = 選區內_POS + 選區內_NEG
    選區外分母 = 選區外_POS + 選區外_NEG
    選區內支持率 = (選區內_POS / 選區內分母) if 選區內分母 else None
    選區外支持率 = (選區外_POS / 選區外分母) if 選區外分母 else None

    import matplotlib.pyplot as plt

    _zh_font()
    out_dir.mkdir(parents=True, exist_ok=True)

    fig, (ax1, ax2, ax3) = plt.subplots(3, 1, figsize=(11, 13))
    fig.patch.set_facecolor("#FAFAFA")
    for _ax in (ax1, ax2, ax3):
        _ax.set_facecolor("#FFFFFF")

    # === Plot 1: Top 10 Districts by Discussion Volume ===
    if labels:
        cmap = plt.get_cmap("YlOrRd")
        vmax = max(vals)
        bar_colors = [cmap(0.35 + 0.55 * (v / vmax)) for v in vals]
        bars = ax1.barh(range(len(labels)), vals, color=bar_colors, edgecolor="#333", linewidth=0.6)
        ax1.set_yticks(range(len(labels)))
        ax1.set_yticklabels(labels, fontsize=12)
        ax1.invert_yaxis()
        ax1.set_xlabel("Discussion Volume (deduplicated commenters)", fontsize=12, fontweight="bold")
        ax1.set_title(f"{立委} — Top 10 Districts by Discussion Volume", fontsize=14, fontweight="bold", pad=10)
        ax1.tick_params(axis="x", labelsize=11)
        ax1.grid(axis="x", alpha=0.25, linestyle="--")
        ax1.set_axisbelow(True)
        for bar, v in zip(bars, vals):
            ax1.text(
                bar.get_width() + max(vals) * 0.01,
                bar.get_y() + bar.get_height() / 2,
                f"{v}",
                va="center",
                fontsize=11,
                fontweight="bold",
                color="#222",
            )
        for spine in ("top", "right"):
            ax1.spines[spine].set_visible(False)
    else:
        ax1.text(0.5, 0.5, "No district data available", ha="center", va="center", fontsize=13)
    ax1.set_xlim(left=0)

    # === Plot 2: Home District vs Outside ===
    if 總人數 > 0:
        sizes = [選區內, 選區外]
        wedges, texts, autotexts = ax2.pie(
            sizes,
            labels=["Home District", "Outside"],
            autopct=_pie_autopct(總人數),
            colors=["#2E7D32", "#BDBDBD"],
            startangle=90,
            wedgeprops={"edgecolor": "white", "linewidth": 2},
            textprops={"fontsize": 13, "fontweight": "bold"},
        )
        for at in autotexts:
            at.set_fontsize(12)
            at.set_color("white")
            at.set_fontweight("bold")
        ax2.set_title(f"{立委} — Home District vs Outside (Commenters)", fontsize=14, fontweight="bold", pad=10)
    else:
        ax2.text(0.5, 0.5, "No commenter data available", ha="center", va="center", fontsize=13)

    # === Plot 3: News-driven Discussion: Support vs Oppose by Month ===
    if all_months_sorted:
        xs = list(range(len(all_months_sorted)))
        pos_series = [month_pos.get(k, 0) for k in all_months_sorted]
        neg_series = [month_neg.get(k, 0) for k in all_months_sorted]
        xlabels = [f"{y}-{m:02d}" for y, m in all_months_sorted]
        ax3.fill_between(xs, pos_series, color="#1976D2", alpha=0.18)
        ax3.fill_between(xs, neg_series, color="#D32F2F", alpha=0.18)
        ax3.plot(xs, pos_series, "o-", color="#1976D2", linewidth=2.5, markersize=8, label="Support (POS)")
        ax3.plot(xs, neg_series, "s-", color="#D32F2F", linewidth=2.5, markersize=8, label="Oppose (NEG)")
        ax3.set_xticks(xs)
        ax3.set_xticklabels(xlabels, rotation=45, ha="right", fontsize=11)
        ax3.set_xlabel("Month", fontsize=12, fontweight="bold")
        ax3.set_ylabel("Comment Count (Labeled)", fontsize=12, fontweight="bold")
        ax3.set_title(f"{立委} — News-driven Discussion: Support vs Oppose by Month", fontsize=14, fontweight="bold", pad=10)
        ax3.legend(fontsize=12, loc="best", frameon=True, framealpha=0.9)
        ax3.set_ylim(bottom=0)
        ax3.grid(axis="y", alpha=0.3, linestyle="--")
        ax3.set_axisbelow(True)
        ax3.tick_params(axis="y", labelsize=11)
        for spine in ("top", "right"):
            ax3.spines[spine].set_visible(False)
    else:
        ax3.text(0.5, 0.5, "No labeled monthly data", ha="center", va="center", fontsize=13)

    fig.suptitle(f"{立委} — PTT Discussion Report", fontsize=17, fontweight="bold", y=1.0)
    fig.tight_layout()
    p_png = out_dir / f"{立委}_選區情感報告.png"
    fig.savefig(p_png, dpi=160, bbox_inches="tight", facecolor=fig.get_facecolor())
    plt.close(fig)

    # 4 版本地圖：CN/EN × normal/large，分四個子資料夾
    map_outputs: list[Path] = []
    if not no_html_map:
        for lang, scale, tag in [
            ("EN", 1.0, "EN"),
            ("EN", 1.4, "EN_LG"),
            ("CN", 1.0, "CN"),
            ("CN", 1.4, "CN_LG"),
        ]:
            sub_dir = out_dir / tag
            sub_dir.mkdir(parents=True, exist_ok=True)
            p_t = sub_dir / f"{立委}_全台縣市分布.png"
            p_h = sub_dir / f"{立委}_本命選區詳細.png"
            if 寫入ptt使用者地圖html(
                立委, p_t, p_h, leg_by_u, user_geo, lab_by_u, district_map,
                lang=lang, font_scale=scale,
            ):
                map_outputs.extend([p_t, p_h])

    指標: dict[str, Any] = {
        "立委": 立委,
        "留言者總人數": 總人數,
        "選區內人數": 選區內,
        "選區外人數": 選區外,
        "選區集中度": round(選區集中度, 6),
        "選區內支持率": (None if 選區內支持率 is None else round(選區內支持率, 6)),
        "選區外支持率": (None if 選區外支持率 is None else round(選區外支持率, 6)),
        "說明": {
            "彙整規則": "同一立委下每位使用者只計一次；有選區內 IP 時推估區取選區內列之行政區眾數，否則取全部列之行政區眾數",
            "選區集中度": "選區內人數／留言者總人數（以 legislator 出現過的 comment_author 為準）",
            "選區內支持率": "每位使用者取 POSITIVE／NEGATIVE 眾數後，選區內 POSITIVE／(POSITIVE+NEGATIVE)",
            "選區外支持率": "同上，選區外",
            "月度折線圖": "橫軸月份；縱軸為該月有標籤之 POS／NEG 留言則數（同一使用者同月留多則則計多則）；月份優先取整合留言內容開頭日期，否則對齊 legislator 留言時間",
        },
        "附註": {
            "無推估行政區之留言者人數": 無行政區人數,
            "情感無法判為 POS／NEG 之使用者數": 情感略過,
            "情感無法歸屬月份之留言則數": 無法歸月則數,
        },
    }

    p_json = out_dir / f"{立委}_指標.json"
    with open(p_json, "w", encoding="utf-8") as f:
        json.dump(指標, f, ensure_ascii=False, indent=2)

    _outs = [p_png.name, p_json.name]
    for p in map_outputs:
        _outs.insert(1, p.name)
    print(f"已輸出：{', '.join(_outs)}")
    print(f"目錄：{out_dir}")
    return 指標


def main() -> None:
    ap = argparse.ArgumentParser(description="PTT 行政區／選區／情感 報告圖與指標")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--legislator", type=str, help="單一立委姓名（與 JSON 檔名相同）")
    g.add_argument(
        "--all",
        action="store_true",
        help="依 backups/data/ptt/legislator 內全部 .json 逐一產出（缺 labeled 者略過）",
    )
    ap.add_argument(
        "--out-dir",
        type=str,
        default=str(DEFAULT_OUT_DIR),
        help="圖與 JSON 輸出目錄",
    )
    ap.add_argument(
        "--no-html-map",
        action="store_true",
        help="不產生地圖 PNG",
    )
    args = ap.parse_args()
    out = Path(args.out_dir)
    if args.all:
        # 以 labeled 目錄列表為主（labeled-only 模式）；若 raw 目錄存在則優先用 raw
        scan_dir = PTT_LEGISLATOR_DIR if PTT_LEGISLATOR_DIR.is_dir() else PTT_LABELED_DIR
        files = sorted(scan_dir.glob("*.json"))
        if not files:
            print(f"[error] 目錄內無 json：{scan_dir}", file=sys.stderr)
            sys.exit(1)
        ok = 0
        for p in files:
            name = p.stem
            try:
                run(name, out, no_html_map=args.no_html_map)
                ok += 1
            except FileNotFoundError as e:
                print(f"[skip] {name}：{e}", file=sys.stderr)
        print(f"=== 完成 {ok}/{len(files)} 位立委 ===")
        return
    try:
        run(args.legislator.strip(), out, no_html_map=args.no_html_map)
    except FileNotFoundError as e:
        print(e, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
