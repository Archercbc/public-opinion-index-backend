"""
Threads 爬蟲斷點續傳狀態管理
"""

import json
import os
from typing import List, Optional

STATE_FILENAME = "threads_crawl_state.json"


def _get_state_path() -> str:
    crawler_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(crawler_root, "checkpoints", STATE_FILENAME)

def load_threads_crawl_state(target_type: str = "legislator") -> dict:
    path = _get_state_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not os.path.exists(path):
        return {"url_collection_done": [], "content_crawl_done": [], "last_batch": 0, "target_type": target_type}
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if data.get("target_type") != target_type:
            return {"url_collection_done": [], "content_crawl_done": [], "last_batch": 0, "target_type": target_type}
        return data
    except Exception:
        return {"url_collection_done": [], "content_crawl_done": [], "last_batch": 0, "target_type": target_type}


def save_threads_crawl_state(state: dict) -> None:
    path = _get_state_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def mark_url_collection_done(legislator: str, target_type: str) -> None:
    state = load_threads_crawl_state(target_type)
    if legislator not in state["url_collection_done"]:
        state["url_collection_done"].append(legislator)
        save_threads_crawl_state(state)


def mark_content_crawl_done(legislator: str, target_type: str) -> None:
    state = load_threads_crawl_state(target_type)
    if legislator not in state["content_crawl_done"]:
        state["content_crawl_done"].append(legislator)
        save_threads_crawl_state(state)


def get_pending_for_url_collection(targets: List[str], target_type: str) -> List[str]:
    state = load_threads_crawl_state(target_type)
    done = set(state.get("url_collection_done", []))
    return [t for t in targets if t not in done]


def get_pending_for_content_crawl(targets: List[str], target_type: str) -> List[str]:
    state = load_threads_crawl_state(target_type)
    done = set(state.get("content_crawl_done", []))
    return [t for t in targets if t not in done]


def reset_threads_crawl_state(target_type: Optional[str] = None) -> None:
    path = _get_state_path()
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                state = json.load(f)
            if target_type is None or state.get("target_type") == target_type:
                state["url_collection_done"] = []
                state["content_crawl_done"] = []
                state["last_batch"] = 0
                save_threads_crawl_state(state)
        except Exception:
            pass
