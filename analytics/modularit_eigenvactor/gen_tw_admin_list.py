#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
從 g0v 公開的 twTown1982.geo.json 計算各鄉鎮質心，
輸出 legislators_info/台灣行政區列表.json（供 ptt_district_sentiment_report 使用）。

使用：
  python -m analytics.modularit_eigenvactor.gen_tw_admin_list
"""
from __future__ import annotations

import json
import sys
import urllib.request
from pathlib import Path
from typing import Any

_BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
INFO_DIR = _BACKEND_ROOT / "legislators_info"
TOWN_GEOJSON = INFO_DIR / "twTown1982.geo.json"
OUT_JSON = INFO_DIR / "台灣行政區列表.json"
TOWN_URL = "https://raw.githubusercontent.com/g0v/twgeojson/master/json/twTown1982.geo.json"

_COUNTY_ALIAS = {
    "桃園縣": "桃園市",
    "臺北縣": "新北市",
    "臺中縣": "臺中市",
    "臺南縣": "臺南市",
    "高雄縣": "高雄市",
}


def _norm_tw(s: str) -> str:
    return (s or "").strip().replace("台", "臺")


def _norm_county(s: str) -> str:
    c = _norm_tw(s)
    return _COUNTY_ALIAS.get(c, c)


def _polygon_centroid(ring: list[list[float]]) -> tuple[float, float] | None:
    """以 shoelace 公式算 polygon 質心（外環）。回傳 (lon, lat)。"""
    pts = [(float(p[0]), float(p[1])) for p in ring if isinstance(p, list) and len(p) >= 2]
    n = len(pts)
    if n < 3:
        if pts:
            lon = sum(x for x, _ in pts) / len(pts)
            lat = sum(y for _, y in pts) / len(pts)
            return lon, lat
        return None
    a2 = 0.0
    cx = 0.0
    cy = 0.0
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        cross = x1 * y2 - x2 * y1
        a2 += cross
        cx += (x1 + x2) * cross
        cy += (y1 + y2) * cross
    if abs(a2) < 1e-12:
        lon = sum(x for x, _ in pts) / n
        lat = sum(y for _, y in pts) / n
        return lon, lat
    a = a2 / 2.0
    return cx / (6.0 * a), cy / (6.0 * a)


def _feature_centroid(geom: dict[str, Any]) -> tuple[float, float] | None:
    gtype = geom.get("type")
    coords = geom.get("coordinates", [])
    if gtype == "Polygon" and coords:
        return _polygon_centroid(coords[0])
    if gtype == "MultiPolygon" and coords:
        # 取面積最大的 polygon 的外環質心
        best: tuple[float, float] | None = None
        best_area = -1.0
        for poly in coords:
            if not poly:
                continue
            ring = poly[0]
            pts = [(float(p[0]), float(p[1])) for p in ring if isinstance(p, list) and len(p) >= 2]
            if len(pts) < 3:
                continue
            a2 = 0.0
            for i in range(len(pts)):
                x1, y1 = pts[i]
                x2, y2 = pts[(i + 1) % len(pts)]
                a2 += x1 * y2 - x2 * y1
            area = abs(a2) / 2.0
            if area > best_area:
                c = _polygon_centroid(ring)
                if c is not None:
                    best = c
                    best_area = area
        return best
    return None


def _ensure_geojson() -> dict[str, Any]:
    INFO_DIR.mkdir(parents=True, exist_ok=True)
    if not TOWN_GEOJSON.is_file():
        print(f"下載 {TOWN_URL}")
        with urllib.request.urlopen(TOWN_URL, timeout=60) as r:
            TOWN_GEOJSON.write_bytes(r.read())
        print(f"已寫入 {TOWN_GEOJSON}")
    with open(TOWN_GEOJSON, "r", encoding="utf-8") as f:
        return json.load(f)


def main() -> None:
    geo = _ensure_geojson()
    out: dict[str, Any] = {"台灣": {}}
    n_total = 0
    n_skip = 0
    for ft in geo.get("features", []):
        prop = ft.get("properties", {}) or {}
        county = _norm_county(prop.get("COUNTYNAME", ""))
        town = _norm_tw(prop.get("TOWNNAME", ""))
        if not county or not town:
            n_skip += 1
            continue
        c = _feature_centroid(ft.get("geometry", {}) or {})
        if c is None:
            n_skip += 1
            continue
        lon, lat = c
        out["台灣"].setdefault(county, {})[town] = {
            "longitude": f"{lon:.5f}",
            "latitude": f"{lat:.5f}",
        }
        n_total += 1
    OUT_JSON.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"輸出：{OUT_JSON}")
    print(f"鄉鎮筆數：{n_total}（縣市 {len(out['台灣'])} 個，略過 {n_skip} 筆）")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"[error] {e}", file=sys.stderr)
        sys.exit(1)
