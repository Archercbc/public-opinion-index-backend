#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
測試 Hugging Face 文本相似度檢測功能

此腳本用於測試 yt_modularity_full.py 中使用的文本相似度檢測功能
使用 sentence-transformers 模型：paraphrase-multilingual-MiniLM-L12-v2

功能：
1. 測試模型載入
2. 測試語義向量計算
3. 測試相似度計算
4. 測試相似留言檢測邏輯
5. 測試相反立場關鍵詞過濾
"""

import sys
import os
from pathlib import Path

# 添加專案路徑
_project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(_project_root))

# 嘗試導入必要的套件
try:
    from sentence_transformers import SentenceTransformer
    import numpy as np
    from sklearn.metrics.pairwise import cosine_similarity
    print("✅ 所有必要的套件已成功導入")
except ImportError as e:
    print(f"❌ 導入套件失敗: {e}")
    print("\n請安裝必要的套件：")
    print("  pip install sentence-transformers scikit-learn")
    sys.exit(1)


def test_model_loading():
    """測試模型載入"""
    print("\n" + "="*60)
    print("測試 1: 模型載入")
    print("="*60)
    
    try:
        print("正在載入模型: paraphrase-multilingual-MiniLM-L12-v2...")
        model = SentenceTransformer('paraphrase-multilingual-MiniLM-L12-v2')
        print("✅ 模型載入成功")
        print(f"   模型名稱: {model.get_sentence_embedding_dimension()} 維")
        return model
    except Exception as e:
        print(f"❌ 模型載入失敗: {e}")
        return None


def test_embedding_calculation(model):
    """測試語義向量計算"""
    print("\n" + "="*60)
    print("測試 2: 語義向量計算")
    print("="*60)
    
    test_texts = [
        "加油！",
        "市場加油！",
        "要加油",
        "支持罷免",
        "反對罷免",
        "這是一個測試留言",
    ]
    
    try:
        print(f"計算 {len(test_texts)} 條留言的語義向量...")
        embeddings = model.encode(test_texts, show_progress_bar=True, batch_size=32)
        print(f"✅ 語義向量計算成功")
        print(f"   向量形狀: {embeddings.shape}")
        print(f"   向量維度: {embeddings.shape[1]}")
        return embeddings, test_texts
    except Exception as e:
        print(f"❌ 語義向量計算失敗: {e}")
        return None, None


def test_similarity_calculation(embeddings, texts):
    """測試相似度計算"""
    print("\n" + "="*60)
    print("測試 3: 相似度計算")
    print("="*60)
    
    if embeddings is None:
        print("❌ 無法進行測試：語義向量未計算")
        return
    
    try:
        # 計算所有留言之間的相似度矩陣
        similarity_matrix = cosine_similarity(embeddings)
        
        print("✅ 相似度矩陣計算成功")
        print(f"   矩陣形狀: {similarity_matrix.shape}")
        print("\n相似度矩陣（前 6x6）:")
        print("   留言1    留言2    留言3    留言4    留言5    留言6")
        for i, text in enumerate(texts):
            print(f"{i+1:2d} {text[:15]:15s}", end="")
            for j in range(min(6, len(texts))):
                print(f" {similarity_matrix[i][j]:.3f}", end="")
            print()
        
        # 找出相似度高的留言對
        print("\n高相似度留言對（相似度 >= 0.85）:")
        found_pairs = False
        for i in range(len(texts)):
            for j in range(i + 1, len(texts)):
                similarity = similarity_matrix[i][j]
                if similarity >= 0.85:
                    found_pairs = True
                    print(f"   [{i+1}] '{texts[i]}' <-> [{j+1}] '{texts[j]}': {similarity:.3f}")
        
        if not found_pairs:
            print("   無（所有留言對的相似度都 < 0.85）")
        
        return similarity_matrix
    except Exception as e:
        print(f"❌ 相似度計算失敗: {e}")
        return None


def test_opposite_keywords_filter():
    """測試相反立場關鍵詞過濾"""
    print("\n" + "="*60)
    print("測試 4: 相反立場關鍵詞過濾")
    print("="*60)
    
    # 定義相反的關鍵詞對（與 yt_modularity_full.py 中相同）
    opposite_keywords = [
        ("支持", "反對"), ("贊成", "反對"), ("同意", "不同意"),
        ("贊同", "反對"), ("擁護", "反對"), ("挺", "反"),
        ("支持罷免", "反對罷免"), ("贊成罷免", "反對罷免"),
    ]
    
    def has_opposite_sentiment(text1: str, text2: str) -> bool:
        """檢查兩個留言是否包含相反的立場關鍵詞"""
        for pos_word, neg_word in opposite_keywords:
            if (pos_word in text1 and neg_word in text2) or (pos_word in text2 and neg_word in text1):
                return True
        return False
    
    # 測試案例
    test_cases = [
        ("支持罷免", "反對罷免", True, "應該被過濾（相反立場）"),
        ("加油", "市場加油", False, "不應該被過濾（相似但不相反）"),
        ("支持", "反對", True, "應該被過濾（相反立場）"),
        ("贊成罷免", "反對罷免", True, "應該被過濾（相反立場）"),
        ("要加油", "加油", False, "不應該被過濾（相似但不相反）"),
    ]
    
    print("測試相反立場檢測:")
    all_passed = True
    for text1, text2, expected, description in test_cases:
        result = has_opposite_sentiment(text1, text2)
        status = "✅" if result == expected else "❌"
        if result != expected:
            all_passed = False
        print(f"   {status} '{text1}' vs '{text2}': {result} (預期: {expected}) - {description}")
    
    if all_passed:
        print("\n✅ 所有相反立場檢測測試通過")
    else:
        print("\n❌ 部分測試失敗")
    
    return all_passed


def test_similar_comment_detection(model):
    """測試相似留言檢測邏輯（模擬 yt_modularity_full.py 的邏輯）"""
    print("\n" + "="*60)
    print("測試 5: 相似留言檢測邏輯（完整流程）")
    print("="*60)
    
    # 模擬真實的留言資料
    comments = [
        "加油！",
        "市場加油！",
        "要加油",
        "支持罷免",
        "反對罷免",
        "支持罷免這個決定",
        "反對罷免這個決定",
        "這是一個測試留言",
        "這是另一個測試留言",
        "完全不同的內容",
    ]
    
    similarity_threshold = 0.85
    
    try:
        print(f"測試留言數: {len(comments)}")
        print(f"相似度閾值: {similarity_threshold}")
        
        # 計算語義向量
        print("\n步驟 1: 計算語義向量...")
        embeddings = model.encode(comments, show_progress_bar=False, batch_size=32)
        print(f"✅ 完成，向量維度: {embeddings.shape[1]}")
        
        # 定義相反的關鍵詞對
        opposite_keywords = [
            ("支持", "反對"), ("贊成", "反對"), ("同意", "不同意"),
            ("贊同", "反對"), ("擁護", "反對"), ("挺", "反"),
            ("支持罷免", "反對罷免"), ("贊成罷免", "反對罷免"),
        ]
        
        def has_opposite_sentiment(text1: str, text2: str) -> bool:
            for pos_word, neg_word in opposite_keywords:
                if (pos_word in text1 and neg_word in text2) or (pos_word in text2 and neg_word in text1):
                    return True
            return False
        
        # 找出相似留言群組
        print("\n步驟 2: 檢測相似留言群組...")
        filtered_comments = set()
        visited = set()
        groups = []
        
        for i in range(len(comments)):
            if i in visited:
                continue
            
            similar_indices = []
            comment_i_text = comments[i]
            embedding_i = embeddings[i:i+1]
            
            # 批次計算相似度
            for j in range(i + 1, len(comments)):
                if j in visited:
                    continue
                
                embedding_j = embeddings[j:j+1]
                similarity = cosine_similarity(embedding_i, embedding_j)[0][0]
                
                if similarity >= similarity_threshold:
                    comment_j_text = comments[j]
                    
                    # 檢查是否為相反立場
                    if has_opposite_sentiment(comment_i_text, comment_j_text):
                        print(f"   跳過相反立場: '{comment_i_text}' vs '{comment_j_text}' (相似度: {similarity:.3f})")
                        continue
                    
                    similar_indices.append((j, similarity))
                    visited.add(j)
            
            # 如果有相似留言，建立群組
            if similar_indices:
                all_similar = [i] + [idx for idx, _ in similar_indices]
                representative = min(all_similar)  # 保留最早的留言
                to_filter = [idx for idx in all_similar if idx != representative]
                
                groups.append({
                    "representative": representative,
                    "representative_text": comments[representative],
                    "similar": [(idx, sim) for idx, sim in [(i, 1.0)] + similar_indices if idx != representative],
                })
                
                for idx in to_filter:
                    filtered_comments.add(idx)
        
        # 顯示結果
        print(f"\n✅ 檢測完成")
        print(f"   總留言數: {len(comments)}")
        print(f"   相似群組數: {len(groups)}")
        print(f"   需要過濾的留言數: {len(filtered_comments)}")
        print(f"   保留的留言數: {len(comments) - len(filtered_comments)}")
        
        if groups:
            print("\n相似留言群組:")
            for idx, group in enumerate(groups, 1):
                print(f"\n   群組 {idx}:")
                print(f"     代表留言 [{group['representative']+1}]: '{group['representative_text']}' (保留)")
                for similar_idx, similarity in group['similar']:
                    print(f"     相似留言 [{similar_idx+1}]: '{comments[similar_idx]}' (過濾, 相似度: {similarity:.3f})")
        else:
            print("\n   無相似留言群組")
        
        # 顯示保留和過濾的留言
        print("\n保留的留言:")
        for i, comment in enumerate(comments):
            if i not in filtered_comments:
                print(f"   [{i+1}] {comment}")
        
        print("\n過濾的留言:")
        if filtered_comments:
            for i in sorted(filtered_comments):
                print(f"   [{i+1}] {comments[i]}")
        else:
            print("   無")
        
        return True
        
    except Exception as e:
        print(f"❌ 相似留言檢測失敗: {e}")
        import traceback
        traceback.print_exc()
        return False


def test_performance(model):
    """測試效能（大量留言）"""
    print("\n" + "="*60)
    print("測試 6: 效能測試（大量留言）")
    print("="*60)
    
    import time
    
    # 生成測試留言
    base_comments = [
        "加油！",
        "市場加油！",
        "要加油",
        "支持罷免",
        "反對罷免",
    ]
    
    # 擴展到 100 條留言
    comments = []
    for i in range(20):
        for base in base_comments:
            comments.append(f"{base} ({i})")
    
    print(f"測試留言數: {len(comments)}")
    
    try:
        # 測試語義向量計算時間
        print("\n計算語義向量...")
        start_time = time.time()
        embeddings = model.encode(comments, show_progress_bar=True, batch_size=32)
        embedding_time = time.time() - start_time
        print(f"✅ 完成，耗時: {embedding_time:.2f} 秒")
        print(f"   平均每條留言: {embedding_time / len(comments) * 1000:.2f} 毫秒")
        
        # 測試相似度計算時間
        print("\n計算相似度矩陣...")
        start_time = time.time()
        similarity_matrix = cosine_similarity(embeddings)
        similarity_time = time.time() - start_time
        print(f"✅ 完成，耗時: {similarity_time:.2f} 秒")
        print(f"   矩陣大小: {similarity_matrix.shape}")
        
        total_time = embedding_time + similarity_time
        print(f"\n總耗時: {total_time:.2f} 秒")
        print(f"平均每條留言: {total_time / len(comments) * 1000:.2f} 毫秒")
        
        return True
        
    except Exception as e:
        print(f"❌ 效能測試失敗: {e}")
        return False


def main():
    """主測試函數"""
    print("="*60)
    print("Hugging Face 文本相似度檢測功能測試")
    print("="*60)
    print("\n此腳本測試 yt_modularity_full.py 中使用的文本相似度檢測功能")
    print("模型: paraphrase-multilingual-MiniLM-L12-v2")
    print("用途: 檢測 YouTube 留言中的語義相似留言")
    
    # 測試 1: 模型載入
    model = test_model_loading()
    if model is None:
        print("\n❌ 模型載入失敗，無法繼續測試")
        return
    
    # 測試 2: 語義向量計算
    embeddings, texts = test_embedding_calculation(model)
    if embeddings is None:
        print("\n❌ 語義向量計算失敗，無法繼續測試")
        return
    
    # 測試 3: 相似度計算
    similarity_matrix = test_similarity_calculation(embeddings, texts)
    
    # 測試 4: 相反立場關鍵詞過濾
    test_opposite_keywords_filter()
    
    # 測試 5: 相似留言檢測邏輯（完整流程）
    test_similar_comment_detection(model)
    
    # 測試 6: 效能測試
    test_performance(model)
    
    print("\n" + "="*60)
    print("所有測試完成")
    print("="*60)
    print("\n💡 提示:")
    print("   - 如果所有測試都通過，表示文本相似度檢測功能正常")
    print("   - 如果測試失敗，請檢查套件安裝和模型下載")
    print("   - 模型首次使用時會自動下載，需要網路連線")


if __name__ == "__main__":
    main()

