"""
AI 分析結果錯誤分類腳本

目的：分析所有 AI 分析結果 CSV 文件，找出所有錯誤並分類：
1. 個別錯誤：只有某個配置錯誤，其他配置正確
2. 全部錯誤：所有配置都錯誤（可能是測試集標籤錯誤或極難案例）

使用方法：
    python backend/analytics/scripts/analyze_all_errors.py
"""

import sys
import pandas as pd
from pathlib import Path
from collections import defaultdict
from typing import Dict, List, Set
import re
from datetime import datetime

def find_all_csv_files(output_dir: str = None) -> List[Path]:
    """找出所有詳細結果 CSV 文件"""
    if output_dir is None:
        # 自動檢測：從腳本位置推斷輸出目錄
        script_dir = Path(__file__).parent
        # 腳本在 backend/analytics/scripts/，輸出在 backend/analytics/outputs/ai_benchmark/
        output_path = script_dir.parent.parent / "analytics" / "outputs" / "ai_benchmark"
    else:
        output_path = Path(output_dir)
    
    if not output_path.exists():
        print(f"❌ 錯誤：找不到目錄 {output_path}")
        print(f"   請確認目錄是否存在，或手動指定路徑")
        return []
    
    # 找出所有 detailed_results_*.csv 文件
    csv_files = list(output_path.glob("detailed_results_*.csv"))
    return sorted(csv_files, key=lambda x: x.stat().st_mtime, reverse=True)  # 按修改時間排序

def extract_config_name(filename: str) -> str:
    """從文件名提取配置名稱"""
    # 格式：detailed_results_rag_golden_20260118_111822.csv
    # 或：detailed_results_no_rag_20260118_111822.csv
    match = re.search(r'detailed_results_([^_]+(?:_[^_]+)?)_\d+_\d+\.csv', filename)
    if match:
        return match.group(1)
    return "unknown"

def load_csv_with_message_key(csv_path: Path) -> Dict[str, Dict]:
    """載入 CSV 並以留言為 key 建立字典"""
    try:
        df = pd.read_csv(csv_path)
        
        # 找出留言欄位名稱（可能有多種格式）
        message_col = None
        for col in ['原始留言', '當前留言', 'current_message', '留言內容', 'message_content', 'message']:
            if col in df.columns:
                message_col = col
                break
        
        if not message_col:
            print(f"⚠️  警告：{csv_path.name} 中找不到留言欄位")
            print(f"   可用欄位：{', '.join(df.columns[:10])}...")
            return {}
        
        # 找出標籤欄位
        label_col = None
        for col in ['預期標籤', 'ground_truth', '正確標籤', 'correct_label', 'expected_label']:
            if col in df.columns:
                label_col = col
                break
        
        ai_label_col = None
        for col in ['預測標籤', 'AI標籤', 'ai_label', 'predicted_label', 'Label']:
            if col in df.columns:
                ai_label_col = col
                break
        
        is_correct_col = None
        for col in ['是否正確', 'is_correct', 'correct']:
            if col in df.columns:
                is_correct_col = col
                break
        
        if not label_col or not ai_label_col:
            print(f"⚠️  警告：{csv_path.name} 中找不到標籤欄位")
            return {}
        
        # 建立字典：key = 留言內容，value = 結果信息
        result_dict = {}
        for _, row in df.iterrows():
            message = str(row[message_col]).strip()
            if not message or message == 'nan':
                continue
            
            expected_label = str(row[label_col]).strip()
            ai_label = str(row[ai_label_col]).strip()
            
            # 判斷是否正確
            is_correct = False
            if is_correct_col and is_correct_col in row:
                is_correct_val = row[is_correct_col]
                if pd.notna(is_correct_val):
                    is_correct_str = str(is_correct_val).strip()
                    is_correct = is_correct_str in ['是', 'True', 'true', '1', '正確', True]
            else:
                # 如果沒有 is_correct 欄位，自己判斷
                is_correct = (expected_label.upper() == ai_label.upper())
            
            result_dict[message] = {
                'expected_label': expected_label,
                'ai_label': ai_label,
                'is_correct': is_correct,
                'config': extract_config_name(csv_path.name),
                'csv_file': csv_path.name,
                'row_index': _,
                'thought': str(row.get('Thought', '')),
                'confidence': row.get('Confidence', None),
                'rag_used': str(row.get('是否使用RAG', '否')).strip() if '是否使用RAG' in row else '未知'
            }
        
        return result_dict
    
    except Exception as e:
        print(f"❌ 錯誤：讀取 {csv_path.name} 失敗：{e}")
        return {}

def analyze_all_errors():
    """分析所有錯誤並分類"""
    
    print(f"\n{'='*80}")
    print(f"🔍 AI 分析結果錯誤分類分析")
    print(f"{'='*80}\n")
    
    # 1. 找出所有 CSV 文件
    csv_files = find_all_csv_files()
    
    if not csv_files:
        print("❌ 找不到任何 CSV 文件")
        return
    
    print(f"📁 找到 {len(csv_files)} 個 CSV 文件：")
    for f in csv_files[:10]:  # 只顯示前 10 個
        print(f"   - {f.name}")
    if len(csv_files) > 10:
        print(f"   ... 還有 {len(csv_files) - 10} 個文件")
    print()
    
    # 2. 載入所有 CSV 並建立統一索引
    # 先確定輸出目錄（用於後續比較文件時間）
    script_dir = Path(__file__).parent
    output_dir = script_dir.parent.parent / "analytics" / "outputs" / "ai_benchmark"
    
    all_results = {}  # key = 留言內容, value = Dict[config_name, result] (每個配置只保留最新的結果)
    config_names = set()
    
    for csv_file in csv_files:
        config_name = extract_config_name(csv_file.name)
        config_names.add(config_name)
        file_mtime = csv_file.stat().st_mtime
        
        results = load_csv_with_message_key(csv_file)
        for message, result in results.items():
            if message not in all_results:
                all_results[message] = {}
            # 如果該配置已有結果，保留最新的（按文件修改時間）
            if config_name not in all_results[message]:
                all_results[message][config_name] = result
            else:
                # 比較文件修改時間，保留最新的
                existing_csv_path = output_dir / all_results[message][config_name]['csv_file']
                if existing_csv_path.exists() and file_mtime > existing_csv_path.stat().st_mtime:
                    all_results[message][config_name] = result
                elif not existing_csv_path.exists():
                    # 如果舊文件不存在，使用新的
                    all_results[message][config_name] = result
    
    # 轉換為列表格式以便後續處理
    all_results_list = {}
    for message, config_results in all_results.items():
        all_results_list[message] = list(config_results.values())
    
    print(f"📊 統計：")
    print(f"   - 總留言數：{len(all_results_list)}")
    print(f"   - 配置數量：{len(config_names)}")
    print(f"   - 配置列表：{', '.join(sorted(config_names))}")
    print()
    
    # 3. 分類錯誤
    individual_errors = []  # 個別錯誤：只有某些配置錯誤
    all_wrong_errors = []  # 全部錯誤：所有配置都錯誤
    all_correct_cases = []  # 全部正確：所有配置都正確
    
    for message, results in all_results_list.items():
        # 統計每個配置的結果
        correct_count = sum(1 for r in results if r['is_correct'])
        total_count = len(results)
        
        if correct_count == 0:
            # 所有配置都錯誤
            all_wrong_errors.append({
                'message': message,
                'expected_label': results[0]['expected_label'],
                'results': results,
                'configs_wrong': [r['config'] for r in results]
            })
        elif correct_count == total_count:
            # 所有配置都正確
            all_correct_cases.append({
                'message': message,
                'expected_label': results[0]['expected_label'],
                'results': results
            })
        else:
            # 部分配置錯誤
            individual_errors.append({
                'message': message,
                'expected_label': results[0]['expected_label'],
                'correct_configs': [r['config'] for r in results if r['is_correct']],
                'wrong_configs': [r['config'] for r in results if not r['is_correct']],
                'results': results
            })
    
    # 4. 輸出統計報告
    print(f"{'='*80}")
    print(f"📊 錯誤分類統計")
    print(f"{'='*80}\n")
    
    print(f"✅ 全部正確：{len(all_correct_cases)} 筆 ({len(all_correct_cases)/len(all_results)*100:.1f}%)")
    print(f"⚠️  個別錯誤：{len(individual_errors)} 筆 ({len(individual_errors)/len(all_results)*100:.1f}%)")
    print(f"❌ 全部錯誤：{len(all_wrong_errors)} 筆 ({len(all_wrong_errors)/len(all_results)*100:.1f}%)")
    print()
    
    # 5. 分析個別錯誤：哪些配置容易出錯
    if individual_errors:
        print(f"{'='*80}")
        print(f"⚠️  個別錯誤分析（共 {len(individual_errors)} 筆）")
        print(f"{'='*80}\n")
        
        config_error_count = defaultdict(int)
        for error in individual_errors:
            for config in error['wrong_configs']:
                config_error_count[config] += 1
        
        print(f"📈 各配置錯誤次數：")
        for config, count in sorted(config_error_count.items(), key=lambda x: x[1], reverse=True):
            print(f"   - {config}: {count} 次")
        print()
        
        # 顯示前 10 個個別錯誤案例
        print(f"📋 個別錯誤案例樣本（前 10 筆）：")
        for i, error in enumerate(individual_errors[:10], 1):
            print(f"\n   案例 {i}:")
            print(f"   - 留言：{error['message'][:80]}...")
            print(f"   - 預期標籤：{error['expected_label']}")
            print(f"   - ✅ 正確配置：{', '.join(error['correct_configs'])}")
            print(f"   - ❌ 錯誤配置：{', '.join(error['wrong_configs'])}")
            for result in error['results']:
                if not result['is_correct']:
                    print(f"     * {result['config']}: AI={result['ai_label']}, Thought={result['thought'][:50]}...")
    
    # 6. 分析全部錯誤：可能是測試集標籤錯誤或極難案例
    if all_wrong_errors:
        print(f"\n{'='*80}")
        print(f"❌ 全部錯誤分析（共 {len(all_wrong_errors)} 筆）")
        print(f"{'='*80}\n")
        
        print(f"💡 這些案例所有配置都判斷錯誤，可能原因：")
        print(f"   1. 測試集標籤錯誤（需要人工檢查）")
        print(f"   2. 極難案例（需要特殊處理）")
        print(f"   3. 提示詞邏輯缺陷（需要優化）")
        print()
        
        # 統計預期標籤分布
        label_dist = defaultdict(int)
        for error in all_wrong_errors:
            label_dist[error['expected_label']] += 1
        
        print(f"📊 預期標籤分布：")
        for label, count in sorted(label_dist.items(), key=lambda x: x[1], reverse=True):
            print(f"   - {label}: {count} 筆")
        print()
        
        # 顯示前 20 個全部錯誤案例
        print(f"📋 全部錯誤案例樣本（前 20 筆）：")
        for i, error in enumerate(all_wrong_errors[:20], 1):
            print(f"\n   案例 {i}:")
            print(f"   - 留言：{error['message'][:100]}...")
            print(f"   - 預期標籤：{error['expected_label']}")
            print(f"   - ❌ 所有配置都判斷錯誤：")
            for result in error['results']:
                print(f"     * {result['config']}: AI={result['ai_label']}, Thought={result['thought'][:60]}...")
                print(f"       RAG使用={result['rag_used']}, 信心度={result.get('confidence', 'N/A')}")
    
    # 7. 輸出合併的 CSV 報告
    # 自動檢測輸出目錄
    script_dir = Path(__file__).parent
    output_dir = script_dir.parent.parent / "analytics" / "outputs" / "ai_benchmark"
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    # 合併所有錯誤到一個 CSV
    all_errors_df = []
    
    # 添加個別錯誤
    for error in individual_errors:
        for result in error['results']:
            all_errors_df.append({
                '錯誤類型': '個別錯誤',
                '留言': error['message'],
                '預期標籤': error['expected_label'],
                '配置': result['config'],
                'AI標籤': result['ai_label'],
                '是否正確': '是' if result['is_correct'] else '否',
                'Thought': result['thought'],
                '信心度': result.get('confidence', ''),
                'RAG使用': result['rag_used'],
                '正確配置': ', '.join(error['correct_configs']),
                '錯誤配置': ', '.join(error['wrong_configs']),
                'CSV來源': result['csv_file']
            })
    
    # 添加全部錯誤
    for error in all_wrong_errors:
        for result in error['results']:
            all_errors_df.append({
                '錯誤類型': '全部錯誤',
                '留言': error['message'],
                '預期標籤': error['expected_label'],
                '配置': result['config'],
                'AI標籤': result['ai_label'],
                '是否正確': '否',
                'Thought': result['thought'],
                '信心度': result.get('confidence', ''),
                'RAG使用': result['rag_used'],
                '正確配置': '',
                '錯誤配置': ', '.join([r['config'] for r in error['results']]),
                'CSV來源': result['csv_file']
            })
    
    if all_errors_df:
        output_csv = output_dir / f"error_analysis_all_{timestamp}.csv"
        pd.DataFrame(all_errors_df).to_csv(output_csv, index=False, encoding='utf-8-sig')
        print(f"\n✅ 錯誤分析報告已保存：{output_csv}")
        print(f"   - 總錯誤案例數：{len(all_errors_df)} 筆")
        print(f"   - 個別錯誤：{len(individual_errors)} 筆")
        print(f"   - 全部錯誤：{len(all_wrong_errors)} 筆")
    else:
        print(f"\n✅ 沒有錯誤案例需要輸出")
    
    print(f"\n{'='*80}")
    print(f"📊 總結")
    print(f"{'='*80}\n")
    print(f"✅ 全部正確：{len(all_correct_cases)} 筆")
    print(f"⚠️  個別錯誤：{len(individual_errors)} 筆（需要優化特定配置）")
    print(f"❌ 全部錯誤：{len(all_wrong_errors)} 筆（需要檢查測試集標籤或優化提示詞）")
    print(f"\n💡 建議：")
    print(f"   1. 優先檢查「全部錯誤」案例，確認測試集標籤是否正確")
    print(f"   2. 針對「個別錯誤」案例，優化對應配置的提示詞或 RAG")
    print(f"   3. 如果「全部錯誤」比例過高（>10%），可能需要重新標註測試集")

if __name__ == "__main__":
    analyze_all_errors()
