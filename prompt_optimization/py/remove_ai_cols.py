
import pandas as pd
import os

FILE_PATH = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\Thesis_Verification\questionable_training_data.csv"
OUTPUT_PATH = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\Thesis_Verification\questionable_training_data_clean.csv"

def clean_csv():
    if not os.path.exists(FILE_PATH):
        print("File not found.")
        return
        
    df = pd.read_csv(FILE_PATH, encoding='utf-8-sig')
    
    # Remove columns
    cols_to_remove = ['Scan_Result', 'AI_Pred', 'AI_Rationale']
    df_new = df.drop(columns=[c for c in cols_to_remove if c in df.columns])
    
    df_new.to_csv(OUTPUT_PATH, index=False, encoding='utf-8-sig')
    print(f"Saved cleaned file to: {OUTPUT_PATH}")

if __name__ == "__main__":
    clean_csv()
