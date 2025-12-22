#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
分析 Modularity Excel 輸出結果

分析兩個立委和整體的 Q 值結果，診斷 Q 值異常高的原因
"""

import pandas as pd
from pathlib import Path
import sys

def analyze_modularity_excel(excel_path: str, legislator1: str = None, legislator2: str = None):
    """
    分析 Excel 輸出結果
    
    參數：
    - excel_path: Excel 檔案路徑
    - legislator1: 第一個要分析的立委名稱（可選）
    - legislator2: 第二個要分析的立委名稱（可選）
    """
    excel_file = Path(excel_path)
    if not excel_file.exists():
        print(f"❌ Excel 檔案不存在：{excel_file}")
        return
    
    print("="*80)
    print("📊 Modularity 結果分析")
    print("="*80)
    
    # 讀取各分頁
    try:
        # Sheet 1: 全網路統計
        df_all_network = pd.read_excel(excel_file, sheet_name='1_全網路統計')
        print("\n【Sheet 1: 全網路統計】")
        print("-" * 80)
        for _, row in df_all_network.iterrows():
            print(f"全網路 Q 值: {row['全網路 Q 值']}")
            print(f"總用戶數: {row['總用戶數']:,}")
            print(f"總邊數: {row['總邊數']:,}")
            print(f"總邊權重: {row['總邊權重']:,}")
            print(f"POSITIVE用戶數: {row['POSITIVE用戶數']:,}")
            print(f"NEGATIVE用戶數: {row['NEGATIVE用戶數']:,}")
            print(f"NEUTRAL用戶數: {row['NEUTRAL用戶數']:,}")
            
            # 計算邊密度
            n_nodes = row['總用戶數']
            n_edges = row['總邊數']
            max_possible_edges = n_nodes * (n_nodes - 1) / 2
            edge_density = n_edges / max_possible_edges if max_possible_edges > 0 else 0.0
            print(f"邊密度: {edge_density:.6f}")
            
            # 分析 Q 值
            q_value = float(row['全網路 Q 值'])
            if q_value > 0.9:
                print(f"\n⚠️  警告：Q 值異常高 ({q_value:.6f})")
                print(f"   可能原因：")
                print(f"   1. 圖過於稀疏（邊密度={edge_density:.6f}）")
                print(f"   2. 大部分節點屬於同一個社群")
                print(f"   3. 跨社群的邊很少")
        
        # Sheet 3: 整體 Q 值表
        df_overall = pd.read_excel(excel_file, sheet_name='3_整體Q值表')
        print("\n" + "="*80)
        print("【Sheet 3: 整體 Q 值表】")
        print("-" * 80)
        
        # 如果指定了立委，只顯示指定的立委
        if legislator1 or legislator2:
            selected_legislators = []
            if legislator1:
                selected_legislators.append(legislator1)
            if legislator2:
                selected_legislators.append(legislator2)
            
            df_selected = df_overall[df_overall['立委'].isin(selected_legislators)]
            if df_selected.empty:
                print(f"⚠️  找不到指定的立委：{selected_legislators}")
                print(f"可用的立委：{df_overall['立委'].tolist()[:10]}...")
            else:
                print(f"\n分析立委：{', '.join(selected_legislators)}")
                print("\n" + "-" * 80)
                for _, row in df_selected.iterrows():
                    if pd.isna(row['排名']) or str(row['排名']).startswith('【'):
                        continue
                    
                    print(f"\n📌 {row['立委']} (排名: {row['排名']})")
                    print(f"   Q值（過濾後）: {row['Q值（過濾後）']}")
                    print(f"   Q值（過濾前）: {row['Q值（過濾前）']}")
                    print(f"   用戶數: {row['用戶數']:,}")
                    print(f"   邊數: {row['邊數']:,}")
                    print(f"   POSITIVE用戶: {row['POSITIVE用戶']:,}")
                    print(f"   NEGATIVE用戶: {row['NEGATIVE用戶']:,}")
                    print(f"   NEUTRAL用戶: {row['NEUTRAL用戶']:,}")
                    print(f"   POSITIVE內部邊: {row['POSITIVE內部邊']:,}")
                    print(f"   NEGATIVE內部邊: {row['NEGATIVE內部邊']:,}")
                    print(f"   跨社群邊: {row['跨社群邊']:,}")
                    
                    # 計算統計指標
                    q_filtered = float(str(row['Q值（過濾後）']).replace(',', ''))
                    q_no_filter = float(str(row['Q值（過濾前）']).replace(',', '')) if str(row['Q值（過濾前）']) != '0' else 0.0
                    num_users = int(row['用戶數'])
                    num_edges = int(row['邊數'])
                    pos_users = int(row['POSITIVE用戶'])
                    neg_users = int(row['NEGATIVE用戶'])
                    pos_edges = int(row['POSITIVE內部邊'])
                    neg_edges = int(row['NEGATIVE內部邊'])
                    cross_edges = int(row['跨社群邊'])
                    
                    # 邊密度
                    max_edges = num_users * (num_users - 1) / 2
                    edge_density = num_edges / max_edges if max_edges > 0 else 0.0
                    
                    # 社群比例
                    pos_ratio = (pos_users / num_users * 100) if num_users > 0 else 0.0
                    neg_ratio = (neg_users / num_users * 100) if num_users > 0 else 0.0
                    
                    # 邊分佈比例
                    total_edges_calc = pos_edges + neg_edges + cross_edges
                    if total_edges_calc > 0:
                        pos_edge_ratio = (pos_edges / total_edges_calc * 100)
                        neg_edge_ratio = (neg_edges / total_edges_calc * 100)
                        cross_edge_ratio = (cross_edges / total_edges_calc * 100)
                    else:
                        pos_edge_ratio = neg_edge_ratio = cross_edge_ratio = 0.0
                    
                    print(f"\n   📊 統計分析：")
                    print(f"   邊密度: {edge_density:.6f}")
                    print(f"   POSITIVE用戶比例: {pos_ratio:.2f}%")
                    print(f"   NEGATIVE用戶比例: {neg_ratio:.2f}%")
                    print(f"   POSITIVE內部邊比例: {pos_edge_ratio:.2f}%")
                    print(f"   NEGATIVE內部邊比例: {neg_edge_ratio:.2f}%")
                    print(f"   跨社群邊比例: {cross_edge_ratio:.2f}%")
                    
                    # Q 值診斷
                    print(f"\n   🔍 Q 值診斷：")
                    if q_filtered > 0.9:
                        print(f"   ⚠️  Q 值異常高 ({q_filtered:.6f})，可能原因：")
                        if edge_density < 0.001:
                            print(f"      - 圖過於稀疏（邊密度={edge_density:.6f} < 0.001）")
                        if pos_ratio > 80 or neg_ratio > 80:
                            print(f"      - 社群極度不平衡（某個社群佔 {max(pos_ratio, neg_ratio):.1f}%）")
                        if cross_edge_ratio < 5:
                            print(f"      - 跨社群互動極少（跨社群邊比例={cross_edge_ratio:.2f}% < 5%）")
                    elif q_filtered > 0.5:
                        print(f"   ℹ️  Q 值較高 ({q_filtered:.6f})，表示社群分群明顯")
                    elif q_filtered > 0.1:
                        print(f"   ✓ Q 值正常 ({q_filtered:.6f})，表示有輕微分群")
                    else:
                        print(f"   ℹ️  Q 值較低 ({q_filtered:.6f})，表示社群分群不明顯")
                    
                    # 過濾前後對比
                    if q_no_filter > 0:
                        diff = q_filtered - q_no_filter
                        print(f"\n   📈 過濾前後對比：")
                        print(f"   過濾前 Q 值: {q_no_filter:.6f}")
                        print(f"   過濾後 Q 值: {q_filtered:.6f}")
                        print(f"   差異: {diff:+.6f} ({diff/q_no_filter*100:+.2f}%)")
                        if abs(diff) > 0.1:
                            print(f"   ⚠️  過濾前後差異較大，可能表示機器人對 Q 值有顯著影響")
        else:
            # 顯示前 5 名和後 5 名
            print("\n📊 Top 5 立委（Q 值最高）：")
            df_top = df_overall[~df_overall['排名'].astype(str).str.startswith('【')].head(6)
            for _, row in df_top.iterrows():
                if pd.isna(row['排名']) or str(row['排名']).startswith('【'):
                    continue
                print(f"   {row['排名']}. {row['立委']}: Q={row['Q值（過濾後）']}, 用戶={row['用戶數']}, 邊={row['邊數']}")
            
            print("\n📊 Bottom 5 立委（Q 值最低）：")
            df_bottom = df_overall[~df_overall['排名'].astype(str).str.startswith('【')].tail(6)
            for _, row in df_bottom.iterrows():
                if pd.isna(row['排名']) or str(row['排名']).startswith('【'):
                    continue
                print(f"   {row['排名']}. {row['立委']}: Q={row['Q值（過濾後）']}, 用戶={row['用戶數']}, 邊={row['邊數']}")
        
    except Exception as e:
        print(f"❌ 讀取 Excel 失敗: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    # 預設路徑
    default_path = Path(__file__).parent.parent / "outputs" / "modularity" / "youtube_modularity_full_results_new.xlsx"
    
    if len(sys.argv) > 1:
        excel_path = sys.argv[1]
    else:
        excel_path = str(default_path)
    
    # 可選：指定要分析的立委
    legislator1 = sys.argv[2] if len(sys.argv) > 2 else None
    legislator2 = sys.argv[3] if len(sys.argv) > 3 else None
    
    analyze_modularity_excel(excel_path, legislator1, legislator2)

