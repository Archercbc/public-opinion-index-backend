# -*- coding: utf-8 -*-
"""
從 data 資料夾計算 Modularity Q 值（過濾版本）
計算單一社群 Modularity（正負面都在同一社群，delta 都為 1）
使用無向圖公式，並建立同貼文連結
加入過濾機制：機器人用戶過濾 + 相似留言過濾
"""

import pandas as pd
import numpy as np
from scipy import sparse
from pathlib import Path
import warnings
import sys
import io
import statistics
from collections import Counter, defaultdict
import re

# 設定輸出編碼為 UTF-8（Windows 環境）
if sys.platform == 'win32':
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

warnings.filterwarnings('ignore')

# 設定路徑
data_dir = Path(r'c:\Users\User\Desktop\crawler\mod理論分析資料\modul\fb4\data')
output_csv = r'c:\Users\User\Desktop\crawler\mod理論分析資料\modul\fb4\fb_modularity_results_data_filtered.csv'


class FastSimilarityDetector:
    """快速相似留言檢測器（基於高頻詞）"""

    def __init__(self, min_keywords: int = 3, min_overlap: int = 2):
        self.min_keywords = min_keywords
        self.min_overlap = min_overlap

        # 停用詞列表
        self.stopwords = set([
            '的', '了', '在', '是', '我', '有', '和', '就', '不', '人', '都', '一',
            '一個', '上', '也', '很', '到', '說', '要', '去', '你', '會', '著', '沒有',
            '看', '好', '自己', '這', '那', '個', '們', '這個', '能', '對', '嗎', '啊',
            '呀', '呢', '吧', '哦', '喔', '啦', '欸', '嘿', '嗯', '哈', '唉', '嘛',
        ])

    def extract_keywords(self, text: str):
        """提取留言中的關鍵詞"""
        if not text or len(text) < 2:
            return set()

        # 移除標點符號和特殊字符
        text = re.sub(r'[^\w\s]', ' ', text)

        # 分詞
        words = text.split()

        # 過濾停用詞和太短的詞
        keywords = set()
        for word in words:
            word = word.strip()
            if len(word) >= 2 and word not in self.stopwords:
                keywords.add(word)

        return keywords

    def detect_similar_comments(self, comments, similarity_threshold: float = 0.5):
        """
        檢測相似留言（基於高頻詞）
        comments: [(留言內容, CSV索引, 用戶名), ...]
        返回: (需要過濾的留言索引集合, 被過濾留言的詳細資訊列表)
        """
        # 提取所有留言的關鍵詞
        comment_keywords = []
        for comment_text, csv_idx, user_name in comments:
            keywords = self.extract_keywords(comment_text)
            if len(keywords) >= self.min_keywords:
                comment_keywords.append((keywords, csv_idx, user_name, comment_text))

        # 建立關鍵詞倒排索引
        keyword_to_comments = defaultdict(list)
        for idx, (keywords, csv_idx, _, _) in enumerate(comment_keywords):
            for keyword in keywords:
                keyword_to_comments[keyword].append(idx)

        # 找出相似留言群組
        similar_groups = []
        processed = set()

        for i, (keywords_i, csv_idx_i, user_i, text_i) in enumerate(comment_keywords):
            if i in processed:
                continue

            similar_indices = []

            # 使用倒排索引找出可能相似的留言
            candidates = set()
            for keyword in keywords_i:
                candidates.update(keyword_to_comments[keyword])

            # 檢查候選留言的相似度
            for j in candidates:
                if j <= i or j in processed:
                    continue

                keywords_j, csv_idx_j, user_j, text_j = comment_keywords[j]

                # 計算關鍵詞重疊數量
                overlap = len(keywords_i & keywords_j)

                # 計算相似度（Jaccard 相似度）
                union = len(keywords_i | keywords_j)
                similarity = overlap / union if union > 0 else 0.0

                # 如果重疊數量足夠且相似度超過閾值
                if overlap >= self.min_overlap and similarity >= similarity_threshold:
                    similar_indices.append((j, similarity))
                    processed.add(j)

            if similar_indices:
                group = [i] + [idx for idx, _ in similar_indices]
                similarity_scores = {i: 1.0}
                for idx, sim in similar_indices:
                    similarity_scores[idx] = sim
                similar_groups.append((group, similarity_scores))

        # 決定要過濾的留言
        comments_to_filter = set()
        filtered_details = []

        for group, similarity_scores in similar_groups:
            # 保留每個群組中最早的
            group_sorted = sorted(group, key=lambda x: comment_keywords[x][1])
            representative_idx = group_sorted[0]
            representative_csv_idx = comment_keywords[representative_idx][1]

            for idx in group_sorted[1:]:
                _, csv_idx, user_name, comment_text = comment_keywords[idx]
                comments_to_filter.add(csv_idx)

                similarity_score = similarity_scores.get(idx, 0.0)
                filtered_details.append({
                    "用戶名": user_name,
                    "留言內容": comment_text[:100] if comment_text else "",
                    "過濾原因": f"與索引 {representative_csv_idx} 的留言相似（高頻詞重疊）",
                    "相似度": f"{similarity_score:.3f}",
                })

        return comments_to_filter, filtered_details


def detect_and_filter_spam(df):
    """
    檢測並過濾機器人或大量重複發言
    
    返回: (過濾後的 DataFrame, 過濾統計資訊)
    """
    original_len = len(df)
    
    # 步驟 1: 過濾機器人用戶（基於發言次數統計）
    user_comment_count = Counter(df['用戶'].dropna())
    
    if len(user_comment_count) == 0:
        return df, {
            'filtered_users': 0,
            'filtered_similar_comments': 0,
            'mean_comments': 0.0,
            'std_comments': 0.0,
            'threshold': 0.0
        }
    
    comment_counts = list(user_comment_count.values())
    mean_comments = statistics.mean(comment_counts)
    std_comments = statistics.stdev(comment_counts) if len(comment_counts) > 1 else 0.0
    threshold = mean_comments + 3 * std_comments
    
    spam_users = {user for user, count in user_comment_count.items() if count > threshold}
    
    # 過濾機器人用戶的留言
    df_filtered = df[~df['用戶'].isin(spam_users)].copy()
    
    filtered_users_count = len(spam_users)
    print(f'  過濾機器人用戶: {filtered_users_count} 個（閾值: {threshold:.2f}）')
    
    # 步驟 2: 過濾相似留言
    similarity_detector = FastSimilarityDetector(min_keywords=3, min_overlap=2)
    
    comments_with_info = []
    for idx, row in df_filtered.iterrows():
        comment_text = str(row.get('留言內容', '')).strip()
        user_name = str(row.get('用戶', '')).strip()
        
        if not comment_text or len(comment_text) < 2:
            continue
        
        comments_with_info.append((comment_text, idx, user_name))
    
    similar_comments_to_filter, _ = similarity_detector.detect_similar_comments(
        comments_with_info,
        similarity_threshold=0.5
    )
    
    # 過濾相似留言
    df_filtered = df_filtered[~df_filtered.index.isin(similar_comments_to_filter)].copy()
    
    filtered_similar_count = len(similar_comments_to_filter)
    print(f'  過濾相似留言: {filtered_similar_count} 條')
    print(f'  過濾後資料: {len(df_filtered):,} 筆（過濾率: {(original_len - len(df_filtered)) / original_len * 100:.1f}%）')
    
    filter_stats = {
        'filtered_users': filtered_users_count,
        'filtered_similar_comments': filtered_similar_count,
        'mean_comments': mean_comments,
        'std_comments': std_comments,
        'threshold': threshold
    }
    
    return df_filtered, filter_stats


def calculate_modularity(csv_files):
    """
    計算 Modularity Q 值（單一社群：正負面都在同一社群，delta 都為 1，過濾版本）

    參數:
        csv_files: CSV 檔案列表

    返回:
        結果 DataFrame
    """
    results = []

    total_files = len(csv_files)

    for idx, csv_file in enumerate(csv_files, start=1):
        legislator_name = csv_file.stem
        print(f'\n[{idx}/{total_files}] 處理立委: {legislator_name}')

        # 讀取 CSV
        try:
            df = pd.read_csv(csv_file, encoding='utf-8-sig')
        except:
            try:
                df = pd.read_csv(csv_file, encoding='big5')
            except:
                print(f'  ❌ 無法讀取檔案: {csv_file}')
                continue

        original_len = len(df)
        print(f'  原始總資料: {original_len:,} 筆')

        if original_len == 0:
            print(f'  ⚠️ 沒有可用資料')
            continue

        # 過濾資料
        df, filter_stats = detect_and_filter_spam(df)
        
        if len(df) == 0:
            print(f'  ⚠️ 過濾後沒有可用資料')
            continue

        # 建立互動網路
        df['上文用戶'] = df['上文用戶'].fillna(legislator_name)

        # 移除自我互動
        df = df[df['用戶'] != df['上文用戶']].copy()

        if len(df) == 0:
            print(f'  ⚠️ 過濾自我互動後沒有可用資料')
            continue

        # 收集所有節點
        all_nodes = set(df['用戶'].unique()) | set(df['上文用戶'].unique())
        node_list = sorted(list(all_nodes))
        node_to_idx = {node: idx for idx, node in enumerate(node_list)}
        n = len(node_list)

        if n < 2:
            print(f'  ⚠️ 節點數不足')
            continue

        print(f'  節點數: {n:,}')

        # 建立鄰接矩陣（無向圖，對稱矩陣）
        edge_dict = {}

        # 1. 建立回覆關係邊（無向）
        for _, row in df.iterrows():
            sender = row['用戶']
            receiver = row['上文用戶']

            if sender in node_to_idx and receiver in node_to_idx:
                i = node_to_idx[sender]
                j = node_to_idx[receiver]
                if i > j:
                    i, j = j, i
                edge_key = (i, j)
                edge_dict[edge_key] = edge_dict.get(edge_key, 0) + 1

        # 2. 建立同貼文連結
        title_to_users = {}
        for _, row in df.iterrows():
            user = row['用戶']
            title = str(row.get('標題', '')).strip()
            if user in node_to_idx and title:
                if title not in title_to_users:
                    title_to_users[title] = set()
                title_to_users[title].add(user)

        for title, users in title_to_users.items():
            users_list = [node_to_idx[u] for u in users if u in node_to_idx]
            if len(users_list) >= 2:
                for i in range(len(users_list)):
                    for j in range(i + 1, len(users_list)):
                        u1, u2 = users_list[i], users_list[j]
                        if u1 > u2:
                            u1, u2 = u2, u1
                        edge_key = (u1, u2)
                        edge_dict[edge_key] = edge_dict.get(edge_key, 0) + 1

        if len(edge_dict) == 0:
            print(f'  ⚠️ 沒有有效互動')
            continue

        # 建立對稱的稀疏矩陣（無向圖）
        row_indices = []
        col_indices = []
        data_values = []

        for (i, j), weight in edge_dict.items():
            row_indices.append(i)
            col_indices.append(j)
            data_values.append(weight)
            if i != j:
                row_indices.append(j)
                col_indices.append(i)
                data_values.append(weight)

        A = sparse.csr_matrix((data_values, (row_indices, col_indices)), shape=(n, n))

        # 計算度數（無向圖）
        k = np.array(A.sum(axis=1)).flatten()
        m = A.sum() / 2

        print(f'  總邊數 m: {m:,.0f} (無向圖)')

        # 根據情感標籤劃分社群
        user_sentiment = {}
        for _, row in df.iterrows():
            user = row['用戶']
            sentiment = row['情感標籤']
            if pd.notna(sentiment) and sentiment != '':
                if user not in user_sentiment:
                    user_sentiment[user] = []
                user_sentiment[user].append(sentiment)

        user_final_sentiment = {}
        for user, sentiments in user_sentiment.items():
            if sentiments:
                most_common = max(set(sentiments), key=sentiments.count)
                user_final_sentiment[user] = most_common

        communities = np.full(n, 2, dtype=int)

        for idx, node in enumerate(node_list):
            if node == legislator_name:
                communities[idx] = 1
            elif node in user_final_sentiment:
                sentiment = user_final_sentiment[node]
                if sentiment == 'POSITIVE':
                    communities[idx] = 1
                elif sentiment == 'NEGATIVE':
                    communities[idx] = 0

        positive_count = np.sum(communities == 1)
        negative_count = np.sum(communities == 0)
        other_count = np.sum(communities == 2)

        print(f'  正面社群: {positive_count:,} 用戶')
        print(f'  負面社群: {negative_count:,} 用戶')
        print(f'  其他/未知: {other_count:,} 用戶')

        # 計算 Modularity Q 值（單一社群：正負面都在同一社群，delta 都為 1）
        Q = 0.0

        if m > 0:
            valid_mask = (communities == 0) | (communities == 1)
            
            if valid_mask.sum() < 2:
                print(f'  ⚠️ 有效社群節點數不足，無法計算 Q 值')
                Q = 0.0
            else:
                A_valid = A[valid_mask][:, valid_mask]
                k_valid = k[valid_mask]
                m_valid = A_valid.sum() / 2
                
                if m_valid == 0:
                    Q = 0.0
                else:
                    q_sum = 0.0
                    A_valid_coo = A_valid.tocoo()
                    
                    for idx in range(len(A_valid_coo.data)):
                        i = A_valid_coo.row[idx]
                        j = A_valid_coo.col[idx]
                        weight = A_valid_coo.data[idx]
                        
                        if i > j:
                            continue
                        
                        # 所有用戶都在同一社群，delta 都為 1
                        delta = 1.0
                        
                        expected = (k_valid[i] * k_valid[j]) / (2 * m_valid) if m_valid > 0 else 0.0
                        q_sum += (weight - expected) * delta
                    
                    Q = q_sum / (2 * m_valid) if m_valid > 0 else 0.0

        print(f'  Q 值: {Q:.6f}')

        # 計算統計
        total_comments = len(df)
        avg_comments_per_user = total_comments / n if n > 0 else 0

        total_classified = positive_count + negative_count
        if total_classified > 0:
            positive_ratio = f'{positive_count / total_classified * 100:.2f}%'
            negative_ratio = f'{negative_count / total_classified * 100:.2f}%'
        else:
            positive_ratio = '0.00%'
            negative_ratio = '0.00%'

        # 計算過濾率
        comment_filter_rate = f'{((original_len - total_comments) / original_len * 100):.2f}%' if original_len > 0 else '0.00%'

        # 儲存結果
        result = {
            '立委': legislator_name,
            'Q值': Q,
            '總用戶數': n,
            '正面社群用戶數': positive_count,
            '負面社群用戶數': negative_count,
            '正面社群佔比': positive_ratio,
            '負面社群佔比': negative_ratio,
            '留言總數': total_comments,
            '平均留言數': round(avg_comments_per_user, 2),
            '過濾用戶數': filter_stats['filtered_users'],
            '過濾相似留言數': filter_stats['filtered_similar_comments'],
            '留言過濾率': comment_filter_rate
        }

        results.append(result)

    return pd.DataFrame(results)

# 獲取所有 CSV 檔案
csv_files = list(data_dir.glob('*.csv'))
print(f'找到 {len(csv_files)} 個 CSV 檔案')

# 計算 Q 值（過濾版本）
print('\n' + '=' * 80)
print('計算單一社群 Modularity Q 值（正負面都在同一社群，delta 都為 1，過濾版本）')
print('=' * 80)
df_results = calculate_modularity(csv_files)
df_results = df_results.sort_values('Q值', ascending=False)
df_results.to_csv(output_csv, index=False, encoding='utf-8-sig')
print(f'\n結果已儲存: {output_csv}')

# 顯示統計摘要
print('\n' + '=' * 80)
print('統計摘要')
print('=' * 80)
print(f'  平均 Q 值: {df_results["Q值"].mean():.6f}')
print(f'  最大 Q 值: {df_results["Q值"].max():.6f}')
print(f'  最小 Q 值: {df_results["Q值"].min():.6f}')
print(f'  總立委數: {len(df_results)}')

print('\n完成！')

