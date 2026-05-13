#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Path helpers for the backend/crawler split."""

from __future__ import annotations

from pathlib import Path
from typing import Tuple


def resolve_crawler_layout(base_dir: str = ".") -> Tuple[str, str, str]:
    """Return `(backend_root, crawler_root, repo_root)` for common launch dirs.

    Supported launch locations:
    - `backend/`
    - `backend/crawler/`
    - `backend/crawler/pipeline/`
    """
    base = Path(base_dir).resolve()

    if base.name == "pipeline" and base.parent.name == "crawler":
        crawler_root = base.parent
    elif base.name == "crawler" or (base / "pipeline").exists():
        crawler_root = base
    elif (base / "crawler").exists():
        crawler_root = base / "crawler"
    else:
        crawler_root = base / "crawler"

    backend_root = crawler_root.parent
    repo_root = backend_root.parent
    return str(backend_root), str(crawler_root), str(repo_root)
