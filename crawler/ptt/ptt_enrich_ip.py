"""
依現有 legislator JSON 的 url 重新抓取 PTT 留言 IP，寫回 backups/data/ptt/legislator，
並依每位使用者 IP 眾數更新 labeled/ptt 與 backups/labeled/ptt 的「ip位置」欄位。
僅對「尚未有 comment_ip」的列去開頁抓取；已填 IP 的列不重複爬蟲（可重跑補齊缺漏）。
另以 GeoLite2-City + 台灣行政區列表.json 將 IP 轉成 ip城市／ip行政區（與 backend/test.py 邏輯一致）。

資料檔預設放在 research/reference/legislators_info/（GeoLite2-City_*、台灣行政區列表.json）。
立委選區對照檔 legislators_district.json 路徑見 LEGISLATORS_DISTRICT_JSON；之後在
analytics/modularit_eigenvactor/ptt_modularity_full.py 可比對每則留言的 ip城市＋ip行政區
是否落在該立委選區鄉鎮列表內，統計留言集中於哪些區／選區。

執行範例：
  cd backend
  python -m crawler.ptt_enrich_ip --legislator 丁學忠
  python -m crawler.ptt_enrich_ip --all --workers 8
  python -m crawler.ptt_enrich_ip --legislator 丁學忠 --workers 1
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

# 預設並行抓取不重複 URL 的 worker 數（每個 worker 獨立一個 Selenium driver）
DEFAULT_FETCH_WORKERS = 5

# python -m crawler.ptt_enrich_ip（在 backend 下）或 crawler 目錄內直接執行
try:
    from crawler.ptt.ptt_crawler import scrape_ptt_comments_with_title, setup_driver
except ImportError:
    from crawler.ptt.ptt_crawler import scrape_ptt_comments_with_title, setup_driver

# --- 路徑（相對於 backend/crawler）---
_PLATFORM_DIR = Path(__file__).resolve().parent
_CRAWLER_DIR = _PLATFORM_DIR.parent
_BACKEND_ROOT = _CRAWLER_DIR.parent
_REPO_ROOT = _BACKEND_ROOT.parent
LEGISLATOR_DIR = _CRAWLER_DIR / "backups" / "data" / "ptt" / "legislator"
LABELED_PRIMARY = _CRAWLER_DIR / "backups" / "labeled_primary" / "ptt"
LABELED_BACKUP = _CRAWLER_DIR / "backups" / "labeled" / "ptt"
# GeoIP／行政區／立委選區對照（新路徑：research/reference/legislators_info/）
_LEGISLATORS_INFO = _REPO_ROOT / "research" / "reference" / "legislators_info"
# 供 ptt_modularity_full 等載入：{ 立委: { 縣市: { 選區名: [鄉鎮區...] } } }
LEGISLATORS_DISTRICT_JSON = _LEGISLATORS_INFO / "legislators_district.json"
# GeoLite2-ASN 可置於 legislators_info/GeoLite2-ASN_20260417/（本腳本目前只用 City 推估行政區）


def _find_geolite_city_mmdb() -> Path | None:
    """優先 legislators_info/GeoLite2-City_*，其次舊版 backend 根目錄。"""
    for base in (_LEGISLATORS_INFO, _BACKEND_ROOT):
        fixed = base / "GeoLite2-City_20260417" / "GeoLite2-City.mmdb"
        if fixed.is_file():
            return fixed
        for p in sorted(base.glob("GeoLite2-City_*/GeoLite2-City.mmdb")):
            if p.is_file():
                return p
    return None


def _districts_json_path() -> Path:
    """台灣行政區列表：優先 legislators_info，否則 backend 根目錄舊路徑。"""
    p = _LEGISLATORS_INFO / "台灣行政區列表.json"
    if p.is_file():
        return p
    return _BACKEND_ROOT / "台灣行政區列表.json"


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r_earth = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(
        math.radians(lat2)
    ) * math.sin(dlon / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return r_earth * c


class GeoIpDistrictLookup:
    """
    IP → GeoLite2 經緯度 → 台灣行政區列表最近點，只產出縣市／區（與 test.py 一致）。
    若無 mmdb、geoip2 或行政區 JSON，lookup 回傳 (None, None)。
    """

    def __init__(self) -> None:
        self._reader: Any = None
        self._districts: dict[str, dict[str, dict]] | None = None
        self._ip_cache: dict[str, tuple[str | None, str | None]] = {}
        mmdb = _find_geolite_city_mmdb()
        if mmdb and mmdb.is_file():
            try:
                import geoip2.database

                self._reader = geoip2.database.Reader(str(mmdb))
            except Exception as e:
                print(f"[warn] GeoLite2 無法載入 ({mmdb}): {e}", file=sys.stderr)
        else:
            print(
                "[warn] 找不到 GeoLite2-City.mmdb，略過 ip城市／ip行政區"
                "（請放在 research/reference/legislators_info/GeoLite2-City_*/）",
                file=sys.stderr,
            )
        dpath = _districts_json_path()
        if dpath.is_file():
            try:
                with open(dpath, "r", encoding="utf-8") as f:
                    root = json.load(f)
                self._districts = root.get("台灣")
            except Exception as e:
                print(f"[warn] 無法讀取行政區列表 ({dpath}): {e}", file=sys.stderr)
        else:
            print(
                f"[warn] 找不到台灣行政區列表.json（已試 legislators_info 與 backend 根目錄），略過行政區對應",
                file=sys.stderr,
            )

    def close(self) -> None:
        if self._reader is not None:
            try:
                self._reader.close()
            except Exception:
                pass
            self._reader = None

    def _nearest_tw_district(self, lat: float, lon: float) -> dict[str, Any] | None:
        if not self._districts:
            return None
        best = None
        best_dist = float("inf")
        for city, districts in self._districts.items():
            for district_name, info in districts.items():
                d_lat = float(info["latitude"])
                d_lon = float(info["longitude"])
                dist = _haversine_km(lat, lon, d_lat, d_lon)
                if dist < best_dist:
                    best_dist = dist
                    best = {"city": city, "district": district_name, "distance_km": dist}
        return best

    def lookup_city_district(self, ip: str | None) -> tuple[str | None, str | None]:
        """回傳 (縣市名, 區名)，例如 ('臺北市', '大同區')。"""
        if not ip or not isinstance(ip, str):
            return None, None
        ip = ip.strip()
        if ip in self._ip_cache:
            return self._ip_cache[ip]
        if self._reader is None or self._districts is None:
            self._ip_cache[ip] = (None, None)
            return None, None
        try:
            res = self._reader.city(ip)
        except Exception:
            self._ip_cache[ip] = (None, None)
            return None, None
        lat, lon = res.location.latitude, res.location.longitude
        if lat is None or lon is None:
            self._ip_cache[ip] = (None, None)
            return None, None
        nearest = self._nearest_tw_district(float(lat), float(lon))
        if not nearest:
            self._ip_cache[ip] = (None, None)
            return None, None
        city_name = str(nearest["city"])
        dist_name = str(nearest["district"])
        self._ip_cache[ip] = (city_name, dist_name)
        return city_name, dist_name


def load_legislators_district_map() -> dict[str, Any]:
    """
    載入 legislators_district.json（立委 → 縣市 → 選區 → 鄉鎮區列表）。
    供 ptt_modularity_full 等比對：留言的 ip行政區 是否落在該立委選區內，再聚合「集中在哪一區」。
    """
    if not LEGISLATORS_DISTRICT_JSON.is_file():
        return {}
    with open(LEGISLATORS_DISTRICT_JSON, encoding="utf-8") as f:
        return json.load(f)


def _apply_geo_to_row(row: dict, geo: GeoIpDistrictLookup | None) -> None:
    """依 comment_ip 填入 ip城市、ip行政區；查不到則移除欄位。"""
    ip = row.get("comment_ip")
    if not geo or not ip:
        row.pop("ip城市", None)
        row.pop("ip行政區", None)
        return
    cty, dist = geo.lookup_city_district(ip)
    if cty:
        row["ip城市"] = cty
    else:
        row.pop("ip城市", None)
    if dist:
        row["ip行政區"] = dist
    else:
        row.pop("ip行政區", None)


def _row_has_comment_ip(row: dict) -> bool:
    """comment_ip 已有非空值則不需再對該列爬蟲。"""
    if not isinstance(row, dict):
        return False
    ip = row.get("comment_ip")
    if ip is None:
        return False
    if isinstance(ip, str):
        return bool(ip.strip())
    return bool(ip)


# 與 analytics/modularit_eigenvactor/build_ptt_q_ec_inputs_v2 一致：比對用戶 id
def _normalize_ptt_id(author: str) -> str:
    if not author or not isinstance(author, str):
        return ""
    s = author.strip()
    m = re.match(r"^([^\s\(]+)", s)
    return (m.group(1) if m else s).lower()


def _mode_ip_with_tiebreak(ip_list: list[str]) -> str | None:
    """眾數 IP；平手時取字典序最大（固定規則）。"""
    valid = [x for x in ip_list if x]
    if not valid:
        return None
    c = Counter(valid)
    max_count = max(c.values())
    candidates = [ip for ip, n in c.items() if n == max_count]
    return max(candidates)


def _build_id_map_from_scrape(rows: list[dict]) -> dict[str, str | None]:
    """ptt_comment_id -> comment_ip"""
    out = {}
    for r in rows:
        cid = r.get("ptt_comment_id")
        if cid:
            out[cid] = r.get("comment_ip")
    return out


def _fallback_key(url: str, author: str, ts: float | None) -> tuple:
    return (url, _normalize_ptt_id(author), round(float(ts), 3) if ts is not None else None)


def _fb_map_from_rows(rows: list[dict], url: str) -> dict[tuple, str]:
    """(url, norm_author, ts) -> comment_ip，同鍵後蓋前"""
    fb_map: dict[tuple, str] = {}
    for x in rows:
        k = _fallback_key(
            x.get("url") or url,
            x.get("comment_author") or "",
            x.get("comment_timestamp"),
        )
        if x.get("comment_ip"):
            fb_map[k] = x["comment_ip"]
    return fb_map


def _empty_scrape_bundle() -> tuple[list[dict], dict[str, str | None], dict[tuple, str]]:
    return ([], {}, {})


def _split_urls_round_robin(urls: list[str], num_workers: int) -> list[list[str]]:
    """
    將 URL 平均分配成數份；執行緒數不超過 URL 筆數，避免空 thread。
    每條執行緒只掃自己的清單，不使用共享 Queue，避免競爭與 join 卡死。
    """
    if not urls:
        return []
    n = max(1, min(num_workers, len(urls)))
    chunks: list[list[str]] = [[] for _ in range(n)]
    for i, u in enumerate(urls):
        chunks[i % n].append(u)
    return chunks


def _worker_scrape_chunk(
    chunk: list[str],
    wid: int,
    url_cache: dict[str, tuple[list[dict], dict[str, str | None], dict[tuple, str]]],
    cache_lock: threading.Lock,
    headless: bool,
    sleep_sec: float,
) -> None:
    time.sleep(0.25 * wid)
    try:
        driver = setup_driver(headless=headless, retries=5)
    except Exception as e:
        print(f"[error] worker{wid} 無法建立瀏覽器: {e}", file=sys.stderr)
        with cache_lock:
            for url in chunk:
                url_cache[url] = _empty_scrape_bundle()
        return
    try:
        for url in chunk:
            try:
                rows = scrape_ptt_comments_with_title(driver, url)
                id_map = _build_id_map_from_scrape(rows)
                fb_map = _fb_map_from_rows(rows, url)
                with cache_lock:
                    url_cache[url] = (rows, id_map, fb_map)
            except Exception as e:
                print(f"[warn] worker{wid} {url}: {e}", file=sys.stderr)
                with cache_lock:
                    url_cache[url] = _empty_scrape_bundle()
            if sleep_sec > 0:
                time.sleep(sleep_sec)
    finally:
        driver.quit()


def prefetch_urls_parallel(
    unique_urls: list[str],
    headless: bool,
    sleep_sec: float,
    num_workers: int,
) -> dict[str, tuple[list[dict], dict[str, str | None], dict[tuple, str]]]:
    """
    以多執行緒並行抓取不重複 URL（每個 worker 一個 driver，不可共用同一 driver）。
    num_workers<=1 時改為單執行緒。並行時採 round-robin 分塊，每執行緒只處理自己的 URL 清單。
    """
    url_cache: dict[str, tuple[list[dict], dict[str, str | None], dict[tuple, str]]] = {}
    if not unique_urls:
        return url_cache

    if num_workers <= 1:
        driver = setup_driver(headless=headless, retries=5)
        try:
            for url in unique_urls:
                try:
                    rows = scrape_ptt_comments_with_title(driver, url)
                    id_map = _build_id_map_from_scrape(rows)
                    fb_map = _fb_map_from_rows(rows, url)
                    url_cache[url] = (rows, id_map, fb_map)
                except Exception as e:
                    print(f"[warn] {url}: {e}", file=sys.stderr)
                    url_cache[url] = _empty_scrape_bundle()
                if sleep_sec > 0:
                    time.sleep(sleep_sec)
        finally:
            driver.quit()
        return url_cache

    chunks = _split_urls_round_robin(unique_urls, num_workers)
    cache_lock = threading.Lock()
    threads = [
        threading.Thread(
            target=_worker_scrape_chunk,
            args=(chunk, i, url_cache, cache_lock, headless, sleep_sec),
            name=f"ptt_ip_fetch_{i}",
            daemon=True,
        )
        for i, chunk in enumerate(chunks)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return url_cache


def enrich_legislator_rows(
    data: list[dict],
    url_cache: dict[str, tuple[list[dict], dict[str, str | None], dict[tuple, str]]],
) -> tuple[list[dict], int, int]:
    """
    對每筆資料填入 comment_ip。url_cache 須已由 prefetch 填好；url_cache[url] = (rows, id_map, fb_map)。
    回傳 (新資料, 成功筆數, fallback 筆數)。
    """
    matched = 0
    fallback_matched = 0
    new_data = []
    empty = _empty_scrape_bundle()

    for row in data:
        r = dict(row) if isinstance(row, dict) else {}
        url = r.get("url") or ""
        if not url:
            new_data.append(r)
            continue

        # 已有 IP：不重複爬蟲對應，保留原列
        if _row_has_comment_ip(r):
            new_data.append(r)
            continue

        rows, id_map, fb_map = url_cache.get(url, empty)

        cid = r.get("ptt_comment_id")

        if cid and cid in id_map:
            ip = id_map[cid]
            if ip:
                r["comment_ip"] = ip
                matched += 1
            new_data.append(r)
            continue

        k2 = _fallback_key(url, r.get("comment_author") or "", r.get("comment_timestamp"))
        if k2 in fb_map:
            r["comment_ip"] = fb_map[k2]
            matched += 1
            fallback_matched += 1
        new_data.append(r)

    return new_data, matched, fallback_matched


def compute_user_mode_ips(data: list[dict]) -> dict[str, str | None]:
    """comment_author -> 眾數 IP（鍵為 normalize 後 id）。"""
    by_user: dict[str, list[str]] = defaultdict(list)
    for row in data:
        if not isinstance(row, dict):
            continue
        author = row.get("comment_author") or ""
        uid = _normalize_ptt_id(author)
        if not uid:
            continue
        ip = row.get("comment_ip")
        if ip:
            by_user[uid].append(ip)

    return {u: _mode_ip_with_tiebreak(ips) for u, ips in by_user.items()}


def apply_ip_to_labeled(
    posts: list | dict,
    user_to_ip: dict[str, str | None],
    geo: GeoIpDistrictLookup | None,
) -> None:
    """就地為每則 留言情感 寫入 ip位置、ip城市、ip行政區。"""
    if isinstance(posts, dict):
        posts = [posts]
    for post in posts:
        if not isinstance(post, dict):
            continue
        nested = post.get("留言情感")
        if not isinstance(nested, list):
            continue
        for c in nested:
            if not isinstance(c, dict):
                continue
            u = (c.get("使用者") or "").strip()
            uid = _normalize_ptt_id(u)
            ip = user_to_ip.get(uid) if uid else None
            if ip:
                c["ip位置"] = ip
                if geo:
                    cty, dist = geo.lookup_city_district(ip)
                    if cty:
                        c["ip城市"] = cty
                    else:
                        c.pop("ip城市", None)
                    if dist:
                        c["ip行政區"] = dist
                    else:
                        c.pop("ip行政區", None)
            else:
                c.pop("ip位置", None)
                c.pop("ip城市", None)
                c.pop("ip行政區", None)


def run_for_legislator(
    name: str,
    headless: bool,
    sleep_sec: float,
    num_workers: int = DEFAULT_FETCH_WORKERS,
) -> None:
    leg_path = LEGISLATOR_DIR / f"{name}.json"
    if not leg_path.exists():
        print(f"[skip] 找不到 legislator 檔: {leg_path}", file=sys.stderr)
        return

    with open(leg_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        print(f"[skip] 格式非 list: {leg_path}", file=sys.stderr)
        return

    geo = GeoIpDistrictLookup()
    unique_urls = list(
        dict.fromkeys(
            (row.get("url") or "").strip()
            for row in data
            if isinstance(row, dict)
            and (row.get("url") or "").strip()
            and not _row_has_comment_ip(row)
        )
    )
    n_need_ip = sum(
        1
        for row in data
        if isinstance(row, dict) and (row.get("url") or "").strip() and not _row_has_comment_ip(row)
    )
    eff_threads = min(num_workers, len(unique_urls)) if unique_urls else 0
    print(
        f"=== {name}：共 {len(data)} 筆留言，{n_need_ip} 筆尚缺 comment_ip，"
        f"{len(unique_urls)} 個不重複 URL 待抓，{eff_threads} 條執行緒（round-robin） ==="
    )
    if not unique_urls:
        print(f"=== {name}：全部留言已有 comment_ip，略過爬蟲；仍會更新 geo／labeled ===")
    url_cache = prefetch_urls_parallel(unique_urls, headless, sleep_sec, num_workers)
    new_data, ok, fb = enrich_legislator_rows(data, url_cache)

    for row in new_data:
        if isinstance(row, dict):
            _apply_geo_to_row(row, geo)

    user_modes = compute_user_mode_ips(new_data)

    with open(leg_path, "w", encoding="utf-8") as f:
        json.dump(new_data, f, ensure_ascii=False, indent=2)
    print(f"已寫回 {leg_path}（ptt_comment_id 等匹配 {ok} 筆，其中 fallback {fb} 筆）")

    for labeled_dir in (LABELED_PRIMARY, LABELED_BACKUP):
        labeled_path = labeled_dir / f"{name}.json"
        if not labeled_path.exists():
            print(f"[warn] 無 labeled 檔，略過: {labeled_path}")
            continue
        labeled_dir.mkdir(parents=True, exist_ok=True)
        with open(labeled_path, "r", encoding="utf-8") as f:
            labeled = json.load(f)
        apply_ip_to_labeled(labeled, user_modes, geo)
        with open(labeled_path, "w", encoding="utf-8") as f:
            json.dump(labeled, f, ensure_ascii=False, indent=2)
        print(f"已更新 labeled: {labeled_path}")

    geo.close()


def main():
    ap = argparse.ArgumentParser(description="PTT 留言 IP 整合：legislator + 兩份 labeled")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--legislator", type=str, help="立委姓名（與 JSON 檔名相同）")
    g.add_argument("--all", action="store_true", help="處理 legislator 目錄下所有 .json")
    ap.add_argument(
        "--no-headless",
        action="store_true",
        help="顯示瀏覽器視窗（預設為 headless）",
    )
    ap.add_argument(
        "--sleep",
        type=float,
        default=1.0,
        help="每個 URL 由 worker 抓取完成後延遲秒數（節流用）",
    )
    ap.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_FETCH_WORKERS,
        metavar="N",
        help=f"並行抓取 URL 的執行緒數，每線程一個 Chrome（預設 {DEFAULT_FETCH_WORKERS}；設 1 則單執行緒）",
    )
    args = ap.parse_args()
    headless = not args.no_headless
    workers = max(1, int(args.workers))

    LEGISLATOR_DIR.mkdir(parents=True, exist_ok=True)
    LABELED_BACKUP.mkdir(parents=True, exist_ok=True)

    if args.all:
        files = sorted(LEGISLATOR_DIR.glob("*.json"))
        if not files:
            print(f"[error] 目錄內無 json: {LEGISLATOR_DIR}", file=sys.stderr)
            sys.exit(1)
        for p in files:
            run_for_legislator(
                p.stem, headless=headless, sleep_sec=args.sleep, num_workers=workers
            )
    else:
        run_for_legislator(
            args.legislator.strip(),
            headless=headless,
            sleep_sec=args.sleep,
            num_workers=workers,
        )


if __name__ == "__main__":
    main()
