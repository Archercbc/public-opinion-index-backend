#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
從現有的 CSV 檔案生成 Excel（每個立委一個分頁）
"""

import pandas as pd
from pathlib import Path
import sys

# Windows 編碼設定
if sys.platform == 'win32':
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

def generate_excel_from_csv(csv_path: str = "network_metrics_output/all_legislators_network_metrics.csv",
                            excel_path: str = "network_metrics_output.xlsx"):
    """從 CSV 生成 Excel"""
    
    print(f"讀取 CSV: {csv_path}")
    df = pd.read_csv(csv_path, encoding='utf-8-sig')
    
    print(f"總共 {len(df)} 筆資料，{df['legislator'].nunique()} 位立委")
    
    # 按立委分組
    legislator_groups = df.groupby('legislator')
    
    excel_path_obj = Path(excel_path)
    excel_path_obj.parent.mkdir(parents=True, exist_ok=True)
    
    print(f"\n生成 Excel: {excel_path}")
    
    with pd.ExcelWriter(str(excel_path), engine='openpyxl') as writer:
        # 為每個立委創建一個分頁
        overview_data = []
        
        for legislator_name, df_leg in legislator_groups:
            # 限制分頁名稱長度（Excel 限制 31 字元）
            sheet_name = legislator_name[:31] if len(legislator_name) <= 31 else legislator_name[:28] + "..."
            
            # 排序：先按 in_degree_weighted 降序，再按 out_degree_weighted 降序
            df_sorted = df_leg.sort_values(
                by=['in_degree_weighted', 'out_degree_weighted'],
                ascending=[False, False]
            )
            
            # 移除 legislator 欄位（因為每個分頁都是同一個立委）
            df_sorted = df_sorted.drop(columns=['legislator'])
            
            df_sorted.to_excel(writer, sheet_name=sheet_name, index=False)
            
            # 準備總覽資料
            overview_data.append({
                "立委": legislator_name,
                "節點數": len(df_leg),
                "總邊權重": df_leg['in_degree_weighted'].sum(),
                "最高 in_degree_weighted": df_leg['in_degree_weighted'].max(),
                "最高 out_degree_weighted": df_leg['out_degree_weighted'].max(),
                "最高 pagerank": df_leg['pagerank'].max(),
                "最高 betweenness": df_leg['betweenness'].max(),
                "平均 in_degree": df_leg['in_degree'].mean(),
                "平均 out_degree": df_leg['out_degree'].mean(),
            })
        
        # 總覽分頁
        if overview_data:
            df_overview = pd.DataFrame(overview_data)
            df_overview = df_overview.sort_values('節點數', ascending=False)
            df_overview.to_excel(writer, sheet_name='總覽', index=False)
    
    print(f"\n✅ Excel 已生成: {excel_path}")
    print(f"   總分頁數: {len(legislator_groups) + 1} (1個總覽 + {len(legislator_groups)}個立委分頁)")

if __name__ == "__main__":
    csv_path = sys.argv[1] if len(sys.argv) > 1 else "network_metrics_output/all_legislators_network_metrics.csv"
    excel_path = sys.argv[2] if len(sys.argv) > 2 else "network_metrics_output.xlsx"
    generate_excel_from_csv(csv_path, excel_path)

