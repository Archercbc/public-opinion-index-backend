#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
文本相似度演算法對決：BERT (Deep Learning) vs TF-IDF (Statistical)

測試目標：
1. 準確度比較：TF-IDF 能否抓出與 BERT 相同的相似留言？
2. 速度比較：兩者在處理大量留言時的效能差異。
"""

import sys
import time
import numpy as np
from sklearn.metrics.pairwise import cosine_similarity, linear_kernel
from sklearn.feature_extraction.text import TfidfVectorizer

# 嘗試導入 sentence-transformers (BERT)
try:
    from sentence_transformers import SentenceTransformer
    BERT_AVAILABLE = True
except ImportError:
    BERT_AVAILABLE = False
    print("⚠️ 未安裝 sentence-transformers，將跳過 BERT 測試，僅測試 TF-IDF")

def test_tfidf_method(texts, threshold=0.85):
    """測試 TF-IDF 方法"""
    print(f"\n--- 🔵 TF-IDF 測試 (留言數: {len(texts)}) ---")
    start_time = time.time()
    
    # 1. 向量化 (使用字元級 N-gram，模擬中文斷詞特性)
    # min_df=1 保證即使只有一條留言也能跑
    vectorizer = TfidfVectorizer(analyzer='char', ngram_range=(2, 3), min_df=1)
    tfidf_matrix = vectorizer.fit_transform(texts)
    vec_time = time.time()
    
    # 2. 計算相似度 (Linear Kernel 等同於 Cosine Similarity 當向量已正規化)
    cosine_sim = linear_kernel(tfidf_matrix, tfidf_matrix)
    
    # 3. 找出相似對
    pairs = []
    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            if cosine_sim[i][j] >= threshold:
                pairs.append((i, j, cosine_sim[i][j]))
                
    end_time = time.time()
    
    print(f"✅ 完成！")
    print(f"   向量化耗時: {vec_time - start_time:.4f} 秒")
    print(f"   比對耗時:   {end_time - vec_time:.4f} 秒")
    print(f"   總耗時:     {end_time - start_time:.4f} 秒")
    
    return pairs, end_time - start_time

def test_bert_method(texts, model, threshold=0.85):
    """測試 BERT 方法"""
    if not model: return [], 0
    
    print(f"\n--- 🟠 BERT 測試 (留言數: {len(texts)}) ---")
    start_time = time.time()
    
    # 1. 向量化
    embeddings = model.encode(texts, show_progress_bar=False)
    vec_time = time.time()
    
    # 2. 計算相似度
    cosine_sim = cosine_similarity(embeddings)
    
    # 3. 找出相似對
    pairs = []
    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            if cosine_sim[i][j] >= threshold:
                pairs.append((i, j, cosine_sim[i][j]))
                
    end_time = time.time()
    
    print(f"✅ 完成！")
    print(f"   向量化耗時: {vec_time - start_time:.4f} 秒")
    print(f"   比對耗時:   {end_time - vec_time:.4f} 秒")
    print(f"   總耗時:     {end_time - start_time:.4f} 秒")
    
    return pairs, end_time - start_time

def run_comparison():
    # 1. 準備測試資料
    # 包含：完全相同、微小差異(改字)、完全不同
    base_cases = [
        "大家一起加油", 
        "大家一起加油！",      # 標點差異
        "大家一起加油喔",      # 語助詞差異
        "徐巧芯加油",
        "巧芯加油",            # 關鍵字重疊
        "支持罷免",
        "反對罷免",            # 字面相似但意義相反 (TF-IDF 的弱點)
        "這是一個完全無關的留言",
        "天氣真不錯",
    ]
    
    # 擴充數據量來測試速度 (複製 500 倍 -> 約 4500 條)
    scale_factor = 500 
    large_scale_texts = base_cases * scale_factor
    
    print("="*60)
    print("演算法效能對決：TF-IDF vs BERT")
    print("="*60)
    
    # 載入模型 (如果有的話)
    bert_model = None
    if BERT_AVAILABLE:
        print("正在載入 BERT 模型 (這可能需要幾秒鐘)...")
        bert_model = SentenceTransformer('paraphrase-multilingual-MiniLM-L12-v2')

    # --- 第一輪：準確度測試 (使用少量資料) ---
    print("\n[第一輪：準確度測試 (9 條留言)]")
    
    # TF-IDF
    tfidf_pairs, _ = test_tfidf_method(base_cases, threshold=0.8)
    print("TF-IDF 抓到的相似對:")
    for i, j, score in tfidf_pairs:
        print(f"  - '{base_cases[i]}' vs '{base_cases[j]}' (相似度: {score:.3f})")
        
    # BERT
    if bert_model:
        bert_pairs, _ = test_bert_method(base_cases, bert_model, threshold=0.8)
        print("BERT 抓到的相似對:")
        for i, j, score in bert_pairs:
            print(f"  - '{base_cases[i]}' vs '{base_cases[j]}' (相似度: {score:.3f})")
    
    # --- 第二輪：速度測試 (使用大量資料) ---
    print(f"\n[第二輪：速度測試 ({len(large_scale_texts)} 條留言)]")
    
    _, tfidf_time = test_tfidf_method(large_scale_texts)
    
    if bert_model:
        _, bert_time = test_bert_method(large_scale_texts, bert_model)
        
        speedup = bert_time / tfidf_time
        print(f"\n🏆 結果判定:")
        print(f"   TF-IDF 比 BERT 快了 {speedup:.1f} 倍")
        if speedup > 10:
            print("   👉 對於大量資料清洗，強烈建議使用 TF-IDF！")
    else:
        print("\n(未執行 BERT 速度測試，因為模組未安裝)")

if __name__ == "__main__":
    run_comparison()