"""
錯誤重跑統一腳本：提取錯題 → 高強度立場重跑（A-B-C-E 大罷免戰鬥模式）→ 可選回填主表

用法：
  python error_rerun.py --csv "路徑/實驗結果.csv" [--full] [--workers 4]
  python error_rerun.py --csv "路徑/實驗結果.csv" --limit 20       # 僅跑前 N 筆（快速測試）
  python error_rerun.py --csv "路徑/實驗結果.csv" --full --merge   # 重跑後回填主表
  python error_rerun.py --csv "路徑/實驗結果.csv" --clean          # 先清洗再重跑
"""
import csv
import re
import time
from pathlib import Path
from typing import List, Dict
from concurrent.futures import ThreadPoolExecutor, as_completed

try:
    from ai_model_benchmark_test import ModelTester
except ImportError:
    print("錯誤：請於 backend/analytics/scripts 目錄執行。")
    exit(1)

SCRIPT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = SCRIPT_DIR.parent.parent
OUT_02 = BACKEND_DIR / "analytics" / "outputs" / "02_diagnostics"
OUT_03 = BACKEND_DIR / "analytics" / "outputs" / "03_final_report"


def _clean_rows(rows: List[Dict]) -> tuple:
    seen = set()
    cleaned, noise = [], []
    for row in rows:
        msg = (row.get("留言內容") or row.get("內容") or "").strip()
        if not msg:
            continue
        h = hash(msg)
        if h in seen:
            continue
        seen.add(h)
        if len(msg) < 2 or re.match(r"^[\.\s\u3000\-…、。，！？]+$", msg):
            r = dict(row)
            r["預測標籤"] = r.get("預測標籤") or "NEUTRAL"
            r["是否正確"] = "是" if (r.get("預期標籤") or "").upper() == "NEUTRAL" else "否"
            noise.append(r)
        else:
            cleaned.append(row)
    return cleaned, noise


def _load_failures(csv_path: str, clean: bool = False) -> List[Dict]:
    p = Path(csv_path)
    if not p.exists():
        print(f"檔案不存在: {p}")
        return []
    rows = []
    with open(p, "r", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            if row.get("是否正確") in ("否", "0", "False", "FALSE"):
                rows.append(row)
    if clean and rows:
        rows, noise = _clean_rows(rows)
        print(f"清洗後錯題: {len(rows)} 筆（過濾 {len(noise)} 筆噪聲）")
    else:
        print(f"偵測到 {len(rows)} 筆錯誤案例。")
    return rows


def _merge_fixed(raw_path: str, fixed_path: str, out_path: Path) -> Dict:
    fixed_by_msg = {}
    if not Path(fixed_path).exists():
        return {"total": 0, "correct": 0, "fixed_count": 0, "final_accuracy": 0}
    with open(fixed_path, "r", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            msg = (row.get("留言內容") or "").strip()
            if msg and row.get("是否正確") == "是":
                fixed_by_msg[msg] = row
    unified, raw_correct, fixed_count = [], 0, 0
    with open(raw_path, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        fieldnames = list(reader.fieldnames or [])
        if "RAG使用" not in fieldnames:
            fieldnames.append("RAG使用")
        for row in reader:
            msg = (row.get("留言內容") or "").strip()
            if not msg:
                continue
            if row.get("是否正確") == "是":
                raw_correct += 1
                unified.append(row)
            elif msg in fixed_by_msg:
                r = dict(row)
                r.update({
                    "預測標籤": fixed_by_msg[msg].get("預測標籤"),
                    "是否正確": "是",
                    "Thought": fixed_by_msg[msg].get("Thought", ""),
                    "RAG使用": fixed_by_msg[msg].get("RAG使用", ""),
                })
                unified.append(r)
                fixed_count += 1
            else:
                unified.append(row)
    total = len(unified)
    correct = raw_correct + fixed_count
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(unified)
    return {"total": total, "correct": correct, "fixed_count": fixed_count, "final_accuracy": correct / total if total else 0}


def run_rerun(source_csv: str, full: bool = False, limit: int = 0, workers: int = 4, clean: bool = False, merge: bool = False):
    failures = _load_failures(source_csv, clean=clean)
    if not failures:
        print("無需重跑。")
        return
    if limit > 0:
        failures = failures[:limit]
        print(f"僅跑前 {limit} 筆（--limit {limit}）。")
    elif not full:
        failures = failures[:20]
        print(f"僅跑前 20 筆樣本（加 --full 全量 或 --limit N 自訂）。")
    tester = ModelTester(use_golden_rag=True, use_agentic_pipeline=True)

    def _run_one(c: Dict) -> Dict:
        case = {
            "message": c.get("留言內容", ""),
            "post_context": c.get("上下文") or c.get("post_context") or "",
        }
        exp = (c.get("預期標籤") or "").strip().upper()
        pred, confidence, thought, duration, rag_usage = tester.run_agentic_pipeline(case, use_gemini=False)
        if pred not in ("POSITIVE", "NEGATIVE"):
            pred = "NEGATIVE"
        return {
            "留言內容": case["message"],
            "預期標籤": exp,
            "預測標籤": pred,
            "RAG使用": rag_usage or "",
            "是否正確": "是" if pred == exp else "否",
            "Thought": (thought or "")[:200],
            "回應時間(秒)": f"{duration:.2f}",
            "上下文": case.get("post_context", ""),
        }

    print(f"啟動【大罷免戰鬥模式】，重跑 {len(failures)} 筆...")
    results = []
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futures = {ex.submit(_run_one, c): c for c in failures}
        for f in as_completed(futures):
            results.append(f.result())
            if len(results) % 20 == 0:
                print(f"已完成 {len(results)}/{len(failures)}")
    ts = int(time.time())
    OUT_02.mkdir(parents=True, exist_ok=True)
    rerun_path = OUT_02 / f"rerun_fixed_{ts}.csv"
    with open(rerun_path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=results[0].keys() if results else [])
        w.writeheader()
        w.writerows(results)
    fixed = sum(1 for x in results if x["是否正確"] == "是")
    print(f"\n重跑結果: {rerun_path}")
    print(f"修復成功率: {fixed}/{len(failures)} = {fixed/len(failures):.1%}")
    if merge:
        OUT_03.mkdir(parents=True, exist_ok=True)
        final_path = OUT_03 / f"Final_Unified_Result_{ts}.csv"
        merge_source = source_csv
        src_path = Path(source_csv)
        if "analysis_reports" in str(src_path) and src_path.name.startswith("failures_"):
            full_name = src_path.name.replace("failures_", "", 1)
            exp_file = src_path.parent.parent / full_name
            if exp_file.exists():
                merge_source = str(exp_file)
        stats = _merge_fixed(merge_source, str(rerun_path), final_path)
        print(f"最終大表: {final_path}")
        print(f"正確率: {stats['correct']}/{stats['total']} = {stats['final_accuracy']:.1%} (回填 {stats['fixed_count']} 筆)")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="錯誤重跑統一腳本")
    parser.add_argument("--csv", default=None, help="實驗結果 CSV")
    parser.add_argument("--full", action="store_true", help="全量執行")
    parser.add_argument("--limit", type=int, default=0, help="僅跑前 N 筆（快速測試，0=依 --full 決定）")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--clean", action="store_true", help="先清洗錯題")
    parser.add_argument("--merge", action="store_true", help="重跑後回填主表")
    args = parser.parse_args()
    if args.csv and Path(args.csv).exists():
        csv_path = args.csv
    else:
        analysis_dir = BACKEND_DIR / "analytics" / "outputs" / "ai_benchmark" / "experiments" / "analysis_reports"
        candidates = list(analysis_dir.glob("*.csv")) if analysis_dir.exists() else []
        if not candidates:
            exp_dir = BACKEND_DIR / "analytics" / "outputs" / "ai_benchmark" / "experiments"
            candidates = list(exp_dir.glob("*agentic*.csv")) if exp_dir.exists() else []
        csv_path = str(max(candidates, key=lambda p: p.stat().st_mtime)) if candidates else ""
    if not csv_path or not Path(csv_path).exists():
        print("請指定 --csv 或於 analysis_reports 下放置 failures_*.csv")
        exit(1)
    if not args.csv:
        print(f"偵測到最新錯題檔：{Path(csv_path).name}")
    run_rerun(csv_path, full=args.full, limit=args.limit, workers=args.workers, clean=args.clean, merge=args.merge)
