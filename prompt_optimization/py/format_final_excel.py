"""
格式化最終 Excel 報告 V4 (Stable)
"""
import pandas as pd
import json
import os

BASE_DIR = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\Thesis_Verification"

# Inputs
FULL_JSON = os.path.join(BASE_DIR, "full_dataset_analysis.json")
# Output
OUTPUT_EXCEL = os.path.join(BASE_DIR, "Final_Complete_Report_v3.xlsx")

def main():
    print("Formatting Final Excel Report from Fast Analysis (Filtering Empty)...")
    
    if not os.path.exists(FULL_JSON):
        print(f"Missing input file: {FULL_JSON}")
        return

    # 1. Load Data
    with open(FULL_JSON, 'r', encoding='utf-8') as f:
        data = json.load(f)
    
    df_all = pd.DataFrame(data)
    
    # 填補缺失值 (以防萬一)
    if 'Text' not in df_all.columns:
        df_all['Text'] = ''
        
    # --- FILTERING LOGIC ---
    before_len = len(df_all)
    # Convert to string, strip whitespace
    df_all['Text_Str'] = df_all['Text'].astype(str).str.strip()
    # Filter out empty, 'nan', 'None'
    df_all = df_all[
        (df_all['Text'].notna()) & 
        (df_all['Text_Str'] != '') & 
        (df_all['Text_Str'].str.lower() != 'nan') &
        (df_all['Text_Str'].str.lower() != 'none')
    ]
    after_len = len(df_all)
    print(f"Filtered out {before_len - after_len} empty/invalid samples. Remaining: {after_len}")
    
    # Drop temp column
    df_all = df_all.drop(columns=['Text_Str'])
    # -----------------------
    
    # 填補其他列
    if 'Status' not in df_all.columns: df_all['Status'] = 'Unknown'
    for col in ['Status', 'AI_Predicted_Label', 'AI_Rationale', 'Corrected_Analysis']:
        if col not in df_all.columns:
            df_all[col] = ''
            
    df_all['Status'] = df_all['Status'].fillna('Unknown')
    df_all['AI_Predicted_Label'] = df_all['AI_Predicted_Label'].fillna('Unknown')

    # 統計
    total = len(df_all)
    
    correct_df = df_all[df_all['Status'] == 'Correct']
    wrong_df = df_all[df_all['Status'] == 'Wrong']
    
    correct = len(correct_df)
    errors = len(wrong_df) 
    
    # System Error check
    sys_errors = len(df_all[df_all['AI_Predicted_Label'].astype(str).str.contains('FATAL_ERROR|FAILED')])
    
    # FP / FN
    df_all['AI_Predicted_Label'] = df_all['AI_Predicted_Label'].astype(str)
    df_all['True_Label'] = df_all['True_Label'].astype(str)
    
    wrong_clean = wrong_df[wrong_df['AI_Predicted_Label'].isin(['POSITIVE', 'NEGATIVE'])]
    
    fp = len(wrong_clean[(wrong_clean['AI_Predicted_Label'] == 'POSITIVE') & (wrong_clean['True_Label'] == 'NEGATIVE')])
    fn = len(wrong_clean[(wrong_clean['AI_Predicted_Label'] == 'NEGATIVE') & (wrong_clean['True_Label'] == 'POSITIVE')])
    
    # Accuracy
    valid_total = total - sys_errors
    
    accuracy = correct / valid_total if valid_total > 0 else 0
    error_rate = errors / valid_total if valid_total > 0 else 0
    
    # Sheet 1: Summary
    summary_data = {
        '指標': ['總樣本數', '有效樣本數', '預測正確數', '預測錯誤數', '準確率 (Accuracy)', '誤判率 (Error Rate)', '', '誤判詳情', 'False Positive (負面被判成正面)', 'False Negative (正面被判成負面)'],
        '數值': [total, valid_total, correct, errors, f"{accuracy:.2%}", f"{error_rate:.2%}", '', '', fp, fn],
        '說明': ['', '排除 API Error', '', '包含 Wrong 和 API Error', '', '', '', '', '模型看不懂反串/高級黑 (主要錯誤)', '模型對支持言論過敏 (次要錯誤)']
    }
    df_summary = pd.DataFrame(summary_data)
    
    # Sheet 2: Detail
    df_wrong_detail = wrong_df[['Text', 'True_Label', 'AI_Predicted_Label', 'AI_Rationale', 'Corrected_Analysis']]
    df_full_detail = df_all[['Text', 'True_Label', 'AI_Predicted_Label', 'Status', 'AI_Rationale', 'Corrected_Analysis']]

    # Create Excel
    try:
        with pd.ExcelWriter(OUTPUT_EXCEL, engine='openpyxl') as writer:
            df_summary.to_excel(writer, sheet_name='統計總覽', index=False)
            df_wrong_detail.to_excel(writer, sheet_name='深度誤判分析', index=False)
            df_full_detail.to_excel(writer, sheet_name='全量數據詳情', index=False)
            
        print(f"Successfully created: {OUTPUT_EXCEL}")
        print(f"Accuracy: {accuracy:.2%}")
    except Exception as e:
        print(f"Error creating Excel: {e}")

if __name__ == "__main__":
    main()
