#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
詳細說明 network_metrics_output.xlsx 每個欄位的意義
並用實際數據解釋
"""

import pandas as pd
from pathlib import Path
import sys

# Windows 編碼設定
if sys.platform == 'win32':
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

def explain_metrics(excel_path: str = "network_metrics_output.xlsx"):
    """詳細說明每個欄位的意義"""
    
    print("=" * 100)
    print("網路指標 Excel 檔案欄位詳細說明")
    print("=" * 100)
    print()
    
    # 讀取 Excel
    excel_file = Path(excel_path)
    if not excel_file.exists():
        print(f"錯誤：找不到檔案 {excel_path}")
        return
    
    # 讀取總覽
    df_overview = pd.read_excel(excel_path, sheet_name='總覽')
    
    # 選擇三個立委作為範例（選擇節點數最多的前三個）
    top_legislators = df_overview.nlargest(3, '節點數')['立委'].tolist()
    
    print("=" * 100)
    print("欄位說明")
    print("=" * 100)
    print()
    
    field_explanations = {
        'node': {
            '名稱': 'node（節點名稱）',
            '說明': '網路中的節點，可以是：\n'
                   '  - 立委名稱（如：徐巧芯、羅智強）\n'
                   '  - 用戶名稱（如：@Jimmy_Sun、@陸小蛋）\n'
                   '  - 代表參與該立委 YouTube 影片討論的所有參與者',
            '意義': '每個節點代表一個參與討論的實體（人或帳號）'
        },
        'in_degree': {
            '名稱': 'in_degree（未加權入度）',
            '說明': '有多少「條不同的邊」指向該節點\n'
                   '  - 不考慮權重，只計算邊的數量\n'
                   '  - 例如：A 回覆你 1 次，B 回覆你 2 次 → in_degree = 2（2 個不同的人）',
            '意義': '表示「有多少個不同的人回覆你」，反映影響範圍的廣度'
        },
        'out_degree': {
            '名稱': 'out_degree（未加權出度）',
            '說明': '該節點指向多少「條不同的邊」\n'
                   '  - 不考慮權重，只計算邊的數量\n'
                   '  - 例如：你回覆了 A、B、C 三個人 → out_degree = 3',
            '意義': '表示「你回覆了多少個不同的人」，反映參與討論的廣度'
        },
        'in_degree_weighted': {
            '名稱': 'in_degree_weighted（加權入度）',
            '說明': '所有指向該節點的邊的「權重總和」\n'
                   '  - 考慮權重，累加所有回覆次數\n'
                   '  - 例如：A 回覆你 1 次，B 回覆你 2 次 → in_degree_weighted = 3（總共 3 次回覆）',
            '意義': '表示「你被回覆了多少次」，反映互動強度和受關注程度'
        },
        'out_degree_weighted': {
            '名稱': 'out_degree_weighted（加權出度）',
            '說明': '該節點指向其他節點的邊的「權重總和」\n'
                   '  - 考慮權重，累加所有回覆次數\n'
                   '  - 例如：你回覆了 A 3 次、B 2 次 → out_degree_weighted = 5（總共 5 次回覆）',
            '意義': '表示「你回覆了別人多少次」，反映參與討論的積極程度'
        },
        'eigenvector_in': {
            '名稱': 'eigenvector_in（入向特徵向量中心性）',
            '說明': '如果「重要的人」指向你，你更重要\n'
                   '  - 計算方式：考慮指向你的節點的重要性\n'
                   '  - 如果很多高 eigenvector 值的節點都回覆你，你的值也會提高',
            '意義': '表示「被重要人物回覆」的重要性，反映影響力的品質（不只是數量）'
        },
        'eigenvector_out': {
            '名稱': 'eigenvector_out（出向特徵向量中心性）',
            '說明': '如果你指向「重要的人」，你更重要\n'
                   '  - 計算方式：考慮你回覆的節點的重要性\n'
                   '  - 如果你經常回覆高 eigenvector 值的節點，你的值會提高',
            '意義': '表示「回覆重要人物」的重要性，反映參與高品質討論的程度'
        },
        'pagerank': {
            '名稱': 'pagerank（網頁排名）',
            '說明': '整體重要性指標，基於隨機遊走演算法\n'
                   '  - 考慮「被重要的人連結」和「連結數量」的平衡\n'
                   '  - 值越高，表示在網路中的整體重要性越高',
            '意義': '表示節點在整個網路中的「綜合重要性」，是整體影響力的指標'
        },
        'betweenness': {
            '名稱': 'betweenness（中介中心性）',
            '說明': '節點在所有最短路徑中出現的比例\n'
                   '  - 如果很多節點對之間的最短路徑都經過你，值會很高\n'
                   '  - 例如：A 要連到 C，必須經過 B → B 的 betweenness 高',
            '意義': '表示節點在網路中的「橋樑」作用，反映資訊傳播的關鍵節點'
        }
    }
    
    for field, info in field_explanations.items():
        print(f"【{info['名稱']}】")
        print(f"說明：{info['說明']}")
        print(f"意義：{info['意義']}")
        print()
    
    print("=" * 100)
    print("實際數據範例（使用三個立委的數據）")
    print("=" * 100)
    print()
    
    # 讀取三個立委的數據
    for legislator in top_legislators:
        print(f"\n{'='*100}")
        print(f"立委：{legislator}")
        print(f"{'='*100}")
        
        try:
            df = pd.read_excel(excel_path, sheet_name=legislator)
            
            # 立委本身的數據
            legislator_row = df[df['node'] == legislator]
            if not legislator_row.empty:
                row = legislator_row.iloc[0]
                print(f"\n【{legislator} 本身的指標】")
                print(f"  in_degree: {row['in_degree']:.0f} → 有 {row['in_degree']:.0f} 個不同的人回覆他")
                print(f"  in_degree_weighted: {row['in_degree_weighted']:.0f} → 總共被回覆 {row['in_degree_weighted']:.0f} 次")
                print(f"  out_degree: {row['out_degree']:.0f} → 他回覆了 {row['out_degree']:.0f} 個不同的人（通常立委是 0，因為不主動回覆）")
                print(f"  out_degree_weighted: {row['out_degree_weighted']:.0f} → 總共回覆了 {row['out_degree_weighted']:.0f} 次")
                print(f"  pagerank: {row['pagerank']:.6f} → 整體重要性很高（因為是網路中心）")
                print(f"  eigenvector_in: {row['eigenvector_in']:.6f} → 被重要人物回覆的重要性")
                print(f"  eigenvector_out: {row['eigenvector_out']:.6f} → 回覆重要人物的重要性（立委通常很低）")
                print(f"  betweenness: {row['betweenness']:.6f} → 橋樑作用（立委通常為 0，因為是終點）")
            
            # Top 5 被回覆最多的用戶
            print(f"\n【Top 5 被回覆最多的用戶（in_degree_weighted）】")
            top_in = df.nlargest(5, 'in_degree_weighted')[['node', 'in_degree', 'in_degree_weighted', 'pagerank']]
            for idx, r in top_in.iterrows():
                if r['node'] != legislator:
                    print(f"  {r['node']:30s} | in_degree: {r['in_degree']:6.0f} | in_weighted: {r['in_degree_weighted']:8.0f} | pagerank: {r['pagerank']:.6f}")
                    print(f"    → 這個用戶被 {r['in_degree']:.0f} 個不同的人回覆，總共被回覆 {r['in_degree_weighted']:.0f} 次")
            
            # Top 5 最常回覆別人的用戶
            print(f"\n【Top 5 最常回覆別人的用戶（out_degree_weighted）】")
            top_out = df.nlargest(5, 'out_degree_weighted')[['node', 'out_degree', 'out_degree_weighted', 'pagerank']]
            for idx, r in top_out.iterrows():
                if r['node'] != legislator:
                    print(f"  {r['node']:30s} | out_degree: {r['out_degree']:5.0f} | out_weighted: {r['out_degree_weighted']:7.0f} | pagerank: {r['pagerank']:.6f}")
                    print(f"    → 這個用戶回覆了 {r['out_degree']:.0f} 個不同的人，總共回覆了 {r['out_degree_weighted']:.0f} 次")
            
            # Top 5 橋樑節點
            print(f"\n【Top 5 橋樑節點（betweenness）】")
            top_btw = df.nlargest(5, 'betweenness')[['node', 'betweenness', 'in_degree', 'out_degree']]
            for idx, r in top_btw.iterrows():
                if r['node'] != legislator and r['betweenness'] > 0:
                    print(f"  {r['node']:30s} | betweenness: {r['betweenness']:.6f} | in: {r['in_degree']:5.0f} | out: {r['out_degree']:5.0f}")
                    print(f"    → 這個用戶在網路中扮演橋樑角色，連接不同社群")
            
            # 統計資訊
            print(f"\n【整體統計】")
            print(f"  總節點數: {len(df)}")
            print(f"  平均 in_degree: {df['in_degree'].mean():.2f}")
            print(f"  平均 out_degree: {df['out_degree'].mean():.2f}")
            print(f"  平均 in_degree_weighted: {df['in_degree_weighted'].mean():.2f}")
            print(f"  平均 out_degree_weighted: {df['out_degree_weighted'].mean():.2f}")
            print(f"  最高 pagerank: {df['pagerank'].max():.6f} ({df.loc[df['pagerank'].idxmax(), 'node']})")
            
        except Exception as e:
            print(f"讀取 {legislator} 的數據時發生錯誤: {e}")
    
    print("\n" + "=" * 100)
    print("說明完成")
    print("=" * 100)

if __name__ == "__main__":
    excel_path = sys.argv[1] if len(sys.argv) > 1 else "network_metrics_output.xlsx"
    explain_metrics(excel_path)

