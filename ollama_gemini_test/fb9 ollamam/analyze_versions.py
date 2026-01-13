import json
import os
import pandas as pd

# Data Mapping
# Assuming mapping based on order and user description
# Batch 1 -> 200 (User said 20, but file says 200. I'll use file name)
# Batch 2 -> 400
# Batch 3 -> 600
# Batch 4 -> 800

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

VERSIONS = [
    {"limit": 200, "val_file": "val_his/validation_batch_1.json", "prompt_file": "prompt/train_prompt_200.txt"},
    {"limit": 400, "val_file": "val_his/validation_batch_2.json", "prompt_file": "prompt/train_prompt_400.txt"},
    {"limit": 600, "val_file": "val_his/validation_batch_3.json", "prompt_file": "prompt/train_prompt_600.txt"},
    {"limit": 800, "val_file": "val_his/validation_batch_4.json", "prompt_file": "prompt/train_prompt_800.txt"},
]

def get_file_content_length(filepath):
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            content = f.read()
            return len(content)
    except Exception as e:
        print(f"Error reading {filepath}: {e}")
        return 0

def analyze_batch(val_path):
    try:
        with open(val_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        
        df = pd.DataFrame(data)
        if 'is_correct' not in df.columns:
            # Try to infer if missing
            return None
        
        # Ensure bool
        df['is_correct'] = df['is_correct'].astype(bool)
        
        total = len(df)
        correct = df['is_correct'].sum()
        accuracy = correct / total if total > 0 else 0
        
        # Error Analysis
        fp = len(df[(df['prediction'] == 'POSITIVE') & (df['expected'] == 'NEGATIVE')])
        fn = len(df[(df['prediction'] == 'NEGATIVE') & (df['expected'] == 'POSITIVE')])
        
        return {
            "Total Samples": total,
            "Correct": correct,
            "Accuracy": accuracy,
            "False Positives": fp,
            "False Negatives": fn
        }
    except Exception as e:
        print(f"Error analyzing {val_path}: {e}")
        return None

def main():
    report_data = []
    
    for v in VERSIONS:
        val_path = os.path.join(BASE_DIR, v["val_file"])
        prompt_path = os.path.join(BASE_DIR, v["prompt_file"])
        
        print(f"Processing version {v['limit']}...")
        
        stats = analyze_batch(val_path)
        prompt_len = get_file_content_length(prompt_path)
        
        if stats:
            row = {
                "Training Data Size": v["limit"],
                "Validation Batch": os.path.basename(v["val_file"]),
                "Prompt Length (Chars)": prompt_len,
                "Accuracy": f"{stats['Accuracy']:.2%}",
                "Total Samples": stats["Total Samples"],
                "Correct Count": stats["Correct"],
                "False Positives (Pred POS, Act NEG)": stats["False Positives"],
                "False Negatives (Pred NEG, Act POS)": stats["False Negatives"],
                "Error Rate": f"{(1 - stats['Accuracy']):.2%}"
            }
            report_data.append(row)
    
    # Create DataFrame
    summary_df = pd.DataFrame(report_data)
    
    # Save to Excel
    output_path = os.path.join(BASE_DIR, "fb9_version_comparison.xlsx")
    summary_df.to_excel(output_path, index=False)
    
    print("\n=== Version Comparison Report ===")
    print(summary_df.to_string())
    print(f"\nReport saved to: {output_path}")

if __name__ == "__main__":
    main()
