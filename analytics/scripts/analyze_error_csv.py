import csv
import os
from pathlib import Path
from collections import Counter

def analyze_csv_results(input_path: str):
    input_file = Path(input_path)
    if not input_file.exists():
        print(f"❌ 找不到檔案: {input_file.absolute()}")
        return

    # 設定輸出路徑：在原始檔案旁建立 failures 目錄
    output_dir = input_file.parent / "analysis_reports"
    output_dir.mkdir(parents=True, exist_ok=True)
    failure_csv_path = output_dir / f"failures_{input_file.name}"

    # 統計變量
    total = 0
    correct_count = 0
    failures = []
    
    # 混淆矩陣變量 (以 POSITIVE 為正類)
    tp = fp = tn = fn = 0
    
    # 時間與信心度統計
    response_times = []
    confidences = []

    print(f"📂 正在分析: {input_file.name}")

    try:
        with open(input_file, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for row in reader:
                total += 1
                
                # 獲取基礎欄位（欄位存在但值為空時 get 可能回傳 None）
                msg = (row.get("留言內容") or "")
                expected = (row.get("預期標籤") or "").strip().upper()
                predicted = (row.get("預測標籤") or "").strip().upper()
                is_correct_raw = (row.get("是否正確") or "").strip()
                
                # 數值轉換
                try:
                    resp_time = float(row.get("回應時間(秒)", 0))
                    response_times.append(resp_time)
                except: pass
                
                try:
                    conf = float(row.get("Confidence", 0))
                    confidences.append(conf)
                except: pass

                # 判斷邏輯
                is_actually_correct = (expected == predicted) or (is_correct_raw in ["是", "True", "1"])
                
                if is_actually_correct:
                    correct_count += 1
                else:
                    failures.append(row)

                # 混淆矩陣計算 (用於 F1-Score)
                if expected == "POSITIVE":
                    if predicted == "POSITIVE": tp += 1
                    else: fn += 1
                elif expected == "NEGATIVE":
                    if predicted == "NEGATIVE": tn += 1
                    else: fp += 1

        # 計算統計指標
        accuracy = (correct_count / total) * 100 if total > 0 else 0
        precision = tp / (tp + fp) if (tp + fp) > 0 else 0
        recall = tp / (tp + fn) if (tp + fn) > 0 else 0
        f1_score = 2 * (precision * recall) / (precision + recall) if (precision + recall) > 0 else 0
        avg_time = sum(response_times) / len(response_times) if response_times else 0
        avg_conf = sum(confidences) / len(confidences) if confidences else 0

        # 寫入錯誤題目 CSV
        if failures:
            fieldnames = failures[0].keys()
            with open(failure_csv_path, "w", encoding="utf-8-sig", newline="") as f:
                writer = csv.DictWriter(f, fieldnames=fieldnames)
                writer.writeheader()
                writer.writerows(failures)

        # 輸出結果
        print("\n" + "="*50)
        print("📊 測試結果總結報告")
        print("-"*50)
        print(f"📝 總測試題數: {total}")
        print(f"✅ 正確題數:   {correct_count}")
        print(f"❌ 錯誤題數:   {len(failures)}")
        print(f"🎯 準確度 (Accuracy): {accuracy:.2f}%")
        print("-"*50)
        print(f"📈 Precision (P): {precision:.4f}")
        print(f"📉 Recall (R):    {recall:.4f}")
        print(f"🏆 F1-Score:      {f1_score:.4f}")
        print("-"*50)
        print(f"⏱️ 平均回應時間: {avg_time:.2f} 秒")
        print(f"💡 平均信心度:   {avg_conf:.4f}")
        print("="*50)
        print(f"📁 錯誤題目清單已存至: {failure_csv_path.absolute()}")
        print("="*50 + "\n")

    except Exception as e:
        print(f"❌ 發生錯誤: {e}")

if __name__ == "__main__":
    # 請在此輸入你的 CSV 路徑
    TARGET_CSV = r"D:\GitHub\social-media-analize\backend\analytics\outputs\ai_benchmark\experiments\20260214_Qwen14B_agentic.csv"
    analyze_csv_results(TARGET_CSV)