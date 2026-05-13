#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""YouTube direct-URL crawler adapter.

This module preserves the previous `crawl_multiple_videos_incremental`
entrypoint after the crawler package was split into platform folders.
"""

from __future__ import annotations

from typing import Iterable, List, Optional

from crawler.yt.yt_crawler import crawl_youtube_comments


def crawl_multiple_videos_incremental(
    urls: Iterable[str],
    target_name: str,
    target_type: str = "legislator",
    headless: bool = True,
    max_threads: Optional[int] = None,
) -> List[dict]:
    """Crawl a provided list of YouTube URLs and save into crawler/data.

    The underlying crawler already handles URL lists, per-target output,
    and threaded execution; this adapter keeps the CLI contract stable.
    """
    url_list = list(urls or [])
    return crawl_youtube_comments(
        name=target_name,
        headless=headless,
        num_threads=max_threads or min(len(url_list), 3) or 1,
        target_type=target_type,
        urls=url_list,
    )
