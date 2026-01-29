"""
最終驗證 - Premium數據集
使用Round 4最佳提示詞驗證1267個樣本
"""

import pandas as pd
import json
import os
from datetime import datetime
import google.generativeai as genai
from dotenv import load_dotenv
import time
from tqdm import tqdm
from concurrent.futures import ThreadPoolExecutor, as_completed

# 載入 API Keys
load_dotenv()
api_keys_str = os.getenv("GEMINI_API_KEYS")
API_KEYS = api_keys_str.split(',') if api_keys_str else []
print(f"[INFO] Loaded {len(API_KEYS)} API Keys")

# API Rotation
import threading
api_key_lock = threading.Lock()
api_key_index = 0

def get_next_api_key():
    global api_key_index
    with api_key_lock:
        key = API_KEYS[api_key_index % len(API_KEYS)]
        api_key_index += 1
        return key

def get_model():
    genai.configure(api_key=get_next_api_key())
    return genai.GenerativeModel("gemini-2.0-flash")

# 路徑
BASE_DIR = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\Thesis_Verification"
DATA_DIR = os.path.join(BASE_DIR, "data-prote")
PREMIUM_CSV = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\VVVV\test_data_premium_20260125_172015.csv"
BEST_PROMPT_PATH = os.path.join(DATA_DIR, "HIS_BEST80", "protegi_round_4_acc_0.8000.txt")

def load_prompt():
    with open(BEST_PROMPT_PATH, 'r', encoding='utf-8') as f:
        return f.read().strip()

def predict_single(prompt, row, max_retries=3):
    """單個預測"""
    text = row['留言內容']
    context = row.get('上下文', '')
    
    full_prompt = f"{prompt}\n\n【留言內容】\n{text}"
    if context and str(context) != 'nan':
        full_prompt += f"\n\n【上下文】\n{context}"
    
    for attempt in range(max_retries):
        try:
            model = get_model()
            response = model.generate_content(
                full_prompt,
                generation_config=genai.types.GenerationConfig(
                    temperature=0.1,
                    max_output_tokens=500,
                )
            )
            
            result_text = response.text.strip()
            
            if '{' in result_text and '}' in result_text:
                start = result_text.find('{')
                end = result_text.rfind('}') + 1
                json_str = result_text[start:end]
                result = json.loads(json_str)
                label = result.get('Label', 'UNKNOWN')
                rationale = result.get('Rationale', '')
                
                if label.upper() in ['POSITIVE', 'POS', '正面', '反對罷免']:
                    return 'POSITIVE', rationale
                elif label.upper() in ['NEGATIVE', 'NEG', '負面', '支持罷免']:
                    return 'NEGATIVE', rationale
            
            if 'POSITIVE' in result_text.upper():
                return 'POSITIVE', result_text[:200]
            elif 'NEGATIVE' in result_text.upper():
                return 'NEGATIVE', result_text[:200]
            
            return 'UNKNOWN', ''
            
        except Exception as e:
            if attempt < max_retries - 1:
                wait_time = 2 ** attempt
                time.sleep(wait_time)
            else:
                return 'UNKNOWN', f'Error: {str(e)}'
    
    return 'UNKNOWN', 'Max retries exceeded'

def evaluate_dataset(test_df, prompt):
    """評估數據集 - 並行版本"""
    
    print(f"\n[EVAL] Evaluating premium dataset...")
    print(f"[PROMPT] Round 4 (Best)")
    print(f"[PARALLEL] Using {len(API_KEYS)} API keys")
    print("="*80)
    
    def process_single_row(row_data):
        idx, row = row_data
        true_label = row['人工修正後情感標籤'].strip().upper()
        
        if true_label in ['POSITIVE', 'POS', '正面']:
            true_label = 'POSITIVE'
        elif true_label in ['NEGATIVE', 'NEG', '負面']:
            true_label = 'NEGATIVE'
        else:
            return None
        
        pred_label, rationale = predict_single(prompt, row)
        is_correct = (pred_label == true_label)
        
        return {
            'index': int(idx),
            'text': row['留言內容'],
            'context': row.get('上下文', ''),
            'true_label': true_label,
            'predicted_label': pred_label,
            'rationale': rationale,
            'is_correct': is_correct
        }
    
    results = []
    correct = 0
    total = 0
    
    with ThreadPoolExecutor(max_workers=min(10, len(API_KEYS) * 2)) as executor:
        futures = [
            executor.submit(process_single_row, (idx, row))
            for idx, row in test_df.iterrows()
        ]
        
        for future in tqdm(as_completed(futures), total=len(futures), desc="Evaluating"):
            result = future.result()
            if result:
                results.append(result)
                if result['is_correct']:
                    correct += 1
                total += 1
    
    accuracy = correct / total if total > 0 else 0
    
    print(f"\n{'='*80}")
    print(f"[RESULT] Accuracy: {accuracy:.2%} ({correct}/{total})")
    print(f"{'='*80}\n")
    
    return results, accuracy, correct, total

def save_results(results, accuracy, correct, total):
    """保存結果"""
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    # 錯誤分析
    errors = [r for r in results if not r['is_correct']]
    error_types = {
        'POSITIVE_to_NEGATIVE': [e for e in errors if e['true_label'] == 'POSITIVE' and e['predicted_label'] == 'NEGATIVE'],
        'NEGATIVE_to_POSITIVE': [e for e in errors if e['true_label'] == 'NEGATIVE' and e['predicted_label'] == 'POSITIVE'],
        'UNKNOWN': [e for e in errors if e['predicted_label'] == 'UNKNOWN']
    }
    
    full_results = {
        'timestamp': timestamp,
        'dataset': 'Premium Dataset (Final)',
        'dataset_path': PREMIUM_CSV,
        'prompt': 'Round 4 (HIS_BEST80)',
        'total_samples': total,
        'correct_predictions': correct,
        'accuracy': accuracy,
        'error_breakdown': {
            'POSITIVE_to_NEGATIVE': len(error_types['POSITIVE_to_NEGATIVE']),
            'NEGATIVE_to_POSITIVE': len(error_types['NEGATIVE_to_POSITIVE']),
            'UNKNOWN': len(error_types['UNKNOWN'])
        },
        'predictions': results
    }
    
    output_path = os.path.join(DATA_DIR, f"premium_validation_results_{timestamp}.json")
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(full_results, f, ensure_ascii=False, indent=2)
    print(f"[SAVED] Complete results: {output_path}")
    
    # 簡要報告
    summary = {
        'timestamp': timestamp,
        'dataset': 'Premium Dataset (1267 samples)',
        'prompt': 'Round 4 (Best)',
        'accuracy': f"{accuracy:.2%}",
        'correct': correct,
        'errors': total - correct,
        'goal_90_percent': 'ACHIEVED' if accuracy >= 0.90 else 'NOT ACHIEVED',
        'gap_to_90': f"{(0.90 - accuracy)*100:+.2f}%" if accuracy < 0.90 else 'N/A'
    }
    
    summary_path = os.path.join(DATA_DIR, f"premium_summary_{timestamp}.json")
    with open(summary_path, 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(f"[SAVED] Summary: {summary_path}")
    
    return output_path, summary

def main():
    print("="*80)
    print("最終驗證 - Premium數據集")
    print("="*80)
    
    # 1. 載入數據
    print(f"\n[DATA] Loading premium dataset...")
    test_df = pd.read_csv(PREMIUM_CSV)
    print(f"   Samples: {len(test_df)}")
    
    # 2. 載入提示詞
    print(f"\n[PROMPT] Loading best prompt...")
    prompt = load_prompt()
    print(f"   Prompt: Round 4")
    
    # 3. 執行評估
    results, accuracy, correct, total = evaluate_dataset(test_df, prompt)
    
    # 4. 保存結果
    output_path, summary = save_results(results, accuracy, correct, total)
    
    # 5. 總結
    print(f"\n{'='*80}")
    print("最終驗證完成！")
    print(f"{'='*80}\n")
    
    print(f"📊 結果：")
    print(f"   數據集：Premium (1267樣本)")
    print(f"   提示詞：Round 4 (歷史最佳)")
    print(f"   準確率：{accuracy:.2%} ({correct}/{total})")
    print(f"   錯誤數：{total - correct}")
    
    if accuracy >= 0.90:
        print(f"\n🎉 成功達成90%目標！")
        print(f"   最終準確率：{accuracy:.2%}")
    else:
        gap = (0.90 - accuracy) * 100
        print(f"\n   距離90%：{gap:.2f}%")
        print(f"   還需糾正約：{int((0.90 * total) - correct)}個錯誤")
    
    print(f"\n💡 數據清理成效：")
    print(f"   原始數據準確率：71.38%")
    print(f"   最終準確率：{accuracy:.2%}")
    print(f"   總提升：+{((accuracy - 0.7138)*100):.2f}%")

if __name__ == "__main__":
    main()
