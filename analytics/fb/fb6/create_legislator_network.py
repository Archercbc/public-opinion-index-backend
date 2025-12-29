# -*- coding: utf-8 -*-
"""
生成立委抱團網路圖（同心圓版，無虛線）
適用於任何立委的資料
"""

import pandas as pd
import networkx as nx
import matplotlib.pyplot as plt
import numpy as np
import sys
import matplotlib
matplotlib.rcParams['font.sans-serif'] = ['Microsoft JhengHei']
matplotlib.rcParams['axes.unicode_minus'] = False

# 從命令行參數獲取立委名稱
if len(sys.argv) > 1:
    legislator_name = sys.argv[1]
else:
    legislator_name = '羅智強'  # 預設

data_source = 'data_from_alldata_enriched'  # 預設資料來源

print(f'=== Creating network for {legislator_name} ===')
print(f'Data source: {data_source}')

# 讀取資料
data_file = f'{data_source}/{legislator_name}.csv'
print(f'\nLoading data from {data_file}...')

try:
    df = pd.read_csv(data_file, encoding='utf-8-sig')
    print(f'Total comments: {len(df)}')
except FileNotFoundError:
    print(f'Error: File not found - {data_file}')
    sys.exit(1)

# 清理資料
df['用戶'] = df['用戶'].fillna('').astype(str).str.strip()
df['上文用戶'] = df['上文用戶'].fillna('').astype(str).str.strip()
df['情感標籤'] = df['情感標籤'].fillna('').astype(str).str.strip().str.upper()

# 移除空白用戶
df = df[df['用戶'] != '']
print(f'Valid comments: {len(df)}')

# ===== 建立回覆網路 =====
print('\n=== Building reply network ===')

from collections import defaultdict

# 統計每個用戶的資訊
user_stats = defaultdict(lambda: {
    'comment_count': 0,
    'positive': 0,
    'negative': 0,
    'neutral': 0,
})

G = nx.DiGraph()

for idx, row in df.iterrows():
    user = row['用戶']
    parent_user = row['上文用戶']
    sentiment = row['情感標籤']

    # 統計用戶資訊
    user_stats[user]['comment_count'] += 1
    if sentiment == 'POSITIVE':
        user_stats[user]['positive'] += 1
    elif sentiment == 'NEGATIVE':
        user_stats[user]['negative'] += 1
    else:
        user_stats[user]['neutral'] += 1

    # 如果有回覆關係
    if parent_user and parent_user != '':
        if G.has_edge(user, parent_user):
            G[user][parent_user]['weight'] += 1
        else:
            G.add_edge(user, parent_user, weight=1)

print(f'Network - Nodes: {G.number_of_nodes()}, Edges: {G.number_of_edges()}')

# 為節點添加屬性
for node in G.nodes():
    stats = user_stats[node]
    G.nodes[node]['comment_count'] = stats['comment_count']
    G.nodes[node]['positive'] = stats['positive']
    G.nodes[node]['negative'] = stats['negative']

    # 計算主要情感
    total = stats['positive'] + stats['negative']
    if total > 0:
        pos_ratio = stats['positive'] / total
        G.nodes[node]['dominant_sentiment'] = 'positive' if pos_ratio > 0.5 else 'negative'
        G.nodes[node]['pos_ratio'] = pos_ratio * 100
    else:
        G.nodes[node]['dominant_sentiment'] = 'neutral'
        G.nodes[node]['pos_ratio'] = 0

# ===== 找出核心用戶（"立委"本人或主要發言者）=====
print('\n=== Finding core user ===')

# 找出留言數最多的用戶作為核心
top_users = sorted(user_stats.items(), key=lambda x: x[1]['comment_count'], reverse=True)
core_user = top_users[0][0]
print(f'Core user: {core_user} ({user_stats[core_user]["comment_count"]} comments)')

# 如果核心用戶不在網路中（沒有回覆關係），添加它
if core_user not in G.nodes():
    G.add_node(core_user)
    stats = user_stats[core_user]
    G.nodes[core_user]['comment_count'] = stats['comment_count']
    G.nodes[core_user]['positive'] = stats['positive']
    G.nodes[core_user]['negative'] = stats['negative']
    total = stats['positive'] + stats['negative']
    if total > 0:
        pos_ratio = stats['positive'] / total
        G.nodes[core_user]['dominant_sentiment'] = 'positive' if pos_ratio > 0.5 else 'negative'
        G.nodes[core_user]['pos_ratio'] = pos_ratio * 100
    else:
        G.nodes[core_user]['dominant_sentiment'] = 'neutral'
        G.nodes[core_user]['pos_ratio'] = 0

# ===== 計算層級 =====
print('\n=== Calculating layers ===')

layers = {0: {core_user}}

# Layer 1: 直接回覆核心用戶的人
if core_user in G.nodes():
    layer1 = set(G.predecessors(core_user))
    layers[1] = layer1
    print(f'Layer 1: {len(layer1)} users')

    # Layer 2: 回覆 Layer 1 的人
    layer2 = set()
    for user in layers[1]:
        layer2.update(G.predecessors(user))
    layers[2] = layer2 - layers[1] - layers[0]
    print(f'Layer 2: {len(layers[2])} users')

    # Layer 3: 回覆 Layer 2 的人
    layer3 = set()
    for user in layers[2]:
        layer3.update(G.predecessors(user))
    layers[3] = layer3 - layers[2] - layers[1] - layers[0]
    print(f'Layer 3: {len(layers[3])} users')
else:
    layers[1] = set()
    layers[2] = set()
    layers[3] = set()

# 為節點添加層級屬性
for layer_num, layer_users in layers.items():
    for user in layer_users:
        if user in G.nodes():
            G.nodes[user]['layer'] = layer_num

# ===== 篩選重要節點 =====
MIN_EDGE_WEIGHT = 2
TOP_N_PER_LAYER = 25

print(f'\n=== Filtering important nodes ===')
print(f'Min edge weight: {MIN_EDGE_WEIGHT}')
print(f'Top N per layer: {TOP_N_PER_LAYER}')

# 先過濾邊
edges_to_keep = [(u, v) for u, v, d in G.edges(data=True) if d['weight'] >= MIN_EDGE_WEIGHT]
G_filtered = nx.DiGraph()
G_filtered.add_edges_from(edges_to_keep)

# 複製節點屬性
for node in G_filtered.nodes():
    for attr, value in G.nodes[node].items():
        G_filtered.nodes[node][attr] = value

print(f'After edge filter: {G_filtered.number_of_nodes()} nodes, {G_filtered.number_of_edges()} edges')

# 找出連通的節點
G_undirected = G_filtered.to_undirected()
if core_user in G_undirected:
    connected_nodes = nx.node_connected_component(G_undirected, core_user)
else:
    connected_nodes = set([core_user])

print(f'Connected to core: {len(connected_nodes)} nodes')

# 每層選擇最活躍的用戶
important_nodes = set()

for layer_num in [0, 1, 2, 3]:
    layer_nodes = [n for n in connected_nodes if G_filtered.nodes.get(n, {}).get('layer') == layer_num]

    if layer_num == 0:
        important_nodes.add(core_user)
    else:
        # 按留言數排序
        layer_nodes_sorted = sorted(
            layer_nodes,
            key=lambda n: G_filtered.nodes.get(n, {}).get('comment_count', 0),
            reverse=True
        )
        top = layer_nodes_sorted[:TOP_N_PER_LAYER]
        important_nodes.update(top)
        print(f'Layer {layer_num}: {len(top)} users selected')

# 建立子圖
G_final = G_filtered.subgraph(important_nodes).copy()

# 複製邊的權重屬性
for u, v in G_final.edges():
    if 'weight' not in G_final[u][v]:
        G_final[u][v]['weight'] = G_filtered[u][v].get('weight', 1)

# 移除孤立節點
isolated = list(nx.isolates(G_final.to_undirected()))
for node in isolated:
    if node != core_user:
        G_final.remove_node(node)
        important_nodes.remove(node)

print(f'\nFinal graph: {G_final.number_of_nodes()} nodes, {G_final.number_of_edges()} edges')

# ===== 計算同心圓布局 =====
print('\n=== Calculating circular layout ===')

pos = {}
layer_radius = {0: 0, 1: 2.5, 2: 5.0, 3: 7.5}

for layer_num in [0, 1, 2, 3]:
    layer_nodes = [n for n in G_final.nodes() if G_final.nodes[n].get('layer') == layer_num]

    if not layer_nodes:
        continue

    radius = layer_radius[layer_num]

    if layer_num == 0:
        pos[layer_nodes[0]] = (0, 0)
    else:
        # 按留言數排序
        layer_nodes_sorted = sorted(
            layer_nodes,
            key=lambda n: G_final.nodes[n]['comment_count'],
            reverse=True
        )

        for i, node in enumerate(layer_nodes_sorted):
            angle = 2 * np.pi * i / len(layer_nodes_sorted) - np.pi / 2
            x = radius * np.cos(angle)
            y = radius * np.sin(angle)
            pos[node] = (x, y)

# ===== 繪圖 =====
print('\n=== Creating visualization ===')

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

# 獲取情感標籤文字
def get_sentiment_label(node, layer_num):
    if layer_num == 0:
        return ''

    sentiment = G_final.nodes[node].get('dominant_sentiment', 'neutral')
    pos_ratio = G_final.nodes[node].get('pos_ratio', 0)

    if sentiment == 'positive':
        return f'正面 {pos_ratio:.0f}%'
    else:
        return f'負面 {100-pos_ratio:.0f}%'

# 繪製邊（不繪製虛線圓）
edge_weights = [G_final[u][v]['weight'] for u, v in G_final.edges()]
max_weight = max(edge_weights) if edge_weights else 1

for u, v in G_final.edges():
    weight = G_final[u][v]['weight']
    x1, y1 = pos[u]
    x2, y2 = pos[v]

    width = 0.5 + (weight / max_weight) * 2.5
    alpha = 0.3 + (weight / max_weight) * 0.5

    ax.annotate('',
                xy=(x2, y2),
                xytext=(x1, y1),
                arrowprops=dict(
                    arrowstyle='->',
                    lw=width,
                    alpha=alpha,
                    color='gray',
                    connectionstyle='arc3,rad=0.1'
                ))

# 繪製節點
for layer_num in [3, 2, 1, 0]:
    layer_nodes = [n for n in G_final.nodes() if G_final.nodes[n].get('layer') == layer_num]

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

# 標題
title = f'{legislator_name} 回覆網路圖（同心圓擴散版）\n'
title += f'中心：{core_user[:20]}... → 小圓：直接回覆 → 中圓：二層回覆 → 大圓：三層回覆'
ax.set_title(title, fontsize=20, fontweight='bold', pad=30)

# 圖例
from matplotlib.patches import Patch
legend_elements = [
    Patch(facecolor='#FF0000', label=f'{core_user[:15]}...（核心）'),
    Patch(facecolor='#4169E1', label='正面情感用戶'),
    Patch(facecolor='#32CD32', label='負面情感用戶'),
]

ax.legend(handles=legend_elements, loc='upper right', fontsize=12, framealpha=0.9)

# 統計
stats_text = f'總用戶: {G_final.number_of_nodes()} | 回覆關係: {G_final.number_of_edges()} | 節點大小=留言數 | 箭頭粗細=回覆次數'
ax.text(0.5, 0.02, stats_text, transform=ax.transAxes, fontsize=11, ha='center',
        bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8))

plt.tight_layout()

# 保存
output_name = f'{legislator_name}_回覆網路圖_同心圓版'
plt.savefig(f'{output_name}.jpg', dpi=300, bbox_inches='tight', facecolor='white')
print(f'\nSaved: {output_name}.jpg')

plt.savefig(f'{output_name}.png', dpi=300, bbox_inches='tight', facecolor='white')
print(f'Saved: {output_name}.png')

print('\n=== Summary ===')
print(f'Core user: {core_user}')
print(f'Total comments: {len(df)}')
print(f'Network nodes: {G_final.number_of_nodes()}')
print(f'Network edges: {G_final.number_of_edges()}')

for layer in [0, 1, 2, 3]:
    count = len([n for n in G_final.nodes() if G_final.nodes[n].get('layer') == layer])
    if count > 0:
        print(f'Layer {layer}: {count} nodes')

print('\n=== Done! ===')
