
import pandas as pd
import os

FILE_PATH = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\Thesis_Verification\merged_training_data_20260124_132508_cleaned_merged_by_user.csv"

def inspect_labels():
    try:
        df = pd.read_csv(FILE_PATH, encoding='utf-8-sig', on_bad_lines='skip')
    except:
        df = pd.read_csv(FILE_PATH, encoding='cp950', on_bad_lines='skip')

    print("Columns:", df.columns.tolist())
    
    target_col = '人工修正後情感標籤'
    if target_col in df.columns:
        print(f"\nValue Counts for {target_col}:")
        print(df[target_col].value_counts(dropna=False))
        
        # Check unique values
        print("\nUnique values:", df[target_col].unique())
    else:
        print(f"\nColumn {target_col} not found!")

if __name__ == "__main__":
    inspect_labels()
