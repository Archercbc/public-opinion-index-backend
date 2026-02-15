#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
批次統計實驗 CSV 準確率

分析 experiments 下指定檔案，輸出準確率、F1、混淆矩陣等，並寫入 summary CSV。

用法：
  python batch_accuracy_report.py
  python batch_accuracy_report.py --dir path/to/experiments
"""
import csv
from pathlib import Path
from datetime import datetime

SCRIPT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = SCRIPT_DIR.parent.parent
REPO_ROOT = BACKEND_DIR.parent

EXPERIMENTS_DIR = REPO_ROOT / "backend" / "analytics" / "outputs" / "ai_benchmark" / "experiments"
OUTPUT_DIR = EXPERIMENTS_DIR / "accuracy_reports"

TARGET_FILES = [
    "20260208_Qwen14B_agentic.csv",
    "20260208_Qwen14B_agentic_UPDATED.csv",
    "20260209_Qwen14B_agentic.csv",
    "20260209_Qwen14B_agentic_train_UPDATED.csv",
    "20260211_Qwen14B_agentic.csv",
    "20260213_Qwen14B_agentic.csv",
    "20260214_Qwen14B_agentic.csv",
]


def _analyze_csv(csv_path: Path) -> dict:
    if not csv_path.exists():
        return {"file": csv_path.name, "error": "檔案不存在", "total": 0, "correct": 0, "accuracy": 0}

    total = 0
    correct = 0
    tp = fp = tn = fn = 0
    response_times = []
    confidences = []

    try:
        with open(csv_path, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                total += 1
                expected = (row.get("預期標籤") or "").strip().upper()
                predicted = (row.get("預測標籤") or "").strip().upper()
                is_correct_raw = (row.get("是否正確") or "").strip()

                is_correct = (expected == predicted) or (is_correct_raw in ("是", "True", "1", "TRUE"))
                if is_correct:
                    correct += 1

                if expected == "POSITIVE":
                    if predicted == "POSITIVE":
                        tp += 1
                    else:
                        fn += 1
                elif expected == "NEGATIVE":
                    if predicted == "NEGATIVE":
                        tn += 1
                    else:
                        fp += 1

                try:
                    response_times.append(float(str(row.get("回應時間(秒)", "0")).replace(",", ".")))
                except (ValueError, TypeError):
                    pass
                try:
                    confidences.append(float(row.get("Confidence", 0)))
                except (ValueError, TypeError):
                    pass

        actual_positive = tp + fn
        actual_negative = tn + fp
        pred_positive = tp + fp
        pred_negative = tn + fn

        accuracy = (correct / total * 100) if total else 0
        prec_p = (tp / (tp + fp)) if (tp + fp) > 0 else 0
        rec_p = (tp / (tp + fn)) if (tp + fn) > 0 else 0
        f1_p = 2 * prec_p * rec_p / (prec_p + rec_p) if (prec_p + rec_p) > 0 else 0
        prec_n = (tn / (tn + fn)) if (tn + fn) > 0 else 0
        rec_n = (tn / (tn + fp)) if (tn + fp) > 0 else 0
        f1_n = 2 * prec_n * rec_n / (prec_n + rec_n) if (prec_n + rec_n) > 0 else 0
        f1_macro = (f1_p + f1_n) / 2
        avg_time = sum(response_times) / len(response_times) if response_times else 0
        avg_conf = sum(confidences) / len(confidences) if confidences else 0

        tp_pct = (tp / actual_positive * 100) if actual_positive else 0
        tn_pct = (tn / actual_negative * 100) if actual_negative else 0

        return {
            "file": csv_path.name,
            "total": total,
            "correct": correct,
            "wrong": total - correct,
            "accuracy": round(accuracy, 2),
            "f1_macro": round(f1_macro, 4),
            "f1_positive": round(f1_p, 4),
            "f1_negative": round(f1_n, 4),
            "precision_p": round(prec_p, 4),
            "recall_p": round(rec_p, 4),
            "precision_n": round(prec_n, 4),
            "recall_n": round(rec_n, 4),
            "tp": tp, "fp": fp, "tn": tn, "fn": fn,
            "actual_positive": actual_positive,
            "actual_negative": actual_negative,
            "pred_positive": pred_positive,
            "pred_negative": pred_negative,
            "tp_pct": round(tp_pct, 2),
            "tn_pct": round(tn_pct, 2),
            "avg_response_sec": round(avg_time, 2),
            "avg_confidence": round(avg_conf, 4),
        }
    except Exception as e:
        return {"file": csv_path.name, "error": str(e), "total": 0, "correct": 0, "accuracy": 0}


def run(experiments_dir: Path = None, output_csv: bool = True):
    base = Path(experiments_dir) if experiments_dir else EXPERIMENTS_DIR
    if not base.exists():
        print(f"目錄不存在：{base}")
        return 1

    results = []
    for fname in TARGET_FILES:
        path = base / fname
        r = _analyze_csv(path)
        results.append(r)

    print("\n" + "=" * 130)
    print("實驗準確率統計")
    print("=" * 130)
    print(f"{'檔案':<42} {'總數':>5} {'正確':>5} {'錯誤':>5} {'準確率%':>7} {'F1(macro)':>9} {'平均秒':>7}")
    print("-" * 130)
    for r in results:
        if "error" in r:
            print(f"{r['file']:<42} (錯誤: {r['error']})")
            continue
        print(f"{r['file']:<42} {r['total']:>5} {r['correct']:>5} {r['wrong']:>5} {r['accuracy']:>6.2f}% {r['f1_macro']:>9.4f} {r['avg_response_sec']:>6.2f}s")

    print("-" * 130)
    print("混淆矩陣 (TP/FP/TN/FN)：")
    for r in results:
        if "tp" in r:
            print(f"  {r['file']}: TP={r['tp']} FP={r['fp']} TN={r['tn']} FN={r['fn']}")

    print("-" * 130)
    print("實際數量與預測正確率：")
    print(f"{'檔案':<42} {'實際Pos':>8} {'實際Neg':>8} {'Pos正確(TP)':>12} {'Pos正確%':>10} {'Neg正確(TN)':>12} {'Neg正確%':>10}")
    print("-" * 130)
    for r in results:
        if "actual_positive" in r:
            print(f"  {r['file']:<40} {r['actual_positive']:>8} {r['actual_negative']:>8} {r['tp']:>12} {r['tp_pct']:>9.2f}% {r['tn']:>12} {r['tn_pct']:>9.2f}%")

    print("-" * 130)
    print("預測數量：")
    print(f"{'檔案':<42} {'預測Pos':>8} {'預測Neg':>8}")
    print("-" * 130)
    for r in results:
        if "pred_positive" in r:
            print(f"  {r['file']:<40} {r['pred_positive']:>8} {r['pred_negative']:>8}")
    print("=" * 130 + "\n")

    if output_csv and results:
        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = OUTPUT_DIR / f"accuracy_summary_{ts}.csv"
        valid = [r for r in results if "error" not in r]
        if valid:
            fieldnames = list(valid[0].keys())
            with open(out_path, "w", encoding="utf-8-sig", newline="") as f:
                w = csv.DictWriter(f, fieldnames=fieldnames)
                w.writeheader()
                w.writerows(results)
            print(f"已寫入：{out_path}")

    return 0


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="批次統計實驗準確率")
    parser.add_argument("--dir", type=Path, default=None, help="experiments 目錄路徑")
    parser.add_argument("--no-csv", action="store_true", help="不輸出 summary CSV")
    args = parser.parse_args()
    exit(run(experiments_dir=args.dir, output_csv=not args.no_csv))
