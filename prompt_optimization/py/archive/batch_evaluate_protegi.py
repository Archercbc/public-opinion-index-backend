"""
批量評估所有ProTeGi提示詞在新清理數據集上的表現
使用清理後的訓練集和測試集進行評估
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
import glob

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
TRAINING_CSV = os.path.join(BASE_DIR, "training_data_aggressive_clean_20260125_185136.csv")
TEST_CSV = os.path.join(BASE_DIR, "test_data_premium_20260125_172015.csv")

def find_all_prompts():
    """找出所有ProTeGi生成的提示詞"""
    prompt_files = glob.glob(os.path.join(DATA_DIR, "protegi_round_*.txt"))
    
    prompts = []
    for filepath in prompt_files:
        filename = os.path.basename(filepath)
        # 提取round和accuracy
        parts = filename.replace('.txt', '').split('_')
        try:
            round_num = int(parts[2])
            acc_str = parts[4]
            acc = float(acc_str)
            
            prompts.append({
                'filepath': filepath,
                'filename': filename,
                'round': round_num,
                'original_acc': acc
            })
        except:
            continue
    
    # 按round排序
    prompts.sort(key=lambda x: x['round'])
    
    return prompts

def load_prompt(filepath):
    """載入提示詞"""
    with open(filepath, 'r', encoding='utf-8') as f:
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
                
                if label.upper() in ['POSITIVE', 'POS', '正面', '反對罷免']:
                    return 'POSITIVE'
                elif label.upper() in ['NEGATIVE', 'NEG', '負面', '支持罷免']:
                    return 'NEGATIVE'
            
            if 'POSITIVE' in result_text.upper():
                return 'POSITIVE'
            elif 'NEGATIVE' in result_text.upper():
                return 'NEGATIVE'
            
            return 'UNKNOWN'
            
        except Exception as e:
            if attempt < max_retries - 1:
                wait_time = 2 ** attempt
                time.sleep(wait_time)
            else:
                return 'UNKNOWN'
    
    return 'UNKNOWN'

def evaluate_prompt_on_dataset(prompt, dataset, dataset_name, sample_size=100):
    """評估提示詞在數據集上的表現（隨機抽樣）"""
    
    # 隨機抽樣
    if len(dataset) > sample_size:
        dataset_sample = dataset.sample(n=sample_size, random_state=42)
    else:
        dataset_sample = dataset
    
    def process_row(row_data):
        idx, row = row_data
        true_label = row['人工修正後情感標籤'].strip().upper()
        
        if true_label in ['POSITIVE', 'POS', '正面']:
            true_label = 'POSITIVE'
        elif true_label in ['NEGATIVE', 'NEG', '負面']:
            true_label = 'NEGATIVE'
        else:
            return None
        
        pred_label = predict_single(prompt, row)
        is_correct = (pred_label == true_label)
        
        return {'correct': is_correct}
    
    correct = 0
    total = 0
    
    with ThreadPoolExecutor(max_workers=min(8, len(API_KEYS) * 2)) as executor:
        futures = [
            executor.submit(process_row, (idx, row))
            for idx, row in dataset_sample.iterrows()
        ]
        
        for future in tqdm(as_completed(futures), total=len(futures), desc=f"   {dataset_name}", leave=False):
            result = future.result()
            if result:
                if result['correct']:
                    correct += 1
                total += 1
    
    accuracy = correct / total if total > 0 else 0
    return accuracy, correct, total

def main():
    print("="*80)
    print("批量評估ProTeGi提示詞在新清理數據集上的表現")
    print("="*80)
    
    # 1. 載入數據集
    print(f"\n[DATA] Loading datasets...")
    train_df = pd.read_csv(TRAINING_CSV)
    test_df = pd.read_csv(TEST_CSV)
    print(f"   訓練集: {len(train_df)} 樣本 (清理後)")
    print(f"   測試集: {len(test_df)} 樣本 (清理後)")
    
    # 2. 找出所有提示詞
    print(f"\n[PROMPTS] Finding all ProTeGi prompts...")
    prompts = find_all_prompts()
    print(f"   Found {len(prompts)} prompts")
    
    # 3. 批量評估
    results = []
    
    print(f"\n[EVAL] Evaluating all prompts...")
    print("="*80)
    
    for i, prompt_info in enumerate(prompts, 1):
        print(f"\n[{i}/{len(prompts)}] {prompt_info['filename']}")
        print(f"   原始準確率: {prompt_info['original_acc']:.2%}")
        
        # 載入提示詞
        prompt = load_prompt(prompt_info['filepath'])
        
        # 在訓練集上評估
        train_acc, train_correct, train_total = evaluate_prompt_on_dataset(
            prompt, train_df, "訓練集"
        )
        
        # 在測試集上評估
        test_acc, test_correct, test_total = evaluate_prompt_on_dataset(
            prompt, test_df, "測試集"
        )
        
        print(f"\n   新準確率:")
        print(f"      訓練集: {train_acc:.2%} ({train_correct}/{train_total})")
        print(f"      測試集: {test_acc:.2%} ({test_correct}/{test_total})")
        print(f"   提升:")
        print(f"      訓練集: {(train_acc - prompt_info['original_acc'])*100:+.2f}%")
        
        results.append({
            'filename': prompt_info['filename'],
            'round': prompt_info['round'],
            'original_acc': prompt_info['original_acc'],
            'new_train_acc': train_acc,
            'new_test_acc': test_acc,
            'train_improvement': train_acc - prompt_info['original_acc'],
            'train_correct': train_correct,
            'train_total': train_total,
            'test_correct': test_correct,
            'test_total': test_total
        })
    
    # 4. 總結
    print(f"\n{'='*80}")
    print("評估完成！")
    print(f"{'='*80}\n")
    
    # 按測試集準確率排序
    results_sorted = sorted(results, key=lambda x: x['new_test_acc'], reverse=True)
    
    print(f"📊 完整結果（按測試集準確率排序）：\n")
    print(f"{'Round':<8} {'原始訓練集':<12} {'新訓練集':<12} {'新測試集':<12} {'文件名':<50}")
    print("-"*90)
    
    for r in results_sorted:
        print(f"{r['round']:<8} {r['original_acc']:<12.2%} {r['new_train_acc']:<12.2%} {r['new_test_acc']:<12.2%} {r['filename']:<50}")
    
    # 找出最佳
    best_test = max(results, key=lambda x: x['new_test_acc'])
    best_train = max(results, key=lambda x: x['new_train_acc'])
    
    print(f"\n🏆 最佳表現：")
    print(f"\n   測試集最佳:")
    print(f"      文件: {best_test['filename']}")
    print(f"      準確率: {best_test['new_test_acc']:.2%} ({best_test['test_correct']}/{best_test['test_total']})")
    
    print(f"\n   訓練集最佳:")
    print(f"      文件: {best_train['filename']}")
    print(f"      準確率: {best_train['new_train_acc']:.2%} ({best_train['train_correct']}/{best_train['train_total']})")
    
    # 保存結果
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_path = os.path.join(DATA_DIR, f"protegi_batch_evaluation_{timestamp}.json")
    
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump({
            'timestamp': timestamp,
            'training_dataset': TRAINING_CSV,
            'test_dataset': TEST_CSV,
            'total_prompts_evaluated': len(results),
            'results': results,
            'best_test': best_test,
            'best_train': best_train
        }, f, ensure_ascii=False, indent=2)
    
    print(f"\n[SAVED] Results: {os.path.basename(output_path)}")
    
    return results

if __name__ == "__main__":
    main()
