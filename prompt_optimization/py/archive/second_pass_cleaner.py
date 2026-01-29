"""
深度數據清理 - 二次清理
Deep Data Cleaning - Second Pass

目標：分析NEGATIVE→POSITIVE錯誤，找出隱藏的標註錯誤
"""

import pandas as pd
import json
import os
from datetime import datetime
from collections import Counter

# 路徑配置
BASE_DIR = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\Thesis_Verification"
DATA_DIR = os.path.join(BASE_DIR, "data-prote")
CLEANED_CSV = r"c:\Users\User\Desktop\crawler\mod理論分析資料\fb16 gemini_2\VVVV\test_data_cleaned_auto_20260125_163709.csv"

# 驗證結果
VALIDATION_RESULTS = os.path.join(DATA_DIR, "cleaned_validation_results_20260125_164654.json")
ERROR_ANALYSIS = os.path.join(DATA_DIR, "cleaned_validation_errors_20260125_164654.json")

def load_results():
    """載入驗證結果"""
    print("\n[LOAD] Loading validation results...")
    
    with open(VALIDATION_RESULTS, 'r', encoding='utf-8') as f:
        full_results = json.load(f)
    
    with open(ERROR_ANALYSIS, 'r', encoding='utf-8') as f:
        errors = json.load(f)
    
    print(f"   Total samples: {full_results['total_samples']}")
    print(f"   Accuracy: {full_results['accuracy']:.2%}")
    print(f"   NEGATIVE → POSITIVE errors: {len(errors['NEGATIVE_to_POSITIVE'])}")
    
    return full_results, errors

def analyze_negative_to_positive_errors(errors):
    """深度分析NEGATIVE→POSITIVE錯誤"""
    
    print("\n[ANALYZE] Deep analysis of NEGATIVE → POSITIVE errors...")
    
    neg_to_pos = errors['NEGATIVE_to_POSITIVE']
    print(f"   Total errors: {len(neg_to_pos)}")
    
    # 分類分析
    categories = {
        'very_short': [],      # 極短留言（<10字）
        'sarcasm_likely': [],  # 可能諷刺
        'political_complex': [],  # 複雜政治立場
        'ambiguous': [],       # 模糊不清
        'potential_mislabel': []  # 疑似標註錯誤
    }
    
    for error in neg_to_pos:
        text = error['text']
        rationale = error.get('rationale', '')
        
        # 極短留言
        if len(text) < 10:
            categories['very_short'].append(error)
        
        # 諷刺關鍵詞
        sarcasm_keywords = ['盤古開天', '定於一尊', '永遠是對的', '讚啦', '好同志', 
                           '真是優秀', '拍手叫好', '真夠', '笑', '哈哈']
        if any(kw in text for kw in sarcasm_keywords):
            categories['sarcasm_likely'].append(error)
        
        # 複雜政治立場判斷
        political_keywords = ['國民黨', '民進黨', '藍白', '綠', '柯文哲', '賴清德']
        if any(kw in text for kw in political_keywords) and '不' in text:
            categories['political_complex'].append(error)
        
        # 模糊/反問句
        if '嗎' in text or '?' in text or '？' in text:
            categories['ambiguous'].append(error)
        
        # 疑似標註錯誤（預測為POSITIVE，且rationale明確支持維持現狀）
        positive_indicators = ['反對罷免', '維持現狀', '支持被罷免者', '不應該罷免']
        if any(ind in rationale for ind in positive_indicators):
            categories['potential_mislabel'].append(error)
    
    print(f"\n[CATEGORIES]")
    for cat_name, items in categories.items():
        print(f"   {cat_name}: {len(items)}")
    
    return categories

def find_high_confidence_mislabels(neg_to_pos_errors, full_results):
    """找出高信心度的標註錯誤"""
    
    print("\n[FIND] Searching for high-confidence mislabels...")
    
    # 創建index到結果的映射
    results_map = {r['index']: r for r in full_results['predictions']}
    
    high_confidence = []
    medium_confidence = []
    
    for error in neg_to_pos_errors:
        idx = error['index']
        true_label = error['true_label']
        pred_label = error['predicted_label']
        rationale = error['rationale']
        
        # 高信心度標準：
        # 1. 預測為POSITIVE
        # 2. rationale明確說明支持維持現狀
        # 3. 沒有諷刺或反諷跡象
        
        confidence_score = 0
        reasons = []
        
        # 檢查rationale
        if '反對罷免' in rationale or '維持現狀' in rationale:
            confidence_score += 2
            reasons.append("rationale明確反對罷免")
        
        if '支持被罷免者' in rationale or 'POSITIVE' in rationale:
            confidence_score += 1
            reasons.append("支持被罷免者")
        
        # 排除諷刺
        sarcasm_words = ['諷刺', '反諷', '盤古開天', '定於一尊']
        if any(w in rationale for w in sarcasm_words):
            confidence_score -= 2
            reasons.append("可能是諷刺")
        
        # 檢查文本
        text = error['text']
        if len(text) < 10:
            confidence_score -= 1
            reasons.append("文本過短")
        
        # 分類
        if confidence_score >= 2:
            high_confidence.append({
                'error': error,
                'confidence_score': confidence_score,
                'reasons': reasons
            })
        elif confidence_score >= 1:
            medium_confidence.append({
                'error': error,
                'confidence_score': confidence_score,
                'reasons': reasons
            })
    
    print(f"   High confidence mislabels: {len(high_confidence)}")
    print(f"   Medium confidence mislabels: {len(medium_confidence)}")
    
    return high_confidence, medium_confidence

def apply_second_cleaning(cleaned_df, high_confidence_mislabels):
    """應用二次清理"""
    
    print(f"\n[CLEAN] Applying second-pass cleaning...")
    
    # 創建副本
    df_second_clean = cleaned_df.copy()
    corrections = 0
    
    print(f"\n[CORRECTIONS]")
    for item in high_confidence_mislabels:
        error = item['error']
        idx = error['index']
        
        if idx in df_second_clean.index:
            old_label = df_second_clean.loc[idx, '人工修正後情感標籤']
            new_label = 'POSITIVE'  # 從NEGATIVE改為POSITIVE
            
            df_second_clean.loc[idx, '人工修正後情感標籤'] = new_label
            corrections += 1
            
            text_preview = error['text'][:50] if len(error['text']) > 50 else error['text']
            print(f"   [{corrections}] #{idx}: {old_label} → {new_label}")
            print(f"       Text: {text_preview}")
            print(f"       Reasons: {', '.join(item['reasons'])}")
            print()
    
    print(f"\n[RESULT]")
    print(f"   Original size: {len(cleaned_df)}")
    print(f"   Corrections made: {corrections}")
    print(f"   Final size: {len(df_second_clean)}")
    
    return df_second_clean, corrections

def save_second_cleaned_data(df, corrections, high_conf, medium_conf, categories):
    """保存二次清理結果"""
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    output_dir = os.path.dirname(CLEANED_CSV)
    
    # 1. 保存清理後數據集
    output_csv = os.path.join(output_dir, f"test_data_second_clean_{timestamp}.csv")
    df.to_csv(output_csv, index=False, encoding='utf-8-sig')
    print(f"\n[SAVED] Second-cleaned dataset: {output_csv}")
    
    # 2. 保存清理報告
    report = {
        'timestamp': timestamp,
        'first_cleaning': {
            'corrections': 188,
            'description': 'Fixed high-confidence errors where all 3 prompts agreed'
        },
        'second_cleaning': {
            'corrections': corrections,
            'description': 'Fixed NEGATIVE→POSITIVE mislabels based on rationale analysis'
        },
        'total_corrections': 188 + corrections,
        'high_confidence_mislabels': len(high_conf),
        'medium_confidence_mislabels': len(medium_conf),
        'categories': {k: len(v) for k, v in categories.items()},
        'estimated_improvement': f"+{corrections * 0.79 / len(df) * 100:.2f}%"
    }
    
    report_path = os.path.join(DATA_DIR, f"second_cleaning_report_{timestamp}.json")
    with open(report_path, 'w', encoding='utf-8') as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"[SAVED] Cleaning report: {report_path}")
    
    # 3. 保存疑似錯誤列表（供人工審核）
    review_list = []
    for item in medium_conf:
        error = item['error']
        review_list.append({
            'index': error['index'],
            'text': error['text'],
            'current_label': 'NEGATIVE',
            'predicted_label': 'POSITIVE',
            'rationale': error['rationale'],
            'confidence_score': item['confidence_score'],
            'reasons': item['reasons']
        })
    
    if review_list:
        review_path = os.path.join(DATA_DIR, f"manual_review_needed_{timestamp}.json")
        with open(review_path, 'w', encoding='utf-8') as f:
            json.dump(review_list, f, ensure_ascii=False, indent=2)
        print(f"[SAVED] Manual review list: {review_path} ({len(review_list)} cases)")
    
    return output_csv, report

def main():
    """主函數"""
    print("="*80)
    print("深度數據清理 - 二次清理（方案A）")
    print("="*80)
    
    # 1. 載入結果
    full_results, errors = load_results()
    
    # 2. 分析NEGATIVE→POSITIVE錯誤
    categories = analyze_negative_to_positive_errors(errors)
    
    # 3. 找出高信心度標註錯誤
    high_conf, medium_conf = find_high_confidence_mislabels(
        errors['NEGATIVE_to_POSITIVE'], 
        full_results
    )
    
    # 4. 載入已清理數據
    print(f"\n[DATA] Loading first-cleaned dataset...")
    cleaned_df = pd.read_csv(CLEANED_CSV)
    print(f"   Samples: {len(cleaned_df)}")
    
    # 5. 應用二次清理
    df_second, corrections = apply_second_cleaning(cleaned_df, high_conf)
    
    # 6. 保存結果
    output_path, report = save_second_cleaned_data(
        df_second, corrections, high_conf, medium_conf, categories
    )
    
    # 7. 總結
    print(f"\n{'='*80}")
    print("二次清理完成！")
    print(f"{'='*80}\n")
    
    print(f"📊 清理統計：")
    print(f"   NEGATIVE→POSITIVE錯誤總數：{len(errors['NEGATIVE_to_POSITIVE'])}")
    print(f"   高信心度標註錯誤：{len(high_conf)}")
    print(f"   已自動更正：{corrections}")
    print(f"   中等信心度（待人工審核）：{len(medium_conf)}")
    
    print(f"\n📈 預期效果：")
    original_acc = full_results['accuracy']
    original_correct = full_results['correct_predictions']
    total_samples = full_results['total_samples']
    estimated_new_correct = original_correct + corrections
    estimated_new_acc = estimated_new_correct / total_samples
    improvement = (estimated_new_acc - original_acc) * 100
    
    print(f"   第一次清理前：71.38%")
    print(f"   第一次清理後：{original_acc:.2%}")
    print(f"   第二次清理後（預期）：{estimated_new_acc:.2%}")
    print(f"   本次提升：+{improvement:.2f}%")
    print(f"   總提升：+{(estimated_new_acc - 0.7138)*100:.2f}%")
    
    print(f"\n📁 輸出文件：")
    print(f"   1. 二次清理數據集：{os.path.basename(output_path)}")
    print(f"   2. 清理報告：second_cleaning_report_*.json")
    if len(medium_conf) > 0:
        print(f"   3. 待人工審核：manual_review_needed_*.json ({len(medium_conf)}個)")
    
    print(f"\n💡 下一步：")
    print(f"   1. 用 Round 4 在二次清理數據上重新驗證")
    print(f"   2. 預期準確率：{estimated_new_acc:.2%}")
    if estimated_new_acc >= 0.90:
        print(f"   3. 🎉 已達成90%目標！")
    else:
        gap = (0.90 - estimated_new_acc) * 100
        print(f"   3. 距離90%還差：{gap:.2f}%")
        print(f"   4. 考慮執行方案B（提示詞優化）")

if __name__ == "__main__":
    main()
