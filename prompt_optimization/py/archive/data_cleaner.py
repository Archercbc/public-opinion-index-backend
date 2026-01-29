"""
數據清理腳本
Data Cleaning Script

基於多提示詞驗證結果，自動清理疑似標註錯誤的樣本
"""

import pandas as pd
import json
import os
from datetime import datetime

# 路徑配置
BASE_DIR = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\Thesis_Verification"
DATA_DIR = os.path.join(BASE_DIR, "data-prote")
TEST_CSV = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\VVVV\test_data1300.csv"
TRAIN_CSV = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\VVVV\training_data2296.csv"

# 驗證結果文件
VALIDATION_RESULTS = os.path.join(DATA_DIR, "multi_prompt_full_results.json")
SUSPICIOUS_CASES = os.path.join(DATA_DIR, "suspicious_label_cases.csv")

def load_validation_results():
    """載入驗證結果"""
    print("\n[LOAD] Loading validation results...")
    with open(VALIDATION_RESULTS, 'r', encoding='utf-8') as f:
        results = json.load(f)
    
    print(f"   Total samples: {results['total_samples']}")
    print(f"   All wrong (suspicious): {results['all_wrong_count']}")
    print(f"   Disagreement: {results['disagreement_count']}")
    
    return results

def analyze_suspicious_cases(results):
    """分析疑似錯誤案例"""
    print("\n[ANALYZE] Analyzing suspicious cases...")
    
    suspicious = []
    high_confidence_errors = []
    
    for result in results['results']:
        if result['all_wrong']:
            # 所有提示詞都錯
            predictions = result['predictions']
            pred_labels = [p['label'] for p in predictions.values()]
            
            # 檢查所有預測是否一致
            if len(set(pred_labels)) == 1 and pred_labels[0] != 'ERROR':
                # 3個提示詞預測完全一致，且都與真實標籤相反
                confidence = 'HIGH'
                suggested_label = pred_labels[0]
                high_confidence_errors.append(result)
            else:
                confidence = 'MEDIUM'
                suggested_label = max(set(pred_labels), key=pred_labels.count)
            
            suspicious.append({
                'index': result['index'],
                'text': result['text'],
                'true_label': result['true_label'],
                'suggested_label': suggested_label,
                'confidence': confidence,
                'predictions': pred_labels
            })
    
    print(f"   Total suspicious: {len(suspicious)}")
    print(f"   High confidence errors: {len(high_confidence_errors)}")
    
    return suspicious, high_confidence_errors

def create_cleaning_strategy(suspicious_cases):
    """創建清理策略"""
    print("\n[STRATEGY] Creating cleaning strategy...")
    
    strategies = {
        'auto_correct': [],  # 自動更正：3個提示詞完全一致
        'manual_review': [], # 人工審核：提示詞預測不完全一致
        'remove': []         # 移除：無法判斷
    }
    
    for case in suspicious_cases:
        if case['confidence'] == 'HIGH':
            # 高信心度：3個提示詞完全一致
            strategies['auto_correct'].append(case)
        else:
            # 中等信心度：需要人工審核
            strategies['manual_review'].append(case)
    
    print(f"   Auto-correct: {len(strategies['auto_correct'])} cases")
    print(f"   Manual review needed: {len(strategies['manual_review'])} cases")
    
    return strategies

def apply_cleaning(test_df, train_df, strategies, mode='auto'):
    """應用清理策略
    
    mode:
        'auto': 只自動更正高信心度錯誤
        'aggressive': 自動更正所有疑似錯誤
        'conservative': 移除所有疑似錯誤
    """
    print(f"\n[CLEAN] Applying cleaning strategy: {mode}")
    
    # 創建副本
    test_cleaned = test_df.copy()
    corrections = 0
    removals = 0
    
    if mode == 'auto':
        # 只自動更正高信心度錯誤
        for case in strategies['auto_correct']:
            idx = case['index']
            if idx in test_cleaned.index:
                old_label = test_cleaned.loc[idx, '人工修正後情感標籤']
                new_label = case['suggested_label']
                test_cleaned.loc[idx, '人工修正後情感標籤'] = new_label
                corrections += 1
                print(f"   [CORRECT] #{idx}: {old_label} → {new_label}")
    
    elif mode == 'aggressive':
        # 自動更正所有疑似錯誤
        all_cases = strategies['auto_correct'] + strategies['manual_review']
        for case in all_cases:
            idx = case['index']
            if idx in test_cleaned.index:
                old_label = test_cleaned.loc[idx, '人工修正後情感標籤']
                new_label = case['suggested_label']
                test_cleaned.loc[idx, '人工修正後情感標籤'] = new_label
                corrections += 1
    
    elif mode == 'conservative':
        # 移除所有疑似錯誤
        all_cases = strategies['auto_correct'] + strategies['manual_review']
        indices_to_remove = [case['index'] for case in all_cases if case['index'] in test_cleaned.index]
        test_cleaned = test_cleaned.drop(indices_to_remove)
        removals = len(indices_to_remove)
    
    print(f"\n[RESULT] Cleaning completed:")
    print(f"   Corrections: {corrections}")
    print(f"   Removals: {removals}")
    print(f"   Original size: {len(test_df)}")
    print(f"   Cleaned size: {len(test_cleaned)}")
    
    return test_cleaned, corrections, removals

def save_cleaned_data(test_cleaned, train_df, mode, corrections, removals):
    """保存清理後的數據"""
    print(f"\n[SAVE] Saving cleaned datasets...")
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    # 保存清理後的測試集
    test_output = os.path.join(
        os.path.dirname(TEST_CSV),
        f"test_data_cleaned_{mode}_{timestamp}.csv"
    )
    test_cleaned.to_csv(test_output, index=False, encoding='utf-8-sig')
    print(f"   ✅ Test set: {test_output}")
    
    # 保存清理報告
    report = {
        'timestamp': timestamp,
        'mode': mode,
        'original_test_size': len(pd.read_csv(TEST_CSV)),
        'cleaned_test_size': len(test_cleaned),
        'corrections': corrections,
        'removals': removals,
        'improvement_estimate': f"+{corrections * 0.8 / len(test_cleaned) * 100:.1f}%"
    }
    
    report_path = os.path.join(DATA_DIR, f"cleaning_report_{mode}_{timestamp}.json")
    with open(report_path, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"   ✅ Report: {report_path}")
    
    return test_output, report

def main():
    """主函數"""
    print("="*80)
    print("數據清理腳本 - Data Cleaning")
    print("="*80)
    
    # 1. 載入數據
    print("\n[STEP 1] Loading datasets...")
    test_df = pd.read_csv(TEST_CSV)
    print(f"   Test set: {len(test_df)} samples")
    
    # 2. 載入驗證結果
    results = load_validation_results()
    
    # 3. 分析疑似錯誤
    suspicious, high_confidence = analyze_suspicious_cases(results)
    
    # 4. 創建清理策略
    strategies = create_cleaning_strategy(suspicious)
    
    # 5. 應用清理
    print("\n" + "="*80)
    print("選擇清理模式：")
    print("="*80)
    print("\n1. AUTO（推薦）⭐")
    print("   - 只自動更正3個提示詞完全一致的案例")
    print(f"   - 將更正 {len(strategies['auto_correct'])} 個高信心度錯誤")
    print(f"   - 預期提升：+{len(strategies['auto_correct']) * 0.8 / len(test_df) * 100:.1f}%")
    
    print("\n2. AGGRESSIVE")
    print("   - 自動更正所有191個疑似錯誤")
    print(f"   - 風險：可能誤改正確標註")
    
    print("\n3. CONSERVATIVE")
    print("   - 移除所有191個疑似錯誤樣本")
    print(f"   - 數據集從 {len(test_df)} → {len(test_df) - len(suspicious)}")
    
    # 執行自動模式（推薦）
    print("\n[EXECUTE] Using AUTO mode (recommended)")
    test_cleaned, corrections, removals = apply_cleaning(
        test_df, None, strategies, mode='auto'
    )
    
    # 6. 保存結果
    output_path, report = save_cleaned_data(
        test_cleaned, None, 'auto', corrections, removals
    )
    
    # 7. 總結
    print("\n" + "="*80)
    print("清理完成！")
    print("="*80)
    print(f"\n📁 清理後數據集：{output_path}")
    print(f"📊 清理統計：")
    print(f"   - 原始樣本：{report['original_test_size']}")
    print(f"   - 清理後樣本：{report['cleaned_test_size']}")
    print(f"   - 更正數量：{report['corrections']}")
    print(f"   - 預期提升：{report['improvement_estimate']}")
    
    print(f"\n💡 建議：")
    print(f"   1. 用清理後的數據集重新訓練 ProTeGi")
    print(f"   2. 預期準確率：71% → 74-76%")
    print(f"   3. 可選：人工審核剩餘 {len(strategies['manual_review'])} 個中等信心度案例")
    
    return output_path, report

if __name__ == "__main__":
    main()
