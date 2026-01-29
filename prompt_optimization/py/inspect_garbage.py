
import pandas as pd
import os

FILE_PATH = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\Thesis_Verification\merged_training_data_20260124_132508_cleaned_merged_by_user.csv"

def inspect_data():
    if not os.path.exists(FILE_PATH):
        print(f"File not found: {FILE_PATH}")
        return

    try:
        df = pd.read_csv(FILE_PATH, encoding='utf-8-sig', on_bad_lines='skip')
    except:
        df = pd.read_csv(FILE_PATH, encoding='cp950', on_bad_lines='skip')

    print(f"Total rows: {len(df)}")
    print("\nColumns:", df.columns.tolist())
    
    print("\n--- Missing Values ---")
    print(df.isnull().sum())
    
    print("\n--- Label Distribution (if applicable) ---")
    possible_label_cols = [c for c in df.columns if 'label' in c.lower()]
    for col in possible_label_cols:
        print(f"\nValue Counts for {col}:")
        print(df[col].value_counts(dropna=False).head(20))
        
    print("\n--- Text Content Check ---")
    possible_text_cols = [c for c in df.columns if 'content' in c.lower() or 'text' in c.lower() or '留言' in c]
    text_col = possible_text_cols[0] if possible_text_cols else None
    
    if text_col:
        print(f"\nAnalyzing column: {text_col}")
        # Check for empty or whitespace only
        empty_mask = df[text_col].astype(str).str.strip() == ''
        print(f"Empty/Whitespace rows: {empty_mask.sum()}")
        
        # Check for NaN literal
        nan_literal_mask = df[text_col].astype(str).str.lower().isin(['nan', 'none', 'null'])
        print(f"'nan'/'none' string rows: {nan_literal_mask.sum()}")
        
        # Check for very short text
        short_mask = df[text_col].astype(str).str.len() < 2
        print(f"Length < 2 rows: {short_mask.sum()}")

if __name__ == "__main__":
    inspect_data()
