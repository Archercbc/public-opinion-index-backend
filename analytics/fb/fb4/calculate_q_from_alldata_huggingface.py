# -*- coding: utf-8 -*-
"""
從 data_from_alldata 資料夾計算 Modularity Q 值
使用 Hugging Face Sentence Transformers 進行語義相似度檢測
計算過濾版本和未過濾版本的 Q 值
"""

import pandas as pd
import numpy as np
from scipy import sparse
from pathlib import Path
from collections import defaultdict, Counter
import statistics
import warnings
import logging

warnings.filterwarnings('ignore')

# 設定 logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

# 設定路徑
data_dir = Path(r'c:\Users\User\Desktop\crawler\mod理論分析資料\modul\fb4\data_from_alldata')
output_csv_unfiltered = r'c:\Users\User\Desktop\crawler\mod理論分析資料\modul\fb4\fb_modularity_results_alldata_unfiltered.csv'
output_csv_filtered = r'c:\Users\User\Desktop\crawler\mod理論分析資料\modul\fb4\fb_modularity_results_alldata_filtered_huggingface.csv'

# 嘗試載入 Sentence Transformers
HAS_SENTENCE_TRANSFORMERS = False
HAS_TFIDF_FALLBACK = False

try:
    from sentence_transformers import SentenceTransformer
    from sklearn.metrics.pairwise import cosine_similarity
    HAS_SENTENCE_TRANSFORMERS = True
    logger.info("✓ sentence-transformers 載入成功")
except (ImportError, OSError) as e:
    logger.warning(f"sentence-transformers 載入失敗: {e}")
    logger.warning("將嘗試使用 TF-IDF 備用方案")

# 備用方案：TF-IDF
if not HAS_SENTENCE_TRANSFORMERS:
    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity
        HAS_TFIDF_FALLBACK = True
        logger.info("✓ TF-IDF 備用方案載入成功")
    except ImportError:
        logger.error("❌ scikit-learn 未安裝，無法進行相似度檢測")
        raise RuntimeError("需要安裝 sentence-transformers 或 scikit-learn")


def detect_bot_users(df):
    """檢測機器人用戶（基於統計閾值）"""
    user_comment_count = Counter(df['用戶'].dropna())

    if len(user_comment_count) == 0:
        return set(), {}

    comment_counts = list(user_comment_count.values())
    mean_comments = statistics.mean(comment_counts)
    std_comments = statistics.stdev(comment_counts) if len(comment_counts) > 1 else 0.0
    threshold = mean_comments + 3 * std_comments

    bot_users = {user for user, count in user_comment_count.items() if count > threshold}

    stats = {
        'mean': mean_comments,
        'std': std_comments,
        'threshold': threshold,
        'bot_count': len(bot_users),
    }

    return bot_users, stats


def detect_similar_comments_semantic(df, similarity_model, similarity_method, similarity_threshold=0.85):
    """
    使用語義相似度檢測相似留言

    參數:
        df: DataFrame
        similarity_model: 相似度模型（SentenceTransformer 或 TfidfVectorizer）
        similarity_method: 'sentence_transformers' 或 'tfidf'
        similarity_threshold: 相似度閾值（0-1）

    返回:
        需要過濾的索引集合
    """
    # 收集所有留言
    comments_with_info = []
    for idx, row in df.iterrows():
        comment_text = str(row.get('留言內容', '')).strip()
        if comment_text and len(comment_text) >= 2:
            comments_with_info.append((comment_text, idx))

    if len(comments_with_info) < 2:
        return set()

    logger.info(f'  開始語義相似度檢測（方法: {similarity_method}），共 {len(comments_with_info)} 條留言')

    # 提取留言文本
    comment_texts = [info[0] for info in comments_with_info]

    # 計算向量
    try:
        if similarity_method == 'sentence_transformers':
            # 使用 Hugging Face Sentence Transformers
            logger.info(f'  正在計算語義向量...')
            embeddings = similarity_model.encode(
                comment_texts,
                show_progress_bar=False,
                batch_size=64,
                convert_to_numpy=True
            )
            logger.info(f'  語義向量計算完成，維度: {embeddings.shape}')
        elif similarity_method == 'tfidf':
            # 使用 TF-IDF
            logger.info(f'  正在計算 TF-IDF 向量...')
            embeddings = similarity_model.fit_transform(comment_texts)
            logger.info(f'  TF-IDF 向量計算完成，維度: {embeddings.shape}')
        else:
            logger.warning(f'  未知的相似度方法: {similarity_method}')
            return set()
    except Exception as e:
        logger.warning(f'  計算向量失敗: {e}')
        return set()

    # 檢查數據集大小，決定是否使用批次模式
    n_comments = len(comments_with_info)
    estimated_memory_gb = (n_comments * n_comments * 8) / (1024 ** 3)
    USE_BATCH_MODE = estimated_memory_gb > 5  # 超過 5GB 使用批次模式

    # 找出相似留言
    similar_groups = []
    processed = set()

    if USE_BATCH_MODE:
        logger.info(f'  使用批次模式（避免記憶體不足）')
        # 批次計算
        for i in range(n_comments):
            if i in processed:
                continue

            if i % 500 == 0 and i > 0:
                logger.info(f'  進度: {i}/{n_comments} ({i/n_comments*100:.1f}%)')

            similar_indices = []
            embedding_i = embeddings[i:i+1]

            # 批次計算相似度
            BATCH_SIZE = 1000
            for batch_start in range(i + 1, n_comments, BATCH_SIZE):
                batch_end = min(batch_start + BATCH_SIZE, n_comments)
                batch_embeddings = embeddings[batch_start:batch_end]

                batch_similarities = cosine_similarity(embedding_i, batch_embeddings)
                if hasattr(batch_similarities, 'toarray'):
                    batch_similarities = batch_similarities.toarray()[0]
                else:
                    batch_similarities = batch_similarities[0]

                for local_idx, j in enumerate(range(batch_start, batch_end)):
                    similarity_score = batch_similarities[local_idx]
                    if similarity_score >= similarity_threshold:
                        similar_indices.append(j)
                        processed.add(j)

            if similar_indices:
                similar_groups.append([i] + similar_indices)
    else:
        logger.info(f'  計算完整相似度矩陣...')
        similarity_matrix = cosine_similarity(embeddings)
        if hasattr(similarity_matrix, 'toarray'):
            similarity_matrix = similarity_matrix.toarray()
        logger.info(f'  相似度矩陣計算完成')

        for i in range(n_comments):
            if i in processed:
                continue

            if i % 500 == 0 and i > 0:
                logger.info(f'  進度: {i}/{n_comments} ({i/n_comments*100:.1f}%)')

            similar_indices = []
            for j in range(i + 1, n_comments):
                if similarity_matrix[i, j] >= similarity_threshold:
                    similar_indices.append(j)
                    processed.add(j)

            if similar_indices:
                similar_groups.append([i] + similar_indices)

    logger.info(f'  發現 {len(similar_groups)} 個相似群組')

    # 決定要過濾的留言（保留每組最早的）
    comments_to_filter = set()
    for group in similar_groups:
        group_sorted = sorted(group, key=lambda x: comments_with_info[x][1])
        for idx in group_sorted[1:]:
            _, original_idx = comments_with_info[idx]
            comments_to_filter.add(original_idx)

    logger.info(f'  過濾 {len(comments_to_filter)} 條相似留言')
    return comments_to_filter


def calculate_modularity(csv_files, filter_data=False, similarity_model=None, similarity_method=None):
    """
    計算 Modularity Q 值
    """
    results = []

    for csv_file in csv_files:
        legislator_name = csv_file.stem
        logger.info(f'\n處理立委: {legislator_name}')

        # 讀取 CSV
        try:
            df = pd.read_csv(csv_file, encoding='utf-8-sig')
        except:
            try:
                df = pd.read_csv(csv_file, encoding='big5')
            except:
                logger.error(f'  ❌ 無法讀取檔案: {csv_file}')
                continue

        logger.info(f'  原始總資料: {len(df):,} 筆')
        original_len = len(df)

        # 過濾資料
        filtered_users_count = 0
        filtered_comments_count = 0

        if filter_data and similarity_model:
            # 步驟 1: 檢測並過濾機器人用戶
            bot_users, bot_stats = detect_bot_users(df)
            if bot_users:
                logger.info(f'  機器人檢測: 平均={bot_stats["mean"]:.2f}, 標準差={bot_stats["std"]:.2f}, 閾值={bot_stats["threshold"]:.2f}')
                logger.info(f'  過濾機器人用戶: {len(bot_users)} 個')
                filtered_users_count = len(bot_users)

                bot_mask = df['用戶'].isin(bot_users)
                df = df[~bot_mask].copy()
                logger.info(f'  過濾後剩餘: {len(df):,} 筆')

            # 步驟 2: 檢測相似留言（使用語義相似度）
            similar_to_filter = detect_similar_comments_semantic(
                df,
                similarity_model,
                similarity_method,
                similarity_threshold=0.85
            )

            if similar_to_filter:
                filtered_comments_count = len(similar_to_filter)
                df = df.drop(index=list(similar_to_filter)).copy()
                logger.info(f'  過濾相似留言後剩餘: {len(df):,} 筆')

        if len(df) == 0:
            logger.warning(f'  ⚠️  沒有可用資料')
            continue

        # 建立互動網路
        df['上文用戶'] = df['上文用戶'].fillna(legislator_name)
        df = df[df['用戶'] != df['上文用戶']].copy()

        # 收集所有節點
        all_nodes = set(df['用戶'].unique()) | set(df['上文用戶'].unique())
        node_list = sorted(list(all_nodes))
        node_to_idx = {node: idx for idx, node in enumerate(node_list)}
        n = len(node_list)

        if n < 2:
            logger.warning(f'  ⚠️  節點數不足')
            continue

        logger.info(f'  節點數: {n:,}')

        # 建立鄰接矩陣
        row_indices = []
        col_indices = []
        data_values = []

        for _, row in df.iterrows():
            sender = row['用戶']
            receiver = row['上文用戶']

            if sender in node_to_idx and receiver in node_to_idx:
                i = node_to_idx[sender]
                j = node_to_idx[receiver]
                row_indices.append(i)
                col_indices.append(j)
                data_values.append(1)

        if len(data_values) == 0:
            logger.warning(f'  ⚠️  沒有有效互動')
            continue

        A = sparse.csr_matrix((data_values, (row_indices, col_indices)), shape=(n, n))

        k_out = np.array(A.sum(axis=1)).flatten()
        k_in = np.array(A.sum(axis=0)).flatten()
        m = A.sum()

        logger.info(f'  總邊數 m: {m:,.0f}')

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

        logger.info(f'  正面社群: {positive_count:,} 用戶')
        logger.info(f'  負面社群: {negative_count:,} 用戶')
        logger.info(f'  其他/未知: {other_count:,} 用戶')

        # 計算 Q 值
        Q = 0.0
        if m > 0:
            for c in [0, 1]:
                mask_c = (communities == c)
                if mask_c.sum() == 0:
                    continue

                A_c = A[mask_c][:, mask_c]
                e_cc = A_c.sum()

                k_out_c = k_out[mask_c].sum()
                k_in_c = k_in[mask_c].sum()
                a_c = (k_out_c * k_in_c) / (m * m)

                Q += (e_cc / m) - a_c

        logger.info(f'  Q 值: {Q:.6f}')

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

        result = {
            '立委': legislator_name,
            'Q值': Q,
            '總用戶數': n,
            '正面社群用戶數': positive_count,
            '負面社群用戶數': negative_count,
            '其他/未知用戶數': other_count,
            '正面社群佔比': positive_ratio,
            '負面社群佔比': negative_ratio,
            '留言總數': total_comments,
            '平均留言數': round(avg_comments_per_user, 2)
        }

        if filter_data:
            result['過濾用戶數'] = filtered_users_count
            result['過濾留言數'] = filtered_comments_count
            total_filtered = filtered_comments_count + (original_len - len(df) - filtered_comments_count)
            result['留言過濾率'] = f'{(total_filtered / original_len * 100):.2f}%' if original_len > 0 else '0.00%'

        results.append(result)

    return pd.DataFrame(results)


# 獲取所有 CSV 檔案
csv_files = list(data_dir.glob('*.csv'))
logger.info(f'找到 {len(csv_files)} 個 CSV 檔案')

# 計算未過濾版本
logger.info('\n' + '=' * 80)
logger.info('計算未過濾版本 Q 值')
logger.info('=' * 80)
df_unfiltered = calculate_modularity(csv_files, filter_data=False)
df_unfiltered = df_unfiltered.sort_values('Q值', ascending=False)
df_unfiltered.to_csv(output_csv_unfiltered, index=False, encoding='utf-8-sig')
logger.info(f'\n未過濾版本結果已儲存: {output_csv_unfiltered}')

# 載入相似度模型
logger.info('\n' + '=' * 80)
logger.info('載入語義相似度模型...')
logger.info('=' * 80)

similarity_model = None
similarity_method = None

if HAS_SENTENCE_TRANSFORMERS:
    try:
        logger.info('載入 Hugging Face Sentence Transformers 模型...')
        import torch
        device = 'cuda' if torch.cuda.is_available() else 'cpu'
        logger.info(f'  使用設備: {device}')
        similarity_model = SentenceTransformer('paraphrase-multilingual-MiniLM-L12-v2', device=device)
        similarity_method = 'sentence_transformers'
        logger.info('✓ Sentence Transformers 模型載入成功（語義相似度）')
    except Exception as e:
        logger.warning(f'Sentence Transformers 載入失敗: {e}')
        logger.warning('將使用 TF-IDF 備用方案')

if not similarity_model and HAS_TFIDF_FALLBACK:
    logger.info('使用 TF-IDF 備用方案...')
    similarity_model = TfidfVectorizer(
        max_features=5000,
        ngram_range=(1, 2),
        min_df=1,
        max_df=0.95
    )
    similarity_method = 'tfidf'
    logger.info('✓ TF-IDF 模型初始化成功（詞彙相似度）')

# 計算過濾版本（使用語義相似度）
logger.info('\n' + '=' * 80)
logger.info(f'計算過濾版本 Q 值（使用 {similarity_method} 語義相似度檢測）')
logger.info('=' * 80)
df_filtered = calculate_modularity(csv_files, filter_data=True, similarity_model=similarity_model, similarity_method=similarity_method)
df_filtered = df_filtered.sort_values('Q值', ascending=False)
df_filtered.to_csv(output_csv_filtered, index=False, encoding='utf-8-sig')
logger.info(f'\n過濾版本結果已儲存: {output_csv_filtered}')

# 顯示統計摘要
logger.info('\n' + '=' * 80)
logger.info('統計摘要')
logger.info('=' * 80)
logger.info(f'\n未過濾版本:')
logger.info(f'  平均 Q 值: {df_unfiltered["Q值"].mean():.6f}')
logger.info(f'  最大 Q 值: {df_unfiltered["Q值"].max():.6f}')
logger.info(f'  最小 Q 值: {df_unfiltered["Q值"].min():.6f}')

logger.info(f'\n過濾版本（{similarity_method}）:')
logger.info(f'  平均 Q 值: {df_filtered["Q值"].mean():.6f}')
logger.info(f'  最大 Q 值: {df_filtered["Q值"].max():.6f}')
logger.info(f'  最小 Q 值: {df_filtered["Q值"].min():.6f}')

logger.info('\n完成！')
