#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
將 fb4/alldata 內的 JSON（list[dict]）批次轉成 CSV，欄位與 fb4/data/*.csv 完全一致。

輸出欄位（固定順序）：
  用戶, 情感標籤, 上文用戶, 留言內容, 標題, 累積發言次數, 立委

規則：
  - 過濾 is_picture_or_movie == True 的資料（與 export_to_csv.py 一致）
  - 情感標籤轉大寫，空值/None 視為空字串
  - 上文用戶 None 視為空字串
  - 累積發言次數：同一個 JSON 檔中（過濾後）該用戶出現次數
  - 立委：由檔名（去掉 .json）取得
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple


# 修復 Windows 編碼問題（避免 PowerShell 顯示亂碼）
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8")


FIELDNAMES: List[str] = ["用戶", "情感標籤", "上文用戶", "留言內容", "標題", "累積發言次數", "立委"]


def _safe_str(v: Any) -> str:
    if v is None:
        return ""
    try:
        s = str(v)
    except Exception:
        return ""
    return s.strip()


def _normalize_sentiment(v: Any) -> str:
    s = _safe_str(v).upper()
    if s in {"", "NAN", "NONE", "NULL"}:
        return ""
    return s


def _is_picture_or_movie_true(record: Dict[str, Any]) -> bool:
    v = record.get("is_picture_or_movie", False)
    return bool(v) is True


def _iter_filtered_records(raw: Any) -> Iterable[Dict[str, Any]]:
    if not isinstance(raw, list):
        raise ValueError("JSON 結構不是 list，無法轉換（預期為 list[dict]）")
    for item in raw:
        if not isinstance(item, dict):
            continue
        if _is_picture_or_movie_true(item):
            continue
        yield item


def convert_one_json_to_csv(json_path: Path, output_dir: Path, overwrite: bool = False) -> Tuple[bool, str]:
    legislator_name = json_path.stem
    output_path = output_dir / f"{legislator_name}.csv"

    if output_path.exists() and not overwrite:
        return False, f"略過（已存在且未開啟覆蓋）：{output_path.name}"

    try:
        with open(json_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception as e:
        return False, f"讀取失敗：{json_path.name}（{type(e).__name__}: {e}）"

    # 先過濾並收集（方便二次處理：統計次數 + 寫檔）
    filtered: List[Dict[str, Any]] = []
    user_count: Dict[str, int] = {}

    try:
        for rec in _iter_filtered_records(raw):
            user = _safe_str(rec.get("用戶"))
            filtered.append(rec)
            if user:
                user_count[user] = user_count.get(user, 0) + 1
    except Exception as e:
        return False, f"解析失敗：{json_path.name}（{type(e).__name__}: {e}）"

    if not filtered:
        # 仍然輸出空檔（只有表頭），方便後續流程一致
        output_dir.mkdir(parents=True, exist_ok=True)
        with open(output_path, "w", encoding="utf-8-sig", newline="") as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=FIELDNAMES)
            writer.writeheader()
        return True, f"{legislator_name}: 0 筆（已輸出空 CSV）"

    output_dir.mkdir(parents=True, exist_ok=True)
    try:
        with open(output_path, "w", encoding="utf-8-sig", newline="") as csvfile:
            writer = csv.DictWriter(csvfile, fieldnames=FIELDNAMES)
            writer.writeheader()

            for rec in filtered:
                user = _safe_str(rec.get("用戶"))
                row = {
                    "用戶": user,
                    "情感標籤": _normalize_sentiment(rec.get("情感標籤")),
                    "上文用戶": _safe_str(rec.get("上文用戶")),
                    "留言內容": _safe_str(rec.get("留言內容")),
                    "標題": _safe_str(rec.get("標題")),
                    "累積發言次數": user_count.get(user, 0) if user else 0,
                    "立委": legislator_name,
                }
                writer.writerow(row)
    except Exception as e:
        return False, f"寫入失敗：{output_path.name}（{type(e).__name__}: {e}）"

    return True, f"{legislator_name}: {len(filtered):,} 筆 → {output_path.name}"


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="將 fb4/alldata 的 JSON 批次轉成與 fb4/data 相同欄位的 CSV（預設輸出到 data_from_alldata/）。"
    )
    p.add_argument(
        "--input-dir",
        type=str,
        default="alldata",
        help="輸入資料夾（包含 *.json），預設：alldata",
    )
    p.add_argument(
        "--output-dir",
        type=str,
        default="data_from_alldata",
        help="輸出資料夾（輸出 *.csv），預設：data_from_alldata",
    )
    p.add_argument(
        "--overwrite",
        action="store_true",
        help="若輸出 CSV 已存在，允許覆蓋。",
    )
    p.add_argument(
        "--limit",
        type=int,
        default=0,
        help="只處理前 N 個檔案（用於測試），0 表示全部。",
    )
    return p.parse_args()


def main() -> None:
    args = parse_args()
    current_dir = Path(__file__).parent
    input_dir = (current_dir / args.input_dir).resolve()
    output_dir = (current_dir / args.output_dir).resolve()

    print("=" * 60)
    print("alldata JSON → CSV 轉換工具（欄位對齊 data/*.csv）")
    print("=" * 60)
    print(f"輸入目錄：{input_dir}")
    print(f"輸出目錄：{output_dir}")
    print(f"覆蓋：{'是' if args.overwrite else '否'}")
    print("=" * 60 + "\n")

    if not input_dir.exists():
        print(f"錯誤：找不到輸入目錄：{input_dir}")
        sys.exit(1)

    json_files = sorted(input_dir.glob("*.json"))
    if not json_files:
        print("警告：找不到任何 *.json")
        return

    if args.limit and args.limit > 0:
        json_files = json_files[: args.limit]

    success = 0
    failed = 0
    skipped = 0

    for idx, json_path in enumerate(json_files, 1):
        print(f"[{idx}/{len(json_files)}] 處理：{json_path.name}")
        ok, msg = convert_one_json_to_csv(json_path, output_dir, overwrite=args.overwrite)
        print(f"  {msg}")
        if ok:
            success += 1
        else:
            # 這裡把「已存在未覆蓋」也算 skipped
            if "略過（已存在" in msg:
                skipped += 1
            else:
                failed += 1

    print("\n" + "=" * 60)
    print("轉換完成！")
    print(f"成功：{success} 個")
    print(f"略過：{skipped} 個")
    print(f"失敗：{failed} 個")
    print(f"輸出目錄：{output_dir}")
    print("=" * 60)


if __name__ == "__main__":
    main()





