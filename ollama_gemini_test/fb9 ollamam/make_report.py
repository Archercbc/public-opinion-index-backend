import json
import os
import glob
import csv
import sys

# Directory containing the JSON files
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
VAL_HIS_DIR = os.path.join(BASE_DIR, "val_his")
OUTPUT_CSV = os.path.join(BASE_DIR, "fb9_analysis_report.csv")
OUTPUT_XLSX = os.path.join(BASE_DIR, "fb9_analysis_report.xlsx")

def main():
    print(f"Scanning {VAL_HIS_DIR}...")
    json_files = glob.glob(os.path.join(VAL_HIS_DIR, "*.json"))
    
    if not json_files:
        print("No JSON files found in val_his!")
        return

    all_records = []
    
    for jf in json_files:
        print(f"Loading {os.path.basename(jf)}...")
        try:
            with open(jf, "r", encoding="utf-8") as f:
                data = json.load(f)
                # data should be a list of records
                if isinstance(data, list):
                    all_records.extend(data)
                else:
                    print(f"Warning: {jf} content is not a list.")
        except Exception as e:
            print(f"Error reading {jf}: {e}")

    total = len(all_records)
    if total == 0:
        print("No records loaded.")
        return

    correct_count = sum(1 for r in all_records if r.get('is_correct', False))
    accuracy = correct_count / total if total > 0 else 0
    
    # Error Analysis
    predictions = [r.get('prediction', 'UNKNOWN') for r in all_records]
    expecteds = [r.get('expected', 'UNKNOWN') for r in all_records]
    
    tp = sum(1 for p, e in zip(predictions, expecteds) if p == 'POSITIVE' and e == 'POSITIVE')
    tn = sum(1 for p, e in zip(predictions, expecteds) if p == 'NEGATIVE' and e == 'NEGATIVE')
    fp = sum(1 for p, e in zip(predictions, expecteds) if p == 'POSITIVE' and e == 'NEGATIVE')
    fn = sum(1 for p, e in zip(predictions, expecteds) if p == 'NEGATIVE' and e == 'POSITIVE')
    
    print("\n" + "="*40)
    print("      ANALYSIS REPORT (fb9 ollamam)")
    print("="*40)
    print(f"Total Items: {total}")
    print(f"Correct:     {correct_count}")
    print(f"Accuracy:    {accuracy:.2%}")
    print("-" * 20)
    print(f"True Positives  (POS/POS): {tp}")
    print(f"True Negatives  (NEG/NEG): {tn}")
    print(f"False Positives (Pred POS but Act NEG): {fp} (MODEL TOO OPTIMISTIC)")
    print(f"False Negatives (Pred NEG but Act POS): {fn} (MODEL TOO PESSIMISTIC)")
    print("="*40)
    
    # Export to CSV
    headers = ["text", "expected", "prediction", "is_correct", "rationale", "source_file"]
    
    # We didn't track source file per record, but we loaded them all. 
    # Just outputting the aggregated data.
    
    try:
        with open(OUTPUT_CSV, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(headers)
            for r in all_records:
                writer.writerow([
                    r.get('text', ''),
                    r.get('expected', ''),
                    r.get('prediction', ''),
                    r.get('is_correct', ''),
                    r.get('rationale', ''),
                    "aggregated"
                ])
        print(f"\nSuccessfully wrote CSV report to: {OUTPUT_CSV}")
    except Exception as e:
        print(f"Error writing CSV: {e}")

    # Try Excel (requires pandas and openpyxl)
    try:
        import pandas as pd
        df = pd.DataFrame(all_records)
        # Select and reorder columns if they exist
        cols = ['text', 'expected', 'prediction', 'is_correct', 'rationale']
        cols = [c for c in cols if c in df.columns]
        df = df[cols]
        
        df.to_excel(OUTPUT_XLSX, index=False)
        print(f"Successfully wrote Excel report to: {OUTPUT_XLSX}")
    except ImportError:
        print("\nNote: 'pandas' or 'openpyxl' not installed. Skipped Excel generation (CSV only).")
    except Exception as e:
        print(f"Error writing Excel: {e}")

if __name__ == "__main__":
    main()
