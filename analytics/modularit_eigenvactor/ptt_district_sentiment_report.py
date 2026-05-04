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
import json
import re
import sys
import urllib.request
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

_BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent

PTT_LEGISLATOR_DIR = _BACKEND_ROOT / "backups" / "data" / "ptt" / "legislator"
PTT_LABELED_DIR = _BACKEND_ROOT / "labeled" / "ptt"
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


def 寫入ptt使用者地圖html(
    立委: str,
    out_path: Path,
    leg_by_u: dict[str, list[dict[str, Any]]],
    user_geo: dict[str, tuple[str | None, bool]],
    lab_by_u: dict[str, list[dict[str, Any]]],
    district_map: dict[str, Any],
    *,
    english: bool = False,
    panels: str = "both",
) -> bool:
    """輸出 PNG：左全台縣市；右本命縣市。panels: both | discussion | home。"""
    try:
        import matplotlib.pyplot as plt
    except ImportError:
        print("[warn] 未安裝 matplotlib，略過地圖 PNG。pip install matplotlib", file=sys.stderr)
        return False

    if panels not in ("both", "discussion", "home"):
        panels = "both"

    def T(zh: str, en: str) -> str:
        return en if english else zh

    town_map, county_map = _load_tw_centroids()
    home_counties = _get_leg_home_counties(立委, district_map)
    home_dists_map, whole_county = _get_leg_home_districts(立委, district_map)
    district_desc = _format_leg_district_desc(立委, district_map)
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
            f"<b>{cname}</b>"
            f"{T(' ★本命選區', ' ★Home district') if cname in home_counties else ''}<br>"
            f"{T(f'留言者:{total}人', f'Comment count: {total}')}<br>"
            f"POS:{st['pos']} NEG:{st['neg']} {T('未標', 'Unlabeled')}:{st['neu']}"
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
            f"{T(f'留言者:{total}人', f'Comment count: {total}')}<br>"
            f"POS:{st['pos']} NEG:{st['neg']} {T('未標', 'Unlabeled')}:{st['neu']}"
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
    ax_l = ax_r = None
    if panels == "both":
        fig, (ax_l, ax_r) = plt.subplots(1, 2, figsize=(16, 8))
    elif panels == "discussion":
        fig, ax_l = plt.subplots(1, 1, figsize=(11, 9))
    else:
        fig, ax_r = plt.subplots(1, 1, figsize=(12, 10))

    # 左：台灣全縣市黑白邊界
    if ax_l is not None:
        for ft in county_geo.get("features", []):
            _plot_feature_boundary(ax_l, ft, color="#444444", lw=0.8)
        ax_l.set_xlim(119.0, 122.5)
        ax_l.set_ylim(21.8, 25.5)
        ax_l.set_aspect("equal")
        ax_l.set_xticks([])
        ax_l.set_yticks([])
        ax_l.set_title(
            T("台灣縣市分布（全縣市）", "Discussion distribution — County / City (commenters)")
        )

        for cname, ll in county_map.items():
            lon = ll[1]
            lat = ll[0]
            st = county_stats.get(cname, {"total": 0, "pos": 0, "neg": 0})
            total = st.get("total", 0)
            ax_l.text(
                lon, lat, f"{cname}\n{total}", fontsize=7, ha="center", va="center", color="black", zorder=5
            )
            if total > 0:
                sz = max(20, total * 4)
                marker = "*" if cname in home_counties else "o"
                ax_l.scatter(
                    [lon],
                    [lat],
                    s=sz,
                    c=[_sentiment_color(st.get("pos", 0), st.get("neg", 0))],
                    marker=marker,
                    edgecolors="black",
                    linewidths=0.5,
                    zorder=4,
                )

    # 右：本命縣市所有行政區黑白邊界 + 本命選區行政區高亮
    if ax_r is not None:
        selected_keys = set()
        for c, ds in home_dists_map.items():
            for d in ds:
                selected_keys.add((c, d))
        for c in whole_county:
            selected_keys.add((c, "__ALL__"))

        right_features: list[dict[str, Any]] = []
        right_names: list[tuple[str, str, float, float]] = []
        for ft in town_geo.get("features", []):
            c, d = _extract_city_dist_from_feature(ft)
            if c in home_counties:
                right_features.append(ft)
                is_sel = (c, "__ALL__") in selected_keys or (c, d) in selected_keys
                _plot_feature_boundary(ax_r, ft, color=("#D32F2F" if is_sel else "#666666"), lw=(2.0 if is_sel else 0.7))
                ll = _lookup_town_latlon(c, d, town_map, county_map)
                if ll is not None:
                    right_names.append((c, d, ll[1], ll[0]))

        for _, d, lon, lat in right_names:
            ax_r.text(
                lon,
                lat,
                d,
                fontsize=6.5,
                color="#666666",
                ha="center",
                va="center",
                zorder=2,
                alpha=0.9,
            )

        if d_lats:
            count_pat = re.compile(r"(?:留言者:|Comment count:)\s*(\d+)")
            for lon, lat, size, color, name, text in zip(d_lons, d_lats, d_sizes, d_colors, d_names, d_texts):
                ax_r.scatter(
                    [lon],
                    [lat],
                    s=max(18, size * 2.2),
                    c=[color],
                    edgecolors="black",
                    linewidths=0.5,
                    zorder=4,
                )
                m = count_pat.search(text)
                ntxt = m.group(1) if m else ""
                ax_r.text(
                    lon,
                    lat,
                    f"{name}\n{ntxt}",
                    fontsize=7.2,
                    ha="center",
                    va="center",
                    color="black",
                    zorder=6,
                    bbox=dict(facecolor="white", edgecolor="black", boxstyle="round,pad=0.15", alpha=0.72),
                )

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
                                xs.append(pt[0])
                                ys.append(pt[1])
            if xs and ys:
                xpad = max(0.08, (max(xs) - min(xs)) * 0.08)
                ypad = max(0.08, (max(ys) - min(ys)) * 0.08)
                ax_r.set_xlim(min(xs) - xpad, max(xs) + xpad)
                ax_r.set_ylim(min(ys) - ypad, max(ys) + ypad)
        ax_r.set_aspect("equal")
        ax_r.set_xticks([])
        ax_r.set_yticks([])
        ax_r.set_title(
            T("本命縣市行政區（紅線=立委正式選區）", "Home district — County / City (official constituency in red)")
        )

    if panels == "both":
        fig.suptitle(
            T(
                f"{立委} — 留言者地圖分布（PNG）\n選區：{district_desc}",
                f"{立委} — PTT commenters geographic distribution\nConstituency: {district_desc}",
            ),
            fontsize=13,
            y=0.98,
        )
    elif panels == "discussion" and ax_l is not None:
        ax_l.set_title(
            T(
                ax_l.get_title(),
                f"{立委} — Discussion volume (commenters by county / city)",
            )
        )
    elif panels == "home" and ax_r is not None:
        ax_r.set_title(
            T(
                ax_r.get_title(),
                f"{立委} — Home district map (comment count)",
            )
        )

    fig.tight_layout(rect=[0, 0, 1, 0.94] if panels == "both" else [0, 0, 1, 1])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=180, bbox_inches="tight")
    plt.close(fig)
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


def run(
    立委: str,
    out_dir: Path,
    no_html_map: bool = False,
    english_maps: bool = False,
) -> dict[str, Any]:
    leg_path = PTT_LEGISLATOR_DIR / f"{立委}.json"
    lab_path = PTT_LABELED_DIR / f"{立委}.json"
    if not leg_path.is_file():
        raise FileNotFoundError(f"找不到 legislator 資料：{leg_path}")
    if not lab_path.is_file():
        raise FileNotFoundError(f"找不到 labeled 資料：{lab_path}")
    if not LEGISLATORS_DISTRICT_JSON.is_file():
        raise FileNotFoundError(f"找不到選區對照：{LEGISLATORS_DISTRICT_JSON}")

    district_map = load_json(LEGISLATORS_DISTRICT_JSON)
    leg_records = load_json(leg_path)
    if not isinstance(leg_records, list):
        leg_records = []

    leg_by_u = _legislator_rows_by_user(leg_records)
    leg_geo: dict[str, tuple[str | None, bool]] = {}
    for uid, rows in leg_by_u.items():
        leg_geo[uid] = 推估單一使用者行政區(rows, 立委, district_map)

    lab_rows = 載入留言情感列(lab_path)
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

    fig, (ax1, ax2, ax3) = plt.subplots(3, 1, figsize=(10, 12))

    if labels:
        ax1.barh(range(len(labels)), vals, color="steelblue")
        ax1.set_yticks(range(len(labels)))
        ax1.set_yticklabels(labels)
        ax1.invert_yaxis()
        ax1.set_xlabel("人數（留言者去重）")
        ax1.set_title(f"{立委} — 推估行政區分布（Top 10）")
    else:
        ax1.text(0.5, 0.5, "無可歸戶之 ip行政區", ha="center", va="center")
    ax1.set_xlim(left=0)

    if 總人數 > 0:
        sizes = [選區內, 選區外]
        ax2.pie(
            sizes,
            labels=["選區內", "選區外"],
            autopct=_pie_autopct(總人數),
            colors=["#4CAF50", "#9E9E9E"],
            startangle=90,
        )
        ax2.set_title(f"{立委} — 本命選區內／外 人數比例（留言者去重）")
    else:
        ax2.text(0.5, 0.5, "無留言者資料", ha="center", va="center")

    if all_months_sorted:
        xs = range(len(all_months_sorted))
        pos_series = [month_pos.get(k, 0) for k in all_months_sorted]
        neg_series = [month_neg.get(k, 0) for k in all_months_sorted]
        xlabels = [f"{y}-{m:02d}" for y, m in all_months_sorted]
        ax3.plot(
            xs,
            pos_series,
            "o-",
            color="#1976D2",
            linewidth=2,
            markersize=7,
            label="POSITIVE",
        )
        ax3.plot(
            xs,
            neg_series,
            "s-",
            color="#D32F2F",
            linewidth=2,
            markersize=7,
            label="NEGATIVE",
        )
        ax3.set_xticks(list(xs))
        ax3.set_xticklabels(xlabels, rotation=45, ha="right")
        ax3.set_xlabel("月份")
        ax3.set_ylabel("則數（有標籤留言）")
        ax3.set_title(f"{立委} — 每月正面／負面情感則數")
        ax3.legend()
        ax3.set_ylim(bottom=0)
        ax3.grid(axis="y", alpha=0.3)
    else:
        ax3.text(0.5, 0.5, "無可歸月之 POS／NEG 留言", ha="center", va="center")

    fig.suptitle(f"{立委} — PTT 選區／情感報告", fontsize=14, y=1.02)
    fig.tight_layout()
    p_png = out_dir / f"{立委}_選區情感報告.png"
    fig.savefig(p_png, dpi=150, bbox_inches="tight")
    plt.close(fig)

    p_map: Path | None = out_dir / f"{立委}_ptt_users_map.png"
    if no_html_map:
        p_map = None
    elif not 寫入ptt使用者地圖html(立委, p_map, leg_by_u, user_geo, lab_by_u, district_map):
        p_map = None

    if english_maps and not no_html_map:
        寫入ptt使用者地圖html(
            立委,
            out_dir / f"{立委}_discussion_distribution_en.png",
            leg_by_u,
            user_geo,
            lab_by_u,
            district_map,
            english=True,
            panels="discussion",
        )
        寫入ptt使用者地圖html(
            立委,
            out_dir / f"{立委}_home_district_en.png",
            leg_by_u,
            user_geo,
            lab_by_u,
            district_map,
            english=True,
            panels="home",
        )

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
    if p_map is not None:
        _outs.insert(1, p_map.name)
    if english_maps and not no_html_map:
        _outs.append(f"{立委}_discussion_distribution_en.png")
        _outs.append(f"{立委}_home_district_en.png")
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
    ap.add_argument(
        "--english-maps",
        action="store_true",
        help="Also write English PNGs: discussion_distribution_en + home_district_en",
    )
    args = ap.parse_args()
    out = Path(args.out_dir)
    if args.all:
        files = sorted(PTT_LEGISLATOR_DIR.glob("*.json"))
        if not files:
            print(f"[error] 目錄內無 json：{PTT_LEGISLATOR_DIR}", file=sys.stderr)
            sys.exit(1)
        ok = 0
        for p in files:
            name = p.stem
            try:
                run(name, out, no_html_map=args.no_html_map, english_maps=args.english_maps)
                ok += 1
            except FileNotFoundError as e:
                print(f"[skip] {name}：{e}", file=sys.stderr)
        print(f"=== 完成 {ok}/{len(files)} 位立委 ===")
        return
    try:
        run(args.legislator.strip(), out, no_html_map=args.no_html_map, english_maps=args.english_maps)
    except FileNotFoundError as e:
        print(e, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
