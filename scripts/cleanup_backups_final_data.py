#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
清理 backend/backups/final_data 目錄
僅保留 {立委}_final_data.json 格式
移除：{立委}.json、*_statistics.json、*_alldata*、*_gemini_format*、*_使用者分析* 等
"""

import sys
import io
from pathlib import Path

if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

def should_keep(filename: str) -> bool:
    """僅保留 {立委}_final_data.json 格式"""
    if not filename.endswith('.json'):
        return False
    return filename.endswith('_final_data.json') and not filename.startswith('_')


def should_remove(filename: str) -> bool:
    """判定是否應刪除：非 {立委}_final_data.json 的皆刪除"""
    return not should_keep(filename)


def cleanup_backups_final_data(base_dir: str = ".") -> dict:
    """
    清理 backups/final_data，只保留 {立委}_final_data.json
    移除：{立委}.json、*_statistics.json、*_alldata*、*_gemini_format*、*_使用者分析* 等
    回傳 {'removed': int, 'kept': int, 'files_removed': list}
    """
    base = Path(base_dir).resolve()
    backup_final_dir = base / "backups" / "final_data"
    if not backup_final_dir.exists():
        return {"error": f"目錄不存在: {backup_final_dir}"}

    removed = []
    kept = []
    for f in backup_final_dir.iterdir():
        if not f.is_file() or f.suffix != ".json":
            continue
        name = f.name
        if should_remove(name):
            try:
                f.unlink()
                removed.append(name)
            except Exception as e:
                removed.append(f"{name} (刪除失敗: {e})")
        else:
            kept.append(name)

    return {"removed": len(removed), "kept": len(kept), "files_removed": removed, "files_kept": kept}


def main():
    import argparse
    parser = argparse.ArgumentParser(description="清理 backups/final_data，移除 alldata/gemini_format/使用者分析")
    parser.add_argument("--dry-run", action="store_true", help="僅列出將刪除的檔案，不實際刪除")
    args = parser.parse_args()

    base_dir = Path(__file__).resolve().parent.parent
    if base_dir.name == "scripts":
        base_dir = base_dir.parent

    if args.dry_run:
        backup_final_dir = base_dir / "backups" / "final_data"
        if not backup_final_dir.exists():
            print(f"目錄不存在: {backup_final_dir}")
            return
        to_remove = [f.name for f in backup_final_dir.iterdir()
                     if f.is_file() and f.suffix == ".json" and should_remove(f.name)]
        print(f"[dry-run] 將刪除 {len(to_remove)} 個檔案:")
        for fn in to_remove[:30]:
            print(f"  - {fn}")
        if len(to_remove) > 30:
            print(f"  ... 共 {len(to_remove)} 個")
        return

    result = cleanup_backups_final_data(str(base_dir))
    if "error" in result:
        print(f"❌ {result['error']}")
        sys.exit(1)
    print("backups/final_data 清理完成")
    print(f"  已刪除: {result['removed']} 個檔案")
    print(f"  保留: {result['kept']} 個檔案")
    if result["files_removed"]:
        for fn in result["files_removed"][:20]:
            print(f"    - {fn}")
        if len(result["files_removed"]) > 20:
            print(f"    ... 共 {len(result['files_removed'])} 個")


if __name__ == "__main__":
    main()
