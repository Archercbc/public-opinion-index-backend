
import pandas as pd
import os

FILE_PATH = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\Thesis_Verification\merged_training_data_20260124_132508_cleaned_merged_by_user.csv"
OUTPUT_GARBAGE = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\Thesis_Verification\garbage_data.csv"
OUTPUT_CLEAN = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\Thesis_Verification\truly_cleaned_training_data.csv"

def extract_garbage():
    print("Loading data...")
    try:
        df = pd.read_csv(FILE_PATH, encoding='utf-8-sig', on_bad_lines='skip')
    except:
        df = pd.read_csv(FILE_PATH, encoding='cp950', on_bad_lines='skip')

    print(f"Total rows: {len(df)}")
    
    label_col = '人工修正後情感標籤'
    text_col = '留言內容'
    
    # 1. Check Labels
    print(f"Unique labels before cleaning: {df[label_col].unique()}")
    
    # Garbage Criteria 1: Label is NOT POSITIVE or NEGATIVE
    # normalize labels to string and upper case and strip
    df[label_col] = df[label_col].astype(str).str.strip().str.upper()
    
    valid_labels = ['POSITIVE', 'NEGATIVE']
    mask_bad_label = ~df[label_col].isin(valid_labels)
    
    print(f"Rows with bad labels: {mask_bad_label.sum()}")
    print("Bad label examples:", df[mask_bad_label][label_col].unique())

    # Garbage Criteria 2: Text is weird (Empty, extremely short)
    # Check for NaN text
    mask_empty_text = df[text_col].isna() | (df[text_col].astype(str).str.strip() == '')
    # Check for text length < 2 (usually noise)
    mask_short_text = df[text_col].astype(str).str.len() < 2
    
    mask_bad_text = mask_empty_text | mask_short_text
    print(f"Rows with bad text (Empty/Short): {mask_bad_text.sum()}")
    
    # Combine Masks
    mask_garbage = mask_bad_label | mask_bad_text
    
    # Split
    df_garbage = df[mask_garbage]
    df_clean = df[~mask_garbage]
    
    print(f"Garbage count: {len(df_garbage)}")
    print(f"Clean count: {len(df_clean)}")
    
    # Save
    df_garbage.to_csv(OUTPUT_GARBAGE, index=False, encoding='utf-8-sig')
    print(f"Saved garbage to: {OUTPUT_GARBAGE}")
    
    # Also save clean? User didn't strictly ask but good to have
    # df_clean.to_csv(OUTPUT_CLEAN, index=False, encoding='utf-8-sig')
    # print(f"Saved clean to: {OUTPUT_CLEAN}")

if __name__ == "__main__":
    extract_garbage()
