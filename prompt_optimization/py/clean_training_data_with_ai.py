"""
AI 輔助訓練數據清洗腳本
目的: 掃描訓練數據，找出 AI 認為標籤錯誤或無法判斷的數據，將其視為 "疑似垃圾/爭議數據"。
"""
import pandas as pd
import json
import os
import requests
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor
from tqdm import tqdm
import re
import time
import random
import threading

# Config
BASE_DIR = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\Thesis_Verification"
TARGET_CSV = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\Thesis_Verification\merged_training_data_20260124_132508_cleaned_merged_by_user.csv"
OUTPUT_QUESTIONABLE = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\Thesis_Verification\questionable_training_data.csv"
OUTPUT_CLEAN = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\Thesis_Verification\high_quality_training_data.csv"
PROMPT_DIR = os.path.join(BASE_DIR, "data-prote", "CLEANED_RETRAIN", "prompts")

load_dotenv(os.path.join(os.path.dirname(BASE_DIR), ".env"))
API_KEYS = os.getenv("GEMINI_API_KEYS").split(',')
key_cycle = 0
key_lock = threading.Lock()

def get_next_key():
    global key_cycle
    with key_lock:
        k = API_KEYS[key_cycle % len(API_KEYS)]
        key_cycle += 1
        return k

# API URL
API_URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent"

def get_best_prompt_content():
    files = [f for f in os.listdir(PROMPT_DIR) if f.endswith('.txt') and 'acc_' in f]
    if not files: return "你是情感分析專家。請判斷以下留言是 POSITIVE 還是 NEGATIVE。\n以 JSON 格式輸出: {\"Label\": \"...\", \"Rationale\": \"...\"}"
    files.sort(key=lambda x: float(re.search(r'acc_(\d+\.\d+)', x).group(1)), reverse=True)
    path = os.path.join(PROMPT_DIR, files[0])
    with open(path, 'r', encoding='utf-8') as f:
        return f.read().strip()

def call_gemini(text, prompt_template):
    full_prompt = prompt_template + f"\n\n請分析以下留言:\n{text}"
    max_retries = 3 # Fast scan
    for _ in range(max_retries):
        api_key = get_next_key()
        try:
            resp = requests.post(
                f"{API_URL}?key={api_key}",
                headers={'Content-Type': 'application/json'},
                json={"contents": [{"parts": [{"text": full_prompt}]}]},
                timeout=10
            )
            if resp.status_code == 200:
                return resp.json()
            elif resp.status_code == 429:
                time.sleep(1)
                continue
        except:
            time.sleep(1)
            continue
    return None

def process_row(row, prompt_template):
    text = str(row.get('留言內容', '')).strip()
    true_label = str(row.get('人工修正後情感標籤', '')).strip().upper()
    
    if not text or len(text) < 2 or true_label not in ['POSITIVE', 'NEGATIVE']:
        return {**row, 'Scan_Result': 'Format_Error', 'AI_Pred': 'NONE'}
        
    resp = call_gemini(text, prompt_template)
    if not resp:
        return {**row, 'Scan_Result': 'API_Error', 'AI_Pred': 'NONE'}
        
    try:
        content = resp['candidates'][0]['content']['parts'][0]['text']
        # Extract JSON
        json_str = ""
        if '```json' in content: json_str = content.split('```json')[1].split('```')[0].strip()
        elif '```' in content: json_str = content.split('```')[1].split('```')[0].strip()
        else: json_str = content
        
        json_str = re.sub(r',\s*}', '}', json_str)
        result = json.loads(json_str)
        ai_label = result.get("Label", "UNKNOWN").upper()
        rationale = result.get("Rationale", "")
        
        if ai_label == true_label:
            return {**row, 'Scan_Result': 'Clean', 'AI_Pred': ai_label, 'AI_Rationale': rationale}
        else:
            return {**row, 'Scan_Result': 'Questionable', 'AI_Pred': ai_label, 'AI_Rationale': rationale}
            
    except:
        return {**row, 'Scan_Result': 'Parse_Error', 'AI_Pred': 'ERROR'}

def main():
    print(f"Scanning Training Data: {TARGET_CSV}")
    if not os.path.exists(TARGET_CSV): return
    
    # Try different encodings
    try: df = pd.read_csv(TARGET_CSV, encoding='utf-8-sig', on_bad_lines='skip')
    except: df = pd.read_csv(TARGET_CSV, encoding='cp950', on_bad_lines='skip')
    
    prompt = get_best_prompt_content()
    
    results = []
    with ThreadPoolExecutor(max_workers=10) as executor:
        futures = []
        for _, row in df.iterrows():
            futures.append(executor.submit(process_row, row.to_dict(), prompt))
            
        for future in tqdm(futures, total=len(df)):
            results.append(future.result())
            
    # Save
    res_df = pd.DataFrame(results)
    
    # Split
    questionable_df = res_df[res_df['Scan_Result'] != 'Clean']
    clean_df = res_df[res_df['Scan_Result'] == 'Clean']
    
    questionable_df.to_csv(OUTPUT_QUESTIONABLE, index=False, encoding='utf-8-sig')
    clean_df.to_csv(OUTPUT_CLEAN, index=False, encoding='utf-8-sig')
    
    print(f"Scan Complete.")
    print(f"Clean Data: {len(clean_df)}")
    print(f"Questionable/Garbage Data: {len(questionable_df)}")
    print(f"Saved Questionable to: {OUTPUT_QUESTIONABLE}")

if __name__ == "__main__":
    main()
