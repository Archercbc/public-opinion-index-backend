#!/usr/bin/env python3
"""
JSON 檔案操作工具函數
統一管理JSON檔案的讀取、寫入和append操作
"""

import json
import os
import time
import threading
from typing import List, Dict, Any, Optional
from datetime import datetime

# 檔案鎖定機制
file_locks = {}
file_locks_lock = threading.Lock()

def get_file_lock(file_path: str) -> threading.Lock:
    """獲取檔案鎖定"""
    with file_locks_lock:
        if file_path not in file_locks:
            file_locks[file_path] = threading.Lock()
        return file_locks[file_path]

def read_json_file(file_path: str, default: List = None) -> List[Dict]:
    """安全讀取JSON檔案"""
    if default is None:
        default = []
    if not os.path.exists(file_path):
        return default.copy()
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            if not isinstance(data, list):
                return [data] if data else default.copy()
            return data
    except (json.JSONDecodeError, Exception):
        return default.copy()

def write_json_file(file_path: str, data: List[Dict], backup: bool = False) -> bool:
    """安全寫入JSON檔案"""
    try:
        dir_path = os.path.dirname(file_path)
        if dir_path:
            os.makedirs(dir_path, exist_ok=True)
        temp_path = f"{file_path}.tmp"
        with open(temp_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        if os.name == 'nt':
            if os.path.exists(file_path):
                os.remove(file_path)
            os.rename(temp_path, file_path)
        else:
            os.rename(temp_path, file_path)
        return True
    except Exception:
        return False

def append_json_data(file_path: str, new_data: List[Dict], unique_key: str = None, 
                    max_retries: int = 3) -> bool:
    """安全地append資料到JSON檔案，支援去重"""
    if not new_data:
        return True
    if not isinstance(new_data, list):
        new_data = [new_data]
    file_lock = get_file_lock(file_path)
    for attempt in range(max_retries):
        try:
            with file_lock:
                existing_data = read_json_file(file_path, [])
                if unique_key:
                    existing_keys = {item[unique_key] for item in existing_data if isinstance(item, dict) and unique_key in item}
                    new_data = [item for item in new_data if isinstance(item, dict) and unique_key in item and item[unique_key] not in existing_keys]
                combined_data = existing_data + new_data
                if write_json_file(file_path, combined_data, backup=False):
                    return True
                else:
                    raise Exception("寫入檔案失敗")
        except Exception:
            if attempt < max_retries - 1:
                time.sleep(1)
            else:
                return False
    return False

def append_href_data(platform: str, legislator: str, urls: List[str]) -> bool:
    """Append href資料（URL列表）"""
    if not urls:
        return True
    current_dir = os.path.dirname(os.path.abspath(__file__))
    file_path = os.path.join(current_dir, "href", platform, f"{legislator}.json")
    url_data = [{"url": url, "added_time": datetime.now().strftime("%Y-%m-%d")} if isinstance(url, str) else url for url in urls]
    return append_json_data(file_path, url_data, unique_key="url")

def append_crawler_data(platform: str, legislator: str, data: List[Dict], subfolder: str = None) -> bool:
    """Append爬蟲資料"""
    if not data:
        return True
    current_dir = os.path.dirname(os.path.abspath(__file__))
    if subfolder:
        file_path = os.path.join(current_dir, "data", platform, subfolder, f"{legislator}.json")
    else:
        file_path = os.path.join(current_dir, "data", platform, f"{legislator}.json")
    os.makedirs(os.path.dirname(file_path), exist_ok=True)
    unique_key = "video_id" if platform == "youtube" else {"ptt": "ptt_comment_id", "threads": "threads_post_id", "facebook": "facebook_post_id"}.get(platform)
    return append_json_data(file_path, data, unique_key=unique_key)
