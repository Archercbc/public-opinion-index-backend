#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
抱團回覆網路分析（使用 data_from_alldata_enriched/*.csv）
帶有方向性箭頭和線條粗細的網路圖
"""

import pandas as pd
import networkx as nx
import matplotlib.pyplot as plt
import numpy as np
from collections import defaultdict
import warnings
import sys
import os
import io
warnings.filterwarnings('ignore')

# 修正 Windows 控制台編碼問題
if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

# 設定中文字型
plt.rcParams['font.sans-serif'] = ['Microsoft JhengHei', 'Arial Unicode MS', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

# 取得參數：立委名稱和抱團名稱
if len(sys.argv) != 3:
    print('使用方式: python create_batuan_network.py <立委名稱> <抱團名稱>')
    sys.exit(1)

legislator_name = sys.argv[1]
batuan_name = sys.argv[2]

print(f'=== {batuan_name} 回覆網路分析 ===')
print(f'立委: {legislator_name}')
print(f'資料來源: data/{legislator_name}.csv\n')

# ===== 載入資料 =====
print('載入資料...')
csv_path = f'data/{legislator_name}.csv'
if not os.path.exists(csv_path):
    print(f'錯誤：找不到檔案 {csv_path}')
    sys.exit(1)

df = pd.read_csv(csv_path, encoding='utf-8-sig')
print(f'總留言數: {len(df)}')

# 清理資料
df = df.dropna(subset=['用戶', '情感標籤'])
df['用戶'] = df['用戶'].astype(str).str.strip()
df['上文用戶'] = df['上文用戶'].fillna('').astype(str).str.strip()
print(f'有效留言數: {len(df)}')

# ===== 建立回覆網路 =====
print('\n=== 建立回覆網路 ===')
G = nx.DiGraph()

# 統計用戶情感和標題數（不同標題的數量）
user_stats = defaultdict(lambda: {
    'comment_count': 0,  # 改為計算不同標題數
    'positive': 0,
    'negative': 0,
    'neutral': 0,
    'titles': set()  # 用於追蹤不同的標題
})

# 記錄總留言數（用於霸團本身）
total_comment_counts = defaultdict(int)
total_titles = set()

for _, row in df.iterrows():
    user = row['用戶']
    sentiment = row['情感標籤']
    parent_user = row['上文用戶']
    title = row['標題']

    # 統計用戶資訊
    user_stats[user]['titles'].add(title)  # 記錄標題
    total_comment_counts[user] += 1  # 記錄總留言數
    total_titles.add(title)  # 記錄所有標題

    if sentiment == 'POSITIVE':
        user_stats[user]['positive'] += 1
    elif sentiment == 'NEGATIVE':
        user_stats[user]['negative'] += 1
    else:
        user_stats[user]['neutral'] += 1

    # 建立回覆關係（有上文用戶的才建立邊）
    if parent_user and parent_user != '':
        if G.has_edge(user, parent_user):
            G[user][parent_user]['weight'] += 1
        else:
            G.add_edge(user, parent_user, weight=1)

# 計算每個用戶的留言數（使用總留言數，而非標題數）
for user in user_stats:
    user_stats[user]['comment_count'] = total_comment_counts[user]

print(f'網路 - 節點: {G.number_of_nodes()}, 邊: {G.number_of_edges()}')
print(f'檔案總標題數: {len(total_titles)}')

# ===== 找出核心用戶（抱團名稱） =====
print('\n=== 找出核心用戶 ===')
core_user = batuan_name
print(f'核心用戶: {core_user}')

# 設定霸團本身的 comment_count = 總留言數 + 檔案標題數
if core_user in user_stats:
    batuan_total_comments = total_comment_counts[core_user]
    batuan_title_count = len(total_titles)
    user_stats[core_user]['comment_count'] = batuan_total_comments + batuan_title_count
    print(f'霸團節點大小: {batuan_total_comments}(留言) + {batuan_title_count}(標題) = {user_stats[core_user]["comment_count"]}')
else:
    # 如果核心用戶不在 user_stats 中，手動創建並設置節點大小為標題數
    batuan_title_count = len(total_titles)
    user_stats[core_user] = {
        'comment_count': batuan_title_count,
        'positive': 0,
        'negative': 0,
        'neutral': 0,
        'titles': total_titles.copy()
    }
    print(f'霸團節點大小: 0(留言) + {batuan_title_count}(標題) = {user_stats[core_user]["comment_count"]}')

# ===== 計算層級 =====
print('\n=== 計算層級 ===')
layers = {0: {core_user}}
layers[1] = set()
layers[2] = set()
layers[3] = set()

# Layer 1: 直接與核心用戶互動的人（回覆核心 + 被核心回覆）
if core_user in G:
    # 回覆核心的人
    replied_to_core = list(G.predecessors(core_user))
    # 被核心回覆的人
    core_replied_to = list(G.successors(core_user))
    # 合併
    layer1_users = list(set(replied_to_core + core_replied_to))
    layers[1] = set(layer1_users)
    print(f'Layer 1: {len(layers[1])} 用戶 (回覆核心: {len(replied_to_core)}, 被核心回覆: {len(core_replied_to)})')

    # Layer 2: 與 Layer 1 互動的人（雙向）
    for user in layers[1]:
        if user in G:
            # 回覆 Layer 1 的人
            replied_to_layer1 = list(G.predecessors(user))
            # 被 Layer 1 回覆的人
            layer1_replied_to = list(G.successors(user))
            layers[2].update(replied_to_layer1 + layer1_replied_to)
    layers[2] = layers[2] - layers[1] - layers[0]
    print(f'Layer 2: {len(layers[2])} 用戶')

    # Layer 3: 與 Layer 2 互動的人（雙向）
    for user in layers[2]:
        if user in G:
            # 回覆 Layer 2 的人
            replied_to_layer2 = list(G.predecessors(user))
            # 被 Layer 2 回覆的人
            layer2_replied_to = list(G.successors(user))
            layers[3].update(replied_to_layer2 + layer2_replied_to)
    layers[3] = layers[3] - layers[2] - layers[1] - layers[0]
    print(f'Layer 3: {len(layers[3])} 用戶')

# 為節點添加層級和統計資訊
for layer_num, layer_users in layers.items():
    for user in layer_users:
        if user in G.nodes():
            G.nodes[user]['layer'] = layer_num
            G.nodes[user]['comment_count'] = user_stats[user]['comment_count']

            # 計算主要情感
            pos = user_stats[user]['positive']
            neg = user_stats[user]['negative']
            total = pos + neg
            if total > 0:
                pos_ratio = pos / total
                G.nodes[user]['dominant_sentiment'] = 'positive' if pos_ratio > 0.5 else 'negative'
                G.nodes[user]['pos_ratio'] = pos_ratio * 100
            else:
                G.nodes[user]['dominant_sentiment'] = 'neutral'
                G.nodes[user]['pos_ratio'] = 0

# ===== 篩選重要節點 =====
print('\n=== 篩選重要節點 ===')
TOP_N_USERS = 150  # 選擇前150個最活躍的用戶

# 選擇整個網路中留言數最多的用戶（不分層級）
all_users_with_comments = [
    (user, user_stats[user]['comment_count'])
    for user in G.nodes()
    if user_stats[user]['comment_count'] > 0
]

# 按留言數排序，選擇前 N 個
all_users_sorted = sorted(all_users_with_comments, key=lambda x: x[1], reverse=True)
top_users = [user for user, count in all_users_sorted[:TOP_N_USERS]]

# 確保核心用戶一定在列表中
important_nodes = set(top_users)
important_nodes.add(core_user)

print(f'選擇前 {TOP_N_USERS} 個最活躍用戶')
print(f'實際選中: {len(important_nodes)} 個用戶（包含核心用戶）')

# 建立子圖
G_final = G.subgraph(important_nodes).copy()

# 如果核心用戶不在 G 中，手動加入到 G_final
if core_user not in G_final:
    G_final.add_node(core_user)
    print(f'手動加入核心用戶: {core_user}（無互動邊）')

# 確保所有節點都有必要的屬性
for node in G_final.nodes():
    # 設置 layer（核心用戶為 0，其他為 1）
    if node == core_user:
        G_final.nodes[node]['layer'] = 0
    else:
        G_final.nodes[node]['layer'] = 1

    # 設置 comment_count
    G_final.nodes[node]['comment_count'] = user_stats[node]['comment_count']

    # 設置情感
    if node == core_user:
        G_final.nodes[node]['dominant_sentiment'] = 'neutral'
        G_final.nodes[node]['pos_ratio'] = 0
    else:
        # 計算情感比例
        total = user_stats[node]['positive'] + user_stats[node]['negative'] + user_stats[node]['neutral']
        if total > 0:
            pos_ratio = user_stats[node]['positive'] / total
            if user_stats[node]['positive'] > 0 or user_stats[node]['negative'] > 0:
                G_final.nodes[node]['dominant_sentiment'] = 'positive' if pos_ratio > 0.5 else 'negative'
                G_final.nodes[node]['pos_ratio'] = pos_ratio * 100
            else:
                G_final.nodes[node]['dominant_sentiment'] = 'neutral'
                G_final.nodes[node]['pos_ratio'] = 0
        else:
            G_final.nodes[node]['dominant_sentiment'] = 'neutral'
            G_final.nodes[node]['pos_ratio'] = 0

# 確保邊的權重屬性
for u, v in G_final.edges():
    if 'weight' not in G_final[u][v]:
        G_final[u][v]['weight'] = G[u][v].get('weight', 1)

print(f'\n最終圖: {G_final.number_of_nodes()} 節點, {G_final.number_of_edges()} 邊')

# 過濾掉沒有邊的孤立節點（但保留核心用戶）
print('\n=== 過濾孤立節點 ===')
isolated_nodes = [node for node in G_final.nodes() if G_final.degree(node) == 0 and node != core_user]
if isolated_nodes:
    print(f'移除 {len(isolated_nodes)} 個孤立節點（無連線）')
    G_final.remove_nodes_from(isolated_nodes)
    print(f'過濾後: {G_final.number_of_nodes()} 節點, {G_final.number_of_edges()} 邊')

# 重新計算層級（基於實際的圖結構和活躍度）
print('\n=== 重新計算層級 ===')

# 先嘗試使用原始的 layer 分配
for node in G_final.nodes():
    if node == core_user:
        G_final.nodes[node]['layer'] = 0
    elif node in layers[1]:
        G_final.nodes[node]['layer'] = 1
    elif node in layers[2]:
        G_final.nodes[node]['layer'] = 2
    elif node in layers[3]:
        G_final.nodes[node]['layer'] = 3
    else:
        G_final.nodes[node]['layer'] = 1  # 默認為 layer 1

# 如果layer分布極度不均（80%以上在layer 1），且節點數量足夠，則按活躍度重新分配到3層
non_core_nodes = [n for n in G_final.nodes() if n != core_user]
layer_1_nodes = [n for n in non_core_nodes if G_final.nodes[n]['layer'] == 1]

# 計算layer 1的比例
layer_1_ratio = len(layer_1_nodes) / len(non_core_nodes) if len(non_core_nodes) > 0 else 0
min_reassign_nodes = 12

if len(non_core_nodes) >= min_reassign_nodes and layer_1_ratio >= 0.75:
    print(f'檢測到 {len(layer_1_nodes)}/{len(non_core_nodes)} ({layer_1_ratio*100:.1f}%) 節點在 layer 1，按活躍度重新分配到3層')

    # 按留言數排序
    nodes_sorted = sorted(
        non_core_nodes,
        key=lambda x: G_final.nodes[x]['comment_count'],
        reverse=True
    )

    # 均勻分配到3層
    n = len(nodes_sorted)
    layer1_count = n // 3
    layer2_count = n // 3
    layer3_count = n - layer1_count - layer2_count

    for i, node in enumerate(nodes_sorted):
        if i < layer1_count:
            G_final.nodes[node]['layer'] = 1
        elif i < layer1_count + layer2_count:
            G_final.nodes[node]['layer'] = 2
        else:
            G_final.nodes[node]['layer'] = 3

    print(f'重新分配: Layer 1: {layer1_count}, Layer 2: {layer2_count}, Layer 3: {layer3_count}')

# ===== 計算同心圓佈局 =====
print('\n=== 計算同心圓佈局 ===')
pos = {}
layer_radius = {0: 0, 1: 2.5, 2: 5.0, 3: 7.5}

for layer_num in [0, 1, 2, 3]:
    layer_nodes = [n for n in G_final.nodes() if G_final.nodes[n]['layer'] == layer_num]

    if not layer_nodes:
        continue

    radius = layer_radius[layer_num]

    if layer_num == 0:
        # 核心在中心
        pos[layer_nodes[0]] = (0, 0)
    else:
        # 按留言數排序
        layer_nodes_sorted = sorted(
            layer_nodes,
            key=lambda x: G_final.nodes[x]['comment_count'],
            reverse=True
        )

        # 均勻分布在圓周上
        for i, node in enumerate(layer_nodes_sorted):
            angle = 2 * np.pi * i / len(layer_nodes_sorted) - np.pi / 2
            x = radius * np.cos(angle)
            y = radius * np.sin(angle)
            pos[node] = (x, y)

# ===== 視覺化 =====
print('\n=== 創建視覺化 ===')

fig, ax = plt.subplots(figsize=(22, 22), facecolor='white')

# 根據情感決定顏色
def get_node_color(node, layer_num):
    if layer_num == 0:
        return '#FF0000'  # 核心：紅色

    sentiment = G_final.nodes[node].get('dominant_sentiment', 'neutral')
    if sentiment == 'positive':
        return '#4169E1'  # 正面：藍色
    else:  # negative or neutral -> 都視為負面
        return '#32CD32'  # 負面：綠色

# 繪製邊（帶方向性箭頭和粗細）
edge_weights = [G_final[u][v]['weight'] for u, v in G_final.edges()]
max_weight = max(edge_weights) if edge_weights else 1

from matplotlib.patches import FancyArrowPatch

# 計算節點半徑（用於箭頭停在邊緣）
def get_node_radius(node):
    layer = G_final.nodes[node]['layer']
    count = G_final.nodes[node]['comment_count']
    if layer == 0:
        size = 5000
    else:
        size = 500 + count * 20
    # 半徑 = sqrt(size / pi) 轉換為數據座標單位
    radius = np.sqrt(size / np.pi) / 100  # 調整比例
    return radius

for u, v in G_final.edges():
    weight = G_final[u][v]['weight']
    x1, y1 = pos[u]
    x2, y2 = pos[v]

    # 計算方向向量
    dx = x2 - x1
    dy = y2 - y1
    distance = np.sqrt(dx**2 + dy**2)

    if distance > 0:
        # 單位向量
        dx_norm = dx / distance
        dy_norm = dy / distance

        # 取得節點半徑
        radius_v = get_node_radius(v)
        radius_u = get_node_radius(u)

        # 調整起點和終點，讓箭頭停在節點邊緣
        x1_adj = x1 + dx_norm * radius_u
        y1_adj = y1 + dy_norm * radius_u
        x2_adj = x2 - dx_norm * radius_v
        y2_adj = y2 - dy_norm * radius_v
    else:
        x1_adj, y1_adj = x1, y1
        x2_adj, y2_adj = x2, y2

    # 線條粗細根據權重（調細避免重疊）
    width = 0.8 + (weight / max_weight) * 1.5  # 從 0.8 到 2.3
    alpha = 0.5 + (weight / max_weight) * 0.3  # 從 0.5 到 0.8

    # 使用 FancyArrowPatch 繪製紅色箭頭
    arrow = FancyArrowPatch(
        (x1_adj, y1_adj), (x2_adj, y2_adj),
        arrowstyle='->',  # 簡單箭頭樣式
        linewidth=width,
        edgecolor='#888888',  # 淺灰色線條
        facecolor='#FF0000',  # 紅色箭頭
        alpha=alpha,
        mutation_scale=35,  # 箭頭大小
        connectionstyle='arc3,rad=0.1',
        zorder=1
    )
    ax.add_patch(arrow)

# 繪製節點
for layer_num in [3, 2, 1, 0]:
    layer_nodes = [n for n in G_final.nodes() if G_final.nodes[n]['layer'] == layer_num]

    if not layer_nodes:
        continue

    for node in layer_nodes:
        x, y = pos[node]
        count = G_final.nodes[node]['comment_count']
        size = 5000 if layer_num == 0 else 500 + count * 20
        color = get_node_color(node, layer_num)

        # 繪製節點
        ax.scatter(
            [x], [y],
            s=[size],
            c=[color],
            edgecolors='white',
            linewidths=3,
            alpha=0.9,
            zorder=10
        )

        # 標籤
        label = f'{node}\n({count})'
        fontsize = 13 if layer_num == 0 else 9
        fontweight = 'bold' if layer_num == 0 else 'normal'

        ax.text(
            x, y, label,
            fontsize=fontsize,
            fontweight=fontweight,
            ha='center', va='center',
            bbox=dict(
                boxstyle='round,pad=0.4',
                facecolor='white',
                edgecolor=color,
                alpha=0.9,
                linewidth=2
            ),
            zorder=11
        )

ax.set_xlim(-9, 9)
ax.set_ylim(-9, 9)
ax.set_aspect('equal')
ax.axis('off')

# 移除標題和統計文字（保持圖片簡潔）

plt.tight_layout()

# 保存到 fb4 的 pic/霸團 資料夾
output_dir = '../fb4/pic/霸團'
os.makedirs(output_dir, exist_ok=True)
output_name = f'{output_dir}/{batuan_name}_回覆網路圖'
plt.savefig(f'{output_name}.png', dpi=300, bbox_inches='tight', facecolor='white')
print(f'\n已保存: {output_name}.png')

plt.close()

print('\n=== 完成 ===')
print(f'核心用戶: {core_user}')
print(f'總留言數: {len(df)}')
print(f'網路節點: {G_final.number_of_nodes()}')
print(f'網路邊: {G_final.number_of_edges()}')
print(f'Layer 0: {len([n for n in G_final.nodes() if G_final.nodes[n]["layer"] == 0])} 節點')
print(f'Layer 1: {len([n for n in G_final.nodes() if G_final.nodes[n]["layer"] == 1])} 節點')
print(f'Layer 2: {len([n for n in G_final.nodes() if G_final.nodes[n]["layer"] == 2])} 節點')
print(f'Layer 3: {len([n for n in G_final.nodes() if G_final.nodes[n]["layer"] == 3])} 節點')
