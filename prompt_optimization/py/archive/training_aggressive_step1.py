"""
訓練集激進清理 - 階段1：多提示詞驗證
使用Round 4, 6, 8 三個提示詞驗證訓練集
找出高信心度標註錯誤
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
TRAINING_CSV = os.path.join(BASE_DIR, "training_data_clean_20260125_182753.csv")  # 使用清理後的

# 使用HIS_BEST80中的3個不同提示詞
PROMPTS = {
    'Round4': os.path.join(DATA_DIR, "HIS_BEST80", "protegi_round_4_acc_0.8000.txt"),  # 最佳
    'Round6': os.path.join(DATA_DIR, "HIS_BEST80", "protegi_round_6_acc_0.7250.txt"),  # 中等
    'Round8': os.path.join(DATA_DIR, "HIS_BEST80", "protegi_round_8_acc_0.7875.txt"),  # 次佳
}

def load_prompts():
    """載入3個提示詞"""
    prompts = {}
    for name, path in PROMPTS.items():
        with open(path, 'r', encoding='utf-8') as f:
            prompts[name] = f.read().strip()
    return prompts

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

def validate_with_multiple_prompts(train_df, prompts):
    """用多個提示詞驗證"""
    
    print(f"\n[VALIDATION] Starting multi-prompt validation...")
    print(f"[DATA] Training set: {len(train_df)} samples")
    print(f"[PROMPTS] Using 3 prompts: Round4, Round6, Round8")
    print(f"[PARALLEL] Using {len(API_KEYS)} API keys")
    print("="*80)
    
    def process_single_sample(idx_row_data):
        idx, row = idx_row_data
        true_label = row['人工修正後情感標籤'].strip().upper()
        
        if true_label in ['POSITIVE', 'POS', '正面']:
            true_label = 'POSITIVE'
        elif true_label in ['NEGATIVE', 'NEG', '負面']:
            true_label = 'NEGATIVE'
        else:
            return None
        
        # 用3個提示詞預測
        results = {}
        for prompt_name, prompt in prompts.items():
            pred_label, rationale = predict_single(prompt, row)
            results[prompt_name] = {
                'label': pred_label,
                'rationale': rationale
            }
        
        # 判斷是否一致
        labels = [results[p]['label'] for p in prompts.keys()]
        all_agree = len(set(labels)) == 1
        majority_vote = max(set(labels), key=labels.count)
        agreement_count = max([labels.count(l) for l in set(labels)])
        
        return {
            'index': int(idx),
            'text': row['留言內容'],
            'context': row.get('上下文', ''),
            'true_label': true_label,
            'round4_pred': results['Round4']['label'],
            'round4_rationale': results['Round4']['rationale'],
            'round6_pred': results['Round6']['label'],
            'round6_rationale': results['Round6']['rationale'],
            'round8_pred': results['Round8']['label'],
            'round8_rationale': results['Round8']['rationale'],
            'all_prompts_agree': all_agree,
            'majority_vote': majority_vote,
            'agreement_count': agreement_count
        }
    
    results = []
    
    with ThreadPoolExecutor(max_workers=min(10, len(API_KEYS) * 2)) as executor:
        futures = [
            executor.submit(process_single_sample, (idx, row))
            for idx, row in train_df.iterrows()
        ]
        
        for future in tqdm(as_completed(futures), total=len(futures), desc="Validating"):
            result = future.result()
            if result:
                results.append(result)
    
    return results

def analyze_results(results):
    """分析結果"""
    
    total = len(results)
    
    # 統計一致性
    all_agree = [r for r in results if r['all_prompts_agree']]
    two_agree = [r for r in results if r['agreement_count'] == 2]
    all_disagree = [r for r in results if r['agreement_count'] == 1]
    
    print(f"\n{'='*80}")
    print("多提示詞驗證結果")
    print(f"{'='*80}\n")
    
    print(f"📊 一致性統計：")
    print(f"   總樣本數：{total}")
    print(f"   3個全部一致：{len(all_agree)} ({len(all_agree)/total*100:.1f}%)")
    print(f"   2個一致：{len(two_agree)} ({len(two_agree)/total*100:.1f}%)")
    print(f"   完全不一致：{len(all_disagree)} ({len(all_disagree)/total*100:.1f}%)")
    
    # 找出高信心度錯誤（3個提示詞一致 AND 與真實標籤相反）
    high_confidence_errors = [
        r for r in all_agree 
        if r['majority_vote'] != r['true_label'] and r['majority_vote'] != 'UNKNOWN'
    ]
    
    print(f"\n🎯 高信心度標註錯誤（自動更正）：")
    print(f"   數量：{len(high_confidence_errors)}")
    print(f"   占比：{len(high_confidence_errors)/total*100:.2f}%")
    
    # 錯誤類型分布
    error_types = {}
    for r in high_confidence_errors:
        error_type = f"{r['true_label']} → {r['majority_vote']}"
        error_types[error_type] = error_types.get(error_type, 0) + 1
    
    print(f"\n   錯誤類型分布：")
    for error_type, count in error_types.items():
        print(f"      {error_type}: {count}個")
    
    # 中等信心度錯誤（2個一致）
    medium_confidence_errors = [
        r for r in two_agree
        if r['majority_vote'] != r['true_label'] and r['majority_vote'] != 'UNKNOWN'
    ]
    
    print(f"\n⚠️  中等信心度標註錯誤（需進一步分析）：")
    print(f"   數量：{len(medium_confidence_errors)}")
    
    return {
        'all_agree': all_agree,
        'two_agree': two_agree,
        'all_disagree': all_disagree,
        'high_confidence_errors': high_confidence_errors,
        'medium_confidence_errors': medium_confidence_errors,
        'error_types': error_types
    }

def save_results(results, analysis):
    """保存結果"""
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    # 完整結果
    full_results = {
        'timestamp': timestamp,
        'dataset': 'Training Set (Cleaned)',
        'dataset_path': TRAINING_CSV,
        'total_samples': len(results),
        'prompts_used': ['Round4', 'Round6', 'Round8'],
        'agreement_stats': {
            'all_agree': len(analysis['all_agree']),
            'two_agree': len(analysis['two_agree']),
            'all_disagree': len(analysis['all_disagree'])
        },
        'high_confidence_errors': len(analysis['high_confidence_errors']),
        'medium_confidence_errors': len(analysis['medium_confidence_errors']),
        'error_types': analysis['error_types'],
        'predictions': results
    }
    
    output_path = os.path.join(DATA_DIR, f"training_multi_prompt_results_{timestamp}.json")
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(full_results, f, ensure_ascii=False, indent=2)
    print(f"\n[SAVED] Complete results: {os.path.basename(output_path)}")
    
    # 高信心度錯誤案例
    errors_path = os.path.join(DATA_DIR, f"training_high_confidence_errors_{timestamp}.json")
    with open(errors_path, 'w', encoding='utf-8') as f:
        json.dump(analysis['high_confidence_errors'], f, ensure_ascii=False, indent=2)
    print(f"[SAVED] High confidence errors: {os.path.basename(errors_path)}")
    
    # 中等信心度錯誤案例
    medium_path = os.path.join(DATA_DIR, f"training_medium_confidence_errors_{timestamp}.json")
    with open(medium_path, 'w', encoding='utf-8') as f:
        json.dump(analysis['medium_confidence_errors'], f, ensure_ascii=False, indent=2)
    print(f"[SAVED] Medium confidence errors: {os.path.basename(medium_path)}")
    
    return output_path

def main():
    print("="*80)
    print("訓練集激進清理 - 階段1：多提示詞驗證")
    print("="*80)
    
    # 1. 載入數據
    print(f"\n[DATA] Loading cleaned training set...")
    train_df = pd.read_csv(TRAINING_CSV)
    print(f"   Samples: {len(train_df)}")
    
    # 2. 載入提示詞
    print(f"\n[PROMPTS] Loading prompts...")
    prompts = load_prompts()
    for name in prompts.keys():
        print(f"   {name}: Loaded")
    
    # 3. 執行驗證
    results = validate_with_multiple_prompts(train_df, prompts)
    
    # 4. 分析結果
    analysis = analyze_results(results)
    
    # 5. 保存結果
    output_path = save_results(results, analysis)
    
    print(f"\n{'='*80}")
    print("階段1完成！")
    print(f"{'='*80}\n")
    
    print(f"💡 下一步：")
    print(f"   1. 自動更正 {len(analysis['high_confidence_errors'])} 個高信心度錯誤")
    print(f"   2. 分析 {len(analysis['medium_confidence_errors'])} 個中等信心度案例")
    print(f"   3. Rationale矛盾分析")
    print(f"   4. 移除困難樣本")
    print(f"   5. 最終驗證")

if __name__ == "__main__":
    main()
