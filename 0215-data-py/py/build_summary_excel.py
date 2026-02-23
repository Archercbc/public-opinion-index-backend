# -*- coding: utf-8 -*-
"""
整合所有分析結果為一份 Excel 報表
"""
import pandas as pd
import json
from pathlib import Path
import sys, io

if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

BASE = Path(__file__).resolve().parent

# ── 讀取各來源 ──────────────────────────────────────────────
hybrid_df  = pd.read_csv(BASE / 'fb_q_value/立委FB_Q值_混合網絡版.csv',  encoding='utf-8-sig')
proj_df    = pd.read_csv(BASE / 'fb_q_value/立委FB_Q值_投影網絡版.csv',  encoding='utf-8-sig')
metrics_df = pd.read_excel(BASE / '../outputs/network_metrics/facebook_network_metrics_output.xlsx')
batuan_raw = json.loads((BASE / 'batuan_groups.json').read_text(encoding='utf-8'))

# ── 建立抱團摘要 ─────────────────────────────────────────────
batuan_rows = []
for leg, groups in batuan_raw.items():
    for g in groups:
        batuan_rows.append({'立委': leg, '抱團群組名稱': g})
batuan_df = pd.DataFrame(batuan_rows)

batuan_count_df = pd.DataFrame([
    {'立委': leg, '抱團群組數': len(groups)}
    for leg, groups in batuan_raw.items()
])

# ── 建立總覽表（一列一立委）──────────────────────────────────
# 混合Q值：只取關鍵欄位
hybrid_key = hybrid_df[['立委', 'Q值', 'POSITIVE用戶數', 'NEGATIVE用戶數',
                          '社群0節點數（權重=0）', '社群1節點數（權重=1）',
                          '總連線數', '用戶→用戶邊數量']].rename(columns={
    'Q值': 'Q值(混合網絡)',
    '社群0節點數（權重=0）': 'NEGATIVE節點數',
    '社群1節點數（權重=1）': 'POSITIVE節點數',
})

# 投影Q值：只有王鴻薇（徐巧芯 MemoryError）
proj_key = proj_df[['立委', 'Q值']].rename(columns={'Q值': 'Q值(投影網絡)'})

# 網絡指標
metrics_key = metrics_df.copy()

# 合併
overview = hybrid_key.merge(proj_key, on='立委', how='left')
overview = overview.merge(metrics_key, on='立委', how='left')
overview = overview.merge(batuan_count_df, on='立委', how='left')
overview['抱團群組數'] = overview['抱團群組數'].fillna(0).astype(int)

# ── 讀取詳細節點指標（各立委分頁）並加入角色標籤 ─────────────
metrics_xl = pd.ExcelFile(BASE / '../outputs/network_metrics/facebook_network_metrics_output.xlsx')
node_metrics = {}
core_dfs = []   # 彙整各立委核心成員

for sheet in metrics_xl.sheet_names:
    if sheet == '總覽':
        continue
    df_nm = metrics_xl.parse(sheet)

    # 角色標籤：ec_out > 0 視為高 EC（前約 10%）
    def label_role(row):
        is_core = row['eigenvector_out'] > 0
        sent = str(row['sentiment']).upper()
        if is_core and sent == 'POSITIVE':
            return '護衛隊核心'
        elif is_core and sent == 'NEGATIVE':
            return '黑粉核心'
        elif sent == 'POSITIVE':
            return '一般支持者'
        elif sent == 'NEGATIVE':
            return '一般反對者'
        return '其他'

    df_nm['角色'] = df_nm.apply(label_role, axis=1)
    # 欄位重排：node、角色、sentiment 放前面
    cols_front = ['node', '角色', 'sentiment', 'eigenvector_out', 'eigenvector_in',
                  'pagerank', 'betweenness', 'in_degree', 'out_degree',
                  'in_degree_weighted', 'out_degree_weighted']
    cols_front = [c for c in cols_front if c in df_nm.columns]
    df_nm = df_nm[cols_front + [c for c in df_nm.columns if c not in cols_front]]
    # 按 ec_out 降序
    df_nm = df_nm.sort_values('eigenvector_out', ascending=False).reset_index(drop=True)
    node_metrics[sheet] = df_nm

    # 只取核心成員（ec_out > 0）做彙整表
    core = df_nm[df_nm['eigenvector_out'] > 0].copy()
    core.insert(0, '立委', sheet)
    core_dfs.append(core)

core_all_df = pd.concat(core_dfs, ignore_index=True) if core_dfs else pd.DataFrame()

# ── 輸出 Excel ──────────────────────────────────────────────
out = BASE / 'fb_q_value/分析結果總表.xlsx'
with pd.ExcelWriter(out, engine='openpyxl') as writer:

    # Sheet 1: 總覽
    overview.to_excel(writer, sheet_name='總覽', index=False)

    # Sheet 2: 混合網絡Q值（詳細）
    hybrid_df.to_excel(writer, sheet_name='Q值_混合網絡', index=False)

    # Sheet 3: 投影網絡Q值（詳細）
    proj_df.to_excel(writer, sheet_name='Q值_投影網絡', index=False)

    # Sheet 4: 網絡指標摘要
    metrics_df.to_excel(writer, sheet_name='網絡指標_摘要', index=False)

    # Sheet 5: 核心成員彙整（護衛隊核心 + 黑粉核心，all 立委）
    if not core_all_df.empty:
        core_all_df.to_excel(writer, sheet_name='核心成員_彙整', index=False)

    # Sheet 6+: 各立委詳細節點指標（含角色標籤，按 EC 排序）
    for leg_name, leg_df in node_metrics.items():
        sheet_name = f'節點指標_{leg_name}'[:31]
        leg_df.to_excel(writer, sheet_name=sheet_name, index=False)

    # 最後: 抱團群組清單
    batuan_df.to_excel(writer, sheet_name='抱團群組', index=False)

    # ── 美化：凍結首列、欄寬自動、角色上色 ──
    from openpyxl.styles import PatternFill, Font, Alignment
    from openpyxl.utils import get_column_letter

    header_fill  = PatternFill(start_color='1F4E79', end_color='1F4E79', fill_type='solid')
    header_font  = Font(color='FFFFFF', bold=True)
    fill_guard   = PatternFill(start_color='C6EFCE', end_color='C6EFCE', fill_type='solid')  # 護衛隊核心（淺綠）
    fill_antifan = PatternFill(start_color='FFC7CE', end_color='FFC7CE', fill_type='solid')  # 黑粉核心（淺紅）

    for ws_name, sheet in writer.sheets.items():
        sheet.freeze_panes = 'A2'
        for col_cells in sheet.columns:
            max_len = max(len(str(c.value)) if c.value else 0 for c in col_cells)
            col_letter = get_column_letter(col_cells[0].column)
            sheet.column_dimensions[col_letter].width = min(max_len + 4, 40)
        for cell in sheet[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal='center')

        # 角色欄上色（只在有 "角色" 欄的工作表）
        role_col = None
        for cell in sheet[1]:
            if cell.value == '角色':
                role_col = cell.column
                break
        if role_col:
            for row in sheet.iter_rows(min_row=2):
                role_cell = row[role_col - 1]
                if role_cell.value == '護衛隊核心':
                    for c in row:
                        c.fill = fill_guard
                elif role_cell.value == '黑粉核心':
                    for c in row:
                        c.fill = fill_antifan

print(f'[OK] 儲存至: {out}')
print(overview.to_string(index=False))
