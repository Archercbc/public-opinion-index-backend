"""
錯誤類型分析腳本

目的：分析 no_rag 配置下的錯誤，分類為：
- 類型 A：AI 看不懂專有名詞（例如：466、捷克案）
- 類型 B：AI 對語氣判斷錯誤（例如：把「恨鐵不成鋼」當作「徹底否定」）
- 類型 C：AI 受到標題干擾（解析結構出錯）

使用方法：
    python backend/analytics/scripts/analyze_error_types.py <no_rag_csv_path>
"""

import sys
import pandas as pd
from pathlib import Path
import re
from collections import defaultdict

def analyze_error_types(csv_path: str):
    """分析錯誤類型"""
    
    print(f"\n{'='*80}")
    print(f"🔍 錯誤類型分析報告（純邏輯基準測試）")
    print(f"{'='*80}\n")
    
    # 讀取 CSV
    df = pd.read_csv(csv_path)
    
    print(f"📊 總測試數量：{len(df)} 筆\n")
    
    # 找出錯誤案例（支援多種格式：'否'、'錯誤'、False等）
    correct_col = None
    for col in ['是否正確', 'is_correct', 'correct']:
        if col in df.columns:
            correct_col = col
            break
    
    if not correct_col:
        print("❌ 找不到「是否正確」欄位")
        return
    
    # 檢查欄位中的唯一值
    unique_values = df[correct_col].unique()
    print(f"📋 「是否正確」欄位唯一值：{unique_values}\n")
    
    # 找出錯誤案例（支援多種格式）
    error_cases = df[
        (df[correct_col] == '否') | 
        (df[correct_col] == '錯誤') | 
        (df[correct_col] == False) |
        (df[correct_col] == 'False') |
        (df[correct_col] == 0) |
        (df[correct_col].astype(str).str.contains('錯誤', na=False))
    ].copy()
    
    if len(error_cases) == 0:
        print("✅ 沒有錯誤案例")
        print(f"   正確案例數：{len(df) - len(error_cases)}")
        print(f"   總案例數：{len(df)}")
        return
    
    print(f"❌ 錯誤案例數量：{len(error_cases)} 筆 ({len(error_cases)/len(df)*100:.1f}%)\n")
    
    # 定義專有名詞關鍵字（台灣政治黑話）
    political_terms = [
        "466", "900", "捷克", "捷克案", "傻鳥", "青鳥", "花蓮王", "小智", "林智堅",
        "塔綠班", "1450", "綠共", "冥進黨", "民退黨", "落趾牆", "落跑薇", "芯水小偷",
        "薪水小偷", "違停", "大餅", "幾千億", "傅崐萁", "崑萁", "廖先翔", "廖偉翔",
        "鄭麗文", "羅智強", "王鴻薇", "林思銘", "鄭天財", "趙少康", "韓國瑜"
    ]
    
    # 定義語氣關鍵字
    tone_keywords = {
        "恨鐵不成鋼": ["要加油", "不夠團結", "策略要調整", "戰力不足", "內鬥", "軟弱", "沒路用"],
        "徹底否定": ["下台", "進土城", "滾", "舔共", "賣台", "不配當立委", "爛黨", "敗類", "丟臉", "沒救了", "腐敗"]
    }
    
    # 分類錯誤
    type_a_errors = []  # 專有名詞不懂
    type_b_errors = []  # 語氣判斷錯誤
    type_c_errors = []  # 標題干擾
    type_other_errors = []  # 其他錯誤
    
    for idx, row in error_cases.iterrows():
        message = str(row.get('原始留言', row.get('當前留言', ''))).strip()
        thought = str(row.get('Thought', '')).strip()
        expected_label = str(row.get('預期標籤', '')).strip()
        ai_label = str(row.get('預測標籤', row.get('AI標籤', ''))).strip()
        
        error_info = {
            'index': idx,
            'message': message,
            'expected_label': expected_label,
            'ai_label': ai_label,
            'thought': thought,
            'confidence': row.get('Confidence', row.get('信心度', None))
        }
        
        # 檢查類型 A：專有名詞不懂
        found_terms = []
        for term in political_terms:
            if term.lower() in message.lower():
                found_terms.append(term)
        
        if found_terms:
            # 檢查 Thought 中是否提到不確定
            thought_lower = thought.lower()
            uncertain_indicators = [
                "不確定", "不知道", "不清楚", "不明白", "不懂", "不了解",
                "不認識", "沒聽過", "沒見過", "感覺", "猜測", "推測"
            ]
            
            is_uncertain = any(indicator in thought_lower for indicator in uncertain_indicators)
            
            if is_uncertain or any(term.lower() not in thought_lower for term in found_terms):
                error_info['uncertain_terms'] = found_terms
                type_a_errors.append(error_info)
                continue
        
        # 檢查類型 C：標題干擾
        if "標題：" in message or "標題[" in message or (":" in message and "新聞" in message):
            # 檢查 Thought 中是否正確處理了標題
            if "忽略" not in thought and "冒號" not in thought and "標題" in message:
                error_info['has_title'] = True
                type_c_errors.append(error_info)
                continue
        
        # 檢查類型 B：語氣判斷錯誤
        # 檢查是否包含語氣關鍵字但判斷錯誤
        has_tone_keywords = False
        for tone_type, keywords in tone_keywords.items():
            for keyword in keywords:
                if keyword in message:
                    has_tone_keywords = True
                    error_info['tone_type'] = tone_type
                    error_info['tone_keyword'] = keyword
                    break
            if has_tone_keywords:
                break
        
        if has_tone_keywords:
            # 檢查 Thought 中是否正確識別了語氣
            thought_lower = thought.lower()
            if error_info.get('tone_type') == "恨鐵不成鋼":
                if "徹底否定" in thought_lower or "下台" in thought_lower or "否定" in thought_lower:
                    type_b_errors.append(error_info)
                    continue
            elif error_info.get('tone_type') == "徹底否定":
                if "建議" in thought_lower or "改革" in thought_lower or "團結" in thought_lower:
                    type_b_errors.append(error_info)
                    continue
        
        # 其他錯誤
        type_other_errors.append(error_info)
    
    # 輸出統計
    print(f"{'='*80}")
    print(f"📊 錯誤類型統計")
    print(f"{'='*80}\n")
    
    print(f"類型 A（專有名詞不懂）：{len(type_a_errors)} 筆 ({len(type_a_errors)/len(error_cases)*100:.1f}%)")
    print(f"類型 B（語氣判斷錯誤）：{len(type_b_errors)} 筆 ({len(type_b_errors)/len(error_cases)*100:.1f}%)")
    print(f"類型 C（標題干擾）：{len(type_c_errors)} 筆 ({len(type_c_errors)/len(error_cases)*100:.1f}%)")
    print(f"其他錯誤：{len(type_other_errors)} 筆 ({len(type_other_errors)/len(error_cases)*100:.1f}%)")
    print()
    
    # 詳細分析類型 A
    if type_a_errors:
        print(f"{'='*80}")
        print(f"類型 A：專有名詞不懂（共 {len(type_a_errors)} 筆）")
        print(f"{'='*80}\n")
        
        # 統計不確定的專有名詞
        term_count = defaultdict(int)
        for error in type_a_errors:
            for term in error.get('uncertain_terms', []):
                term_count[term] += 1
        
        print(f"📈 不確定的專有名詞統計：")
        for term, count in sorted(term_count.items(), key=lambda x: x[1], reverse=True):
            print(f"   - {term}: {count} 次")
        print()
        
        # 顯示前 10 個案例
        print(f"📋 案例樣本（前 10 筆）：")
        for i, error in enumerate(type_a_errors[:10], 1):
            print(f"\n   案例 {i}:")
            print(f"   - 留言：{error['message'][:100]}...")
            print(f"   - 預期標籤：{error['expected_label']}")
            print(f"   - AI 標籤：{error['ai_label']}")
            print(f"   - 不確定的詞彙：{', '.join(error.get('uncertain_terms', []))}")
            print(f"   - Thought：{error['thought'][:150]}...")
    
    # 詳細分析類型 B
    if type_b_errors:
        print(f"\n{'='*80}")
        print(f"類型 B：語氣判斷錯誤（共 {len(type_b_errors)} 筆）")
        print(f"{'='*80}\n")
        
        # 顯示前 10 個案例
        print(f"📋 案例樣本（前 10 筆）：")
        for i, error in enumerate(type_b_errors[:10], 1):
            print(f"\n   案例 {i}:")
            print(f"   - 留言：{error['message'][:100]}...")
            print(f"   - 預期標籤：{error['expected_label']}")
            print(f"   - AI 標籤：{error['ai_label']}")
            print(f"   - 語氣類型：{error.get('tone_type', '未知')}")
            print(f"   - 語氣關鍵字：{error.get('tone_keyword', '未知')}")
            print(f"   - Thought：{error['thought'][:150]}...")
    
    # 詳細分析類型 C
    if type_c_errors:
        print(f"\n{'='*80}")
        print(f"類型 C：標題干擾（共 {len(type_c_errors)} 筆）")
        print(f"{'='*80}\n")
        
        # 顯示前 10 個案例
        print(f"📋 案例樣本（前 10 筆）：")
        for i, error in enumerate(type_c_errors[:10], 1):
            print(f"\n   案例 {i}:")
            print(f"   - 留言：{error['message'][:120]}...")
            print(f"   - 預期標籤：{error['expected_label']}")
            print(f"   - AI 標籤：{error['ai_label']}")
            print(f"   - Thought：{error['thought'][:150]}...")
    
    # 輸出 CSV 報告
    output_dir = Path(csv_path).parent
    timestamp = pd.Timestamp.now().strftime("%Y%m%d_%H%M%S")
    
    # 類型 A CSV
    if type_a_errors:
        type_a_df = []
        for error in type_a_errors:
            type_a_df.append({
                '索引': error['index'],
                '留言': error['message'],
                '預期標籤': error['expected_label'],
                'AI標籤': error['ai_label'],
                '不確定的詞彙': ', '.join(error.get('uncertain_terms', [])),
                'Thought': error['thought'],
                '信心度': error.get('confidence', '')
            })
        
        type_a_csv = output_dir / f"error_type_a_unknown_terms_{timestamp}.csv"
        pd.DataFrame(type_a_df).to_csv(type_a_csv, index=False, encoding='utf-8-sig')
        print(f"\n✅ 類型 A 詳細報告已保存：{type_a_csv}")
    
    # 類型 B CSV
    if type_b_errors:
        type_b_df = []
        for error in type_b_errors:
            type_b_df.append({
                '索引': error['index'],
                '留言': error['message'],
                '預期標籤': error['expected_label'],
                'AI標籤': error['ai_label'],
                '語氣類型': error.get('tone_type', ''),
                '語氣關鍵字': error.get('tone_keyword', ''),
                'Thought': error['thought'],
                '信心度': error.get('confidence', '')
            })
        
        type_b_csv = output_dir / f"error_type_b_tone_misjudgment_{timestamp}.csv"
        pd.DataFrame(type_b_df).to_csv(type_b_csv, index=False, encoding='utf-8-sig')
        print(f"✅ 類型 B 詳細報告已保存：{type_b_csv}")
    
    # 類型 C CSV
    if type_c_errors:
        type_c_df = []
        for error in type_c_errors:
            type_c_df.append({
                '索引': error['index'],
                '留言': error['message'],
                '預期標籤': error['expected_label'],
                'AI標籤': error['ai_label'],
                'Thought': error['thought'],
                '信心度': error.get('confidence', '')
            })
        
        type_c_csv = output_dir / f"error_type_c_title_interference_{timestamp}.csv"
        pd.DataFrame(type_c_df).to_csv(type_c_csv, index=False, encoding='utf-8-sig')
        print(f"✅ 類型 C 詳細報告已保存：{type_c_csv}")
    
    print(f"\n{'='*80}")
    print(f"💡 研究建議")
    print(f"{'='*80}\n")
    
    if type_a_errors:
        print(f"1. 針對類型 A（專有名詞不懂）：")
        print(f"   - 在 seed_golden_rag_knowledge.py 中補強以下詞彙的定義：")
        term_list = sorted(set(term for error in type_a_errors for term in error.get('uncertain_terms', [])))
        print(f"   - {', '.join(term_list[:10])}{'...' if len(term_list) > 10 else ''}")
        print()
    
    if type_b_errors:
        print(f"2. 針對類型 B（語氣判斷錯誤）：")
        print(f"   - 強化提示詞中「語氣識別」的說明")
        print(f"   - 在 Golden RAG 中加入語氣判斷的範例")
        print()
    
    if type_c_errors:
        print(f"3. 針對類型 C（標題干擾）：")
        print(f"   - 確認提示詞中的「訊息結構處理」規則是否清晰")
        print(f"   - 考慮在 Golden RAG 中加入標題解析的範例")
        print()

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("使用方法：python analyze_error_types.py <no_rag_csv_path>")
        print("\n範例：")
        print("  python backend/analytics/scripts/analyze_error_types.py backend/analytics/outputs/ai_benchmark/detailed_results_no_rag_20260118_111822.csv")
        sys.exit(1)
    
    csv_path = sys.argv[1]
    if not Path(csv_path).exists():
        print(f"❌ 錯誤：找不到檔案 {csv_path}")
        sys.exit(1)
    
    analyze_error_types(csv_path)

