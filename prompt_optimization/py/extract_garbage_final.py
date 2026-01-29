
import pandas as pd
import os

FILE_PATH = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\Thesis_Verification\merged_training_data_20260124_132508_cleaned_merged_by_user.csv"
OUTPUT_GARBAGE = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\Thesis_Verification\garbage_data.csv"

def extract_garbage_final():
    print("Loading data...")
    try:
        df = pd.read_csv(FILE_PATH, encoding='utf-8-sig', on_bad_lines='skip')
    except:
        df = pd.read_csv(FILE_PATH, encoding='cp950', on_bad_lines='skip')

    print(f"Total rows loaded: {len(df)}")
    
    label_col = '人工修正後情感標籤'
    text_col = '留言內容'
    
    # Normalize labels
    if label_col not in df.columns:
        print(f"Column {label_col} not found! Columns: {df.columns.tolist()}")
        return

    df['Label_Norm'] = df[label_col].astype(str).str.strip().str.upper()
    df['Text_Len'] = df[text_col].astype(str).str.len()
    
    # Criteria 1: Non-Binary Labels
    mask_label_garbage = ~df['Label_Norm'].isin(['POSITIVE', 'NEGATIVE'])
    
    # Criteria 2: Text Issues
    # Empty, NaN, or very short (<2 chars)
    mask_text_short = df['Text_Len'] < 2
    mask_text_nan = df[text_col].isna() | (df[text_col].astype(str).str.strip() == '') | (df[text_col].astype(str).str.lower() == 'nan')
    
    mask_text_garbage = mask_text_short | mask_text_nan
    
    # Combine
    mask_total_garbage = mask_label_garbage | mask_text_garbage
    
    df_garbage = df[mask_total_garbage].copy()
    
    # Add Reason Column
    df_garbage['Reason'] = ''
    df_garbage.loc[mask_label_garbage, 'Reason'] += 'Non-Binary Label; '
    df_garbage.loc[mask_text_short, 'Reason'] += 'Text Too Short; '
    df_garbage.loc[mask_text_nan, 'Reason'] += 'Text Empty/NaN; '
    
    # Save
    df_garbage.to_csv(OUTPUT_GARBAGE, index=False, encoding='utf-8-sig')
    
    print("-" * 30)
    print(f"Total Garbage Identified: {len(df_garbage)}")
    print(f"  - Non-Binary Labels (NEUTRAL/etc): {mask_label_garbage.sum()}")
    print(f"  - Empty/Short Text: {mask_text_garbage.sum()}")
    print("-" * 30)
    print(f"Garbage saved to: {OUTPUT_GARBAGE}")
    
    # Preview garbage types
    print("\nNon-Binary Label Breakdown:")
    print(df[mask_label_garbage][label_col].value_counts())

if __name__ == "__main__":
    extract_garbage_final()
