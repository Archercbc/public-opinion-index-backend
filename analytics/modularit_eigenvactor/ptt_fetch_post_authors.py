#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ptt_fetch_post_authors.py
================================================================================
功能：
  1. 從備份 JSON（backups/data/ptt/legislator/{立委}.json）
     擷取所有唯一「發文者」及其文章 URL
  2. 以 requests 爬取 PTT 文章內文（或 --skip-fetch 只用標題）
  3. 合併至現有情感 JSON（backend/labeled/ptt/{立委}.json）：
       - 已有條目（原本作為留言者被標注過）：
           在 整合留言內容 後附加「[發文] [日期][標題] 內文」
           清空 情感標籤 / 判斷依據，讓 Gemini 重新判斷
       - 全新條目（只出現為發文者）：
           建立含 情感標籤=null 的新記錄供後續 Gemini 分析
  4. 原 0215 JSON 備份為 .json.bak，再寫入更新版本

================================================================================
使用方式：
  cd backend
  # 完整爬取（需要網路，速度較慢）
  python analytics/modularit_eigenvactor/ptt_fetch_post_authors.py

  # 只用標題（不爬內文，快速）
  python analytics/modularit_eigenvactor/ptt_fetch_post_authors.py --skip-fetch

  # 只處理特定立委
  python analytics/modularit_eigenvactor/ptt_fetch_post_authors.py --targets 江啟臣 丁學忠

  # 預覽統計但不寫入
  python analytics/modularit_eigenvactor/ptt_fetch_post_authors.py --dry-run

================================================================================
後續步驟：
  執行 Gemini 重新分析，補上 情感標籤 = null 的條目：
  python main.py --gemini-only
================================================================================
"""

import argparse
import json
import logging
import re
import shutil
import time
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional

try:
    import requests
    from bs4 import BeautifulSoup
    REQUESTS_AVAILABLE = True
except ImportError:
    REQUESTS_AVAILABLE = False

# ── 路徑設定 ──────────────────────────────────────────────────────────────────
_current_file = Path(__file__).resolve()
_project_root = _current_file.parent.parent.parent.parent
PTT_BACKUP_DIR = _project_root / "backend" / "backups" / "data" / "ptt"
DATA_0215_PTT  = _project_root / "backend" / "labeled" / "ptt"

logger = logging.getLogger(__name__)

# PTT 爬蟲設定
PTT_COOKIES  = {"over18": "1"}
PTT_HEADERS  = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    )
}
REQUEST_DELAY  = 1.5   # 秒，避免過快請求 PTT
MAX_BODY_LEN   = 1500  # 文章內文最多取前 N 字元


# ══════════════════════════════════════════════════════════════════════════════
# 工具函式
# ══════════════════════════════════════════════════════════════════════════════

def _normalize_author(author: str) -> str:
    """
    PTT 帳號正規化：
    'nightwing (夏日浮雲)' → 'nightwing'
    統一小寫，消除括號暱稱。
    """
    if not author or not isinstance(author, str):
        return ""
    s = author.strip()
    m = re.match(r"^([^\s(（]+)", s)
    return m.group(1).lower() if m else s.lower()


def fetch_ptt_article_body(url: str, session: "requests.Session") -> Optional[str]:
    """
    爬取 PTT 文章頁面，回傳純文字內文（去除 meta 資訊與推文）。
    失敗或找不到內容時回傳 None。
    """
    try:
        resp = session.get(url, cookies=PTT_COOKIES, headers=PTT_HEADERS, timeout=12)
        if resp.status_code != 200:
            logger.warning(f"  HTTP {resp.status_code}: {url}")
            return None

        soup = BeautifulSoup(resp.text, "html.parser")
        main = soup.find("div", id="main-content")
        if not main:
            return None

        # 移除文章 meta 資訊（作者、標題、時間列）
        for tag in main.find_all("div", class_="article-metaline"):
            tag.decompose()
        for tag in main.find_all("div", class_="article-metaline-right"):
            tag.decompose()
        # 移除推文區
        for tag in main.find_all("div", class_="push"):
            tag.decompose()

        text = main.get_text(separator="\n").strip()
        # 移除尾部 signature / 寄件資訊
        text = re.sub(r"\n--\n.*$", "", text, flags=re.DOTALL).strip()
        # 壓縮連續空行
        text = re.sub(r"\n{3,}", "\n\n", text)

        if not text:
            return None
        return text[:MAX_BODY_LEN]

    except Exception as e:
        logger.warning(f"  爬取失敗 ({type(e).__name__}): {url}")
        return None


# ══════════════════════════════════════════════════════════════════════════════
# Step 1：從備份 JSON 擷取唯一文章
# ══════════════════════════════════════════════════════════════════════════════

def extract_posts_from_backup(
    legislator: str,
    backup_dir: Path,
) -> Dict[str, dict]:
    """
    回傳 {post_id: {"author_raw": str, "norm_author": str,
                    "title": str, "date": str, "url": str}}
    """
    f = backup_dir / "legislator" / f"{legislator}.json"
    if not f.exists():
        logger.warning(f"[{legislator}] 找不到備份檔：{f}")
        return {}

    try:
        records = json.loads(f.read_text(encoding="utf-8"))
        if not isinstance(records, list):
            records = [records] if records else []
    except Exception as e:
        logger.error(f"[{legislator}] 讀取備份失敗：{e}")
        return {}

    posts: Dict[str, dict] = {}
    for r in records:
        pid = (r.get("post_id") or "").strip()
        if not pid or pid in posts:
            continue
        author_raw = r.get("post_author") or ""
        posts[pid] = {
            "author_raw":  author_raw,
            "norm_author": _normalize_author(author_raw),
            "title":       (r.get("post_title") or "").strip(),
            "date":        (r.get("post_date")  or "")[:10],
            "url":         (r.get("url")         or "").strip(),
        }

    logger.info(f"[{legislator}] 備份中找到 {len(posts)} 篇唯一文章")
    return posts


# ══════════════════════════════════════════════════════════════════════════════
# Step 2：爬取文章內文
# ══════════════════════════════════════════════════════════════════════════════

def fetch_all_bodies(
    posts: Dict[str, dict],
    session: "requests.Session",
    skip_fetch: bool = False,
) -> Dict[str, Optional[str]]:
    """
    回傳 {post_id: body_text_or_None}。
    skip_fetch=True 時全部回傳 None（後續以標題代替）。
    """
    contents: Dict[str, Optional[str]] = {}

    if skip_fetch:
        for pid in posts:
            contents[pid] = None
        return contents

    total = len(posts)
    for i, (pid, info) in enumerate(posts.items(), 1):
        url = info["url"]
        if not url:
            contents[pid] = None
            continue
        body = fetch_ptt_article_body(url, session)
        contents[pid] = body
        if i % 10 == 0 or i == total:
            logger.info(f"  爬取進度：{i}/{total}")
        time.sleep(REQUEST_DELAY)

    success = sum(1 for v in contents.values() if v)
    logger.info(f"  成功取得內文：{success}/{total} 篇")
    return contents


# ══════════════════════════════════════════════════════════════════════════════
# Step 3：聚合為「發文者 → 整合留言內容」格式
# ══════════════════════════════════════════════════════════════════════════════

def aggregate_by_author(
    posts: Dict[str, dict],
    contents: Dict[str, Optional[str]],
) -> Dict[str, List[str]]:
    """
    按正規化作者名聚合，回傳：
    {norm_author: ["[日期][標題] 內文...", ...]}
    """
    by_author: Dict[str, List[str]] = defaultdict(list)

    for pid, info in posts.items():
        na = info["norm_author"]
        if not na:
            continue
        date_str = info["date"] or "?"
        title    = info["title"] or ""
        body     = contents.get(pid)

        if body:
            snippet = body[:800]
        else:
            snippet = "(內文未爬取)"

        entry = f"[{date_str}][{title}] {snippet}"
        by_author[na].append(entry)

    return dict(by_author)


# ══════════════════════════════════════════════════════════════════════════════
# Step 4：合併至 0215 JSON
# ══════════════════════════════════════════════════════════════════════════════

def merge_into_0215(
    legislator: str,
    by_author: Dict[str, List[str]],
    sentiment_dir: Path,
    dry_run: bool = False,
) -> dict:
    """
    將發文者記錄合併至 0215 情感標籤 JSON：
      - 已有條目（留言者被標注過）：追加發文內容，清空情感標籤供重新判斷
      - 新條目（只出現為發文者）：建立 情感標籤=null 的新記錄
    回傳統計 {"updated": int, "created": int, "total": int}
    """
    f = sentiment_dir / f"{legislator}.json"
    existing: List[dict] = []
    if f.exists():
        try:
            existing = json.loads(f.read_text(encoding="utf-8"))
            if not isinstance(existing, list):
                existing = [existing] if existing else []
        except Exception as e:
            logger.error(f"[{legislator}] 讀取 0215 JSON 失敗：{e}")

    # 建立 norm_author → index 的查找表
    idx_map: Dict[str, int] = {}
    for i, entry in enumerate(existing):
        na = _normalize_author(entry.get("使用者") or "")
        if na:
            idx_map[na] = i

    updated = 0
    created = 0

    for norm_author, post_entries in by_author.items():
        # 格式化發文區塊
        post_block = "\n".join(f"[發文] {e}" for e in post_entries)

        if norm_author in idx_map:
            entry = existing[idx_map[norm_author]]
            old_content = entry.get("整合留言內容") or ""

            # 避免重複追加
            if "[發文]" not in old_content:
                sep = "\n" if old_content else ""
                entry["整合留言內容"] = old_content + sep + post_block
                # 清空情感標籤，讓 Gemini 重新判斷
                entry["情感標籤"]  = None
                entry["判斷依據"]  = None
                entry["包含發文內容"] = True
                updated += 1
        else:
            new_entry = {
                "使用者":       norm_author,
                "情感標籤":     None,
                "判斷依據":     None,
                "整合留言內容": post_block,
                "平台":         "ptt",
                "立委":         legislator,
                "總留言數":     len(post_entries),
                "角色":         "發文者",
                "包含發文內容": True,
            }
            existing.append(new_entry)
            created += 1

    stats = {"updated": updated, "created": created, "total": len(existing)}

    if not dry_run:
        if f.exists():
            bak = f.with_suffix(".json.bak")
            shutil.copy2(f, bak)
            logger.info(f"[{legislator}] 備份原檔 → {bak.name}")
        f.write_text(
            json.dumps(existing, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        logger.info(f"[{legislator}] 寫入完成：更新 {updated} 筆、新增 {created} 筆，共 {len(existing)} 筆")
    else:
        logger.info(f"[{legislator}] DRY-RUN：更新 {updated} 筆、新增 {created} 筆（未寫入）")

    return stats


# ══════════════════════════════════════════════════════════════════════════════
# 主流程
# ══════════════════════════════════════════════════════════════════════════════

def process_legislator(
    legislator: str,
    backup_dir:    Path,
    sentiment_dir: Path,
    session:       "requests.Session",
    skip_fetch:    bool = False,
    dry_run:       bool = False,
) -> dict:
    logger.info(f"\n{'='*55}\n[{legislator}] 開始處理\n{'='*55}")

    posts = extract_posts_from_backup(legislator, backup_dir)
    if not posts:
        return {"legislator": legislator, "status": "no_backup"}

    contents  = fetch_all_bodies(posts, session, skip_fetch=skip_fetch)
    by_author = aggregate_by_author(posts, contents)
    logger.info(f"[{legislator}] 唯一發文者：{len(by_author)} 位")

    stats = merge_into_0215(legislator, by_author, sentiment_dir, dry_run=dry_run)
    return {"legislator": legislator, "status": "ok", **stats}


# ══════════════════════════════════════════════════════════════════════════════
# CLI
# ══════════════════════════════════════════════════════════════════════════════

def parse_args():
    p = argparse.ArgumentParser(
        description="擷取 PTT 發文者內容並合併至 0215 情感 JSON，清空情感標籤供 Gemini 重新判斷"
    )
    p.add_argument("--targets",       nargs="+", default=None,
                   help="指定立委名單（預設全部）")
    p.add_argument("--backup-dir",    default=None,
                   help="備份資料根目錄（預設 backups/data/ptt）")
    p.add_argument("--sentiment-dir", default=None,
                   help="情感 JSON 目錄（預設 backend/labeled/ptt）")
    p.add_argument("--skip-fetch",    action="store_true",
                   help="跳過爬取文章內文，只用標題（速度快，內容少）")
    p.add_argument("--dry-run",       action="store_true",
                   help="只顯示統計，不寫入任何檔案")
    return p.parse_args()


def main():
    import sys, io
    if sys.platform == "win32":
        sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
        sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )

    args = parse_args()

    if not args.skip_fetch and not REQUESTS_AVAILABLE:
        print("[ERROR] 需要安裝：pip install requests beautifulsoup4")
        print("        或使用 --skip-fetch 跳過爬取")
        return

    backup_dir    = Path(args.backup_dir)    if args.backup_dir    else PTT_BACKUP_DIR
    sentiment_dir = Path(args.sentiment_dir) if args.sentiment_dir else DATA_0215_PTT

    if args.targets:
        legislators = args.targets
    else:
        data_dir = backup_dir / "legislator"
        legislators = (
            [f.stem for f in sorted(data_dir.glob("*.json"))]
            if data_dir.exists() else []
        )

    if not legislators:
        print("[ERROR] 找不到任何立委資料")
        return

    print(f"\n{'='*60}")
    print("PTT 發文者內容擷取與合併")
    print(f"立委數      ：{len(legislators)}")
    print(f"爬取模式    ：{'跳過（只用標題）' if args.skip_fetch else '完整爬取文章內文'}")
    print(f"寫入模式    ：{'DRY-RUN（不寫入）' if args.dry_run else '實際寫入（原檔備份 .bak）'}")
    print(f"{'='*60}\n")

    session = requests.Session() if REQUESTS_AVAILABLE else None

    all_stats = []
    for leg in legislators:
        s = process_legislator(
            leg, backup_dir, sentiment_dir,
            session=session,
            skip_fetch=args.skip_fetch,
            dry_run=args.dry_run,
        )
        all_stats.append(s)

    print(f"\n{'='*60}")
    print("執行摘要")
    print(f"{'='*60}")
    print(f"{'立委':<10} {'狀態':>10} {'更新已有':>8} {'新增作者':>8} {'總筆數':>8}")
    print("-" * 48)
    total_upd = total_cre = 0
    for s in all_stats:
        leg = s["legislator"]
        st  = s.get("status", "?")
        upd = s.get("updated", "-")
        cre = s.get("created", "-")
        tot = s.get("total",   "-")
        print(f"{leg:<10} {st:>10} {str(upd):>8} {str(cre):>8} {str(tot):>8}")
        if isinstance(upd, int): total_upd += upd
        if isinstance(cre, int): total_cre += cre

    print(f"\n合計：更新 {total_upd} 筆、新增 {total_cre} 筆")
    if not args.dry_run:
        print("\n下一步：執行 Gemini 重新分析")
        print("  cd backend && python main.py --gemini-only")


if __name__ == "__main__":
    import sys
    backend_dir = _project_root / "backend"
    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))
    main()
