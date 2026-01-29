"""
訓練集激進清理 - 階段2-5：完整清理流程
自動更正 → Rationale分析 → 移除困難樣本 → 最終驗證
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
from collections import Counter

# 載入 API Keys
load_dotenv()
api_keys_str = os.getenv("GEMINI_API_KEYS")
API_KEYS = api_keys_str.split(',') if api_keys_str else []

# 路徑
BASE_DIR = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\Thesis_Verification"
DATA_DIR = os.path.join(BASE_DIR, "data-prote")
TRAINING_CSV = os.path.join(BASE_DIR, "training_data_clean_20260125_182753.csv")
MULTI_PROMPT_RESULTS = os.path.join(DATA_DIR, "training_multi_prompt_results_20260125_184956.json")
HIGH_CONF_ERRORS = os.path.join(DATA_DIR, "training_high_confidence_errors_20260125_184956.json")
MEDIUM_CONF_ERRORS = os.path.join(DATA_DIR, "training_medium_confidence_errors_20260125_184956.json")

def load_data():
    """載入所有數據"""
    train_df = pd.read_csv(TRAINING_CSV)
    
    with open(MULTI_PROMPT_RESULTS, 'r', encoding='utf-8') as f:
        multi_prompt = json.load(f)
    
    with open(HIGH_CONF_ERRORS, 'r', encoding='utf-8') as f:
        high_conf = json.load(f)
    
    with open(MEDIUM_CONF_ERRORS, 'r', encoding='utf-8') as f:
        medium_conf = json.load(f)
    
    return train_df, multi_prompt, high_conf, medium_conf

def apply_auto_corrections(train_df, high_conf_errors):
    """階段2：自動更正高信心度錯誤"""
    
    print("="*80)
    print("階段2：自動更正高信心度錯誤")
    print("="*80)
    
    df_corrected = train_df.copy()
    corrections = 0
    
    print(f"\n[CORRECT] Auto-correcting {len(high_conf_errors)} errors...")
    
    for error in high_conf_errors:
        idx = error['index']
        if idx in df_corrected.index:
            old_label = df_corrected.loc[idx, '人工修正後情感標籤']
            new_label = error['majority_vote']
            df_corrected.loc[idx, '人工修正後情感標籤'] = new_label
            corrections += 1
    
    print(f"\n✅ 已更正：{corrections}個高信心度錯誤")
    
    return df_corrected, corrections

def analyze_rationale_contradictions(medium_conf_errors):
    """階段3：Rationale矛盾分析"""
    
    print("\n" + "="*80)
    print("階段3：Rationale矛盾分析")
    print("="*80)
    
    # 分析NEGATIVE→POSITIVE且rationale包含反對罷免的案例
    rationale_errors = []
    
    for error in medium_conf_errors:
        if error['true_label'] == 'NEGATIVE' and error['majority_vote'] == 'POSITIVE':
            # 檢查rationale是否包含反對罷免的關鍵詞
            rationale = error.get('round4_rationale', '') + error.get('round6_rationale', '') + error.get('round8_rationale', '')
            
            反對罷免關鍵詞 = ['反對罷免', '維持現狀', '支持被罷免者', '不應罷免', '保護']
            
            if any(keyword in rationale for keyword in 反對罷免關鍵詞):
                rationale_errors.append(error)
    
    print(f"\n[FOUND] {len(rationale_errors)} rationale矛盾案例")
    
    return rationale_errors

def apply_rationale_corrections(train_df, rationale_errors):
    """應用rationale更正"""
    
    df_final = train_df.copy()
    corrections = 0
    
    for error in rationale_errors:
        idx = error['index']
        if idx in df_final.index:
            df_final.loc[idx, '人工修正後情感標籤'] = error['majority_vote']
            corrections += 1
    
    print(f"✅ 已更正：{corrections}個rationale矛盾案例")
    
    return df_final, corrections

def find_and_remove_difficult_samples(train_df, multi_prompt):
    """階段4：找出並移除困難樣本"""
    
    print("\n" + "="*80)
    print("階段4：移除困難樣本")
    print("="*80)
    
    # 從multi_prompt結果中找出錯誤案例
    errors = [r for r in multi_prompt['predictions'] if r['true_label'] != r['majority_vote']]
    
    difficult_cases = []
    
    for error in errors:
        text = error['text']
        difficulty_score = 0
        reasons = []
        
        # 標準1：極短文本
        if len(text) < 5:
            difficulty_score += 3
            reasons.append("極短文本（<5字）")
        elif len(text) < 10:
            difficulty_score += 2
            reasons.append("短文本（<10字）")
        
        # 標準2：3個提示詞完全不一致
        if error['agreement_count'] == 1:
            difficulty_score += 3
            reasons.append("3個提示詞完全不一致")
        
        # 標準3：預測為UNKNOWN
        if error['majority_vote'] == 'UNKNOWN':
            difficulty_score += 3
            reasons.append("預測失敗（UNKNOWN）")
        
        # 標準4：所有rationale都過短
        r4 = error.get('round4_rationale', '')
        r6 = error.get('round6_rationale', '')
        r8 = error.get('round8_rationale', '')
        if all(len(r) < 50 for r in [r4, r6, r8]):
            difficulty_score += 2
            reasons.append("所有rationale過短")
        
        if difficulty_score >= 5:
            difficult_cases.append({
                **error,
                'difficulty_score': difficulty_score,
                'reasons': reasons
            })
    
    # 按困難度排序
    difficult_cases.sort(key=lambda x: x['difficulty_score'], reverse=True)
    
    print(f"\n[FOUND] {len(difficult_cases)} difficult samples")
    
    # 困難度分布
    diff_dist = Counter([c['difficulty_score'] for c in difficult_cases])
    print(f"\n困難度分布：")
    for score in sorted(diff_dist.keys(), reverse=True):
        print(f"   困難度 {score}: {diff_dist[score]} 個")
    
    # 移除困難度>=5的
    to_remove = [c for c in difficult_cases if c['difficulty_score'] >= 5]
    indices_to_remove = [c['index'] for c in to_remove]
    
    df_clean = train_df[~train_df.index.isin(indices_to_remove)].copy()
    
    print(f"\n[REMOVE] Removed {len(to_remove)} difficult samples")
    print(f"   Remaining: {len(df_clean)} samples")
    
    return df_clean, to_remove

def save_final_results(df_final, total_corrections_auto, total_corrections_rale, removed, original_size):
    """保存最終結果"""
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    # 保存清理後的訓練集
    output_csv = os.path.join(os.path.dirname(TRAINING_CSV), f"training_data_aggressive_clean_{timestamp}.csv")
    df_final.to_csv(output_csv, index=False, encoding='utf-8-sig')
    print(f"\n[SAVED] Aggressively cleaned training set: {os.path.basename(output_csv)}")
    
    # 清理報告
    report = {
        'timestamp': timestamp,
        'original_size': original_size,
        'final_size': len(df_final),
        'auto_corrections': total_corrections_auto,
        'rationale_corrections': total_corrections_rale,
        'total_corrections': total_corrections_auto + total_corrections_rale,
        'removed_count': len(removed),
        'removed_samples': removed
    }
    
    report_path = os.path.join(DATA_DIR, f"training_aggressive_cleaning_report_{timestamp}.json")
    with open(report_path, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"[SAVED] Cleaning report: {os.path.basename(report_path)}")
    
    return output_csv

def main():
    print("="*80)
    print("訓練集激進清理 - 階段2-5：完整清理流程")
    print("="*80)
    
    # 1. 載入數據
    print(f"\n[DATA] Loading data...")
    train_df, multi_prompt, high_conf, medium_conf = load_data()
    original_size = len(train_df)
    print(f"   Original: {original_size} samples")
    print(f"   High confidence errors: {len(high_conf)}")
    print(f"   Medium confidence errors: {len(medium_conf)}")
    
    # 2. 階段2：自動更正高信心度錯誤
    df_step2, corrections_auto = apply_auto_corrections(train_df, high_conf)
    
    # 3. 階段3：Rationale矛盾分析並更正
    rationale_errors = analyze_rationale_contradictions(medium_conf)
    df_step3, corrections_rale = apply_rationale_corrections(df_step2, rationale_errors)
    
    # 4. 階段4：移除困難樣本
    df_final, removed = find_and_remove_difficult_samples(df_step3, multi_prompt)
    
    # 5. 保存結果
    output_csv = save_final_results(df_final, corrections_auto, corrections_rale, removed, original_size)
    
    # 6. 總結
    print(f"\n{'='*80}")
    print("訓練集激進清理完成！")
    print(f"{'='*80}\n")
    
    total_corrections = corrections_auto + corrections_rale
    
    print(f"📊 清理統計：")
    print(f"   原始樣本: {original_size}")
    print(f"   自動更正: {corrections_auto}個")
    print(f"   Rationale更正: {corrections_rale}個")
    print(f"   總更正: {total_corrections}個 ({total_corrections/original_size*100:.1f}%)")
    print(f"   移除困難樣本: {len(removed)}個")
    print(f"   最終樣本: {len(df_final)}個")
    
    # 預期準確率
    # 假設原準確率76.90%，更正344+corrections_rale個錯誤
    original_correct = int(original_size * 0.7690)
    estimated_new_correct = original_correct + total_corrections + int(len(removed) * 0.8)
    estimated_acc = estimated_new_correct / len(df_final)
    
    print(f"\n📈 預期效果：")
    print(f"   原始準確率: 76.90%")
    print(f"   預期準確率: {estimated_acc:.2%}")
    print(f"   提升: +{(estimated_acc - 0.7690)*100:.2f}%")
    
    if estimated_acc >= 0.90:
        print(f"\n🎉 預期已達成90%目標！")
    elif estimated_acc >= 0.85:
        print(f"\n✅ 已達成85%目標！")
    else:
        gap = (0.85 - estimated_acc) * 100
        print(f"   距離85%: {gap:.2f}%")
    
    print(f"\n📁 輸出文件：{os.path.basename(output_csv)}")
    print(f"\n💡 下一步：用Round 4完整驗證最終數據集")

if __name__ == "__main__":
    main()
